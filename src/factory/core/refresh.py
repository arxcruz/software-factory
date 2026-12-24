"""Poll a job's merge requests: their state, CI results and new human
comments. Ported from bin/check.sh. It updates state.json and prints a
report; it builds nothing, the agent decides what to do with the results.

For each repo with a recorded MR it collects the MR state, the latest CI
result per pipeline (Zuul's bot comments, or the forge's own CI), the failed
jobs with their build links, and human comments newer than the last check.
"""
import json
import os
import re

from factory.core import config, held, paths, proc
from factory.core.clock import now
from factory.core.jsonio import read_json, write_json
from factory.errors import FactoryError

ZUUL_RE = re.compile(r"Build \*\*(succeeded|failed)\*\* \(\*\*(\w+)\*\* pipeline / \*\*(\S+)\*\* tenant\)")
BUILDSET_RE = re.compile(r"(https://\S+/buildset/[0-9a-f]+)")
JOB_RE = re.compile(r"- (\S+) (https://\S+/build/\S+) : (\w+)")
COMMENT_KINDS = ("comment", "review-comment", "review")


def plain_path(url):
    """group/project of a git remote URL."""
    p = url[:-4] if url.endswith(".git") else url
    if "://" in p:
        p = p.split("://", 1)[1].split("/", 1)[-1]
    elif ":" in p:
        p = p.rsplit(":", 1)[-1]
    return p


def host_of(url):
    return re.sub(r"[:/].*", "", re.sub(r"^[^@/]+@", "", re.sub(r"^[a-z+]+://", "", url)))


def _json(p, default):
    try:
        return json.loads(p.stdout) if p.returncode == 0 and p.stdout.strip() else default
    except ValueError:
        return default


def _api(*cmd):
    return proc.run(list(cmd))


def fetch_gitlab(path, iid):
    enc = path.replace("/", "%2F")
    mr = _json(_api("glab", "api", f"projects/{enc}/merge_requests/{iid}"), {})
    notes = _json(_api("glab", "api",
                       f"projects/{enc}/merge_requests/{iid}/notes?per_page=100&sort=desc&order_by=created_at"), [])
    return mr, notes


def fetch_github(path, iid):
    mr = _json(_api("gh", "api", f"repos/{path}/pulls/{iid}"), {})
    issue = _api("gh", "api", f"repos/{path}/issues/{iid}/comments?per_page=100&sort=created&direction=desc")
    if issue.returncode != 0:
        return mr, []
    notes = _json(issue, [])
    inline = _json(_api("gh", "api", f"repos/{path}/pulls/{iid}/comments?per_page=100"), [])
    reviews = _json(_api("gh", "api", f"repos/{path}/pulls/{iid}/reviews?per_page=100"), [])
    as_list = lambda x: x if isinstance(x, list) else []
    # the kind says which id space a comment is in (the three share numbers on GitHub)
    merged = ([dict(n, _kind="comment") for n in as_list(notes) if isinstance(n, dict)]
              + [dict(n, _kind="review-comment") for n in as_list(inline) if isinstance(n, dict)]
              + [dict(r, created_at=r.get("submitted_at"), _kind="review") for r in as_list(reviews)
                 if isinstance(r, dict) and (r.get("body") or "") != ""])
    merged.sort(key=lambda n: n.get("created_at") or "", reverse=True)
    return mr, merged


def _author(note, host):
    if host == "github":
        return (note.get("user") or {}).get("login")
    return (note.get("author") or {}).get("username")


def comment_gone(host, path, iid, item):
    """True only when the forge answers 404 for that comment itself. Any other answer (an error, a
    timeout, 403, 5xx, garbage) or a forge with no way to fetch one comment says False: the item stays."""
    try:
        if item.get("kind") not in COMMENT_KINDS or item.get("mr") != int(iid):
            return False        # another merge request's item (or not a comment): not asked about here
        cid = int(item.get("id"))
        if host == "github":
            route = {"comment": f"repos/{path}/issues/comments/{cid}",
                     "review-comment": f"repos/{path}/pulls/comments/{cid}",
                     "review": f"repos/{path}/pulls/{iid}/reviews/{cid}"}.get(item.get("kind"))
            tool = "gh"
        else:
            route = f"projects/{path.replace('/', '%2F')}/merge_requests/{iid}/notes/{cid}"
            tool = "glab"
        if not route:
            return False
        p = _api(tool, "api", route)
        return p.returncode != 0 and held.is_not_found(f"{p.stderr or ''}\n{p.stdout or ''}")
    except (FactoryError, TypeError, ValueError):
        return False


def _comment(n, host, kind):
    """One comment as the record keeps it, with its full text (shortened only when it is shown)."""
    comment = {"id": n.get("id"), "kind": kind, "author": _author(n, host), "ts": n.get("created_at"),
               "body": n.get("body") or ""}
    position = n.get("position") or {}  # inline comments: where it points
    if n.get("path"):  # github review comment
        position = {"new_path": n["path"], "new_line": n.get("line") or n.get("original_line")}
    if position.get("new_path") or position.get("old_path"):
        comment["file"] = position.get("new_path") or position.get("old_path")
        comment["line"] = position.get("new_line") or position.get("old_line")
    if n.get("resolved"):
        comment["resolved"] = True
    return comment


def _shown(comment):
    """The comment as an agent gets it: no kind, and at most 4000 characters."""
    return {k: (v[:4000] if k == "body" else v) for k, v in comment.items() if k != "kind"}


def analyze(repo, mr_url, mr_iid, last_checked, mr, notes, host, bot, ci_type, ci_host, ci_project,
            trust=None, ticket=None, gone=None, poll=False):
    """The per-repo record: MR, CI results, new human comments.

    `trust(login, user_id) -> Verdict` decides who may reach the agents (without it nobody does). A
    comment from someone else is kept in jobs/.held/<ticket>.json and left out of `new_comments`; the
    record carries only its id and author. `gone(item)` says the forge answered 404 for a held comment.

    A held comment that gets through (the owner let it through, or its author is trusted now) is given
    once to each reader. The board's refresh (`poll` False) sets `shown` and nothing else: the item stays,
    so the runner's poll (`poll` True) still gets it, once, and then sets `released` (or removes the item
    when its author is trusted)."""
    if trust is None:
        from factory.trust import Verdict
        trust = lambda login, uid=None: Verdict(False, "unknown")
    state = mr.get("state", "unknown")
    if mr.get("merged"):  # GitHub reports a merged PR as "closed"
        state = "merged"
    if state == "open":
        state = "opened"
    out = {"name": repo, "mr": {"url": mr_url, "number": int(mr_iid), "state": state,
                                "web_url": mr.get("web_url") or mr.get("html_url") or mr_url},
           "zuul": {}, "new_comments": []}

    def is_bot(n):
        """The CI's own account: its exact name (any case), and only on a project whose CI is Zuul."""
        a = (_author(n, host) or "").lower()
        return ci_type == "zuul" and a != "" and a == (bot or "zuul").lower()

    results = {}  # pipeline -> result; notes are newest first, so the first one wins
    for n in notes:
        if not is_bot(n):
            continue
        body = n.get("body", "")
        m = ZUUL_RE.search(body)
        if not m:
            continue
        result, pipeline, tenant = m.groups()
        if pipeline in results:
            continue
        bs = BUILDSET_RE.search(body)
        failed, incomplete = [], []
        for name, url, res in JOB_RE.findall(body):
            if res not in ("SUCCESS", "SKIPPED", "NOT_BUILT"):
                failed.append({"job": name, "url": url, "result": res})
            if res != "SUCCESS":  # skipped siblings mean validation did not run
                incomplete.append({"job": name, "url": url, "result": res})
        results[pipeline] = {"pipeline": pipeline, "tenant": tenant,
                             "result": "success" if result == "succeeded" else "failure",
                             "buildset_url": bs.group(1) if bs else None,
                             "failed_jobs": failed, "incomplete_jobs": incomplete,
                             "comment_ts": n.get("created_at")}
    if ci_type in ("github-actions", "gitlab-ci") and mr:
        from factory import forge
        found = (forge.github_checks(ci_host, ci_project, mr) if host == "github"
                 else forge.gitlab_pipeline(ci_host, mr))
        results.update({e["pipeline"]: e for e in found})
    out["zuul"] = list(results.values())  # historical name: it means CI results

    # a green buildset with non-voting failures or skips is NOT green validation
    incomplete = sorted({j["job"] for z in results.values() if z["result"] == "success"
                         for j in z["incomplete_jobs"]})
    out["validation_incomplete"] = bool(incomplete)
    out["validation_incomplete_jobs"] = incomplete

    stored = {(i.get("kind"), str(i.get("id"))): i for i in held.items(ticket, repo)} if ticket else {}
    emit, holding = [], {}      # comments for the agents; (kind, id) -> the comment still held

    this_mr = int(mr_iid)

    def let_through(comment, item, kind, trusted_now, listed):
        """Give a comment that got through to the agents, once per reader. The board's refresh only sets
        `shown`; the runner's poll sets `released` (or removes the item of an author trusted now)."""
        if item is None or not ticket:
            emit.append(comment)
            return
        if poll:
            if not item.get("released"):
                emit.append(comment)
            if trusted_now:
                held.remove(ticket, repo, kind, comment["id"])
            else:
                held.mark(ticket, repo, kind, comment["id"], released=True,
                          **({"last_seen_ok": now()} if listed else {}))
        else:
            if not item.get("released") and not item.get("shown"):
                emit.append(comment)
            held.mark(ticket, repo, kind, comment["id"], shown=True,
                      **({"last_seen_ok": now()} if listed else {}))

    for n in reversed(notes):  # oldest first for readable order
        if is_bot(n) or n.get("system"):
            continue
        if host == "github" and (n.get("user") or {}).get("type") in ("Bot", "Organization"):
            continue
        kind = n.get("_kind") or "comment"
        item = stored.get((kind, str(n.get("id"))))
        if item is not None and item.get("mr") not in (None, this_mr):
            item = None         # another merge request's item: not this one
        else:
            stored.pop((kind, str(n.get("id"))), None)
        if item is None and last_checked and (n.get("created_at") or "") <= last_checked:
            continue
        comment = _comment(n, host, kind)
        verdict = trust(comment["author"], (n.get("author") or {}).get("id") if host != "github" else None)
        where = {"repo": repo, "kind": kind, "id": comment["id"]}
        if verdict.ok:                                  # a trusted author's text is read as it is
            let_through(comment, item, kind, True, True)
        elif ticket and held.allowed(ticket, where, held.sha(comment["body"])):
            let_through(comment, item, kind, False, True)
        else:
            holding[(kind, str(comment["id"]))] = comment
            if ticket:
                held.hold(ticket, repo, kind, comment["id"], comment["author"], comment["ts"], comment["body"],
                          verdict.reason, comment.get("file"), comment.get("line"), mr=this_mr)

    # held items this poll did not list: a failed request lists nothing and only the latest 100 are read,
    # so "not listed" is no reason to forget one. Only a 404 for the comment itself removes it. Only this
    # merge request's own comments are considered: an item of another MR (or one with no MR) is left alone.
    for (kind, cid), item in stored.items():
        if kind not in COMMENT_KINDS or item.get("mr") != this_mr:
            continue
        if gone and gone(item):
            held.remove(ticket, repo, kind, item.get("id"))
            continue
        where = {"repo": repo, "kind": kind, "id": item.get("id")}
        comment = {"id": item.get("id"), "author": item.get("author"), "ts": item.get("ts"),
                   "body": item.get("text") or ""}
        for k in ("file", "line"):
            if item.get(k) is not None:
                comment[k] = item[k]
        if trust(item.get("author"), None).ok:
            let_through(comment, item, kind, True, False)
        elif held.allowed(ticket, where, item.get("sha256")) and held.sha(comment["body"]) == item.get("sha256"):
            let_through(comment, item, kind, False, False)
        else:
            holding[(kind, cid)] = comment | {"kind": kind}
            if item.get("released"):        # let through earlier, no longer so: held again
                held.mark(ticket, repo, kind, item.get("id"), released=None)

    emit.sort(key=lambda c: c.get("ts") or "")
    out["new_comments"] = [_shown(c) for c in emit]
    out["held"] = [{"repo": repo, "kind": k, "id": c["id"], "author": c.get("author")}
                   for (k, _), c in holding.items()]
    return out


def describe(name, d):
    """The report section for one repo."""
    mr = d["mr"]
    lines = [f"## {name} — MR !{mr['number']} ({mr['state']})", f"   {mr['web_url']}"]
    for z in d["zuul"]:
        line = f"   {'Zuul' if z.get('tenant') else 'CI'} {z['pipeline']}: {z['result'].upper()}"
        if z["result"] == "success" and z.get("incomplete_jobs"):
            line += f"  (validation INCOMPLETE: {len(z['incomplete_jobs'])} non-voting jobs failed/skipped)"
        lines.append(f"{line}  ({z['buildset_url']})")
        for f in z["failed_jobs"]:
            lines.append(f"     FAILED: {f['job']} — {f['url']}")
    if d["new_comments"]:
        lines.append(f"   New human comments: {len(d['new_comments'])}")
        for c in d["new_comments"]:
            lines.append(f"     - {c['author']} ({c['ts']}): {c['body'][:200]}")
    else:
        lines.append("   No new human comments.")
    if d.get("held"):       # counts, ids and authors only: the text is on the board, nowhere else
        lines.append("   " + held.summary(d["held"]))
    return lines


def deep_merge(base, extra):
    """jq's `a * b`: objects merge key by key, anything else is replaced."""
    if isinstance(base, dict) and isinstance(extra, dict):
        merged = dict(base)
        for k, v in extra.items():
            merged[k] = deep_merge(base[k], v) if k in base else v
        return merged
    return extra


def settle(entry, submitted):
    """The repo's status follows its latest results (it must stop being
    ci-failed once CI passes again: that status drives the Failed column)."""
    zuul = entry.get("zuul") or []
    if (entry.get("mr") or {}).get("state") == "merged":
        entry["status"] = "merged"
    elif any(z.get("result") == "failure" for z in zuul if isinstance(z, dict)):
        entry["status"] = "ci-failed"
    elif entry.get("status") == "ci-failed" and zuul:
        entry["status"] = submitted
    return entry


def run(ticket, say, progress, since=None):
    """Poll every repo with an MR; returns the report as text. `since` (or
    CHECK_SINCE) overrides the comment window: the runner keeps its own position."""
    sf = paths.state_file(ticket)
    if not sf.is_file():
        raise FactoryError(f"no such job: {ticket}")
    bot = config.get("ci.bot", "zuul")
    ci_type = config.get("ci.type", "")      # a missing type is not Zuul: nobody's comment sets a CI result
    cfg = config.load()
    never_merge = config.repo_names("never-merge")
    state = read_json(sf)
    last_checked = since or os.environ.get("CHECK_SINCE") or state.get("last_checked_at") or ""
    report = [f"# check report — {ticket} ({now()})"]
    rows = [(r["name"], (r.get("mr") or {}).get("url") or (r.get("mr") or {}).get("web_url") or "",
             str(r["mr"]["number"]))
            for r in state.get("repos") or [] if (r.get("mr") or {}).get("number")]
    if not rows:
        report.append(f"No submitted MRs recorded for {ticket} — nothing to check.")
    for name, mr_url, iid in rows:
        progress(f"checking {name} MR !{iid} ...")
        wt = paths.job_dir(ticket) / "worktrees" / name
        upstream = proc.run(["git", "-C", wt, "remote", "get-url", "upstream"])
        if upstream.returncode != 0:   # your own repository: the pull request is in origin
            upstream = proc.run(["git", "-C", wt, "remote", "get-url", "origin"])
        if upstream.returncode != 0:
            report.append(f"## {name} — FAILED to fetch MR !{iid}")
            continue
        upstream_url = upstream.stdout.strip()
        host = "github" if "github.com" in upstream_url else "gitlab"
        path = plain_path(upstream_url)
        mr, notes = (fetch_github if host == "github" else fetch_gitlab)(path, iid)
        forge_host = host_of(upstream_url)
        from factory import trust
        record = analyze(name, mr_url, iid, last_checked, mr, notes, host, bot, ci_type, forge_host, path,
                         trust=lambda login, uid=None: trust.trusted(cfg, forge_host, path, login, uid),
                         ticket=ticket, gone=lambda item: comment_gone(host, path, iid, item),
                         poll=bool(since))
        report.extend(describe(name, record))
        submitted = "never-merge-submitted" if name.split("~")[0] in never_merge else "submitted"
        state = read_json(sf)
        state["updated"] = now()
        state["repos"] = [settle(deep_merge(r, record), submitted) if r.get("name") == name else r
                          for r in state.get("repos") or []]
        write_json(sf, state)
    state = read_json(sf)
    state["last_checked_at"] = now()
    write_json(sf, state)
    return "\n".join(report) + "\n"
