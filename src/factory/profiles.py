"""Agent profiles: which agent, environment and model a run uses.

A profile is a shell file in ~/.config/software-factory/profiles/<name>.env
(outside the repo). The project lists which ones it may use:

    profiles: {default: work, allowed: [work, opencode]}

`profiles.spec: <name>` (one of the allowed) is the profile that writes the spec, instead
of the job's; the build, fixes, triage and chat keep the job's profile.
`profiles.spec_review: <name>` (one of the allowed) is the profile the spec reviewer
uses instead of the job's.

A project without that section uses the older factory/agent.env.
"""
import os
import subprocess
from pathlib import Path

ENGINE = Path(__file__).resolve().parents[2]
# Inherited agent settings are dropped before a profile is loaded, so a
# run never picks up the account of the shell that started the dashboard.
SCRUB = ("ANTHROPIC_", "CLAUDE", "OPENCODE", "FACTORY_AGENT", "FACTORY_MODEL")


class ProfileError(Exception):
    pass


def profiles_dir():
    return Path(os.environ.get("FACTORY_PROFILES_DIR")
                or Path.home() / ".config/software-factory/profiles")


def legacy_env():
    return Path(os.environ.get("FACTORY_AGENT_ENV") or ENGINE / "agent.env")


def resolve(cfg, requested=None):
    """Return (name, file) for the profile this run may use."""
    section = cfg.get("profiles") or {}
    default = section.get("default")
    allowed = section.get("allowed") or ([default] if default else [])
    name = requested or default
    if not allowed:
        if requested:
            raise ProfileError("config.yaml has no profiles section; "
                               "add profiles.default and profiles.allowed")
        if legacy_env().is_file():
            return "agent.env", legacy_env()
        raise ProfileError("no profile configured: choose an agent for this project (hub: "
                           "settings, Agent accounts), or run factory create profile <name>, "
                           "then factory edit project <project> --set profiles.default=<name> "
                           "--set profiles.allowed=<name>")
    if name not in allowed:
        raise ProfileError(f"profile '{name}' is not allowed for this project "
                           f"(allowed: {', '.join(allowed)})")
    path = profiles_dir() / f"{name}.env"
    if not path.is_file():
        raise ProfileError(f"profile '{name}' has no file at {path}")
    return name, path


def environment(path):
    """The environment for a run: ambient minus agent settings, plus the file."""
    clean = {k: v for k, v in os.environ.items() if not k.startswith(SCRUB)}
    r = subprocess.run(
        ["bash", "-c", 'set -a; source "$1" >&2 || exit 1; env -0', "profile", str(path)],
        env=clean, capture_output=True)
    if r.returncode != 0:
        raise ProfileError(f"could not load {path}")
    pairs = (item.split("=", 1) for item in r.stdout.decode(errors="replace").split("\0"))
    return dict(p for p in pairs if len(p) == 2)
