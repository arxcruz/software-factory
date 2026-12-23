"""The approval guard in every project: an agent never approves its own request."""
import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

from conftest import SRC
from factory import cli as cli_module
from factory.core import hub, projects, setup

ANSWERS = {"tracker": {"type": "local"}}


@pytest.fixture
def two(sandbox, monkeypatch):
    """Two projects, each with a job and a request waiting for the owner."""
    for key in ("FACTORY_DIR", "FACTORY_CONFIG", "JOBS_DIR"):
        sandbox.env.pop(key)
    sandbox.env["FACTORY_PROJECTS_FILE"] = str(sandbox.root / "projects.yaml")
    monkeypatch.setattr(os, "environ", dict(sandbox.env))
    monkeypatch.setattr(setup, "make_venv", lambda folder, say: False)
    sandbox.folders = {}
    for name in ("a", "b"):
        sandbox.folders[name] = projects.create(name, str(sandbox.root / name), answers=ANSWERS, say=lambda s: None)
    return sandbox


def waiting(cli, name):
    assert cli.python("--project", name, "create", "job", "T-1").rc == 0
    assert cli.python("--project", name, "request", "T-1", "spec:approve", "approve the spec").rc == 0


def status(folder):
    return json.loads((folder / "jobs" / ".decisions.json").read_text())["status"]


def test_error_an_agent_cannot_decide_in_a_project_chosen_by_the_flag(cli, two):
    waiting(cli, "a")
    r = cli.python("--project", "a", "decide", "1", "approved", env={"FACTORY_AGENT": "1"})
    assert r.rc == 1 and "owner's action" in r.err
    assert status(two.folders["a"]) == "pending"


def test_error_an_agent_cannot_decide_in_a_project_chosen_by_the_environment(cli, two):
    waiting(cli, "b")
    r = cli.python("decide", "1", "approved", env={"FACTORY_AGENT": "1", "FACTORY_PROJECT": "b"})
    assert r.rc == 1 and "owner's action" in r.err
    assert status(two.folders["b"]) == "pending"


def test_error_an_agent_cannot_decide_in_a_project_chosen_by_the_directory(cli, two, monkeypatch, capsys):
    waiting(cli, "a")
    monkeypatch.setattr(os, "environ", dict(two.env, FACTORY_AGENT="1"))
    monkeypatch.chdir(two.folders["a"] / "jobs")
    assert cli_module.main(["decide", "1", "approved"]) == 1
    assert "owner's action" in capsys.readouterr().err
    assert status(two.folders["a"]) == "pending"


def test_error_the_agent_marker_survives_choosing_a_project(cli, two):
    """--project exports FACTORY_DIR for the children; it must not drop FACTORY_AGENT."""
    waiting(cli, "a")
    for args in (("--project", "a"), ("--project", str(two.folders["a"]))):
        assert cli.python(*args, "decide", "1", "approved", env={"FACTORY_AGENT": "yes"}).rc == 1


def test_happy_the_owner_decides_in_one_project_and_the_other_is_untouched(cli, two):
    waiting(cli, "a")
    waiting(cli, "b")
    assert cli.python("--project", "a", "decide", "1", "approved").rc == 0
    assert status(two.folders["a"]) == "approved" and status(two.folders["b"]) == "pending"


def rules(folder):
    return json.loads((folder / ".claude" / "settings.json").read_text())["permissions"]["deny"]


def test_security_every_project_made_by_the_command_line_denies_deciding(two):
    assert len(setup.DENY_RULES) == 4
    for folder in two.folders.values():
        assert rules(folder) == list(setup.DENY_RULES)


def test_security_every_project_made_in_the_hub_denies_deciding(two):
    folder = hub.create_project({"name": "hubbed", "dir": "", "tracker": {"type": "local"}, "repos": []})
    assert rules(folder) == list(setup.DENY_RULES)


def test_security_an_adopted_project_keeps_its_own_settings_and_gains_the_rules(two):
    folder = two.root / "adopted"
    (folder / ".claude").mkdir(parents=True)
    (folder / "config.yaml").write_text("project: {name: adopted}\nrepos: []\n")
    (folder / ".claude" / "settings.json").write_text(json.dumps({
        "model": "x", "permissions": {"allow": ["Bash(ls)"], "deny": ["Bash(rm *)"]}}))
    projects.create("adopted", str(folder), say=lambda s: None)
    settings = json.loads((folder / ".claude" / "settings.json").read_text())
    assert settings["model"] == "x" and settings["permissions"]["allow"] == ["Bash(ls)"]
    assert settings["permissions"]["deny"] == ["Bash(rm *)", *setup.DENY_RULES]


def test_security_setup_for_a_project_restores_deleted_rules(cli, two):
    folder = two.folders["a"]
    (folder / ".claude" / "settings.json").write_text("{}")
    assert cli.python("--project", "a", "setup").rc == 0
    assert rules(folder) == list(setup.DENY_RULES)


@pytest.mark.parametrize("project_name", ["a", "b"])
def test_security_agents_the_runner_starts_carry_the_marker_in_every_project(two, project_name):
    """run_agent sets FACTORY_AGENT whatever the project: checked in a fresh process per project."""
    code = '''
import sys, pathlib, tempfile
from factory import runner
seen = {}
class Adapter:
    capabilities = ()
    def environment(self, env, scratch, **kw): return dict(env)
    def command(self, env, prompt, **kw): return ["true"]
    def parse(self, *a, **k): return {}
def popen(cmd, **kw):
    seen["env"] = kw["env"]
    raise RuntimeError("stop here")
runner.subprocess.Popen = popen
tmp = pathlib.Path(tempfile.mkdtemp()); (tmp / "runs").mkdir()
try:
    runner.run_agent(Adapter(), {"PATH": "/usr/bin"}, "p", tmp, tmp / "runs" / "x.jsonl", 5)
except Exception:
    pass
print(seen["env"]["FACTORY_AGENT"], runner.FACTORY_DIR)
'''
    env = dict(two.env, FACTORY_PROJECT=project_name, PYTHONPATH=str(SRC))
    p = subprocess.run([sys.executable, "-c", code], env=env, capture_output=True, text=True, cwd=two.root)
    assert p.returncode == 0, p.stderr
    marker, folder = p.stdout.split()
    assert marker == "1" and Path(folder).resolve() == two.folders[project_name].resolve()
