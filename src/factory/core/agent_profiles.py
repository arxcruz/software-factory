"""Agent profiles on disk: one env file per account in
~/.config/software-factory/profiles/ (never in git). Ported from
bin/profile.sh. Reading them for a run is factory's `profiles` module.

A project allows profiles in config.yaml:
    profiles: {default: <name>, allowed: [<name>]}
"""
import os
import re
import shlex
from pathlib import Path

from factory.core import paths
from factory.errors import FactoryError

NAME = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_-]*$")


def folder():
    return Path(os.environ.get("FACTORY_PROFILES_DIR") or Path.home() / ".config/software-factory/profiles")


def names():
    return sorted(p.stem for p in folder().glob("*.env") if p.is_file())


def _target(name):
    if not NAME.match(name or ""):
        raise FactoryError("profile names are letters, digits, '_' and '-', starting with a letter or digit")
    target = folder() / f"{name}.env"
    if target.exists():
        raise FactoryError(f"exists: {target}")
    return target


def _write(target, text):
    old = os.umask(0o077)  # profiles can hold credentials
    try:
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(text)
    finally:
        os.umask(old)


def create(name, agent="claude", config_dir="", model=""):
    """Write a new profile; returns its path. --config-dir is Claude's;
    opencode uses its stored logins and `--model provider/model`."""
    from factory import agents
    if agent not in agents.ADAPTERS:
        raise FactoryError(f"unknown agent '{agent}' (known: {', '.join(agents.ADAPTERS)})")
    if agent == "opencode" and "/" not in (model or ""):
        raise FactoryError("an opencode profile needs a model, provider/model")
    target = _target(name)
    lines = [f"FACTORY_AGENT_TYPE={shlex.quote(agent)}"]
    if config_dir:
        lines.append(f"export CLAUDE_CONFIG_DIR={shlex.quote(config_dir)}")
    if model:
        lines.append(f"FACTORY_MODEL={shlex.quote(model)}")
    _write(target, "\n".join(lines) + "\n")
    return target


def import_current(name):
    """A profile from this clone's agent.env."""
    target = _target(name)
    source = Path(os.environ.get("FACTORY_AGENT_ENV") or paths.factory_dir() / "agent.env")
    if not source.is_file():
        raise FactoryError(f"no {source}")
    _write(target, source.read_text())
    return target
