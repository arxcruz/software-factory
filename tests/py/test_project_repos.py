"""A project is a group of repositories: one worktree per repository for a job,
the same repository name in two projects without sharing anything, and a
repository that lives outside the project directory."""
import json
import os
import subprocess
import sys
from pathlib import Path

import pytest
import yaml

from conftest import SRC, git
from factory.core import paths


@pytest.fixture
def box(sandbox):
    for key in ("FACTORY_DIR", "FACTORY_CONFIG", "JOBS_DIR"):
        sandbox.env.pop(key)
    sandbox.env["FACTORY_PROJECTS_FILE"] = str(sandbox.root / "projects.yaml")
    sandbox.projects = {}
    sandbox.registry = {}
    return sandbox


def remote_with(box, name, filename="base.txt"):
    """A bare remote holding one commit that adds `filename`; returns its path."""
    bare = box.root / "remotes" / f"{name}.git"
    bare.parent.mkdir(exist_ok=True)
    git("init", "-q", "--bare", "-b", "main", bare)
    seed = box.root / "seeds" / name
    git("clone", "-q", bare, seed)
    (seed / filename).write_text(name + "\n")
    git("add", filename, cwd=seed)
    git("commit", "-q", "-m", "base", cwd=seed)
    git("push", "-q", "origin", "main", cwd=seed)
    return bare


def project(box, name, repos):
    """A registered project; `repos` is {repo name: {"remote": path, "path": optional}}."""
    folder = box.root / "projects" / name
    folder.mkdir(parents=True)
    entries = []
    for repo, spec in repos.items():
        entry = {"name": repo, "origin": str(spec["remote"])}
        if spec.get("path"):
            entry["path"] = str(spec["path"])
        entries.append(entry)
    (folder / "config.yaml").write_text(yaml.safe_dump({
        "project": {"name": name}, "prefixes": {"label": "factory", "branch": "factory/"},
        "tracker": {"type": "local"}, "repos": entries}))
    box.registry[name] = str(folder)
    Path(box.env["FACTORY_PROJECTS_FILE"]).write_text(yaml.safe_dump({"projects": box.registry}))
    box.projects[name] = folder
    return folder


def run(cli, project_name, *args):
    return cli.python("--project", project_name, *args)


def job(cli, box, project_name, ticket="T-1"):
    assert run(cli, project_name, "create", "job", ticket).rc == 0


def test_happy_a_job_scoped_to_two_repos_gets_a_worktree_and_branch_for_each(cli, box):
    api, ui = remote_with(box, "api"), remote_with(box, "ui")
    folder = project(box, "work", {"api": {"remote": api}, "ui": {"remote": ui}, "docs": {"remote": remote_with(box, "docs")}})
    assert run(cli, "work", "clone").rc == 0
    job(cli, box, "work")
    assert run(cli, "work", "checkout", "T-1", "api").rc == 0 and run(cli, "work", "checkout", "T-1", "ui").rc == 0
    for repo in ("api", "ui"):
        wt = folder / "jobs" / "T-1" / "worktrees" / repo
        assert git("branch", "--show-current", cwd=wt) == "factory/T-1" and (wt / "base.txt").read_text() == f"{repo}\n"
    assert not (folder / "jobs" / "T-1" / "worktrees" / "docs").exists()  # not in this job's scope
    listed = run(cli, "work", "list", "worktrees", "T-1").out.splitlines()
    assert listed == ["api  branch=factory/T-1  dirty-files=0", "ui  branch=factory/T-1  dirty-files=0"]
    assert run(cli, "work", "release", "T-1", "ui").rc == 0
    assert [l.split()[0] for l in run(cli, "work", "list", "worktrees", "T-1").out.splitlines()] == ["api"]


def test_happy_the_same_repository_name_in_two_projects_shares_nothing(cli, box):
    one = project(box, "one", {"app": {"remote": remote_with(box, "one-app", "one.txt")}})
    two = project(box, "two", {"app": {"remote": remote_with(box, "two-app", "two.txt")}})
    for name in ("one", "two"):
        assert run(cli, name, "clone").rc == 0
        job(cli, box, name)
        assert run(cli, name, "checkout", "T-1", "app").rc == 0
    assert (one / "jobs/T-1/worktrees/app/one.txt").is_file() and not (one / "jobs/T-1/worktrees/app/two.txt").exists()
    assert (two / "jobs/T-1/worktrees/app/two.txt").is_file() and not (two / "jobs/T-1/worktrees/app/one.txt").exists()
    assert git("rev-parse", "--git-common-dir", cwd=one / "jobs/T-1/worktrees/app") != \
        git("rev-parse", "--git-common-dir", cwd=two / "jobs/T-1/worktrees/app")
    # the branch exists in each project's own clone (the worktree holds it, hence the "+")
    assert "factory/T-1" in git("branch", "--list", cwd=one / "repos" / "app")
    assert "factory/T-1" in git("branch", "--list", cwd=two / "repos" / "app")
    assert git("rev-parse", "main", cwd=one / "repos" / "app") != git("rev-parse", "main", cwd=two / "repos" / "app")


def test_happy_a_repository_outside_the_project_directory_works_everywhere(cli, box):
    outside = box.root / "elsewhere" / "app"
    folder = project(box, "work", {"app": {"remote": remote_with(box, "app"), "path": outside}})
    r = run(cli, "work", "clone")
    assert r.rc == 0 and (outside / ".git").is_dir() and not (folder / "repos").exists()
    r = run(cli, "work", "clone")  # again: the existing clone is brought up to date, not cloned over
    assert r.rc == 0 and "updating" in r.out
    job(cli, box, "work")
    r = run(cli, "work", "checkout", "T-1", "app")
    wt = folder / "jobs" / "T-1" / "worktrees" / "app"
    assert r.rc == 0 and r.out.strip() == str(wt) and git("branch", "--show-current", cwd=wt) == "factory/T-1"
    assert Path(git("rev-parse", "--git-common-dir", cwd=wt)).resolve() == (outside / ".git").resolve()
    (wt / "new.txt").write_text("x")
    assert run(cli, "work", "list", "worktrees", "T-1").out.strip() == "app  branch=factory/T-1  dirty-files=1"
    assert run(cli, "work", "release", "T-1", "app").rc == 0 and not wt.exists()


def test_happy_a_path_with_a_tilde_means_the_home_directory(cli, box):
    folder = project(box, "work", {"app": {"remote": remote_with(box, "app"), "path": "~/code/app"}})
    assert run(cli, "work", "clone").rc == 0
    assert (Path(box.env["HOME"]) / "code" / "app" / ".git").is_dir()
    job(cli, box, "work")
    assert run(cli, "work", "checkout", "T-1", "app").rc == 0


def test_error_a_missing_clone_says_where_it_looked(cli, box):
    outside = box.root / "elsewhere" / "app"
    project(box, "work", {"app": {"remote": remote_with(box, "app"), "path": outside}})
    job(cli, box, "work")
    r = run(cli, "work", "checkout", "T-1", "app")
    assert r.rc == 1 and str(outside) in r.err and "factory clone app" in r.err


def test_happy_the_clone_path_rules(monkeypatch, box):
    folder = project(box, "work", {"app": {"remote": "x"}, "far": {"remote": "x", "path": "/somewhere/far"}})
    monkeypatch.setattr(os, "environ", dict(box.env, FACTORY_PROJECT="work"))
    assert paths.repo_dir("app") == folder.resolve() / "repos" / "app"
    assert paths.repo_dir("far") == Path("/somewhere/far")
    assert paths.repo_dir("app~fix") == folder.resolve() / "repos" / "app"   # a second job entry on the same repo
    assert paths.repo_dir("unlisted") == folder.resolve() / "repos" / "unlisted"


def test_happy_the_agents_may_read_every_clone_wherever_it_is(box):
    outside = box.root / "elsewhere" / "app"
    folder = project(box, "work", {"app": {"remote": remote_with(box, "app"), "path": outside},
                                   "web": {"remote": remote_with(box, "web")}})
    outside.mkdir(parents=True)
    (folder / "repos" / "web").mkdir(parents=True)
    code = "import json, sys; from factory import runner; print(json.dumps([str(p) for p in runner.read_dirs(runner.JOBS_DIR / 'T-1')]))"
    env = dict(box.env, FACTORY_PROJECT="work", PYTHONPATH=str(SRC))
    p = subprocess.run([sys.executable, "-c", code], env=env, capture_output=True, text=True, cwd=box.root)
    assert p.returncode == 0, p.stderr
    shown = [Path(x).resolve() for x in json.loads(p.stdout)]
    assert outside.resolve() in shown and (folder / "repos").resolve() in shown


def test_happy_a_jobs_own_files_hold_no_host_path_so_the_project_can_move(cli, box):
    """What a sandbox that mounts the project somewhere else relies on (docs/sandbox.md)."""
    folder = project(box, "work", {"app": {"remote": remote_with(box, "app")}})
    assert run(cli, "work", "clone").rc == 0
    job(cli, box, "work")
    assert run(cli, "work", "checkout", "T-1", "app").rc == 0
    job_dir = folder / "jobs" / "T-1"
    holding = [str(p.relative_to(job_dir)) for p in job_dir.rglob("*")
               if p.is_file() and "worktrees" not in p.parts and str(box.root) in p.read_text(errors="ignore")]
    assert holding == []


def test_happy_after_the_project_moves_the_factory_finds_its_worktrees_and_git_is_repaired(cli, box):
    """Only git's own worktree files hold host paths; `git worktree repair` rewrites them."""
    folder = project(box, "work", {"app": {"remote": remote_with(box, "app")}})
    assert run(cli, "work", "clone").rc == 0
    job(cli, box, "work")
    assert run(cli, "work", "checkout", "T-1", "app").rc == 0
    moved = box.root / "elsewhere" / "work"
    moved.parent.mkdir()
    folder.rename(moved)
    box.registry["work"] = str(moved)
    Path(box.env["FACTORY_PROJECTS_FILE"]).write_text(yaml.safe_dump({"projects": box.registry}))
    # the factory finds the worktree by where it should be, but git cannot read it yet: no branch
    assert run(cli, "work", "list", "worktrees", "T-1").out.splitlines() == ["app  branch=  dirty-files=0"]
    wt = moved / "jobs" / "T-1" / "worktrees" / "app"
    with pytest.raises(Exception):
        git("status", cwd=wt)  # git still points at the old place
    git("worktree", "repair", wt, cwd=moved / "repos" / "app")
    assert git("branch", "--show-current", cwd=wt) == "factory/T-1"
    assert run(cli, "work", "list", "worktrees", "T-1").out.splitlines() == ["app  branch=factory/T-1  dirty-files=0"]
