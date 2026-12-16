"""The small pieces every command stands on."""
import json
import os
import threading

import pytest

from factory.core import gitx, jsonio, locks, paths, proc
from factory.errors import FactoryError


# ---- jsonio ------------------------------------------------------------------

def test_write_json_replaces_the_file_whole_and_leaves_no_temp_files(tmp_path):
    target = tmp_path / "a" / "state.json"
    jsonio.write_json(target, {"x": 1})
    jsonio.write_json(target, {"x": 2, "y": [1, 2]})
    assert json.loads(target.read_text()) == {"x": 2, "y": [1, 2]}
    assert [p.name for p in target.parent.iterdir()] == ["state.json"]


def test_write_json_failing_halfway_keeps_the_old_file(tmp_path):
    target = tmp_path / "state.json"
    jsonio.write_json(target, {"x": 1})
    with pytest.raises(TypeError):
        jsonio.write_json(target, {"x": object()})
    assert json.loads(target.read_text()) == {"x": 1}
    assert [p.name for p in tmp_path.iterdir()] == ["state.json"]


def test_read_json_gives_the_default_for_missing_or_broken_files(tmp_path):
    assert jsonio.read_json(tmp_path / "nope.json", {"d": 1}) == {"d": 1}
    (tmp_path / "bad.json").write_text("{oops")
    assert jsonio.read_json(tmp_path / "bad.json") is None


def test_jsonl_appends_one_record_per_line_and_skips_broken_lines(tmp_path):
    f = tmp_path / "deep" / "log.jsonl"
    jsonio.append_jsonl(f, {"a": "é"})
    jsonio.append_jsonl(f, {"b": 2})
    with open(f, "a") as fh:
        fh.write("not json\n\n")
    assert jsonio.read_jsonl(f) == [{"a": "é"}, {"b": 2}]
    assert jsonio.read_jsonl(tmp_path / "missing") == []
    assert f.read_text().splitlines()[0] == '{"a":"é"}'


def test_parallel_appends_never_mix_lines(tmp_path):
    f = tmp_path / "log.jsonl"
    threads = [threading.Thread(target=lambda i=i: [jsonio.append_jsonl(f, {"n": i, "pad": "x" * 500})
                                                    for _ in range(20)]) for i in range(8)]
    [t.start() for t in threads]
    [t.join() for t in threads]
    assert len(jsonio.read_jsonl(f)) == 160


# ---- locks -------------------------------------------------------------------

def test_a_lock_is_taken_and_given_back(tmp_path):
    with locks.dir_lock(tmp_path, ".l"):
        assert (tmp_path / ".l").is_dir()
    assert not (tmp_path / ".l").exists()


def test_a_lock_is_given_back_when_the_work_fails(tmp_path):
    with pytest.raises(RuntimeError):
        with locks.dir_lock(tmp_path, ".l"):
            raise RuntimeError("boom")
    assert not (tmp_path / ".l").exists()


def test_a_lock_that_stays_makes_the_caller_give_up_with_its_message(tmp_path):
    (tmp_path / ".l").mkdir()
    with pytest.raises(FactoryError, match="my lock busy"):
        with locks.dir_lock(tmp_path, ".l", tries=2, pause=0.01, busy="my lock busy"):
            pass
    assert (tmp_path / ".l").exists()  # someone else's lock is not ours to remove


def test_the_default_message_names_the_lock(tmp_path):
    (tmp_path / ".l").mkdir()
    with pytest.raises(FactoryError, match="l busy"):
        with locks.dir_lock(tmp_path, ".l", tries=1, pause=0):
            pass


# ---- paths -------------------------------------------------------------------

def test_paths_follow_the_environment_on_every_call(monkeypatch, tmp_path):
    monkeypatch.setenv("FACTORY_DIR", str(tmp_path / "f"))
    monkeypatch.delenv("JOBS_DIR", raising=False)
    assert paths.jobs_dir() == tmp_path / "f" / "jobs"
    assert paths.repos_dir() == tmp_path / "f" / "repos"
    monkeypatch.setenv("JOBS_DIR", str(tmp_path / "j"))
    assert paths.state_file("T-1") == tmp_path / "j" / "T-1" / "state.json"
    monkeypatch.setenv("FACTORY_CONFIG", str(tmp_path / "c.yaml"))
    assert paths.config_file() == tmp_path / "c.yaml"


def test_use_jobs_dir_is_temporary_and_restores_what_was_there(monkeypatch, tmp_path):
    monkeypatch.setenv("JOBS_DIR", "/before")
    with paths.use_jobs_dir(tmp_path):
        assert paths.jobs_dir() == tmp_path
    assert os.environ["JOBS_DIR"] == "/before"
    monkeypatch.delenv("JOBS_DIR")
    with paths.use_jobs_dir(tmp_path):
        pass
    assert "JOBS_DIR" not in os.environ


# ---- proc --------------------------------------------------------------------

def test_run_returns_the_result_whatever_the_exit_code():
    p = proc.run(["sh", "-c", "echo out; echo err >&2; exit 3"])
    assert (p.returncode, p.stdout, p.stderr) == (3, "out\n", "err\n")


def test_check_raises_with_the_programs_own_message():
    with pytest.raises(FactoryError, match="it said no"):
        proc.check(["sh", "-c", "echo 'it said no' >&2; exit 1"])
    with pytest.raises(FactoryError, match=r"sh failed \(2\)"):
        proc.check(["sh", "-c", "exit 2"])
    assert proc.check(["true"]).returncode == 0


def test_a_missing_program_and_a_slow_one_are_factory_errors():
    with pytest.raises(FactoryError, match="no-such-program-xyz: command not found"):
        proc.run(["no-such-program-xyz"])
    with pytest.raises(FactoryError, match="timed out after 0.2s"):
        proc.run(["sleep", "5"], timeout=0.2)
    with pytest.raises(FactoryError, match="command not found"):
        proc.stream(["no-such-program-xyz"])
    assert proc.stream(["true"]) == 0 and proc.stream(["false"]) == 1


# ---- gitx --------------------------------------------------------------------

def test_gitx_answers_the_questions_the_factory_asks(repos, tmp_path):
    clone, seed = repos.plain_clone("app")
    assert gitx.current_branch(clone) == "main"
    assert gitx.branch_exists(clone, "main") and not gitx.branch_exists(clone, "nope")
    assert gitx.has_remote(clone, "origin") and not gitx.has_remote(clone, "upstream")
    assert gitx.dirty_count(clone) == 0
    (clone / "x").write_text("1")
    assert gitx.dirty_count(clone) == 1
    assert gitx.out(clone, "rev-parse", "--abbrev-ref", "HEAD") == "main"
    assert gitx.ok(clone, "status") and not gitx.ok(clone, "bogus-subcommand")
    assert not gitx.rebase_in_progress(clone)
    assert gitx.current_branch(tmp_path) == ""  # not a repository
