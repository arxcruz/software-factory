"""How a fix ends, through the real runner: `run_actions` and its `fix` handler, and the real `check()`, which
loads runner.json once and writes that copy back (so a record or a mark kept in it would be lost).

A real git repository (the `World` of test_fix_review), `policy.push: auto`, the builder and the review scripted.
Covers the endings of a fix (J), the record across `check()` (J1) and across later fixes (J2), interruptions and the
editing mark (K, K1) and an edit that fails in any round (K2)."""
import json
from types import SimpleNamespace

import pytest

from factory import actions, fixer
from factory.core import fix_state
from test_fix_review import World, git, res, good, more, bad

COMMENT = {"repo": "app", "author": "x", "ts": "t", "body": "please look", "id": 1}


class Killed(BaseException):
    """The process died: nothing after this point runs, not even a `finally` (see Rig.killed)."""


def nothing(wt):
    return None


def boom(wt):
    raise RuntimeError("the agent died")


def die_in_edit(wt):
    (wt / "leftover.txt").write_text("half done\n")
    raise Killed()


def die_in_review(number):
    raise Killed()


class Rig:
    def __init__(self, w, rn, mp):
        self.w, self.rn, self.mp = w, rn, mp
        self.pushed, self.notes, self.edits, self.review = [], [], [], None
        self.triage, self.comments, self.n = "triage report", [COMMENT], 0
        w.cfg["policy"] = {"push": "auto", "auto_fix": "auto"}
        adapter = SimpleNamespace(capabilities={"edit_files"}, context_size=lambda lines: 0)
        mp.setattr(rn, "JOBS_DIR", w.job.parent)
        mp.setattr(rn, "dash", lambda *a: self.notes.append(a))
        mp.setattr(rn.config, "load", lambda: w.cfg)
        mp.setattr(rn, "prepare", lambda *a: ("claude", {}, adapter))
        mp.setattr(rn, "read_dirs", lambda job: [])
        mp.setattr(rn, "build_prompt", lambda *a: "prompt")
        mp.setattr(rn, "handlers", lambda *a: {})
        mp.setattr(rn, "reconcile", lambda *a, **k: None)
        mp.setattr(rn, "download_logs", lambda *a: None)
        mp.setattr(rn, "fire", lambda *a: None)
        mp.setattr(rn.useragents, "context", lambda *a: "")
        mp.setattr(rn, "poll", lambda ticket, job, memory: ("report", [], self.comments))
        mp.setattr(rn, "run_agent", self.agent)
        mp.setattr(rn, "fix_review_for", lambda cfg, job, req, repo, instr: self.review if (instr or "").strip() else None)
        mp.setattr(actions, "_note", lambda *a: None)
        mp.setattr(actions, "_decisions", lambda: {})                    # nobody approves a card by hand here
        mp.setattr(actions.board, "request", lambda *a, **k: 7)
        mp.setattr(actions, "propose_recheck", lambda *a: None)
        mp.setattr(actions, "release", lambda *a: None)
        mp.setattr(fixer, "push", lambda cfg, job, repo, sha: self.pushed.append(repo))

    def agent(self, adapter, env, prompt, cwd, log, timeout, perms=None, **kw):
        if perms == "edit_files":                    # the builder of a fix
            self.w.prompts.append(prompt)
            return {"text": self.edits.pop(0)(cwd) or "summary"}
        return {"text": self.triage, "session": "s"}  # the triage agent of check()

    # ---- driving ----
    def propose(self, instructions="change it", message=None):
        self.n += 1
        key = f"fix:app:{self.n}"
        actions.propose(self.w.cfg, self.w.job, key, "fix", "app", instructions=instructions, message=message,
                        description="fix app")
        return key

    def set_up(self, edits, reviews):
        self.edits = list(edits)
        self.review = reviews if callable(reviews) else (self.w.reviews(*reviews) if reviews is not None else None)

    def fix(self, edits, reviews, instructions="change it", message=None):
        """Propose a fix and run it. Returns (its key, the errors of run_actions)."""
        self.set_up(edits, reviews)
        key = self.propose(instructions, message)
        return key, self.rn.run_actions(self.w.cfg, self.w.job)

    def message_fix(self):
        return self.fix([], None, instructions="", message=f"message number {self.n + 1}")

    def killed(self, edits, reviews, instructions="change it"):
        """A fix whose process dies (so its `finally` never runs, and the mark stays)."""
        self.set_up(edits, reviews)
        key = self.propose(instructions)
        with pytest.MonkeyPatch.context() as m:
            m.setattr(fix_state, "unmark", lambda job, repo: None)
            # a real SIGKILL runs no cleanup at all; `apply` now also cleans up on Ctrl-C (BaseException)
            m.setattr(fixer, "_undo", lambda worktree, start, editing: False)
            with pytest.raises(Killed):
                self.rn.run_actions(self.w.cfg, self.w.job)
        return key

    def check(self):
        self.rn.check("T-1", self.w.job, None)

    # ---- reading ----
    def data(self):
        return json.loads((self.w.job / "actions.json").read_text())

    def card(self, key):
        return self.data()[key]

    def push_cards(self):
        return [a for a in self.data().values() if a["kind"] == "push"]

    def reword_card(self):
        [card] = [c for c in self.push_cards() if "new commit message" in c["description"]][-1:]
        return card

    def rebase(self):
        """What "factory sync" does: the branch goes onto a newer trunk (a new commit id and tree) and is pushed."""
        w = self.w
        (w.clone / "z.txt").write_text("trunk moved on\n")
        git(w.clone, "add", ".")
        git(w.clone, "commit", "-qm", "later")
        git(w.clone, "push", "-q", "origin", "trunk")
        git(w.wt, "fetch", "-q", "origin", "trunk")
        git(w.wt, "rebase", "-q", "FETCH_HEAD")
        git(w.wt, "push", "-q", "--force", "origin", "factory/T-1")

    def unapproved_fix(self, findings, edit=good):
        """A fix that is amended without the review's approval."""
        key, errors = self.fix([edit], [res(False, report=findings)])
        assert errors == [] and self.card(key)["status"] == "done"
        return key


@pytest.fixture
def rig(sandbox, tmp_path, monkeypatch):
    from factory import runner
    for k in ("JOBS_DIR", "FACTORY_DIR", "FACTORY_CONFIG", "HOME"):
        monkeypatch.setenv(k, sandbox.env[k])
    return Rig(World(tmp_path, monkeypatch), runner, monkeypatch)


def tree(wt, rev="HEAD"):
    return git(wt, "rev-parse", f"{rev}^{{tree}}")


# ---- J: each ending of a fix, with policy.push: auto -------------------------------------------------

def test_happy_an_approved_fix_is_amended_pushed_by_policy_and_clears_the_record(rig):
    w = rig.w
    fix_state.record_add(w.job, "app", "an older fix was not approved")
    before = w.head
    key, errors = rig.fix([good], [res(True)])
    assert errors == [] and rig.card(key)["status"] == "done"
    [card] = rig.push_cards()
    assert "always_ask" not in card and card["status"] == "done", "policy approved it by itself"
    assert rig.pushed == ["app"] and w.head != before
    assert fix_state.record_of(w.job, "app") == [] and w.order == ["checks", "review", "amend"]


def test_happy_a_fix_not_approved_after_the_rounds_is_recorded_before_the_amend_and_always_asks(rig):
    w = rig.w
    before = w.head
    wanted = res(False, wanted={"app": "still wrong"}, report="the findings of the reviewer")
    key, errors = rig.fix([good, more("r1.txt"), more("r2.txt")], [wanted, wanted, wanted])
    assert errors == [] and rig.card(key)["status"] == "done", "the action is done"
    assert [e["text"] for e in w.record_at_amend if "the findings of the reviewer" in e["text"]], \
        "the record file existed when the amend ran"
    [card] = rig.push_cards()
    assert card["always_ask"] is True and card["status"] == "waiting", "push: auto does not approve it"
    assert "the findings of the reviewer" in card["description"] and "did not approve" in card["description"]
    assert rig.pushed == [] and w.head != before
    assert len(fix_state.record_of(w.job, "app")) == 1
    assert actions.stopped(w.job) == [], "no Retry of only the review"
    assert any("did not approve this fix" in n[2] for n in rig.notes), "the board's activity says so"


@pytest.mark.parametrize("how,text", [(res(False, complete=False, reason="part 2 of 3 failed"), "part 2 of 3 failed"),
                                      (RuntimeError("boom"), "the review failed: boom")])
def test_error_a_review_that_failed_or_was_incomplete_is_committed_but_always_asks_with_the_reason(rig, how, text):
    w = rig.w
    before = w.head
    key, errors = rig.fix([good], [how])
    assert errors == [] and rig.card(key)["status"] == "done"
    assert any(text in e["text"] for e in w.record_at_amend), "the reason is on record before the amend"
    [card] = rig.push_cards()
    assert card["always_ask"] is True and card["status"] == "waiting" and text in card["description"]
    assert rig.pushed == [] and w.head != before and actions.stopped(w.job) == []


# ---- J1: through the real check(), which writes its copy of runner.json back --------------------------

def message_fix_block(message="the new subject"):
    return "triage\n```factory\n" + json.dumps({"fixes": [{"repo": "app", "message": message, "summary": "reword"}]}) + "\n```"


def test_happy_the_record_survives_a_check_that_writes_runner_json_back(rig):
    """The fix runs in the first run_actions of check(); the triage then proposes a message-only fix that the
    second run_actions runs; runner.json is written back in between."""
    w = rig.w
    rig.set_up([good], [res(False, report="A's findings: P1 not met")])
    rig.propose("change it")
    rig.triage = message_fix_block()
    rig.check()
    assert (w.job / "runner.json").is_file() and "unapproved" not in (w.job / "runner.json").read_text()
    assert (w.job / "fixes" / ".unapproved.json").is_file()
    fix_card, reword_card = rig.push_cards()[0], rig.reword_card()
    assert fix_card is not reword_card and "new commit message" not in fix_card["description"]
    assert fix_card["always_ask"] is True and "A's findings" in fix_card["description"]
    assert reword_card["always_ask"] is True and "A's findings" in reword_card["description"]
    assert rig.pushed == [], "nothing went out by policy"
    assert len(fix_state.record_of(w.job, "app")) == 1, "the message-only fix did not change the record"


def test_edge_the_record_is_still_found_when_the_process_stops_between_the_amend_and_the_proposal(rig):
    w = rig.w
    before = w.head
    real = actions.propose

    def dying(cfg, job, key, kind, *a, **kw):
        if kind == "push":
            raise Killed()
        return real(cfg, job, key, kind, *a, **kw)
    rig.set_up([good], [res(False, report="A's findings")])
    rig.propose()
    with pytest.MonkeyPatch.context() as m:
        m.setattr(actions, "propose", dying)
        with pytest.raises(Killed):
            rig.rn.run_actions(w.cfg, w.job)
    assert w.head != before and not fix_state.marked(w.job, "app")
    assert [e["text"] for e in fix_state.record_of(w.job, "app")][0].count("A's findings") == 1
    key, errors = rig.message_fix()
    assert errors == [] and rig.reword_card()["always_ask"] is True
    assert "A's findings" in rig.reword_card()["description"] and rig.pushed == []


# ---- J2: the record accumulates and clears only as the owner asked ------------------------------------

def stop_before_the_amend(rig, kind):
    if kind == "checks":
        key, errors = rig.fix([bad, bad, bad], [], instructions="again")
        assert errors and rig.card(key)["status"] == "stopped"
    elif kind == "edit":
        rig.killed([die_in_edit], [], instructions="again")
    else:
        rig.killed([more("b.txt")], die_in_review, instructions="again")   # (A already wrote good.txt)


@pytest.mark.parametrize("kind", ["checks", "edit", "review"])
def test_happy_a_later_fix_that_stops_before_its_amend_leaves_the_record_of_the_earlier_one(rig, kind):
    w = rig.w
    rig.unapproved_fix("A's findings")
    after_a = w.head
    stop_before_the_amend(rig, kind)
    assert w.head == after_a, "nothing of B is committed"
    assert [("A's findings" in e["text"]) for e in fix_state.record_of(w.job, "app")] == [True]
    key, errors = rig.message_fix()
    assert errors == [] and rig.reword_card()["always_ask"] is True
    assert "A's findings" in rig.reword_card()["description"] and rig.pushed == []
    assert len(fix_state.record_of(w.job, "app")) == 1


def test_happy_after_the_branch_was_rebased_a_message_only_fix_still_asks_with_the_findings(rig):
    w = rig.w
    rig.unapproved_fix("A's findings")
    after_a, tree_a = w.head, tree(w.wt)
    rig.rebase()
    assert w.head != after_a and tree(w.wt) != tree_a, "a new commit id and a new tree"
    key, errors = rig.message_fix()
    assert errors == [] and rig.card(key)["status"] == "done"
    card = rig.reword_card()
    assert card["always_ask"] is True and "A's findings" in card["description"] and rig.pushed == []


def test_happy_two_unapproved_fixes_leave_both_sets_of_findings_on_a_later_message_only_card(rig):
    w = rig.w
    rig.unapproved_fix("first findings")
    rig.unapproved_fix("second findings", edit=more("two.txt"))
    first, second = fix_state.record_of(w.job, "app")
    assert "first findings" in first["text"] and "second findings" in second["text"]
    rig.message_fix()
    description = rig.reword_card()["description"]
    assert "first findings" in description and "second findings" in description
    assert description.index("first findings") < description.index("second findings")
    assert rig.pushed == [] and len(fix_state.record_of(w.job, "app")) == 2


def test_happy_after_an_approved_fix_a_message_only_fix_is_pushed_by_policy_again(rig):
    w = rig.w
    rig.unapproved_fix("A's findings")
    key, errors = rig.fix([more("two.txt")], [res(True)], instructions="more")
    assert errors == [] and fix_state.record_of(w.job, "app") == []
    assert rig.pushed == ["app"], "the approved fix went out by policy"
    rig.message_fix()
    assert "always_ask" not in rig.reword_card() and rig.pushed == ["app", "app"]


# ---- K: interruptions, the mark and Retry --------------------------------------------------------------

@pytest.mark.parametrize("point", ["edit", "review"])
def test_happy_an_interrupted_fix_leaves_head_as_before_and_retry_runs_the_whole_fix_again(rig, point):
    w = rig.w
    before, before_tree = w.head, tree(w.wt)
    if point == "edit":
        rig.killed([die_in_edit], [])
    else:
        rig.killed([good], die_in_review)
    assert w.head == before and rig.pushed == [] and rig.push_cards() == []
    assert fix_state.marked(w.job, "app") and git(w.wt, "status", "--porcelain"), "the leftover and the mark"
    builders = len(w.prompts)
    key, errors = rig.fix([good], [res(True)])          # Retry: the whole fix again
    assert errors == [] and len(w.prompts) == builders + 1, "the builder ran again"
    assert w.order.index("review") < w.order.index("amend"), "reviewed before it was committed"
    assert not fix_state.marked(w.job, "app") and rig.pushed == ["app"]
    assert git(w.wt, "status", "--porcelain") == "" and w.head != before


@pytest.mark.parametrize("point", ["edit", "review"])
def test_happy_a_message_only_fix_after_an_interruption_discards_the_leftover_and_commits_nothing_unreviewed(rig, point):
    w = rig.w
    before, before_tree = w.head, tree(w.wt)
    if point == "edit":
        rig.killed([die_in_edit], [])
    else:
        rig.killed([good], die_in_review)
    key, errors = rig.message_fix()
    assert errors == [] and rig.card(key)["status"] == "done"
    assert tree(w.wt) == before_tree and not (w.wt / "good.txt").exists(), "only the message changed"
    assert git(w.wt, "status", "--porcelain") == "" and not fix_state.marked(w.job, "app")
    assert "always_ask" not in rig.reword_card(), "no record was written by the interrupted fix"
    assert fix_state.record_of(w.job, "app") == []


def test_happy_the_mark_is_removed_at_the_end_and_stays_removed_after_check_writes_runner_json_back(rig):
    w = rig.w
    seen = []

    def edit(wt):
        seen.append(fix_state.marked(w.job, "app"))
        good(wt)
    rig.set_up([edit], [res(True)])
    rig.propose()
    rig.check()                                           # the triage then writes its copy of runner.json
    assert seen == [True] and (w.job / "runner.json").is_file()
    assert not fix_state.marked(w.job, "app")
    assert "editing" not in (w.job / "runner.json").read_text()
    rig.rn.write_json(w.job / "runner.json", json.loads((w.job / "runner.json").read_text()))
    assert not fix_state.marked(w.job, "app")


def test_error_uncommitted_changes_without_the_mark_are_refused_and_left_alone_also_after_check(rig):
    w = rig.w
    (w.wt / "mine.txt").write_text("my own work\n")
    rig.set_up([good], [res(True)])
    key = rig.propose()
    rig.check()                                           # check() writes runner.json back
    assert (w.job / "runner.json").is_file()
    card = rig.card(key)
    assert card["status"] == "stopped" and "uncommitted changes" in card["error"]
    assert (w.wt / "mine.txt").read_text() == "my own work\n" and w.prompts == []
    assert not fix_state.marked(w.job, "app")
    again, errors = rig.fix([good], [res(True)])
    assert errors and "uncommitted changes" in errors[0] and (w.wt / "mine.txt").exists()


# ---- K2: an edit that fails in any round -----------------------------------------------------------------

ROUND_ONE = res(False, wanted={"app": "fix more"}, report="the last findings")
CASES = [("checks fail in round 1", [bad, bad, bad], [], "checks still fail", False),
         ("checks fail in round 2", [good, bad, bad, bad], [ROUND_ONE], "checks still fail", True),
         ("builder changes nothing in round 1", [nothing], [], "the builder changed nothing", False),
         ("builder changes nothing in round 2", [good, nothing], [ROUND_ONE], "changed nothing compared with the last round", True),
         ("round 2 identical to round 1", [good, good], [ROUND_ONE], "changed nothing compared with the last round", True),
         ("unexpected exception in round 2", [good, boom], [ROUND_ONE], "the agent died", False)]


@pytest.mark.parametrize("had_record", [False, True])
@pytest.mark.parametrize("name,edits,reviews,why,with_findings", CASES, ids=[c[0] for c in CASES])
def test_error_an_edit_that_fails_in_any_round_leaves_the_branch_as_before_and_the_record_alone(
        rig, name, edits, reviews, why, with_findings, had_record):
    w = rig.w
    if had_record:
        fix_state.record_add(w.job, "app", "an older fix was not approved")
    before = w.head
    key, errors = rig.fix(edits, reviews)
    [error] = errors
    assert why in error, "the real error"
    assert ("The last review (round 1) found" in error and "the last findings" in error) is with_findings
    w.untouched(before)
    assert "amend" not in w.order and rig.pushed == [] and rig.push_cards() == []
    assert [e["text"] for e in fix_state.record_of(w.job, "app")] == (["an older fix was not approved"] if had_record else [])
    card = rig.card(key)
    assert card["status"] == "stopped" and card["kind"] in actions.RETRYABLE
    assert [(s["key"], s["retryable"]) for s in actions.stopped(w.job)] == [(key, True)], "Retry is offered"


def test_error_a_rebase_conflict_leaves_the_branch_as_before_and_the_record_alone(rig):
    w = rig.w
    fix_state.record_add(w.job, "app", "an older fix was not approved")
    (w.clone / "mr.txt").write_text("trunk wrote this file too\n")
    git(w.clone, "add", ".")
    git(w.clone, "commit", "-qm", "conflicts with the merge request")
    git(w.clone, "push", "-q", "origin", "trunk")
    before = w.head
    key, errors = rig.fix([good], [res(True)])
    assert "does not rebase cleanly" in errors[0]
    w.untouched(before)
    assert [e["text"] for e in fix_state.record_of(w.job, "app")] == ["an older fix was not approved"]
    assert rig.card(key)["status"] == "stopped" and w.prompts == [] and rig.pushed == []


def test_happy_retry_after_a_failed_second_round_runs_the_whole_fix_again(rig):
    w = rig.w
    before = w.head
    key, errors = rig.fix([good, bad, bad, bad], [ROUND_ONE])
    assert errors and w.head == before
    first_run = len(w.prompts)
    assert actions.retry(w.job, key) is True
    rig.set_up([good], [res(True)])
    assert rig.rn.run_actions(w.cfg, w.job) == []
    assert len(w.prompts) == first_run + 1 and rig.card(key)["status"] == "done"
    assert w.head != before and rig.pushed == ["app"] and not fix_state.marked(w.job, "app")
