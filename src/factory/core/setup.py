"""Install the factory into its parent workspace (the folder holding
factory/). Idempotent: safe to run again. Ported from bin/setup.sh.

It prepares the shared venv, writes config.yaml and project.md (both ignored
by git), links the /factory skill into <workspace>/.claude/, and adds the
rules that keep a session from approving on the owner's behalf to
<workspace>/.claude/settings.json (other settings are kept; it never touches
settings.local.json).
"""
import json
import os
import subprocess
import sys
from pathlib import Path

from factory.core import paths, proc
from factory.errors import FactoryError

DENY_RULES = ("Bash(*dash.sh decide*)", "Bash(*factory decide*)", "Bash(*factory key*)",
              "Bash(*factory allow*)", "Bash(*factory remove job*)")
OLD_AGENT_LINKS = ("factory-builder", "factory-intake", "factory-reviewer")


def workspace():
    return paths.factory_dir().parent


def make_venv(folder, say):
    """The shared venv (pyyaml and yamllint). Returns True when it was created."""
    if (folder / "bin" / "python").exists() and os.access(folder / "bin" / "python", os.X_OK):
        say("venv exists")
        return False
    subprocess.run([sys.executable, "-m", "venv", str(folder)], check=True)
    subprocess.run([str(folder / "bin" / "pip"), "install", "--quiet", "--upgrade", "pip", "pyyaml", "yamllint"], check=True)
    say("venv created")
    return True


def _env():
    """The wizard runs under the venv's python, which needs to find this package."""
    return dict(os.environ, PYTHONPATH=str(paths.ENGINE / "src") + os.pathsep + os.environ.get("PYTHONPATH", ""))


def configure(mode, interactive, say, warn):
    """config.yaml: write it with the wizard, or say how."""
    config = paths.factory_dir() / "config.yaml"
    venv_python = (paths.factory_dir() if paths.project_source()[1] in ("engine", "FACTORY_DIR")
                   else paths.ENGINE) / ".venv" / "bin" / "python"
    wizard = [str(venv_python), "-m", "factory.setup_wizard"]
    if mode in ("import", "configure"):
        code = proc.stream([*wizard, mode], env=_env())
        if code != 0:
            raise FactoryError(f"the setup wizard stopped ({mode})", code=code)
    elif config.is_file():
        say("config.yaml exists (--configure to change it)")
    elif interactive:
        code = proc.stream([*wizard, "configure"], env=_env())
        if code != 0:
            raise FactoryError("the setup wizard stopped (configure)", code=code)
    else:
        warn("no config.yaml — run bin/setup.sh from a terminal")


def link_skill(say, folder=None, source=None):
    """Link the /factory skill into <folder>/.claude (default: the workspace)."""
    claude = (folder or workspace()) / ".claude"
    (claude / "skills").mkdir(parents=True, exist_ok=True)
    (claude / "agents").mkdir(parents=True, exist_ok=True)
    link = claude / "skills" / "factory"
    if link.is_symlink() or link.exists():
        link.unlink()
    link.symlink_to((source or paths.factory_dir()) / ".claude" / "skills" / "factory")
    for agent in OLD_AGENT_LINKS:  # older installs linked sub-agents that no longer exist
        for name in (agent, f"{agent}.md"):
            (claude / "agents" / name).unlink(missing_ok=True)
    say("linked: /factory skill")


def add_deny_rules(folder=None):
    """Merge the approval rules into settings.json; never clobber the rest."""
    path = (folder or workspace()) / ".claude" / "settings.json"
    settings = {}
    if path.exists():
        try:
            settings = json.loads(path.read_text())
        except ValueError:
            raise FactoryError(f"refusing: {path} is not valid JSON")
    deny = settings.setdefault("permissions", {}).setdefault("deny", [])
    for rule in DENY_RULES:  # a session must never approve on the owner's behalf
        if rule not in deny:
            deny.append(rule)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(settings, indent=2) + "\n")


TOOLS = (("git", "git"), ("gh or glab", ("gh", "glab")), ("claude or opencode", ("claude", "opencode")))


def check_tools(warn):
    """Say which of the programs the factory drives are missing (never fatal)."""
    import shutil
    for label, names in TOOLS:
        names = (names,) if isinstance(names, str) else names
        if not any(shutil.which(n) for n in names):
            warn(f"missing: {label} (the factory needs it to work on a project)")


def run(mode, interactive, say, warn):
    """Prepare the engine; then, for a single clone that is its own project,
    its config, skill link and approval rules as always.

    With projects registered, the engine is prepared for all of them. A project
    chosen by --project, FACTORY_PROJECT or the current directory is set up
    too; with none chosen, `factory create project` is the next step."""
    folder, where = paths.project_source()
    legacy = where in ("engine", "FACTORY_DIR")
    venv = (paths.factory_dir() if legacy else paths.ENGINE) / ".venv"
    if legacy:
        say(f"workspace: {workspace()}")
    make_venv(venv, say)
    check_tools(warn)
    # With projects registered, a bare engine has nothing of its own to set up. A clone that keeps
    # its own config.yaml (the single-clone layout), or was asked for --configure/--import, does.
    if where == "engine" and paths.registered_projects() and not mode and not paths.config_file().is_file():
        say("done. next: factory create project <name> --dir <directory>")
        return
    configure(mode, interactive, say, warn)
    if legacy:
        link_skill(say)
        add_deny_rules()
        say("done. next: factory clone, then /factory run <TICKET>")
    else:
        link_skill(say, folder, paths.ENGINE)
        add_deny_rules(folder)
        say(f"project: {folder}\ndone. next: factory --project {folder.name} clone")
