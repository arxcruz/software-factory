"""Open a merge request (GitLab) or pull request (GitHub) for a job's branch.
Ported from bin/submit.sh. It NEVER merges; never-merge repos leave their MR
open on purpose.

The source is the job's factory branch on the fork. After opening, the MR is
recorded in the job's state, and the job's test-only MR is told to recheck.
"""
import re
from pathlib import Path

from factory.core import config, gitx, paths, proc, recheck
from factory.core.clock import now
from factory.core.jsonio import read_json, write_json
from factory.errors import FactoryError


def repo_path(url):
    """org/repo of a git remote URL, ssh (`git@host:org/repo.git`) or https."""
    path = url.strip()
    if "://" in path:
        path = path.split("://", 1)[1].split("/", 1)[-1]
    else:
        path = path.split(":", 1)[-1]
    return path[:-4] if path.endswith(".git") else path


def add_trailers(description, depends_on):
    """The description with a `Depends-On:` line per URL not already there.
    Returns (text, how many were added). The check is line-anchored, so a URL
    that is a prefix of another (.../dep/1 vs .../dep/12) does not count."""
    desc = description
    added = 0
    for dep in depends_on:
        if not dep:
            continue
        if f"Depends-On: {dep}" not in desc.splitlines():
            desc += (("\n\n" if desc else "") + f"Depends-On: {dep}")
            added += 1
    return desc, added


def _record_mr(ticket, repo, url, number, never_merge):
    sf = paths.state_file(ticket)
    data = read_json(sf)
    if data is None:
        return
    status = "never-merge-submitted" if repo.split("~")[0] in never_merge else "submitted"
    data["updated"] = now()
    for entry in data.get("repos") or []:
        if entry.get("name") == repo:
            entry["mr"] = {"url": url, "number": number, "state": "opened", "web_url": url}
            entry["status"] = status
    write_json(sf, data)


def run(ticket, repo, title, desc_file, depends_on, say, warn):
    wt = paths.job_dir(ticket) / "worktrees" / repo
    if not (wt / ".git").exists():
        raise FactoryError(f"no worktree for {repo} (job {ticket})")
    branch = gitx.current_branch(wt)
    prefix = config.get("prefixes.branch")
    base = config.repo_field(repo, "default_branch", "main")
    state = read_json(paths.state_file(ticket), {}) or {}
    recorded = next((r.get("branch") for r in state.get("repos") or [] if r.get("name") == repo), "")
    if not branch or branch in (base, "main", "master"):
        raise FactoryError(f"refusing: '{branch}' is a default branch")
    if not (branch == recorded or (prefix and branch.startswith(prefix))):
        raise FactoryError(f"refusing: branch '{branch}' is not a factory branch of {ticket}")

    desc = Path(desc_file).read_text().rstrip("\n") if desc_file else ""
    desc, added = add_trailers(desc, depends_on)
    out_file = desc_file or (str(paths.job_dir(ticket) / f"mr-{repo}-description.md") if added else "")
    if out_file and added:  # write back only when something was added: re-runs leave the file alone
        Path(out_file).write_text(desc + "\n")
        say(f"description (with Depends-On trailers) written to {out_file}")

    origin_url = gitx.out(wt, "remote", "get-url", "origin")
    never_merge = config.repo_names("never-merge")
    forge = config.repo_field(repo, "forge")
    if not forge:  # repo not in config: go by the origin URL
        forge = "github" if "github.com" in origin_url else "gitlab" if "gitlab" in origin_url else ""

    if forge == "gitlab":
        gitx.git(wt, "push", "-u", "origin", branch)
        cmd = ["glab", "mr", "create", "--source-branch", branch, "--target-branch", base, "--title", title]
        if desc:
            cmd += ["--description", desc]
        cmd.append("--yes")
        p = proc.run(cmd, cwd=wt)  # glab resolves the project from the worktree's remotes
        link = r"https://[^ ]*/merge_requests/[0-9]*"
        failure = "glab mr create failed"
    elif forge == "github":
        # a fork sends its pull request to the upstream; your own repository, to itself
        upstream = repo_path(gitx.out(wt, "remote", "get-url", "upstream" if gitx.has_remote(wt, "upstream") else "origin"))
        fork = repo_path(origin_url)
        gitx.git(wt, "push", "-u", "origin", branch)
        cmd = ["gh", "pr", "create", "--repo", upstream, "--head", f"{fork.rsplit('/', 1)[0]}:{branch}",
               "--base", base, "--title", title]
        if desc:
            cmd += ["--body", desc]
        p = proc.run(cmd)
        link = r"https://[^ ]*/pull/[0-9]*"
        failure = "gh pr create failed"
    else:
        raise FactoryError(f"unknown forge for origin: {origin_url}")

    out = (p.stdout + p.stderr).rstrip("\n")
    if p.returncode != 0:
        raise FactoryError(f"{out}\n{failure}")
    say(out)
    urls = re.findall(link, out)
    if urls:
        _record_mr(ticket, repo, urls[-1], int(urls[-1].rsplit("/", 1)[-1]), never_merge)

    # re-run the job's test-only MR against this new patchset. Best effort: a
    # failed recheck must never fail the submit.
    try:
        if recheck.run(ticket, False, say, warn) != 0:
            warn("recheck: helper failed (non-fatal)")
    except FactoryError:
        warn("recheck: helper failed (non-fatal)")
