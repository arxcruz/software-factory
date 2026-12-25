"""A started job: the runner records `started` when the spec agent begins, and a drop on To do clears it."""
import json
import threading

import pytest

from conftest import WebKey
from test_backlog import board  # noqa: F401  (the board fixture)


# ---- the runner records it ------------------------------------------------------------------

class Stop(Exception):
    pass


@pytest.fixture
def spec_step(tmp_path, monkeypatch):
    """A job folder and a `write_spec` that stops right after the profile check and the mark."""
    from factory import runner
    job = tmp_path / "issue-1"
    job.mkdir()
    (job / "state.json").write_text(json.dumps({"ticket": "issue-1", "phase": "fetch", "repos": []}))
    monkeypatch.setattr(runner, "refresh_clones", lambda cfg, j: (_ for _ in ()).throw(Stop()))
    return runner, job


def started_of(job):
    return json.loads((job / "state.json").read_text()).get("started")


def test_happy_the_spec_agent_starting_records_started_once(spec_step, monkeypatch):
    runner, job = spec_step
    monkeypatch.setattr(runner, "check_step_profile", lambda cfg, j, r, key: ("claude", "m", {}, None))
    with pytest.raises(Stop):
        runner.write_spec({}, job, None)
    first = started_of(job)
    assert first
    state = json.loads((job / "state.json").read_text())
    state["started"] = "2020-01-01T00:00:00Z"                                    # a revision keeps the first mark
    (job / "state.json").write_text(json.dumps(state))
    with pytest.raises(Stop):
        runner.write_spec({}, job, None, "change it")
    assert started_of(job) == "2020-01-01T00:00:00Z"


def test_error_a_spec_profile_that_cannot_be_used_records_nothing(spec_step, monkeypatch):
    runner, job = spec_step

    def bad(cfg, j, r, key):
        raise runner.FactoryError("no such profile")
    monkeypatch.setattr(runner, "check_step_profile", bad)
    with pytest.raises(runner.FactoryError):
        runner.write_spec({}, job, None)
    assert started_of(job) is None


def test_error_a_start_that_never_reaches_the_spec_records_nothing(tmp_path, monkeypatch):
    from factory import runner
    job = tmp_path / "issue-1"
    job.mkdir()
    (job / "state.json").write_text(json.dumps({"ticket": "issue-1", "phase": "fetch", "repos": []}))
    monkeypatch.setattr(runner.config, "load", lambda: {})
    monkeypatch.setattr(runner, "run_actions", lambda cfg, j, r=None: [])
    monkeypatch.setattr(runner, "dash", lambda *a: None)
    monkeypatch.setattr(runner, "check_step_profile", lambda *a: ("claude", "", {}, None))
    monkeypatch.setattr(runner, "refresh_clones", lambda cfg, j: (_ for _ in ()).throw(Stop()))
    monkeypatch.setattr(runner, "prepare", lambda cfg, j, r: ("claude", {}, None))
    for fetched in (False,):                                                     # held, or waiting for the assignment
        monkeypatch.setattr(runner, "fetch", lambda cfg, j, r: fetched)
        runner.start("issue-1", job, None)
        assert started_of(job) is None
    monkeypatch.setattr(runner, "fetch", lambda cfg, j, r: True)                 # claim only
    (job / "runner.json").write_text(json.dumps({"claim_only": True}))
    runner.start("issue-1", job, None)
    assert started_of(job) is None
    monkeypatch.setattr(runner, "prepare", lambda cfg, j, r: (_ for _ in ()).throw(runner.FactoryError("no job profile")))
    try:
        runner.start("issue-1", job, None)
    except (runner.FactoryError, SystemExit):
        pass
    assert started_of(job) is None


# ---- the drop on To do ----------------------------------------------------------------------

def post_phase(board, ticket, phase):
    srv = board.ThreadingHTTPServer(("127.0.0.1", 0), board.Handler)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    try:
        return WebKey(None).post(f"http://127.0.0.1:{srv.server_address[1]}/api/phase/{ticket}", {"phase": phase})
    finally:
        srv.shutdown()


@pytest.fixture
def started_job(board, monkeypatch):
    folder = board.JOBS_DIR / "issue-1"
    folder.mkdir()
    state = {"ticket": "issue-1", "phase": "spec", "created": "2026-01-01T00:00:00Z", "updated": "2026-01-01T00:00:00Z",
             "started": "2026-01-01T00:00:00Z", "repos": [{"name": "app"}]}
    (folder / "state.json").write_text(json.dumps(state))
    monkeypatch.setattr(board, "runner_active", lambda d: False)
    monkeypatch.setattr(board, "load_decisions", lambda: [])
    return board, folder


def test_happy_a_drop_on_to_do_puts_the_job_back_to_not_started(started_job):
    board, folder = started_job
    status, _ = post_phase(board, "issue-1", "fetch")
    state = json.loads((folder / "state.json").read_text())
    assert status == 200 and state["phase"] == "fetch" and "started" not in state


@pytest.mark.parametrize("why", ["running", "mr", "pending", "reviewing"])
def test_error_a_drop_on_to_do_is_refused_and_changes_nothing(started_job, monkeypatch, why):
    board, folder = started_job
    state = json.loads((folder / "state.json").read_text())
    decisions = []
    if why == "running":
        monkeypatch.setattr(board, "runner_active", lambda d: True)
    elif why == "mr":
        state["repos"][0]["mr"] = {"number": 4}
    else:
        decisions = [{"id": 1, "ticket": "issue-1", "action": "spec:approve", "status": why}]
    (folder / "state.json").write_text(json.dumps(state))
    monkeypatch.setattr(board, "load_decisions", lambda: decisions)
    before = (folder / "state.json").read_text()
    status, text = post_phase(board, "issue-1", "fetch")
    assert status == 409 and text.strip('"')
    assert (folder / "state.json").read_text() == before
    assert decisions == ([] if not decisions else [{"id": 1, "ticket": "issue-1", "action": "spec:approve", "status": why}])


@pytest.mark.parametrize("status_", ["approved", "declined"])
def test_happy_a_decided_spec_does_not_stop_the_drop(started_job, monkeypatch, status_):
    board, folder = started_job
    monkeypatch.setattr(board, "load_decisions", lambda: [{"id": 1, "ticket": "issue-1", "action": "spec:approve", "status": status_}])
    status, _ = post_phase(board, "issue-1", "fetch")
    assert status == 200 and "started" not in json.loads((folder / "state.json").read_text())
