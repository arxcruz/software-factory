"""Taking a project out of the registry, and the waiting-approvals count on the hub list."""
import json
import os

import pytest

from factory.core import hub, paths, projects, serve

from test_hub import box, call, form, server  # noqa: F401  (the hub fixtures)


def make(box, name):
    return projects.create(name, str(box.root / name), answers={}, say=lambda s: None)


def test_happy_remove_unregisters_and_keeps_the_directory(box):
    folder = make(box, "a")
    make(box, "b")
    (folder / "jobs" / "T-1").mkdir(parents=True)
    projects.unregister("a")
    assert sorted(paths.registered_projects()) == ["b"]
    assert (folder / "config.yaml").is_file() and (folder / "jobs" / "T-1").is_dir()


def test_happy_the_registry_keeps_everything_else_when_one_is_removed(box):
    make(box, "a")
    make(box, "b")
    projects.unregister("a")
    assert paths.registered_projects()["b"] == (box.root / "b").resolve() or "b" in paths.registered_projects()


def test_error_removing_an_unknown_project_is_refused(box):
    make(box, "a")
    with pytest.raises(Exception, match="no such project: nope"):
        projects.unregister("nope")


def test_happy_the_hub_removes_a_project_and_leaves_its_directory(server, box):
    folder = make(box, "a")
    status, data = call(server, "/api/projects/a/remove", {})
    assert status == 200 and "left as it is" in data["output"]
    assert call(server, "/api/projects")[1]["projects"] == [] and folder.is_dir()


def test_happy_the_hub_can_remove_a_project_whose_directory_is_gone(server, box):
    import shutil
    folder = make(box, "a")
    shutil.rmtree(folder)
    assert call(server, "/api/projects")[1]["projects"][0]["problem"] == "directory is missing"
    assert call(server, "/api/projects/a/remove", {})[0] == 200
    assert call(server, "/api/projects")[1]["projects"] == []


def test_error_the_hub_refuses_to_remove_a_running_board_or_an_unknown_project(server, box, monkeypatch):
    make(box, "a")
    assert call(server, "/api/projects/ghost/remove", {})[0] == 404
    monkeypatch.setattr(hub, "_board", lambda folder, port: "running")
    monkeypatch.setattr(serve, "port_up", lambda port: True)
    status, data = call(server, "/api/projects/a/remove", {})
    assert status == 400 and "stop the board" in data["error"]
    assert "a" in paths.registered_projects()


def test_security_removing_from_another_site_is_refused(server, box):
    make(box, "a")
    status, _ = call(server, "/api/projects/a/remove", {}, headers={"Origin": "http://evil.example"})
    assert status == 403 and "a" in paths.registered_projects()


def decisions(folder, *statuses):
    (folder / "jobs").mkdir(exist_ok=True)
    with open(folder / "jobs" / ".decisions.json", "w") as f:
        for i, s in enumerate(statuses, 1):
            f.write(json.dumps({"id": i, "ticket": "T-1", "status": s}) + "\n")


def test_happy_the_list_counts_each_projects_waiting_approvals(server, box):
    a, b, c = make(box, "a"), make(box, "b"), make(box, "c")
    decisions(a, "pending", "approved", "pending")
    decisions(b, "declined")
    shown = {p["name"]: p["waiting"] for p in call(server, "/api/projects")[1]["projects"]}
    assert shown == {"a": 2, "b": 0, "c": 0}


def test_happy_a_project_with_a_missing_directory_shows_none_waiting(server, box):
    import shutil
    shutil.rmtree(make(box, "a"))
    assert call(server, "/api/projects")[1]["projects"][0]["waiting"] == 0
