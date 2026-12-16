"""factory release: drop a job's worktree."""
from conftest import git


def test_usage_needs_ticket_and_repo(cli):
    assert cli.python("release").rc == 2


def test_happy_removes_the_worktree_and_keeps_the_branch(cli, sandbox, repos):
    clone, _ = repos.plain_clone("app")
    repos.config("app")
    cli.python("checkout", "T-1", "app")
    r = cli.python("release", "T-1", "app")
    wt = sandbox.job("T-1") / "worktrees" / "app"
    assert r.rc == 0 and r.out.strip() == f"removed {wt} (branch factory/T-1 remains)"
    assert not wt.exists()
    assert "factory/T-1" in git("branch", "--list", cwd=clone)


def test_happy_uncommitted_work_does_not_stop_it(cli, sandbox, repos):
    repos.plain_clone("app")
    repos.config("app")
    cli.python("checkout", "T-1", "app")
    (sandbox.job("T-1") / "worktrees" / "app" / "dirty.txt").write_text("x")
    assert cli.python("release", "T-1", "app").rc == 0


def test_error_no_such_worktree(cli, repos):
    repos.config("app")
    r = cli.python("release", "T-1", "app")
    assert r.rc == 1 and r.err.strip() == "no such worktree"


def test_parity_with_the_script(cli, sandbox, repos):
    repos.plain_clone("app")
    repos.config("app")
    cli.python("checkout", "A-1", "app")
    cli.python("checkout", "B-1", "app")
    a, b = cli.legacy("release", "A-1", "app"), cli.python("release", "B-1", "app")
    assert a.rc == b.rc == 0 and a.out.replace("A-1", "B-1").replace(str(sandbox.job("A-1")), str(sandbox.job("B-1"))) == b.out
