"""Settings that belong to the factory itself, not to a project.

Today that is `factory_issues`: where bugs and improvements in the factory are
filed. It lives in `~/.config/software-factory/config.yaml` (next to the agent
profiles), is set once per machine and works from any directory. Without it,
issues go to the factory's own GitHub project.

A project's `config.yaml` (or the old `.env` of the clone) that still names a
`factory_issues` repository keeps working as an override.
"""
import os
from pathlib import Path

from factory.core import config, paths

DEFAULT_ISSUES = {"type": "github", "host": "github.com", "repo": "arxcruz/software-factory"}


def path():
    return Path(os.environ.get("FACTORY_ENGINE_CONFIG") or Path.home() / ".config/software-factory/config.yaml")


def _read():
    file = path()
    if not file.is_file():
        return {}
    import yaml
    data = yaml.safe_load(file.read_text())
    return data if isinstance(data, dict) else {}


def _project_override():
    """The issues repository a project (or an old .env) still names, else None."""
    entry = config.load().get("factory_issues")
    entry = dict(entry) if isinstance(entry, dict) else {}
    env = paths.factory_dir() / ".env"
    if not entry.get("repo") and env.is_file():
        for line in env.read_text().splitlines():
            if line.startswith("FACTORY_GITLAB_PROJECT="):
                entry["repo"] = line.split("=", 1)[1]
    if not entry.get("repo"):
        return None
    return {"type": entry.get("type") or "gitlab", "host": entry.get("host") or "", "repo": entry["repo"]}


def issues_source():
    """(settings, where they came from: "project", "engine" or "default")."""
    override = _project_override()
    if override:
        return override, "project"
    data = _read()
    if "factory_issues" not in data:
        return dict(DEFAULT_ISSUES), "default"
    entry = data["factory_issues"] if isinstance(data["factory_issues"], dict) else {}
    kind = entry.get("type") or "github"
    host = entry.get("host")
    if host is None:
        host = "github.com" if kind == "github" else ""
    # an empty repo turns factory issues off
    return {"type": kind, "host": host, "repo": entry.get("repo") or ""}, "engine"


def issues():
    return issues_source()[0]
