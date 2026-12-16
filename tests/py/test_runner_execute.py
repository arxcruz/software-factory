"""factory.runner.execute: the frame around every agent stage (no agent is started)."""
import fcntl
import json

import pytest

from factory import runner
from factory.errors import FactoryError, UsageError


@pytest.fixture
def jobs(sandbox, monkeypatch):
    """The runner pointed at the sandbox: it reads its folders once, at import."""
    monkeypatch.setattr(runner, "JOBS_DIR", sandbox.jobs)
    monkeypatch.setattr(runner, "FACTORY_DIR", sandbox.root / "engine")
    for key in ("JOBS_DIR", "FACTORY_CONFIG", "FACTORY_PROFILES_DIR", "FACTORY_AGENT_ENV", "FACTORY_DIR"):
        monkeypatch.setenv(key, sandbox.env[key])
    return sandbox


def test_usage_a_ticket_is_required_except_for_a_build_link(jobs):
    with pytest.raises(UsageError, match="a ticket is required"):
        runner.execute("check")
    with pytest.raises(UsageError):
        runner.execute("rca")


def test_error_a_job_that_does_not_exist(jobs):
    with pytest.raises(FactoryError, match="runner: no such job: NOPE-1"):
        runner.execute("check", "NOPE-1")


@pytest.mark.parametrize("bad", ["../x", "a/b", ".."])
def test_error_a_ticket_cannot_leave_the_jobs_folder(jobs, bad):
    with pytest.raises(FactoryError, match="no such job"):
        runner.execute("start", bad)


def test_error_a_check_does_not_wait_for_a_run_in_progress(jobs):
    jobs.make_job("T-1")
    with open(jobs.job("T-1") / ".runner-lock", "w") as held:
        fcntl.flock(held, fcntl.LOCK_EX)
        with pytest.raises(FactoryError, match="runner: T-1 already has a run in progress"):
            runner.execute("check", "T-1")


def test_error_agent_and_curate_are_checked_before_anything_runs(jobs):
    jobs.make_job("T-1")
    with pytest.raises(UsageError, match="needs an agent's name"):
        runner.execute("agent", "T-1")
    with pytest.raises(UsageError, match="curate runs on the project"):
        runner.execute("curate", "T-1")


def test_error_retry_with_nothing_to_retry_says_so_and_notes_it_on_the_card(jobs):
    jobs.make_job("T-1")
    with pytest.raises(FactoryError, match="runner: nothing to retry for k"):
        runner.execute("retry", "T-1", key="k")
    events = [json.loads(x) for x in (jobs.job("T-1") / "events.jsonl").read_text().splitlines()]
    assert events[-1]["text"] == "retry failed: nothing to retry for k"


def test_error_preflight_without_a_profile_explains(jobs):
    jobs.make_job("T-1")
    with pytest.raises(FactoryError, match="runner: no profile configured"):
        runner.execute("preflight", "T-1")
    assert not (jobs.job("T-1") / "events.jsonl").exists()  # a preflight leaves no failure note


def test_happy_the_project_job_is_made_when_a_build_link_has_no_ticket(jobs, monkeypatch):
    seen = {}
    monkeypatch.setattr(runner, "rca", lambda ticket, job, profile, name, url: seen.update(ticket=ticket, url=url))
    assert runner.execute("rca", url="https://x/t/a/build/b") == 0
    assert seen == {"ticket": ".project", "url": "https://x/t/a/build/b"}
    assert json.loads((jobs.job(".project") / "state.json").read_text())["ticket"] == ".project"


def test_happy_a_successful_run_resets_the_failure_count(jobs, monkeypatch):
    jobs.make_job("T-1")
    (jobs.job("T-1") / "runner.json").write_text('{"failures": 2}')
    monkeypatch.setattr(runner, "chat", lambda *a: None)
    assert runner.execute("chat", "T-1") == 0
    assert json.loads((jobs.job("T-1") / "runner.json").read_text())["failures"] == 0


def test_error_a_failing_check_counts_toward_the_stop_after_repeated_failures(jobs, monkeypatch):
    jobs.make_job("T-1")

    def boom(*a):
        raise runner.RunnerError("the forge is down")
    monkeypatch.setattr(runner, "check", boom)
    for expected in (1, 2):
        with pytest.raises(FactoryError, match="runner: the forge is down"):
            runner.execute("check", "T-1")
        assert json.loads((jobs.job("T-1") / "runner.json").read_text())["failures"] == expected


def test_happy_the_job_lists_need_no_job(jobs, capsys):
    jobs.make_job("A-1", "build", summary="s")
    assert runner.execute("jobs") == 0
    assert capsys.readouterr().out == "A-1\tbuild\ts\t\n"


def test_main_turns_the_errors_into_exit_codes(jobs, monkeypatch, capsys):
    monkeypatch.setattr("sys.argv", ["runner", "check", "NOPE-1"])
    with pytest.raises(SystemExit) as e:
        runner.main()
    assert "no such job" in str(e.value.code)
    monkeypatch.setattr("sys.argv", ["runner", "check"])
    with pytest.raises(SystemExit) as e:
        runner.main()
    assert e.value.code == 2
