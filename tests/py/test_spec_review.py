"""The spec reviewer (policy.spec_review = auto): it approves a new spec for the owner or sends it back."""
import json
import sys

import pytest

sys.path.insert(0, str(__import__("pathlib").Path(__file__).resolve().parents[2] / "src"))


@pytest.fixture
def run(sandbox, monkeypatch):
    from factory import runner
    from factory.core import decisions as board
    for k, v in sandbox.env.items():
        if k in ("JOBS_DIR", "FACTORY_DIR", "FACTORY_CONFIG", "HOME"):
            monkeypatch.setenv(k, v)
    job = sandbox.make_job("T-1")
    job = sandbox.jobs / "T-1"
    (job / "ticket.md").write_text("# T-1\nadd a thing\n")
    notes, specs = [], []

    def write_spec(cfg, j, requested, feedback=""):             # what the spec agent does: a spec and its approval card
        specs.append(feedback)
        (j / "spec.md").write_text(f"spec v{len(specs)}\n")
        did = board.request(j.name, "spec:approve", "spec ready")
        (j / "runner.json").write_text(json.dumps({"spec_decision": did}))
    monkeypatch.setattr(runner, "write_spec", write_spec)
    monkeypatch.setattr(runner, "dash", lambda *a: notes.append(a))
    return type("R", (), {"runner": runner, "board": board, "job": job, "notes": notes, "specs": specs, "sandbox": sandbox,
                          "cfg": lambda self, mode="auto": {"policy": {"spec_review": mode}, "repos": []}})()


def verdicts(monkeypatch, run, *items):
    queue = list(items)
    monkeypatch.setattr(run.runner, "review_spec", lambda cfg, job, req, did: queue.pop(0))


def decisions(run):
    return [d for d in run.board.all_decisions() if d["action"] == "spec:approve"]


def test_happy_off_by_default_nobody_reviews(run, monkeypatch):
    verdicts(monkeypatch, run)       # would fail if asked
    assert run.runner.write_and_review(run.cfg("ask"), run.job, None) is False
    assert run.runner.write_and_review({"repos": []}, run.job, None) is False
    assert [d["status"] for d in decisions(run)] == ["pending", "pending"]


def test_happy_an_approval_is_recorded_as_the_reviewers_with_its_summary(run, monkeypatch):
    verdicts(monkeypatch, run, (True, [], "covers the task"))
    assert run.runner.write_and_review(run.cfg(), run.job, None) is True
    d, = decisions(run)
    assert d["status"] == "approved" and d["decided_by"] == "spec-review" and d["note"] == "approved by the spec reviewer: covers the task"
    assert any("approved the spec" in a[-1] for a in run.notes)


def test_happy_a_spec_sent_back_is_revised_with_the_findings_and_reviewed_again(run, monkeypatch):
    verdicts(monkeypatch, run, (False, ["name the repo", "add a test"], ""), (True, [], ""))
    assert run.runner.write_and_review(run.cfg(), run.job, None) is True
    first, second = decisions(run)
    assert first["status"] == "declined" and first["decided_by"] == "spec-review" and "- name the repo" in first["note"]
    assert second["status"] == "approved" and second["note"] == "approved by the spec reviewer"
    assert "- add a test" in run.specs[1] and run.specs[0] == ""
    assert not (run.sandbox.jobs / ".incidents.jsonl").exists(), "the agent's decline is not the owner's correction"


def test_happy_after_two_rounds_the_owner_decides_with_the_findings_on_the_card(run, monkeypatch):
    verdicts(monkeypatch, run, (False, ["one"], ""), (False, ["two"], ""))
    assert run.runner.write_and_review(run.cfg(), run.job, None) is False
    first, last = decisions(run)
    assert first["status"] == "declined" and last["status"] == "pending"
    assert "after 2 rounds" in last["review"] and "- two" in last["review"]
    assert len(run.specs) == 2, "one revision, not an endless loop"


def test_unhappy_a_reviewer_that_cannot_decide_leaves_the_spec_for_the_owner(run, monkeypatch):
    verdicts(monkeypatch, run, None)
    assert run.runner.write_and_review(run.cfg(), run.job, None) is False
    assert decisions(run)[0]["status"] == "pending"


def test_unhappy_questions_instead_of_a_spec_are_not_reviewed(run, monkeypatch):
    verdicts(monkeypatch, run)       # would fail if asked
    run.runner.write_spec = lambda *a, **k: None      # the spec agent asked questions: no new card
    assert run.runner.write_and_review(run.cfg(), run.job, None) is False


# ---- the reviewer agent itself -------------------------------------------------------------------

def reviewer(run, monkeypatch, text=None, error=None):
    runner = run.runner
    plain = type("Plain", (), {"model": lambda self, env: ""})()      # the adapter prepare() would return
    monkeypatch.setattr(runner, "prepare", lambda cfg, j, r: ("claude", {}, plain))
    monkeypatch.setattr(runner.pack, "prompt", lambda name, cfg=None: f"prompt of {name}")
    seen = {}

    def fake(adapter, env, prompt, cwd, log, timeout, permissions="read_only", **options):
        seen.update(prompt=prompt, permissions=permissions, log=str(log))
        if error:
            raise runner.RunnerError(error)
        return {"text": text}
    monkeypatch.setattr(runner, "run_agent", fake)
    did = run.board.request("T-1", "spec:approve", "spec ready")
    (run.job / "spec.md").write_text("the spec text\n")
    return seen, did


def test_happy_the_reviewer_reads_the_task_and_the_spec_read_only_and_gives_a_verdict(run, monkeypatch):
    seen, did = reviewer(run, monkeypatch, 'report\n```factory\n{"approved": false, "summary": "s", "findings": ["a", " ", "b"]}\n```')
    assert run.runner.review_spec(run.cfg(), run.job, None, did) == (False, ["a", "b"], "s")
    assert seen["permissions"] == "read_only" and seen["log"].endswith("-spec-review.jsonl")
    assert "prompt of spec-review" in seen["prompt"] and "add a thing" in seen["prompt"] and "the spec text" in seen["prompt"]


def test_happy_the_reviewer_is_told_what_was_already_asked_for(run, monkeypatch):
    monkeypatch.delenv("FACTORY_AGENT", raising=False)      # these are the owner's own decisions
    first = run.board.request("T-1", "spec:approve", "spec ready")
    run.board.decide(first, "declined", "also support forks")
    second = run.board.request("T-1", "spec:approve", "spec ready")
    run.board.decide(second, "declined", "- add a time limit", by="spec-review")
    run.sandbox.make_job("T-2")
    other = run.board.request("T-2", "spec:approve", "spec ready")
    run.board.decide(other, "declined", "another job's note")
    seen, did = reviewer(run, monkeypatch, '```factory\n{"approved": true, "summary": "s", "findings": []}\n```')
    assert run.runner.review_spec(run.cfg(), run.job, None, did)[0] is True
    asked = seen["prompt"].split("## Changes already asked for in earlier versions of this spec")[1]
    assert asked.index("### The owner\n\nalso support forks") < asked.index("### The spec reviewer\n\n- add a time limit")
    assert "another job's note" not in seen["prompt"]


def test_edge_a_first_spec_has_no_earlier_changes_section(run, monkeypatch):
    seen, did = reviewer(run, monkeypatch, '```factory\n{"approved": true, "summary": "s", "findings": []}\n```')
    run.runner.review_spec(run.cfg(), run.job, None, did)
    assert "Changes already asked for" not in seen["prompt"]


def test_happy_a_no_without_findings_uses_the_summary_as_the_reason(run, monkeypatch):
    seen, did = reviewer(run, monkeypatch, '```factory\n{"approved": false, "summary": "too vague", "findings": []}\n```')
    assert run.runner.review_spec(run.cfg(), run.job, None, did) == (False, ["too vague"], "too vague")


def test_unhappy_only_a_true_approved_approves(run, monkeypatch):
    seen, did = reviewer(run, monkeypatch, '```factory\n{"approved": "yes", "findings": []}\n```')
    assert run.runner.review_spec(run.cfg(), run.job, None, did)[0] is False


@pytest.mark.parametrize("text,error", [("no block here", None), ("```factory\nnot json\n```", None), (None, "agent timed out after 5s")])
def test_unhappy_no_verdict_or_a_failed_run_says_why_on_the_card_and_decides_nothing(run, monkeypatch, text, error):
    seen, did = reviewer(run, monkeypatch, text, error)
    assert run.runner.review_spec(run.cfg(), run.job, None, did) is None
    d = next(x for x in run.board.all_decisions() if x["id"] == did)
    assert d["status"] == "pending" and d["review"].startswith("The spec reviewer could not decide: ")
    assert (error or "no verdict block") in d["review"]


def test_happy_the_policy_accepts_ask_and_auto_only(sandbox):
    from factory.core import project_config
    assert project_config.POLICY["spec_review"] == "ask"
    problems = []
    project_config._policy(problems, {"policy": {"spec_review": "auto"}}); assert not problems
    project_config._policy(problems, {"policy": {"spec_review": "never"}}); assert problems


# ---- while the reviewer reads, the card is not the owner's ------------------------------------

def test_happy_a_spec_under_review_is_not_waiting_for_the_owner_and_cannot_be_decided_by_them(run):
    did = run.board.request("T-1", "spec:approve", "spec ready")
    assert [d["id"] for d in run.board.pending()] == [did]
    run.board.set_reviewing(did, True)
    assert run.board.pending() == [] and run.board.is_reviewing(run.board.all_decisions()[0])
    with pytest.raises(Exception, match="still reading"):
        run.board.decide(did, "approved")
    run.board.set_reviewing(did, False)
    assert [d["id"] for d in run.board.pending()] == [did]
    run.board.decide(did, "approved")                         # free again: the owner decides as before


def test_happy_the_reviewer_itself_may_decide_what_it_holds(run):
    did = run.board.request("T-1", "spec:approve", "spec ready")
    run.board.set_reviewing(did, True)
    run.board.decide(did, "approved", "fine", by="spec-review")
    d = run.board.all_decisions()[0]
    assert d["status"] == "approved" and not run.board.is_reviewing(d)


def test_unhappy_a_reviewer_that_died_does_not_lock_the_owner_out_for_ever(run, monkeypatch):
    did = run.board.request("T-1", "spec:approve", "spec ready")
    run.board.set_reviewing(did, True)
    real = run.board.time.time
    monkeypatch.setattr(run.board.time, "time", lambda: real() + run.board.REVIEW_STALE + 1)
    assert [d["id"] for d in run.board.pending()] == [did]
    run.board.decide(did, "approved")


def test_happy_the_card_is_held_only_while_the_reviewer_reads_even_when_it_fails(run, monkeypatch):
    seen = []

    def review(cfg, job, req, did):
        seen.append(run.board.is_reviewing(next(d for d in run.board.all_decisions() if d["id"] == did)))
        if len(seen) == 2:
            raise RuntimeError("boom")
        return False, ["x"], ""
    monkeypatch.setattr(run.runner, "review_spec", review)
    with pytest.raises(RuntimeError):
        run.runner.write_and_review(run.cfg(), run.job, None)
    assert seen == [True, True]
    assert all(not run.board.is_reviewing(d) for d in run.board.all_decisions()), "released after a verdict and after a crash"


def test_happy_the_board_and_the_hub_show_it_as_reviewing_not_pending(sandbox, run):
    from test_hub_page import board_module
    from factory.core import hub
    did = run.board.request("T-1", "spec:approve", "spec ready")
    run.board.set_reviewing(did, True)
    server = board_module()
    assert [d["status"] for d in server.load_decisions()] == ["reviewing"]
    assert hub._waiting(sandbox.root) == 0
    run.board.set_reviewing(did, False)
    assert [d["status"] for d in server.load_decisions()] == ["pending"] and hub._waiting(sandbox.root) == 1


# ---- a profile of its own for the reviewer (profiles.spec_review) -----------------------------------

VERDICT = '```factory\n{"approved": true, "summary": "ok", "findings": []}\n```'


@pytest.fixture
def own(run, monkeypatch, tmp_path):
    """Profile files on disk, a job started with profile 'work', and run_agent / refresh_clones recorded."""
    runner = run.runner
    folder = tmp_path / "profiles"
    folder.mkdir()
    monkeypatch.setenv("FACTORY_PROFILES_DIR", str(folder))
    home = tmp_path / "home"
    (home / ".claude").mkdir(parents=True)
    monkeypatch.setenv("HOME", str(home))

    def profile(name, text):
        (folder / f"{name}.env").write_text(text)
    profile("work", "FACTORY_MODEL=small\n")
    profile("strong", "FACTORY_MODEL=big\n")
    profile("bare", "")
    profile("oc", "FACTORY_AGENT_TYPE=opencode\nFACTORY_MODEL=prov/model\n")
    profile("oc-nomodel", "FACTORY_AGENT_TYPE=opencode\n")
    profile("weird", "FACTORY_AGENT_TYPE=nonesuch\n")
    profile("cx", "FACTORY_AGENT_TYPE=codex\n")
    (run.job / "runner.json").write_text(json.dumps({"profile": "work"}))
    calls = {"agent": [], "clones": 0}
    monkeypatch.setattr(runner.pack, "prompt", lambda name, cfg=None: "prompt")
    monkeypatch.setattr(runner, "refresh_clones", lambda cfg, job: calls.update(clones=calls["clones"] + 1) or {})

    def fake(adapter, env, prompt, cwd, log, timeout, permissions="read_only", **options):
        calls["agent"].append((adapter.name, env.get("FACTORY_MODEL")))
        return {"text": calls.get("text", VERDICT)}
    monkeypatch.setattr(runner, "run_agent", fake)
    (run.job / "spec.md").write_text("the spec text\n")
    calls["did"] = run.board.request("T-1", "spec:approve", "spec ready")
    calls["cfg"] = lambda reviewer=None, allowed=("work", "strong", "bare", "oc", "oc-nomodel", "weird", "cx", "gone"): {
        "policy": {"spec_review": "auto"}, "repos": [],
        "profiles": dict({"default": "work", "allowed": list(allowed)}, **({"spec_review": reviewer} if reviewer else {}))}
    calls["card"] = lambda: next(x for x in run.board.all_decisions() if x["id"] == calls["did"])
    return calls


def test_happy_the_reviewer_runs_with_its_own_profile_and_the_activity_names_it(run, own):
    assert run.runner.review_spec(own["cfg"]("strong"), run.job, None, own["did"])[0] is True
    assert own["agent"] == [("claude", "big")]
    assert any("spec reviewer is reading the spec (strong, big)" in a[-1] for a in run.notes)
    assert json.loads((run.job / "runner.json").read_text()) == {"profile": "work"}


def test_happy_without_the_setting_the_reviewer_uses_the_jobs_profile(run, own):
    run.runner.review_spec(own["cfg"](), run.job, None, own["did"])
    assert own["agent"] == [("claude", "small")]
    run.runner.review_spec(own["cfg"](), run.job, "strong", own["did"])       # a job started with another profile
    assert own["agent"][-1] == ("claude", "big")


def test_happy_a_job_started_with_another_profile_still_gets_the_configured_reviewer(run, own):
    run.runner.review_spec(own["cfg"]("strong"), run.job, "work", own["did"])
    assert own["agent"] == [("claude", "big")]


def test_happy_the_reviewer_may_use_another_agent_program_than_the_job(run, own):
    run.runner.review_spec(own["cfg"]("oc"), run.job, None, own["did"])
    assert own["agent"][0][0] == "opencode"


def test_happy_the_spec_agent_keeps_the_jobs_profile_before_and_after_a_review_sends_it_back(run, own, monkeypatch):
    seen = []

    def write_spec(cfg, j, req, feedback=""):
        seen.append(req)
        did = run.board.request(j.name, "spec:approve", "spec ready")
        (j / "runner.json").write_text(json.dumps({"profile": "work", "spec_decision": did}))
    monkeypatch.setattr(run.runner, "write_spec", write_spec)
    queue = [(False, ["x"], ""), (True, [], "")]
    monkeypatch.setattr(run.runner, "review_spec", lambda cfg, j, req, did: queue.pop(0))
    run.runner.write_and_review(own["cfg"]("strong"), run.job, "work")
    assert seen == ["work", "work"]


@pytest.mark.parametrize("reviewer,why", [("gone", "has no file"), ("elsewhere", "not allowed"),
                                          ("weird", "unknown agent 'nonesuch'"),
                                          ("oc-nomodel", "must set FACTORY_MODEL=provider/model")])
def test_unhappy_an_unusable_reviewer_profile_approves_nothing_and_says_why(run, own, reviewer, why):
    assert run.runner.review_spec(own["cfg"](reviewer), run.job, None, own["did"]) is None
    card = own["card"]()
    assert card["status"] == "pending" and f"profile '{reviewer}'" in card["review"] and why in card["review"]
    assert "no verdict block" not in card["review"]
    assert own["agent"] == [] and own["clones"] == 0, "nothing ran, no fallback to the job's profile"
    assert any("could not decide" in a[-1] and why in a[-1] for a in run.notes)


def test_unhappy_a_reviewer_program_that_is_missing_leaves_the_spec_with_the_owner(run, own, monkeypatch):
    def refuse(cfg, chosen):
        raise run.runner.RunnerError("codex cannot run read-only: refusing")
    monkeypatch.setattr(run.runner, "load_profile", refuse)
    assert run.runner.review_spec(own["cfg"]("strong"), run.job, None, own["did"]) is None
    assert "cannot run read-only" in own["card"]()["review"] and own["agent"] == []


def test_unhappy_a_reply_without_a_verdict_still_says_so(run, own):
    own["text"] = "nothing"
    assert run.runner.review_spec(own["cfg"]("strong"), run.job, None, own["did"]) is None
    assert "no verdict block" in own["card"]()["review"]


def test_unhappy_the_reason_holds_no_secret_of_the_profile(run, own, monkeypatch):
    def leak(cfg, chosen):
        raise ValueError("bad value sk-secret-123456")
    monkeypatch.setattr(run.runner, "load_profile", leak)
    run.runner.review_spec(own["cfg"]("strong"), run.job, None, own["did"])
    assert "profile 'strong': bad value" in own["card"]()["review"]


def test_happy_the_model_comes_from_the_adapter(run, own):
    (run.sandbox.root / "x").mkdir(exist_ok=True)
    home = __import__("pathlib").Path(__import__("os").environ["HOME"])
    (home / ".claude" / "settings.json").write_text('{"model": "from-settings"}')
    run.runner.review_spec(own["cfg"]("bare"), run.job, None, own["did"])
    assert any("(bare, from-settings)" in a[-1] for a in run.notes)
    run.runner.review_spec(own["cfg"]("cx"), run.job, None, own["did"])
    assert any("(cx, the agent default)" in a[-1] for a in run.notes)


def test_happy_the_card_says_which_profile_and_model_reviewed(run, own, monkeypatch):
    run.board.set_reviewing(own["did"], True)
    monkeypatch.setattr(run.runner, "write_spec", lambda *a, **k: None)
    monkeypatch.setattr(run.runner, "spec_decision", lambda job: {"id": own["did"], "status": "pending"})
    assert run.runner.write_and_review(own["cfg"]("strong"), run.job, None) is True
    assert own["card"]()["note"] == "approved by the spec reviewer (strong, big): ok"


# ---- how many rounds ------------------------------------------------------------------------

@pytest.mark.parametrize("policy,expect", [({}, 2), ({"spec_review_rounds": 3}, 3), ({"spec_review_rounds": "4"}, 4), ({"spec_review_rounds": 0}, 1),
                                            ({"spec_review_rounds": 99}, 5), ({"spec_review_rounds": "x"}, 2), ({"spec_review_rounds": None}, 2)])
def test_happy_the_rounds_come_from_the_policy_within_one_to_five(run, policy, expect):
    assert run.runner.spec_review_rounds({"policy": policy}) == expect


def test_happy_with_three_rounds_the_reviewer_looks_three_times_before_asking_the_owner(run, monkeypatch):
    verdicts(monkeypatch, run, (False, ["a"], ""), (False, ["b"], ""), (False, ["c"], ""))
    cfg = {"policy": {"spec_review": "auto", "spec_review_rounds": 3}, "repos": []}
    assert run.runner.write_and_review(cfg, run.job, None) is False
    states = [d["status"] for d in decisions(run)]
    assert states == ["declined", "declined", "pending"] and len(run.specs) == 3
    assert "after 3 rounds" in decisions(run)[-1]["review"]


def test_happy_with_one_round_a_no_goes_straight_to_the_owner(run, monkeypatch):
    verdicts(monkeypatch, run, (False, ["a"], ""))
    cfg = {"policy": {"spec_review": "auto", "spec_review_rounds": 1}, "repos": []}
    assert run.runner.write_and_review(cfg, run.job, None) is False
    assert [d["status"] for d in decisions(run)] == ["pending"] and len(run.specs) == 1


@pytest.mark.parametrize("value,good", [(1, True), (5, True), ("3", True), (0, False), (6, False), ("many", False), (True, False), (2.5, False), (2.0, True)])
def test_happy_only_whole_numbers_from_one_to_five_are_accepted(value, good):
    from factory.core import project_config
    problems = []
    policy = project_config._policy(problems, {"policy": {"spec_review_rounds": value}})
    assert (not problems) == good
    if good:
        assert policy["spec_review_rounds"] == int(value) and isinstance(policy["spec_review_rounds"], int)
