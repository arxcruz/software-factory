"""The sandbox launcher: the program put in front of every agent, and of every repository check,
so neither runs directly on the owner's machine. Shared by the runner (agents) and the gate
(checks), which must not import each other."""
import os
import shlex

from factory import config
from factory.errors import FactoryError


def _agent_section():
    try:
        return config.load().get("agent") or {}
    except Exception:  # no config.yaml here (a test, a fresh engine): no sandbox settings
        return {}


def command():
    """The launcher as a list; empty (the default) means run directly. `FACTORY_AGENT_LAUNCHER`
    or `agent.launcher` in config.yaml, for example `openshell run --`: the command to run inside
    is appended to it."""
    text = os.environ.get("FACTORY_AGENT_LAUNCHER")
    if not text:
        text = str(_agent_section().get("launcher") or "")
    try:
        return shlex.split(text)
    except ValueError as e:
        raise FactoryError(f"agent launcher is not a valid command line: {e}")


def checks_must_be_sandboxed():
    """`agent.sandbox_checks: required` refuses to run a repository's checks without a launcher.
    Off by default: without a launcher the checks run on this machine as the owner."""
    return str(_agent_section().get("sandbox_checks") or "").strip() == "required"
