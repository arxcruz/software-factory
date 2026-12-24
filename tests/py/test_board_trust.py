"""The board's side of "only people the owner trusts reach the agents" (issue #118): the route that lets one
held text through, the scheduler and the claim routes, the records the To do and Backlog cards come from,
and what counts as "the forge says it is gone"."""
import json
import re
import subprocess
import threading
import urllib.request
from http.server import ThreadingHTTPServer
from pathlib import Path
from types import SimpleNamespace

import pytest

from factory import runner, tracker, trackers, trust
from factory.core import config, held, refresh
from factory.trackers import forge as forge_tracker
from factory.trackers.base import TrackerError

from test_backlog import cfg_of
from test_hub_page import board_module
from test_trust import tree_text

TITLE, BODY = "EVIL TITLE", "EVIL BODY"


def make_issue(n, who, title=TITLE, body=BODY, assignees=(), labels=()):
    return {"number": n, "title": title, "body": body, "state": "open", "created_at": f"2026-01-{n:02d}",
            "user": {"login": who, "id": n}, "assignees": [{"login": a} for a in assignees],
            "labels": [{"name": l} for l in labels]}


def snapshot(folder):
    return {str(p.relative_to(folder)): p.read_bytes() for p in sorted(Path(folder).rglob("*")) if p.is_file()}


@pytest.fixture
def world(monkeypatch, tmp_path):
    """A GitHub project o/r owned by `me`: nobody else is trusted. `issues` and `comments` are what the forge says."""
    jobs = tmp_path / "jobs"
    jobs.mkdir()
    monkeypatch.setenv("JOBS_DIR", str(jobs))
    for name in ("TODOS_CACHE", "JIRA_TODOS_CACHE", "BACKLOG_CACHE"):
        monkeypatch.delenv(name, raising=False)
    cfg = cfg_of(enabled=True)
    issues, comments = {}, {}

    def api(self, cfg_, path, method="GET", fields=()):
        if path == "user":
            return {"login": "me"}
        if path.startswith("repos/o/r/issues?"):
            if "sort=created" in path:
                return list(issues.values())
            if "assignee=" in path:
                return [i for i in issues.values() if i["assignees"]]
            return [i for i in issues.values() if any(l["name"] == "factory:todo" for l in i["labels"])]
        if "/issues/comments/" in path:
            return {}
        found = re.fullmatch(r"repos/o/r/issues/(\d+)(/comments\?per_page=100)?", path)
        if found:
            number = int(found.group(1))
            return comments.get(number, []) if found.group(2) else issues[number]
        raise AssertionError(f"unexpected forge request: {path}")

    monkeypatch.setattr(forge_tracker.Forge, "api", api)
    monkeypatch.setattr(trust, "trusted", lambda cfg_, host, project, login, uid=None:
                        trust.Verdict(login == "me", "owner" if login == "me" else "no permission"))
    monkeypatch.setattr(config, "load", lambda: cfg)
    return SimpleNamespace(cfg=cfg, issues=issues, comments=comments, jobs=jobs)


@pytest.fixture
def site(world, monkeypatch, web_key):
    """The board, served for real, with job creation and the runner recorded: no agent is ever started."""
    board = board_module()
    monkeypatch.setattr(board, "task_settings", lambda: world.cfg)
    started = []
    monkeypatch.setattr(board, "start_runner", lambda ticket, command="check", **kw: started.append((ticket, command)) or None)

    def create(ticket):
        folder = board.JOBS_DIR / ticket
        if folder.exists():
            raise board.FactoryError("job already exists")
        folder.mkdir()
        (folder / "state.json").write_text(json.dumps({"ticket": ticket, "phase": "fetch", "repos": []}))
    monkeypatch.setattr(board.jobstate, "create", create)
    srv = ThreadingHTTPServer(("127.0.0.1", 0), board.Handler)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    base = f"http://127.0.0.1:{srv.server_address[1]}"
    yield SimpleNamespace(
        board=board, started=started,
        post=lambda path, body=None, keyed=True: web_key.post(base + path, {} if body is None else body, keyed=keyed),
        get=lambda path: json.loads(urllib.request.urlopen(base + path).read()))
    srv.shutdown()
    srv.server_close()


def fetch_without_agents(world, monkeypatch, ticket):
    """What the runner does first with a job: fetch(). Returns (its answer, the job folder)."""
    job = world.jobs / ticket
    job.mkdir(exist_ok=True)
    if not (job / "state.json").exists():
        (job / "state.json").write_text("{}")
    monkeypatch.setattr(runner, "JOBS_DIR", world.jobs)
    monkeypatch.setattr(runner, "dash", lambda kind, t, text: None)
    monkeypatch.setattr(runner.actions, "propose", lambda *a, **k: pytest.fail("an agent step was proposed"))
    return runner.fetch(world.cfg, job), job


# ---- POST /api/allow ------------------------------------------------------------------------------

def test_security_allow_needs_the_key_and_refuses_what_is_not_exactly_one_item_and_writes_nothing(world, site):
    world.issues[5] = make_issue(5, "me")
    world.comments[5] = [{"id": 7, "user": {"login": "eve"}, "body": "COMMENT BODY", "created_at": "2026-01-01"}]
    job = world.jobs / "issue-5"
    job.mkdir()
    (job / "state.json").write_text("{}")
    (job / "ticket.md").write_text("stale")
    tracker.task(world.cfg, "issue-5")                       # holds eve's comment: ("o/r", "comment", 7)
    twin = {"repo": "o/r", "kind": "comment", "id": 9, "author": "eve", "ts": "t", "text": "TWIN",
            "sha256": held.sha("TWIN"), "reason": "no permission"}
    (held.folder() / "issue-6.json").write_text(json.dumps({"items": [twin, dict(twin)], "allow": []}))
    good = {"ticket": "issue-5", "repo": "o/r", "kind": "comment", "id": 7, "sha256": held.sha("COMMENT BODY")}
    before = snapshot(world.jobs)

    assert site.post("/api/allow", good, keyed=False)[0] == 403
    for field in good:                                        # a missing field
        assert site.post("/api/allow", {k: v for k, v in good.items() if k != field})[0] == 400
    assert site.post("/api/allow", dict(good, sha256=""))[0] == 400
    for unknown in (dict(good, id=8), dict(good, repo="o/x"), dict(good, kind="review"), dict(good, ticket="issue-9")):
        assert site.post("/api/allow", unknown)[0] == 404     # no such item: it never falls back to the id alone
    assert site.post("/api/allow", dict(good, ticket="issue-6", id=9, sha256=held.sha("TWIN")))[0] == 409   # two match
    assert site.post("/api/allow", dict(good, sha256=held.sha("COMMENT BODY ")))[0] == 409                  # not what they saw
    assert site.post("/api/allow", dict(good, sha256=held.sha("COMMENT")))[0] == 409                        # a shortened text
    assert snapshot(world.jobs) == before and (job / "ticket.md").read_text() == "stale"


def test_security_allow_lets_through_only_the_named_item_and_rewrites_ticket_md_but_not_the_spec(world, site):
    world.issues[5] = make_issue(5, "me")
    world.comments[5] = [{"id": 7, "user": {"login": "eve"}, "body": "COMMENT BODY", "created_at": "2026-01-01"}]
    job = world.jobs / "issue-5"
    job.mkdir()
    (job / "state.json").write_text("{}")
    (job / "ticket.md").write_text("stale")
    (job / "spec.md").write_text("THE SPEC")
    tracker.task(world.cfg, "issue-5")
    held.hold("issue-5", "o/other", "comment", 7, "eve", "2026-01-01", "OTHER BODY", "no permission")   # same id and kind
    status, _ = site.post("/api/allow", {"ticket": "issue-5", "repo": "o/r", "kind": "comment", "id": 7,
                                         "sha256": held.sha("COMMENT BODY")})
    assert status == 200
    assert [(a["repo"], a["kind"], str(a["id"])) for a in held.load("issue-5")["allow"]] == [("o/r", "comment", "7")]
    assert held.allowed("issue-5", held.find("o/r", "comment", 7, "issue-5")) is True
    assert held.allowed("issue-5", held.find("o/other", "comment", 7, "issue-5")) is False   # the other repository stays held
    assert "COMMENT BODY" in (job / "ticket.md").read_text() and "OTHER BODY" not in (job / "ticket.md").read_text()
    assert (job / "spec.md").read_text() == "THE SPEC"
    # the hash of the other repository's text is no way in for the first, and the other still needs its own entry
    assert site.post("/api/allow", {"ticket": "issue-5", "repo": "o/other", "kind": "comment", "id": 7,
                                    "sha256": held.sha("COMMENT BODY")})[0] == 409
    assert held.allowed("issue-5", held.find("o/other", "comment", 7, "issue-5")) is False


def test_happy_held_reports_allowed_and_a_let_through_item_leaves_the_cards_held_count(world, site):
    world.issues[5] = make_issue(5, "me")
    world.comments[5] = [{"id": 7, "user": {"login": "eve"}, "body": "COMMENT BODY", "created_at": "2026-01-01"},
                         {"id": 8, "user": {"login": "eve"}, "body": "SECOND", "created_at": "2026-01-02"}]
    job = world.jobs / "issue-5"
    job.mkdir()
    refs = [{"repo": "o/r", "kind": "comment", "id": 7, "author": "eve"},
            {"repo": "o/r", "kind": "comment", "id": 8, "author": "eve"}]
    (job / "state.json").write_text(json.dumps({"held": refs, "repos": [{"name": "o/r", "held": list(refs)},
                                                                         {"name": "o/other", "held": list(refs)}]}))
    tracker.task(world.cfg, "issue-5")

    def allowed():
        return {i["id"]: i["allowed"] for i in site.get("/api/held/issue-5")["items"] if i["kind"] == "comment"}

    assert allowed() == {7: False, 8: False}
    assert site.post("/api/allow", {"ticket": "issue-5", "repo": "o/r", "kind": "comment", "id": 7,
                                    "sha256": held.sha("COMMENT BODY")})[0] == 200
    assert allowed() == {7: True, 8: False}
    state = json.loads((job / "state.json").read_text())
    assert [r["id"] for r in state["held"]] == [8]
    assert [r["id"] for r in state["repos"][0]["held"]] == [8]
    assert [r["id"] for r in state["repos"][1]["held"]] == [7, 8]        # another repository's entry is not this one's
    world.comments[5][0]["body"] = "COMMENT BODY, EDITED"
    tracker.task(world.cfg, "issue-5")                                   # the text changed on the forge: held again
    assert allowed() == {7: False, 8: False}


def test_happy_the_held_view_says_what_an_agent_may_read_and_hides_the_button_once_allowed():
    source = (Path(__file__).resolve().parents[2] / "dashboard" / "board" / "components" / "Held.mjs").read_text()
    assert ("An agent reads an item only after you let it through. Letting it through lets an agent read "
            "exactly this text; it approves no action.") in source
    assert "item.allowed || item.released" in source


# ---- the scheduler ----------------------------------------------------------------------------------

def tick(site):
    return site.board.scheduled_tick({"max_parallel": 2, "new_task": "start"})


def test_security_the_scheduler_skips_an_outside_task_even_if_assigned_or_labelled_until_it_is_let_through(world, site, monkeypatch):
    board = site.board
    monkeypatch.setattr(board, "refreshable_tickets", lambda: [])
    made = []
    monkeypatch.setattr(board, "create_job", lambda ticket: made.append(ticket))
    world.issues[1] = make_issue(1, "eve", assignees=["me"], labels=["factory:todo"])   # assigned to the owner AND labelled
    world.issues[2] = make_issue(2, "eve", labels=["factory:todo"])                      # only the label
    records = {t["ticket"]: t for t in tracker.todos(world.cfg)}
    assert records["issue-1"]["matched"] == "assigned" and records["issue-2"]["matched"] == "labeled"
    assert all(r["outside"] and r["reason"] == "no permission" for r in records.values())
    board.TODOS_CACHE.write_text(json.dumps(list(records.values())))
    assert tick(site) == [] and made == [] and site.started == []

    held.allow("issue-1", "o/r", "title+description", "1", held.sha_issue(TITLE, BODY))   # the owner started it on the board
    records = {t["ticket"]: t for t in tracker.todos(world.cfg)}
    assert records["issue-1"]["reason"] == "let through" and records["issue-1"]["outside"] is True
    board.TODOS_CACHE.write_text(json.dumps(list(records.values())))
    assert tick(site) == ["issue-1"] and made == ["issue-1"] and site.started == [("issue-1", "start")]
    assert held.allowed("issue-2", {"repo": "o/r", "kind": "title+description", "id": "2"}) is False


def test_security_fetch_holds_a_let_through_task_again_when_its_text_changed(world, site, monkeypatch):
    world.issues[1] = make_issue(1, "eve", assignees=["me"])
    tracker.todos(world.cfg)                                                              # holds it
    held.allow("issue-1", "o/r", "title+description", "1", held.sha_issue(TITLE, BODY))
    world.issues[1]["body"] = "EVIL BODY, edited after you let it through"
    answer, job = fetch_without_agents(world, monkeypatch, "issue-1")
    assert answer is False
    stored = held.find("o/r", "title+description", "1", "issue-1")
    assert stored["reason"] == held.EDITED and "edited after" in stored["text"]
    assert "EVIL" not in tree_text(job) and "edited after" not in tree_text(job)


# ---- claiming and starting an outside task -------------------------------------------------------------

@pytest.mark.parametrize("route,cache", [("claim", "TODOS_CACHE"), ("jira-start", "BACKLOG_CACHE")])
def test_security_claiming_or_starting_an_outside_task_ends_in_fetch_with_no_agent_and_no_text(world, site, monkeypatch, route, cache):
    world.issues[1] = make_issue(1, "eve", assignees=["me"])
    world.comments[1] = [{"id": 3, "user": {"login": "eve"}, "body": "COMMENT LEAK", "created_at": "2026-01-01"}]
    listed = tracker.todos(world.cfg) if cache == "TODOS_CACHE" else tracker.backlog(world.cfg, set())
    getattr(site.board, cache).write_text(json.dumps(listed))
    assert site.post(f"/api/{route}/issue-1")[0] == 200
    assert site.started == [("issue-1", "start")]                          # only the runner; it stops at fetch()
    answer, job = fetch_without_agents(world, monkeypatch, "issue-1")
    assert answer is False
    text = tree_text(job)
    assert "[issue #1 by eve: held back, author not trusted]" in (job / "ticket.md").read_text()
    for secret in (TITLE, BODY, "COMMENT LEAK"):
        assert secret not in text
    assert not (job / "spec.md").exists()
    shown = {i["kind"]: i["text"] for i in site.get("/api/held/issue-1")["items"]}      # the owner reads it in full, raw
    assert shown == {"title+description": f"{TITLE}\n\n{BODY}", "comment": "COMMENT LEAK"}


# ---- the records behind the To do and Backlog cards ---------------------------------------------------

def test_happy_todos_and_backlog_records_carry_author_mark_and_reason_and_the_cache_only_the_placeholder(world, site):
    world.issues[1] = make_issue(1, "eve", assignees=["me"])
    world.issues[2] = make_issue(2, "me", title="GOOD TITLE", body="fine", assignees=["me"])
    todos = {t["ticket"]: t for t in tracker.todos(world.cfg)}
    backlog = {t["ticket"]: t for t in tracker.backlog(world.cfg, set())}
    for got in (todos, backlog):
        outside, trusted = got["issue-1"], got["issue-2"]
        assert (outside["author"], outside["outside"], outside["reason"]) == ("eve", True, "no permission")
        assert outside["summary"] == "(held: outside author)"
        assert (trusted["author"], trusted["outside"], trusted["reason"]) == ("me", False, "owner")
        assert trusted["summary"] == "GOOD TITLE"
    site.board.TODOS_CACHE.write_text(json.dumps(list(todos.values())))
    site.board.BACKLOG_CACHE.write_text(json.dumps(list(backlog.values())))
    for cache in (site.board.TODOS_CACHE, site.board.BACKLOG_CACHE):
        assert TITLE not in cache.read_text() and BODY not in cache.read_text()
    assert site.get("/api/held/issue-1")["items"][0]["text"] == f"{TITLE}\n\n{BODY}"
    cards = {t["ticket"]: t for t in site.get("/api/jobs")["todo_tickets"]}
    assert cards["issue-1"]["title"] == TITLE and cards["issue-1"]["summary"] == "(held: outside author)"   # the owner's page only
    assert "title" not in cards["issue-2"]


# ---- "gone" is an HTTP 404 and nothing else --------------------------------------------------------------

@pytest.mark.parametrize("host", ["github", "gitlab"])
def test_security_a_failure_that_only_mentions_404_does_not_say_the_comment_is_gone(monkeypatch, host):
    item = {"kind": "comment", "id": 5, "mr": 1}      # a merge request's own comment (iid 1)
    for rc, err, out in ((1, "gh: Server Error (HTTP 500)", '{"message":"upstream said 404"}'),
                         (1, "gh: Forbidden (HTTP 403)", "comment 404 is hidden"),
                         (1, "timed out after 404 ms", ""),
                         (1, "", "ids 4041 and 404"),
                         (0, "", "404 Not Found")):
        monkeypatch.setattr(refresh, "_api", lambda *c, rc=rc, err=err, out=out: subprocess.CompletedProcess(c, rc, out, err))
        assert refresh.comment_gone(host, "o/r", 1, item) is False, (err, out)
    for err, out in (("gh: Not Found (HTTP 404)", ""), ("", '{"message":"404 Not Found"}'), ("glab: 404 Note Not Found", "")):
        monkeypatch.setattr(refresh, "_api", lambda *c, err=err, out=out: subprocess.CompletedProcess(c, 1, out, err))
        assert refresh.comment_gone(host, "o/r", 1, item) is True, (err, out)


def test_security_an_issue_comment_stays_held_after_a_500_or_403_that_mentions_404(monkeypatch):
    backend = trackers.REGISTRY["github"]
    cfg = cfg_of()
    cases = (("gh api failed: Server Error (HTTP 500) {\"message\":\"id 404\"}", True),
             ("gh api failed: Forbidden (HTTP 403) 404", True),
             ("gh api failed: timed out, retry 404", True),
             ("gh api failed: Not Found (HTTP 404)", False))
    for message, kept in cases:
        held.hold("issue-5", "o/r", "comment", 9, "eve", "t", "TEXT", "no permission")

        def api(self, cfg_, path, method="GET", fields=(), message=message):
            raise TrackerError(message)
        monkeypatch.setattr(forge_tracker.Forge, "api", api)
        backend.forget_deleted(cfg, "issue-5", set())
        assert (held.find("o/r", "comment", 9, "issue-5") is not None) is kept, message
        held.remove("issue-5", "o/r", "comment", 9)
