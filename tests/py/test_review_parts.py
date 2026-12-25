"""The AI review of a build: the whole change in parts, acceptance by numbered point, tests, routing per repository."""
import json
from types import SimpleNamespace

import pytest

from factory import builder, fixer

SPEC = """# spec

## Acceptance

- the first point
- the second point
"""


def verdict(**kw):
    return "report\n\n```factory\n" + json.dumps({"approved": True, "fixes": [], **kw}) + "\n```"


def diff_of(*files, size=900):
    body = "\n".join(f"diff --git a/{n} b/{n}\n+" + (n[0] * size) for n in files)
    return f"## app\n\n```diff\n{body}\n```"


@pytest.fixture
def rv(tmp_path, monkeypatch):
    """build() / review() with a scripted reviewer; worktrees and the builder's edits are recorded, not made."""
    job = tmp_path / "T-1"
    job.mkdir()
    (job / "spec.md").write_text(SPEC)
    state = SimpleNamespace(repos=["app"], diff=diff_of("a.py"), edits=[], said=[], prompts=[], prompt_file="review",
                            spec=SPEC)
    memory = {"built": {"app": "sha", "lib": "sha2"}}
    monkeypatch.setattr(builder, "scoped", lambda cfg, job: list(state.repos))
    monkeypatch.setattr(builder, "prepare_worktree", lambda *a: (None, "main", True))
    monkeypatch.setattr(builder, "diffs", lambda cfg, job: state.diff)
    monkeypatch.setattr(builder.pack, "prompt", lambda name, cfg=None: state.prompt_file)
    monkeypatch.setattr(builder.config, "config_path", lambda: tmp_path / "config.yaml")
    monkeypatch.setattr(builder.incidents, "record_for_job", lambda *a, **k: None)
    monkeypatch.setattr(builder, "edit_and_commit",
                        lambda cfg, job, repo, text, ctx, memory, save, amend, label=None: state.edits.append((repo, text)))

    def ctx_for(*answers):
        queue = list(answers)

        def reviewer(prompt):
            state.prompts.append(prompt)
            nxt = queue.pop(0)
            if isinstance(nxt, Exception):
                raise nxt
            return nxt(prompt) if callable(nxt) else nxt
        return SimpleNamespace(phase=lambda *a: None, progress=state.said.append, reviewer=reviewer)

    def build(*answers):
        return builder.build({}, job, ctx_for(*answers), memory, lambda: None)

    def review(*answers, number=1):
        return builder.review({}, job, ctx_for(*answers), number)

    state.build, state.review, state.job, state.ctx_for = build, review, job, ctx_for
    return state


def saved(rv, n=1):
    return (rv.job / "reviews" / f"review-{n}.md").read_text()


# ---- A, B, C: the whole change ---------------------------------------------------------------------

def test_happy_every_file_reaches_the_reviewer_and_a_problem_in_the_last_one_is_found(rv, monkeypatch):
    monkeypatch.setattr(builder, "REVIEW_PROMPT_BYTES", 7000)
    files = [f"{c}{i}.py" for i, c in enumerate("abcdef")]
    rv.diff = diff_of(*files, size=1500)
    rv.diff = rv.diff.replace("+ffff", "+BUG_IN_LAST_FILE ffff")

    def reader(prompt):
        bug = "BUG_IN_LAST_FILE" in prompt.split("## Diff", 1)[-1]
        return verdict(approved=not bug, fixes=[{"repo": "app", "instructions": "fix the last file"}] if bug else [])
    res = rv.review(*[reader] * 8)
    assert len(rv.prompts) > 1
    assert all(f in p.split("## Diff", 1)[0] for p in rv.prompts for f in files), "the list of files is in every part"
    assert all(f in "".join(p.split("## Diff", 1)[1] for p in rv.prompts) for f in files)
    assert all(builder.nbytes(p) <= 7000 for p in rv.prompts)
    assert not res.approved and res.complete and "fix the last file" in res.wanted["app"]


def test_error_a_part_that_fails_or_is_not_understood_means_no_approval_and_the_report_says_what_was_not_covered(rv, monkeypatch):
    monkeypatch.setattr(builder, "REVIEW_PROMPT_BYTES", 7000)
    rv.diff = diff_of(*[f"{c}.py" for c in "abcdef"], size=1500)
    res = rv.review(verdict(), RuntimeError("agent timed out"))
    assert not res.approved and not res.complete and "part 2 of" in res.reason and "agent timed out" in res.reason
    text = saved(rv)
    assert "INCOMPLETE" in text and "Not covered" in text and "part 2 of" in text and "not reviewed" in text
    res = rv.review(verdict(), "no block here", number=2)
    assert not res.approved and "did not return its verdict block" in res.reason


def test_error_no_room_left_for_the_diff_is_an_incomplete_review_that_runs_nothing(rv, monkeypatch):
    monkeypatch.setattr(builder, "REVIEW_PROMPT_BYTES", 1500)       # the contract block alone is bigger
    res = rv.review(verdict())
    assert rv.prompts == [] and not res.approved and not res.complete and "no room" in res.reason
    assert "No part of the change was sent" in saved(rv)


def test_happy_non_ascii_text_stays_under_the_limit_in_bytes_and_no_character_is_cut(rv, monkeypatch):
    limit = 6000
    monkeypatch.setattr(builder, "REVIEW_PROMPT_BYTES", limit)
    text = "日本語é" * 900
    rv.diff = f"## app\n\n```diff\ndiff --git a/big.txt b/big.txt\n+{text}\n```"
    ok = [{"id": "P1", "status": "met"}, {"id": "P2", "status": "met"}]
    res = rv.review(*[verdict(acceptance=ok)] * 10)
    assert len(rv.prompts) > 1 and res.approved
    assert all(builder.nbytes(p) <= limit for p in rv.prompts)
    assert all("\ufffd" not in p and "PARTIAL" in p.split("## Diff", 1)[1] for p in rv.prompts)
    pieces = [p.split("```diff\n", 1)[1].rsplit("\n```", 1)[0] for p in rv.prompts]
    assert "".join(pieces) == "diff --git a/big.txt b/big.txt\n+" + text


def test_edge_the_report_of_a_build_says_when_it_cuts():
    big = "x" * 100
    head, rest = builder.cut_bytes(big, 10)
    assert head == "x" * 10 and builder.nbytes(rest) == 90


# ---- D, E: acceptance in the prompt and enforced ---------------------------------------------------

def test_happy_the_points_are_numbered_in_the_prompt_and_every_prompt_has_the_contract(rv):
    rv.review(verdict(acceptance=[{"id": "P1", "status": "met", "evidence": "t"}, {"id": "P2", "status": "met"}]))
    prompt = rv.prompts[0]
    assert "- P1: the first point" in prompt and "- P2: the second point" in prompt
    assert '"acceptance"' in prompt and "refuse the approval" in prompt and "tests" in prompt
    assert prompt.index("## The factory's verdict contract") < prompt.index("## Spec")


def test_happy_met_points_let_the_approval_stand(rv):
    res = rv.review(verdict(acceptance=[{"id": "P1", "status": "met"}, {"id": "P2", "status": "met"}]))
    assert res.approved and "| P1 | met |" in saved(rv)


def test_error_not_met_refuses_the_approval_the_reviewer_gave(rv):
    res = rv.review(verdict(acceptance=[{"id": "P1", "status": "not met", "evidence": "no test"},
                                        {"id": "P2", "status": "met"}]))
    assert not res.approved and "P1: the first point" in res.wanted["app"]


@pytest.mark.parametrize("category,blocks", [("security", True), ("data-loss", True), ("", False)])
def test_error_not_proven_blocks_for_security_or_data_loss_only(rv, category, blocks):
    res = rv.review(verdict(acceptance=[{"id": "P1", "status": "not proven", "category": category},
                                        {"id": "P2", "status": "met"}]))
    assert res.approved is (not blocks)
    assert ("not proven" in saved(rv)) and (blocks or "not blocking alone" in saved(rv))


def test_error_a_point_the_reviewer_leaves_out_does_not_get_an_approval(rv):
    res = rv.review(verdict(acceptance=[{"id": "P2", "status": "met"}]))
    assert not res.approved and "P1" in res.wanted["app"]
    assert "unanswered" in saved(rv)


def test_edge_a_spec_without_an_acceptance_section_applies_no_rule_and_says_so(rv):
    (rv.job / "spec.md").write_text("# spec\n\n## Goals\n\n- x\n")
    res = rv.review(verdict())
    assert res.approved and "No acceptance points" in rv.prompts[0]
    assert "No acceptance points found in the spec" in saved(rv)
    assert any("no acceptance points found in the spec" in s for s in rv.said)


def test_happy_two_parts_are_joined_by_id(rv, monkeypatch):
    monkeypatch.setattr(builder, "REVIEW_PROMPT_BYTES", 7000)
    rv.diff = diff_of(*[f"{c}.py" for c in "abcdef"], size=1500)
    res = rv.review(verdict(acceptance=[{"id": "P1", "status": "met", "evidence": "code"},
                                        {"id": "P2", "status": "not proven"}]),
                    verdict(acceptance=[{"id": "P2", "status": "met", "evidence": "its test"}]),
                    *[verdict()] * 6)
    assert res.approved
    assert "its test" in saved(rv)


# ---- F, F1, G, H: what goes to the builder ---------------------------------------------------------

def test_happy_when_code_refuses_the_builder_gets_the_points_even_with_no_fixes(rv):
    out = rv.build(verdict(acceptance=[{"id": "P1", "status": "not met", "evidence": "x"}, {"id": "P2", "status": "met"}]),
                   verdict(acceptance=[{"id": "P1", "status": "met"}, {"id": "P2", "status": "met"}]))
    assert out == {"app": "sha"}
    [(repo, text)] = rv.edits
    assert repo == "app" and "## Acceptance points that are not met or not proven" in text and "P1: the first point" in text


def test_happy_a_requested_test_goes_to_the_builder_before_an_approval(rv):
    ok = [{"id": "P1", "status": "met"}, {"id": "P2", "status": "met"}]
    rv.build(verdict(acceptance=ok, tests=[{"repo": "app", "description": "test the edge"}]),
             verdict(acceptance=ok))
    [(repo, text)] = rv.edits
    assert "## Write this test" in text and "- test the edge" in text


def test_happy_in_a_job_of_two_repositories_a_point_goes_only_to_the_repository_it_names(rv):
    rv.repos = ["app", "lib"]
    ok = [{"id": "P2", "status": "met", "repo": "lib"}]
    out = rv.build(verdict(acceptance=[{"id": "P1", "status": "not met", "repo": "lib"}, *ok]),
                   verdict(acceptance=[{"id": "P1", "status": "met", "repo": "lib"}, *ok]))
    assert out == {"app": "sha", "lib": "sha2"}
    assert [r for r, _ in rv.edits] == ["lib"] and "P1: the first point" in rv.edits[0][1]


def test_happy_a_requested_test_goes_only_to_its_repository(rv):
    rv.repos = ["app", "lib"]
    ok = [{"id": "P1", "status": "met", "repo": "app"}, {"id": "P2", "status": "met", "repo": "app"}]
    rv.build(verdict(acceptance=ok, tests=[{"repo": "lib", "description": "lib test"}]), verdict(acceptance=ok))
    assert [r for r, _ in rv.edits] == ["lib"] and "lib test" in rv.edits[0][1]


@pytest.mark.parametrize("answer", [[{"id": "P1", "status": "not met"}],                          # no repo
                                    [{"id": "P1", "status": "not met", "repo": "elsewhere"}],        # not of this job
                                    []])                                                              # nobody answered
def test_error_points_whose_repository_cannot_be_told_are_not_passed_to_any_builder(rv, answer):
    rv.repos = ["app", "lib"]
    with pytest.raises(fixer.FixError, match="not passed to a builder"):
        rv.build(verdict(acceptance=[*answer, {"id": "P2", "status": "met", "repo": "app"}]))
    assert rv.edits == []
    text = saved(rv)
    assert "## Not passed to a builder\n" in text and "P1: the first point" in text


def test_happy_the_other_repositories_still_run_and_what_was_not_passed_is_reported(rv):
    rv.repos = ["app", "lib"]
    rv.build(verdict(acceptance=[{"id": "P1", "status": "not met", "repo": "app"}, {"id": "P2", "status": "not met"}]),
             verdict(acceptance=[{"id": "P1", "status": "met", "repo": "app"}, {"id": "P2", "status": "met", "repo": "app"}]))
    assert [r for r, _ in rv.edits] == ["app"]
    assert "## Not passed to a builder\n\n- P2: the second point" in saved(rv)


def test_error_a_failed_part_stops_the_build_without_a_builder_and_retry_reviews_again(rv):
    with pytest.raises(fixer.FixError, match="incomplete.*timed out"):
        rv.build(RuntimeError("timed out"))
    assert rv.edits == []
    ok = [{"id": "P1", "status": "met"}, {"id": "P2", "status": "met"}]
    assert rv.build(verdict(acceptance=ok)) == {"app": "sha"} and rv.edits == []


def test_happy_a_replaced_prompt_file_does_not_block_the_build_and_the_contract_is_still_sent(rv):
    rv.prompt_file = "A pack's own review prompt that knows nothing of points."
    ok = [{"id": "P1", "status": "met"}, {"id": "P2", "status": "met"}]
    assert rv.build(verdict(acceptance=ok)) == {"app": "sha"}
    prompt = rv.prompts[0]
    assert prompt.startswith("A pack's own") and "- P1: the first point" in prompt
    assert '"acceptance"' in prompt and "refuse the approval" in prompt and '"tests"' in prompt


# ---- L: the review's own profile ------------------------------------------------------------------

def test_happy_the_activity_names_the_profile_and_model_that_ran(rv):
    ctx = rv.ctx_for(verdict(acceptance=[{"id": "P1", "status": "met"}, {"id": "P2", "status": "met"}]))
    ctx.review_who = lambda: "strong, big-model"
    builder.review({}, rv.job, ctx, 1)
    assert "reviewer (strong, big-model) is reading the changes (round 1)" in rv.said
    assert "reviewer (strong, big-model)" in saved(rv)


def test_error_an_unusable_review_profile_stops_the_build_before_any_builder(rv):
    def refuse():
        raise RuntimeError("profile 'gone': has no file")
    ctx = rv.ctx_for()
    ctx.check_review = refuse
    with pytest.raises(RuntimeError, match="profile 'gone'"):
        builder.build({}, rv.job, ctx, {"built": {}}, lambda: None)
    assert rv.edits == [] and rv.said == []
