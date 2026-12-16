"""File a factory problem as an issue on the factory's own project. Ported
from bin/bug.sh. The fixing agent must NOT self-fix: it records, a spec is
written, and the fix happens as its own reviewed change."""
import os
import sys
from pathlib import Path

from factory.core import engine_config, proc
from factory.errors import FactoryError

LABEL_HELP = {"factory-bug": "Something is broken in the factory",
              "factory-improvement": "Something the factory lacks or does badly"}


def body_of(source, stdin):
    """'-' reads stdin, an existing file reads the file, anything else is the text."""
    if source == "-":
        return stdin().rstrip("\n")
    path = Path(source)
    if path.is_file():
        return path.read_text().rstrip("\n")
    return source


def file_issue(title, source="-", label="factory-bug", stdin=lambda: sys.stdin.read()):
    """Create the issue; returns the tool's output (it holds the issue's URL).
    The repository comes from the engine config, not from the project."""
    settings, where = engine_config.issues_source()
    host, repo = settings["host"], settings["repo"]
    if not repo:
        raise FactoryError("bug: set factory_issues.repo in ~/.config/software-factory/config.yaml")
    if where == "project":
        print("warning: factory_issues in this project's config.yaml is deprecated; "
              f"move it to {engine_config.path()}", file=sys.stderr)
    body = body_of(source, stdin)
    env = dict(os.environ)
    if settings["type"] == "github":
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
    if p.returncode != 0 and settings["type"] == "github":
        # A fresh repository has no such label yet: make it and try once more.
        made = proc.run(["gh", "label", "create", label, "--repo", repo, "--description",
                         LABEL_HELP.get(label, "")], env=env, input="")
        if made.returncode == 0:
            p = proc.run(cmd, env=env, input="")
    if p.returncode != 0:
        raise FactoryError(failure)
    return p.stdout + p.stderr
