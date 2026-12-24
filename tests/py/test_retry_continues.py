"""A build the checks stopped is not thrown away: the next run for the same work goes on from it."""
import json
import subprocess

import pytest

from factory import fixer
from factory.core import verify


def git(where, *args):
    return subprocess.run(["git", "-C", str(where), "-c", "user.name=t", "-c", "user.email=t@t", *args],
                          check=True, capture_output=True, text=True).stdout.strip()


class Work:
    """A job with a real worktree. The checks pass when good.txt says "good"."""
    def __init__(self, tmp, mp):
        self.clone, self.job = tmp / "clone", tmp / "jobs" / "T-1"
        self.wt = self.job / "worktrees" / "app"
        self.clone.mkdir()
        self.job.mkdir(parents=True)
        git(self.clone, "init", "-q", "-b", "trunk")
        (self.clone / "a.txt").write_text("one\n")
        git(self.clone, "add", ".")
        git(self.clone, "commit", "-qm", "first")
        git(self.clone, "worktree", "add", "-q", "-b", "factory/T-1", str(self.wt))
        (self.job / "spec.md").write_text("the spec\n")
        self.steps, self.prompts, self.checks = [], [], 0
        self.unrunnable = False
        mp.setattr(fixer, "gate", self.gate)
        mp.setattr(verify, "unsandboxed_note", lambda repo: "")
        mp.setattr(verify, "sandboxed", lambda: False)
        mp.setattr(fixer.pack, "prompt", lambda name, cfg=None: "build it")
        mp.setattr(fixer.config, "config_path", lambda: tmp / "config.yaml")
        mp.setattr(fixer.incidents, "record_for_job", lambda *a, **k: None)

    def gate(self, job, repo, base=None):
        self.checks += 1
        if self.unrunnable:
            raise fixer.FixError("no sandbox", "checks-unrunnable")
        good = self.wt / "good.txt"
        return good.is_file() and good.read_text() == "good\n", f"report {self.checks}\n"

    def run(self, builder=None, instructions="implement it", **kw):
        def agent(prompt, worktree):
            self.prompts.append(prompt)
            assert builder, "the builder was not expected to run"
            return builder(worktree) or "summary"
        self.steps.clear()
        self.prompts.clear()
        self.checks = 0
        return fixer.edit({}, self.job, "app", self.wt, instructions, agent, self.steps.append, **kw)

    def fail(self, **kw):
        def bad(wt):
            (wt / "big.txt").write_text("a lot of work\n\n \n")         # ends in blank lines on purpose
            (wt / "image.bin").write_bytes(bytes(range(256)))
            (wt / "a.txt").write_text("two\n")
            (wt / "good.txt").write_text("bad\n")
            return "what I did"
        with pytest.raises(fixer.FixError, match="still fail after 3 attempts"):
            self.run(bad, **kw)
        assert git(self.wt, "status", "--porcelain") == "", "the worktree is left as it was"

    @property
    def continued(self):
        return "continuing from the work of the last run" in self.steps


@pytest.fixture
def work(tmp_path, monkeypatch):
    return Work(tmp_path, monkeypatch)


def test_happy_a_retry_goes_on_from_the_kept_work_with_a_fresh_report(work):
    work.fail()
    seen = {}

    def correct(wt):
        seen["big"], seen["bin"] = (wt / "big.txt").read_text(), (wt / "image.bin").read_bytes()
        (wt / "good.txt").write_text("good\n")
    assert work.run(correct) == "summary"
    assert seen == {"big": "a lot of work\n\n \n", "bin": bytes(range(256))}, "every byte of the work is back"
    assert work.continued and len(work.prompts) == 1
    assert "do not start over" in work.prompts[0] and "report 1" in work.prompts[0], "the checks ran again first"
    staged = git(work.wt, "diff", "--cached", "--name-only").split()
    assert staged == ["a.txt", "big.txt", "good.txt", "image.bin"]


def test_happy_when_the_reason_is_gone_the_kept_work_passes_without_the_builder(work, monkeypatch):
    work.fail()
    monkeypatch.setattr(fixer, "gate", lambda *a, **k: (True, "GATE: PASS\n"))
    assert work.run() == "what I did", "the title and description of the commit come from the kept summary"
    assert work.continued and work.prompts == []


def test_happy_work_stopped_by_a_missing_sandbox_is_kept_too(work):
    work.unrunnable = True
    with pytest.raises(fixer.FixError, match="no sandbox"):
        work.run(lambda wt: (wt / "good.txt").write_text("good\n") and "done")
    work.unrunnable = False
    assert work.run() == "done" and work.prompts == []


@pytest.mark.parametrize("change", ["spec", "instructions", "template"])
def test_edge_other_work_starts_from_nothing(work, change):
    work.fail()
    kw = {}
    if change == "spec":
        (work.job / "spec.md").write_text("another spec\n")
    elif change == "instructions":
        kw["instructions"] = "something else"
    else:
        kw["template"] = "fix.md"

    def fresh(wt):
        assert not (wt / "big.txt").exists()
        (wt / "good.txt").write_text("good\n")
    work.run(fresh, **kw)
    assert not work.continued and "do not start over" not in work.prompts[0]


def test_edge_work_that_does_not_fit_the_code_any_more_is_left_and_said(work):
    work.fail()
    (work.wt / "a.txt").write_text("three\n")
    git(work.wt, "commit", "-qam", "newer")

    def fresh(wt):
        assert not (wt / "big.txt").exists() and (wt / "a.txt").read_text() == "three\n"
        (wt / "good.txt").write_text("good\n")
    work.run(fresh)
    assert not work.continued and any("does not fit the code any more" in s for s in work.steps)


def test_edge_work_that_passed_is_not_used_again(work):
    work.fail()
    work.run(lambda wt: (wt / "good.txt").write_text("good\n") and None)
    git(work.wt, "reset", "-q", "--hard")
    work.run(lambda wt: (wt / "good.txt").write_text("good\n") and None)
    assert not work.continued


def test_edge_after_two_continued_runs_that_fail_a_retry_starts_from_nothing(work):
    used = []
    for _ in range(5):
        work.fail()
        used.append(work.continued)
    assert used == [False, True, True, False, True]


@pytest.mark.parametrize("text", ["", "[]", "{", '{"patch": 5}', '{"patch": "../../x", "key": 1, "continued": 0}'])
def test_unhappy_a_broken_record_is_ignored(work, text):
    work.fail()
    (work.job / "fixes" / ".kept-app.json").write_text(text)
    work.run(lambda wt: (wt / "good.txt").write_text("good\n") and None)
    assert not work.continued


def test_security_kept_work_that_changes_what_the_checks_execute_needs_a_sandbox(work, monkeypatch):
    monkeypatch.setattr(verify, "sandboxed", lambda: True)

    def bad(wt):
        (wt / "conftest.py").write_text("x = 1\n")
    with pytest.raises(fixer.FixError, match="still fail"):
        work.run(bad)
    monkeypatch.setattr(verify, "sandboxed", lambda: False)
    with pytest.raises(fixer.FixError, match="review it by hand"):
        work.run()
    assert work.checks == 0, "nothing was executed"
    assert json.loads((work.job / "fixes" / ".kept-app.json").read_text())["continued"] == 0, "still there for later"


def test_unhappy_another_failure_in_the_same_second_does_not_replace_the_kept_work(work, monkeypatch):
    monkeypatch.setattr(fixer.time, "time", lambda: 1000)
    work.fail()

    def risky(wt):
        (wt / "tox.ini").write_text("x\n")
    with pytest.raises(fixer.FixError, match="review it by hand"):
        work.run(risky)

    def correct(wt):
        assert not (wt / "tox.ini").exists(), "the refused edit is not part of the kept work"
        (wt / "good.txt").write_text("good\n")
    work.run(correct)
    assert work.continued and len(list((work.job / "fixes").glob("failed-app-1000*.patch"))) == 2
