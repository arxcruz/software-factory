"""factory decide: the owner approves or declines a request."""
import json

import pytest


def records(sandbox):
    return [json.loads(x) for x in (sandbox.jobs / ".decisions.json").read_text().splitlines()]


@pytest.fixture
def pending(cli, sandbox):
    sandbox.make_job("T-1")
    cli.python("request", "T-1", "spec:approve", "approve the spec")
    return sandbox


def test_usage_needs_id_and_verdict(cli):
    assert cli.python("decide").rc == 2
    assert cli.python("decide", "1").rc == 2
    r = cli.python("decide", "x", "approved")
    assert r.rc == 2 and "invalid int value" in r.err
    r = cli.python("decide", "1", "maybe")
    assert r.rc == 2 and "invalid choice" in r.err


def test_happy_approving_records_verdict_and_time(cli, pending):
    assert cli.python("decide", "1", "approved").rc == 0
    d = records(pending)[0]
    assert d["status"] == "approved" and d["decided_at"].endswith("Z") and "note" not in d


def test_happy_feedback_is_kept_as_a_note(cli, pending):
    cli.python("decide", "1", "declined", "split it in two")
    d = records(pending)[0]
    assert d["status"] == "declined" and d["note"] == "split it in two"


@pytest.mark.parametrize("note", [None, "", "   "])
def test_error_a_spec_cannot_be_declined_without_a_text(cli, pending, note):
    r = cli.python("decide", "1", "declined", *([note] if note is not None else []))
    assert r.rc == 1 and "describe what should change" in r.err
    assert records(pending)[0]["status"] == "pending" and "note" not in records(pending)[0]
    assert not list(pending.jobs.glob(".incidents*")), "no incident for a refused decision"


def test_error_the_guard_also_applies_to_an_agent_standing_in(pending, monkeypatch):
    for key, value in pending.env.items():
        monkeypatch.setenv(key, value)
    from factory.core import decisions
    from factory.errors import FactoryError
    with pytest.raises(FactoryError, match="describe what should change"):
        decisions.decide(1, "declined", "  ", by="spec-review")
    assert records(pending)[0]["status"] == "pending"
    decisions.decide(1, "declined", "- name the repo", by="spec-review")
    assert records(pending)[0]["status"] == "declined"


def test_happy_other_actions_may_be_declined_without_a_note(cli, pending):
    cli.python("request", "T-1", "push", "push")
    assert cli.python("decide", "2", "declined").rc == 0
    assert records(pending)[1]["status"] == "declined"


def test_happy_only_the_named_decision_changes(cli, pending):
    cli.python("request", "T-1", "push", "push")
    cli.python("decide", "2", "approved")
    assert [d["status"] for d in records(pending)] == ["pending", "approved"]


def test_happy_a_declined_decision_becomes_an_incident(cli, pending):
    cli.python("decide", "1", "declined", "not like this")
    ledger = list(pending.jobs.glob(".incidents*"))
    assert ledger, "declining should record an incident"


def test_error_unknown_decision(cli, pending):
    r = cli.python("decide", "9", "approved")
    assert r.rc == 1 and "no such decision: 9" in r.err


def test_error_a_decision_is_decided_once(cli, pending):
    cli.python("decide", "1", "approved")
    r = cli.python("decide", "1", "declined")
    assert r.rc == 1 and "decision 1 is not pending" in r.err
    assert records(pending)[0]["status"] == "approved"


def test_error_an_agent_cannot_decide(cli, pending):
    r = cli.python("decide", "1", "approved", env={"FACTORY_AGENT": "1"})
    assert r.rc == 1 and "owner's action" in r.err
    assert records(pending)[0]["status"] == "pending"


def test_error_an_agent_cannot_decide_through_the_old_script_name_either(pending, sandbox):
    import subprocess
    from conftest import ROOT
    r = subprocess.run([str(ROOT / "bin" / "dash.sh"), "decide", "1", "approved"],
                       env=dict(sandbox.env, FACTORY_AGENT="1"), capture_output=True, text=True)
    assert r.returncode == 1 and records(pending)[0]["status"] == "pending"


def test_parity_with_the_script(cli, sandbox):
    for who in ("a", "b"):
        sandbox.make_job(who.upper() + "-1")
    cli.python("request", "A-1", "x", "d")
    cli.legacy("decide", "1", "approved", "ok")
    a = records(sandbox)[0]
    (sandbox.jobs / ".decisions.json").unlink()
    cli.python("request", "A-1", "x", "d")
    cli.python("decide", "1", "approved", "ok")
    b = records(sandbox)[0]
    for d in (a, b):
        d["raised_at"] = d["decided_at"] = "X"
    assert a == b and list(a) == list(b)
