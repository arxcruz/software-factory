"""A fix is reviewed before it is committed; what an unapproved fix leaves behind is kept in files of their own."""
import json
import subprocess
from types import SimpleNamespace

import pytest

from factory import builder, fixer
from factory.core import fix_state, verify

SPEC = "# spec\n\n## Acceptance\n\n- app writes the file\n- lib exports it\n"


def git(where, *args):
    return subprocess.run(["git", "-C", str(where), *args], check=True, capture_output=True, text=True).stdout.strip()


def res(approved=False, complete=True, wanted=None, report="the report", reason=""):
    return SimpleNamespace(approved=approved, complete=complete, wanted=wanted or {}, report=report, reason=reason)


def good(wt):
    (wt / "good.txt").write_text("good\n")


def more(name):
    def edit(wt):
        good(wt)
        (wt / name).write_text("more\n")
    return edit


def bad(wt):
    (wt / "good.txt").write_text("bad\n")


class World:
    """A job whose merge request is one commit on trunk, pushed to a local origin. The checks pass when good.txt says "good"."""
    def __init__(self, tmp, mp):
        for who in ("AUTHOR", "COMMITTER"):
            mp.setenv(f"GIT_{who}_NAME", "t")
            mp.setenv(f"GIT_{who}_EMAIL", "t@t")
        self.origin, self.clone = tmp / "origin.git", tmp / "clone"
        subprocess.run(["git", "init", "-q", "--bare", str(self.origin)], check=True)
        git(self.origin, "symbolic-ref", "HEAD", "refs/heads/trunk")
        self.clone.mkdir()
        git(self.clone, "init", "-q", "-b", "trunk")
        git(self.clone, "remote", "add", "origin", str(self.origin))
        (self.clone / "a.txt").write_text("one\n")
        git(self.clone, "add", ".")
        git(self.clone, "commit", "-qm", "first")
        git(self.clone, "push", "-q", "origin", "trunk")
        self.job = tmp / "jobs" / "T-1"
        self.job.mkdir(parents=True)
        (self.job / "spec.md").write_text(SPEC)
        (self.job / "state.json").write_text(json.dumps({"repos": [{"name": "app"}]}))
        self.wt = self.job / "worktrees" / "app"
        git(self.clone, "worktree", "add", "-q", "-b", "factory/T-1", str(self.wt))
        (self.wt / "mr.txt").write_text("the merge request\n")
        git(self.wt, "add", "-A")
        git(self.wt, "commit", "-qm", "the mr\n\nRelated-Issue: T-1")
        git(self.wt, "push", "-q", "origin", "factory/T-1")
        self.cfg = {"repos": [{"name": "app", "default_branch": "trunk", "flags": []}], "prefixes": {"branch": "factory/"}}
        self.prompts, self.steps, self.order, self.outcome = [], [], [], {}
        mp.setattr(fixer, "gate", self.gate)
        mp.setattr(verify, "unsandboxed_note", lambda repo: "")
        mp.setattr(verify, "sandboxed", lambda: False)
        mp.setattr(fixer.pack, "prompt", lambda name, cfg=None: "build it")
        mp.setattr(fixer.config, "config_path", lambda: tmp / "config.yaml")
        mp.setattr(fixer.incidents, "record_for_job", lambda *a, **k: None)
        mp.setattr(builder.pack, "prompt", lambda name, cfg=None: "review it")
        mp.setattr(builder.config, "config_path", lambda: tmp / "config.yaml")
        mp.setattr(builder.incidents, "record_for_job", lambda *a, **k: None)
        real = fixer.git

        def spy(worktree, *args, **kw):
            if args[:2] == ("commit", "--amend"):
                self.order.append("amend")
                self.record_at_amend = fix_state.record_of(self.job, "app")
            return real(worktree, *args, **kw)
        self.record_at_amend = None
        mp.setattr(fixer, "git", spy)

    def gate(self, job, repo, base=None):
        self.order.append("checks")
        file = self.wt / "good.txt"
        return file.is_file() and file.read_text() == "good\n", "report\n"

    @property
    def head(self):
        return git(self.wt, "rev-parse", "HEAD")

    def apply(self, *edits, review=None, instructions="change it", **kw):
        queue = list(edits)

        def agent(prompt, worktree):
            self.prompts.append(prompt)
            return queue.pop(0)(worktree) or "summary"
        self.outcome = {}
        return fixer.apply(self.cfg, self.job, "app", instructions, agent, self.steps.append,
                           review=review, outcome=self.outcome, **kw)

    def reviews(self, *results):
        queue = list(results)

        def review(number):
            self.order.append("review")
            nxt = queue.pop(0)
            if isinstance(nxt, Exception):
                raise nxt
            return nxt
        return review

    def untouched(self, before):
        assert self.head == before and git(self.wt, "status", "--porcelain") == ""
        assert not fix_state.marked(self.job, "app")


@pytest.fixture
def w(tmp_path, monkeypatch):
    return World(tmp_path, monkeypatch)


# ---- I: the review reads the staged change, after the checks and before the amend ------------------

def test_happy_the_review_reads_the_staged_change_of_the_whole_mr_after_the_checks_and_before_the_amend(w):
    before, seen = w.head, {}

    def review(number):
        w.order.append("review")
        seen.update(head=w.head, diff=git(w.wt, "diff", "--cached", "HEAD~1"))
        return res(True)
    sha, report = w.apply(good, review=review)
    assert seen["head"] == before, "nothing is committed while it is reviewed"
    assert "good.txt" in seen["diff"] and "mr.txt" in seen["diff"], "the merge request's own commit is in it too"
    assert w.order == ["checks", "review", "amend"] and sha == w.head != before
    assert "AI review: approved" in report and w.outcome["unapproved"] is None


def test_happy_the_review_of_a_fix_reads_the_change_against_the_parent_not_the_local_base(w):
    (w.clone / "z.txt").write_text("trunk moved on\n")
    git(w.clone, "add", ".")
    git(w.clone, "commit", "-qm", "later")           # the local trunk is ahead of the merge request's parent
    good(w.wt)
    git(w.wt, "add", "-A")
    (w.job / "state.json").write_text(json.dumps({"repos": [{"name": "app"}]}))
    prompts = []
    ctx = SimpleNamespace(progress=lambda s: None, reviewer=lambda p: prompts.append(p) or
                          '```factory\n{"approved": true, "fixes": []}\n```')
    builder.review_fix(w.cfg, w.job, ctx, 1, "app", w.wt, "change it")
    [prompt] = prompts
    assert "mr.txt" in prompt and "good.txt" in prompt and "z.txt" not in prompt and "change it" in prompt
    assert "- P1: app writes the file" in prompt and "app" in prompt.split("## Diff", 1)[1]


def test_happy_findings_go_back_to_the_builder_with_the_original_instructions(w):
    review = w.reviews(res(False, wanted={"app": "handle the empty case"}), res(True))
    w.apply(good, more("extra.txt"), review=review)
    assert "change it" in w.prompts[1] and "handle the empty case" in w.prompts[1]
    assert (w.wt / "extra.txt").is_file() and git(w.wt, "show", "--stat", "HEAD").count("extra.txt") == 1
    assert w.order.count("amend") == 1 and w.outcome["unapproved"] is None


def test_edge_rounds_are_limited_like_a_build(w):
    wanted = res(False, wanted={"app": "again"})
    review = w.reviews(wanted, wanted, wanted)
    w.apply(good, more("r1.txt"), more("r2.txt"), review=review)
    assert w.order.count("review") == fixer.REVIEW_ROUNDS + 1 and len(w.prompts) == fixer.REVIEW_ROUNDS + 1
    assert "did not approve after 3 round" in w.outcome["unapproved"]


# ---- J: endings -------------------------------------------------------------------------------------

def test_happy_an_approved_fix_clears_the_record_after_the_amend(w):
    fix_state.record_add(w.job, "app", "an older fix was not approved")
    w.apply(good, review=w.reviews(res(True)))
    assert fix_state.record_of(w.job, "app") == [] and w.outcome["unapproved"] is None


def test_happy_a_fix_not_approved_after_the_rounds_is_recorded_before_the_amend_then_committed(w):
    before = w.head
    wanted = res(False, wanted={"app": "still wrong"}, report="the findings")
    w.apply(good, more("r1.txt"), more("r2.txt"), review=w.reviews(wanted, wanted, wanted))
    [entry] = w.record_at_amend
    assert "the findings" in entry["text"], "the record exists when the amend runs"
    assert w.head != before and fix_state.record_of(w.job, "app")[0]["text"] == entry["text"]
    assert w.outcome["unapproved"] == entry["text"]


@pytest.mark.parametrize("how,text", [(res(False, complete=False, reason="part 2 of 3 failed"), "part 2 of 3 failed"),
                                      (RuntimeError("boom"), "the review failed: boom")])
def test_error_a_review_that_failed_or_was_incomplete_commits_with_the_reason_on_record(w, how, text):
    before = w.head
    w.apply(good, review=w.reviews(how))
    assert w.head != before and text in fix_state.record_of(w.job, "app")[0]["text"]
    assert text in w.outcome["unapproved"]


def test_happy_the_record_keeps_every_unapproved_fix_in_order(w):
    w.apply(good, review=w.reviews(res(False, report="first findings")))
    w.apply(more("two.txt"), review=w.reviews(res(False, report="second findings")))
    first, second = fix_state.record_of(w.job, "app")
    assert "first findings" in first["text"] and "second findings" in second["text"] and (first["n"], second["n"]) == (1, 2)


def test_happy_the_record_is_in_a_file_of_its_own_and_per_repository(w):
    fix_state.record_add(w.job, "app", "x")
    assert (w.job / "fixes" / ".unapproved.json").is_file() and not (w.job / "runner.json").exists()
    assert fix_state.record_of(w.job, "lib") == []
    fix_state.record_clear(w.job, "lib")
    assert len(fix_state.record_of(w.job, "app")) == 1


# ---- K, K1, K2: interruptions and failed edits ----------------------------------------------------

def test_happy_the_mark_is_there_while_the_fix_edits_and_gone_after_it(w):
    seen = []

    def edit(wt):
        seen.append(fix_state.marked(w.job, "app"))
        good(wt)
    w.apply(edit, review=w.reviews(res(True)))
    assert seen == [True] and not fix_state.marked(w.job, "app")
    assert (w.job / "fixes" / ".editing.json").is_file() and not (w.job / "runner.json").exists()


def test_happy_the_next_fix_that_finds_the_mark_resets_the_leftover_and_runs_normally(w):
    before = w.head
    fix_state.mark(w.job, "app")                       # a fix that was killed while it edited
    (w.wt / "leftover.txt").write_text("half done\n")
    git(w.wt, "add", "-A")
    (w.wt / "a.txt").write_text("changed\n")
    w.apply(good, review=w.reviews(res(True)))
    assert not (w.wt / "leftover.txt").exists() and (w.wt / "a.txt").read_text() == "one\n"
    assert w.head != before and not fix_state.marked(w.job, "app")


def test_happy_a_message_only_fix_that_finds_the_mark_resets_it_too(w):
    fix_state.mark(w.job, "app")
    (w.wt / "leftover.txt").write_text("half done\n")
    fixer.reword(w.cfg, w.job, "app", "a new message")
    assert not (w.wt / "leftover.txt").exists() and not fix_state.marked(w.job, "app")
    assert git(w.wt, "log", "-1", "--format=%s") == "a new message"


def test_error_uncommitted_changes_without_the_mark_are_refused_and_left_alone(w):
    (w.wt / "mine.txt").write_text("my own work\n")
    with pytest.raises(fixer.FixError, match="uncommitted changes"):
        w.apply(good, review=w.reviews(res(True)))
    assert (w.wt / "mine.txt").read_text() == "my own work\n"
    assert w.prompts == []


@pytest.mark.parametrize("edits,why", [([bad, bad, bad], "checks still fail"),
                                       ([lambda wt: None], "changed nothing compared with the last round")])
def test_error_an_edit_that_fails_in_a_later_round_leaves_the_branch_as_before_and_the_record_alone(w, edits, why):
    fix_state.record_add(w.job, "app", "an older fix was not approved")
    before = w.head
    review = w.reviews(res(False, wanted={"app": "fix more"}))
    with pytest.raises(fixer.FixError, match=why):
        w.apply(good, *edits, review=review)
    w.untouched(before)
    assert [e["text"] for e in fix_state.record_of(w.job, "app")] == ["an older fix was not approved"]
    assert "amend" not in w.order


def test_error_an_edit_that_fails_in_the_first_round_does_not_write_the_record(w):
    before = w.head
    with pytest.raises(fixer.FixError, match="checks still fail"):
        w.apply(bad, bad, bad, review=w.reviews())
    w.untouched(before)
    assert fix_state.record_of(w.job, "app") == [] and w.order.count("review") == 0


def test_error_an_unexpected_exception_in_a_review_round_undoes_the_staged_edit(w):
    before = w.head

    def builder_that_breaks(wt):
        raise RuntimeError("the agent died")
    with pytest.raises(RuntimeError, match="the agent died"):
        w.apply(good, builder_that_breaks, review=w.reviews(res(False, wanted={"app": "again"})))
    w.untouched(before)


def test_happy_without_a_review_a_fix_works_as_before_and_leaves_no_record(w):
    before = w.head
    w.apply(good)
    assert w.head != before and fix_state.record_of(w.job, "app") == []


# ---- O: what a fix review judges --------------------------------------------------------------------

@pytest.fixture
def scope(w, monkeypatch):
    monkeypatch.setattr(builder, "numstat", lambda wt, *a: [f"{wt.name}.py (+1 -0)"])
    (w.job / "state.json").write_text(json.dumps({"repos": [{"name": "app"}, {"name": "lib"}, {"name": "tests"}]}))
    w.cfg["repos"] += [{"name": "lib", "default_branch": "trunk", "flags": []},
                       {"name": "tests", "default_branch": "trunk", "flags": ["never-merge"]}]
    return w


def test_happy_a_point_naming_another_repository_is_out_of_scope_and_its_files_are_read_only_context(scope):
    spec, points, skipped, context = builder.fix_scope(scope.cfg, scope.job, "app", "change it")
    assert [p for p, _ in points] == ["P1"] and [s[0] for s in skipped] == ["P2"]
    assert "lib exports it" in skipped[0][1] and spec == SPEC
    text = "\n\n".join(context)
    assert "change it" in text and "lib.py (+1 -0)" in text and "do not judge" in text


def test_happy_on_a_never_merge_repository_the_jobs_points_are_not_judged(scope):
    _, points, skipped, context = builder.fix_scope(scope.cfg, scope.job, "tests", "write the test")
    assert points == [] and len(skipped) == 2 and "write the test" in "\n".join(context)


def test_happy_a_chat_made_merge_request_is_judged_by_its_own_instructions_not_the_jobs_spec(scope):
    (scope.job / "actions.json").write_text(json.dumps({"newmr:app~extra:1": {
        "kind": "newmr", "value": "app~extra", "status": "done", "instructions": "add the extra thing"}}))
    spec, points, skipped, context = builder.fix_scope(scope.cfg, scope.job, "app~extra", "tweak it")
    assert spec is None and points == [] and skipped == []
    text = "\n".join(context)
    assert "tweak it" in text and "add the extra thing" in text and "lib exports it" not in text


def test_edge_a_job_without_a_spec_has_no_points_and_still_has_the_instructions(scope):
    (scope.job / "spec.md").unlink()
    spec, points, skipped, context = builder.fix_scope(scope.cfg, scope.job, "app", "change it")
    assert spec is None and points == [] and skipped == [] and "change it" in context[0]


def test_happy_the_out_of_scope_points_are_in_the_prompt_as_do_not_judge_and_in_the_report(scope):
    good(scope.wt)
    git(scope.wt, "add", "-A")
    prompts = []
    ctx = SimpleNamespace(progress=lambda s: None, reviewer=lambda p: prompts.append(p) or
                          '```factory\n{"approved": true, "fixes": [], "acceptance": [{"id": "P1", "status": "met"}]}\n```')
    result = builder.review_fix(scope.cfg, scope.job, ctx, 1, "app", scope.wt, "change it")
    assert result.approved, "the point of the other repository does not block"
    assert "do not judge" in prompts[0] and "- P2: lib exports it" in prompts[0]
    report = (scope.job / "reviews" / "review-1.md").read_text()
    assert "Out of scope for this fix" in report and "P2: lib exports it" in report
