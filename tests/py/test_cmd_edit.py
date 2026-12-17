"""factory edit project: change a project's settings, keeping the rest of its config.yaml."""
import os

import yaml

from factory.core import paths, projects


def made(sandbox, monkeypatch, name="a"):
    for key in ("FACTORY_DIR", "FACTORY_CONFIG", "JOBS_DIR"):
        sandbox.env.pop(key, None)
    sandbox.env["FACTORY_PROJECTS_FILE"] = str(sandbox.root / "projects.yaml")
    monkeypatch.setattr(os, "environ", dict(sandbox.env))
    return projects.create(name, str(sandbox.root / name), answers={}, say=lambda s: None)


def test_usage_needs_a_project_and_something_to_change(cli, sandbox, monkeypatch):
    assert cli.python("edit").rc == 2
    assert cli.python("edit", "project").rc == 2
    made(sandbox, monkeypatch)
    r = cli.python("edit", "project", "a")
    assert r.rc == 2 and "nothing to change" in r.err
    r = cli.python("edit", "project", "a", "--set", "scheduler")
    assert r.rc == 2 and "SECTION.KEY=VALUE" in r.err


def test_happy_settings_are_changed_and_values_read_as_yaml(cli, sandbox, monkeypatch):
    folder = made(sandbox, monkeypatch)
    r = cli.python("edit", "project", "a", "--set", "scheduler.enabled=yes", "--set", "scheduler.interval_minutes=5",
                   "--set", "policy.push=never")
    assert r.rc == 0 and "wrote" in r.out
    cfg = yaml.safe_load((folder / "config.yaml").read_text())
    assert cfg["scheduler"] == {"enabled": True, "interval_minutes": 5} and cfg["policy"]["push"] == "never"


def test_error_an_unknown_project_and_bad_values_are_refused(cli, sandbox, monkeypatch):
    r = cli.python("edit", "project", "ghost", "--set", "ci.type=none")
    assert r.rc == 1 and "no such project: ghost" in r.err
    folder = made(sandbox, monkeypatch)
    before = (folder / "config.yaml").read_text()
    r = cli.python("edit", "project", "a", "--set", "policy.push=sometimes", "--set", "repos.x=1")
    assert r.rc != 0 and (folder / "config.yaml").read_text() == before
