"""Clone the configured repositories and keep them current. Ported from
bootstrap.sh.

A repo with an `upstream` is a fork: it has `origin` (the owner's fork, the
push target) and `upstream` (where merge requests are reviewed). A missing
clone is made; an existing one is updated.
"""
import os
import sys

from factory.core import config, gitx, paths, proc
from factory.errors import FactoryError


def _offer_fork(name, upstream, forge, host, say):
    """After a failed clone: offer to create the fork. Only when asked on a terminal."""
    if not sys.stdin.isatty():
        return False
    answer = input(f">> {name}: clone failed. Create the fork of {upstream} now? [y/N]: ")
    if answer.strip().lower() != "y":
        return False
    path = upstream[:-4] if upstream.endswith(".git") else upstream
    path = path.split("://", 1)[-1]
    if host and host in path:
        path = path.split(host, 1)[1]
    path = path.lstrip(":/")
    if forge == "github":
        return proc.stream(["gh", "repo", "fork", path, "--clone=false"]) == 0
    return proc.stream(["glab", "repo", "fork", path, "--clone=false"],
                       env=dict(os.environ, GITLAB_HOST=host)) == 0


def _git(path, *args):
    if proc.stream(["git", "-C", path, *args]) != 0:
        raise FactoryError(f"git {' '.join(map(str, args))} failed in {path}")


def run(only, say, warn):
    """Clone or update every configured repo (or just `only`)."""
    if not paths.config_file().is_file():
        raise FactoryError("no config.yaml — run bin/setup.sh first")
    names = config.repo_names()
    if only and only not in names:
        raise FactoryError(f"no such repo in config.yaml: {only}")
    for name in names:
        if only and name != only:
            continue
        origin = config.repo_field(name, "origin")
        upstream = config.repo_field(name, "upstream")
        base = config.repo_field(name, "default_branch", "main")
        dest = paths.factory_dir() / config.repo_field(name, "path")
        dest.parent.mkdir(parents=True, exist_ok=True)
        if not (dest / ".git").is_dir():
            say(f">> {name}: cloning")
            if proc.stream(["git", "clone", origin, dest]) != 0:
                forked = upstream and _offer_fork(name, upstream, config.repo_field(name, "forge"),
                                                  config.repo_field(name, "host"), say)
                if not (forked and proc.stream(["git", "clone", origin, dest]) == 0):
                    warn(f">> {name}: skipped (could not clone {origin})")
                    continue
            if upstream:
                gitx.git(dest, "remote", "add", "upstream", upstream)
        if upstream:
            say(f">> {name}: updating fork (fetch, rebase upstream/{base}, push)")
            _git(dest, "fetch", "--all", "--prune")
            _git(dest, "checkout", base)
            _git(dest, "rebase", f"upstream/{base}", base)
            if config.get("policy.sync_fork") == "never":
                say(f">> {name}: not pushed (sync_fork is never)")
            else:
                _git(dest, "push")
        else:
            say(f">> {name}: updating (pull)")
            _git(dest, "pull", "--ff-only")
    say("Done.")
