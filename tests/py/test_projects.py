"""factory create project, list projects, and setup with projects."""
import json
import os
import shutil
from pathlib import Path

import pytest
import yaml

from factory.core import paths, project_config, projects, setup

ANSWERS = {
    "project": {"owner": "alice"},
    "tracker": {"type": "local"},
    "repos": [{"name": "app", "origin": "git@github.com:alice/app.git", "checks": "make test"}],
}


@pytest.fixture
def box(sandbox, monkeypatch):
    """A sandbox with no project chosen, its own registry, and no real venv work."""
    for key in ("FACTORY_DIR", "FACTORY_CONFIG", "JOBS_DIR"):
        sandbox.env.pop(key)
    sandbox.env["FACTORY_PROJECTS_FILE"] = str(sandbox.root / "projects.yaml")
    sandbox.env["FACTORY_PROJECTS_HOME"] = str(sandbox.root / "home-projects")
    sandbox.answers = sandbox.root / "answers.json"
    sandbox.answers.write_text(json.dumps(ANSWERS))
    monkeypatch.setattr(setup, "make_venv", lambda folder, say: False)  # never build a venv in a test
    return sandbox


def registry(box):
    return yaml.safe_load(Path(box.env["FACTORY_PROJECTS_FILE"]).read_text())["projects"]


def make(cli, box, name, folder=None):
    folder = folder or box.root / name
    r = cli.python("create", "project", name, "--dir", str(folder), "--answers", str(box.answers))
    assert r.rc == 0, r.err
    return folder


def test_happy_create_makes_the_directory_the_config_the_link_and_the_rules(cli, box):
    folder = box.root / "scrubby"
    r = cli.python("create", "project", "scrubby", "--dir", str(folder), "--answers", str(box.answers))
    assert r.rc == 0, r.err
    assert (folder / "config.yaml").is_file() and (folder / "project.md").is_file()
    link = folder / ".claude" / "skills" / "factory"
    assert link.is_symlink() and os.readlink(link) == str(paths.ENGINE / ".claude" / "skills" / "factory")
    deny = json.loads((folder / ".claude" / "settings.json").read_text())["permissions"]["deny"]
    assert deny == list(setup.DENY_RULES)
    assert registry(box) == {"scrubby": str(folder.resolve())}
    assert "project scrubby:" in r.out and "factory --project scrubby clone" in r.out


def test_happy_the_config_is_what_build_config_makes_from_the_answers(cli, box):
    folder = make(cli, box, "p")
    expected = dict(ANSWERS, project={"owner": "alice", "name": "p"})
    assert (folder / "config.yaml").read_text() == project_config.render(project_config.build_config(expected))


def test_happy_without_a_directory_it_goes_under_the_projects_home(cli, box):
    assert cli.python("create", "project", "lamp", "--answers", str(box.answers)).rc == 0
    assert (box.root / "home-projects" / "lamp" / "config.yaml").is_file()


def test_happy_the_new_project_can_be_chosen_at_once(cli, box):
    make(cli, box, "scrubby")
    assert cli.python("--project", "scrubby", "get", "project.owner").out.strip() == "alice"
    assert cli.python("--project", "scrubby", "get", "tracker.type").out.strip() == "local"


def test_happy_other_entries_of_the_registry_are_kept(cli, box):
    Path(box.env["FACTORY_PROJECTS_FILE"]).write_text("projects: {old: /somewhere}\nother: 1\n")
    make(cli, box, "new")
    data = yaml.safe_load(Path(box.env["FACTORY_PROJECTS_FILE"]).read_text())
    assert data["projects"]["old"] == "/somewhere" and "new" in data["projects"] and data["other"] == 1


def test_happy_a_directory_that_already_has_a_config_is_adopted(cli, box):
    folder = box.root / "mine"
    folder.mkdir()
    (folder / "config.yaml").write_text("project: {name: mine, owner: bob}\nrepos: []\n")
    r = cli.python("create", "project", "mine", "--dir", str(folder))
    assert r.rc == 0 and "config.yaml exists" in r.out
    assert (folder / "config.yaml").read_text().startswith("project: {name: mine")
    assert cli.python("--project", "mine", "get", "project.owner").out.strip() == "bob"


def test_happy_the_interview_runs_on_a_terminal(box, monkeypatch):
    monkeypatch.setattr(os, "environ", dict(box.env))
    answers = iter(["", "carol"])  # the project name (default), then the owner; the rest is enter
    monkeypatch.setattr("builtins.input", lambda prompt="": next(answers, ""))
    folder = projects.create("tty", str(box.root / "t"), interactive=True, say=lambda s: None)
    data = yaml.safe_load((folder / "config.yaml").read_text())
    assert data["project"]["name"] == "tty" and data["project"]["owner"] == "carol"
    assert registry(box)["tty"] == str(folder)


@pytest.mark.parametrize("name", ["_x", "a b", "a/b", ".hidden"])
def test_usage_a_bad_name_is_refused(cli, box, name):
    r = cli.python("create", "project", name, "--answers", str(box.answers))
    assert r.rc == 2 and "project names are" in r.err


def test_usage_a_name_is_needed(cli):
    assert cli.python("create", "project").rc == 2


def test_error_a_name_cannot_be_used_twice(cli, box):
    make(cli, box, "p", box.root / "a")
    r = cli.python("create", "project", "p", "--dir", str(box.root / "b"), "--answers", str(box.answers))
    assert r.rc == 1 and "already exists" in r.err and not (box.root / "b").exists()


def test_error_a_directory_belongs_to_one_project(cli, box):
    make(cli, box, "p", box.root / "a")
    r = cli.python("create", "project", "q", "--dir", str(box.root / "a"), "--answers", str(box.answers))
    assert r.rc == 1 and "is already the project p" in r.err


def test_error_the_engine_directory_is_not_a_project_directory(cli, box):
    r = cli.python("create", "project", "p", "--dir", str(paths.ENGINE), "--answers", str(box.answers))
    assert r.rc == 1 and "engine's own directory" in r.err


def test_error_a_file_is_not_a_directory(cli, box):
    (box.root / "file").write_text("x")
    r = cli.python("create", "project", "p", "--dir", str(box.root / "file"), "--answers", str(box.answers))
    assert r.rc == 1 and "is not a directory" in r.err


def test_error_without_a_terminal_it_needs_answers(cli, box):
    r = cli.python("create", "project", "p", "--dir", str(box.root / "a"))
    assert r.rc == 1 and "--answers" in r.err and not (box.root / "a").exists()


def test_error_bad_answers_leave_nothing_behind(cli, box):
    box.answers.write_text(json.dumps({"tracker": {"type": "trello"}}))
    r = cli.python("create", "project", "p", "--dir", str(box.root / "a"), "--answers", str(box.answers))
    assert r.rc == 1 and "tracker.type" in r.err
    assert not (box.root / "a").exists() and not Path(box.env["FACTORY_PROJECTS_FILE"]).exists()


@pytest.mark.parametrize("text,fragment", [("", "expected a mapping"), ("[1, 2]", "expected a mapping"),
                                           ("{bad: [", "not valid YAML")])
def test_error_a_bad_answers_file(cli, box, text, fragment):
    box.answers.write_text(text)
    r = cli.python("create", "project", "p", "--dir", str(box.root / "a"), "--answers", str(box.answers))
    assert r.rc == 1 and fragment in r.err


def test_error_a_missing_answers_file(cli, box):
    r = cli.python("create", "project", "p", "--answers", str(box.root / "nope.json"))
    assert r.rc == 1 and "no such file" in r.err


def test_error_a_broken_registry_is_not_overwritten(cli, box):
    Path(box.env["FACTORY_PROJECTS_FILE"]).write_text("projects: [unclosed\n")
    r = cli.python("create", "project", "p", "--dir", str(box.root / "a"), "--answers", str(box.answers))
    assert r.rc == 1 and "not valid YAML" in r.err
    assert Path(box.env["FACTORY_PROJECTS_FILE"]).read_text() == "projects: [unclosed\n"
    assert not (box.root / "a").exists()


def test_error_a_registry_that_is_not_a_mapping(box, monkeypatch):
    monkeypatch.setattr(os, "environ", dict(box.env))
    Path(box.env["FACTORY_PROJECTS_FILE"]).write_text("- a\n- b\n")
    with pytest.raises(Exception) as e:
        projects.register("p", box.root)
    assert "expected a mapping" in str(e.value)


def test_error_an_interview_that_cannot_finish_is_reported(box, monkeypatch):
    monkeypatch.setattr(os, "environ", dict(box.env))
    from factory import setup_wizard
    monkeypatch.setattr(setup_wizard, "interview", lambda path, name=None, port=None: {"tracker": {"type": "x"}})
    with pytest.raises(Exception) as e:
        projects.create("p", str(box.root / "w"), interactive=True, say=lambda s: None)
    assert "invalid answers" in str(e.value) and not (box.root / "w").exists()


# ---- list projects --------------------------------------------------------

def test_happy_list_shows_each_project_and_what_is_wrong(cli, box):
    assert cli.python("list", "projects").out == ""
    make(cli, box, "b")
    make(cli, box, "a")
    (box.root / "a" / "config.yaml").unlink()
    shutil.rmtree(box.root / "b")
    assert cli.python("list", "projects").out.splitlines() == [
        f"a  {(box.root / 'a').resolve()}  (no config.yaml)",
        f"b  {(box.root / 'b').resolve()}  (directory is missing)"]


def test_happy_list_marks_a_good_project_with_no_remark(cli, box):
    make(cli, box, "a")
    assert cli.python("list", "projects").out.strip() == f"a  {(box.root / 'a').resolve()}"


# ---- setup with projects --------------------------------------------------

def test_happy_setup_with_projects_but_none_chosen_only_prepares_the_engine(cli, box):
    make(cli, box, "a")
    r = cli.python("setup")
    assert r.rc == 0, r.err
    assert r.out.strip().splitlines()[-1] == "done. next: factory create project <name> --dir <directory>"
    assert "linked" not in r.out


def test_happy_setup_for_a_chosen_project_links_its_skill_and_rules(cli, box):
    folder = make(cli, box, "a")
    (folder / ".claude" / "skills" / "factory").unlink()
    (folder / ".claude" / "settings.json").unlink()
    r = cli.python("--project", "a", "setup")
    assert r.rc == 0, r.err
    assert (folder / ".claude" / "skills" / "factory").is_symlink()
    deny = json.loads((folder / ".claude" / "settings.json").read_text())["permissions"]["deny"]
    assert deny == list(setup.DENY_RULES)
    assert f"project: {folder.resolve()}" in r.out and "factory --project a clone" in r.out


def test_happy_check_tools_warns_about_what_is_missing(monkeypatch):
    monkeypatch.setattr("shutil.which", lambda name: "/bin/git" if name == "git" else None)
    warned = []
    setup.check_tools(warned.append)
    assert warned == ["missing: gh or glab (the factory needs it to work on a project)",
                      "missing: claude or opencode (the factory needs it to work on a project)"]
