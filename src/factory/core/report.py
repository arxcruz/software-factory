"""File a factory problem as an issue on the factory's own project. Ported
from bin/bug.sh. The fixing agent must NOT self-fix: it records, a spec is
written, and the fix happens as its own reviewed change."""
import os
import sys
from pathlib import Path

from factory.core import config, paths, proc
from factory.errors import FactoryError


def _repo():
    repo = config.get("factory_issues.repo")
    env = paths.factory_dir() / ".env"
    if not repo and env.is_file():
        for line in env.read_text().splitlines():
            if line.startswith("FACTORY_GITLAB_PROJECT="):
                repo = line.split("=", 1)[1]
    return repo


def body_of(source, stdin):
    """'-' reads stdin, an existing file reads the file, anything else is the text."""
    if source == "-":
        return stdin().rstrip("\n")
    path = Path(source)
    if path.is_file():
        return path.read_text().rstrip("\n")
    return source


def file_issue(title, source="-", label="factory-bug", stdin=lambda: sys.stdin.read()):
    """Create the issue; returns the tool's output (it holds the issue's URL)."""
    host = config.get("factory_issues.host")
    repo = _repo()
    if not repo:
        raise FactoryError("bug: set factory_issues.repo in config.yaml")
    body = body_of(source, stdin)
    env = dict(os.environ)
    if config.get("factory_issues.type", "gitlab") == "github":
        if host:
            env["GH_HOST"] = host
        cmd = ["gh", "issue", "create", "--repo", repo, "--title", title, "--body", body, "--label", label]
        failure = "could not create issue (gh auth? does the label exist?)"
    else:
        if host:
            env["GITLAB_HOST"] = host
        cmd = ["glab", "issue", "create", "--repo", repo, "--title", title, "--description", body,
               "--label", label]
        failure = "could not create issue (glab auth?)"
    p = proc.run(cmd, env=env, input="")
    if p.returncode != 0:
        raise FactoryError(failure)
    return p.stdout + p.stderr
