"""The unapproved-fix record at the runner and the push: message-only fixes ask while it exists; only an owner-approved
push clears it. And the review's own profile (profiles.review)."""
import json
import sys
from types import SimpleNamespace

import pytest

sys.path.insert(0, str(__import__("pathlib").Path(__file__).resolve().parents[2] / "src"))


@pytest.fixture
def run(sandbox, monkeypatch):
    from factory import actions, runner
    from factory.core import fix_state
    for k, v in sandbox.env.items():
        if k in ("JOBS_DIR", "FACTORY_DIR", "FACTORY_CONFIG", "HOME"):
            monkeypatch.setenv(k, v)
    monkeypatch.setattr(runner, "JOBS_DIR", sandbox.jobs)
    notes = []
    monkeypatch.setattr(runner, "dash", lambda *a: notes.append(a))
    sandbox.make_job("T-1")
    job = sandbox.jobs / "T-1"
    (job / "state.json").write_text(json.dumps({"repos": [{"name": "a"}, {"name": "b"}]}))
    cfg = {"policy": {"push": "auto", "auto_fix": "auto"}, "repos": []}
    return SimpleNamespace(runner=runner, actions=actions, state=fix_state, job=job, cfg=cfg, notes=notes,
                           mp=monkeypatch)


def message_fix(run, repo="a"):
    """Run the message-only fix handler; returns what it proposed: [(kind, kwargs)]."""
    proposed = []
    rn, mp = run.runner, run.mp
    mp.setattr(rn.fixer, "reword", lambda cfg, job, repo_, msg: ("f" * 40, "report"))
    mp.setattr(rn, "push_info", lambda *a: {})
    mp.setattr(rn, "handlers", lambda *a: {})
    mp.setattr(rn.actions, "propose", lambda cfg, job, key, kind, value, **kw: proposed.append((kind, kw)))
    action = {"value": repo, "message": "new text"}
    mp.setattr(rn.actions, "execute", lambda cfg, job, h: h["fix"](action) or [])
    rn.run_actions(run.cfg, run.job)
    return proposed


def test_happy_with_no_record_a_message_only_fix_works_as_before(run):
    [(kind, kw)] = message_fix(run)
    assert kind == "push" and "always_ask" not in kw


def test_happy_while_a_record_exists_every_message_only_fix_asks_with_the_kept_findings(run):
    run.state.record_add(run.job, "a", "first: the tests are missing")
    run.state.record_add(run.job, "a", "second: P2 not met")
    for _ in range(2):                              # whatever the commit is, and again
        [(kind, kw)] = message_fix(run)
        assert kw["always_ask"] is True
        assert "first: the tests are missing" in kw["description"] and "second: P2 not met" in kw["description"]
    assert len(run.state.record_of(run.job, "a")) == 2, "a message-only fix never changes the record"


def test_happy_the_record_is_per_repository(run):
    run.state.record_add(run.job, "a", "x")
    [(kind, kw)] = message_fix(run, "b")
    assert "always_ask" not in kw


def test_happy_the_files_of_the_record_and_the_mark_are_not_runner_json_so_a_stale_write_cannot_touch_them(run):
    """A write of a stale runner.json copy, as check() does after run_actions. (The real check() path is in
    test_fix_endings.py.)"""
    run.state.record_add(run.job, "a", "kept")
    memory = {"checked_at": "now"}
    (run.job / "runner.json").write_text(json.dumps(memory))
    run.runner.write_json(run.job / "runner.json", memory)
    assert [e["text"] for e in run.state.record_of(run.job, "a")] == ["kept"]
    run.state.mark(run.job, "a")
    run.state.unmark(run.job, "a")
    run.runner.write_json(run.job / "runner.json", memory)
    assert not run.state.marked(run.job, "a"), "a stale copy of runner.json cannot bring the mark back"


# ---- when the record ends --------------------------------------------------------------------------

def push(run, decision, fails=False):
    rn, a = run.runner, run.actions
    run.mp.setattr(a.fixer, "push", lambda cfg, job, repo, sha: (_ for _ in ()).throw(RuntimeError("rejected")) if fails else None)
    run.mp.setattr(a, "propose_recheck", lambda *x: None)
    run.mp.setattr(a, "release", lambda *x: None)
    with a._store(run.job) as (data, _):
        data["push:a:abc"] = {"kind": "push", "value": "a", "sha": "a" * 40, "status": "approved", "description": "",
                              **({"decision": decision} if decision else {})}
    return a.execute(run.cfg, run.job, {})


def test_happy_a_push_the_owner_approved_by_hand_clears_the_record(run):
    run.state.record_add(run.job, "a", "x")
    run.state.record_add(run.job, "b", "y")
    assert push(run, decision=7) == []
    assert run.state.record_of(run.job, "a") == [] and len(run.state.record_of(run.job, "b")) == 1


def test_happy_a_push_policy_approved_by_itself_never_clears_it(run):
    run.state.record_add(run.job, "a", "x")
    assert push(run, decision=None) == []
    assert len(run.state.record_of(run.job, "a")) == 1


def test_error_a_push_approved_by_hand_that_fails_does_not_clear_it(run):
    run.state.record_add(run.job, "a", "x")
    assert push(run, decision=7, fails=True) == ["rejected"]
    assert len(run.state.record_of(run.job, "a")) == 1


# ---- the fix handler: the review runs on fixes that edit, and its profile is checked first ---------------

@pytest.fixture
def profiles(run):
    rn = run.runner
    adapter = SimpleNamespace(capabilities={"edit_files", "read_only"}, name="agent", model=lambda env: env.get("M", ""),
                              environment=lambda *a, **k: {})
    seen = SimpleNamespace(prepared=[], loaded=[], runs=[])
    run.mp.setattr(rn, "read_dirs", lambda job: [])
    run.mp.setattr(rn, "prepare", lambda cfg, job, requested: (seen.prepared.append(requested) or "jobprof", {"M": "small"}, adapter))

    def load(cfg, chosen):
        seen.loaded.append(chosen)
        if chosen == "gone":
            raise rn.profiles.ProfileError("has no file")
        return chosen, {"M": "big"}, adapter
    run.mp.setattr(rn, "load_profile", load)
    run.mp.setattr(rn, "run_agent", lambda ad, env, prompt, cwd, log, timeout, perms="read_only", **o:
                   seen.runs.append((env, perms, o)) or {"text": "t"})
    seen.cfg = lambda review=None: {"profiles": {"default": "jobprof", "allowed": ["jobprof", "strong", "gone"],
                                                 **({"review": review} if review else {})}}
    return seen


def test_happy_without_profiles_review_the_jobs_profile_reviews_and_the_activity_names_it(run, profiles):
    ctx = run.runner.Context(profiles.cfg(), run.job, None)
    assert ctx.review_who() == "jobprof, small" and profiles.loaded == []
    ctx.reviewer("prompt")
    env, perms, _ = profiles.runs[0]
    assert env == {"M": "small"} and perms == "read_only"


def test_happy_profiles_review_is_used_for_the_review_only_and_named_from_the_profile_that_ran(run, profiles):
    ctx = run.runner.Context(profiles.cfg("strong"), run.job, None)
    assert ctx.review_who() == "strong, big" and profiles.loaded == ["strong"]
    ctx.reviewer("prompt")
    env, perms, _ = profiles.runs[0]
    assert env == {"M": "big"} and perms == "read_only"
    assert profiles.loaded == ["strong"], "the profile is looked up once and the same object runs and names itself"


def test_error_an_unusable_review_profile_stops_a_fix_before_the_builder_and_never_falls_back(run, profiles):
    with pytest.raises(run.runner.RunnerError, match="profile 'gone': has no file"):
        run.runner.fix_review_for(profiles.cfg("gone"), run.job, None, "a", "change it")
    assert profiles.runs == []


def test_happy_a_fix_without_instructions_has_no_review_and_checks_no_profile(run, profiles):
    assert run.runner.fix_review_for(profiles.cfg("gone"), run.job, None, "a", "  ") is None
    assert profiles.loaded == []


def test_error_an_unusable_review_profile_stops_a_build_before_a_builder_runs(run, profiles):
    from factory import builder
    ctx = run.runner.Context(profiles.cfg("gone"), run.job, None)
    ran = []
    run.mp.setattr(builder, "scoped", lambda cfg, job: ["a"])
    run.mp.setattr(builder, "prepare_worktree", lambda *a: ran.append("worktree") or (None, "main", True))
    (run.job / "spec.md").write_text("# spec\n")
    with pytest.raises(run.runner.RunnerError, match="profile 'gone'"):
        builder.build(profiles.cfg("gone"), run.job, ctx, {}, lambda: None)
    assert ran == []


# ---- the setting and the prompt file -----------------------------------------------------------------

def test_happy_profiles_review_is_validated_like_the_spec_reviewers():
    from factory.core import project_config as pc
    problems = []
    out = pc._profiles(problems, {"profiles": {"default": "work", "allowed": ["work", "strong"], "review": "strong",
                                               "spec_review": "work"}})
    assert out["review"] == "strong" and out["spec_review"] == "work" and not problems
    problems = []
    assert "review" not in pc._profiles(problems, {"profiles": {"default": "work", "review": " "}}) and not problems
    problems = []
    pc._profiles(problems, {"profiles": {"default": "work", "allowed": ["work"], "review": "elsewhere"}})
    assert len(problems) == 1 and "profiles.review" in problems[0] and "not in profiles.allowed" in problems[0]
    problems = []
    pc._profiles(problems, {"profiles": {"default": "work", "review": 5}})
    assert "profiles.review" in problems[0]


def test_happy_the_review_prompt_file_asks_the_four_questions_and_shows_the_new_verdict():
    from pathlib import Path
    text = (Path(__file__).resolve().parents[2] / "agents" / "review" / "prompt.md").read_text()
    for phrase in ("same stored state in a different order", "fails halfway", "another job or another pull request",
                   "the screen say what really happened", '"acceptance"', '"tests"'):
        assert phrase in text


# ---- M: a chat-made merge request is not reviewed when it is created ------------------------------------

def test_happy_the_card_of_a_chat_made_merge_request_says_it_was_not_reviewed(run):
    from factory import newmr
    rn, proposed = run.runner, []
    run.mp.setattr(rn.newmr, "build", lambda cfg, job, action, builder_, progress: ("c" * 40, "A title", "report"))
    run.mp.setattr(rn, "Context", lambda cfg, job, requested: SimpleNamespace(builder=None, progress=lambda s: None))
    run.mp.setattr(rn.actions, "propose", lambda cfg, job, key, kind, value, **kw: proposed.append((kind, kw)))
    run.mp.setattr(rn.fixer, "card_warning", lambda *a: "")
    rn.handlers(run.cfg, run.job, None)["newmr"]({"value": "a~extra"})
    [(kind, kw)] = proposed
    assert "not reviewed by the AI review" in kw["description"] and newmr.NOT_REVIEWED in kw["description"]
