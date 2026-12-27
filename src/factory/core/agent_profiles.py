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


# the two lines of a profile the hub reads and changes; the rest (credentials, a config folder) is left alone
SETTING = re.compile(r"^\s*(?:export\s+)?(FACTORY_AGENT_TYPE|FACTORY_MODEL)=(.*)$")


def _path(name):
    if not NAME.match(name or ""):
        raise FactoryError("profile names are letters, digits, '_' and '-', starting with a letter or digit")
    path = folder() / f"{name}.env"
    if not path.is_file():
        raise FactoryError(f"no profile named '{name}'", code=404)
    return path


def _value(raw):
    try:
        words = shlex.split(raw, comments=True)
    except ValueError:
        return raw.strip()
    return words[0] if words else ""


def details(name):
    """{agent, model} of a profile, read from its file without running it. A model set some other way
    (a value built by the shell) reads as it is written."""
    found = {}
    for line in _path(name).read_text().splitlines():
        match = SETTING.match(line)
        if match:
            found[match.group(1)] = _value(match.group(2))
    return {"agent": found.get("FACTORY_AGENT_TYPE", "claude"), "model": found.get("FACTORY_MODEL", "")}


def set_model(name, model):
    """Set the model a profile's runs use; "" takes it out (the agent's default). Only the model line
    changes. Every project that uses the profile gets it."""
    path = _path(name)
    model = (model or "").strip()
    if "\n" in model or "\r" in model:
        raise FactoryError("a model is one line")
    if details(name)["agent"] == "opencode" and "/" not in model:
        raise FactoryError("an opencode profile needs a model, provider/model")
    lines = [line for line in path.read_text().splitlines()
             if not (SETTING.match(line) and SETTING.match(line).group(1) == "FACTORY_MODEL")]
    if model:
        lines.append(f"FACTORY_MODEL={shlex.quote(model)}")
    _write(path, "\n".join(lines) + "\n")


USER_ROLES = ("default", "spec", "spec_review", "review")


def users(name):
    """[(project, [roles])] for every registered project whose settings use the profile. A project whose
    config cannot be read is listed with the role "could not be read" (nothing of its text is kept)."""
    import yaml
    found = []
    for project, directory in sorted(paths.registered_projects().items()):
        try:
            data = yaml.safe_load((Path(directory) / "config.yaml").read_text()) or {}
        except Exception:
            found.append((project, ["could not be read"]))
            continue
        section = data.get("profiles") if isinstance(data, dict) else None
        if not isinstance(section, dict):
            continue
        roles = [r for r in USER_ROLES if section.get(r) == name]
        allowed = section.get("allowed")
        if isinstance(allowed, list) and name in allowed:
            roles.insert(1 if roles[:1] == ["default"] else 0, "allowed")
        if roles:
            found.append((project, roles))
    return found


def remove(name):
    """Delete the profile's own entry, <name>.env, and nothing else. A symlink loses only the link.
    Refused while a registered project's settings use the profile. Returns the (unresolved) path."""
    if not NAME.match(name or ""):
        raise FactoryError("profile names are letters, digits, '_' and '-', starting with a letter or digit")
    path = folder() / f"{name}.env"
    if path.parent.resolve() != folder().resolve():
        raise FactoryError("profile names are letters, digits, '_' and '-', starting with a letter or digit")
    if not (path.is_symlink() or path.is_file()):
        if path.exists():
            raise FactoryError(f"{path} is not a profile file")
        raise FactoryError(f"no profile named '{name}'", code=404)
    using = users(name)
    if using:
        parts = [f"{p} (could not be read)" if roles == ["could not be read"] else f"{p} ({', '.join(roles)})"
                 for p, roles in using]
        raise FactoryError(f"profile '{name}' is used by: {', '.join(parts)}; change those projects' settings first")
    path.unlink()
    return path


def import_current(name):
    """A profile from this clone's agent.env."""
    target = _target(name)
    source = Path(os.environ.get("FACTORY_AGENT_ENV") or paths.factory_dir() / "agent.env")
    if not source.is_file():
        raise FactoryError(f"no {source}")
    _write(target, source.read_text())
    return target
