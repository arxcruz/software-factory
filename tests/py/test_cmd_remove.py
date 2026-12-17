"""factory remove project: unregister a project and keep its directory."""
from factory.core import hub, paths, projects


def make(sandbox, name):
    for key in ("FACTORY_DIR", "FACTORY_CONFIG", "JOBS_DIR"):
        sandbox.env.pop(key, None)
    return projects.create(name, str(sandbox.root / name), answers={}, say=lambda s: None)


def test_usage_needs_what_to_remove_and_a_name(cli):
    assert cli.python("remove").rc == 2
    assert cli.python("remove", "project").rc == 2
    assert cli.python("remove", "project", "a", "--bogus").rc == 2


def test_happy_the_project_is_unregistered_and_its_directory_kept(sandbox, cli, monkeypatch):
    import os
    sandbox.env["FACTORY_PROJECTS_FILE"] = str(sandbox.root / "projects.yaml")
    monkeypatch.setattr(os, "environ", dict(sandbox.env))
    folder = make(sandbox, "a")
    r = cli.python("remove", "project", "a")
    assert r.rc == 0 and "no longer registered" in r.out and "was left as it is" in r.out
    assert "a" not in paths.registered_projects() and (folder / "config.yaml").is_file()


def test_error_an_unknown_project_is_refused(sandbox, cli):
    r = cli.python("remove", "project", "ghost")
    assert r.rc == 1 and "no such project: ghost" in r.err


def test_error_a_project_whose_board_runs_is_refused(sandbox, cli, monkeypatch):
    import os
    sandbox.env["FACTORY_PROJECTS_FILE"] = str(sandbox.root / "projects.yaml")
    monkeypatch.setattr(os, "environ", dict(sandbox.env))
    make(sandbox, "a")
    monkeypatch.setattr(hub, "rows", lambda: [{"name": "a", "board": "running", "port": 8765}])
    r = cli.python("remove", "project", "a")
    assert r.rc == 1 and "is running on port 8765" in r.err
