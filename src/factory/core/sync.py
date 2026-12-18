"""Refresh repo main branches and job worktrees from their remotes. Ported
from bin/update.sh.

Per repo: a fork (it has an `upstream` remote) fetches, rebases its main
branch on upstream and pushes (unless policy.sync_fork is never); a plain
clone fetches origin and rebases. Then every job worktree on a factory branch
of that repo is rebased onto the same ref. A conflicted worktree is LEFT in
progress for the owner.
"""
from pathlib import Path

from factory.core import config, gitx, paths
from factory.core.jsonio import read_json


class Report:
    def __init__(self, say, complain):
        self.say, self.complain, self.failed = say, complain, False

    def ok(self, line):
        self.say(line)

    def fail(self, line):
        self.complain(line)
        self.failed = True


def targets(given):
    if given:
        return [Path(p) for p in given]
    # the project directory only when it is itself a clone (a single-clone install); a project
    # directory made by `factory create project` is not a repository
    found = [paths.factory_dir()] if (paths.factory_dir() / ".git").exists() else []
    if paths.config_file().is_file():
        for name in config.repo_names():
            found.append(paths.repo_dir(name))
    return found


def _quiet(path, *args):
    return gitx.git(path, *args, check=False).returncode == 0


def _advance_base(repo, ref, base):
    """Bring the local `base` branch up to `ref` without leaving the branch the
    clone is on (`git rebase ref base` would check `base` out). Returns True on
    success. When another branch is checked out, `base` only fast-forwards."""
    if gitx.current_branch(repo) == base:
        return _quiet(repo, "rebase", ref)
    if _quiet(repo, "merge-base", "--is-ancestor", ref, base):
        return True  # already contains ref
    if not _quiet(repo, "merge-base", "--is-ancestor", base, ref):
        return False  # diverged: needs a real rebase, which needs the checkout
    return _quiet(repo, "update-ref", f"refs/heads/{base}", ref)


def update_worktrees(repo, ref, report):
    name = repo.name
    prefix = config.get("prefixes.branch")
    jobs = paths.jobs_dir()
    pattern = [*jobs.glob(f"*/worktrees/{name}"), *jobs.glob(f"*/worktrees/{name}~*")]
    for wt in sorted(pattern):
        if not wt.is_dir():
            continue
        branch = gitx.current_branch(wt)
        state = read_json(wt.parent.parent / "state.json", {}) or {}
        recorded = next((r.get("branch") for r in state.get("repos") or [] if r.get("name") == wt.name), "")
        if not branch:
            continue
        if not (branch == recorded or (prefix and branch.startswith(prefix))):
            continue
        if _quiet(wt, "rebase", ref):
            report.ok(f"OK       worktree {wt}: {branch} rebased on {ref}")
        elif gitx.rebase_in_progress(wt):
            report.fail(f"CONFLICT worktree {wt}: rebase onto {ref} left in progress — "
                        "resolve, then git rebase --continue")
        else:
            report.fail(f"FAIL     worktree {wt}: rebase onto {ref} failed "
                        "(dirty tree or other error — not in progress)")


def update_repo(repo, report):
    base = config.repo_field(repo.name, "default_branch", "main")
    if not (repo / ".git").exists():
        report.complain(f"SKIP     {repo}: not a git checkout (not cloned yet? run: factory clone)")
        return
    if gitx.has_remote(repo, "upstream"):
        ref = f"upstream/{base}"
        if not _quiet(repo, "fetch", "--all", "--quiet"):
            return report.fail(f"FAIL     {repo}: fetch failed")
        if not _advance_base(repo, ref, base):
            return report.fail(f"FAIL     {repo}: rebase {base} onto {ref} failed (conflict?)")
        if config.get("policy.sync_fork") == "never":
            report.ok(f"OK       {repo}: {base} rebased on {ref}, not pushed (sync_fork is never)")
        elif not _quiet(repo, "push", "--quiet", "origin", base):
            return report.fail(f"FAIL     {repo}: push origin {base} failed")
        else:
            report.ok(f"OK       {repo}: {base} rebased on {ref}, pushed to origin")
    else:
        ref = f"origin/{base}"
        if not _quiet(repo, "fetch", "origin", "--quiet"):
            return report.fail(f"FAIL     {repo}: fetch failed")
        if not _advance_base(repo, ref, base):
            return report.fail(f"FAIL     {repo}: rebase {base} onto {ref} failed (conflict?)")
        report.ok(f"OK       {repo}: {base} rebased on {ref}")
    update_worktrees(repo, ref, report)


def run(given, say, complain):
    """Update every target; returns True when nothing failed."""
    report = Report(say, complain)
    for repo in targets(given):
        update_repo(repo, report)
    return not report.failed
