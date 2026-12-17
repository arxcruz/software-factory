"""What the review of the multi-project work found."""
import json
import os
import threading
from pathlib import Path

import pytest
import yaml

from factory import cli as cli_module
from factory.core import hub, paths, project_config, projects, serve, setup

from test_hub import call, form, server  # noqa: F401  (the hub fixtures)
from test_hub import box  # noqa: F401  (the hub's own fixture, which `server` uses)


@pytest.fixture
def home(sandbox, monkeypatch):
    for key in ("FACTORY_DIR", "FACTORY_CONFIG", "JOBS_DIR"):
        sandbox.env.pop(key)
    sandbox.env["FACTORY_PROJECTS_FILE"] = str(sandbox.root / "projects.yaml")
    monkeypatch.setattr(os, "environ", dict(sandbox.env))
    monkeypatch.setattr(setup, "make_venv", lambda folder, say: False)
    return sandbox


# ---- setup keeps working for a single clone that has a project registered next to it ----

def test_happy_a_clone_with_its_own_config_still_sets_itself_up_when_a_project_exists(home, monkeypatch):
    workspace = home.root / "ws"
    engine = workspace / "factory"
    (engine / ".claude" / "skills" / "factory").mkdir(parents=True)
    (engine / "config.yaml").write_text("project: {owner: t}\n")
    monkeypatch.setattr(paths, "ENGINE", engine)
    projects.create("other", str(home.root / "other"), answers={}, say=lambda s: None)
    said = []
    setup.run("", False, said.append, said.append)
    assert "linked: /factory skill" in said and (workspace / ".claude" / "settings.json").is_file()
    assert not any("create project" in s for s in said)


def test_happy_configure_runs_the_wizard_even_for_a_bare_engine_with_projects(home, monkeypatch):
    engine = home.root / "ws" / "factory"
    (engine / ".claude" / "skills" / "factory").mkdir(parents=True)
    monkeypatch.setattr(paths, "ENGINE", engine)
    projects.create("other", str(home.root / "other"), answers={}, say=lambda s: None)
    asked = []
    monkeypatch.setattr(setup.proc, "stream", lambda cmd, **kw: asked.append(cmd[-1]) or 0)
    setup.run("configure", False, lambda s: None, lambda s: None)
    assert asked == ["configure"]


def test_happy_a_bare_engine_with_projects_points_at_create_project(home, monkeypatch):
    engine = home.root / "ws" / "factory"
    engine.mkdir(parents=True)
    monkeypatch.setattr(paths, "ENGINE", engine)
    projects.create("other", str(home.root / "other"), answers={}, say=lambda s: None)
    said = []
    setup.run("", False, said.append, said.append)
    assert said[-1] == "done. next: factory create project <name> --dir <directory>"


# ---- the hub answers with a reason, not a dropped connection ----------------------------

def test_error_a_folder_that_cannot_be_written_comes_back_as_a_reason(server, box, monkeypatch):
    def boom(*a, **k):
        raise PermissionError(13, "Permission denied", "/home/x")
    monkeypatch.setattr(projects, "create", boom)
    status, data = call(server, "/api/projects", form())
    assert status == 500 and "PermissionError" in data["error"] and "Permission denied" in data["error"]


@pytest.mark.parametrize("bad", [{"tracker": "x"}, {"ci": ["x"]}, {"repos": "x"}, {"repos": 3}])
def test_error_a_section_that_is_not_the_right_shape_is_refused(server, box, bad):
    status, data = call(server, "/api/projects", form(**bad))
    assert status == 400 and "expected" in data["error"]


def test_happy_a_repository_row_that_is_not_an_object_is_ignored(server, box):
    assert call(server, "/api/projects", form(repos=["junk", {"name": "app"}]))[0] == 200


# ---- a failed create takes back what it made -------------------------------------------

def test_happy_a_failed_create_removes_the_folders_it_made(home, monkeypatch):
    monkeypatch.setattr(projects, "register", lambda name, folder: (_ for _ in ()).throw(OSError("disk")))
    target = home.root / "new" / "deeper" / "proj"
    with pytest.raises(OSError):
        projects.create("p", str(target), answers={}, say=lambda s: None)
    assert not (home.root / "new").exists()


def test_happy_a_failed_create_leaves_an_existing_empty_folder_empty(home, monkeypatch):
    monkeypatch.setattr(projects, "register", lambda name, folder: (_ for _ in ()).throw(OSError("disk")))
    target = home.root / "empty"
    target.mkdir()
    with pytest.raises(OSError):
        projects.create("p", str(target), answers={}, say=lambda s: None)
    assert target.is_dir() and list(target.iterdir()) == []


def test_happy_a_failed_create_keeps_what_was_already_in_the_folder(home, monkeypatch):
    monkeypatch.setattr(projects, "register", lambda name, folder: (_ for _ in ()).throw(OSError("disk")))
    target = home.root / "mine"
    (target / "keep").mkdir(parents=True)
    (target / "keep" / "x").write_text("x")
    (target / "notes.txt").write_text("n")
    with pytest.raises(OSError):
        projects.create("p", str(target), answers={}, say=lambda s: None)
    assert sorted(p.name for p in target.iterdir()) == ["keep", "notes.txt"]


def test_happy_a_retry_after_the_cause_is_fixed_works_from_the_hub(server, box, monkeypatch):
    real = projects.register
    monkeypatch.setattr(projects, "register", lambda name, folder: (_ for _ in ()).throw(OSError("disk")))
    target = box.root / "home" / "retry" / "p"
    assert call(server, "/api/projects", form(dir=str(target)))[0] == 500
    monkeypatch.setattr(projects, "register", real)
    assert call(server, "/api/projects", form(dir=str(target)))[0] == 200


# ---- the registry survives creations at the same time -----------------------------------

def test_happy_projects_created_at_once_are_all_registered(home):
    errors = []

    def make(i):
        try:
            projects.register(f"p{i}", home.root / f"d{i}")
        except Exception as e:  # pragma: no cover - the failure is what the test reports
            errors.append(e)
    threads = [threading.Thread(target=make, args=(i,)) for i in range(25)]
    [t.start() for t in threads]
    [t.join() for t in threads]
    assert not errors
    assert sorted(paths.registered_projects()) == sorted(f"p{i}" for i in range(25))
    assert not list(home.root.glob("projects.yaml.*.tmp"))


# ---- is this process ours: the script's name, not a substring ---------------------------

@pytest.mark.parametrize("command,ours", [
    ("/usr/bin/python3 /x/dashboard/server.py --no-open", True),
    ("python /x/dashboard/hub.py --no-open", True),
    ("python /x/github.py", False), ("python /x/sub.py", False), ("vim notes-about-server.py.txt", False),
    ("python -m http.server", False)])
def test_security_only_our_scripts_count_as_our_processes(monkeypatch, command, ours):
    class Out:
        stdout = command
    monkeypatch.setattr(serve.subprocess, "run", lambda *a, **k: Out())
    assert serve._is_ours(os.getpid()) is ours


# ---- an abbreviated flag must not slip past project selection ---------------------------

def test_usage_an_abbreviated_project_flag_is_refused(cli):
    r = cli.python("--proj", "beta", "list", "jobs")
    assert r.rc == 2 and "unrecognized arguments" in r.err or "invalid choice" in r.err


# ---- "false" must not switch unattended work on ----------------------------------------

@pytest.mark.parametrize("value,expected", [(True, True), (False, False), ("yes", True), ("TRUE", True),
                                            ("no", False), ("false", False), ("off", False), ("0", False),
                                            ("", False), (None, False)])
def test_security_the_scheduler_flag_is_read_as_yes_or_no(value, expected):
    data = project_config.build_config({"project": {"name": "x"}, "scheduler": {"enabled": value}})
    assert data["scheduler"]["enabled"] is expected


def test_error_a_scheduler_flag_that_is_not_yes_or_no_is_refused():
    with pytest.raises(project_config.InvalidAnswers) as e:
        project_config.build_config({"project": {"name": "x"}, "scheduler": {"enabled": "maybe"}})
    assert any("scheduler.enabled" in p for p in e.value.problems)
