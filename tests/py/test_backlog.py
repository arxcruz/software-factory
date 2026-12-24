"""The Backlog (issue #73, part 1): open tasks that are not waiting, by `tracker.backlog`: its rules, how each tracker lists
them, and the file the board reads."""
import json
import re
import subprocess

import pytest

from factory import tracker, trackers
from factory.core import project_config
from factory.trackers import forge, jira

from test_hub import box, call, server  # noqa: F401  (the hub fixtures)
from test_project_edit import make


def cfg_of(kind="github", **backlog):
    cfg = {"tracker": {"type": kind, "repo": "o/r", "host": f"{kind}.example"}, "prefixes": {"label": "factory"},
           "project": {"owner": "me"}}
    if backlog:
        cfg["tracker"]["backlog"] = backlog
    return cfg


# ---- the rules ------------------------------------------------------------------------------

def test_happy_without_a_block_there_is_no_backlog_and_the_defaults_are_every_open_task_twenty_newest():
    assert tracker.backlog_enabled(cfg_of()) is False
    assert trackers.REGISTRY["github"].backlog_rules(cfg_of()) == {"enabled": False, "labels": [], "limit": 20}
    assert trackers.REGISTRY["github"].backlog_rules(cfg_of(enabled=True, labels=["a"], limit=5)) == {"enabled": True, "labels": ["a"], "limit": 5}
    assert tracker.backlog(cfg_of(), {"issue-1"}) == []                      # off: the tracker is never asked


def answers(**backlog):
    return {"project": {"name": "p"}, "tracker": {"type": "github", "repo": "o/r", "backlog": backlog}}


def test_happy_the_wizard_keeps_a_valid_block_normalised_and_drops_an_empty_one():
    got = project_config.build_config(answers(enabled="yes", labels="low-hanging-fruit", limit="10"))
    assert got["tracker"]["backlog"] == {"enabled": True, "labels": ["low-hanging-fruit"], "limit": 10}
    assert project_config.build_config(answers(enabled=False, labels=[], limit=100))["tracker"]["backlog"] == {"enabled": False, "labels": [], "limit": 100}
    assert "backlog" not in project_config.build_config({"project": {"name": "p"}, "tracker": {"type": "github", "repo": "o/r", "backlog": {}}})["tracker"]
    assert "backlog" not in project_config.build_config({"project": {"name": "p"}, "tracker": {"type": "github", "repo": "o/r", "backlog": None}})["tracker"]


@pytest.mark.parametrize("backlog,message", [
    ({"enabled": "maybe"}, "tracker.backlog.enabled: 'maybe' is not yes or no"),
    ({"labels": ["a b"]}, "tracker.backlog.labels"),
    ({"labels": 3}, "tracker.backlog.labels"),
    ({"limit": 0}, "tracker.backlog.limit: a whole number from 1 to 100"),
    ({"limit": 101}, "tracker.backlog.limit"),
    ({"limit": "ten"}, "tracker.backlog.limit"),
    ({"limit": True}, "tracker.backlog.limit"),
    ({"limit": 2.5}, "tracker.backlog.limit"),
    ({"sort": 1}, "tracker.backlog.sort: not one of enabled, labels, limit"),
])
def test_error_a_bad_backlog_names_the_field(backlog, message):
    with pytest.raises(project_config.InvalidAnswers) as e:
        project_config.build_config(answers(**backlog))
    assert message in str(e.value)


def test_error_every_problem_is_listed_and_a_block_that_is_not_a_mapping_is_refused():
    with pytest.raises(project_config.InvalidAnswers) as e:
        project_config.build_config(answers(enabled="maybe", limit=0))
    assert "enabled" in str(e.value) and "limit" in str(e.value)
    with pytest.raises(project_config.InvalidAnswers) as e:
        project_config.build_config({"project": {"name": "p"}, "tracker": {"type": "github", "repo": "o/r", "backlog": "on"}})
    assert "expected enabled / labels / limit" in str(e.value)


def test_error_local_tasks_have_no_backlog():
    with pytest.raises(project_config.InvalidAnswers) as e:
        project_config.build_config({"project": {"name": "p"}, "tracker": {"type": "local", "backlog": {"enabled": True}}})
    assert "tracker.backlog: not available for local" in str(e.value)
    assert tracker.backlog_enabled({"tracker": {"type": "local", "backlog": {"enabled": True}}}) is False   # even if the file says so
    assert tracker.backlog_enabled({"tracker": {"type": "nope"}}) is False


def test_happy_the_backlog_can_be_edited_and_kept_in_the_file(tmp_path):
    path = tmp_path / "config.yaml"
    path.write_text("project:\n  name: p\ntracker:\n  type: github\n  repo: o/r\n  host: github.com\n")
    project_config.edit(path, {"tracker": {"backlog": {"enabled": True, "labels": ["good first issue"][:0] + ["ready"], "limit": 10}}}, say=lambda s: None)
    assert "backlog:" in path.read_text() and "limit: 10" in path.read_text()


# ---- github and gitlab ----------------------------------------------------------------------

@pytest.fixture
def forge_calls(monkeypatch):
    """Answers for `Forge.api`: by path prefix; every path asked is kept."""
    class Seen(list):
        pass
    seen, table = Seen(), {}
    seen.table = table

    def api(self, cfg, path, method="GET", fields=()):
        seen.append(path)
        for prefix, body in table.items():
            if path.startswith(prefix):
                return body(path) if callable(body) else body
        return None
    monkeypatch.setattr(forge.Forge, "api", api)
    return seen


def issue(n, created, labels=(), who=(), **more):
    return {"number": n, "title": f"issue {n}", "state": "open", "created_at": created, "labels": [{"name": l} for l in labels],
            "assignees": [{"login": w} for w in who], **more}


def test_happy_github_lists_every_open_issue_newest_first_without_pull_requests_and_without_taken_ones(forge_calls):
    forge_calls.table["user"] = {"login": "me"}
    forge_calls.table["repos/o/r/issues"] = [issue(5, "2026-05"), issue(4, "2026-04", pull_request={}), issue(3, "2026-03", who=["me"], user={"login": "me"}),
                                             issue(2, "2026-02", who=["ana"]), issue(1, "2026-01")]
    got = tracker.backlog(cfg_of(enabled=True, limit=3), {"issue-5"})
    assert [t["ticket"] for t in got] == ["issue-3", "issue-2", "issue-1"]           # 5 is taken, 4 is a pull request
    assert [(t["assignee"], t["mine"]) for t in got] == [("me", True), ("ana", False), ("", False)]
    assert got[0] == {"ticket": "issue-3", "summary": "issue 3", "project": "o/r", "status": "open", "matched": "backlog", "assignee": "me", "mine": True,
                      "author": "me", "outside": False, "reason": "owner"}
    assert got[1]["outside"] is True and got[1]["summary"] == "(held: outside author)"     # nobody the owner trusts wrote it
    assert forge_calls[0] == "repos/o/r/issues?state=open&sort=created&direction=desc&per_page=100&page=1"
    assert not any("labels=" in p for p in forge_calls)


def test_happy_two_labels_are_two_queries_merged_newest_first_without_doubles(forge_calls):
    forge_calls.table["user"] = {"login": "me"}
    forge_calls.table["repos/o/r/issues"] = lambda path: {"a": [issue(9, "2026-09"), issue(5, "2026-05")], "b": [issue(7, "2026-07"), issue(5, "2026-05")]}[path.split("labels=")[1][0]]
    got = tracker.backlog(cfg_of(enabled=True, labels=["a", "b"], limit=3), set())
    assert [t["ticket"] for t in got] == ["issue-9", "issue-7", "issue-5"]
    assert sorted(p.split("labels=")[1] for p in forge_calls if "labels=" in p) == ["a", "b"]
    got = tracker.backlog(cfg_of(enabled=True, labels=["a", "b"], limit=2), set())
    assert [t["ticket"] for t in got] == ["issue-9", "issue-7"]                        # the limit counts after the merge


def test_happy_the_limit_counts_what_is_left_after_the_taken_ones_so_more_pages_are_read_but_never_more_than_five(forge_calls):
    forge_calls.table["user"] = {"login": "me"}
    def page(path):
        first = 1000 - 100 * (int(re.search(r"&page=(\d+)", path).group(1)) - 1)
        return [issue(first - i, f"2026-{first - i:04d}") for i in range(100)]
    forge_calls.table["repos/o/r/issues"] = page
    taken = {f"issue-{n}" for n in range(901, 1001)}                                    # the whole first page is taken
    got = tracker.backlog(cfg_of(enabled=True, limit=2), taken)
    assert [t["ticket"] for t in got] == ["issue-900", "issue-899"]
    assert len([p for p in forge_calls if p.startswith("repos/o/r/issues")]) == 2     # it stopped once it had enough
    forge_calls.clear()
    tracker.backlog(cfg_of(enabled=True, limit=2), {f"issue-{n}" for n in range(1, 1001)})   # everything taken: bounded
    assert len([p for p in forge_calls if p.startswith("repos/o/r/issues")]) == 5


def test_happy_a_short_page_ends_the_reading_and_nothing_open_means_no_user_lookup(forge_calls):
    forge_calls.table["repos/o/r/issues"] = []
    assert tracker.backlog(cfg_of(enabled=True), set()) == []
    assert forge_calls == ["repos/o/r/issues?state=open&sort=created&direction=desc&per_page=100&page=1"]


def test_happy_gitlab_uses_its_own_query_and_names(forge_calls):
    forge_calls.table["user"] = {"username": "me"}
    forge_calls.table["projects/o%2Fr/issues"] = [{"iid": 8, "title": "eight", "state": "opened", "created_at": "2026-08",
                                                   "assignees": [{"username": "me"}]}]
    got = tracker.backlog(cfg_of("gitlab", enabled=True, labels=["x"]), set())
    assert got[0]["ticket"] == "issue-8" and got[0]["mine"] is True
    assert forge_calls[0] == "projects/o%2Fr/issues?state=opened&order_by=created_at&sort=desc&per_page=100&page=1&labels=x"


# ---- jira -----------------------------------------------------------------------------------

def test_happy_jira_builds_its_query_asks_for_the_limit_plus_the_taken_and_marks_the_users_own(monkeypatch):
    asked = []
    monkeypatch.setattr(jira, "_connect", lambda cfg: ("https://j", "u", "p"))
    monkeypatch.setattr(jira.proc, "run", lambda cmd: subprocess.CompletedProcess(cmd, 0, json.dumps({"displayName": "Me"}), ""))

    def search(url, user, password, jql, matched, limit=50, me=""):
        asked.append((jql, matched, limit, me))
        return [{"ticket": k, "summary": k, "project": "A", "status": "To Do", "matched": matched, "assignee": who, "mine": who == me}
                for k, who in (("A-9", "Me"), ("A-8", ""), ("A-7", "Ana"), ("A-6", ""))]
    monkeypatch.setattr(jira, "_search", search)
    cfg = {"tracker": {"type": "jira", "project": "A", "backlog": {"enabled": True, "labels": ["x", "y"], "limit": 2}}}
    got = tracker.backlog(cfg, {"A-8"})
    assert [t["ticket"] for t in got] == ["A-9", "A-7"]
    assert asked == [('project = "A" AND resolution = Unresolved AND labels in ("x", "y") ORDER BY created DESC', "backlog", 3, "Me")]
    asked.clear()
    tracker.backlog({"tracker": {"type": "jira", "project": "A", "backlog": {"enabled": True}}}, set())
    assert asked[0][0] == 'project = "A" AND resolution = Unresolved ORDER BY created DESC' and asked[0][2] == 20


def test_happy_jira_search_marks_what_the_user_holds_by_name(monkeypatch):
    out = json.dumps({"issues": [{"key": "A-1", "fields": {"summary": "s", "project": {"key": "A"}, "status": {"name": "To Do"}, "assignee": {"displayName": "Me"}}},
                                 {"key": "A-2", "fields": {"summary": "t", "project": {"key": "A"}, "status": {"name": "To Do"}}}]})
    seen = []
    monkeypatch.setattr(jira.proc, "run", lambda cmd: seen.append(cmd) or subprocess.CompletedProcess(cmd, 0, out, ""))
    got = jira._search("https://j", "u", "p", "q", "backlog", limit=7, me="Me")
    assert [(t["ticket"], t["mine"], t["assignee"]) for t in got] == [("A-1", True, "Me"), ("A-2", False, "")]
    assert '"maxResults":7' in seen[0][seen[0].index("-d") + 1]
    assert jira._search("https://j", "u", "p", "q", "assigned")[0]["mine"] is True             # the old rule is unchanged


# ---- the board's side: the file written on refresh, and what /api/jobs serves ---------------

@pytest.fixture
def board(tmp_path, monkeypatch):
    from test_hub_page import board_module
    monkeypatch.setenv("JOBS_DIR", str(tmp_path / "jobs"))
    monkeypatch.delenv("BACKLOG_CACHE", raising=False)
    (tmp_path / "jobs").mkdir()
    return board_module()


def test_happy_the_backlog_file_is_read_without_asking_the_tracker_and_leaves_out_what_was_taken_since(board):
    assert board.load_backlog(set()) == []                                  # no file yet
    board.BACKLOG_CACHE.write_text("not json")
    assert board.load_backlog(set()) == []
    board.BACKLOG_CACHE.write_text('{"a": 1}')
    assert board.load_backlog(set()) == []
    board.BACKLOG_CACHE.write_text(json.dumps([{"ticket": "issue-1"}, {"ticket": "issue-2"}, {"summary": "no ticket"}, "junk"]))
    assert [t["ticket"] for t in board.load_backlog({"issue-2"})] == ["issue-1"]


def test_happy_a_refresh_writes_the_backlog_when_the_project_has_one_removes_it_when_not_and_keeps_it_when_the_tracker_fails(board, monkeypatch):
    errors = []
    monkeypatch.setattr(board, "task_settings", lambda: cfg_of(enabled=True))
    seen = []
    monkeypatch.setattr(board.task_cache, "backlog", lambda taken: seen.append(set(taken)) or [{"ticket": "issue-3", "matched": "backlog"}])
    board._refresh_backlog({"issue-1"}, errors)
    assert json.loads(board.BACKLOG_CACHE.read_text()) == [{"ticket": "issue-3", "matched": "backlog"}] and seen == [{"issue-1"}] and errors == []

    def down(taken):
        raise board.FactoryError("backlog: gh api failed")
    monkeypatch.setattr(board.task_cache, "backlog", down)
    board._refresh_backlog(set(), errors)
    assert errors == ["backlog: backlog: gh api failed"] and json.loads(board.BACKLOG_CACHE.read_text())[0]["ticket"] == "issue-3"   # the old one stays

    monkeypatch.setattr(board, "task_settings", lambda: cfg_of())            # switched off: the file goes
    board._refresh_backlog(set(), errors)
    assert not board.BACKLOG_CACHE.exists()
    board._refresh_backlog(set(), errors)                                     # and a second time is no error
    assert len(errors) == 1


def test_happy_the_jobs_api_carries_the_backlog_without_the_tasks_that_wait_or_have_a_job(board, monkeypatch):
    import threading
    import urllib.request
    monkeypatch.setattr(board, "task_settings", lambda: cfg_of(enabled=True))
    board.BACKLOG_CACHE.write_text(json.dumps([{"ticket": "issue-1"}, {"ticket": "issue-2"}, {"ticket": "issue-3"}]))
    board.TODOS_CACHE.write_text(json.dumps([{"ticket": "issue-2"}]))
    job = board.JOBS_DIR / "issue-3"
    job.mkdir()
    (job / "state.json").write_text(json.dumps({"ticket": "issue-3", "phase": "spec", "repos": []}))
    srv = board.ThreadingHTTPServer(("127.0.0.1", 0), board.Handler)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    try:
        data = json.loads(urllib.request.urlopen(f"http://127.0.0.1:{srv.server_address[1]}/api/jobs").read())
    finally:
        srv.shutdown()
    assert data["backlog_enabled"] is True and [t["ticket"] for t in data["backlog_tickets"]] == ["issue-1"]
    assert [t["ticket"] for t in data["todo_tickets"]] == ["issue-2"]


def test_happy_the_task_module_asks_the_tracker_and_wraps_its_errors(monkeypatch):
    from factory.core import config, tasks
    from factory.errors import FactoryError
    monkeypatch.setattr(config, "load", lambda: cfg_of(enabled=True))
    monkeypatch.setattr(forge.Forge, "api", lambda self, cfg, path, method="GET", fields=(): [])
    assert tasks.backlog(set()) == []

    def down(self, cfg, path, method="GET", fields=()):
        raise trackers.TrackerError("gh api failed: 401")
    monkeypatch.setattr(forge.Forge, "api", down)
    with pytest.raises(FactoryError, match="backlog: gh api failed: 401"):
        tasks.backlog(set())


def test_happy_the_refresh_reads_the_backlog_after_the_waiting_tasks_and_leaves_out_both_them_and_the_jobs(board, monkeypatch):
    got = []
    monkeypatch.setattr(board, "refreshable_tickets", lambda: [])
    monkeypatch.setattr(board.task_cache, "todos", lambda: [{"ticket": "issue-1"}])
    monkeypatch.setattr(board, "load_jobs", lambda: [{"ticket": "issue-9"}])
    monkeypatch.setattr(board, "_refresh_backlog", lambda taken, errors: got.append(set(taken)))
    assert board._run_checks()["waiting"] == 1 and got == [{"issue-1", "issue-9"}]
    monkeypatch.setattr(board.task_cache, "todos", lambda: (_ for _ in ()).throw(board.FactoryError("down")))
    got.clear()
    assert board._run_checks()["errors"] == ["waiting tasks: down"] and got == []        # no tracker answer: no backlog guess either


# ---- starting and claiming from the Backlog -------------------------------------------------

def post(board, path):
    import threading
    from conftest import WebKey
    srv = board.ThreadingHTTPServer(("127.0.0.1", 0), board.Handler)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    try:
        return WebKey(None).post(f"http://127.0.0.1:{srv.server_address[1]}{path}")
    finally:
        srv.shutdown()


@pytest.fixture
def listed(board, monkeypatch):
    """A board whose backlog holds issue-1 and whose To do holds issue-2; job creation and starting are recorded."""
    monkeypatch.setattr(board, "task_settings", lambda: cfg_of(enabled=True))
    board.BACKLOG_CACHE.write_text(json.dumps([{"ticket": "issue-1"}]))
    board.TODOS_CACHE.write_text(json.dumps([{"ticket": "issue-2"}]))
    seen = []

    def create(ticket):
        folder = board.JOBS_DIR / ticket
        if folder.exists():
            raise board.FactoryError("job already exists")
        folder.mkdir()
        (folder / "state.json").write_text(json.dumps({"ticket": ticket, "phase": "fetch", "repos": []}))
    monkeypatch.setattr(board.jobstate, "create", create)
    monkeypatch.setattr(board, "start_runner", lambda ticket, command="check", **kw: seen.append((ticket, command)) or None)
    return board, seen


def test_happy_start_works_for_a_backlog_task_and_for_a_waiting_one(listed):
    board, seen = listed
    assert post(board, "/api/jira-start/issue-1")[0] == 200 and post(board, "/api/jira-start/issue-2")[0] == 200
    assert seen == [("issue-1", "start"), ("issue-2", "start")]
    assert not (board.JOBS_DIR / "issue-1" / "runner.json").exists()            # a start is a start: no claim flag


def test_happy_claiming_makes_the_job_and_marks_it_to_stop_once_the_task_is_yours(listed):
    board, seen = listed
    assert post(board, "/api/claim/issue-1")[0] == 200
    assert json.loads((board.JOBS_DIR / "issue-1" / "runner.json").read_text())["claim_only"] is True
    assert seen == [("issue-1", "start")]                                      # the runner does the assigning, then stops


def test_error_a_task_that_is_in_neither_list_or_is_not_a_task_cannot_be_started_or_claimed(listed):
    board, seen = listed
    assert post(board, "/api/claim/issue-77")[0] == 400 and post(board, "/api/jira-start/issue-77")[0] == 400
    assert post(board, "/api/claim/not-an-issue")[0] == 400
    assert seen == []


def test_happy_approving_the_assignment_carries_the_waiting_job_on_by_itself(board, monkeypatch):
    started = []
    monkeypatch.setattr(board, "start_runner", lambda ticket, command="check", **kw: started.append((ticket, command)))
    job = board.JOBS_DIR / "issue-1"
    job.mkdir()
    state = {"ticket": "issue-1", "phase": "fetch"}
    (job / "state.json").write_text(json.dumps(state))
    status = {"v": "done"}
    monkeypatch.setattr(board.actions, "status_of", lambda j, key: status["v"] if key == "assign:me" else None)
    applying = type("P", (), {"wait": lambda self: None})()
    board._carry_on_after_assign(applying, "issue-1")
    assert started == [("issue-1", "start")]
    started.clear(); status["v"] = "stopped"                                    # the tracker refused: nothing to carry on
    board._carry_on_after_assign(applying, "issue-1")
    status["v"] = "done"; (job / "state.json").write_text(json.dumps({**state, "phase": "spec"}))    # already past fetch
    board._carry_on_after_assign(applying, "issue-1")
    assert started == []


def test_happy_a_claimed_job_stops_after_fetch_and_a_started_one_goes_on_to_the_spec(tmp_path, monkeypatch):
    from factory import runner
    job = tmp_path / "issue-1"
    job.mkdir()
    (job / "state.json").write_text(json.dumps({"ticket": "issue-1", "phase": "fetch", "repos": []}))
    (job / "runner.json").write_text(json.dumps({"claim_only": True}))
    said, spec = [], []
    monkeypatch.setattr(runner.config, "load", lambda: {})
    monkeypatch.setattr(runner, "prepare", lambda cfg, j, r: ("claude", {}, None))
    monkeypatch.setattr(runner, "fetch", lambda cfg, j, r: True)
    monkeypatch.setattr(runner, "run_actions", lambda cfg, j, r=None: [])
    monkeypatch.setattr(runner, "write_spec", lambda cfg, j, r, feedback="": spec.append(j.name))
    monkeypatch.setattr(runner, "dash", lambda *a: said.append(a))
    runner.start("issue-1", job, None)
    assert spec == [] and any("press start" in a[-1] for a in said)
    assert "claim_only" not in json.loads((job / "runner.json").read_text())      # claimed once; the next start is a start
    runner.start("issue-1", job, None)
    assert spec == ["issue-1"]


# ---- the hub's settings panel saves and returns it ------------------------------------------

def test_happy_the_hub_saves_the_backlog_rules_returns_them_and_refuses_a_bad_one(server, box):
    import yaml
    folder = make(box)
    status, data = call(server, "/api/projects/a/settings", {"tracker": {"type": "github", "repo": "o/r", "backlog": {"enabled": True, "labels": ["ready"], "limit": "10"}}})
    assert status == 200 and data["settings"]["tracker"]["backlog"] == {"enabled": True, "labels": ["ready"], "limit": 10}
    assert yaml.safe_load((folder / "config.yaml").read_text())["tracker"]["backlog"]["limit"] == 10
    before = (folder / "config.yaml").read_text()
    status, data = call(server, "/api/projects/a/settings", {"tracker": {"backlog": {"limit": "0"}}})
    assert status == 400 and "tracker.backlog.limit" in " ".join(data["problems"]) and (folder / "config.yaml").read_text() == before
