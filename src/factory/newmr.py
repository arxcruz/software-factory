"""An additional merge request on a job that already has some.

It gets its own worktree and branch, tracked in state.json as
"<repo>~<name>", so everything else treats it like any other entry. The
branches and worktrees that exist are never touched.
"""
import os
import re
import subprocess
from pathlib import Path

from factory import builder
from factory import config
from factory import fixer
from factory.core import state as jobstate
from factory.errors import FactoryError


# A merge request asked for in chat does not go through the AI review when it is created (fixes on it do).
NOT_REVIEWED = "not reviewed by the AI review: read it yourself"


def slug(name):
    return re.sub(r"[^a-z0-9]+", "-", str(name).lower()).strip("-")[:24] or "extra"


def _entry(cfg, key):
    repo = config.base_name(key)
    entry = next((r for r in cfg["repos"] if r["name"] == repo), None)
    if not entry:
        raise fixer.FixError(f"unknown repository '{repo}'")
    if "context-only" in entry["flags"]:
        raise fixer.FixError(f"{repo} is context-only")
    return entry


def _worktree(cfg, job, key, branch):
    """A new branch at the freshest default branch, without pushing anything."""
    entry = _entry(cfg, key)
    from factory.core import paths
    source = paths.repo_dir(entry["name"])
    base = entry["default_branch"]
    worktree = job / "worktrees" / key
    if not (source / ".git").exists():
        raise fixer.FixError(f"{entry['name']} is not cloned: run bootstrap.sh")
    if worktree.exists():  # left by an attempt that failed before committing
        if fixer.git(worktree, "status", "--porcelain") \
                or fixer.git(worktree, "rev-list", "--count", f"{base}..HEAD") != "0":
            raise fixer.FixError(f"{key} already has work; ask for it under another name")
        return worktree
    remote = "upstream" if entry.get("upstream") else "origin"   # your own repository has no upstream
    if subprocess.run(["git", "-C", str(source), "remote", "get-url", remote],
                      capture_output=True).returncode != 0:
        raise fixer.FixError(f"{entry['name']} is a fork but has no upstream remote" if remote == "upstream"
                             else f"{entry['name']} has no origin remote")
    fixer.git(source, "fetch", remote, base)
    if fixer.git(source, "branch", "--show-current") == base:
        fixer.git(source, "merge", "--ff-only", f"{remote}/{base}")
    else:
        fixer.git(source, "fetch", remote, f"{base}:{base}")
    worktree.parent.mkdir(parents=True, exist_ok=True)
    # fails if the branch exists: someone's work is on it
    fixer.git(source, "worktree", "add", "-b", branch, str(worktree), base)
    return worktree


def build(cfg, job, action, run_builder, progress):
    """Edit, check and commit locally. Returns (commit, title, report)."""
    key = action["value"]
    if any(r["name"] == key and r.get("mr") for r in builder.read_state(job).get("repos", [])):
        raise fixer.FixError(f"{key} already has a merge request")
    branch = f"{cfg['prefixes']['branch']}{job.name}-{key.split('~', 1)[1]}"
    worktree = _worktree(cfg, job, key, branch)
    summary = fixer.edit(cfg, job, key, worktree, action["instructions"], run_builder, progress)
    meta = builder.verdict_of(summary)
    title = " ".join(str(action.get("title") or meta.get("title")
                         or f"{job.name}: {key}").split())[:100]
    body = str(action.get("body") or meta.get("description") or "").strip()
    stat = fixer.git(worktree, "diff", "--cached", "--stat")
    diff = fixer.git(worktree, "diff", "--cached")
    fixer.git(worktree, "commit", "-m", f"{title}\n\n{body}\n\nRelated-Issue: {job.name}\n"
                                        "Assisted-by: software-factory")
    sha = fixer.git(worktree, "rev-parse", "HEAD")
    description = f"{body}\n\nRelated-Issue: {job.name}\n\n_(built by software-factory)_\n"
    (job / f"mr-{key}-title.txt").write_text(title + "\n")
    (job / f"mr-{key}-description.md").write_text(description)
    extra = "".join(f"\nDepends-On: {u}" for u in action.get("depends_on", []))
    if action.get("replaces"):
        extra += f"\n\nOnce open, the job stops following {action['replaces']}."
    report = (f"**New merge request ready on {config.base_name(key)}** (`{sha[:10]}`, branch "
              f"`{branch}`, not pushed). {fixer.checks_said(job, key)}\n\n**{NOT_REVIEWED.capitalize()}.**\n\n"
              f"**{title}**\n\n{description}{extra}\n\n"
              f"```\n{stat}\n```\n\n```diff\n{diff[:30000]}\n```\n")
    return sha, title, report


def submit(job, action):
    """Push the approved commit and open the merge request. Returns its URL."""
    key, sha = action["value"], action["sha"]
    worktree = job / "worktrees" / key
    if fixer.git(worktree, "rev-parse", "HEAD") != sha \
            or fixer.git(worktree, "status", "--porcelain"):
        raise fixer.FixError(f"{key} changed since you approved it: not submitting")
    branch = fixer.git(worktree, "branch", "--show-current")
    try:
        jobstate.scope(job.name, key, branch)
    except FactoryError as e:
        raise fixer.FixError(f"job.sh failed: {e}")
    depends = [x for url in action.get("depends_on", []) for x in ("--depends-on", url)]
    builder.submit_mr(job, key, action["title"], str(job / f"mr-{key}-description.md"), depends)
    state = builder.read_state(job)
    url = next((r.get("mr", {}).get("url") for r in state["repos"] if r["name"] == key), None)
    if not url:
        raise fixer.FixError(f"{key}: submitted, but no merge request URL was returned")
    return url


def stop_following(job, name, write, by_owner=False):
    """The old merge request stays open on the forge; the job drops it.
    A hand-dropped one is marked, so only those offer "follow again"."""
    state = builder.read_state(job)
    old = [r for r in state["repos"] if r["name"] == name]
    if old:
        if by_owner:
            for r in old:
                r["dropped_by"] = "owner"
        state["repos"] = [r for r in state["repos"] if r["name"] != name]
        state.setdefault("replaced", []).extend(old)
        write(job / "state.json", state)
    return bool(old)


def follow_again(job, name, write):
    """Take back a merge request the owner dropped. Returns an error or None."""
    state = builder.read_state(job)
    back = [r for r in state.get("replaced", [])
            if r["name"] == name and r.get("dropped_by") == "owner"]
    if not back:
        return "no such merge request on this job"
    if any(r["name"] == name for r in state["repos"]):
        return f"{name} is already followed"
    for r in back:
        del r["dropped_by"]
    state["replaced"] = [r for r in state["replaced"] if r not in back]
    state["repos"].extend(back)
    write(job / "state.json", state)
    return None
