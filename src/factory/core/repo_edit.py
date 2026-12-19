"""Changing a project's repositories after it was made.

The list in config.yaml is set as a whole by the settings. Around that write this module keeps the
clones in step: a new repository is cloned first (so a wrong address stops the edit before anything is
written), a changed address or fork/upstream is applied to the existing clone's remotes afterwards, and
a removed repository leaves its clone and every worktree alone. A repository that a job in progress
still has in its scope cannot be removed.
"""
import json
import subprocess
from pathlib import Path

from factory.core import projects
from factory.errors import FactoryError


def _git(clone, *args):
    return subprocess.run(["git", "-C", str(clone), *args], capture_output=True, text=True)


def jobs_using(folder, name):
    """The tasks of the project whose job is not finished and has this repository in its scope."""
    found = []
    jobs = Path(folder) / "jobs"
    for state in sorted(jobs.glob("*/state.json")) if jobs.is_dir() else []:
        try:
            data = json.loads(state.read_text())
        except (OSError, ValueError):
            continue
        if data.get("phase") != "done" and any(r.get("name") == name for r in data.get("repos") or []):
            found.append(state.parent.name)
    return found


def prepare(folder, before, after, say):
    """Before the write: refuse what is not allowed and clone what is new. Returns the clones this made."""
    old = {r["name"]: r for r in before}
    names = {r["name"] for r in after}
    for name in old:
        if name not in names:
            busy = jobs_using(folder, name)
            if busy:
                raise FactoryError(f"repo {name}: cannot be removed while {', '.join(busy)} still uses it "
                                   "(finish or drop that job first)")
    added = [r for r in after if r["name"] not in old]
    return projects.clone_repos(folder, say, repos=added) if added else []


def finish(folder, before, after, say):
    """After the write: make each existing clone's remotes say what the config now says."""
    old = {r["name"]: r for r in before}
    for r in after:
        was = old.get(r["name"])
        if was is None:
            continue
        clone = projects.clone_dir(folder, r)
        if not (clone / ".git").exists():
            continue
        origin, upstream = r.get("origin") or "", r.get("upstream") or ""
        if origin and origin != (was.get("origin") or ""):
            _git(clone, "remote", "set-url", "origin", "--", origin)
            say(f"{r['name']}: origin is now {origin}")
        if upstream != (was.get("upstream") or ""):
            have = _git(clone, "remote", "get-url", "upstream").returncode == 0
            if upstream and have:
                _git(clone, "remote", "set-url", "upstream", "--", upstream)
            elif upstream:
                _git(clone, "remote", "add", "upstream", "--", upstream)
            elif have:
                _git(clone, "remote", "remove", "upstream")
            say(f"{r['name']}: " + (f"upstream is now {upstream}" if upstream else "no upstream: its own repository now"))
