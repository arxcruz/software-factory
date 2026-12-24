"""At build start the factory compares the commit a spec was written against with the one the job's worktree
really starts from, and says so when they differ. It never stops the build."""
import sys
from pathlib import Path

import pytest
from conftest import CONFIG, GIT_ENV, git

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "src"))


@pytest.fixture(params=[("main", None), ("dev", "custom/app")], ids=["main", "dev-with-own-path"])
def build(request, sandbox, repos, monkeypatch):
    from factory import builder, config
    branch, rel = request.param
    for key in ("JOBS_DIR", "FACTORY_DIR", "FACTORY_CONFIG", "HOME"):
        monkeypatch.setenv(key, sandbox.env[key])
    for key, value in GIT_ENV.items():
        monkeypatch.setenv(key, value)
    remote = repos.remotes / "app.git"
    git("init", "-q", "--bare", "-b", branch, remote)
    seed = sandbox.root / "seed"
    git("clone", "-q", remote, seed)
    git("checkout", "-q", "-B", branch, cwd=seed)
    repos.commit(seed, "base")
    git("push", "-q", "origin", branch, cwd=seed)
    clone = repos.engine / (rel or "repos/app")
    clone.parent.mkdir(parents=True, exist_ok=True)
    git("clone", "-q", remote, clone)
    where = f", path: {rel}" if rel else ""
    sandbox.write_config(CONFIG.split("repos:")[0] + f"repos:\n  - {{name: app, default_branch: {branch}{where}}}\n")
    job = sandbox.make_job("T-1")
    notes = []

    class B:
        pass
    b = B()
    b.clone, b.cfg, b.job, b.notes, b.base = clone, config.load(), job, notes, git("rev-parse", "HEAD", cwd=clone)

    def land(message="merged"):
        """A commit lands on the remote and the clone takes it (as a refresh or a pull would)."""
        repos.commit(seed, message)
        git("push", "-q", "origin", branch, cwd=seed)
        git("pull", "-q", "--ff-only", cwd=clone)
        return git("rev-parse", "HEAD", cwd=clone)

    def prepare(recorded):
        memory = {} if recorded is None else {"written_against": recorded}
        return builder.prepare_worktree(b.cfg, job, "app", memory, lambda: None, notes.append)
    b.land, b.prepare = land, prepare
    return b


def test_happy_a_worktree_that_starts_where_the_spec_was_written_says_nothing(build):
    build.prepare({"app": build.base})
    assert build.notes == []


def test_happy_a_build_that_starts_from_a_newer_commit_says_newer_with_both_commits(build):
    new = build.land()
    build.prepare({"app": build.base})
    assert len(build.notes) == 1
    note = build.notes[0]
    assert "app" in note and "newer" in note and build.base[:10] in note and new[:10] in note


def test_happy_a_commit_that_is_not_an_ancestor_says_different(build):
    git("checkout", "-q", "-b", "side", cwd=build.clone)
    (build.clone / "side.txt").write_text("side\n")
    git("add", "side.txt", cwd=build.clone)
    git("commit", "-q", "-m", "side", cwd=build.clone)
    side = git("rev-parse", "HEAD", cwd=build.clone)
    git("checkout", "-q", build.cfg["repos"][0]["default_branch"], cwd=build.clone)
    build.prepare({"app": side})
    assert len(build.notes) == 1 and "different" in build.notes[0] and side[:10] in build.notes[0]


def test_edge_a_retry_with_an_existing_worktree_compares_with_where_it_started_not_the_clone_now(build):
    build.prepare({"app": build.base})
    build.land("merged later")                  # the clone is now ahead of the worktree's start
    build.prepare({"app": build.base})
    assert build.notes == []


@pytest.mark.parametrize("recorded", [None, {}, {"other": "a" * 40}, {"app": ""}, {"app": "not a commit"}])
def test_edge_an_old_spec_or_an_unusable_record_builds_with_no_error(build, recorded):
    build.land()
    worktree, base, done = build.prepare(recorded)
    assert worktree.is_dir() and done is False
    if recorded is None or "app" not in recorded or not recorded["app"]:
        assert build.notes == []


def test_unhappy_a_comparison_that_fails_is_swallowed(build, monkeypatch):
    from factory import builder
    monkeypatch.setattr(builder.fixer, "git", lambda *a, **k: (_ for _ in ()).throw(RuntimeError("boom")))
    assert builder.spec_age_note(build.clone, "main", "a" * 40, "app") is None
