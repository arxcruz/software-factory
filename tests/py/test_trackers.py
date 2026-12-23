"""Trackers are backends found in a registry (issue #34): a new type needs nothing outside its module."""
import json
import subprocess

import pytest

from factory import actions, tracker, trackers
from factory.core import project_config
from factory.trackers import Backend, TrackerError, register


@pytest.fixture
def cfg(tmp_path):
    return {"tracker": {"type": "local", "dir": str(tmp_path)}, "prefixes": {"label": "factory"}}


def test_happy_the_four_built_in_types_are_registered_in_the_offered_order():
    assert trackers.types()[:4] == ("local", "github", "gitlab", "jira")


def test_happy_a_new_type_needs_only_its_own_module(monkeypatch, cfg):
    class Memo(Backend):
        name = "memo"
        id_pattern = r"memo-[0-9]+"

        def __init__(self):
            self.said = []

        def validate(self, problems, section):
            if not section.get("where"):
                problems.append("tracker.where: required for memo")

        def task(self, cfg, ticket):
            return {"summary": "s", "status": "open", "assigned_to_me": True, "assignee": None,
                    "markdown": f"# {ticket}\n"}

        def todos(self, cfg):
            return [{"ticket": "memo-1", "summary": "one", "project": "m", "status": "open", "matched": "assigned"}]

        def comment(self, cfg, ticket, text):
            self.said.append((ticket, text))

        def url_template(self, cfg):
            return "https://memo/{n}"

    monkeypatch.setitem(trackers.REGISTRY, "memo", Memo())
    memo = {"tracker": {"type": "memo"}}
    assert tracker.valid_id(memo, "memo-3") and not tracker.valid_id(memo, "memo-x")
    assert tracker.task(memo, "memo-3")["markdown"] == "# memo-3\n"
    assert tracker.todos(memo)[0]["ticket"] == "memo-1"
    tracker.comment(memo, "memo-3", "hi")
    assert trackers.REGISTRY["memo"].said == [("memo-3", "hi")]
    assert tracker.transition(memo, "memo-3", "done") is None       # the base does nothing
    assert tracker.url_template(memo) == "https://memo/{n}"
    with pytest.raises(TrackerError, match="memo tasks cannot be closed"):
        tracker.close(memo, "memo-3", "Closed")                      # never a silent success
    with pytest.raises(TrackerError, match="no story points"):
        tracker.set_points(memo, "memo-3", 3)
    # the wizard and the settings accept it, and ask it to check its own fields
    assert project_config.build_config({"project": {"name": "p"}, "tracker": {"type": "memo", "where": "x"}})["tracker"]["type"] == "memo"
    with pytest.raises(project_config.InvalidAnswers) as e:
        project_config.build_config({"project": {"name": "p"}, "tracker": {"type": "memo"}})
    assert "tracker.where: required for memo" in str(e.value)


def test_error_an_unknown_type_says_what_is_known(cfg):
    cfg["tracker"]["type"] = "nope"
    with pytest.raises(TrackerError, match="unknown tracker type: nope"):
        tracker.task(cfg, "x")
    assert tracker.valid_id(cfg, "x") is False and tracker.url_template(cfg) == ""


# ---- local ------------------------------------------------------------------------------

def test_happy_local_lists_reads_and_logs(cfg, tmp_path):
    (tmp_path / "fix-it.md").write_text("# Fix it\nbody\n")
    (tmp_path / "fix-it.log.md").write_text("old\n")
    assert [t["ticket"] for t in tracker.todos(cfg)] == ["fix-it"]
    assert tracker.task(cfg, "fix-it")["summary"] == "Fix it"
    tracker.comment(cfg, "fix-it", "noted")
    tracker.add_label(cfg, "fix-it", "a")
    tracker.remove_label(cfg, "fix-it", "a")
    log = (tmp_path / "fix-it.log.md").read_text()
    assert "noted" in log and "label: a" in log and "label removed: a" in log
    assert tracker.url_template(cfg) == ""


def test_error_local_refuses_a_name_that_could_leave_the_folder(cfg):
    assert not tracker.valid_id(cfg, "../x") and not tracker.valid_id(cfg, "a..b")
    with pytest.raises(TrackerError):
        tracker.task(cfg, "nothing-here")


# ---- github and gitlab through a stubbed command line -----------------------------------

@pytest.fixture
def calls(monkeypatch):
    class Seen(list):
        answers = {}
    seen = Seen()
    answers = seen.answers = {}

    def run(cmd, capture_output, text, timeout):
        seen.append(cmd)
        path = cmd[4]
        body = next((v for k, v in answers.items() if path.startswith(k)), None)
        return subprocess.CompletedProcess(cmd, 0, json.dumps(body), "")
    monkeypatch.setattr("factory.trackers.forge.subprocess.run", run)
    return seen


def forge(kind):
    return {"tracker": {"type": kind, "repo": "o/r", "host": f"{kind}.example"}, "prefixes": {"label": "factory"}}


def test_happy_github_todos_are_assigned_or_labeled_and_skip_pull_requests(calls):
    calls.answers["user"] = {"login": "me"}
    calls.answers["repos/o/r/issues?state=open&per_page=50&assignee=me"] = [
        {"number": 1, "title": "one", "state": "open"}, {"number": 2, "title": "pr", "pull_request": {}}]
    calls.answers["repos/o/r/issues?state=open&per_page=50&labels=factory%3Atodo"] = [
        {"number": 1, "title": "one", "state": "open"}, {"number": 3, "title": "three", "state": "open"}]
    got = tracker.todos(forge("github"))
    assert [(t["ticket"], t["matched"]) for t in got] == [("issue-1", "assigned"), ("issue-3", "labeled")]
    assert tracker.url_template(forge("github")) == "https://github.example/o/r/issues/{n}"


def test_happy_gitlab_todos_use_its_own_query_names(calls):
    calls.answers["user"] = {"username": "me"}
    calls.answers["projects/o%2Fr/issues?state=opened&per_page=50&assignee_username=me"] = [
        {"iid": 4, "title": "four", "state": "opened"}]
    got = tracker.todos(forge("gitlab"))
    assert got[0]["ticket"] == "issue-4"
    assert tracker.url_template(forge("gitlab")) == "https://gitlab.example/o/r/-/issues/{n}"


@pytest.mark.parametrize("kind,comment_path,label_args", [
    ("github", "repos/o/r/issues/7/comments", ("POST", "repos/o/r/issues/7/labels")),
    ("gitlab", "projects/o%2Fr/issues/7/notes", ("PUT", "projects/o%2Fr/issues/7"))])
def test_happy_writes_go_to_the_right_endpoint(calls, kind, comment_path, label_args):
    tracker.comment(forge(kind), "issue-7", "hi")
    tracker.add_label(forge(kind), "issue-7", "x")
    tracker.remove_label(forge(kind), "issue-7", "x")
    assert calls[0][4] == comment_path and calls[0][-2:] == ["-f", "body=hi"]
    assert calls[1][4] == label_args[1] and ["-X", label_args[0]] == calls[1][5:7]
    assert len(calls) == 3


@pytest.mark.parametrize("kind,path,method,fields", [
    ("github", "repos/o/r/issues/7", "PATCH", ["-f", "state=closed", "-f", "state_reason=completed"]),
    ("gitlab", "projects/o%2Fr/issues/7", "PUT", ["-f", "state_event=close"])])
def test_happy_an_approved_close_closes_the_forge_issue(calls, monkeypatch, tmp_path, kind, path, method, fields):
    job = tmp_path / "issue-7"
    job.mkdir()
    monkeypatch.setattr(actions, "_note", lambda *a: None)
    monkeypatch.setattr(actions, "_decisions", dict)
    cfg = {**forge(kind), "policy": {"tracker_close": "auto"}}
    actions.propose(cfg, job, "close:done", "close", "Closed")
    assert actions.execute(cfg, job) == []
    assert [c[4:] for c in calls] == [[path, "-X", method, *fields]]
    assert json.loads((job / "actions.json").read_text())["close:done"]["status"] == "done"


def test_error_a_close_the_tracker_cannot_do_is_not_recorded_as_done(cfg, monkeypatch, tmp_path):
    job = tmp_path / "fix-it"
    job.mkdir()
    monkeypatch.setattr(actions, "_note", lambda *a: None)
    monkeypatch.setattr(actions, "_decisions", dict)
    cfg["policy"] = {"tracker_close": "auto"}
    actions.propose(cfg, job, "close:done", "close", "Closed")
    assert actions.execute(cfg, job) == ["local tasks cannot be closed from here"]
    assert json.loads((job / "actions.json").read_text())["close:done"]["status"] == "stopped"


def test_happy_jira_closes_through_its_workflow(monkeypatch):
    sent = []
    monkeypatch.setattr("factory.trackers.jira._jira_transition", lambda cfg, t, s: sent.append((t, s)))
    tracker.close({"tracker": {"type": "jira"}}, "ABC-1", "Done")
    assert sent == [("ABC-1", "Done")]


def test_happy_a_forge_task_has_title_labels_and_comments(calls):
    calls.answers["user"] = {"login": "me"}
    calls.answers["repos/o/r/issues/5/comments"] = [{"id": 1, "user": {"login": "bob"}, "body": "hello"}]
    calls.answers["repos/o/r/issues/5"] = {"title": "T", "state": "open", "body": "B", "user": {"login": "me"},
                                           "assignees": [{"login": "me"}], "labels": [{"name": "bug"}]}
    got = tracker.task({**forge("github"), "project": {"owner": "me"}, "trust": {"users": ["bob"]}}, "issue-5")
    assert got["summary"] == "T" and got["assigned_to_me"] is True
    assert "Labels: bug" in got["markdown"] and "**bob**" in got["markdown"]


def test_error_a_forge_needs_a_repo_and_a_real_issue_id():
    with pytest.raises(TrackerError, match="tracker.repo"):
        tracker.todos({"tracker": {"type": "github"}, "prefixes": {"label": "f"}})
    with pytest.raises(TrackerError, match="not an issue id"):
        tracker.comment(forge("github"), "../x", "t")


def test_happy_jira_ids_and_missing_credentials(monkeypatch, tmp_path):
    cfg = {"tracker": {"type": "jira", "credentials": str(tmp_path / "none.env")}}
    monkeypatch.delenv("JIRA_ENV_FILE", raising=False)
    assert tracker.valid_id(cfg, "ABC-12") and not tracker.valid_id(cfg, "abc-12")
    assert tracker.url_template(cfg) == ""                       # no credentials: no link, no crash
    with pytest.raises(TrackerError, match="no Jira credentials"):
        tracker.comment(cfg, "ABC-1", "x")
    with pytest.raises(TrackerError, match="no story points"):
        tracker.set_points({"tracker": {"type": "github", "repo": "o/r"}}, "issue-1", 3)


# ---- which tasks are waiting: tracker.todo (issue #35) ------------------------------------

def test_happy_without_a_todo_block_the_rule_is_assigned_or_the_default_label():
    rules = trackers.REGISTRY["github"].todo_rules(forge("github"))
    assert rules == {"assigned": True, "labels": ["factory:todo"], "query": ""}


def test_happy_assigned_can_be_turned_off_and_several_labels_listed(calls):
    cfg = forge("github")
    cfg["tracker"]["todo"] = {"assigned": False, "labels": ["a", "b"]}
    calls.answers["repos/o/r/issues?state=open&per_page=50&labels=a"] = [{"number": 1, "title": "x", "state": "open"}]
    calls.answers["repos/o/r/issues?state=open&per_page=50&labels=b"] = [
        {"number": 1, "title": "x", "state": "open"}, {"number": 2, "title": "y", "state": "open"}]
    assert [t["ticket"] for t in tracker.todos(cfg)] == ["issue-1", "issue-2"]
    assert [c[4] for c in calls].count("user") == 1         # asked once, to mark whose tasks they are


def test_happy_labels_only_and_assigned_only(calls):
    calls.answers["user"] = {"login": "me"}
    cfg = forge("github")
    cfg["tracker"]["todo"] = {"labels": []}
    calls.answers["repos/o/r/issues?state=open&per_page=50&assignee=me"] = [{"number": 9, "title": "m", "state": "open"}]
    assert [(t["ticket"], t["matched"]) for t in tracker.todos(cfg)] == [("issue-9", "assigned")]
    assert len(calls) == 2                                   # who am I, then one list


def test_happy_the_rule_in_words():
    cfg = forge("github")
    assert trackers.REGISTRY["github"].todo_rule_text(cfg, " in o/r") == \
        "no open issues in o/r assigned to you or labeled factory:todo"
    cfg["tracker"]["todo"] = {"assigned": False, "labels": ["a", "b"]}
    assert trackers.REGISTRY["github"].todo_rule_text(cfg) == "no open issues labeled a or b"


def ok_answers(**todo):
    return {"project": {"name": "p"}, "tracker": {"type": "github", "repo": "o/r", "todo": todo}}


def test_happy_the_wizard_keeps_a_valid_block_and_drops_an_empty_one():
    cfg = project_config.build_config(ok_answers(assigned="no", labels="ready"))
    assert cfg["tracker"]["todo"] == {"assigned": False, "labels": ["ready"]}
    assert "todo" not in project_config.build_config(ok_answers())["tracker"]


@pytest.mark.parametrize("todo,message", [
    ({"assigned": "maybe"}, "tracker.todo.assigned: 'maybe' is not yes or no"),
    ({"labels": ["a b"]}, "tracker.todo.labels"),
    ({"labels": 3}, "tracker.todo.labels"),
    ({"assigned": False, "labels": []}, "turn on at least one rule"),
    ({"query": "x"}, "tracker.todo.query: not one of assigned, labels"),
    ({"sort": 1}, "tracker.todo.sort: not one of"),
])
def test_error_a_bad_filter_names_the_field(todo, message):
    with pytest.raises(project_config.InvalidAnswers) as e:
        project_config.build_config(ok_answers(**todo))
    assert message in str(e.value)


def test_error_local_tasks_have_no_filter():
    with pytest.raises(project_config.InvalidAnswers) as e:
        project_config.build_config({"project": {"name": "p"}, "tracker": {"type": "local", "todo": {"assigned": True}}})
    assert "not available for local" in str(e.value)


def test_happy_jira_query_replaces_the_other_rules(monkeypatch, tmp_path):
    from factory.trackers import jira
    env = tmp_path / "jira.env"
    env.write_text("JIRA_URL=https://j\nJIRA_USERNAME=u\nJIRA_PASSWORD=p\n")
    monkeypatch.delenv("JIRA_ENV_FILE", raising=False)
    asked = []
    monkeypatch.setattr(jira, "_search", lambda url, u, p, jql, matched: asked.append((jql, matched)) or [
        {"ticket": "A-1", "summary": "", "project": "A", "status": "", "matched": matched}])
    monkeypatch.setattr(jira.proc, "run", lambda cmd: subprocess.CompletedProcess(cmd, 0, "200", ""))
    cfg = {"tracker": {"type": "jira", "credentials": str(env), "todo": {"query": "project = A AND sprint in openSprints()"}},
           "prefixes": {"label": "factory"}}
    assert tracker.todos(cfg)[0]["matched"] == "query"
    assert asked == [("project = A AND sprint in openSprints()", "query")]
    asked.clear()
    cfg["tracker"]["todo"] = {"labels": ["x", "y"]}
    tracker.todos(cfg)
    assert [a[0] for a in asked] == ['assignee = currentUser() AND statusCategory = "To Do"',
                                     'labels = "x"', 'labels = "y"']
    assert trackers.REGISTRY["jira"].todo_rule_text({"tracker": {"todo": {"query": "q"}}}) == "nothing matches your query: q"


def test_happy_the_filter_can_be_edited_and_kept_in_the_file(tmp_path):
    path = tmp_path / "config.yaml"
    path.write_text("# mine\nproject:\n  name: p\ntracker:\n  type: github\n  repo: o/r\n  host: github.com\n")
    project_config.edit(path, {"tracker": {"todo": {"assigned": False, "labels": ["ready"]}}}, say=lambda s: None)
    import yaml
    assert yaml.safe_load(path.read_text())["tracker"]["todo"] == {"assigned": False, "labels": ["ready"]}
    assert path.read_text().startswith("# mine\n")
