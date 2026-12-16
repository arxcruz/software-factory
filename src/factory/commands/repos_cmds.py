"""Repositories and worktrees: bring clones up to date, give each job a
worktree on its own branch, and take it away again."""
import os
import sys

from factory.core import sync, worktrees
from factory.registry import add_object, command


def _ticket_repo(parser):
    parser.add_argument("ticket", help="the job's ticket")
    parser.add_argument("repo", help="the repository's name")


@command("checkout", "Make sure a job has a worktree for a repository.", arguments=_ticket_repo)
def checkout(args):
    wt, created = worktrees.create(args.ticket, args.repo)
    print(wt if created else f"worktree exists: {wt}")


@command("release", "Drop a job's worktree for a repository (the branch stays).", arguments=_ticket_repo)
def release(args):
    from factory.core import config
    wt = worktrees.remove(args.ticket, args.repo)
    print(f"removed {wt} (branch {config.branch_for(args.ticket)} remains)")


def _worktrees_args(parser):
    parser.add_argument("ticket", help="the job's ticket")


@add_object("list", "worktrees", "A job's worktrees with branch and uncommitted files.", _worktrees_args)
def list_worktrees(args):
    for name, branch, dirty in worktrees.listing(args.ticket):
        print(f"{name}  branch={branch}  dirty-files={dirty}")


def _sync_args(parser):
    parser.add_argument("paths", nargs="*", help="repository paths (default: the factory and every configured repo)")


@command("sync", "Update repository clones and job worktrees from their remotes.", arguments=_sync_args)
def sync_repos(args):
    if os.environ.get("CONFIG"):  # the old script's override of the config file
        os.environ["FACTORY_CONFIG"] = os.environ["CONFIG"]
    ok = sync.run(args.paths, lambda s: print(s), lambda s: print(s, file=sys.stderr))
    return 0 if ok else 1


def _clone_args(parser):
    parser.add_argument("repo", nargs="?", help="just this repository (default: all configured)")


@command("clone", "Clone the configured repositories, or bring existing clones up to date.", arguments=_clone_args)
def clone(args):
    from factory.core import clone as cloning
    cloning.run(args.repo, lambda s: print(s), lambda s: print(s, file=sys.stderr))


def _verify_args(parser):
    _ticket_repo(parser)


@command("verify", "Check a job's changes in one repository (YAML, lint, the repo's own checks).",
         arguments=_verify_args)
def verify(args):
    from factory.core import verify as gate
    return 0 if gate.run(args.ticket, args.repo, lambda s: print(s)) else 1
