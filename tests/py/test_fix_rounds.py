"""policy.fix_rounds: CI fixes pushed by themselves are counted per repository, and the next one waits at the limit."""
import json
import sys

import pytest

sys.path.insert(0, str(__import__("pathlib").Path(__file__).resolve().parents[2] / "src"))


@pytest.fixture
def run(sandbox, monkeypatch):
    from factory import actions, runner
    from factory.core import fix_rounds
    for k, v in sandbox.env.items():
        if k in ("JOBS_DIR", "FACTORY_DIR", "FACTORY_CONFIG", "HOME"):
            monkeypatch.setenv(k, v)
    monkeypatch.setattr(runner, "JOBS_DIR", sandbox.jobs)
    notes = []
    monkeypatch.setattr(runner, "dash", lambda *a: notes.append(a))
    jobs = {}
    for name in ("T-1", "T-2"):
        sandbox.make_job(name)
        job = sandbox.jobs / name
        (job / "state.json").write_text(json.dumps({"repos": [{"name": "a", "status": "ci-failed"},
                                                              {"name": "b", "status": "ci-failed"}]}))
        jobs[name] = job
    cfg = {"policy": {"auto_fix": "auto", "fix_rounds": 3}, "repos": []}
    return type("R", (), {"runner": runner, "actions": actions, "rounds": fix_rounds, "jobs": jobs,
                          "job": jobs["T-1"], "notes": notes, "cfg": cfg})()


def fixes(repo="a", **extra):
    return [{"repo": repo, "instructions": "fix it", "summary": "s", **extra}]


def status(job, repo="a"):
    data = json.loads((job / "actions.json").read_text())
    return next(a for a in data.values() if a["kind"] == "fix" and a["value"] == repo)


def test_happy_below_the_limit_the_ci_fix_is_automatic(run):
    for _ in range(2):
        run.rounds.bump(run.job, "a")
    run.runner.propose_fixes(run.cfg, run.job, fixes(), "s1", ci_round=True)
    assert status(run.job)["status"] == "approved" and status(run.job)["ci_round"] is True


def test_happy_at_the_limit_the_fix_waits_and_says_why(run):
    for _ in range(3):
        run.rounds.bump(run.job, "a")
    run.runner.propose_fixes(run.cfg, run.job, fixes(), "s1", ci_round=True)
    a = status(run.job)
    assert a["status"] == "waiting" and a["decision"]
    assert "3 fix rounds and CI still fails" in a["description"]
    assert any("3 fix rounds and CI still fails" in n[-1] for n in run.notes)


def test_happy_repositories_are_counted_apart(run):
    for _ in range(3):
        run.rounds.bump(run.job, "a")
    run.runner.propose_fixes(run.cfg, run.job, fixes("b"), "s1", ci_round=True)
    assert status(run.job, "b")["status"] == "approved"


def test_happy_not_a_ci_round_is_never_limited(run):
    for _ in range(5):
        run.rounds.bump(run.job, "a")
    run.runner.propose_fixes(run.cfg, run.job, fixes(), "s1")
    assert status(run.job)["status"] == "approved" and "ci_round" not in status(run.job)


def test_happy_an_owner_request_is_not_limited_and_resets(run):
    for _ in range(3):
        run.rounds.bump(run.job, "a")
        run.rounds.bump(run.job, "b")
    run.runner.propose_fixes(run.cfg, run.job, fixes(), "s1", reset=True)
    assert status(run.job)["status"] == "approved"
    assert run.rounds.count(run.job, "a") == 0 and run.rounds.count(run.job, "b") == 3


def test_happy_another_job_reads_and_resets_its_own_count(run):
    other = run.jobs["T-2"]
    for _ in range(3):
        run.rounds.bump(other, "a")
    run.runner.propose_fixes(run.cfg, run.job, fixes(ticket="T-2"), "s1", ci_round=True)
    assert status(other)["status"] == "waiting"
    run.runner.propose_fixes(run.cfg, run.job, fixes(ticket="T-2"), "s2", reset=True)
    assert run.rounds.count(other, "a") == 0 and run.rounds.count(run.job, "a") == 0


def test_happy_counter_survives_in_its_own_file_and_resets_when_ci_passes(run):
    run.rounds.bump(run.job, "a")
    run.rounds.bump(run.job, "b")
    assert json.loads((run.job / "fix_rounds.json").read_text()) == {"a": 1, "b": 1}
    run.rounds.reset_all_but(run.job, ["a"])
    assert run.rounds.count(run.job, "a") == 1 and run.rounds.count(run.job, "b") == 0
    run.rounds.reset(run.job, "a")
    assert run.rounds.count(run.job, "a") == 0


def test_edge_a_corrupt_file_reads_as_zero(run):
    (run.job / "fix_rounds.json").write_text("{nope")
    assert run.rounds.count(run.job, "a") == 0
    assert run.rounds.bump(run.job, "a") == 1


def pushing(run, monkeypatch, ok=True):
    def push(cfg, job, repo, sha):
        if not ok:
            raise RuntimeError("rejected")
    monkeypatch.setattr(run.actions.fixer, "push", push)
    monkeypatch.setattr(run.actions, "propose_recheck", lambda *a: None)
    monkeypatch.setattr(run.actions, "release", lambda *a: None)
    run.cfg.setdefault("policy", {})["push"] = "auto"
    run.actions.propose(run.cfg, run.job, "push:a:abc", "push", "a", sha="abcdef0123456789", ci_round=True)


def test_happy_a_successful_ci_push_adds_one(run, monkeypatch):
    pushing(run, monkeypatch)
    run.cfg["policy"]["push"] = "auto"
    run.actions.execute(run.cfg, run.job, {})
    assert run.rounds.count(run.job, "a") == 1


def test_error_a_failed_push_adds_nothing(run, monkeypatch):
    pushing(run, monkeypatch, ok=False)
    run.cfg["policy"]["push"] = "auto"
    run.actions.execute(run.cfg, run.job, {})
    assert run.rounds.count(run.job, "a") == 0


def test_happy_a_hand_approved_fix_resets_and_its_push_is_not_counted(run, monkeypatch):
    run.rounds.bump(run.job, "a")
    pushes = []
    monkeypatch.setattr(run.runner.fixer, "reword", lambda cfg, job, repo, msg: ("f" * 40, "report"))
    monkeypatch.setattr(run.runner, "push_info", lambda *a: {})
    monkeypatch.setattr(run.runner, "handlers", lambda *a: {})
    monkeypatch.setattr(run.runner.actions, "propose", lambda cfg, job, key, kind, value, **kw: pushes.append((kind, kw)))
    for decided, expected in ((True, False), (False, True)):
        action = {"value": "a", "message": "new text", "ci_round": True, **({"decision": 7} if decided else {})}
        monkeypatch.setattr(run.runner.actions, "execute", lambda cfg, job, h, action=action: h["fix"](action) or [])
        run.runner.run_actions(run.cfg, run.job)
        assert pushes[-1][1]["ci_round"] is expected
    assert run.rounds.count(run.job, "a") == 0


FIX_TEXT = "report\n```factory\n" + json.dumps({"fixes": [{"repo": "a", "instructions": "fix it", "summary": "s"}]}) + "\n```"


@pytest.fixture
def world(run, monkeypatch):
    """check(), the pack agent, rca() and chat() with every agent, the poll and git stubbed."""
    from types import SimpleNamespace
    r, rn = run, run.runner
    r.pushed, r.seen, r.agent_text, r.polled = [], [], [FIX_TEXT], {}
    counter = iter(range(1, 1000))
    r.cfg["policy"]["push"] = "auto"
    r.cfg["repos"] = []
    adapter = SimpleNamespace(capabilities={"edit_files"}, context_size=lambda lines: 0)
    monkeypatch.setattr(rn.config, "load", lambda: r.cfg)
    monkeypatch.setattr(rn, "prepare", lambda *a: ("claude", {}, adapter))
    monkeypatch.setattr(rn, "read_dirs", lambda job: [])
    monkeypatch.setattr(rn, "build_prompt", lambda *a: "prompt")
    monkeypatch.setattr(rn.pack, "prompt", lambda *a, **k: "prompt")
    monkeypatch.setattr(rn, "handlers", lambda *a: {})
    monkeypatch.setattr(rn, "push_info", lambda *a: {})
    monkeypatch.setattr(rn, "reconcile", lambda *a, **k: None)
    monkeypatch.setattr(rn, "download_logs", lambda *a: None)
    monkeypatch.setattr(rn, "fire", lambda *a: None)
    monkeypatch.setattr(rn.useragents, "context", lambda *a: "")

    def agent(adapter_, env, prompt, cwd, log, *a, **k):
        log.parent.mkdir(exist_ok=True)
        log.write_text("")
        return {"text": r.agent_text[0], "session": "s"}
    monkeypatch.setattr(rn, "run_agent", agent)
    monkeypatch.setattr(rn.fixer, "apply", lambda *a, **k: (f"{next(counter):040x}", "report"))
    monkeypatch.setattr(rn.fixer, "reword", lambda *a: (f"{next(counter):040x}", "report"))
    monkeypatch.setattr(rn, "fix_review_for", lambda *a, **k: None)     # the fix is stubbed too: nothing to review
    monkeypatch.setattr(rn.fixer, "card_warning", lambda *a: "")
    monkeypatch.setattr(rn.fixer, "push", lambda cfg, job, repo, sha: r.pushed.append(repo))
    monkeypatch.setattr(r.actions, "propose_recheck", lambda *a: None)
    monkeypatch.setattr(r.actions, "release", lambda *a: None)

    real = rn.propose_fixes
    monkeypatch.setattr(rn, "propose_fixes", lambda *a, **k: (r.seen.append(k.get("ci_round")), real(*a, **k))[1])

    def poll(ticket, job, memory):
        for repo, new in r.polled.get("status", {}).items():
            state = json.loads((job / "state.json").read_text())
            for entry in state["repos"]:
                if entry["name"] == repo:
                    entry["status"] = new
            (job / "state.json").write_text(json.dumps(state))
        return "report", r.polled.get("failures", []), r.polled.get("comments", [])
    monkeypatch.setattr(rn, "poll", poll)
    return r


FAILURE = {"key": "a:1", "repo": "a", "failed_jobs": []}
COMMENT = {"repo": "a", "author": "x", "ts": "t", "body": "please fix", "id": 1}


def fix_card(job, repo="a"):
    return status(job, repo)


def pushes(job):
    return [a for a in json.loads((job / "actions.json").read_text()).values() if a["kind"] == "push"]


def test_happy_check_with_only_comments_is_not_counted_limited_or_reset(world):
    for _ in range(3):
        world.rounds.bump(world.job, "a")
    world.polled["comments"] = [COMMENT]
    world.runner.check("T-1", world.job, None)
    assert world.seen == [False]
    card = fix_card(world.job)
    assert card["status"] == "done" and "ci_round" not in card and "always_ask" not in card
    assert world.pushed == ["a"] and not any(p.get("ci_round") for p in pushes(world.job))
    assert world.rounds.count(world.job, "a") == 3


def test_happy_check_with_ci_failures_and_comments_counts_the_push(world):
    world.rounds.bump(world.job, "a")
    world.polled.update(failures=[FAILURE], comments=[COMMENT])
    world.runner.check("T-1", world.job, None)
    assert world.seen == [True]
    assert fix_card(world.job)["ci_round"] is True and pushes(world.job)[0]["ci_round"] is True
    assert world.pushed == ["a"] and world.rounds.count(world.job, "a") == 2


def test_happy_check_with_ci_failures_waits_at_the_limit(world):
    for _ in range(3):
        world.rounds.bump(world.job, "a")
    world.polled["failures"] = [FAILURE]
    world.runner.check("T-1", world.job, None)
    card = fix_card(world.job)
    assert card["status"] == "waiting" and card["always_ask"] and "3 fix rounds and CI still fails" in card["description"]
    assert world.pushed == [] and world.rounds.count(world.job, "a") == 3


def test_happy_check_resets_when_ci_no_longer_fails_and_keeps_it_while_it_does(world):
    for repo in ("a", "b"):
        world.rounds.bump(world.job, repo)
        world.rounds.bump(world.job, repo)
    world.runner.check("T-1", world.job, None)       # both still ci-failed
    assert (world.rounds.count(world.job, "a"), world.rounds.count(world.job, "b")) == (2, 2)
    world.polled["status"] = {"a": "open"}
    world.runner.check("T-1", world.job, None)
    assert (world.rounds.count(world.job, "a"), world.rounds.count(world.job, "b")) == (0, 2)


def test_happy_a_count_made_by_the_first_run_actions_survives_the_triage_write(world):
    world.actions.propose(world.cfg, world.job, "push:a:abc", "push", "a", sha="abcdef0123456789", ci_round=True)
    world.agent_text[0] = "nothing to fix"
    world.polled["failures"] = [FAILURE]
    world.runner.check("T-1", world.job, None)
    assert world.pushed == ["a"] and world.rounds.count(world.job, "a") == 1
    assert json.loads((world.job / "runner.json").read_text()).get("triaged") == ["a:1"]


def test_happy_a_reset_made_by_the_first_run_actions_survives_the_triage_write(world):
    for _ in range(2):
        world.rounds.bump(world.job, "b")
    world.runner.propose_fixes(world.cfg, world.job, fixes("b"), "s0", ci_round=True)
    data = json.loads((world.job / "actions.json").read_text())
    next(iter(data.values()))["decision"] = 7         # approved by hand
    (world.job / "actions.json").write_text(json.dumps(data))
    world.agent_text[0] = "nothing to fix"
    world.polled["failures"] = [FAILURE]
    world.runner.check("T-1", world.job, None)
    assert world.rounds.count(world.job, "b") == 0
    assert not any(p.get("ci_round") for p in pushes(world.job))


def pack_agent(world, monkeypatch, hook):
    agent = {"source": "pack", "permissions": "read_only", "output": "proposal", "profile": None, "inputs": [], "approval": "auto"}
    monkeypatch.setattr(world.runner.agentdefs, "load", lambda cfg: ({"po": agent}, []))
    world.runner.useragents.claim(world.job, "po", hook, "ev")
    world.runner.run_pack_agent(world.cfg, world.job, "po", hook, "ev", None)


def test_happy_an_on_ci_failure_agent_waits_at_the_limit(world, monkeypatch):
    for _ in range(3):
        world.rounds.bump(world.job, "a")
    pack_agent(world, monkeypatch, "on-ci-failure")
    card = fix_card(world.job)
    assert card["status"] == "waiting" and card["always_ask"] and card["ci_round"] is True
    assert "3 fix rounds and CI still fails" in card["description"] and world.pushed == []


def test_happy_an_on_ci_failure_agent_fix_is_counted(world, monkeypatch):
    pack_agent(world, monkeypatch, "on-ci-failure")
    assert world.pushed == ["a"] and world.rounds.count(world.job, "a") == 1


def test_happy_a_manual_agent_is_not_limited_and_resets(world, monkeypatch):
    for _ in range(3):
        world.rounds.bump(world.job, "a")
    pack_agent(world, monkeypatch, "manual")
    assert fix_card(world.job)["status"] == "done" and "always_ask" not in fix_card(world.job)
    assert world.pushed == ["a"] and world.rounds.count(world.job, "a") == 0


def test_happy_another_automatic_hook_neither_counts_nor_resets(world, monkeypatch):
    for _ in range(2):
        world.rounds.bump(world.job, "a")
    pack_agent(world, monkeypatch, "after-spec")
    assert world.pushed == ["a"] and "ci_round" not in fix_card(world.job)
    assert world.rounds.count(world.job, "a") == 2


def test_happy_rca_is_not_limited_and_resets(world, monkeypatch):
    zuul = [{"pipeline": "check", "buildset_url": "u", "failed_jobs": [{"job": "j1", "url": "http://x/1"}]}]
    state = json.loads((world.job / "state.json").read_text())
    state["repos"][0]["zuul"] = zuul
    (world.job / "state.json").write_text(json.dumps(state))
    monkeypatch.setattr(world.runner, "download_build", lambda job, url: (job / "rca" / "b1", ""))
    for _ in range(3):
        world.rounds.bump(world.job, "a")
    world.runner.rca("T-1", world.job, None, "j1")
    assert len(world.seen) == 1 and not world.seen[0]
    assert fix_card(world.job)["status"] == "done" and "always_ask" not in fix_card(world.job)
    assert world.pushed == ["a"] and world.rounds.count(world.job, "a") == 0


def test_happy_chat_is_not_limited_and_resets(world):
    (world.job / "chat.jsonl").write_text(json.dumps({"ts": "t", "role": "user", "text": "fix a"}) + "\n")
    for _ in range(3):
        world.rounds.bump(world.job, "a")
    world.runner.chat("T-1", world.job, None)
    assert len(world.seen) == 1 and not world.seen[0]
    assert fix_card(world.job)["status"] == "done" and "always_ask" not in fix_card(world.job)
    assert world.pushed == ["a"] and world.rounds.count(world.job, "a") == 0


def test_happy_a_message_only_ci_fix_carries_the_flag_and_its_push_is_counted(world):
    world.runner.propose_fixes(world.cfg, world.job, [{"repo": "a", "message": "new text", "summary": "s"}],
                               "s1", ci_round=True)
    world.runner.run_actions(world.cfg, world.job)
    assert pushes(world.job)[0]["ci_round"] is True
    assert world.pushed == ["a"] and world.rounds.count(world.job, "a") == 1


def test_happy_fix_rounds_helper_falls_back_to_three(run):
    helper = run.runner.fix_rounds
    assert helper({}) == 3 and helper({"policy": {"fix_rounds": 5}}) == 5
    for bad in (0, 11, "x", True, 2.5, None):
        assert helper({"policy": {"fix_rounds": bad}}) == 3


def test_happy_validation(run):
    from factory.core import project_config as pc
    assert pc.POLICY["fix_rounds"] == 3
    problems = []
    assert pc._policy(problems, {})["fix_rounds"] == 3 and not problems
    for good in (1, 10, "4"):
        problems = []
        pc._policy(problems, {"policy": {"fix_rounds": good}})
        assert not problems, good
    for bad in (0, 11, "x", True, 2.5):
        problems = []
        pc._policy(problems, {"policy": {"fix_rounds": bad}})
        assert any("policy.fix_rounds" in p for p in problems), bad


def test_happy_documented(run):
    from pathlib import Path
    root = Path(__file__).resolve().parents[2]
    assert "`fix_rounds`" in (root / "docs" / "approvals.md").read_text()
    assert "fix_rounds" in (root / "config.yaml.example").read_text()
