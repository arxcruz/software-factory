"""Deleting a finished job (issue #142): `factory remove job`, POST /api/job-delete/<t>, and the core
behind both. Real git clones and worktrees; the forge is a stub `ask` or a fake `gh` on PATH."""
import fcntl
import json
import os
import subprocess
import threading
import time
import urllib.error
import urllib.request
from http.server import ThreadingHTTPServer
from pathlib import Path
from types import SimpleNamespace

import pytest

from conftest import CONFIG, git
from factory import runner
from factory.core import gitx, job_removal
from factory.errors import FactoryError
from test_hub_page import board_module

URL = "https://github.com/o/app/pull/3"


def snap(folder):
    """Every file and folder under `folder`, with the bytes of the files (not following links)."""
    out = {}
    for p in sorted(Path(folder).rglob("*")):
        key = str(p.relative_to(folder))
        out[key] = None if p.is_dir() or p.is_symlink() else p.read_bytes()
    return out


def listed(clone):
    return git("worktree", "list", "--porcelain", cwd=clone)


class World:
    def __init__(self, sandbox, repos, cli):
        self.sb, self.git, self.cli = sandbox, repos, cli
        self.clones = {}

    def clone(self, *names):
        for n in names:
            self.clones[n], _ = self.git.plain_clone(n)
        self.git.config(*self.clones)

    def job(self, ticket="T-1", phase="done", repos=("app",), **extra):
        for r in repos:
            assert self.cli.python("checkout", ticket, r).rc == 0
        self.sb.make_job(ticket, phase, **extra)
        (self.sb.job(ticket) / "spec.md").write_text("the spec")
        return self.sb.job(ticket)

    def mark(self):
        """The incident ledger has been imported already, as in a project that has run for a while."""
        (self.sb.jobs / ".incidents.backfilled").write_text("x\n")


@pytest.fixture
def world(sandbox, repos, cli, monkeypatch):
    for k, v in sandbox.env.items():
        monkeypatch.setenv(k, v)
    w = World(sandbox, repos, cli)
    w.clone("app")
    w.mark()
    return w


def closed(entry):
    return "closed"


def mr(state="opened", url=URL, **kw):
    return {"mr": {"number": 3, "url": url, "state": state}, **kw}


# ---- the delete -----------------------------------------------------------------------------

def test_deleting_a_done_job_removes_its_folder_and_worktrees_and_nothing_else(world):
    world.clone("lib")
    job = world.job("T-1", repos=("app", "lib"))
    world.job("T-2")
    (world.sb.jobs / ".decisions.json").write_text('{"ticket": "T-9", "status": "approved"}\n')
    (world.sb.jobs / ".incidents.jsonl").write_text("{}\n")
    elsewhere = {k: v for k, v in snap(world.sb.jobs).items() if not k.split("/")[0] == "T-1"}
    files = {n: {k: v for k, v in snap(c).items() if not k.startswith(".git")} for n, c in world.clones.items()}
    job_removal.delete("T-1")            # nothing stubbed: its own lock and re-check
    assert not job.exists()
    for name, clone in world.clones.items():
        assert "T-1" not in listed(clone)
        assert "factory/T-1" in git("branch", "--list", cwd=clone)    # branches stay
        assert {k: v for k, v in snap(clone).items() if not k.startswith(".git")} == files[name]
    assert snap(world.sb.jobs) == elsewhere     # other jobs, .decisions.json, the incident ledger: byte for byte


def test_a_leftover_gate_base_worktree_is_taken_off_the_clone_and_a_stuck_prune_is_named_and_retried(world, monkeypatch):
    clone = world.clones["app"]
    job = world.job()
    base = job / "gate-base" / "app"
    base.parent.mkdir()
    git("worktree", "add", "--detach", base, "main", cwd=clone)
    real = job_removal._git

    def stuck(c, *a, **k):      # git refuses to remove, and prune does nothing: the clone keeps listing them
        if a[:2] == ("worktree", "remove"):
            return 1, "refused"
        return (0, "") if a[:2] == ("worktree", "prune") else real(c, *a, **k)
    monkeypatch.setattr(job_removal, "_git", stuck)
    with pytest.raises(FactoryError) as e:
        job_removal.delete("T-1")
    assert str(base) in str(e.value) or str(os.path.realpath(base)) in str(e.value)
    assert (job / "state.json").is_file() and str(os.path.realpath(base)) in listed(clone)
    monkeypatch.setattr(job_removal, "_git", real)
    job_removal.delete("T-1")             # the retry, with a real git
    assert not job.exists() and "gate-base" not in listed(clone)


def test_a_worktree_git_refuses_or_that_is_locked_is_still_deleted(world, monkeypatch):
    world.clone("lib")
    clone, lib = world.clones["app"], world.clones["lib"]
    job = world.job(repos=("app", "lib"))
    git("worktree", "lock", job / "worktrees" / "lib", cwd=lib)
    real = job_removal._git
    monkeypatch.setattr(job_removal, "_git", lambda c, *a, **k:
                        (1, "refused") if a[:2] == ("worktree", "remove") and str(a[-1]).endswith("worktrees/app")
                        else real(c, *a, **k))
    job_removal.delete("T-1")
    assert not job.exists()
    for c in (clone, lib):
        assert "T-1" not in listed(c)


def test_it_fails_halfway_says_what_is_left_and_a_second_call_finishes(world):
    if os.geteuid() == 0:
        pytest.skip("root can delete anything")
    clone = world.clones["app"]
    job = world.job()
    stuck = job / "logs" / "deep"
    stuck.mkdir(parents=True)
    (stuck / "f.txt").write_text("x")
    stuck.chmod(0o500)
    try:
        with pytest.raises(FactoryError) as e:
            job_removal.delete("T-1")
        assert str(stuck) in str(e.value) and "try again" in str(e.value)
        assert (job / "state.json").is_file()      # the card still shows
        assert job_removal.refusal("T-1") is None
    finally:
        stuck.chmod(0o700)
    job_removal.delete("T-1")
    assert not job.exists() and "T-1" not in listed(clone)


def test_a_leftover_folder_with_only_a_lock_is_finished_not_refused(world):
    job = world.sb.job("T-1")
    job.mkdir()
    (job / ".runner-lock").write_text("")
    assert job_removal.refusal("T-1") is None
    job_removal.delete("T-1")
    assert not job.exists()


def test_a_folder_with_other_files_and_no_state_is_not_a_job(world):
    job = world.sb.job("T-1")
    job.mkdir()
    (job / "notes.txt").write_text("x")
    assert "no such job" in job_removal.refusal("T-1")
    with pytest.raises(FactoryError):
        job_removal.delete("T-1")
    assert (job / "notes.txt").exists()


# ---- refusals ---------------------------------------------------------------------------------

def test_a_job_that_is_not_done_is_refused_and_nothing_changes(world):
    job = world.job(phase="review")
    before = snap(job)
    assert "not finished" in job_removal.refusal("T-1")
    with pytest.raises(job_removal.Refused):
        job_removal.delete("T-1")
    after = snap(job)
    after.pop(".runner-lock", None)     # the empty lock file may be made by the attempt, and stays
    assert after == {k: v for k, v in before.items() if k != ".runner-lock"}


def test_a_run_holding_the_runner_lock_refuses_even_from_another_descriptor_in_this_process(world):
    job = world.job()
    before = snap(job)
    with open(job / ".runner-lock", "w") as other:
        fcntl.flock(other, fcntl.LOCK_EX)
        assert "something runs" in job_removal.refusal("T-1")
        with pytest.raises(job_removal.Refused, match="something runs"):
            job_removal.delete("T-1")
    assert {k: v for k, v in snap(job).items() if k != ".runner-lock"} == {k: v for k, v in before.items() if k != ".runner-lock"}


def test_a_held_actions_lock_or_a_pending_approval_refuses_inside_delete_too(world):
    job = world.job()
    before = {k: v for k, v in snap(job).items() if not k.startswith(".")}
    with open(job / ".actions-lock", "w") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        with pytest.raises(job_removal.Refused, match="something runs"):
            job_removal.delete("T-1")
    (job / ".actions-lock").unlink()
    for status in ("pending", "reviewing"):
        (world.sb.jobs / ".decisions.json").write_text(json.dumps({"id": 1, "ticket": "T-1", "status": status}) + "\n")
        with pytest.raises(job_removal.Refused, match="approval"):
            job_removal.delete("T-1")
    assert {k: v for k, v in snap(job).items() if not k.startswith(".")} == before


def test_a_merge_request_that_opens_between_the_look_and_the_delete_is_refused_by_delete(world):
    job = world.job(repos=("app",), **{})
    state = world.sb.state("T-1")
    state["repos"] = [dict(name="app", **mr())]
    (job / "state.json").write_text(json.dumps(state))
    assert job_removal.refusal("T-1", closed) is None
    before, before_list = snap(job), listed(world.clones["app"])
    with pytest.raises(job_removal.Refused, match="still open"):
        job_removal.delete("T-1", lambda e: "open")
    assert (job / "state.json").is_file()
    after = snap(job)
    after.pop(".runner-lock", None)     # the empty lock file may be made by the attempt
    assert after == {k: v for k, v in before.items() if k != ".runner-lock"}
    assert listed(world.clones["app"]) == before_list


@pytest.mark.parametrize("where", ["repos", "replaced"])
def test_an_open_merge_request_refuses_and_a_closed_one_does_not(world, where):
    job = world.job()
    state = world.sb.state("T-1")
    state[where] = [dict(name="app", **mr())]
    (job / "state.json").write_text(json.dumps(state))
    why = job_removal.refusal("T-1", lambda e: "open")
    assert "app" in why and URL in why and "still open" in why
    assert job_removal.refusal("T-1", closed) is None


def test_a_never_merge_repository_merge_request_counts_like_any_other(world):
    job = world.job()
    state = world.sb.state("T-1")
    state["repos"] = [dict(name="testrepo", flags=["never-merge"], **mr())]
    (job / "state.json").write_text(json.dumps(state))
    assert "still open" in job_removal.refusal("T-1", lambda e: "open")
    assert job_removal.refusal("T-1", closed) is None


def test_no_answer_from_the_forge_refuses_and_is_never_taken_as_closed(world):
    job = world.job()
    state = world.sb.state("T-1")
    state["repos"] = [dict(name="app", **mr())]
    (job / "state.json").write_text(json.dumps(state))

    def broken(entry):
        raise TimeoutError("no answer")
    for ask in (broken, lambda e: "weird", lambda e: None):
        why = job_removal.refusal("T-1", ask)
        assert why and "could not check app merge request" in why and "try again" in why


def test_a_merge_request_recorded_as_finished_is_not_asked_about(world):
    job = world.job()
    state = world.sb.state("T-1")
    state["repos"] = [dict(name="app", **mr("merged")), dict(name="a2", **mr("closed")),
                      dict(name="a3", status="merged", **mr("opened")), {"name": "none"}]
    (job / "state.json").write_text(json.dumps(state))

    def never(entry):
        raise AssertionError("the forge was asked")
    assert job_removal.refusal("T-1", never) is None


def test_the_forge_is_asked_read_only_with_a_timeout_and_nothing_is_written(world, monkeypatch):
    job = world.job()
    state = world.sb.state("T-1")
    state["repos"] = [dict(name="app", **mr())]
    (job / "state.json").write_text(json.dumps(state))
    before = (job / "state.json").read_bytes()
    world.sb.tools.reply("gh", "api --hostname github.com repos/o/app/pulls/3", stdout='{"state": "open"}')
    assert "still open (asked github.com just now)" in job_removal.refusal("T-1")
    world.sb.tools.reply("gh", "api --hostname github.com repos/o/app/pulls/3", stdout='{"state": "closed"}')
    assert job_removal.refusal("T-1") is None
    calls = world.sb.tools.calls("gh")
    assert calls and all(c[:3] == ["api", "--hostname", "github.com"] and "-X" not in c and "-f" not in c for c in calls)
    assert (job / "state.json").read_bytes() == before
    seen = {}

    def slow(cmd, **kw):
        seen.update(kw)
        raise subprocess.TimeoutExpired(cmd, kw.get("timeout"))
    monkeypatch.setattr(job_removal.subprocess, "run", slow)
    assert "could not check" in job_removal.refusal("T-1") and seen["timeout"] == 20


def test_a_gitlab_merge_request_is_asked_through_glab(world):
    job = world.job()
    state = world.sb.state("T-1")
    state["repos"] = [dict(name="app", mr={"number": 4, "web_url": "https://gitlab.example/g/p/-/merge_requests/4", "state": "opened"})]
    (job / "state.json").write_text(json.dumps(state))
    world.sb.tools.reply("glab", "api --hostname gitlab.example projects/g%2Fp/merge_requests/4", stdout='{"state": "opened"}')
    assert "still open" in job_removal.refusal("T-1")
    world.sb.tools.reply("glab", "api --hostname gitlab.example projects/g%2Fp/merge_requests/4", stdout='{"state": "merged"}')
    assert job_removal.refusal("T-1") is None


# ---- names and links ----------------------------------------------------------------------------

@pytest.mark.parametrize("name", ["../x", "a/b", "..", ".project", ".", "", "a\\b", "x\0y"])
def test_bad_ticket_names_are_refused_and_a_victim_outside_stays(world, name):
    victim = world.sb.root / "x"
    victim.mkdir()
    (victim / "state.json").write_text('{"phase": "done"}')
    assert job_removal.refusal(name)
    with pytest.raises(FactoryError):
        job_removal.delete(name)
    assert (victim / "state.json").exists()


def test_a_link_in_place_of_the_job_is_refused_and_its_target_is_untouched(world):
    target = world.sb.root / "elsewhere"
    target.mkdir()
    (target / "state.json").write_text('{"phase": "done"}')
    os.symlink(target, world.sb.job("T-1"))
    assert "link" in job_removal.refusal("T-1")
    with pytest.raises(FactoryError):
        job_removal.delete("T-1")
    assert (target / "state.json").exists() and os.path.islink(world.sb.job("T-1"))


def test_links_inside_the_job_are_removed_as_links_and_never_followed(world):
    job = world.job()
    target = world.sb.root / "precious"
    target.mkdir()
    (target / "f").write_text("x")
    os.symlink(target, job / "worktrees" / "link")
    (job / "gate-base").mkdir()
    os.symlink(target, job / "gate-base" / "link")
    os.symlink(target, job / "logs-link")
    job_removal.delete("T-1")
    assert not job.exists() and (target / "f").read_text() == "x"


# ---- the lessons and incidents --------------------------------------------------------------------

def test_the_incidents_of_a_stopped_step_are_saved_first_and_a_failed_import_refuses(world, monkeypatch):
    (world.sb.jobs / ".incidents.backfilled").unlink()
    job = world.job()
    (job / "actions.json").write_text(json.dumps({"fix:app": {"kind": "fix", "status": "stopped", "error": "boom boom"}}))
    real = job_removal.incidents.ensure_backfilled
    monkeypatch.setattr(job_removal.incidents, "ensure_backfilled", lambda d: None)     # the import fails: no marker
    before = snap(job)
    with pytest.raises(FactoryError, match="could not save the job's recorded incidents"):
        job_removal.delete("T-1")
    after = snap(job)
    after.pop(".runner-lock", None)     # the empty lock file may be made by the attempt, and stays
    assert after == {k: v for k, v in before.items() if k != ".runner-lock"}
    monkeypatch.setattr(job_removal.incidents, "ensure_backfilled", real)
    job_removal.delete("T-1")
    assert not job.exists() and "boom boom" in (world.sb.jobs / ".incidents.jsonl").read_text()


# ---- no run during a delete ---------------------------------------------------------------------

def test_no_run_can_start_on_a_job_while_it_is_deleted(world, monkeypatch):
    monkeypatch.setattr(runner, "JOBS_DIR", world.sb.jobs)
    job = world.job()
    outcome = []

    def waiter():
        try:
            runner.execute("chat", "T-1")
            outcome.append("ran")
        except FactoryError as e:
            outcome.append(str(e))
    threads = []
    real = job_removal._free_worktrees

    def paused(j, left):
        t = threading.Thread(target=waiter)
        t.start()
        threads.append(t)
        time.sleep(0.3)         # the waiter is blocked on the lock the delete holds
        real(j, left)
    monkeypatch.setattr(job_removal, "_free_worktrees", paused)
    job_removal.delete("T-1")
    threads[0].join(10)
    assert outcome and "no such job: T-1" in outcome[0]
    with pytest.raises(FactoryError, match="no such job"):
        runner.execute("chat", "T-1")
    assert not job.exists()


def _nothing_made(job):
    return [n for n in ("runs", "chat.jsonl", "state.json") if os.path.lexists(job / n)]


def test_no_run_can_start_on_a_job_while_it_is_deleted_also_after_state_json_is_gone(world, monkeypatch):
    monkeypatch.setattr(runner, "JOBS_DIR", world.sb.jobs)
    job = world.job()
    outcomes = {}
    seen = []

    def call(key):
        try:
            runner.execute("chat", "T-1")
            outcomes[key] = "ran"
        except FactoryError as e:
            outcomes[key] = str(e)
    blocked = threading.Thread(target=call, args=("blocked",))
    real_free = job_removal._free_worktrees

    def before_unlink(j, left):
        blocked.start()
        time.sleep(0.3)         # the waiter passed the state.json check and blocks in flock
        assert blocked.is_alive()
        seen.append(("before", _nothing_made(j) == ["state.json"]))
        real_free(j, left)
    monkeypatch.setattr(job_removal, "_free_worktrees", before_unlink)

    real_os = job_removal.os

    class Proxy:
        def __getattr__(self, name):
            return getattr(real_os, name)

        def unlink(self, path, *a, **kw):
            real_os.unlink(path, *a, **kw)
            if os.path.basename(str(path)) == "state.json" and os.path.dirname(str(path)) == str(job):
                # the pause: state.json is gone, the lock is still held, the folder is still there
                assert job.is_dir()
                with open(job / ".runner-lock") as probe:
                    with pytest.raises(OSError):
                        fcntl.flock(probe, fcntl.LOCK_EX | fcntl.LOCK_NB)
                assert blocked.is_alive()
                late = threading.Thread(target=call, args=("late",))
                late.start()
                late.join(10)
                seen.append(("late thread", _nothing_made(job)))
                try:
                    runner.execute("chat", "T-1")
                    seen.append(("direct", "ran"))
                except FactoryError as e:
                    seen.append(("direct", str(e)))
                seen.append(("after direct", _nothing_made(job)))
    monkeypatch.setattr(job_removal, "os", Proxy())
    job_removal.delete("T-1")
    monkeypatch.setattr(job_removal, "os", real_os)
    blocked.join(10)
    assert not blocked.is_alive()
    assert ("before", True) in seen
    assert ("late thread", []) in seen and ("after direct", []) in seen
    assert [s for s in seen if s[0] == "direct"] and "no such job: T-1" in dict(seen)["direct"]
    assert "no such job: T-1" in outcomes["late"]
    assert "no such job: T-1" in outcomes["blocked"]
    assert not job.exists()


# ---- what would be lost -------------------------------------------------------------------------

@pytest.mark.parametrize("setting", ["show", "start"])
def test_the_question_warns_that_the_task_stays_and_may_come_back_and_calls_no_tracker(world, monkeypatch, setting):
    world.sb.write_config(CONFIG.replace("policy: {recheck_comment: auto}", "policy: {new_task: %s}" % setting))
    world.job(repos=())

    def no_calls(*a, **k):
        raise AssertionError("something was called")
    monkeypatch.setattr(subprocess, "run", no_calls)
    lines = job_removal.losses("T-1")
    text = "\n".join(lines)
    assert "the task T-1 stays in the tracker" in text and "shows again in To do" in text
    assert ("starts it again by itself, because policy.new_task is start" if setting == "start"
            else "if policy.new_task were start") in text
    assert lines[-1] == "this cannot be undone"


def test_the_losses_name_each_worktree_with_its_branch_and_unsaved_work(world):
    job = world.job()
    (job / "worktrees" / "app" / "dirty.txt").write_text("x")
    text = "\n".join(job_removal.losses("T-1"))
    assert "worktree worktrees/app (branch factory/T-1): 1 uncommitted file" in text


# ---- the command ----------------------------------------------------------------------------------

def test_the_command_refuses_without_a_terminal_unless_yes_and_an_agent_never(world, cli):
    job = world.job()
    r = cli.python("remove", "job", "T-1")
    assert r.rc == 1 and "no terminal" in r.err and "the task T-1 stays in the tracker" in r.out and job.exists()
    r = cli.python("remove", "job", "T-1", env={"FACTORY_AGENT": "1"})
    assert r.rc == 1 and "owner's action" in r.err and job.exists()
    r = cli.python("remove", "job", "T-1", "--yes")
    assert r.rc == 0 and not job.exists()


def test_the_command_says_why_it_is_refused(world, cli):
    job = world.job(phase="build")
    r = cli.python("remove", "job", "T-1", "--yes")
    assert r.rc == 1 and "not finished" in r.err and job.exists()


def test_answering_no_on_the_terminal_changes_nothing(world, monkeypatch, capsys):
    from factory.commands import admin_cmds
    job = world.job()
    monkeypatch.delenv("FACTORY_AGENT", raising=False)      # the owner's terminal, not an agent's
    monkeypatch.setattr(admin_cmds.sys, "stdin", SimpleNamespace(isatty=lambda: True))
    monkeypatch.setattr("builtins.input", lambda prompt="": "n")
    admin_cmds.remove_job(SimpleNamespace(ticket="T-1", yes=False))
    assert "nothing was changed" in capsys.readouterr().out and job.exists()
    monkeypatch.setattr("builtins.input", lambda prompt="": "y")
    admin_cmds.remove_job(SimpleNamespace(ticket="T-1", yes=False))
    assert not job.exists()


# ---- the board -------------------------------------------------------------------------------------

@pytest.fixture
def site(world, web_key):
    board = board_module()
    srv = ThreadingHTTPServer(("127.0.0.1", 0), board.Handler)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    base = f"http://127.0.0.1:{srv.server_address[1]}"

    def get(path):
        try:
            with urllib.request.urlopen(base + path) as r:
                return r.status, json.loads(r.read())
        except urllib.error.HTTPError as e:
            return e.code, json.loads(e.read())
    yield SimpleNamespace(get=get, post=lambda path, keyed=True: web_key.post(base + path, {}, keyed=keyed))
    srv.shutdown()
    srv.server_close()


def test_the_board_deletes_with_the_key_only_and_says_why_when_it_refuses(world, site, monkeypatch):
    job = world.job()
    status, body = site.get("/api/job-delete/T-1")
    assert status == 200 and body["refusal"] is None and any("the task T-1 stays in the tracker" in l for l in body["losses"])
    assert site.post("/api/job-delete/T-1", keyed=False)[0] == 403 and job.exists()
    state = world.sb.state("T-1")
    state["repos"] = [dict(name="app", **mr())]
    (job / "state.json").write_text(json.dumps(state))
    monkeypatch.setattr(job_removal, "forge_state", lambda e: "open")
    code, text = site.post("/api/job-delete/T-1")
    assert code == 409 and "still open" in text and job.exists()
    assert "still open" in site.get("/api/job-delete/T-1")[1]["refusal"]
    monkeypatch.setattr(job_removal, "forge_state", closed)
    assert site.post("/api/job-delete/T-1")[0] == 200 and not job.exists()
    assert site.post("/api/job-delete/T-1")[0] == 404
    assert site.post("/api/job-delete/.project")[0] == 400 and site.get("/api/job-delete/..x")[0] == 400


def test_the_board_answers_500_with_what_is_left_when_the_delete_fails_halfway(world, site, monkeypatch):
    job = world.job()
    real = job_removal._remove

    def stuck(path, errors):
        if Path(path).name == "spec.md":
            errors.append((path, "Permission denied"))
            return
        real(path, errors)
    monkeypatch.setattr(job_removal, "_remove", stuck)
    code, text = site.post("/api/job-delete/T-1")
    assert code == 500 and "spec.md" in text and "try again" in text and (job / "state.json").is_file()
