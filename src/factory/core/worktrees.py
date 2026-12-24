"""A job's worktrees: one per repository, on the job's branch. Ported from
bin/worktree.sh."""
import contextlib
import fcntl
import os
import time
from pathlib import Path

from factory.core import config, gitx, paths, proc
from factory.errors import FactoryError

CREATE_LOCK_WAIT = 120      # seconds `create` waits for another job's update of the same clone
REFRESH_LOCK_WAIT = 60      # seconds the read-only refresh waits before it leaves the clone alone
REFRESH_GIT_TIMEOUT = 60    # seconds each git command of the refresh may take


def worktree_path(ticket, repo):
    return paths.job_dir(ticket) / "worktrees" / repo


@contextlib.contextmanager
def clone_lock(clone, timeout=CREATE_LOCK_WAIT):
    """Hold the clone's update lock (a flock on a file inside .git, never part of the working tree; the
    system drops it if the process dies). Yields True when it was obtained, False when it was not
    obtained within `timeout` seconds or cannot be made."""
    folder = Path(clone) / ".git"
    fd = None
    try:
        if folder.is_dir():
            fd = os.open(folder / "factory-update.lock", os.O_RDWR | os.O_CREAT, 0o644)
    except OSError:
        fd = None
    got = False
    try:
        if fd is not None:
            deadline = time.monotonic() + timeout
            while True:
                try:
                    fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
                    got = True
                    break
                except OSError:
                    if time.monotonic() >= deadline:
                        break
                    time.sleep(0.05)
        yield got
    finally:
        if fd is not None:
            if got:
                fcntl.flock(fd, fcntl.LOCK_UN)
            os.close(fd)


def _refresh_env(clone):
    """The environment of the refresh's git calls: no prompts, and ssh never asks anything (unless the
    user chose their own ssh command, in the environment or in git's config)."""
    env = dict(os.environ, GIT_TERMINAL_PROMPT="0")
    if not env.get("GIT_SSH_COMMAND"):
        p = gitx.git(clone, "config", "--get", "core.sshCommand", check=False,
                     env=env, timeout=REFRESH_GIT_TIMEOUT)
        if not p.stdout.strip():
            env["GIT_SSH_COMMAND"] = "ssh -o BatchMode=yes"
    return env


def refresh_clone(repo_cfg, base):
    """Bring the clone up to the remote's default branch before an agent reads it, without ever
    disturbing it: fetch, then fast-forward only. Nothing is pushed, rebased, reset or checked out.
    Returns (head commit or None, warning or None); never raises. A warning says why the clone may be
    out of date; the clone is then left exactly as it was."""
    head = None
    try:
        clone = paths.repo_dir(repo_cfg["name"])
        if not (clone / ".git").exists():
            return None, "it is not cloned (or its folder is missing)"
        with clone_lock(clone, REFRESH_LOCK_WAIT) as got:
            env = _refresh_env(clone) if got else dict(os.environ)

            def g(*args):
                return gitx.git(clone, *args, check=False, env=env, timeout=REFRESH_GIT_TIMEOUT)

            def sha(ref):
                p = g("rev-parse", "--verify", "--quiet", ref + "^{commit}")
                return p.stdout.strip() if p.returncode == 0 else None
            head = sha("HEAD")
            if not got:
                return head, "another update of the clone did not finish in time"
            for marker in ("rebase-merge", "rebase-apply", "MERGE_HEAD", "CHERRY_PICK_HEAD"):
                path = g("rev-parse", "--git-path", marker).stdout.strip()
                path = Path(path) if Path(path).is_absolute() else clone / path
                if path.exists():
                    return head, "a rebase or merge is in progress in the clone"
            branch = g("branch", "--show-current").stdout.strip()
            if branch != base:
                return head, f"the clone is on '{branch or 'no branch'}', not on {base}"
            if [x for x in g("status", "--porcelain").stdout.splitlines() if x]:
                return head, "the clone has uncommitted changes"
            remotes = ["origin"] + (["upstream"] if g("remote", "get-url", "upstream").returncode == 0 else [])
            for remote in remotes:
                p = g("fetch", remote)
                if p.returncode != 0:
                    return head, f"fetching {remote} failed: {(p.stderr or p.stdout).strip()[:200]}"
            target = remotes[-1]
            theirs = sha(f"refs/remotes/{target}/{base}")
            if not theirs or not head:
                return head, f"there is no {target}/{base} to update from"
            if head == theirs or g("merge-base", "--is-ancestor", theirs, head).returncode == 0:
                return head, None           # up to date, or only ahead of the remote
            if g("merge-base", "--is-ancestor", head, theirs).returncode != 0:
                return head, f"{base} has diverged from {target}/{base}"
            p = g("merge", "--ff-only", theirs)
            if p.returncode != 0:
                return head, f"could not fast-forward {base}: {(p.stderr or p.stdout).strip()[:200]}"
            return sha("HEAD") or head, None
    except Exception as e:     # a refresh never stops the agent
        return head, f"could not be updated: {str(e)[:200]}"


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
    src = paths.repo_dir(repo)
    branch = config.branch_for(ticket)
    base = config.repo_field(repo, "default_branch", "main")
    wt = worktree_path(ticket, repo)
    if not (src / ".git").is_dir():
        raise FactoryError(f"repo {repo} not found in {src} — run factory clone {repo} first")
    if wt.is_dir():
        return wt, False
    # if the lock is not obtained in time we go on as before (no new way to fail): the update is
    # what it always was, only now it normally waits its turn behind other jobs' updates
    with clone_lock(src, CREATE_LOCK_WAIT):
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
    gitx.git(paths.repo_dir(repo), "worktree", "remove", "--force", wt)
    return wt
