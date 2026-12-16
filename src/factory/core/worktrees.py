"""A job's worktrees: one per repository, on the job's branch. Ported from
bin/worktree.sh."""
from pathlib import Path

from factory.core import config, gitx, paths, proc
from factory.errors import FactoryError


def worktree_path(ticket, repo):
    return paths.job_dir(ticket) / "worktrees" / repo


def _update_clone(clone, base):
    """Bring a clone up to date before branching from it: forks rebase onto
    upstream and push, plain clones pull."""
    if gitx.has_remote(clone, "upstream"):
        gitx.git(clone, "fetch", "--all", "--prune")
        gitx.git(clone, "checkout", base)
        gitx.git(clone, "rebase", f"upstream/{base}", base)
        gitx.git(clone, "push")
    else:
        gitx.git(clone, "pull", "--ff-only")


def create(ticket, repo):
    """Make sure the repo's worktree exists for the job. Returns (path, created)."""
    src = paths.repos_dir() / repo
    branch = config.branch_for(ticket)
    base = config.repo_field(repo, "default_branch", "main")
    wt = worktree_path(ticket, repo)
    if not (src / ".git").is_dir():
        raise FactoryError(f"repo {repo} not found in {paths.repos_dir()} — run factory clone {repo} first")
    if wt.is_dir():
        return wt, False
    _update_clone(src, base)
    wt.parent.mkdir(parents=True, exist_ok=True)
    if gitx.branch_exists(src, branch):
        gitx.git(src, "worktree", "add", wt, branch)
    else:
        gitx.git(src, "worktree", "add", "-b", branch, wt, base)
    return wt, True


def listing(ticket):
    """(name, branch, dirty file count) for each worktree of the job."""
    folder = paths.job_dir(ticket) / "worktrees"
    out = []
    for wt in sorted(folder.glob("*/")) if folder.is_dir() else []:
        if wt.is_dir():
            out.append((wt.name, gitx.current_branch(wt), gitx.dirty_count(wt)))
    return out


def remove(ticket, repo):
    """Drop the worktree (the branch stays). Returns its path."""
    wt = worktree_path(ticket, repo)
    if not wt.is_dir():
        raise FactoryError("no such worktree")
    gitx.git(paths.repos_dir() / repo, "worktree", "remove", "--force", wt)
    return wt
