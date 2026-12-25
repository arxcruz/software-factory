"""The activity says when the builder works on review findings, and the first build and the fixes keep their text."""
import json
from types import SimpleNamespace

import pytest

from factory import builder, fixer

STEPS = [f"builder is editing (attempt 1/{fixer.ATTEMPTS})", f"running checks (attempt 1/{fixer.ATTEMPTS})"]
ROUNDS = builder.REVIEW_ROUNDS


@pytest.fixture
def act(tmp_path, monkeypatch):
    """build() with a scripted reviewer and the real edit_and_commit; fixer.edit only reports sample steps."""
    job = tmp_path / "T-1"
    job.mkdir()
    (job / "spec.md").write_text("# spec\n")
    said = []
    memory = {"built": {"app": "sha"}}
    monkeypatch.setattr(builder, "scoped", lambda cfg, job: ["app"])
    monkeypatch.setattr(builder, "prepare_worktree", lambda *a: (None, "main", True))
    monkeypatch.setattr(builder, "diffs", lambda cfg, job: "diff")
    monkeypatch.setattr(builder.pack, "prompt", lambda name, cfg=None: "review")
    monkeypatch.setattr(builder.config, "config_path", lambda: tmp_path / "config.yaml")
    monkeypatch.setattr(builder.incidents, "record_for_job", lambda *a, **k: None)
    (job / "state.json").write_text("{}")

    def fake_edit(cfg, job, repo, worktree, instructions, run_builder, progress=lambda s: None, *a, **k):
        for step in STEPS:
            progress(step)
        return "done"
    monkeypatch.setattr(fixer, "edit", fake_edit)
    monkeypatch.setattr(fixer, "git", lambda *a, **k: "sha")

    def go(*verdicts):
        answers = iter(verdicts)
        ctx = SimpleNamespace(phase=lambda *a: None, progress=said.append, builder=None,
                              reviewer=lambda prompt: f"report\n\n```factory\n{json.dumps(next(answers))}\n```")
        return builder.build({}, job, ctx, memory, lambda: None)

    return SimpleNamespace(go=go, said=said, job=job, memory=memory)


ASK = {"approved": False, "fixes": [{"repo": "app", "instructions": "again"}]}
OK = {"approved": True, "fixes": []}


def test_happy_the_first_build_has_no_review_label(act):
    ctx = SimpleNamespace(progress=act.said.append, builder=None)
    builder.edit_and_commit({}, act.job, "app", "do it", ctx, act.memory, lambda: None, amend=False)
    assert act.said == [f"app: {s}" for s in STEPS]
    assert not any("review changes" in s for s in act.said)


def test_happy_a_review_round_is_named_before_the_builder_lines(act):
    act.go(ASK, OK)
    asked = f"the review asked for changes (round 1 of {ROUNDS}): the builder works on them (app)"
    start = act.said.index(asked)
    assert act.said[start:start + 1 + len(STEPS)] == (
        [asked] + [f"app: review changes, round 1 of {ROUNDS}: {s}" for s in STEPS])


def test_happy_a_second_round_says_round_two(act):
    act.go(ASK, ASK, OK)
    assert f"the review asked for changes (round 2 of {ROUNDS}): the builder works on them (app)" in act.said
    assert f"app: review changes, round 2 of {ROUNDS}: {STEPS[0]}" in act.said
    assert f"app: review changes, round 1 of {ROUNDS}: {STEPS[1]}" in act.said


def test_edge_a_fix_of_a_merge_request_keeps_its_text(act, tmp_path):
    seen = []
    results = iter([SimpleNamespace(approved=False, complete=True, wanted={"app": "more"}, report="r"),
                    SimpleNamespace(approved=True, complete=True, wanted={}, report="r")])
    fixer._review_rounds({}, act.job, "app", "do it", None, seen.append, tmp_path, lambda n: next(results),
                         ROUNDS)
    assert seen == ["the review asked for changes (round 1): the builder works on them"] + STEPS
    assert not any("review changes, round" in s for s in seen)
