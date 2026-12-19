"""Editing a project's repositories after it exists: the list is set as a whole, new repositories are
cloned, a changed upstream reaches the clone, a removal keeps the clone, and a job in progress protects
what it uses."""
import json
import subprocess

import pytest
import yaml

from factory.core import project_config as pc

from test_hub import box, call, server  # noqa: F401  (the hub fixtures)
from test_project_edit import make

pytestmark = pytest.mark.real_clone   # these mean the clone


def git(*args, cwd=None):
    return subprocess.run(["git", *args], cwd=cwd, check=True, capture_output=True, text=True).stdout.strip()


@pytest.fixture
def origin(tmp_path):
    """A real repository to clone from."""
    def one(name):
        src = tmp_path / "remotes" / name
        if src.exists():
            return str(src)
        src.mkdir(parents=True)
        git("init", "-q", "-b", "main", cwd=src)
        (src / "f").write_text(name)
        git("add", "f", cwd=src)
        git("-c", "user.name=t", "-c", "user.email=t@t", "commit", "-qm", "one", cwd=src)
        return str(src)
    return one


def repos_of(folder):
    return yaml.safe_load((folder / "config.yaml").read_text())["repos"]


def test_happy_the_settings_return_the_repositories_with_fork_worked_out(server, box, origin):
    make(box)
    assert call(server, "/api/projects/a/settings")[1]["settings"]["repos"] == []
    up = origin("orig")
    status, data = call(server, "/api/projects/a/settings", {"repos": [{"name": "app", "origin": origin("app")}, {"name": "f", "origin": origin("f"), "upstream": up}]})
    assert status == 200, data
    assert [(r["name"], r["fork"]) for r in data["settings"]["repos"]] == [("app", False), ("f", True)]


def test_happy_a_new_repository_is_cloned_and_written(server, box, origin):
    folder = make(box)
    keep = []
    status, data = call(server, "/api/projects/a/settings", {"repos": keep + [{"name": "docs", "origin": origin("docs"), "checks": "make", "fork": False}]})
    assert status == 200, data
    assert (folder / "repos" / "docs" / ".git").exists()
    assert [r["name"] for r in repos_of(folder)] == ["docs"] and repos_of(folder)[0]["checks"] == ["make"]


def test_error_a_new_repository_that_cannot_be_cloned_writes_nothing(server, box, tmp_path):
    folder = make(box)
    before = (folder / "config.yaml").read_text()
    status, data = call(server, "/api/projects/a/settings", {"repos": [{"name": "docs", "origin": str(tmp_path / "nowhere")}]})
    assert status == 400 and "could not clone" in data["error"]
    assert (folder / "config.yaml").read_text() == before and not (folder / "repos" / "docs").exists()


def test_error_the_same_rules_as_a_new_project_apply(server, box):
    folder = make(box)
    before = (folder / "config.yaml").read_text()
    status, data = call(server, "/api/projects/a/settings", {"repos": [{"name": "x y", "origin": "o"}, {"name": "f", "origin": "o", "fork": True}]})
    assert status == 400 and len(data["problems"]) == 2
    assert (folder / "config.yaml").read_text() == before


def test_happy_making_a_repository_a_fork_adds_the_upstream_remote_to_the_clone(server, box, origin):
    folder = make(box)
    main = origin("app")
    call(server, "/api/projects/a/settings", {"repos": [{"name": "app", "origin": main}]})
    clone = folder / "repos" / "app"
    assert (clone / ".git").exists()
    up = origin("orig")
    status, data = call(server, "/api/projects/a/settings", {"repos": [{"name": "app", "origin": main, "upstream": up, "fork": True}]})
    assert status == 200, data
    assert git("remote", "get-url", "upstream", cwd=clone) == up and repos_of(folder)[0]["upstream"] == up
    call(server, "/api/projects/a/settings", {"repos": [{"name": "app", "origin": main, "fork": False}]})
    assert "upstream" not in git("remote", cwd=clone).split() and "upstream" not in repos_of(folder)[0]


def test_happy_a_removed_repository_keeps_its_clone(server, box, origin):
    folder = make(box)
    call(server, "/api/projects/a/settings", {"repos": [{"name": "app", "origin": origin("app")}, {"name": "docs", "origin": origin("docs")}]})
    status, _ = call(server, "/api/projects/a/settings", {"repos": [{"name": "app", "origin": origin("app")}]})
    assert status == 200 and [r["name"] for r in repos_of(folder)] == ["app"]
    assert (folder / "repos" / "docs" / ".git").exists()


def test_error_a_repository_a_job_in_progress_uses_cannot_be_removed(server, box, origin):
    folder = make(box)
    call(server, "/api/projects/a/settings", {"repos": [{"name": "app", "origin": origin("app")}, {"name": "docs", "origin": origin("docs")}]})
    job = folder / "jobs" / "T-1"
    job.mkdir(parents=True)
    (job / "state.json").write_text(json.dumps({"ticket": "T-1", "phase": "build", "repos": [{"name": "docs"}]}))
    before = (folder / "config.yaml").read_text()
    status, data = call(server, "/api/projects/a/settings", {"repos": [{"name": "app", "origin": origin("app")}]})
    assert status == 400 and "T-1" in data["error"] and (folder / "config.yaml").read_text() == before
    (job / "state.json").write_text(json.dumps({"ticket": "T-1", "phase": "done", "repos": [{"name": "docs"}]}))
    assert call(server, "/api/projects/a/settings", {"repos": [{"name": "app", "origin": origin("app")}]})[0] == 200


def test_error_the_list_must_be_a_list_of_objects(server, box):
    make(box)
    assert call(server, "/api/projects/a/settings", {"repos": {"name": "x"}})[0] == 400
    assert call(server, "/api/projects/a/settings", {"repos": ["x"]})[0] == 400


def test_edit_sets_the_whole_list_and_keeps_the_rest_of_the_file(tmp_path):
    f = tmp_path / "config.yaml"
    f.write_text("# mine\nproject: {name: p, owner: o, dashboard_port: 8765}\nextra: {keep: me}\nrepos:\n  - name: a\n    origin: o1\n    checks: []\n")
    pc.edit(f, {"repos": [{"name": "a", "origin": "o2", "checks": "x, y"}]}, say=lambda s: None)
    text = f.read_text()
    assert "# mine" in text and "extra:" in text
    assert yaml.safe_load(text)["repos"][0]["origin"] == "o2" and yaml.safe_load(text)["repos"][0]["checks"] == ["x", "y"]
