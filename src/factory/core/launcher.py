"""The sandbox launchers: the program put in front of every agent, and of every repository check
(the same one unless `agent.checks_launcher` names another), so neither runs directly on the
owner's machine. Shared by the runner (agents) and the gate
(checks), which must not import each other."""
import os
import shlex
from pathlib import Path

from factory import config
from factory.errors import FactoryError


def _agent_section():
    try:
        return config.load().get("agent") or {}
    except Exception:  # no config.yaml here (a test, a fresh engine): no sandbox settings
        return {}


def _split(text, what):
    try:
        words = shlex.split(text)
    except ValueError as e:
        raise FactoryError(f"{what} is not a valid command line: {e}")
    # a relative program is one the factory ships (bin/sandbox-macos): the folder a command
    # runs in changes, so it cannot mean anything else
    if words and "/" in words[0] and not os.path.isabs(words[0]):
        words[0] = str(Path(__file__).resolve().parents[3] / words[0])
    return words


def command():
    """The launcher for agents as a list; empty (the default) means run directly.
    `FACTORY_AGENT_LAUNCHER` or `agent.launcher` in config.yaml, for example `openshell run --`:
    the command to run inside is appended to it."""
    text = os.environ.get("FACTORY_AGENT_LAUNCHER")
    if not text:
        text = str(_agent_section().get("launcher") or "")
    return _split(text, "agent launcher")


def checks_command():
    """The launcher for a repository's checks: `FACTORY_CHECKS_LAUNCHER` or `agent.checks_launcher`,
    else the agents' own (`command()`). A separate one lets the checks run in a sandbox the agent
    cannot use, such as macOS's sandbox-exec, which allows no network."""
    text = os.environ.get("FACTORY_CHECKS_LAUNCHER")
    if not text:
        text = str(_agent_section().get("checks_launcher") or "")
    return _split(text, "checks launcher") if text else command()


def checks_must_be_sandboxed():
    """`agent.sandbox_checks: required` refuses to run a repository's checks without a launcher.
    Off by default: without a launcher the checks run on this machine as the owner."""
    return str(_agent_section().get("sandbox_checks") or "").strip() == "required"
