#!/usr/bin/env python3
"""Lesson proposals: what the curator suggests and the owner decides.

jobs/.lessons.json holds every proposal (pending, approved, rejected,
filed). Nothing reaches an agent's prompt until the owner approves it: an
approved prompt lesson is appended to the pack's lessons/<scope>/<agent>.md,
which pack.prompt() adds after the agent's prompt.

Usage:
  lessons.py list
"""
import calendar
import fcntl
import hashlib
import json
import os
import re
import subprocess
import sys
import time
from contextlib import contextmanager
from pathlib import Path

from factory import agentdefs
from factory import config
from factory import incidents
from factory import pack
from factory.core import report
from factory.errors import FactoryError

ENGINE = Path(__file__).resolve().parents[2]
KINDS = ("prompt", "guard")
SCOPES = ("project", "global")
RULE_MAX = 400       # characters in one lesson
TTL_DAYS = 90        # a lesson is reviewed after this long (learning.lesson_ttl_days)
HELP_MIN = 2         # recurrences after approval before a lesson is called not helping
FILE_MAX = 6000      # characters in one lessons file: an agent should not read a book


def _jobs_dir():
    from factory.core import paths
    base = paths.factory_dir()
    return Path(os.environ.get("JOBS_DIR") or base / "jobs")


@contextmanager
def _store():
    d = _jobs_dir()
    d.mkdir(parents=True, exist_ok=True)
    with open(d / ".lessons.lock", "w") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        path = d / ".lessons.json"
        try:
            data = json.loads(path.read_text())
        except (OSError, ValueError):
            data = []
        yield data
        tmp = path.with_suffix(".tmp")
        tmp.write_text(json.dumps(data, indent=2) + "\n")
        os.replace(tmp, path)


def load():
    try:
        return json.loads((_jobs_dir() / ".lessons.json").read_text())
    except (OSError, ValueError):
        return []


def fingerprint(agent, rule):
    return hashlib.sha1(f"{agent}|{re.sub(r'[^a-z0-9]+', ' ', rule.lower()).strip()}".encode()).hexdigest()[:12]


def pending_count():
    return sum(1 for p in load() if p.get("status") == "pending")


def agent_names(cfg=None):
    """The agents a lesson can be for: every defined agent but the curator."""
    return [n for n in agentdefs.names(cfg) if n != "curator"]


def add(items, cfg=None):
    """Store curator proposals; returns how many were new. Invalid ones and
    ones the owner already saw (any status) are dropped."""
    added, agents = 0, agent_names(cfg)
    with _store() as data:
        seen = {p.get("fp") for p in data}
        n = max((int(p["id"][1:]) for p in data if re.fullmatch(r"L\d+", str(p.get("id")))), default=0)
        for it in items:
            if not isinstance(it, dict):
                continue
            agent, kind = it.get("agent"), it.get("kind", "prompt")
            scope, rule = it.get("scope", "project"), re.sub(r"\s+", " ", str(it.get("rule", ""))).strip()
            if agent not in agents or kind not in KINDS or scope not in SCOPES or not rule or len(rule) > RULE_MAX:
                continue
            fp = fingerprint(agent, rule)
            if fp in seen:
                continue
            seen.add(fp)
            n += 1
            data.append({"id": f"L{n}", "status": "pending", "agent": agent, "kind": kind, "scope": scope,
                         "rule": rule, "why": str(it.get("why", ""))[:600],
                         "incidents": [str(i) for i in (it.get("incidents") or [])][:20],
                         "fp": fp, "created": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())})
            added += 1
    return added


def _utc(ts):
    return calendar.timegm(time.strptime(ts, "%Y-%m-%dT%H:%M:%SZ"))


def _iso(secs):
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(secs))


def ttl_days(cfg):
    try:
        return max(1, int((cfg.get("learning") or {}).get("lesson_ttl_days", TTL_DAYS)))
    except (TypeError, ValueError):
        return TTL_DAYS


def stats(p, ledger, now=None):
    """How an approved lesson is doing. Recurrence = incidents of the same agent
    and of the signals the lesson was written for, after it was approved,
    against the same length of time before. Expiry is a review date: nothing
    is dropped until the owner decides."""
    now = now if now is not None else time.time()
    cited = {i["signal"] for i in ledger if i.get("id") in set(p.get("incidents") or [])}
    mine = [i for i in ledger if i.get("agent") == p["agent"] and (not cited or i.get("signal") in cited)]
    start = _utc(p["decided_at"])
    span = max(now - start, 0)
    since = sum(1 for i in mine if _utc(i["ts"]) >= start)
    before = sum(1 for i in mine if start - span <= _utc(i["ts"]) < start)
    expires = p.get("expires_at") or ""
    expired = bool(expires) and _utc(expires) <= now
    return {"since": since, "before": before, "expired": expired,
            "days_left": int((_utc(expires) - now) // 86400) if expires else None,
            "not_helping": since >= HELP_MIN and since >= before}


def active(ledger=None, now=None):
    ledger = incidents.read(_jobs_dir()) if ledger is None else ledger
    return [dict(p, **stats(p, ledger, now)) for p in load()
            if p.get("status") == "approved" and p.get("kind") == "prompt"]


def _decide(lesson_id, status, **fields):
    with _store() as data:
        p = next((x for x in data if x.get("id") == lesson_id), None)
        if not p:
            raise LookupError(f"no such lesson: {lesson_id}")
        if p["status"] != "pending":
            raise ValueError(f"{lesson_id} is already {p['status']}")
        p.update(status=status, decided_at=time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()), **fields)
        return dict(p)


def reject(lesson_id):
    return _decide(lesson_id, "rejected")  # stays on record: never proposed again


def lesson_file(root, cfg, scope, agent):
    folder = "_shared" if scope == "global" else pack.project_of(cfg)
    return root / "lessons" / folder / f"{agent}.md"


def approve(lesson_id, rule=None, cfg=None):
    """Write the lesson into the pack. `rule` is the owner's edit of it. The
    check, the file and the decision are one step under the store's lock, so a
    reject at the same moment cannot leave a rule in the pack that is recorded
    as rejected."""
    cfg = cfg if cfg is not None else config.load()
    with _store() as data:
        p = next((x for x in data if x.get("id") == lesson_id), None)
        if not p:
            raise LookupError(f"no such lesson: {lesson_id}")
        if p["status"] != "pending":
            raise ValueError(f"{lesson_id} is already {p['status']}")
        if p["kind"] != "prompt":
            raise ValueError("a guard is code, not a prompt line: file it as a factory issue")
        rule = re.sub(r"\s+", " ", (rule if rule is not None else p["rule"])).strip()
        if not rule or len(rule) > RULE_MAX:
            raise ValueError(f"a lesson is 1 to {RULE_MAX} characters")
        s = pack.settings(cfg)
        if not s:
            raise ValueError("no pack is configured: create one with `factory init pack <dir>`, then set it in the "
                             "project's settings in the hub (Pack) or with `factory edit project <name> --set pack=<dir>`; "
                             "lessons are stored there")
        if not s.get("path"):
            raise ValueError("this pack is a pinned remote checkout: lessons are written to a local pack")
        found = pack.active(cfg)
        if not found:
            raise ValueError("the pack is not usable (see the dashboard log): fix it first")
        root, s = found
        path = lesson_file(root, cfg, p["scope"], p["agent"])
        old = path.read_text() if path.is_file() else ""
        merged = any(fingerprint(p["agent"], re.sub(r"<!--.*?-->|^- ", "", l).strip()) == fingerprint(p["agent"], rule)
                     for l in old.splitlines())
        if not merged:
            if len(old) + len(rule) > FILE_MAX:
                raise ValueError(f"{path.name} would pass {FILE_MAX} characters: drop an old lesson first")
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text((old.rstrip() + "\n" if old.strip() else "") + f"- {rule} <!-- lesson:{lesson_id} -->\n")
        p.update(status="approved", decided_at=_iso(time.time()), final_rule=rule,
                 file=str(path.relative_to(root)), merged=merged,
                 expires_at=_iso(time.time() + ttl_days(cfg) * 86400))
        done = dict(p)
    done["committed"], done["commit_error"] = (False, "") if merged else _try_commit(cfg, f"lesson {lesson_id}: {p['agent']}")
    return done


def _try_commit(cfg, message):
    """(committed, why not). The lesson is already saved: a commit that cannot
    happen is reported to the owner, never raised."""
    try:
        return commit(cfg, message), ""
    except (ValueError, subprocess.SubprocessError, OSError) as e:
        return False, str(e)[:300]


def revoke(lesson_id, cfg=None):
    """Take an approved lesson out of the pack: the agents stop seeing it."""
    cfg = cfg if cfg is not None else config.load()
    with _store() as data:
        p = next((x for x in data if x.get("id") == lesson_id), None)
        if not p:
            raise LookupError(f"no such lesson: {lesson_id}")
        if p["status"] != "approved":
            raise ValueError(f"{lesson_id} is {p['status']}, not approved")
        found = pack.active(cfg)
        if not found or not pack.settings(cfg).get("path"):
            raise ValueError("the pack is not usable: cannot edit its lessons")
        root = found[0]
        path = root / p["file"]
        want = fingerprint(p["agent"], p["final_rule"])
        lines = path.read_text().splitlines() if path.is_file() else []
        kept = [l for l in lines if fingerprint(p["agent"], re.sub(r"<!--.*?-->|^- ", "", l).strip()) != want]
        if len(kept) != len(lines):
            path.write_text("\n".join(kept) + "\n" if kept else "")
        stamp = _iso(time.time())
        for x in data:  # a merged repeat points at the same line
            if x.get("status") == "approved" and x.get("file") == p["file"] \
                    and fingerprint(x["agent"], x["final_rule"]) == want:
                x.update(status="revoked", revoked_at=stamp)
        out = dict(p)
    out["committed"], out["commit_error"] = _try_commit(cfg, f"revoke lesson {lesson_id}: {out['agent']}")
    return out


def renew(lesson_id, cfg=None):
    """Keep a lesson past its review date."""
    cfg = cfg if cfg is not None else config.load()
    with _store() as data:
        p = next((x for x in data if x.get("id") == lesson_id), None)
        if not p:
            raise LookupError(f"no such lesson: {lesson_id}")
        if p["status"] != "approved":
            raise ValueError(f"{lesson_id} is {p['status']}, not approved")
        p["expires_at"] = _iso(time.time() + ttl_days(cfg) * 86400)
        p["renewed"] = p.get("renewed", 0) + 1
        return dict(p)


def commit(cfg, message):
    """Commit the pack's lessons per its `commit:` setting. Returns True when
    committed; with `ask` it leaves that to the owner (commit_pack)."""
    found = pack.active(cfg)
    if not found or found[1].get("commit") != "auto":
        return False
    return commit_pack(cfg, message)


def commit_pack(cfg, message="lessons"):
    found = pack.active(cfg)
    if not found or not (found[0] / ".git").exists():
        raise ValueError("the pack is not a git repository: nothing to commit")
    root = found[0]
    if found[1].get("commit") == "never":
        raise ValueError("this pack is set to commit: never")
    subprocess.run(["git", "-C", str(root), "add", "lessons"], check=True, capture_output=True)
    r = subprocess.run(["git", "-C", str(root), "commit", "-q", "-m", message, "--", "lessons"],
                       capture_output=True, text=True)
    if r.returncode != 0 and "nothing to commit" not in (r.stdout + r.stderr):
        raise ValueError(f"commit failed: {(r.stderr or r.stdout).strip()[-300:]}")
    return r.returncode == 0


def uncommitted(cfg):
    found = pack.active(cfg)
    if not found or not (found[0] / ".git").exists():
        return False
    r = subprocess.run(["git", "-C", str(found[0]), "status", "--porcelain", "--", "lessons"],
                       capture_output=True, text=True)
    return bool(r.stdout.strip())


def file_issue(lesson_id):
    """The owner's click files it: a guard (or any lesson) as a factory issue."""
    p = next((x for x in load() if x.get("id") == lesson_id), None)
    if not p:
        raise LookupError(f"no such lesson: {lesson_id}")
    if p["status"] != "pending":
        raise ValueError(f"{lesson_id} is already {p['status']}")
    body = (f"Proposed by the curator from recorded incidents.\n\n**Agent:** {p['agent']}\n\n"
            f"**Proposal:** {p['rule']}\n\n**Why:** {p.get('why') or '(none given)'}\n\n"
            f"**Incidents:** {', '.join(p.get('incidents') or []) or '(none)'}\n\n"
            "A prompt line cannot reliably enforce this; it needs a change in the factory's code.\n")
    try:
        filed = report.file_issue(f"Guard: {p['rule'][:80]}", body, "factory-improvement")
    except FactoryError as e:
        raise ValueError(f"could not file the issue: {str(e).strip()[-300:]}")
    url = next((w for w in filed.split() if w.startswith("http")), "")
    return _decide(lesson_id, "filed", issue=url)


def main(argv):
    if argv == ["list"]:
        for p in load():
            print(f"{p['id']} {p['status']:8} {p['agent']:8} {p['rule']}")
        return
    sys.exit(__doc__)


if __name__ == "__main__":
    main(sys.argv[1:])
