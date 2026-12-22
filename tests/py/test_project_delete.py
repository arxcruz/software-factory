"""Deleting a project's directory when it is removed: only in the default place, saying what is lost."""
import fcntl
import os
import subprocess
import sys
from pathlib import Path

import pytest

from factory.core import hub, paths, project_removal, projects, serve
from factory.errors import FactoryError

from test_hub import box, call, server  # noqa: F401  (the hub fixtures)


def make(name="a", where=None, answers=None):
    return projects.create(name, str(where) if where else None, answers=answers or {}, say=lambda s: None)


def git(path, *args):
    return subprocess.run(["git", "-C", str(path), "-c", "user.name=t", "-c", "user.email=t@t", *args],
                          check=True, capture_output=True, text=True).stdout


def clone(box, folder, name="app"):
    """A clean, pushed clone in the project's repos/."""
    origin = box.root / f"{name}-origin.git"
    subprocess.run(["git", "init", "-q", "--bare", "-b", "main", str(origin)], check=True)
    path = folder / "repos" / name
    path.mkdir(parents=True)
    git(path, "init", "-q", "-b", "main")
    git(path, "remote", "add", "origin", str(origin))
    commit(path, "one")
    git(path, "push", "-q", "origin", "main")
    return path


def commit(path, name):
    (path / name).write_text(name)
    git(path, "add", name)
    git(path, "commit", "-q", "-m", name)


def remove(server, name="a", **body):
    return call(server, f"/api/projects/{name}/remove", body)


def shown(server, name="a"):
    return next(p for p in call(server, "/api/projects")[1]["projects"] if p["name"] == name)


# ---- deleting -------------------------------------------------------------------------

def test_happy_the_directory_goes_only_when_asked(server, box):
    a, b, c = make("a"), make("b"), make("c")
    assert shown(server)["can_delete"] is True
    status, data = remove(server, "b", delete_dir="yes")          # only a real true deletes
    assert status == 200 and "left as it is" in data["output"] and b.is_dir()
    status, data = remove(server, "a", delete_dir=True)
    assert status == 200 and "was deleted" in data["output"]
    assert not a.exists() and c.is_dir() and list(paths.registered_projects()) == ["c"]


def test_error_a_directory_outside_the_default_place_is_never_deleted(server, box):
    folder = make("a", box.root / "elsewhere")
    assert shown(server)["can_delete"] is False
    assert call(server, "/api/projects/a/removal")[1]["can_delete"] is False
    status, data = remove(server, delete_dir=True)
    assert status == 400 and "not in the default place" in data["error"]
    assert (folder / "config.yaml").is_file() and "a" in paths.registered_projects()


def test_error_another_projects_default_place_is_not_this_ones(box):
    make("a", projects.default_dir("other"))
    assert "not in the default place" in projects.delete_refusal("a")


@pytest.mark.parametrize("name", ["..", ".", "x/../..", ""])
def test_security_a_name_written_in_the_registry_by_hand_cannot_reach_other_places(box, name):
    folder = make("a")
    projects.register(name, folder.parent / name)
    assert projects.delete_refusal(name)


def test_error_a_default_place_that_is_a_link_is_refused(server, box):
    outside = box.root / "outside"
    outside.mkdir()
    place = projects.default_dir("a")
    place.parent.mkdir(parents=True)
    place.symlink_to(outside)
    make("a")
    assert paths.registered_projects()["a"] == outside.resolve()
    assert remove(server, delete_dir=True)[0] == 400
    projects.register("a", place.parent.resolve() / "a")          # the entry written by hand
    assert "is a link" in remove(server, delete_dir=True)[1]["error"]
    assert (outside / "config.yaml").is_file()


def test_happy_a_projects_home_reached_through_a_link_works(server, box):
    (box.root / "real").mkdir()
    (box.root / "linked").symlink_to(box.root / "real")
    os.environ["FACTORY_PROJECTS_HOME"] = str(box.root / "linked")
    folder = make("a")
    assert remove(server, delete_dir=True)[0] == 200
    assert not folder.exists() and (box.root / "real").is_dir()


def test_error_a_directory_that_holds_another_project_is_refused(box):
    folder = make("a")
    make("b", folder / "inner")
    with pytest.raises(FactoryError, match="also holds the project b"):
        project_removal.delete("a")
    projects.register("b", folder)
    assert "also holds the project b" in projects.delete_refusal("a")
    assert folder.is_dir()


def test_error_a_directory_that_holds_the_engine_is_refused(box, monkeypatch):
    folder = make("a")
    monkeypatch.setattr(paths, "ENGINE", folder / "factory")
    assert "holds the factory itself" in projects.delete_refusal("a")


def test_error_an_unknown_project(server, box):
    assert remove(server, "ghost", delete_dir=True)[0] == 404
    assert call(server, "/api/projects/ghost/removal")[0] == 404
    with pytest.raises(FactoryError, match="no such project"):
        projects.delete_refusal("ghost")


def test_happy_a_directory_that_is_already_gone_is_unregistered(server, box):
    import shutil
    shutil.rmtree(make("a"))
    assert shown(server)["can_delete"] is False
    status, data = remove(server, delete_dir=True)
    assert status == 200 and "already gone" in data["output"]
    assert paths.registered_projects() == {}


def test_happy_links_inside_are_removed_and_not_followed(box):
    folder = make("a")
    outside = box.root / "outside"
    outside.mkdir()
    (outside / "keep").write_text("x")
    (folder / "link").symlink_to(outside)
    project_removal.delete("a")
    assert not folder.exists() and (outside / "keep").is_file()


@pytest.mark.skipif(os.geteuid() == 0, reason="root can delete anything")
def test_error_a_failed_deletion_keeps_the_project_registered_and_can_be_tried_again(server, box):
    folder = make("a")
    locked = folder / "locked"
    locked.mkdir()
    (locked / "file").write_text("x")
    locked.chmod(0o500)
    try:
        status, data = remove(server, delete_dir=True)
    finally:
        locked.chmod(0o700)
    assert status == 400 and str(locked / "file") in data["error"] and "still registered" in data["error"]
    assert "more)" not in data["error"]
    assert "a" in paths.registered_projects()
    assert remove(server, delete_dir=True)[0] == 200 and not folder.exists()


def test_security_another_site_cannot_delete(server, box):
    folder = make("a")
    status, _ = call(server, "/api/projects/a/remove", {"delete_dir": True}, headers={"Origin": "http://evil.example"})
    assert status == 403 and folder.is_dir()


# ---- something still works in it ---------------------------------------------------------

@pytest.mark.parametrize("board, says", [("running", "stop the board"), ("busy", "in use")])
def test_error_a_running_or_busy_board_blocks_it(server, box, monkeypatch, board, says):
    folder = make("a")
    monkeypatch.setattr(hub, "_board", lambda folder, port: board)
    status, data = remove(server, delete_dir=True)
    assert status == 400 and says in data["error"] and folder.is_dir()


def test_happy_a_busy_port_does_not_stop_removing_without_deleting(server, box, monkeypatch):
    folder = make("a")
    monkeypatch.setattr(hub, "_board", lambda folder, port: "busy")
    assert remove(server)[0] == 200 and folder.is_dir()


def test_error_a_board_is_found_by_its_pid_file_when_the_config_is_gone(server, box, monkeypatch):
    folder = make("a")
    (folder / "config.yaml").unlink()
    (folder / "dashboard").mkdir(exist_ok=True)
    (folder / "dashboard" / "server-8765.pid").write_text("1\n")
    monkeypatch.setattr(serve, "port_up", lambda port, timeout=1: port == 8765)
    monkeypatch.setattr(serve, "_is_ours", lambda pid: pid == "1")
    status, data = remove(server, delete_dir=True)
    assert status == 400 and "stop the board" in data["error"] and folder.is_dir()


@pytest.mark.parametrize("job", ["T-1", ".project", ".draft-20261220T100000Z"])
def test_error_a_working_agent_blocks_it(server, box, job):
    folder = make("a")
    (folder / "jobs" / job).mkdir(parents=True)
    with open(folder / "jobs" / job / ".runner-lock", "w") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        status, data = remove(server, delete_dir=True)
        assert status == 400 and f"still working on {job}" in data["error"] and folder.is_dir()
        assert job in call(server, "/api/projects/a/removal")[1]["reason"]
    assert remove(server, delete_dir=True)[0] == 200


def test_error_a_broken_config_hides_the_port_so_it_is_refused(server, box):
    folder = make("a")
    (folder / "config.yaml").write_text("project: [")
    status, data = remove(server, delete_dir=True)
    assert status == 400 and "cannot tell whether the board" in data["error"] and folder.is_dir()


def test_error_another_projects_clone_inside_blocks_it(server, box):
    folder = make("a")
    other = make("b")
    (other / "config.yaml").write_text(f"repos: [{{name: x, path: {folder}/repos/x}}]\n")
    status, data = remove(server, delete_dir=True)
    assert status == 400 and "repository of the project b" in data["error"] and folder.is_dir()


def test_error_another_projects_linked_clone_inside_blocks_it_and_a_broken_config_is_told(server, box):
    folder, other = make("a"), make("b")
    (folder / "code").mkdir()
    (other / "repos").mkdir(exist_ok=True)
    (other / "repos" / "x").symlink_to(folder / "code")
    (other / "config.yaml").write_text("repos: [{name: x}]\n")
    assert "repository of the project b" in remove(server, delete_dir=True)[1]["error"]
    (other / "config.yaml").write_text(f"repos: [{{name: x, path: {folder}}}]\n")
    assert "repository of the project b" in remove(server, delete_dir=True)[1]["error"]
    (other / "config.yaml").write_text("repos: [")
    assert any("config.yaml of the project b" in line for line in project_removal.losses(folder))


def test_error_a_lock_that_cannot_be_read_blocks_it(server, box):
    folder = make("a")
    (folder / "jobs" / "T-1" / ".runner-lock").mkdir(parents=True)
    status, data = remove(server, delete_dir=True)
    assert status == 400 and "cannot tell whether an agent" in data["error"] and folder.is_dir()


def test_happy_a_bad_entry_does_not_take_the_list_down(server, box):
    make("a")
    loop = box.root / "loop"
    loop.symlink_to(loop)
    projects.register("bad", loop)
    assert shown(server)["can_delete"] is True and shown(server, "bad")["can_delete"] is False


def test_error_an_unexpected_failure_is_answered(server, box, monkeypatch):
    make("a")
    monkeypatch.setattr(project_removal, "losses", lambda folder: 1 / 0)
    assert call(server, "/api/projects/a/removal")[0] == 500


# ---- what would be lost ----------------------------------------------------------------

def test_happy_a_clean_pushed_repository_is_not_listed(server, box):
    folder = make("a")
    clone(box, folder)
    data = call(server, "/api/projects/a/removal")[1]
    assert data["can_delete"] and data["losses"] == ["the project's settings, job files and history"]


def test_happy_unsaved_work_is_listed_and_does_not_block(box):
    folder = make("a")
    app = clone(box, folder)
    git(app, "worktree", "add", "-q", "-b", "job-1", str(folder / "jobs" / "T-1" / "worktrees" / "app"))
    tree = folder / "jobs" / "T-1" / "worktrees" / "app"
    commit(tree, "two")
    (tree / "new").write_text("x")
    git(app, "branch", "old-job", "job-1")                        # a branch whose worktree is gone
    (app / "one").write_text("changed")
    git(app, "stash")
    git(app, "checkout", "-q", "--detach")
    commit(app, "loose")
    lines = project_removal.losses(folder)
    assert lines[1:] == ["jobs/T-1/worktrees/app: 1 uncommitted file",
                         "repos/app: 1 commit on no branch, 1 unpushed commit on job-1, "
                         "1 unpushed commit on old-job, 1 stash"]
    project_removal.delete("a")
    assert not folder.exists()


def test_happy_a_clone_the_config_does_not_name_is_found(box):
    folder = make("a")
    app = clone(box, folder)
    (folder / "code").mkdir()
    app.rename(folder / "code" / "app")
    (folder / "repos" / "app").symlink_to(folder / "code" / "app")
    commit(folder / "code" / "app", "two")
    bare = folder / "mirror.git"
    subprocess.run(["git", "init", "-q", "--bare", str(bare)], check=True)
    lines = project_removal.losses(folder)
    assert "code/app: 1 unpushed commit on main" in lines
    assert any(line.startswith("mirror.git: could not check") for line in lines) and len(lines) == 3


def test_happy_clones_in_deeper_folders_and_inside_a_repository_are_found(box):
    folder = make("a")
    app = clone(box, folder)
    (folder / "repos" / "grp").mkdir()
    app.rename(folder / "repos" / "grp" / "app")
    app = folder / "repos" / "grp" / "app"
    (app / ".git" / "info" / "exclude").write_text("vendor/\n")
    lib = clone(box, box.root / "tmp", "lib")
    (app / "vendor").mkdir()
    lib.rename(app / "vendor" / "lib")
    commit(app / "vendor" / "lib", "two")
    commit(app, "two")
    assert project_removal.losses(folder)[1:] == ["repos/grp/app: 1 unpushed commit on main",
                                                  "repos/grp/app/vendor/lib: 1 unpushed commit on main"]


def test_happy_the_git_environment_of_the_caller_is_ignored(box):
    folder = make("a")
    app = clone(box, folder)
    other = clone(box, box.root / "out", "other")
    commit(app, "two")
    os.environ["GIT_DIR"] = str(other / ".git")
    assert project_removal.losses(folder)[1] == "repos/app: 1 unpushed commit on main"


@pytest.mark.skipif(os.geteuid() == 0, reason="root can read anything")
def test_error_a_directory_that_cannot_be_read_is_listed(box):
    folder = make("a")
    (folder / "shut").mkdir(mode=0)
    try:
        assert "shut: could not check" in project_removal.losses(folder)[1]
    finally:
        (folder / "shut").chmod(0o700)


def test_happy_a_repository_without_commits_or_remote(box):
    folder = make("a")
    new = folder / "repos" / "new"
    new.mkdir(parents=True)
    git(new, "init", "-q", "-b", "main")
    assert len(project_removal.losses(folder)) == 1
    commit(new, "one")
    assert project_removal.losses(folder)[1] == "repos/new: 1 unpushed commit on main"


def test_error_a_repository_that_cannot_be_checked_is_listed(box):
    folder = make("a")
    git(folder, "init", "-q")                                    # what git would answer for instead
    (folder / "repos" / "bad").mkdir(parents=True)
    assert any(line.startswith("repos/bad: could not check") for line in project_removal.losses(folder))


def test_happy_a_clone_outside_the_directory_or_behind_a_link_is_left_out(box):
    folder = make("a")
    outside = clone(box, box.root / "out")
    (outside / "new").write_text("x")
    (folder / "repos").mkdir(exist_ok=True)
    (folder / "repos" / "app").symlink_to(outside)
    (folder / "config.yaml").write_text(f"repos: [{{name: x, path: {outside}}}, 3]\n")
    assert len(project_removal.losses(folder)) == 1


def test_happy_local_tasks_are_counted_only_when_they_are_inside(box):
    folder = make("a")
    config = folder / "config.yaml"
    (folder / "tasks").mkdir(exist_ok=True)
    for name in ("one.md", "one.log.md", "two.md"):
        (folder / "tasks" / name).write_text("x")
    config.write_text("tracker: {type: local}\n")
    assert project_removal.losses(folder)[1] == "2 local tasks, kept nowhere else"
    config.write_text(f"tracker: {{type: local, dir: {box.root}}}\n")
    assert len(project_removal.losses(folder)) == 1
    config.write_text("tracker: {type: local, dir: ~nosuchuser/x}\n")
    assert len(project_removal.losses(folder)) == 1
    config.write_text("tracker: [broken")
    assert "could not read config.yaml" in project_removal.losses(folder)[1]


# ---- the command line ---------------------------------------------------------------------

@pytest.fixture
def terminal(monkeypatch):
    """Answer the question as an owner on a terminal would."""
    def answer(text):
        monkeypatch.setattr(sys.stdin, "isatty", lambda: True, raising=False)
        monkeypatch.setattr("builtins.input", lambda prompt="": print(prompt) or text)
    return answer


def run(*args):
    from factory.commands import admin_cmds
    import argparse
    parser = argparse.ArgumentParser()
    admin_cmds._remove_project_args(parser)
    admin_cmds.remove_project(parser.parse_args(args))


def test_happy_the_flag_asks_on_a_terminal(box, terminal, capsys, monkeypatch):
    folder = make("a")
    terminal("")
    run("a", "--delete-dir")
    out = capsys.readouterr().out
    assert f"deletes {folder} for good" in out and "job files" in out and "nothing was changed" in out
    assert folder.is_dir() and "a" in paths.registered_projects()
    def ctrl_d(prompt=""):
        raise EOFError
    monkeypatch.setattr("builtins.input", ctrl_d)
    run("a", "--delete-dir")
    assert "nothing was changed" in capsys.readouterr().out and folder.is_dir()
    terminal("y")
    run("a", "--delete-dir")
    assert "was deleted" in capsys.readouterr().out and not folder.exists()


def test_happy_without_a_terminal_the_flag_is_enough_and_the_losses_are_printed(box, cli):
    folder = make("a")
    (folder / "repos" / "bad").mkdir(parents=True)
    r = cli.python("remove", "project", "a", "--delete-dir")
    assert r.rc == 0 and "could not check" in r.out and "was deleted" in r.out and not folder.exists()


def test_error_the_flag_is_refused_outside_the_default_place(box, cli):
    folder = make("a", Path(box.root) / "elsewhere")
    r = cli.python("remove", "project", "a", "--delete-dir")
    assert r.rc == 1 and "not in the default place" in r.err
    assert folder.is_dir() and "a" in paths.registered_projects()
