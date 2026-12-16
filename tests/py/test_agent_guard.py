"""An agent must never approve its own request: three layers keep it so."""
import json
import subprocess
import sys
from pathlib import Path

from conftest import ROOT


def test_agents_are_started_with_the_agent_marker(monkeypatch, tmp_path):
    sys.path.insert(0, str(ROOT / "bin" / "lib"))
    import runner

    seen = {}

    class Adapter:
        capabilities = ()

        def environment(self, env, scratch, **kw):
            return dict(env)

        def command(self, env, prompt, **kw):
            return ["true"]

        def parse(self, *a, **k):
            return {}

    class Boom(Exception):
        pass

    def fake_popen(cmd, **kw):
        seen["env"] = kw["env"]
        raise Boom

    monkeypatch.setattr(runner.subprocess, "Popen", fake_popen)
    (tmp_path / "runs").mkdir()
    try:
        runner.run_agent(Adapter(), {"PATH": "/usr/bin"}, "p", tmp_path, tmp_path / "runs" / "x.jsonl", 5)
    except Boom:
        pass
    except Exception:
        pass
    assert seen["env"]["FACTORY_AGENT"] == "1"


def test_the_project_denies_both_ways_of_deciding():
    deny = json.loads((ROOT / ".claude" / "settings.json").read_text())["permissions"]["deny"]
    assert "Bash(*dash.sh decide*)" in deny and "Bash(*factory decide*)" in deny


def test_setup_writes_both_rules_into_a_workspace():
    text = (ROOT / "src" / "factory" / "core" / "setup.py").read_text()
    assert "Bash(*dash.sh decide*)" in text and "Bash(*factory decide*)" in text


def test_the_command_refuses_for_an_agent(cli, sandbox):
    sandbox.make_job("T-1")
    cli.python("request", "T-1", "a", "d")
    r = cli.python("decide", "1", "approved", env={"FACTORY_AGENT": "1"})
    assert r.rc == 1 and "owner's action" in r.err
    assert json.loads((sandbox.jobs / ".decisions.json").read_text())["status"] == "pending"
