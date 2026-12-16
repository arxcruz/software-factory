"""factory clone: make the configured clones, or update them."""
from conftest import CONFIG, git


def configure(sandbox, *repos, extra=""):
    lines = "\n".join("  - {" + ", ".join(f"{k}: {v}" for k, v in r.items()) + "}" for r in repos)
    sandbox.write_config(CONFIG.split("repos:")[0] + "repos:\n" + lines + "\n" + extra)


def test_usage_takes_at_most_one_repo(cli):
    assert cli.python("clone", "a", "b").rc == 2


def test_happy_clones_a_missing_repo(cli, sandbox, repos):
    up, seed = repos.seeded_upstream("app")
    configure(sandbox, {"name": "app", "origin": str(up)})
    r = cli.python("clone")
    assert r.rc == 0 and ">> app: cloning" in r.out and ">> app: updating (pull)" in r.out
    assert r.out.rstrip().endswith("Done.")
    assert (repos.engine / "repos" / "app" / "f-base.txt").is_file()


def test_happy_a_fork_gets_an_upstream_remote_and_is_pushed(cli, sandbox, repos):
    up, seed = repos.seeded_upstream("app")
    fork = repos.bare("app-fork")
    git("clone", "-q", up, repos.sb.root / "x")
    git("push", "-q", fork, "main", cwd=repos.sb.root / "x")
    configure(sandbox, {"name": "app", "origin": str(fork), "upstream": str(up)})
    r = cli.python("clone")
    assert r.rc == 0 and ">> app: updating fork (fetch, rebase upstream/main, push)" in r.out
    clone = repos.engine / "repos" / "app"
    assert git("remote", "get-url", "upstream", cwd=clone) == str(up)


def test_happy_an_existing_clone_is_updated(cli, sandbox, repos):
    clone, seed = repos.plain_clone("app")
    configure(sandbox, {"name": "app", "origin": str(repos.remotes / "app-up.git")})
    repos.commit(seed, "later")
    git("push", "-q", "origin", "main", cwd=seed)
    assert cli.python("clone").rc == 0
    assert (clone / "f-later.txt").is_file()


def test_happy_only_the_named_repo(cli, sandbox, repos):
    a, _ = repos.seeded_upstream("a")
    b, _ = repos.seeded_upstream("b")
    configure(sandbox, {"name": "a", "origin": str(a)}, {"name": "b", "origin": str(b)})
    r = cli.python("clone", "b")
    assert ">> b: cloning" in r.out and ">> a" not in r.out
    assert not (repos.engine / "repos" / "a").exists()


def test_happy_sync_fork_never_does_not_push(cli, sandbox, repos):
    up, seed = repos.seeded_upstream("app")
    fork = repos.bare("app-fork")
    git("clone", "-q", up, repos.sb.root / "x")
    git("push", "-q", fork, "main", cwd=repos.sb.root / "x")
    configure(sandbox, {"name": "app", "origin": str(fork), "upstream": str(up)},
              extra="policy: {sync_fork: never}\n")
    assert "not pushed (sync_fork is never)" in cli.python("clone").out


def test_error_a_clone_that_fails_is_skipped_and_the_rest_go_on(cli, sandbox, repos):
    up, _ = repos.seeded_upstream("good")
    configure(sandbox, {"name": "bad", "origin": "/nonexistent/x.git"}, {"name": "good", "origin": str(up)})
    r = cli.python("clone")
    assert r.rc == 0 and ">> bad: skipped (could not clone /nonexistent/x.git)" in r.err
    assert (repos.engine / "repos" / "good" / "f-base.txt").is_file()


def test_error_no_config(cli, sandbox):
    import os
    os.unlink(sandbox.env["FACTORY_CONFIG"])
    r = cli.python("clone")
    assert r.rc == 1 and "no config.yaml" in r.err and "bin/setup.sh" in r.err


def test_error_unknown_repo_name(cli, sandbox, repos):
    configure(sandbox, {"name": "app", "origin": "x"})
    r = cli.python("clone", "nope")
    assert r.rc == 1 and "no such repo in config.yaml: nope" in r.err


def test_error_a_rebase_that_cannot_happen_stops_with_the_git_message(cli, sandbox, repos):
    clone, seed, fork = repos.fork_clone("app")
    configure(sandbox, {"name": "app", "origin": str(fork), "upstream": str(repos.remotes / "app-up.git")})
    repos.commit(clone, "local", filename="same.txt")
    (seed / "same.txt").write_text("theirs\n")
    git("add", "same.txt", cwd=seed)
    git("commit", "-q", "-m", "theirs", cwd=seed)
    git("push", "-q", "origin", "main", cwd=seed)
    r = cli.python("clone")
    assert r.rc == 1 and "rebase" in r.err


def test_parity_with_the_script(cli, sandbox, repos):
    up, _ = repos.seeded_upstream("app")
    configure(sandbox, {"name": "app", "origin": str(up)})
    import subprocess, shutil
    from conftest import ROOT
    shutil.rmtree(repos.engine / "repos", ignore_errors=True)
    old = subprocess.run([str(ROOT / "tests" / "legacy" / "bootstrap.sh")], env=dict(
        sandbox.env, CFG=str(ROOT / "bin" / "cfg.sh")), capture_output=True, text=True)
    shutil.rmtree(repos.engine / "repos", ignore_errors=True)
    new = cli.python("clone")
    mine = lambda text: [x for x in text.splitlines() if x.startswith(">>") or x == "Done."]
    assert old.returncode == new.rc == 0 and mine(old.stdout) == mine(new.out)
