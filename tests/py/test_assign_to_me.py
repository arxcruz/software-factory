"""#51: a task that is not yours is assigned to you first (ask / auto / never), on every tracker."""
import json
import subprocess

import pytest

from factory import actions, runner, tracker, trackers
from factory.core import decisions as board


# ---------- the backends ----------

@pytest.fixture
def calls(monkeypatch):
    class Seen(list):
        answers = {}
    seen = Seen()
    answers = seen.answers = {}

    def run(cmd, capture_output, text, timeout):
        seen.append(cmd)
        body = next((v for k, v in answers.items() if cmd[4].startswith(k)), None)
        return subprocess.CompletedProcess(cmd, 0, json.dumps(body), "")
    monkeypatch.setattr("factory.trackers.forge.subprocess.run", run)
    return seen


def forge(kind):
    return {"tracker": {"type": kind, "repo": "o/r", "host": f"{kind}.example"}, "prefixes": {"label": "factory"}}


def test_happy_github_replaces_the_assignees_with_you(calls):
    calls.answers["user"] = {"login": "me"}
    tracker.assign_to_me(forge("github"), "issue-7")
    assert calls[-1][4:] == ["repos/o/r/issues/7", "-X", "PATCH", "-f", "assignees[]=me"]


def test_happy_gitlab_uses_your_user_id(calls):
    calls.answers["user"] = {"id": 42, "username": "me"}
    tracker.assign_to_me(forge("gitlab"), "issue-7")
    assert calls[-1][4:] == ["projects/o%2Fr/issues/7", "-X", "PUT", "-f", "assignee_ids[]=42"]


def test_error_gitlab_without_a_user_id_says_so(calls):
    calls.answers["user"] = {"username": "me"}
    with pytest.raises(trackers.TrackerError, match="user id"):
        tracker.assign_to_me(forge("gitlab"), "issue-7")


def test_error_github_refuses_a_bad_issue_id(calls):
    with pytest.raises(trackers.TrackerError, match="not an issue id"):
        tracker.assign_to_me(forge("github"), "PROJ-1")


@pytest.mark.parametrize("me,body", [({"accountId": "abc"}, {"accountId": "abc"}),
                                     ({"name": "bob"}, {"name": "bob"}),
                                     ({"key": "bobkey"}, {"name": "bobkey"})])
def test_happy_jira_sends_the_account_id_on_cloud_and_the_name_on_server(monkeypatch, me, body):
    from factory.trackers import jira
    sent = []
    monkeypatch.setattr(jira, "_get", lambda cfg, path: me if path == "/rest/api/2/myself" else {})
    monkeypatch.setattr(jira, "_call", lambda cfg, method, path, payload: sent.append((method, path, payload)))
    tracker.assign_to_me({"tracker": {"type": "jira"}}, "PROJ-9")
    assert sent == [("PUT", "/rest/api/2/issue/PROJ-9/assignee", body)]


def test_error_jira_without_a_user_says_so(monkeypatch):
    from factory.trackers import jira
    monkeypatch.setattr(jira, "_get", lambda cfg, path: {})
    with pytest.raises(trackers.TrackerError, match="Jira user"):
        tracker.assign_to_me({"tracker": {"type": "jira"}}, "PROJ-9")


def test_happy_local_tasks_are_always_yours(tmp_path):
    (tmp_path / "one.md").write_text("# One\n")
    cfg = {"tracker": {"type": "local", "dir": str(tmp_path)}, "prefixes": {"label": "factory"}}
    tracker.assign_to_me(cfg, "one")
    got = tracker.todos(cfg)[0]
    assert got["mine"] is True and got["assignee"] == ""


def test_error_a_backend_without_the_operation_refuses():
    class Plain(trackers.Backend):
        name = "plain"
    with pytest.raises(trackers.TrackerError, match="cannot be assigned"):
        Plain().assign_to_me({}, "x")


def test_happy_waiting_forge_tasks_say_who_has_them(calls):
    calls.answers["user"] = {"login": "me"}
    calls.answers["repos/o/r/issues?state=open&per_page=50&assignee=me"] = [
        {"number": 1, "title": "mine", "state": "open", "assignees": [{"login": "me"}]}]
    calls.answers["repos/o/r/issues?state=open&per_page=50&labels=factory%3Atodo"] = [
        {"number": 1, "title": "mine", "state": "open", "assignees": [{"login": "me"}]},
        {"number": 2, "title": "bobs", "state": "open", "assignees": [{"login": "bob"}, {"login": "eve"}]},
        {"number": 3, "title": "nobodys", "state": "open", "assignees": []}]
    got = {t["ticket"]: t for t in tracker.todos(forge("github"))}
    assert (got["issue-1"]["mine"], got["issue-1"]["assignee"]) == (True, "me")
    assert (got["issue-2"]["mine"], got["issue-2"]["assignee"]) == (False, "bob, eve")
    assert (got["issue-3"]["mine"], got["issue-3"]["assignee"]) == (False, "")
    assert "people" not in got["issue-2"]


# ---------- the runner ----------

@pytest.fixture
def world(tmp_path, monkeypatch):
    job = tmp_path / "jobs" / "issue-5"
    job.mkdir(parents=True)
    (job / "state.json").write_text(json.dumps({"phase": "fetch"}))
    log = []
    task = {"summary": "S", "status": "open", "assigned_to_me": False, "assignee": None, "markdown": "# S\n"}
    monkeypatch.setattr(runner.tracker, "task", lambda cfg, t: dict(task))
    monkeypatch.setattr(runner.tracker, "kind", lambda cfg: "github")
    monkeypatch.setattr(runner.tracker, "assign_to_me", lambda cfg, t: log.append(("assign", t)))
    monkeypatch.setattr(runner.tracker, "add_label", lambda cfg, t, l: log.append(("label", l)))
    monkeypatch.setattr(runner, "dash", lambda *a, **k: None)
    monkeypatch.setattr(actions.board, "request", lambda ticket, key, text: log.append(("card", text)) or "d1")
    monkeypatch.setattr(actions, "_decisions", lambda: {})
    monkeypatch.setattr(runner, "label", lambda cfg, name: f"factory:{name}")
    monkeypatch.setattr(runner, "job_phase", lambda job, phase, note: log.append(("phase", phase, note)))
    return job, task, log


def cfg_with(mode=None):
    return {"policy": {"tracker_assign": mode} if mode else {}, "prefixes": {"label": "factory"},
            "tracker": {"type": "github"}}


def read(job):
    return json.loads((job / "state.json").read_text())


def test_happy_the_default_asks_and_waits_in_the_fetch_phase(world):
    job, task, log = world
    assert runner.fetch(cfg_with(), job) is False
    assert ("card", "assign issue-5 to you (now assigned to nobody)") in log
    assert not any(e[0] in ("assign", "label") for e in log) and not any(e[0] == "phase" for e in log)
    assert read(job)["assignee"] == "" and read(job)["assigned_to_me"] is False
    # asking again does not raise a second card
    log.clear()
    assert runner.fetch(cfg_with(), job) is False and log == []


def test_happy_the_yes_assigns_and_carries_on(world, monkeypatch):
    job, task, log = world
    runner.fetch(cfg_with(), job)
    monkeypatch.setattr(actions, "_decisions", lambda: {"d1": {"id": "d1", "status": "approved"}})
    assert runner.fetch(cfg_with(), job) is True
    assert ("assign", "issue-5") in log
    # the next step is proposed as usual; the card also names the stage removal
    assert ("card", "add label: factory:in-progress (and remove factory:in-review, "
                    "factory:done if present)") in log
    assert read(job)["assigned_to_me"] is True and read(job)["assignee"] == "you"


def test_happy_the_no_stops_with_needs_human(world, monkeypatch):
    job, task, log = world
    runner.fetch(cfg_with(), job)
    monkeypatch.setattr(actions, "_decisions", lambda: {"d1": {"id": "d1", "status": "declined"}})
    assert runner.fetch(cfg_with(), job) is False
    assert ("phase", "needs-human", "the task is assigned to nobody, not to you (you said no)") in log
    assert ("assign", "issue-5") not in log


def test_happy_auto_assigns_without_asking_when_nobody_has_it(world):
    job, task, log = world
    assert runner.fetch(cfg_with("auto"), job) is True
    assert ("assign", "issue-5") in log and not any(e[0] == "card" and "assign" in e[1] for e in log)


def test_happy_never_keeps_the_old_stop(world):
    job, task, log = world
    assert runner.fetch(cfg_with("never"), job) is False
    assert any(e[0] == "phase" and "tracker_assign policy is never" in e[2] for e in log)
    assert ("assign", "issue-5") not in log


def test_happy_a_task_held_by_someone_else_always_asks_even_on_auto(world):
    job, task, log = world
    task["assignee"] = "Ana"
    assert runner.fetch(cfg_with("auto"), job) is False
    assert ("card", "issue-5 is assigned to Ana, not to you. Take it? This assigns it to you directly.") in log
    assert ("assign", "issue-5") not in log
    assert read(job)["assignee"] == "Ana"


def test_happy_a_task_that_is_already_yours_asks_nothing(world):
    job, task, log = world
    task["assigned_to_me"] = True
    assert runner.fetch(cfg_with(), job) is True
    assert not any(e[0] == "assign" or (e[0] == "card" and "assign" in e[1]) for e in log)


def test_error_a_tracker_that_refuses_stops_the_job_with_the_reason(world, monkeypatch):
    job, task, log = world
    def refuse(cfg, t):
        raise trackers.TrackerError("403")
    monkeypatch.setattr(runner.tracker, "assign_to_me", refuse)
    assert runner.fetch(cfg_with("auto"), job) is False
    assert any(e[0] == "phase" and "the tracker refused" in e[2] for e in log)


def test_happy_status_of_reads_the_action_or_none(tmp_path):
    assert actions.status_of(tmp_path, "assign:me") is None
    (tmp_path / "actions.json").write_text(json.dumps({"assign:me": {"status": "done"}}))
    assert actions.status_of(tmp_path, "assign:me") == "done" and actions.status_of(tmp_path, "x") is None


def test_happy_an_approved_assignment_updates_the_card_at_once(tmp_path, monkeypatch):
    """#58: the job state said 'assigned to nobody' until the next start."""
    job = tmp_path / "issue-5"
    job.mkdir()
    (job / "state.json").write_text(json.dumps({"phase": "fetch", "assignee": "", "assigned_to_me": False, "keep": 1}))
    (job / "actions.json").write_text(json.dumps({"assign:me": {"kind": "assign", "value": "nobody", "status": "approved"}}))
    monkeypatch.setattr(actions.tracker, "assign_to_me", lambda cfg, t: None)
    monkeypatch.setattr(actions, "_note", lambda *a: None)
    assert actions.execute({}, job) == []
    state = json.loads((job / "state.json").read_text())
    assert state["assignee"] == "you" and state["assigned_to_me"] is True and state["keep"] == 1
    assert actions.status_of(job, "assign:me") == "done"


def test_happy_the_refinement_label_has_a_neutral_name_and_the_old_one_still_counts(world, monkeypatch):
    from factory import runner as r
    assert r.label({"prefixes": {"label": "factory"}}, "needs-refinement") == "factory:needs-refinement"
    from factory.core import relabel
    got = []
    monkeypatch.setattr(tracker, "labels", lambda cfg, t: ["old:jira-refine", "old:todo"])
    monkeypatch.setattr(tracker, "add_label", lambda cfg, t, l: got.append(("add", l)))
    monkeypatch.setattr(tracker, "remove_label", lambda cfg, t, l: got.append(("rm", l)))
    relabel.rename({}, ["x"], "old", "new", lambda s: None)
    assert ("add", "new:needs-refinement") in got and ("rm", "old:jira-refine") in got and ("add", "new:todo") in got


@pytest.mark.parametrize("kind", ["refine-label", "unlabel"])
def test_happy_the_refine_label_setting_is_honoured_on_auto(world, kind):
    """The refine-label permission set to auto used to ask anyway (always_ask on the proposal)."""
    job, _task, log = world
    cfg = {"policy": {"tracker_refine_label": "auto"}}
    actions.propose(cfg, job, kind, kind, "factory:needs-refinement")
    assert actions.status_of(job, kind) == "approved" and not [c for c in log if c[0] == "card"]
    cfg = {"policy": {"tracker_refine_label": "ask"}}
    actions.propose(cfg, job, kind + "2", kind, "factory:needs-refinement")
    assert actions.status_of(job, kind + "2") == "waiting" and [c for c in log if c[0] == "card"]
