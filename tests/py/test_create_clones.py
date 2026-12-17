"""Creating a project clones its repositories, and a bad one refuses the creation (issue #26)."""
import subprocess
from pathlib import Path

import pytest
import yaml

from factory.core import paths, projects
from factory.errors import FactoryError

pytestmark = pytest.mark.real_clone


def git(*args, cwd=None):
    subprocess.run(["git", *args], cwd=cwd, check=True, capture_output=True,
                   env={"GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@t", "GIT_COMMITTER_NAME": "t",
                        "GIT_COMMITTER_EMAIL": "t@t", "PATH": "/usr/bin:/bin:/usr/local/bin:/opt/homebrew/bin",
                        "HOME": str(cwd or "/")})


@pytest.fixture
def origin(tmp_path):
    work = tmp_path / "work"
    work.mkdir()
    git("init", "-q", "-b", "main", cwd=work)
    (work / "a.txt").write_text("hi")
    git("add", ".", cwd=work)
    git("commit", "-q", "-m", "first", cwd=work)
    bare = tmp_path / "origin.git"
    git("clone", "-q", "--bare", str(work), str(bare), cwd=tmp_path)
    return bare


@pytest.fixture(autouse=True)
def registry(tmp_path, monkeypatch):
    monkeypatch.setenv("FACTORY_PROJECTS_FILE", str(tmp_path / "projects.yaml"))
    monkeypatch.setenv("FACTORY_PROJECTS_HOME", str(tmp_path / "home-projects"))
    from factory.core import setup
    monkeypatch.setattr(setup, "make_venv", lambda folder, say: False)


def answers(origin, **extra):
    return {"tracker": {"type": "local"}, "repos": [dict({"name": "app", "origin": str(origin)}, **extra)]}


def test_happy_the_repository_is_cloned_into_the_project(tmp_path, origin):
    folder = projects.create("p", str(tmp_path / "p"), answers=answers(origin), say=lambda s: None)
    assert (folder / "repos" / "app" / "a.txt").read_text() == "hi"


def test_happy_a_path_in_the_config_decides_where_it_goes(tmp_path, origin):
    folder = projects.create("p", str(tmp_path / "p"), answers=answers(origin, path="code/app"),
                             say=lambda s: None)
    assert (folder / "code" / "app" / "a.txt").exists()


def test_happy_no_repositories_means_nothing_to_clone(tmp_path):
    folder = projects.create("p", str(tmp_path / "p"), answers={"tracker": {"type": "local"}},
                             say=lambda s: None)
    assert not (folder / "repos").exists()


def test_error_a_missing_repository_refuses_and_leaves_nothing(tmp_path):
    with pytest.raises(FactoryError) as e:
        projects.create("p", str(tmp_path / "p"), answers=answers(tmp_path / "nope.git"), say=lambda s: None)
    assert "repo app: could not clone" in str(e.value)
    assert not (tmp_path / "p").exists()
    assert "p" not in paths.registered_projects()


def test_error_a_failure_after_one_clone_takes_it_back(tmp_path, origin):
    two = {"tracker": {"type": "local"}, "repos": [
        {"name": "one", "origin": str(origin), "path": "../outside/one"},
        {"name": "two", "origin": str(tmp_path / "nope.git")}]}
    with pytest.raises(FactoryError):
        projects.create("p", str(tmp_path / "p"), answers=two, say=lambda s: None)
    assert not (tmp_path / "outside" / "one").exists()
    assert not (tmp_path / "p").exists()


def test_error_a_folder_that_was_there_keeps_its_files(tmp_path):
    (tmp_path / "p").mkdir()
    (tmp_path / "p" / "mine.txt").write_text("x")
    with pytest.raises(FactoryError):
        projects.create("p", str(tmp_path / "p"), answers=answers(tmp_path / "nope.git"), say=lambda s: None)
    assert [x.name for x in (tmp_path / "p").iterdir()] == ["mine.txt"]


def test_happy_a_clone_that_is_already_there_is_kept(tmp_path, origin):
    folder = tmp_path / "p"
    projects.create("p", str(folder), answers=answers(origin), say=lambda s: None)
    (folder / "repos" / "app" / "extra.txt").write_text("keep")
    assert projects.clone_repos(folder, lambda s: None) == []
    assert (folder / "repos" / "app" / "extra.txt").exists()


def test_happy_an_upstream_is_added_as_a_remote(tmp_path, origin):
    folder = projects.create("p", str(tmp_path / "p"), answers=answers(origin, upstream=str(origin)),
                             say=lambda s: None)
    out = subprocess.run(["git", "-C", str(folder / "repos" / "app"), "remote"], capture_output=True, text=True)
    assert "upstream" in out.stdout.split()


def test_security_an_origin_that_looks_like_an_option_is_not_taken_as_one(tmp_path):
    evil = tmp_path / "ran"
    with pytest.raises(FactoryError):
        projects.create("p", str(tmp_path / "p"),
                        answers=answers(f"--upload-pack=touch {evil}"), say=lambda s: None)
    assert not evil.exists()
