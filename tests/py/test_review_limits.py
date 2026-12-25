"""The AI review looks in the full code, limits its parts, shows findings first; Ctrl-C during a fix leaves nothing."""
import os
import subprocess
from types import SimpleNamespace

import pytest

from factory import builder, fixer, runner
from factory.core import fix_state, project_config
from test_fix_review import World, git, good, more, res # noqa: F401  (the fix fixtures)
from test_review_parts import diff_of, rv, saved, verdict  # noqa: F401  (the review fixtures)

MET = [{"id": "P1", "repo": "app", "status": "met", "evidence": "x"},
       {"id": "P2", "repo": "app", "status": "met", "evidence": "y"}]


@pytest.fixture
def w(tmp_path, monkeypatch):
    return World(tmp_path, monkeypatch)


# ---- the folder of the code, in every prompt --------------------------------------------------------

def test_happy_a_build_review_names_the_folder_of_each_repository_also_with_a_replaced_prompt_file(rv):
    rv.prompt_file = "a replaced prompt file"
    rv.review(verdict())
    assert "worktrees/app" in rv.prompts[-1] and "worktrees/lib" not in rv.prompts[-1]
    rv.repos = ["app", "lib"]
    rv.review(verdict(), number=2)
    assert "worktrees/app" in rv.prompts[-1] and "worktrees/lib" in rv.prompts[-1]
    assert "not committed yet" not in rv.prompts[-1]


def test_happy_a_fix_review_names_the_folder_and_says_the_change_is_staged(w):
    good(w.wt)
    git(w.wt, "add", "-A")
    prompts = []
    ctx = SimpleNamespace(progress=lambda s: None, reviewer=lambda p: prompts.append(p) or
                          '```factory\n{"approved": true, "fixes": []}\n```')
    builder.review_fix(w.cfg, w.job, ctx, 1, "app", w.wt, "change it")
    assert "worktrees/app" in prompts[0] and "staged" in prompts[0] and "not committed yet" in prompts[0]


def test_happy_every_part_is_told_to_look_in_the_folder_and_a_single_part_has_no_part_text(rv, monkeypatch):
    monkeypatch.setattr(builder, "REVIEW_PROMPT_BYTES", 7000)
    rv.diff = diff_of(*[f"{c}.py" for c in "abcdef"], size=1500)
    rv.review(*[verdict()] * 10)
    assert len(rv.prompts) > 1
    for p in rv.prompts:
        assert "worktrees/app" in p and "look there before" in p and "`not proven`, never `not met`" in p
    rv.prompts.clear()
    monkeypatch.setattr(builder, "REVIEW_PROMPT_BYTES", 100000)
    rv.diff = diff_of("a.py")
    rv.review(verdict(), number=2)
    assert len(rv.prompts) == 1 and "This is part" not in rv.prompts[0] and "not in this part" not in rv.prompts[0]


# ---- policy.review_parts ----------------------------------------------------------------------------

def test_error_more_parts_than_the_limit_runs_no_reviewer_and_cannot_approve(rv, monkeypatch):
    monkeypatch.setattr(builder, "REVIEW_PROMPT_BYTES", 7000)
    rv.diff = diff_of(*[f"{c}.py" for c in "abcdef"], size=1500)
    ctx = rv.ctx_for(*[verdict()] * 20)
    cfg = {"policy": {"review_parts": 1}}
    res_ = builder.review(cfg, rv.job, ctx, 1)
    assert rv.prompts == [] and not res_.approved and not res_.complete
    assert "policy.review_parts" in res_.reason and "limit of 1" in res_.reason and "needs" in res_.reason
    assert "policy.review_parts" in saved(rv) and "INCOMPLETE" in saved(rv)
    builder.review({"policy": {"review_parts": 50}}, rv.job, ctx, 2)
    assert rv.prompts, "a higher setting lets the review run"


def test_happy_review_parts_is_ten_when_unset_and_tolerates_odd_values():
    assert builder.review_parts({}) == builder.review_parts({"policy": {}}) == 10
    assert builder.review_parts({"policy": {"review_parts": "7"}}) == 7
    for odd in (0, 51, "x", None, True, 2.5):
        assert builder.review_parts({"policy": {"review_parts": odd}}) == 10


def test_error_an_invalid_review_parts_is_refused_like_the_other_policy_numbers():
    for bad in (0, 51, "many", 1.5, True):
        problems = []
        project_config._policy(problems, {"policy": {"review_parts": bad}})
        assert any("policy.review_parts" in p for p in problems), bad
    problems = []
    policy = project_config._policy(problems, {})
    assert not problems and policy["review_parts"] == 10


# ---- every point met, every part that ran approves, one part fails -------------------------------------

def test_error_an_incomplete_review_does_not_approve_even_when_every_point_is_met(rv, monkeypatch):
    monkeypatch.setattr(builder, "REVIEW_PROMPT_BYTES", 7000)
    rv.diff = diff_of(*[f"{c}.py" for c in "abcdef"], size=1500)
    res_ = rv.review(verdict(acceptance=MET), RuntimeError("agent timed out"))
    assert not res_.approved and not res_.complete
    with pytest.raises(fixer.FixError, match="incomplete"):
        rv.build(verdict(acceptance=MET), RuntimeError("agent timed out"))


# ---- the card shows the findings first --------------------------------------------------------------

def test_happy_an_unapproved_fix_starts_with_what_the_reviewer_asked_for(w):
    wanted = res(False, wanted={"app": "Address these review findings:\n\nhandle the empty list"},
                 report="# AI review 1\n\nthe long heading")
    w.apply(good, more("a.txt"), more("b.txt"), review=w.reviews(wanted, wanted, wanted), instructions="change it")
    text = w.outcome["unapproved"]
    assert text.startswith("Address these review findings:") and "handle the empty list" in text[:400]
    lead = runner.unapproved_lead(text)
    assert "handle the empty list" in lead[:400]
    assert "the long heading" in w.outcome["review"]


def test_happy_an_incomplete_review_shows_its_reason_first_on_the_card():
    lead = runner.unapproved_lead("the review was incomplete, so it could not approve: needs 12 parts, limit of 10")
    assert "needs 12 parts" in lead[:400] and lead.startswith("NOT APPROVED")


# ---- Ctrl-C during a fix ------------------------------------------------------------------------------

def interrupt(wt):
    (wt / "new-untracked.txt").write_text("half\n")
    raise KeyboardInterrupt


def test_error_ctrl_c_during_the_edit_leaves_the_worktree_as_before_and_the_next_fix_runs(w):
    before = w.head
    with pytest.raises(KeyboardInterrupt):
        w.apply(interrupt, review=w.reviews(res(True)))
    w.untouched(before)
    assert not (w.wt / "new-untracked.txt").exists()
    w.apply(good, review=w.reviews(res(True)))
    assert w.head != before


def test_error_ctrl_c_during_the_review_leaves_the_worktree_as_before_and_the_next_fix_runs(w):
    before = w.head

    def review(number):
        raise KeyboardInterrupt
    with pytest.raises(KeyboardInterrupt):
        w.apply(good, review=review)
    w.untouched(before)
    w.apply(good, review=w.reviews(res(True)))
    assert w.head != before


def test_error_ctrl_c_after_the_base_was_refreshed_puts_head_back_and_removes_new_files(w):
    before = w.head
    (w.clone / "later.txt").write_text("trunk moved on\n")
    git(w.clone, "add", ".")
    git(w.clone, "commit", "-qm", "later")
    git(w.clone, "push", "-q", "origin", "trunk")
    with pytest.raises(KeyboardInterrupt):
        w.apply(interrupt, review=w.reviews(res(True)))
    w.untouched(before)
    assert not (w.wt / "new-untracked.txt").exists()
    w.apply(good, review=w.reviews(res(True)))


def test_error_when_the_cleaning_fails_the_mark_stays_and_the_next_fix_cleans_up(w, monkeypatch):
    before = w.head
    real = fixer.git
    broken = {"on": True}

    def failing(worktree, *args, **kw):
        if broken["on"] and args[:1] == ("clean",):
            raise fixer.FixError("git clean failed")
        return real(worktree, *args, **kw)
    monkeypatch.setattr(fixer, "git", failing)
    with pytest.raises(KeyboardInterrupt):
        w.apply(interrupt, review=w.reviews(res(True)))
    assert fix_state.marked(w.job, "app") and (w.wt / "new-untracked.txt").exists()
    broken["on"] = False
    w.apply(good, review=w.reviews(res(True)))
    assert not (w.wt / "new-untracked.txt").exists() and not fix_state.marked(w.job, "app") and w.head != before


def test_error_ctrl_c_without_the_mark_never_touches_the_owners_uncommitted_work(w):
    (w.wt / "mine.txt").write_text("my own work\n")
    with pytest.raises(fixer.FixError, match="uncommitted changes"):
        w.apply(good, review=w.reviews(res(True)))
    assert (w.wt / "mine.txt").read_text() == "my own work\n"
    assert not fix_state.marked(w.job, "app")


def test_error_ctrl_c_while_run_agent_waits_kills_the_agent_and_its_process_group(tmp_path, monkeypatch):
    seen = {}
    real_popen = subprocess.Popen

    class Popen(real_popen):
        def wait(self, timeout=None):
            if "pid" not in seen:
                seen["pid"] = self.pid
                seen["own_session"] = os.getsid(self.pid) != os.getsid(0)
                raise KeyboardInterrupt
            return super().wait(timeout)

    adapter = SimpleNamespace(environment=lambda env, d, permissions=None, read_dirs=(): dict(env),
                              command=lambda env, prompt, permissions=None, **o: ["sleep", "60"],
                              model=lambda env: "m")
    monkeypatch.setattr(runner, "agent_launcher", lambda: [])
    monkeypatch.setattr(runner.subprocess, "Popen", Popen)
    (tmp_path / "runs").mkdir()
    with pytest.raises(KeyboardInterrupt):
        runner.run_agent(adapter, dict(os.environ), "p", tmp_path, tmp_path / "runs" / "a.log", 60)
    assert seen["own_session"]
    with pytest.raises(ProcessLookupError):    # reaped and gone
        os.kill(seen["pid"], 0)
