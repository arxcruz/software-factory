"""A repository that is yours (no upstream) is built on and sent to through its origin."""
import subprocess

import pytest

from factory import builder, fixer


def git(path, *args):
    subprocess.run(["git", "-C", str(path), *args], check=True, capture_output=True)


@pytest.fixture
def worktree(tmp_path, monkeypatch):
    job = tmp_path / "issue-1"
    wt = job / "worktrees" / "app"
    wt.mkdir(parents=True)
    git(wt, "init", "-q", "-b", "factory/issue-1")
    git(wt, "-c", "user.name=t", "-c", "user.email=t@t", "commit", "-q", "--allow-empty", "-m", "base")
    git(wt, "branch", "main")
    git(wt, "remote", "add", "origin", "git@github.com:me/app.git")
    monkeypatch.setattr(builder.worktrees, "create", lambda *a: None)
    monkeypatch.setattr(fixer, "git", lambda path, *a, **k: subprocess.run(
        ["git", "-C", str(path), *a], capture_output=True, text=True).stdout.strip())
    return job


def cfg(**repo):
    return {"prefixes": {"branch": "factory/"}, "repos": [{"name": "app", "default_branch": "main", **repo}]}


def test_happy_your_own_repository_needs_no_upstream_remote(worktree):
    path, base, resumed = builder.prepare_worktree(cfg(), worktree, "app", {}, lambda: None)
    assert base == "main" and not resumed and path.name == "app"


def test_error_a_fork_without_its_upstream_remote_says_how_to_add_it(worktree):
    with pytest.raises(fixer.FixError, match=r"is a fork but has no upstream remote.*git remote add upstream git@github.com:them/app.git"):
        builder.prepare_worktree(cfg(upstream="git@github.com:them/app.git"), worktree, "app", {}, lambda: None)


def test_happy_a_fork_with_its_upstream_remote_goes_on(worktree):
    git(worktree / "worktrees" / "app", "remote", "add", "upstream", "git@github.com:them/app.git")
    assert builder.prepare_worktree(cfg(upstream="git@github.com:them/app.git"), worktree, "app", {}, lambda: None)[1] == "main"
