"""factory setup: install the factory into its workspace."""
import json
import os
import subprocess

import pytest

from factory.core import setup as setup_core


@pytest.fixture
def engine(sandbox):
    """An engine folder inside a workspace, with a venv already there."""
    engine = sandbox.root / "engine"
    python = engine / ".venv" / "bin" / "python"
    python.parent.mkdir(parents=True)
    python.write_text("#!/bin/sh\n")
    python.chmod(0o755)
    (engine / ".claude" / "skills" / "factory").mkdir(parents=True)
    (engine / "config.yaml").write_text("project: {owner: t}\n")
    return engine


def claude(sandbox):
    return sandbox.root / ".claude"


def test_usage_the_two_modes_are_exclusive(cli):
    assert cli.python("setup", "--import", "--configure").rc == 2
    assert cli.python("setup", "--bogus").rc == 2


def test_happy_links_the_skill_and_adds_the_approval_rules(cli, sandbox, engine):
    r = cli.python("setup")
    assert r.rc == 0
    assert r.out.splitlines() == [f"workspace: {sandbox.root}", "venv exists",
                                  "config.yaml exists (--configure to change it)",
                                  "linked: /factory skill", "done. next: factory clone, then /factory run <TICKET>"]
    link = claude(sandbox) / "skills" / "factory"
    assert link.is_symlink() and os.readlink(link) == str(engine / ".claude" / "skills" / "factory")
    deny = json.loads((claude(sandbox) / "settings.json").read_text())["permissions"]["deny"]
    assert deny == ["Bash(*dash.sh decide*)", "Bash(*factory decide*)", "Bash(*factory key*)",
                    "Bash(*factory allow*)", "Bash(*factory remove job*)"]


def test_happy_it_can_be_run_again_and_keeps_other_settings(cli, sandbox, engine):
    claude(sandbox).mkdir()
    (claude(sandbox) / "settings.json").write_text(json.dumps({
        "model": "x", "permissions": {"allow": ["Bash(ls)"], "deny": ["Bash(rm *)"]}}))
    cli.python("setup")
    cli.python("setup")
    st = json.loads((claude(sandbox) / "settings.json").read_text())
    assert st["model"] == "x" and st["permissions"]["allow"] == ["Bash(ls)"]
    assert st["permissions"]["deny"] == ["Bash(rm *)", "Bash(*dash.sh decide*)", "Bash(*factory decide*)",
                                      "Bash(*factory key*)", "Bash(*factory allow*)", "Bash(*factory remove job*)"]


def test_happy_older_sub_agent_links_are_removed(cli, sandbox, engine):
    agents = claude(sandbox) / "agents"
    agents.mkdir(parents=True)
    for name in ("factory-builder", "factory-intake.md", "mine"):
        (agents / name).write_text("x")
    cli.python("setup")
    assert sorted(p.name for p in agents.iterdir()) == ["mine"]


def test_happy_without_a_config_it_says_how_to_make_one(cli, sandbox, engine):
    (engine / "config.yaml").unlink()
    r = cli.python("setup")
    assert r.rc == 0 and "no config.yaml — run bin/setup.sh from a terminal" in r.err


def test_error_settings_that_are_not_json_are_not_overwritten(cli, sandbox, engine):
    claude(sandbox).mkdir()
    (claude(sandbox) / "settings.json").write_text("{not json")
    r = cli.python("setup")
    assert r.rc == 1 and "is not valid JSON" in r.err
    assert (claude(sandbox) / "settings.json").read_text() == "{not json"


@pytest.mark.parametrize("flag,mode", [("--configure", "configure"), ("--import", "import")])
def test_happy_the_wizard_runs_for_its_modes(sandbox, engine, monkeypatch, flag, mode):
    from factory.cli import main
    from factory.core import proc
    seen = []
    monkeypatch.setattr(proc, "stream", lambda cmd, **kw: seen.append([str(c) for c in cmd]) or 0)
    monkeypatch.setenv("FACTORY_DIR", str(engine))
    assert main(["setup", flag]) == 0
    assert seen[0][0].endswith(".venv/bin/python") and seen[0][1:3] == ["-m", "factory.setup_wizard"] and seen[0][3] == mode


def test_error_a_wizard_that_stops_stops_the_setup(sandbox, engine, monkeypatch):
    from factory.cli import main
    from factory.core import proc
    monkeypatch.setattr(proc, "stream", lambda cmd, **kw: 3)
    monkeypatch.setenv("FACTORY_DIR", str(engine))
    assert main(["setup", "--configure"]) == 3
    assert not (claude(sandbox) / "skills" / "factory").exists()


def test_happy_a_missing_venv_is_made_with_the_packages(sandbox, monkeypatch, tmp_path):
    calls = []
    monkeypatch.setattr(subprocess, "run", lambda cmd, **kw: calls.append([str(c) for c in cmd]) or None)
    said = []
    assert setup_core.make_venv(tmp_path / "v", said.append) is True
    assert calls[0][1:4] == ["-m", "venv", str(tmp_path / "v")]
    assert calls[1][-2:] == ["pyyaml", "yamllint"] and said == ["venv created"]


def test_parity_with_the_script(cli, sandbox, engine):
    import shutil
    from conftest import ROOT
    a = subprocess.run([str(ROOT / "tests" / "legacy" / "setup.sh")], env=sandbox.env, capture_output=True, text=True)
    shutil.rmtree(claude(sandbox))
    b = cli.python("setup")
    # the last line names the next step, which is a command now
    assert a.returncode == b.rc == 0 and a.stdout.splitlines()[:-1] == b.out.splitlines()[:-1]
    assert json.loads((claude(sandbox) / "settings.json").read_text())["permissions"]["deny"][-1] == "Bash(*factory remove job*)"
