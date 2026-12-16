"""git, asked the way the factory asks it."""
from factory.core import proc


def git(path, *args, check=True, **kw):
    """`git -C path args...`. With check=False the CompletedProcess comes back whatever happened."""
    run = proc.check if check else proc.run
    return run(["git", "-C", path, *args], **kw)


def out(path, *args):
    """Trimmed stdout of a git command that must succeed."""
    return git(path, *args).stdout.strip()


def ok(path, *args):
    """Did the git command succeed?"""
    return git(path, *args, check=False).returncode == 0


def has_remote(path, name):
    return ok(path, "remote", "get-url", name)


def branch_exists(path, branch):
    return ok(path, "show-ref", "--verify", "--quiet", f"refs/heads/{branch}")


def current_branch(path):
    p = git(path, "branch", "--show-current", check=False)
    return p.stdout.strip() if p.returncode == 0 else ""


def dirty_count(path):
    return len([x for x in git(path, "status", "--porcelain", check=False).stdout.splitlines() if x])


def rebase_in_progress(path):
    p = git(path, "rev-parse", "--git-path", "rebase-merge", check=False)
    from pathlib import Path
    folder = Path(p.stdout.strip())
    if not folder.is_absolute():
        folder = Path(path) / folder
    return folder.is_dir()
