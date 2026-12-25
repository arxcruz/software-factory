"""profiles.spec: the spec writer may have a profile of its own; nothing else changes with it."""
import json
import sys

import pytest
import yaml

sys.path.insert(0, str(__import__("pathlib").Path(__file__).resolve().parents[2] / "src"))

from factory.core import project_config
from test_cmd_edit import made


@pytest.fixture
def own(sandbox, monkeypatch, tmp_path):
    from factory import runner
    for k, v in sandbox.env.items():
        if k in ("JOBS_DIR", "FACTORY_DIR", "FACTORY_CONFIG", "HOME"):
            monkeypatch.setenv(k, v)
    folder = tmp_path / "profiles"
    folder.mkdir()
    monkeypatch.setenv("FACTORY_PROFILES_DIR", str(folder))
    home = tmp_path / "home"
    (home / ".claude").mkdir(parents=True)
    monkeypatch.setenv("HOME", str(home))
    (folder / "work.env").write_text("FACTORY_MODEL=small\n")
    (folder / "strong.env").write_text("FACTORY_MODEL=big\n")
    (folder / "weird.env").write_text("FACTORY_AGENT_TYPE=nonesuch\n")
    sandbox.make_job("T-1")
    job = sandbox.jobs / "T-1"
    (job / "ticket.md").write_text("# T-1\nadd a thing\n")
    (job / "runner.json").write_text(json.dumps({"profile": "work"}))
    notes, seen, clones, adapters = [], [], [], []
    monkeypatch.setattr(runner, "dash", lambda *a: notes.append(a))
    monkeypatch.setattr(runner.pack, "prompt", lambda name, cfg=None: "prompt")
    monkeypatch.setattr(runner, "refresh_clones", lambda cfg, j: clones.append(1) or {})
    monkeypatch.setattr(runner, "other_jobs", lambda j: "")

    def fake(adapter, env, prompt, cwd, log, timeout, permissions="read_only", **options):
        seen.append(env.get("FACTORY_MODEL"))
        adapters.append(adapter)
        raise runner.RunnerError("stop here")           # nothing after the agent is under test
    monkeypatch.setattr(runner, "run_agent", fake)

    def cfg(spec=None, allowed=("work", "strong", "weird", "gone")):
        return {"repos": [], "profiles": dict({"default": "work", "allowed": list(allowed)}, **({"spec": spec} if spec else {}))}
    return type("O", (), {"runner": runner, "job": job, "notes": notes, "seen": seen, "adapters": adapters, "clones": clones, "cfg": staticmethod(cfg)})()


def attempt(o, cfg, requested=None, feedback=""):
    with pytest.raises(o.runner.RunnerError) as e:
        o.runner.write_spec(cfg, o.job, requested, feedback)
    return str(e.value)


@pytest.mark.parametrize("feedback,answers", [("", False), ("The spec reviewer asked for these changes:\n- x", False),
                                              ("make it shorter", False), ("", True)])
def test_happy_the_spec_is_written_with_its_own_profile_and_the_activity_names_it(own, feedback, answers):
    if answers:
        (own.job / "answers.json").write_text("[]")
    assert attempt(own, own.cfg("strong"), None, feedback) == "stop here"
    assert own.seen == ["big"]
    assert [type(a) for a in own.adapters] == [type(own.runner.agents.get("claude"))]
    assert any("spec agent is reading the task and repos (strong, big)" in a[-1] for a in own.notes)
    assert json.loads((own.job / "runner.json").read_text()) == {"profile": "work"}


def test_happy_without_the_setting_the_jobs_profile_writes_it(own):
    attempt(own, own.cfg())
    assert own.seen == ["small"]
    assert any("(work, small)" in a[-1] for a in own.notes)


def test_happy_the_build_keeps_the_jobs_profile(own):
    assert own.runner.prepare(own.cfg("strong"), own.job, None)[0] == "work"


@pytest.mark.parametrize("name,why", [("gone", "has no file"), ("elsewhere", "not allowed"), ("weird", "unknown agent 'nonesuch'")])
def test_unhappy_an_unusable_profile_starts_nothing_and_changes_nothing(own, name, why):
    (own.job / "spec.md").write_text("the old spec\n")
    said = attempt(own, own.cfg(name))
    assert f"profile '{name}'" in said and why in said
    assert own.seen == [] and own.clones == [], "no agent, no fallback to the job's profile"
    assert (own.job / "spec.md").read_text() == "the old spec\n"
    assert not (own.job / "questions.json").exists()


def test_unhappy_the_reason_holds_no_secret(own, monkeypatch):
    folder = __import__("pathlib").Path(__import__("os").environ["FACTORY_PROFILES_DIR"])
    (folder / "strong.env").write_text("FACTORY_MODEL=big\nSECRET_TOKEN=sk-secret-123456\n")
    (own.job / "spec.md").write_text("the old spec\n")

    def leak(*a, **k):
        raise ValueError("bad value sk-secret-123456")
    monkeypatch.setattr(type(own.runner.agents.get("claude")), "environment", leak)
    said = attempt(own, own.cfg("strong"))
    assert "sk-secret-123456" not in said and "***" in said
    assert "profile 'strong': bad value ***" in said
    assert own.seen == [] and own.clones == []
    assert (own.job / "spec.md").read_text() == "the old spec\n"


def test_happy_the_review_still_runs_when_writer_and_reviewer_share_a_profile(own, monkeypatch):
    runner, calls = own.runner, []
    cfg = dict(own.cfg("strong"), policy={"spec_review": "auto"})
    cfg["profiles"]["spec_review"] = "strong"
    monkeypatch.setattr(runner, "write_spec", lambda *a, **k: None)
    monkeypatch.setattr(runner, "spec_decision", lambda job: {"id": "d1", "status": "pending"})
    monkeypatch.setattr(runner.board, "set_reviewing", lambda *a: None)
    monkeypatch.setattr(runner, "review_spec", lambda *a: calls.append(a) or None)
    assert runner.write_and_review(cfg, own.job, None) is False
    assert len(calls) == 1


def test_happy_retry_works_once_the_profile_is_corrected(own):
    attempt(own, own.cfg("gone"))
    assert own.seen == []
    attempt(own, own.cfg("strong"))
    assert own.seen == ["big"]


def test_happy_validation_accepts_and_rejects(sandbox):
    ok = project_config._profiles([], {"profiles": {"default": "work", "allowed": ["work", "strong"], "spec": "strong"}})
    assert ok["spec"] == "strong"
    assert "spec" not in project_config._profiles([], {"profiles": {"default": "work", "spec": ""}})
    problems = []
    project_config._profiles(problems, {"profiles": {"default": "work", "spec": "ghost"}})
    assert "profiles.spec: 'ghost' is not in profiles.allowed" in problems[0]
    problems = []
    project_config._profiles(problems, {"profiles": {"default": "work", "spec": ["a"]}})
    assert "not a profile name" in problems[0]


def test_happy_set_and_clear_from_the_command_line(cli, sandbox, monkeypatch):
    folder = made(sandbox, monkeypatch)
    section = lambda: yaml.safe_load((folder / "config.yaml").read_text()).get("profiles")
    assert cli.python("edit", "project", "a", "--set", "profiles.default=work", "--set", "profiles.allowed=work,strong").rc == 0
    assert cli.python("edit", "project", "a", "--set", "profiles.spec=strong").rc == 0
    assert section() == {"default": "work", "allowed": ["work", "strong"], "spec": "strong"}
    assert cli.python("edit", "project", "a", "--set", "profiles.spec_review=strong").rc == 0
    assert section()["spec"] == "strong"
    assert cli.python("edit", "project", "a", "--set", "profiles.spec=").rc == 0
    assert section() == {"default": "work", "allowed": ["work", "strong"], "spec_review": "strong"}
