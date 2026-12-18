"""factory sync: refresh clones and worktrees from their remotes."""
from conftest import git


def push_upstream(repos, seed, message):
    repos.commit(seed, message)
    git("push", "-q", "origin", "main", cwd=seed)


def test_usage_accepts_paths_only(cli):
    assert cli.python("sync", "--bogus").rc == 2


def test_happy_a_fork_is_rebased_and_pushed(cli, sandbox, repos):
    clone, seed, fork = repos.fork_clone("app")
    repos.config("app")
    push_upstream(repos, seed, "up one")
    r = cli.python("sync", str(clone))
    assert r.rc == 0 and f"OK       {clone}: main rebased on upstream/main, pushed to origin" in r.out
    assert "up one" in git("log", "--format=%s", "main", cwd=fork)


def test_happy_a_plain_clone_is_rebased(cli, sandbox, repos):
    clone, seed = repos.plain_clone("app")
    repos.config("app")
    push_upstream(repos, seed, "up one")
    r = cli.python("sync", str(clone))
    assert r.rc == 0 and f"OK       {clone}: main rebased on origin/main" in r.out
    assert "up one" in git("log", "--format=%s", cwd=clone)


def test_happy_sync_fork_never_does_not_push(cli, sandbox, repos):
    clone, seed, fork = repos.fork_clone("app")
    repos.config("app")
    text = open(sandbox.env["FACTORY_CONFIG"]).read().replace(
        "policy: {recheck_comment: auto}", "policy: {sync_fork: never}")
    sandbox.write_config(text)
    push_upstream(repos, seed, "up one")
    r = cli.python("sync", str(clone))
    assert "not pushed (sync_fork is never)" in r.out
    assert "up one" not in git("log", "--format=%s", "main", cwd=fork)


def test_happy_job_worktrees_follow(cli, sandbox, repos):
    clone, seed = repos.plain_clone("app")
    repos.config("app")
    cli.python("checkout", "T-1", "app")
    push_upstream(repos, seed, "up one")
    r = cli.python("sync", str(clone))
    wt = sandbox.job("T-1") / "worktrees" / "app"
    assert f"OK       worktree {wt}: factory/T-1 rebased on origin/main" in r.out
    assert (wt / "f-up-one.txt").is_file()


def test_happy_a_worktree_on_someone_elses_branch_is_left_alone(cli, sandbox, repos):
    clone, seed = repos.plain_clone("app")
    repos.config("app")
    cli.python("checkout", "T-1", "app")
    wt = sandbox.job("T-1") / "worktrees" / "app"
    git("checkout", "-q", "-b", "mine", cwd=wt)
    push_upstream(repos, seed, "up one")
    r = cli.python("sync", str(clone))
    assert f"worktree {wt}" not in r.out and not (wt / "f-up-one.txt").exists()


def test_error_a_conflicting_worktree_is_left_in_progress(cli, sandbox, repos):
    clone, seed = repos.plain_clone("app")
    repos.config("app")
    cli.python("checkout", "T-1", "app")
    wt = sandbox.job("T-1") / "worktrees" / "app"
    (wt / "same.txt").write_text("ours\n")
    git("add", "same.txt", cwd=wt)
    git("commit", "-q", "-m", "ours", cwd=wt)
    (seed / "same.txt").write_text("theirs\n")
    git("add", "same.txt", cwd=seed)
    git("commit", "-q", "-m", "theirs", cwd=seed)
    git("push", "-q", "origin", "main", cwd=seed)
    r = cli.python("sync", str(clone))
    assert r.rc == 1 and "CONFLICT worktree" in r.err and "left in progress" in r.err
    assert (wt / ".git").exists() and git("status", cwd=wt).count("rebase in progress") == 1


def test_error_fetch_failure_is_reported(cli, sandbox, repos):
    clone, _ = repos.plain_clone("app")
    repos.config("app")
    git("remote", "set-url", "origin", "/nonexistent.git", cwd=clone)
    r = cli.python("sync", str(clone))
    assert r.rc == 1 and f"FAIL     {clone}: fetch failed" in r.err


def test_error_a_path_that_is_not_a_checkout_is_skipped(cli, sandbox, tmp_path, repos):
    repos.config("app")
    r = cli.python("sync", str(tmp_path))
    assert r.rc == 0 and "SKIP" in r.err and "not a git checkout" in r.err


def test_happy_default_targets_are_the_configured_repos(cli, sandbox, repos):
    clone, seed = repos.plain_clone("app")
    repos.config("app")
    git("init", "-q", "-b", "main", repos.engine)  # the factory itself
    repos.commit(repos.engine, "engine base")
    r = cli.python("sync")
    assert f"{clone}" in r.out or f"{clone}" in r.err


def test_parity_with_the_script(cli, sandbox, repos):
    clone, seed = repos.plain_clone("app")
    repos.config("app")
    push_upstream(repos, seed, "up one")
    a = cli.legacy("sync", str(clone))
    git("reset", "-q", "--hard", "HEAD~1", cwd=clone)
    b = cli.python("sync", str(clone))
    assert (a.rc, a.out, a.err) == (b.rc, b.out, b.err)


def test_happy_the_checked_out_branch_is_never_switched(cli, sandbox, repos):
    clone, seed = repos.plain_clone("app")
    repos.config("app")
    git("checkout", "-q", "-b", "feature", cwd=clone)
    push_upstream(repos, seed, "up one")
    r = cli.python("sync", str(clone))
    assert r.rc == 0 and f"OK       {clone}: main rebased on origin/main" in r.out
    assert git("branch", "--show-current", cwd=clone).strip() == "feature"
    assert "up one" in git("log", "--format=%s", "main", cwd=clone)


def test_error_a_diverged_main_is_reported_not_checked_out(cli, sandbox, repos):
    clone, seed = repos.plain_clone("app")
    repos.config("app")
    repos.commit(clone, "local only")
    git("checkout", "-q", "-b", "feature", cwd=clone)
    git("branch", "-f", "main", "HEAD~0", cwd=clone)
    git("checkout", "-q", "feature", cwd=clone)
    push_upstream(repos, seed, "up one")
    r = cli.python("sync", str(clone))
    assert r.rc != 0 and "rebase main onto origin/main failed" in r.err
    assert git("branch", "--show-current", cwd=clone).strip() == "feature"


def test_happy_a_project_directory_that_is_not_a_checkout_is_not_reported(cli, sandbox, repos):
    clone, seed = repos.plain_clone("app")
    repos.config("app")  # the factory dir (repos.engine) has no .git here
    r = cli.python("sync")
    assert r.rc == 0 and "not a git checkout" not in r.err and str(clone) in r.out + r.err


def test_error_a_repo_never_cloned_says_how_to_clone_it(cli, sandbox, repos):
    repos.config("app")  # configured, but no clone made
    r = cli.python("sync")
    assert r.rc == 0 and "not cloned yet? run: factory clone" in r.err
