"""factory checkout: a job's worktree for a repository."""
from conftest import git


def test_usage_needs_ticket_and_repo(cli):
    assert cli.python("checkout").rc == 2
    assert cli.python("checkout", "T-1").rc == 2


def test_happy_creates_a_worktree_on_the_jobs_branch(cli, sandbox, repos):
    clone, seed = repos.plain_clone("app")
    repos.config("app")
    sandbox.make_job("T-1")
    r = cli.python("checkout", "T-1", "app")
    wt = sandbox.job("T-1") / "worktrees" / "app"
    assert r.rc == 0 and r.out.strip() == str(wt)
    assert git("branch", "--show-current", cwd=wt) == "factory/T-1"
    assert (wt / "f-base.txt").is_file()


def test_happy_the_clone_is_updated_first(cli, sandbox, repos):
    clone, seed = repos.plain_clone("app")
    repos.config("app")
    repos.commit(seed, "newer")
    git("push", "-q", "origin", "main", cwd=seed)
    sandbox.make_job("T-1")
    cli.python("checkout", "T-1", "app")
    assert (sandbox.job("T-1") / "worktrees" / "app" / "f-newer.txt").is_file()


def test_happy_a_fork_is_rebased_on_upstream_and_pushed(cli, sandbox, repos):
    clone, seed, fork = repos.fork_clone("app")
    repos.config("app")
    repos.commit(seed, "upstream news")
    git("push", "-q", "origin", "main", cwd=seed)
    sandbox.make_job("T-1")
    assert cli.python("checkout", "T-1", "app").rc == 0
    assert "upstream news" in git("log", "--format=%s", "main", cwd=fork)


def test_happy_an_existing_worktree_is_left_alone(cli, sandbox, repos):
    repos.plain_clone("app")
    repos.config("app")
    sandbox.make_job("T-1")
    cli.python("checkout", "T-1", "app")
    r = cli.python("checkout", "T-1", "app")
    assert r.rc == 0 and r.out.startswith("worktree exists: ")


def test_happy_an_existing_branch_is_reused(cli, sandbox, repos):
    clone, _ = repos.plain_clone("app")
    repos.config("app")
    git("branch", "factory/T-1", cwd=clone)
    sandbox.make_job("T-1")
    assert cli.python("checkout", "T-1", "app").rc == 0


def test_error_a_repo_that_is_not_cloned(cli, sandbox, repos):
    repos.config("ghost")
    r = cli.python("checkout", "T-1", "ghost")
    assert r.rc == 1 and "repo ghost not found" in r.err and "factory clone ghost" in r.err


def test_error_a_failing_git_command_is_reported(cli, sandbox, repos):
    clone, _ = repos.plain_clone("app")
    repos.config("app")
    git("remote", "set-url", "origin", "/nonexistent/path.git", cwd=clone)
    r = cli.python("checkout", "T-1", "app")
    assert r.rc == 1 and r.err.strip()


def test_parity_with_the_script(cli, sandbox, repos):
    repos.plain_clone("app")
    repos.config("app")
    a = cli.legacy("checkout", "A-1", "app")
    b = cli.python("checkout", "B-1", "app")
    assert a.rc == b.rc == 0
    # the script also passes git's own progress lines through; the path is its last line
    assert a.out.splitlines()[-1].replace("A-1", "B-1") == b.out.strip()
