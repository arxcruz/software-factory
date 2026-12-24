"""Before the spec agent, the spec reviewer and the research agent start, the clones they read are brought up
to the remote's default branch, read-only (worktrees.refresh_clone), and the commit a spec was written against
is recorded by code."""
import fcntl
import os
import subprocess
import sys
import threading
import types
from pathlib import Path

import pytest
from conftest import CONFIG, GIT_ENV, git

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "src"))

SPEC = '# Spec\n\nbody\n\n## Written against\napp: deadbeef\n```factory\n{"ready": true, "repos": ["app"], "summary": "s"}\n```'
VERDICT = '```factory\n{"approved": true, "summary": "s", "findings": []}\n```'


class World:
    """One remote, its clone under the engine, and the pieces of the runner a stage needs."""

    def __init__(self, sandbox, repos, monkeypatch, branch, rel):
        from factory import config, runner
        self.sb, self.repos, self.mp, self.branch, self.runner = sandbox, repos, monkeypatch, branch, runner
        for key in ("JOBS_DIR", "FACTORY_DIR", "FACTORY_CONFIG", "HOME"):
            monkeypatch.setenv(key, sandbox.env[key])
        for key, value in GIT_ENV.items():
            monkeypatch.setenv(key, value)
        monkeypatch.delenv("GIT_SSH_COMMAND", raising=False)
        monkeypatch.setattr(runner, "FACTORY_DIR", Path(sandbox.env["FACTORY_DIR"]))
        monkeypatch.setattr(runner, "JOBS_DIR", sandbox.jobs)
        self.remote = repos.remotes / "app.git"
        git("init", "-q", "--bare", "-b", branch, self.remote)
        self.seed = sandbox.root / "seed"
        git("clone", "-q", self.remote, self.seed)
        git("checkout", "-q", "-B", branch, cwd=self.seed)
        repos.commit(self.seed, "base")
        git("push", "-q", "origin", branch, cwd=self.seed)
        self.clone = repos.engine / (rel or "repos/app")
        self.clone.parent.mkdir(parents=True, exist_ok=True)
        git("clone", "-q", self.remote, self.clone)
        where = f", path: {rel}" if rel else ""
        self.repo_line = f"{{name: app, default_branch: {branch}{where}}}"
        sandbox.write_config(CONFIG.split("repos:")[0] + f"repos:\n  - {self.repo_line}\n")
        self.cfg = config.load()
        self.job = sandbox.make_job("T-1")
        (self.job / "ticket.md").write_text("# T-1\nadd a thing\n")
        self.notes, self.seen, self.prompts = [], [], []
        monkeypatch.setattr(runner, "dash", lambda kind, ticket, text: self.notes.append(text))
        monkeypatch.setattr(runner, "prepare", lambda cfg, j, r: ("claude", {}, types.SimpleNamespace(capabilities=(), model=lambda env: "")))
        monkeypatch.setattr(runner.pack, "prompt", lambda name, cfg=None: f"prompt of {name}")
        monkeypatch.setattr(runner, "job_phase", lambda *a: None)
        monkeypatch.setattr(runner, "fire", lambda *a: None)

    def advance(self, message="up"):
        """A commit lands on the remote after the clone was made."""
        self.repos.commit(self.seed, message)
        git("push", "-q", "origin", self.branch, cwd=self.seed)
        return git("rev-parse", "HEAD", cwd=self.seed)

    def head(self):
        return git("rev-parse", "HEAD", cwd=self.clone)

    def state(self):
        return self.head(), git("status", "--porcelain", cwd=self.clone), sorted(
            p.name for p in self.clone.iterdir() if p.name != ".git")

    def agent(self, reply, during=None):
        """A stub agent: it notes the clone's commit at the moment it starts."""
        def fake(adapter, env, prompt, cwd, log, timeout, permissions="read_only", **options):
            self.seen.append(self.head() if self.clone.is_dir() else None)
            self.prompts.append(prompt)
            if during:
                during()
            return {"text": reply}
        self.mp.setattr(self.runner, "run_agent", fake)

    def stage(self, name, during=None):
        """Run one of the three agents with the stub."""
        r = self.runner
        if name == "spec":
            self.agent(SPEC, during)
            r.write_spec(self.cfg, self.job, None)
        elif name == "rewrite":
            self.agent(SPEC, during)
            (self.job / "spec.md").write_text("old spec\n")
            r.write_spec(self.cfg, self.job, None, "please change it")
        elif name == "review":
            self.agent(VERDICT, during)
            (self.job / "spec.md").write_text("the spec\n")
            did = r.board.request("T-1", "spec:approve", "ready")
            assert r.review_spec(self.cfg, self.job, None, did)[0] is True
        else:
            self.agent("findings", during)
            r.research("T-1", self.job, None)

    def out_of_date_notes(self):
        return [n for n in self.notes if "may be out of date" in n]


@pytest.fixture(params=[("main", None), ("dev", "custom/app")], ids=["main", "dev-with-own-path"])
def world(request, sandbox, repos, monkeypatch):
    return World(sandbox, repos, monkeypatch, *request.param)


STAGES = ["spec", "rewrite", "review", "research"]


@pytest.mark.parametrize("stage", STAGES)
def test_happy_the_clone_is_at_the_remotes_new_commit_when_the_agent_starts(world, stage):
    old = world.head()
    new = world.advance("merged after the clone was made")
    assert old != new
    world.stage(stage)
    assert world.seen == [new] and world.head() == new
    assert world.out_of_date_notes() == []


def test_happy_the_refresh_leaves_no_trace_in_the_working_tree(world):
    world.advance()
    world.stage("spec")
    assert git("status", "--porcelain", cwd=world.clone) == ""


# ---- what leaves a clone alone --------------------------------------------------------------------

def break_fetch(w):
    git("remote", "set-url", "origin", w.sb.root / "gone.git", cwd=w.clone)


def slow_fetch(w):
    script = w.sb.root / "slow-upload-pack"
    script.write_text("#!/bin/sh\nsleep 4\n")
    script.chmod(0o755)
    git("config", "remote.origin.uploadpack", script, cwd=w.clone)
    w.mp.setattr("factory.core.worktrees.REFRESH_GIT_TIMEOUT", 1)


def dirty(w):
    (w.clone / "f-base.txt").write_text("mine\n")


def other_branch(w):
    git("checkout", "-q", "-b", "mine", cwd=w.clone)


def diverged(w):
    w.repos.commit(w.clone, "local only")


def rebasing(w):
    w.repos.commit(w.clone, "ours", filename="same.txt")
    w.repos.commit(w.seed, "theirs", filename="same.txt")
    git("push", "-q", "origin", w.branch, cwd=w.seed)
    git("fetch", "-q", cwd=w.clone)
    p = subprocess.run(["git", "-C", str(w.clone), "rebase", f"origin/{w.branch}"], capture_output=True,
                       env=dict(os.environ, **GIT_ENV))
    assert p.returncode != 0 and (w.clone / ".git" / "rebase-merge").is_dir()


def locked(w):
    w.mp.setattr("factory.core.worktrees.REFRESH_LOCK_WAIT", 0.3)
    fd = os.open(w.clone / ".git" / "factory-update.lock", os.O_RDWR | os.O_CREAT)
    fcntl.flock(fd, fcntl.LOCK_EX)
    return fd


@pytest.mark.parametrize("damage,reason", [
    (break_fetch, "fetching origin failed"), (slow_fetch, "timed out"), (dirty, "uncommitted"),
    (other_branch, "not on"), (diverged, "diverged"), (rebasing, "rebase or merge"), (locked, "did not finish")])
def test_unhappy_a_clone_that_cannot_be_updated_is_left_as_it_is_and_the_agent_runs(world, damage, reason):
    world.advance("the remote moves on")
    fd = damage(world)
    before = world.state()
    world.stage("spec")
    if fd:
        os.close(fd)
    assert world.state() == before, "same HEAD, same files"
    assert len(world.seen) == 1, "the agent ran"
    notes = world.out_of_date_notes()
    assert len(notes) == 1 and "app" in notes[0] and reason in notes[0]


def test_edge_a_clone_only_ahead_of_the_remote_is_not_out_of_date(world):
    world.repos.commit(world.clone, "not pushed yet")
    mine = world.head()
    world.stage("spec")
    assert world.out_of_date_notes() == [] and world.seen == [mine] and world.head() == mine
    assert f"app: {mine}" in (world.job / "spec.md").read_text()


def test_edge_a_repository_that_is_not_cloned_or_whose_folder_is_missing_gets_a_note_and_the_agent_runs(world):
    from factory import config
    world.sb.write_config(CONFIG.split("repos:")[0] + f"repos:\n  - {world.repo_line}\n  - {{name: ghost}}\n")
    world.cfg = config.load()
    world.stage("spec")
    notes = world.out_of_date_notes()
    assert len(notes) == 1 and "ghost" in notes[0] and len(world.seen) == 1
    assert "ghost" not in (world.job / "spec.md").read_text().split("## Written against")[1]


def test_edge_a_missing_clone_folder_gives_a_note(world):
    import shutil
    shutil.rmtree(world.clone)
    world.stage("research")
    notes = world.out_of_date_notes()
    assert len(notes) == 1 and "app" in notes[0] and world.seen == [None]


def test_unhappy_an_unexpected_error_never_stops_the_agent(world, monkeypatch):
    def boom(*a, **k):
        raise RuntimeError("surprise")
    monkeypatch.setattr("factory.core.worktrees.refresh_clone", boom)
    world.stage("spec")
    assert len(world.seen) == 1 and "surprise" in world.out_of_date_notes()[0]


# ---- forks: nothing is pushed, other jobs are not touched -----------------------------------------

def test_happy_a_fork_is_fast_forwarded_to_upstream_without_pushing_and_other_jobs_keep_their_work(
        sandbox, repos, monkeypatch):
    from factory.core import worktrees
    for key in ("JOBS_DIR", "FACTORY_DIR", "FACTORY_CONFIG", "HOME"):
        monkeypatch.setenv(key, sandbox.env[key])
    for key, value in GIT_ENV.items():
        monkeypatch.setenv(key, value)
    clone, seed, fork = repos.fork_clone("app")
    repos.config("app")
    other, created = worktrees.create("T-9", "app")
    (other / "wip.txt").write_text("other job's work\n")
    other_head = git("rev-parse", "HEAD", cwd=other)
    fork_refs = git("for-each-ref", cwd=fork)
    repos.commit(seed, "upstream moved")
    git("push", "-q", "origin", "main", cwd=seed)
    new = git("rev-parse", "HEAD", cwd=seed)
    head, warning = worktrees.refresh_clone({"name": "app"}, "main")
    assert (head, warning) == (new, None)
    assert git("rev-parse", "main", cwd=clone) == new
    assert git("for-each-ref", cwd=fork) == fork_refs, "nothing was pushed"
    assert git("rev-parse", "HEAD", cwd=other) == other_head and (other / "wip.txt").read_text() == "other job's work\n"
    assert git("status", "--porcelain", cwd=other) == "?? wip.txt"


# ---- no prompts, a time limit on every call -------------------------------------------------------

@pytest.fixture
def calls(monkeypatch):
    from factory.core import proc
    seen, real = [], proc.run

    def spy(cmd, **kw):
        seen.append((list(map(str, cmd)), kw))
        return real(cmd, **kw)
    monkeypatch.setattr(proc, "run", spy)
    return seen


def test_happy_git_gets_no_prompts_a_batch_mode_ssh_and_a_time_limit(world, calls):
    from factory.core import worktrees
    worktrees.refresh_clone({"name": "app"}, world.branch)
    assert calls
    for cmd, kw in calls:
        assert kw["timeout"] == worktrees.REFRESH_GIT_TIMEOUT, cmd
        assert kw["env"]["GIT_TERMINAL_PROMPT"] == "0", cmd
        if "config" not in cmd:      # the question whether the user chose an ssh command comes first
            assert kw["env"]["GIT_SSH_COMMAND"] == "ssh -o BatchMode=yes", cmd
    assert any("fetch" in cmd for cmd, kw in calls)
    assert not [cmd for cmd, kw in calls if set(cmd) & {"push", "rebase", "reset", "checkout", "clean", "stash", "pull"}]


def test_happy_the_users_own_ssh_command_is_kept(world, calls, monkeypatch):
    from factory.core import worktrees
    monkeypatch.setenv("GIT_SSH_COMMAND", "ssh -i /my/key")
    worktrees.refresh_clone({"name": "app"}, world.branch)
    assert {kw["env"]["GIT_SSH_COMMAND"] for cmd, kw in calls} == {"ssh -i /my/key"}


def test_happy_core_ssh_command_in_git_config_is_not_overridden(world, calls):
    from factory.core import worktrees
    git("config", "core.sshCommand", "ssh -i /configured", cwd=world.clone)
    worktrees.refresh_clone({"name": "app"}, world.branch)
    assert all("GIT_SSH_COMMAND" not in kw["env"] for cmd, kw in calls)


# ---- several jobs at once -------------------------------------------------------------------------

def test_happy_two_refreshes_and_a_worktree_creation_at_once_all_finish_without_a_lock_error(world):
    from factory.core import worktrees
    new = world.advance("merged")
    results, errors = [], []
    barrier = threading.Barrier(3)

    def refresh():
        barrier.wait()
        results.append(worktrees.refresh_clone({"name": "app"}, world.branch))

    def create():
        barrier.wait()
        try:
            worktrees.create("T-1", "app")
        except Exception as e:      # noqa: BLE001 - the test reports whatever it was
            errors.append(e)
    threads = [threading.Thread(target=refresh), threading.Thread(target=refresh), threading.Thread(target=create)]
    for t in threads:
        t.start()
    for t in threads:
        t.join(120)
    assert not any(t.is_alive() for t in threads) and not errors
    assert len(results) == 2 and all(w is None or "cannot lock ref" not in w for h, w in results)
    assert world.head() == new


def test_unhappy_a_lock_held_too_long_does_not_stop_create(world, monkeypatch):
    from factory.core import worktrees
    monkeypatch.setattr(worktrees, "CREATE_LOCK_WAIT", 0.2)
    fd = os.open(world.clone / ".git" / "factory-update.lock", os.O_RDWR | os.O_CREAT)
    fcntl.flock(fd, fcntl.LOCK_EX)
    try:
        path, created = worktrees.create("T-1", "app")
    finally:
        os.close(fd)
    assert created and path.is_dir()


# ---- the commit a spec was written against --------------------------------------------------------

def test_happy_the_commit_is_recorded_by_code_and_is_the_one_read_before_the_agent_started(world):
    start = world.head()
    new = world.advance("merged")
    world.stage("spec", during=lambda: world.repos.commit(world.clone, "moved while the agent works"))
    assert world.head() != new, "the clone moved while the agent ran"
    spec = (world.job / "spec.md").read_text()
    assert spec.count("## Written against") == 1 and "deadbeef" not in spec, "the agent's own block is replaced"
    assert spec.rstrip().endswith(f"## Written against\n\napp: {new}")
    assert start not in spec
    import json
    assert json.loads((world.job / "runner.json").read_text())["written_against"] == {"app": new}


def test_happy_a_rewrite_records_the_commit_again(world):
    new = world.advance("merged")
    world.stage("rewrite")
    assert (world.job / "spec.md").read_text().rstrip().endswith(f"app: {new}")
