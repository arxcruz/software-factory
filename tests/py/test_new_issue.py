"""A new issue from the board: the interview (drafts and the runner's `interview` step), each tracker opening
the task, and the board's endpoints. Nothing reaches a tracker before the owner's click on "Open the issue"."""
import json
import subprocess
import threading
import urllib.error
import urllib.request
from http.server import ThreadingHTTPServer

import pytest

from factory import tracker
from factory.core import drafts
from factory.trackers import TrackerError, jira


# ---- the trackers ---------------------------------------------------------------------------

@pytest.fixture
def gh(monkeypatch):
    seen = []
    answers = {}

    def run(cmd, capture_output, text, timeout):
        seen.append(cmd)
        body = next((v for k, v in answers.items() if cmd[4].startswith(k)), None)
        return subprocess.CompletedProcess(cmd, 0, json.dumps(body), "")
    monkeypatch.setattr("factory.trackers.forge.subprocess.run", run)
    return type("GH", (), {"seen": seen, "answers": answers})


def forge(kind):
    return {"tracker": {"type": kind, "repo": "o/r", "host": f"{kind}.example"}}


def flags(cmd):
    return [cmd[i + 1] for i, x in enumerate(cmd) if x == "-f"]


def test_happy_github_opens_the_issue_with_labels_and_the_owner_as_assignee(gh):
    gh.answers["user"] = {"login": "me"}
    gh.answers["repos/o/r/issues"] = {"number": 12, "html_url": "https://github.example/o/r/issues/12"}
    got = tracker.create_issue(forge("github"), {"title": "  Make  it fast ", "body": "## Context\n", "labels": ["perf", " ", "perf"],
                                                 "points": 3, "type": "Story", "assign": True})
    assert got == {"ticket": "issue-12", "url": "https://github.example/o/r/issues/12", "warnings": []}
    made = next(c for c in gh.seen if c[4] == "repos/o/r/issues")
    assert made[5:7] == ["-X", "POST"]
    assert flags(made) == ["title=Make it fast", "body=## Context", "labels[]=perf", "assignees[]=me"]   # no points, no type


def test_happy_an_assignee_the_forge_dropped_is_set_again_and_a_refusal_is_a_warning(gh, monkeypatch):
    gh.answers["user"] = {"login": "me"}
    gh.answers["repos/o/r/issues"] = {"number": 12, "assignees": [{"login": "me"}]}
    tracker.create_issue(forge("github"), {"title": "T", "assign": True})
    assert not [c for c in gh.seen if "PATCH" in c]                       # it took: nothing more to do
    gh.answers["repos/o/r/issues"] = {"number": 13, "assignees": []}
    tracker.create_issue(forge("github"), {"title": "T", "assign": True})
    patch = [c for c in gh.seen if "PATCH" in c]
    assert patch and patch[-1][4] == "repos/o/r/issues/13" and flags(patch[-1]) == ["assignees[]=me"]
    from factory.trackers import forge as forge_module

    def refuse(self, cfg, ticket):
        raise TrackerError("no push access")
    monkeypatch.setattr(forge_module.GitHub, "assign_to_me", refuse)
    got = tracker.create_issue(forge("github"), {"title": "T", "assign": True})
    assert got["warnings"] == ["not assigned to you: no push access"] and got["ticket"] == "issue-13"


@pytest.mark.parametrize("kind,path", [("github", "repos/o/r/labels?per_page=100"), ("gitlab", "projects/o%2Fr/labels?per_page=100")])
def test_happy_a_forge_offers_the_labels_its_repository_has(gh, kind, path):
    gh.answers[path] = [{"name": "bug"}, {"name": "ci"}, {"nope": 1}]
    assert tracker.new_issue_fields(forge(kind))["known_labels"] == ["bug", "ci"]


def test_unhappy_labels_that_cannot_be_read_leave_the_list_empty(monkeypatch):
    def broken(cmd, capture_output, text, timeout):
        return subprocess.CompletedProcess(cmd, 1, "", "HTTP 403")
    monkeypatch.setattr("factory.trackers.forge.subprocess.run", broken)
    assert tracker.new_issue_fields(forge("github"))["known_labels"] == []
    assert tracker.new_issue_fields({"tracker": {"type": "local", "dir": "x"}})["known_labels"] == []


def test_happy_gitlab_opens_the_issue_with_its_own_field_names(gh):
    gh.answers["user"] = {"id": 7, "username": "me"}
    gh.answers["projects/o%2Fr/issues"] = {"iid": 4, "web_url": "https://gitlab.example/o/r/-/issues/4"}
    gh.answers["projects/o%2Fr/issues"] = {"iid": 4, "web_url": "https://gitlab.example/o/r/-/issues/4", "assignees": [{"username": "me"}]}
    got = tracker.create_issue(forge("gitlab"), {"title": "T", "body": "b", "labels": ["a", "b"], "assign": True})
    assert got["ticket"] == "issue-4" and got["url"].endswith("/issues/4")
    assert flags(gh.seen[-1]) == ["title=T", "description=b", "labels=a,b", "assignee_ids[]=7"]


def test_happy_unticked_assign_and_no_labels_send_only_title_and_body(gh):
    gh.answers["repos/o/r/issues"] = {"number": 1}
    tracker.create_issue(forge("github"), {"title": "T", "body": ""})
    assert flags(gh.seen[-1]) == ["title=T", "body="] and len(gh.seen) == 1     # the user was never asked for


def test_error_a_forge_that_does_not_name_the_issue_is_an_error(gh):
    gh.answers["repos/o/r/issues"] = {}
    with pytest.raises(TrackerError, match="did not say which issue"):
        tracker.create_issue(forge("github"), {"title": "T"})


@pytest.mark.parametrize("issue,message", [
    ({"title": "  "}, "needs a title"), ({"title": "x" * 251}, "too long"),
    ({"title": "T", "labels": "a,b"}, "without commas"), ({"title": "T", "labels": 3}, "must be a list"),
    ("nope", "must be an object")])
def test_error_a_bad_draft_is_refused_before_the_tracker_is_asked(gh, issue, message):
    with pytest.raises(TrackerError, match=message):
        tracker.create_issue(forge("github"), issue)
    assert gh.seen == []


@pytest.fixture
def jira_api(monkeypatch):
    calls = []
    replies = {"/rest/api/2/field": [{"id": "customfield_7", "name": "Story Points"}],
               "/rest/api/2/issue/createmeta/PROJ/issuetypes": {"values": [{"name": "Epic"}, {"name": "Bug"}, {"name": "Sub-task", "subtask": True}, {"name": "Story"}]},
               "/rest/api/2/myself": {"accountId": "acc-1"}, "POST /rest/api/2/issue": {"key": "PROJ-9"}}

    def call(cfg, method, path, body):
        calls.append((method, path, body))
        found = replies.get(f"{method} {path}", replies.get(path) if method == "GET" else None)
        if isinstance(found, Exception):
            raise found
        return json.dumps(found or {}).encode()
    monkeypatch.setattr(jira, "_call", call)
    monkeypatch.setattr(jira, "_credentials", lambda cfg: ["https://jira.example", "u", "p"])
    return type("J", (), {"calls": calls, "replies": replies})


JIRA = {"tracker": {"type": "jira", "project": "PROJ"}}


def test_happy_jira_offers_its_issue_types_usual_first_and_points_when_the_field_exists(jira_api):
    jira_api.replies["/rest/api/2/label?maxResults=100"] = {"values": ["backend", "", 3]}
    assert tracker.new_issue_fields(JIRA) == {"tracker": "jira", "known_labels": ["backend"], "labels": True, "points": True, "types": ["Story", "Bug", "Epic"], "assign": True}
    jira_api.replies["/rest/api/2/label?maxResults=100"] = TrackerError("403")
    assert tracker.new_issue_fields(JIRA)["known_labels"] == []
    jira_api.replies["/rest/api/2/issue/createmeta/PROJ/issuetypes"] = TrackerError("404")
    jira_api.replies["/rest/api/2/issue/createmeta?projectKeys=PROJ"] = {"projects": [{"issuetypes": [{"name": "Task"}, {"name": "Improvement"}]}]}
    assert jira.Jira().new_issue_fields(JIRA)["types"] == ["Task", "Improvement"]          # an older server
    jira_api.replies["/rest/api/2/issue/createmeta?projectKeys=PROJ"] = TrackerError("404")
    jira_api.replies["/rest/api/2/field"] = []
    assert jira.Jira().new_issue_fields(JIRA) | {} == {"labels": True, "points": False, "types": ["Story", "Task", "Bug"], "assign": True}


def test_happy_jira_opens_the_ticket_then_sets_points_and_assignee(jira_api):
    got = tracker.create_issue(JIRA, {"title": "T", "body": "b", "labels": ["perf"], "type": "Bug", "points": "5", "assign": True})
    assert got == {"ticket": "PROJ-9", "url": "https://jira.example/browse/PROJ-9", "warnings": []}
    writes = [(m, p, b) for m, p, b in jira_api.calls if m != "GET"]
    assert writes == [("POST", "/rest/api/2/issue", {"fields": {"project": {"key": "PROJ"}, "summary": "T", "description": "b",
                                                                "issuetype": {"name": "Bug"}, "labels": ["perf"]}}),
                      ("PUT", "/rest/api/2/issue/PROJ-9", {"fields": {"customfield_7": 5.0}}),
                      ("PUT", "/rest/api/2/issue/PROJ-9/assignee", {"accountId": "acc-1"})]


def test_unhappy_jira_points_or_assignee_that_fail_leave_the_ticket_open_with_a_warning(jira_api, monkeypatch):
    def no(cfg, method, path, body, real=jira._call):
        if method == "PUT":
            raise TrackerError("screen")
        return real(cfg, method, path, body)
    monkeypatch.setattr(jira, "_call", no)
    got = tracker.create_issue(JIRA, {"title": "T", "points": 2, "assign": True})
    assert got["ticket"] == "PROJ-9"
    assert got["warnings"] == ["story points not set: screen", "not assigned to you: screen"]


@pytest.mark.parametrize("issue,message", [
    ({"title": "T", "type": "Saga"}, "not an issue type of this project: Saga"),
    ({"title": "T", "points": "lots"}, "must be a number"), ({"title": "T", "points": -1}, "between 0 and 1000"),
    ({"title": "T", "labels": ["two words"]}, "or spaces")])
def test_error_jira_refuses_what_it_cannot_carry(jira_api, issue, message):
    with pytest.raises(TrackerError, match=message):
        tracker.create_issue(JIRA, issue)
    assert not [c for c in jira_api.calls if c[0] == "POST"]


def test_happy_jira_without_points_drops_them_and_uses_the_first_type(jira_api):
    jira_api.replies["/rest/api/2/field"] = []
    tracker.create_issue(JIRA, {"title": "T", "points": 8})
    post = next(b for m, p, b in jira_api.calls if m == "POST")
    assert post["fields"]["issuetype"] == {"name": "Story"} and not [c for c in jira_api.calls if c[0] == "PUT"]


def test_happy_local_writes_a_task_file_named_after_the_title(tmp_path):
    cfg = {"tracker": {"type": "local", "dir": str(tmp_path)}}
    assert tracker.new_issue_fields(cfg) == {"tracker": "local", "known_labels": [], "labels": False, "points": False, "types": [], "assign": False}
    first = tracker.create_issue(cfg, {"title": "Fix the Hub!", "body": "why", "labels": ["x"], "assign": True})
    second = tracker.create_issue(cfg, {"title": "Fix the hub", "body": ""})
    assert (first["ticket"], second["ticket"]) == ("fix-the-hub", "fix-the-hub-2")
    assert (tmp_path / "fix-the-hub.md").read_text() == "# Fix the Hub!\n\nwhy\n"
    assert sorted(t["ticket"] for t in tracker.todos(cfg)) == ["fix-the-hub", "fix-the-hub-2"]     # waiting at once


def test_error_a_tracker_that_cannot_open_tasks_says_so():
    from factory.trackers import Backend
    with pytest.raises(TrackerError, match="cannot be opened from here"):
        Backend().create_issue({}, {})


# ---- drafts ---------------------------------------------------------------------------------

@pytest.fixture
def jobs(tmp_path, monkeypatch):
    monkeypatch.setenv("JOBS_DIR", str(tmp_path / "jobs"))
    (tmp_path / "jobs").mkdir()
    return tmp_path / "jobs"


QUESTIONS = [{"id": "scope", "question": "Which part?", "options": ["board", "hub"]}, {"question": "Why now?"}]


def test_happy_a_draft_is_a_hidden_job_folder_with_the_request_as_its_first_turn(jobs):
    d = drafts.create("  make it faster  ")
    assert drafts.valid(d["id"]) and (jobs / d["id"] / "state.json").is_file()
    assert d["request"] == "make it faster" and d["turns"][0]["text"] == "make it faster"
    assert drafts.waiting_for_agent(d) and drafts.load(d["id"])["id"] == d["id"]
    assert [x["id"] for x in drafts.listing()] == [d["id"]]


@pytest.mark.parametrize("bad", ["", "   ", None, "x" * 8001])
def test_error_an_empty_or_huge_request_is_refused(jobs, bad):
    with pytest.raises(drafts.DraftError):
        drafts.create(bad)


@pytest.mark.parametrize("name", ["../x", ".project", ".draft-x", "issue-1", None])
def test_error_only_draft_names_are_drafts(jobs, name):
    assert not drafts.valid(name)
    with pytest.raises(drafts.DraftError):
        drafts.load(name)


def test_happy_questions_are_checked_and_answers_kept_only_for_them(jobs):
    d = drafts.create("r")
    d = drafts.add_agent_turn(d, " found it ", {"questions": QUESTIONS + ["junk", {"question": ""}], "concern": "maybe done"})
    turn = drafts.last_agent(d)
    assert turn["notes"] == "found it" and turn["concern"] == "maybe done"
    assert turn["questions"] == [{"id": "scope", "question": "Which part?", "why": "", "options": ["board", "hub"], "multi": False},
                                 {"id": "q2", "question": "Why now?", "why": "", "options": [], "multi": False}]
    assert not drafts.waiting_for_agent(d) and drafts.rounds(d) == 1
    d = drafts.add_owner_turn(d, {"answers": {"scope": " hub ", "nope": "x", "q2": ""}})
    assert d["turns"][-1]["answers"] == {"scope": "hub"}
    message = drafts.owner_message(d)
    assert "**Which part?**\n  hub" in message and "Left unanswered" in message and "Why now?" in message


def test_error_the_owner_cannot_jump_the_agent_or_send_nothing(jobs):
    d = drafts.create("r")
    with pytest.raises(drafts.DraftError, match="has not answered yet"):
        drafts.add_owner_turn(d, {"feedback": "x"})
    d = drafts.add_agent_turn(d, "", {"questions": QUESTIONS})
    for turn, message in (({"answers": {}}, "answer at least one"), ({"answers": {"nope": "x"}}, "answer at least one"),
                          ({"feedback": " "}, "what should change"), ({}, "nothing to add")):
        with pytest.raises(drafts.DraftError, match=message):
            drafts.add_owner_turn(d, turn)
    with pytest.raises(drafts.DraftError, match="neither questions nor a draft"):
        drafts.add_agent_turn(drafts.create("r2"), "text only", {})


def test_happy_a_draft_of_the_issue_is_kept_and_the_interview_becomes_research_notes(jobs):
    d = drafts.create("faster hub")
    d = drafts.add_agent_turn(d, "hub.py is slow", {"questions": QUESTIONS})
    d = drafts.add_owner_turn(d, {"answers": {"scope": "hub"}})
    d = drafts.add_agent_turn(d, "plan", {"issue": {"title": " Faster   hub ", "body": "b", "labels": "perf", "points": True}, "questions": QUESTIONS})
    issue = drafts.last_issue(d)
    assert issue == {"title": "Faster hub", "body": "b", "labels": ["perf"], "type": "", "points": None}
    assert "questions" not in drafts.last_agent(d)                       # a draft wins over more questions
    d = drafts.add_owner_turn(d, {"feedback": "add a test"})
    assert "add a test" in drafts.owner_message(d)
    notes = drafts.research_notes(d)
    for text in ("faster hub", "hub.py is slow", "**Which part?**\n  hub", "add a test"):
        assert text in notes
    d = drafts.add_agent_turn(d, "", {"issue": {"title": "T"}})
    d = drafts.add_owner_turn(d, {"write_now": True})
    assert "written now" in drafts.owner_message(d)


def test_happy_old_finished_drafts_are_pruned_and_can_be_removed(jobs, monkeypatch):
    monkeypatch.setattr(drafts, "KEEP", 1)
    old = drafts.create("one")
    old["created_issue"] = {"ticket": "issue-1"}
    drafts.save(old)
    keep = drafts.create("two")
    assert [x["id"] for x in drafts.listing()] == [keep["id"]]
    drafts.remove(keep["id"])
    assert drafts.listing() == []


# ---- the runner's interview step ------------------------------------------------------------

@pytest.fixture
def run(sandbox, monkeypatch):
    from factory import runner
    for k, v in sandbox.env.items():
        if k in ("JOBS_DIR", "FACTORY_DIR", "FACTORY_CONFIG", "HOME"):
            monkeypatch.setenv(k, v)
    monkeypatch.setattr(runner, "JOBS_DIR", sandbox.jobs)
    with __import__("factory.core.paths", fromlist=["x"]).use_jobs_dir(sandbox.jobs):
        draft = drafts.create("add dark mode")
    replies, prompts = [], []

    def agent(adapter, env, prompt, cwd, log, timeout, **options):
        prompts.append((prompt, options.get("session")))
        return {"text": replies.pop(0), "session": "s1", "ok": True}
    monkeypatch.setattr(runner, "prepare", lambda cfg, job, req: ("work", {}, type("A", (), {"capabilities": ("resume",)})()))
    monkeypatch.setattr(runner, "run_agent", agent)
    monkeypatch.setattr(runner, "dash", lambda *a: None)
    monkeypatch.setattr(runner.tracker, "new_issue_fields", lambda cfg: {"tracker": "github", "labels": True, "points": False, "types": [], "assign": True})
    return type("R", (), {"runner": runner, "id": draft["id"], "job": sandbox.jobs / draft["id"], "replies": replies, "prompts": prompts,
                          "load": lambda self: json.loads((self.job / "draft.json").read_text())})()


def block(data):
    return "```factory\n" + json.dumps(data) + "\n```"


def test_happy_the_agent_reads_the_repos_and_asks_then_drafts_resuming_its_session(run):
    (run.job.parent / ".todos.json").write_text(json.dumps([{"ticket": "issue-3", "summary": "dark theme"}]))
    run.replies.append("app/theme.py has no dark palette\n\n" + block({"questions": QUESTIONS, "concern": "issue-3 looks the same"}))
    run.runner.interview(run.id, run.job, None)
    prompt, session = run.prompts[-1]
    assert session is None and "add dark mode" in prompt and "issue-3 (open task): dark theme" in prompt and '"tracker": "github"' in prompt
    d = run.load()
    assert d["turns"][-1]["questions"][0]["id"] == "scope" and d["turns"][-1]["notes"] == "app/theme.py has no dark palette"
    assert d["session"] == "s1" and d["error"] == ""
    run.runner.interview(run.id, run.job, None)                             # nothing new from the owner: no agent run
    assert len(run.prompts) == 1
    drafts.save(dict(d, turns=d["turns"] + [{"role": "owner", "answers": {"scope": "hub"}}]))
    run.replies.append("ok\n\n" + block({"issue": {"title": "Dark mode", "body": "## Context"}}))
    run.runner.interview(run.id, run.job, None)
    prompt, session = run.prompts[-1]
    assert session == "s1" and prompt.startswith("## The owner's answers")   # resumed: only the new turn is sent
    assert drafts.last_issue(run.load())["title"] == "Dark mode"


def test_happy_after_three_rounds_the_agent_is_told_to_write_it(run):
    d = run.load()
    for n in range(3):
        d["turns"] += [{"role": "agent", "notes": "", "questions": drafts.clean_questions(QUESTIONS)}, {"role": "owner", "answers": {"scope": "x"}}]
    drafts.save(d)
    run.replies.append(block({"issue": {"title": "T"}}))
    run.runner.interview(run.id, run.job, None)
    assert "this time return the draft of the issue" in run.prompts[-1][0]


def test_unhappy_an_answer_without_questions_or_draft_is_kept_as_the_error_and_can_be_retried(run):
    run.replies.append("I think it is fine")
    with pytest.raises(run.runner.RunnerError, match="neither questions nor a draft"):
        run.runner.interview(run.id, run.job, None)
    d = run.load()
    assert "neither questions" in d["error"] and drafts.waiting_for_agent(d)
    run.replies.append(block({"questions": QUESTIONS}))
    run.runner.interview(run.id, run.job, None)
    assert run.load()["error"] == ""


def test_happy_the_command_hands_a_draft_to_the_runner_and_drafts_are_not_read_by_other_agents(run, sandbox):
    sandbox.make_job("T-1")
    folders = run.runner.read_dirs(sandbox.jobs / "T-1")
    assert run.job not in folders


# ---- the board ------------------------------------------------------------------------------

@pytest.fixture
def board(tmp_path, monkeypatch):
    from test_hub_page import board_module
    monkeypatch.setenv("JOBS_DIR", str(tmp_path / "jobs"))
    monkeypatch.setenv("RESEARCH_DIR", str(tmp_path / "research"))
    (tmp_path / "jobs").mkdir()
    module = board_module()
    started, made = [], []
    module.start_runner = lambda ticket, command="check", before=None, extra=(): started.append((ticket, command)) or None
    module.task_settings = lambda: {"tracker": {"type": "github", "repo": "o/r"}}
    module.tracker.new_issue_fields = lambda cfg: {"tracker": "github", "labels": True, "points": False, "types": [], "assign": True}
    module.tracker.create_issue = lambda cfg, issue: made.append(issue) or {"ticket": "issue-5", "url": "https://x/5", "warnings": []}
    module._refresh_soon = lambda: None
    server = ThreadingHTTPServer(("127.0.0.1", 0), module.Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    yield type("B", (), {"m": module, "port": server.server_address[1], "started": started, "made": made, "tmp": tmp_path})
    server.shutdown()


def ask(b, path, body=None):
    from conftest import WebKey
    sent = {"Content-Type": "application/json", **(WebKey(None).headers() if body is not None else {})}   # a POST carries the key
    request = urllib.request.Request(f"http://127.0.0.1:{b.port}{path}", method="POST" if body is not None else "GET",
                                     data=None if body is None else json.dumps(body).encode(), headers=sent)
    try:
        with urllib.request.urlopen(request, timeout=10) as r:
            return r.status, json.loads(r.read())
    except urllib.error.HTTPError as e:
        return e.code, json.loads(e.read())


@pytest.fixture(autouse=True)
def _restore_tracker(monkeypatch):
    # the board fixture replaces these on the shared module: put them back after each test
    monkeypatch.setattr(tracker, "new_issue_fields", tracker.new_issue_fields)
    monkeypatch.setattr(tracker, "create_issue", tracker.create_issue)


def test_happy_the_board_runs_the_interview_and_opens_the_issue_only_on_the_owners_click(board):
    code, made = ask(board, "/api/issue-draft", {"request": "dark mode"})
    assert code == 200 and made["error"] == "" and board.started == [(made["id"], "interview")]
    did = made["id"]
    code, d = ask(board, f"/api/issue-draft/{did}")
    assert code == 200 and d["waiting"] and not d["running"] and d["fields"]["tracker"] == "github" and "session" not in d
    code, said = ask(board, f"/api/issue-draft/{did}/create", {"issue": {"title": "T"}})
    assert code == 400 and "still working" in said and board.made == []
    with __import__("factory.core.paths", fromlist=["x"]).use_jobs_dir(board.tmp / "jobs"):
        drafts.add_agent_turn(drafts.load(did), "found", {"questions": QUESTIONS})
    assert ask(board, f"/api/issue-draft/{did}/answer", {"answers": {"scope": "hub"}}) == (200, {"ok": True})
    assert board.started[-1] == (did, "interview")
    with __import__("factory.core.paths", fromlist=["x"]).use_jobs_dir(board.tmp / "jobs"):
        drafts.add_agent_turn(drafts.load(did), "plan", {"issue": {"title": "Dark mode", "body": "b"}})
    code, opened = ask(board, f"/api/issue-draft/{did}/create", {"issue": {"title": "Dark mode", "body": "b2", "labels": ["ui"]}, "assign": True})
    assert code == 200 and opened["ticket"] == "issue-5" and opened["url"] == "https://x/5"
    assert board.made == [{"title": "Dark mode", "body": "b2", "labels": ["ui"], "assign": True}]
    notes = (board.tmp / "research" / "issue-5" / "interview.md").read_text()
    assert not (board.tmp / "research" / "issue-5" / "research.md").exists()      # no "research ✓" without research
    assert "dark mode" in notes and "**Which part?**\n  hub" in notes
    assert ask(board, f"/api/issue-draft/{did}/create", {"issue": {"title": "again"}})[0] == 400       # never twice
    code, listing = ask(board, "/api/issue-drafts")
    assert listing["drafts"][0]["opened"]["ticket"] == "issue-5"
    assert ask(board, f"/api/issue-draft/{did}/start", {}) == (200, {"ok": True, "ticket": "issue-5"})
    assert board.started[-1] == ("issue-5", "start") and (board.tmp / "jobs" / "issue-5" / "state.json").is_file()


def test_error_the_board_refuses_bad_drafts_and_says_what_the_tracker_said(board):
    assert ask(board, "/api/issue-draft", {"request": " "})[0] == 400
    assert ask(board, "/api/issue-draft/..%2Fx/answer", {"feedback": "x"})[0] == 404
    assert ask(board, "/api/issue-draft/.draft-20260101T000000000Z/delete", {})[0] == 404
    _, made = ask(board, "/api/issue-draft", {"request": "r"})
    did = made["id"]
    assert ask(board, f"/api/issue-draft/{did}/start", {})[0] == 409                                   # not opened yet
    assert ask(board, f"/api/issue-draft/{did}/answer", {"feedback": "x"})[0] == 400                   # the agent has not answered
    with __import__("factory.core.paths", fromlist=["x"]).use_jobs_dir(board.tmp / "jobs"):
        drafts.add_agent_turn(drafts.load(did), "", {"issue": {"title": "T"}})

    def refuse(cfg, issue):
        raise TrackerError("gh api failed: label")
    board.m.tracker.create_issue = refuse
    code, said = ask(board, f"/api/issue-draft/{did}/create", {"issue": {"title": "T"}})
    assert code == 502 and "gh api failed: label" in said
    assert ask(board, f"/api/issue-draft/{did}/retry", {})[0] == 409                                   # nothing to answer
    assert ask(board, f"/api/issue-draft/{did}/delete", {}) == (200, {"ok": True})
    assert ask(board, f"/api/issue-draft/{did}")[0] == 404


def test_happy_the_spec_and_research_agents_read_the_interview(run, sandbox, monkeypatch):
    sandbox.make_job("issue-5")
    job = sandbox.jobs / "issue-5"
    (job / "ticket.md").write_text("# issue-5 — dark mode\n")
    monkeypatch.setattr(run.runner, "FACTORY_DIR", sandbox.root / "engine")
    notes = run.runner.FACTORY_DIR / "research" / "issue-5"
    notes.mkdir(parents=True)
    (notes / "interview.md").write_text("trigger: follow the system setting\n")
    monkeypatch.setattr(run.runner.config, "load", lambda: {"repos": []})
    monkeypatch.setattr(run.runner.pack, "prompt", lambda name, cfg=None: f"# {name}")
    run.replies.append(block({"ready": False, "questions": [{"id": "a", "question": "b"}]}))
    monkeypatch.setattr(run.runner.refinement, "ask", lambda name: None)
    monkeypatch.setattr(run.runner.tracker, "kind", lambda cfg: "local")
    run.runner.write_spec({"repos": []}, job, None)
    assert "## Interview before the task was opened\n\ntrigger: follow the system setting" in run.prompts[-1][0]
    run.replies.append("notes")
    run.runner.research("issue-5", job, None)
    assert "## Interview before the task was opened\n\ntrigger: follow the system setting" in run.prompts[-1][0]
    assert (notes / "interview.md").read_text() == "trigger: follow the system setting\n"     # research writes its own file


def test_happy_an_issue_opened_and_assigned_is_in_to_do_at_once_else_in_the_backlog(board):
    m = board.m
    m.TODOS_CACHE.write_text(json.dumps([{"ticket": "issue-1", "summary": "old"}]))
    m._list_at_once({"tracker": {"type": "github", "repo": "o/r"}}, "issue-5", "Dark mode", mine=True)
    listed = json.loads(m.TODOS_CACHE.read_text())
    assert [t["ticket"] for t in listed] == ["issue-5", "issue-1"] and listed[0]["mine"] and listed[0]["project"] == "o/r"
    m._list_at_once({"tracker": {"type": "github", "repo": "o/r"}}, "issue-5", "Dark mode", mine=True)
    assert len(json.loads(m.TODOS_CACHE.read_text())) == 2                        # never twice
    on = {"tracker": {"type": "github", "repo": "o/r", "backlog": {"enabled": True}}}
    m._list_at_once(on, "issue-6", "Not mine", mine=False)
    assert json.loads(m.BACKLOG_CACHE.read_text())[0]["ticket"] == "issue-6"
    m._list_at_once({"tracker": {"type": "github", "repo": "o/r"}}, "issue-7", "Nowhere", mine=False)
    assert "issue-7" not in m.TODOS_CACHE.read_text() + m.BACKLOG_CACHE.read_text()   # no backlog: the refresh finds it
    m._list_at_once({"tracker": {"type": "local", "dir": "t"}}, "fix-it", "Fix it", mine=False)
    assert json.loads(m.TODOS_CACHE.read_text())[0]["ticket"] == "fix-it"           # a local task is always yours


def test_happy_the_board_lists_the_new_issue_when_it_opens_it(board):
    board.m._list_at_once = lambda cfg, ticket, title, mine: board.made.append(("listed", ticket, title, mine))
    _, made = ask(board, "/api/issue-draft", {"request": "r"})
    with __import__("factory.core.paths", fromlist=["x"]).use_jobs_dir(board.tmp / "jobs"):
        drafts.add_agent_turn(drafts.load(made["id"]), "", {"issue": {"title": "T"}})
    ask(board, f"/api/issue-draft/{made['id']}/create", {"issue": {"title": "T"}, "assign": True})
    assert board.made[-1] == ("listed", "issue-5", "T", True)


def test_happy_a_draft_waiting_only_counts_as_stalled_once_the_agent_had_time_to_start(board):
    _, made = ask(board, "/api/issue-draft", {"request": "r"})
    assert ask(board, f"/api/issue-draft/{made['id']}")[1]["stalled"] is False      # just asked
    paths_ = __import__("factory.core.paths", fromlist=["x"])
    with paths_.use_jobs_dir(board.tmp / "jobs"):
        d = drafts.load(made["id"])
        d["turns"][-1]["ts"] = "2000-01-01T00:00:00Z"                          # the format drafts writes
        drafts.save(d)
    assert ask(board, f"/api/issue-draft/{made['id']}")[1]["stalled"] is True
    assert ask(board, f"/api/issue-draft/{made['id']}/retry", {})[0] == 200        # and it can be started again


def test_happy_a_refresh_keeps_a_just_opened_issue_until_the_tracker_lists_it(board, monkeypatch):
    m = board.m
    m.JUST_OPENED.clear()
    m._list_at_once({"tracker": {"type": "github", "repo": "o/r"}}, "issue-10", "New", mine=True)
    old = {"ticket": "issue-1", "summary": "old"}
    assert [t["ticket"] for t in m._keep_just_opened("todos", [old])] == ["issue-10", "issue-1"]   # not listed yet
    assert m._keep_just_opened("backlog", [], taken={"issue-10"}) == []        # never in both lists
    assert "issue-10" in m.JUST_OPENED
    assert [t["ticket"] for t in m._keep_just_opened("todos", [{"ticket": "issue-10"}, old])] == ["issue-10", "issue-1"]
    assert "issue-10" not in m.JUST_OPENED                                     # the tracker has it: forgotten
    m._list_at_once({"tracker": {"type": "github", "repo": "o/r"}}, "issue-11", "Late", mine=True)
    monkeypatch.setattr(m, "JUST_OPENED_FOR", -1)
    assert m._keep_just_opened("todos", [old]) == [old] and not m.JUST_OPENED    # too old to keep guessing


def test_happy_the_refresh_writes_a_just_opened_issue_the_tracker_does_not_list_yet(board, monkeypatch):
    m = board.m
    m.JUST_OPENED.clear()
    m._list_at_once({"tracker": {"type": "github", "repo": "o/r"}}, "issue-10", "New", mine=True)
    monkeypatch.setattr(m, "refreshable_tickets", lambda: [])
    monkeypatch.setattr(m.task_cache, "todos", lambda: [])                    # GitHub's list lags behind
    monkeypatch.setattr(m.task_cache, "backlog", lambda taken: [{"ticket": "issue-10", "mine": True}][:0 if "issue-10" in taken else 1])
    monkeypatch.setattr(m.tracker, "backlog_enabled", lambda cfg: True)
    m._run_checks()
    assert [t["ticket"] for t in json.loads(m.TODOS_CACHE.read_text())] == ["issue-10"]
    assert json.loads(m.BACKLOG_CACHE.read_text()) == []
