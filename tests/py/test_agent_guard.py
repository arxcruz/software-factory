"""An agent must never approve its own request: three layers keep it so."""
import json
import subprocess
import sys
from pathlib import Path

from conftest import ROOT
from test_cmd_setup import engine  # noqa: F401  (the workspace fixture)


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


KEY_RULE = "Bash(*factory key*)"


def test_the_key_command_is_denied_to_a_claude_session():
    from factory.core import setup
    assert KEY_RULE in setup.DENY_RULES
    assert KEY_RULE in json.loads((ROOT / ".claude" / "settings.json").read_text())["permissions"]["deny"]


def test_setup_gives_a_workspace_the_key_rule(cli, sandbox, engine):
    assert cli.python("setup").rc == 0
    deny = json.loads((sandbox.root / ".claude" / "settings.json").read_text())["permissions"]["deny"]
    assert deny.count(KEY_RULE) == 1


def test_setup_adds_the_key_rule_to_a_settings_file_that_lacks_it(cli, sandbox, engine):
    settings = sandbox.root / ".claude" / "settings.json"
    settings.parent.mkdir(parents=True, exist_ok=True)
    settings.write_text(json.dumps({"permissions": {"deny": ["Bash(rm *)", "Bash(*factory decide*)"]}}))
    assert cli.python("setup").rc == 0 and cli.python("setup").rc == 0
    deny = json.loads(settings.read_text())["permissions"]["deny"]
    assert deny[:2] == ["Bash(rm *)", "Bash(*factory decide*)"] and deny.count(KEY_RULE) == 1


ALLOW_RULE = "Bash(*factory allow*)"


def test_the_allow_command_is_denied_to_a_claude_session():
    from factory.core import setup
    assert setup.DENY_RULES == ("Bash(*dash.sh decide*)", "Bash(*factory decide*)", KEY_RULE, ALLOW_RULE,
                                REMOVE_JOB_RULE)
    assert ALLOW_RULE in json.loads((ROOT / ".claude" / "settings.json").read_text())["permissions"]["deny"]


REMOVE_JOB_RULE = "Bash(*factory remove job*)"


def test_the_remove_job_command_is_denied_to_a_claude_session_and_refuses_an_agent(cli, sandbox):
    from factory.core import setup
    assert REMOVE_JOB_RULE in setup.DENY_RULES
    assert REMOVE_JOB_RULE in json.loads((ROOT / ".claude" / "settings.json").read_text())["permissions"]["deny"]
    r = cli.python("remove", "job", "T-1", env={"FACTORY_AGENT": "1"})
    assert r.rc == 1 and "owner's action" in (r.err + r.out)


def test_setup_gives_a_workspace_the_allow_rule(cli, sandbox, engine):
    assert cli.python("setup").rc == 0 and cli.python("setup").rc == 0
    deny = json.loads((sandbox.root / ".claude" / "settings.json").read_text())["permissions"]["deny"]
    assert deny.count(ALLOW_RULE) == 1


def test_allow_refuses_for_an_agent(cli, sandbox):
    sandbox.make_job("T-1")
    r = cli.python("allow", "T-1", "app", "comment", "1", "0" * 64, env={"FACTORY_AGENT": "1"})
    assert r.rc == 1 and "owner's action" in r.err
    assert not (sandbox.jobs / ".held").exists()


def test_the_command_refuses_for_an_agent(cli, sandbox):
    sandbox.make_job("T-1")
    cli.python("request", "T-1", "a", "d")
    r = cli.python("decide", "1", "approved", env={"FACTORY_AGENT": "1"})
    assert r.rc == 1 and "owner's action" in r.err
    assert json.loads((sandbox.jobs / ".decisions.json").read_text())["status"] == "pending"
