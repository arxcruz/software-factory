"""Which project a command works on: --project, FACTORY_PROJECT, the current
directory, FACTORY_DIR, and last the engine's own directory."""
import json
import os
from pathlib import Path

import pytest

from factory import cli as cli_module
from factory.core import paths


@pytest.fixture
def two(sandbox, tmp_path):
    """Two projects, each with its own config and jobs, and a registry naming them."""
    folders = {}
    for name in ("alpha", "beta"):
        folder = tmp_path / "projects" / name
        folder.mkdir(parents=True)
        (folder / "config.yaml").write_text(f"project: {{name: {name}, owner: {name}-owner}}\nrepos: []\n")
        folders[name] = folder
    registry = tmp_path / "projects.yaml"
    registry.write_text("projects:\n" + "".join(f"  {n}: {f}\n" for n, f in folders.items()))
    for key in ("FACTORY_DIR", "FACTORY_CONFIG", "JOBS_DIR"):
        sandbox.env.pop(key)
    sandbox.env["FACTORY_PROJECTS_FILE"] = str(registry)
    sandbox.projects = folders
    return sandbox


def test_the_flag_picks_a_registered_project(cli, two):
    assert cli.python("--project", "alpha", "get", "project.name").out.strip() == "alpha"
    assert cli.python("--project", "beta", "get", "project.name").out.strip() == "beta"
    assert cli.python("--project=beta", "get", "project.name").out.strip() == "beta"


def test_the_flag_takes_a_directory_too(cli, two):
    assert cli.python("--project", str(two.projects["beta"]), "get", "project.name").out.strip() == "beta"


def test_the_environment_picks_a_project(cli, two):
    assert cli.python("get", "project.name", env={"FACTORY_PROJECT": "beta"}).out.strip() == "beta"


def test_the_flag_wins_over_the_environment(cli, two):
    r = cli.python("--project", "alpha", "get", "project.name", env={"FACTORY_PROJECT": "beta"})
    assert r.out.strip() == "alpha"


def test_factory_dir_wins_over_factory_project(cli, two):
    r = cli.python("get", "project.name", env={"FACTORY_DIR": str(two.projects["alpha"]), "FACTORY_PROJECT": "beta"})
    assert r.out.strip() == "alpha"


def test_a_project_is_found_from_a_directory_inside_it(two, monkeypatch):
    deep = two.projects["beta"] / "repos" / "app" / "src"
    deep.mkdir(parents=True)
    monkeypatch.setattr(os, "environ", dict(two.env))
    monkeypatch.chdir(deep)
    assert paths.factory_dir() == two.projects["beta"].resolve()
    assert paths.project_source()[1] == "cwd"


def test_the_deepest_registered_project_wins(two, monkeypatch):
    inner = two.projects["alpha"] / "nested"
    inner.mkdir()
    Path(two.env["FACTORY_PROJECTS_FILE"]).write_text(
        f"projects: {{alpha: {two.projects['alpha']}, nested: {inner}}}\n")
    monkeypatch.setattr(os, "environ", dict(two.env))
    monkeypatch.chdir(inner)
    assert paths.factory_dir() == inner.resolve()


def test_without_a_choice_the_engine_directory_is_used(two, monkeypatch):
    monkeypatch.setattr(os, "environ", dict(two.env))
    monkeypatch.chdir(two.root)
    assert paths.project_source() == (paths.ENGINE, "engine")


def test_without_a_registry_nothing_changes(sandbox, monkeypatch):
    sandbox.env.pop("FACTORY_DIR")
    sandbox.env["FACTORY_PROJECTS_FILE"] = str(sandbox.root / "none.yaml")
    monkeypatch.setattr(os, "environ", dict(sandbox.env))
    assert paths.factory_dir() == paths.ENGINE


def test_an_unknown_project_is_an_error_that_lists_the_known_ones(cli, two):
    r = cli.python("--project", "gamma", "get", "project.name")
    assert r.rc == 1 and "no such project: gamma" in r.err and "alpha, beta" in r.err
    r = cli.python("get", "project.name", env={"FACTORY_PROJECT": "gamma"})
    assert r.rc == 1 and "no such project: gamma" in r.err


def test_a_project_directory_that_is_gone_is_an_error(cli, two):
    r = cli.python("--project", str(two.root / "nowhere/x"), "get", "project.name")
    assert r.rc == 1 and "is not a directory" in r.err


def test_a_broken_registry_is_a_clear_error(cli, two):
    Path(two.env["FACTORY_PROJECTS_FILE"]).write_text("projects: [unclosed\n")
    r = cli.python("--project", "alpha", "get", "project.name")
    assert r.rc == 1 and "is not valid YAML" in r.err


def test_a_chosen_project_drops_another_projects_config_and_jobs(cli, two, tmp_path):
    other = tmp_path / "other.yaml"
    other.write_text("project: {name: stale}\n")
    r = cli.python("--project", "alpha", "get", "project.name",
                   env={"FACTORY_CONFIG": str(other), "JOBS_DIR": str(tmp_path / "stale-jobs")})
    assert r.out.strip() == "alpha"


def test_the_choice_reaches_the_commands_that_are_started(cli, two):
    """`factory --project a list jobs` runs in its own process and still sees only a's jobs."""
    for name in ("alpha", "beta"):
        job = two.projects[name] / "jobs" / "PROJ-1"
        job.mkdir(parents=True)
        (job / "state.json").write_text(json.dumps({
            "ticket": "PROJ-1", "phase": "fetch", "summary": f"{name} work", "created": "2026-01-01T00:00:00Z",
            "updated": "2026-01-01T00:00:00Z", "repos": [], "history": []}))
    a = cli.process("--project", "alpha", "list", "jobs")
    b = cli.process("--project", "beta", "list", "jobs")
    assert a.rc == 0 and "alpha work" in a.out and "beta work" not in a.out
    assert b.rc == 0 and "beta work" in b.out and "alpha work" not in b.out


def test_two_projects_can_reuse_a_ticket_key_without_sharing_state(cli, two):
    assert cli.python("--project", "alpha", "create", "job", "PROJ-9").rc == 0
    assert (two.projects["alpha"] / "jobs" / "PROJ-9" / "state.json").is_file()
    assert not (two.projects["beta"] / "jobs").exists()
    assert cli.python("--project", "beta", "create", "job", "PROJ-9").rc == 0
    assert (two.projects["beta"] / "jobs" / "PROJ-9" / "state.json").is_file()


def test_the_flag_is_listed_in_help(cli):
    assert "--project" in cli.python("--help").out


def test_leading_project_reads_only_the_global_flag():
    f = cli_module.leading_project
    assert f(["--project", "a", "list"]) == "a"
    assert f(["--project=a", "list"]) == "a"
    assert f(["--project"]) is None
    assert f(["list", "jobs", "--project", "a"]) is None
    assert f([]) is None
