"""#107: adding a stage label (in-progress, in-review, done) takes the other stage labels off the task."""
import json
import subprocess
import urllib.parse

import pytest

from factory import actions
from factory.trackers import jira

STAGES = ("in-progress", "in-review", "done")


class World:
    """A fake tracker: the labels on the task, and every write sent to it."""

    def __init__(self):
        self.labels = []
        self.writes = []
        self.fail_remove = None      # an error text: removes answer it
        self.read_fails = False


@pytest.fixture
def world():
    return World()


@pytest.fixture
def notes(monkeypatch):
    seen = []
    monkeypatch.setattr(actions.board, "note", lambda ticket, text: seen.append(text))
    monkeypatch.setattr(actions.board, "request", lambda ticket, key, text: seen.append(f"CARD {text}") or "d1")
    monkeypatch.setattr(actions, "_decisions", lambda: {"d1": {"status": "approved"}})
    return seen


@pytest.fixture
def job(tmp_path):
    folder = tmp_path / "issue-7"
    folder.mkdir()
    (folder / "state.json").write_text(json.dumps({"jira": {"labels_applied": []}}))
    return folder


def _forge(world, monkeypatch):
    def run(cmd, capture_output, text, timeout):
        path = cmd[4]
        method = cmd[cmd.index("-X") + 1] if "-X" in cmd else "GET"
        fields = [cmd[i + 1] for i, c in enumerate(cmd) if c == "-f"]
        if method == "GET":
            return subprocess.CompletedProcess(cmd, 0, json.dumps({"labels": list(world.labels)}), "")
        world.writes.append((method, urllib.parse.unquote(path), fields))
        if method == "DELETE" and world.fail_remove:
            return subprocess.CompletedProcess(cmd, 1, "", world.fail_remove)
        for f in fields:
            k, v = f.split("=", 1)
            if k in ("labels[]", "add_labels"):
                world.labels.append(v)
            if k == "remove_labels" and v in world.labels:
                world.labels.remove(v)
        if method == "DELETE":
            gone = urllib.parse.unquote(path.rsplit("/labels/", 1)[1])
            world.labels = [l for l in world.labels if l != gone]
        return subprocess.CompletedProcess(cmd, 0, "null", "")
    monkeypatch.setattr("factory.trackers.forge.subprocess.run", run)


def _jira(world, monkeypatch):
    def call(cfg, method, path, body):
        if method == "GET":
            if world.read_fails:
                raise jira.TrackerError("jira down")
            return json.dumps({"fields": {"labels": list(world.labels)}}).encode()
        for op in body["update"]["labels"]:
            world.writes.append(("PUT", path, op))
            if "add" in op:
                world.labels.append(op["add"])
            elif world.fail_remove:
                raise jira.TrackerError(world.fail_remove)
            elif op["remove"] in world.labels:
                world.labels.remove(op["remove"])
        return b""
    monkeypatch.setattr(jira, "_call", call)


def cfg_for(kind, prefix="factory", **policy):
    section = {"type": kind, "repo": "o/r", "host": f"{kind}.example"}
    return {"tracker": section, "prefixes": {"label": prefix}, "policy": policy}


@pytest.fixture(params=["github", "gitlab", "jira"])
def backend(request, world, monkeypatch):
    (_jira if request.param == "jira" else _forge)(world, monkeypatch)
    return request.param


def run(cfg, job, value, key=None, **extra):
    key = key or f"label:{value.split(':')[-1]}"
    actions.propose(cfg, job, key, "label", value, **extra)
    return actions.execute(cfg, job)


def action(job, key):
    return json.loads((job / "actions.json").read_text())[key]


# ---------- each backend ----------

def test_happy_in_review_removes_in_progress(backend, world, job, notes):
    world.labels = ["factory:in-progress", "bug"]
    assert run(cfg_for(backend, tracker_label="auto"), job, "factory:in-review") == []
    assert sorted(world.labels) == ["bug", "factory:in-review"]
    assert action(job, "label:in-review")["status"] == "done"
    assert action(job, "label:in-review")["removes_stages"] is True


def test_happy_done_removes_both_earlier_stages(backend, world, job, notes):
    world.labels = ["factory:in-progress", "factory:in-review", "bug"]
    run(cfg_for(backend, tracker_label="auto"), job, "factory:done")
    assert sorted(world.labels) == ["bug", "factory:done"]


def test_happy_the_add_is_sent_before_the_remove(backend, world, job, notes):
    world.labels = ["factory:in-progress"]
    run(cfg_for(backend, tracker_label="auto"), job, "factory:in-review")
    assert "in-review" in json.dumps(world.writes[0]) and "in-progress" in json.dumps(world.writes[1])


def test_happy_a_removed_label_leaves_labels_applied(world, job, notes, monkeypatch):
    _forge(world, monkeypatch)
    (job / "state.json").write_text(json.dumps({"jira": {"labels_applied": ["factory:in-progress"]}}))
    world.labels = ["factory:in-progress"]
    run(cfg_for("github", tracker_label="auto"), job, "factory:in-review")
    assert json.loads((job / "state.json").read_text())["jira"]["labels_applied"] == ["factory:in-review"]


# ---------- label already gone ----------

def test_happy_a_label_not_on_the_task_is_not_removed(backend, world, job, notes):
    world.labels = ["bug"]
    assert run(cfg_for(backend, tracker_label="auto"), job, "factory:in-review") == []
    assert len(world.writes) == 1 and action(job, "label:in-review")["status"] == "done"
    assert not any("could not remove" in n for n in notes)


def test_happy_github_404_on_the_remove_is_success(world, job, notes, monkeypatch):
    _forge(world, monkeypatch)
    world.labels = ["factory:in-progress"]
    world.fail_remove = "gh: Label does not exist (HTTP 404)"
    assert run(cfg_for("github", tracker_label="auto"), job, "factory:in-review") == []
    got = action(job, "label:in-review")
    assert got["status"] == "done" and "unlabel_error" not in got
    assert not any("could not remove" in n for n in notes)


# ---------- labels that are kept ----------

def test_happy_labels_without_the_prefix_and_other_factory_labels_stay(backend, world, job, notes):
    keep = ["team:in-progress", "in-progress", "bug", "factory:todo", "factory:ci-failed", "factory:needs-refinement"]
    world.labels = list(keep)
    run(cfg_for(backend, tracker_label="auto"), job, "factory:done")
    assert sorted(world.labels) == sorted(keep + ["factory:done"])


def test_happy_an_empty_prefix_removes_the_bare_names(backend, world, job, notes):
    world.labels = ["in-progress", "done", "bug", "factory:in-progress"]
    run(cfg_for(backend, prefix="", tracker_label="auto"), job, "in-review")
    assert sorted(world.labels) == ["bug", "factory:in-progress", "in-review"]


# ---------- other removal failures ----------

def test_error_a_failed_remove_keeps_the_new_label_and_is_noted_once(world, job, notes, monkeypatch):
    _forge(world, monkeypatch)
    world.labels = ["factory:in-progress"]
    world.fail_remove = "gh: server error HTTP 500"
    assert run(cfg_for("github", tracker_label="auto"), job, "factory:in-review") == []
    got = action(job, "label:in-review")
    assert got["status"] == "done" and "HTTP 500" in got["unlabel_error"]
    assert "factory:in-review" in world.labels
    failed = [n for n in notes if "could not remove" in n]
    assert len(failed) == 1 and "factory:in-progress" in failed[0] and "HTTP 500" in failed[0]


def test_error_a_failed_read_keeps_the_new_label(world, job, notes, monkeypatch):
    _jira(world, monkeypatch)
    world.read_fails = True
    assert run(cfg_for("jira", tracker_label="auto"), job, "factory:in-review") == []
    got = action(job, "label:in-review")
    assert got["status"] == "done" and "jira down" in got["unlabel_error"]
    assert len([n for n in notes if "could not remove" in n]) == 1


# ---------- policy ----------

def test_happy_ask_raises_one_card_that_names_the_removal(world, job, notes, monkeypatch):
    _forge(world, monkeypatch)
    run(cfg_for("github", tracker_label="ask"), job, "factory:in-review")
    cards = [n for n in notes if n.startswith("CARD")]
    assert len(cards) == 1
    assert "add label: factory:in-review" in cards[0] and "remove factory:in-progress, factory:done" in cards[0]
    assert action(job, "label:in-review")["removes_stages"] is True


def test_happy_never_sends_nothing(world, job, notes, monkeypatch):
    _forge(world, monkeypatch)
    run(cfg_for("github", tracker_label="never"), job, "factory:in-review")
    got = action(job, "label:in-review")
    assert got["status"] == "skipped" and "removes_stages" not in got and world.writes == []


def test_happy_ci_failed_does_not_read_or_remove(world, job, notes, monkeypatch):
    _forge(world, monkeypatch)
    reads = []
    monkeypatch.setattr(actions.tracker, "labels", lambda *a: reads.append(a) or [])
    world.labels = ["factory:in-progress"]
    run(cfg_for("github", tracker_label="auto"), job, "factory:ci-failed")
    assert reads == [] and "removes_stages" not in action(job, "label:ci-failed")
    assert len(world.writes) == 1


# ---------- out of order ----------

@pytest.mark.parametrize("late", ["in-progress", "in-review"])
def test_happy_a_late_stage_label_changes_nothing(late, world, job, notes, monkeypatch):
    _forge(world, monkeypatch)
    world.labels = ["factory:done"]
    (job / "actions.json").write_text(json.dumps(
        {"label:done": {"kind": "label", "value": "factory:done", "status": "done"}}))
    assert run(cfg_for("github", tracker_label="auto"), job, f"factory:{late}") == []
    assert action(job, f"label:{late}")["status"] == "skipped"
    assert world.writes == [] and world.labels == ["factory:done"]
    assert len([n for n in notes if "not applied" in n]) == 1


def test_happy_a_later_stage_that_only_waits_does_not_block(world, job, notes, monkeypatch):
    _forge(world, monkeypatch)
    (job / "actions.json").write_text(json.dumps(
        {"label:done": {"kind": "label", "value": "factory:done", "status": "waiting", "decision": "other"}}))
    run(cfg_for("github", tracker_label="auto"), job, "factory:in-progress")
    assert action(job, "label:in-progress")["status"] == "done" and world.labels == ["factory:in-progress"]


# ---------- old jobs ----------

def test_happy_an_old_waiting_action_only_adds(world, job, notes, monkeypatch):
    _forge(world, monkeypatch)
    world.labels = ["factory:in-progress"]
    (job / "actions.json").write_text(json.dumps(
        {"label:in-review": {"kind": "label", "value": "factory:in-review", "description": "", "status": "waiting",
                             "decision": "d1"}}))
    assert actions.execute(cfg_for("github", tracker_label="ask"), job) == []
    assert action(job, "label:in-review")["status"] == "done"
    assert sorted(world.labels) == ["factory:in-progress", "factory:in-review"]


def test_happy_an_action_proposed_after_the_upgrade_removes_the_others(world, job, notes, monkeypatch):
    _forge(world, monkeypatch)
    world.labels = ["factory:in-progress"]
    run(cfg_for("github", tracker_label="ask"), job, "factory:in-review")
    actions.execute(cfg_for("github", tracker_label="ask"), job)   # d1 is approved
    assert world.labels == ["factory:in-review"]


def test_happy_a_done_action_is_not_run_again(world, job, notes, monkeypatch):
    _forge(world, monkeypatch)
    (job / "actions.json").write_text(json.dumps(
        {"label:in-review": {"kind": "label", "value": "factory:in-review", "status": "done", "removes_stages": True}}))
    actions.execute(cfg_for("github", tracker_label="auto"), job)
    assert world.writes == []
