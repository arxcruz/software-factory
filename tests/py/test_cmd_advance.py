"""factory advance: move a job to another phase."""


def test_usage_needs_ticket_and_phase(cli):
    assert cli.python("advance").rc == 2
    assert cli.python("advance", "T-1").rc == 2


def test_happy_changes_the_phase_and_records_history(cli, sandbox):
    sandbox.make_job("T-1", "fetch")
    assert cli.python("advance", "T-1", "build", "spec approved").rc == 0
    st = sandbox.state("T-1")
    assert st["phase"] == "build" and st["updated"] != "2026-01-01T00:00:00Z"
    last = st["history"][-1]
    assert (last["from"], last["to"], last["note"]) == ("fetch", "build", "spec approved")


def test_happy_the_note_is_optional(cli, sandbox):
    sandbox.make_job("T-1")
    cli.python("advance", "T-1", "build")
    assert sandbox.state("T-1")["history"][-1]["note"] == ""


def test_happy_other_state_is_kept(cli, sandbox):
    sandbox.make_job("T-1", summary="s", repos=[{"name": "r", "status": "scoped"}])
    cli.python("advance", "T-1", "build")
    st = sandbox.state("T-1")
    assert st["summary"] == "s" and st["repos"] == [{"name": "r", "status": "scoped"}]


def test_error_no_such_job(cli):
    r = cli.python("advance", "NOPE-1", "build")
    assert r.rc == 1 and r.err.strip() == "no such job: NOPE-1"


def test_parity_with_the_script(cli, sandbox):
    sandbox.make_job("A-1", "fetch")
    sandbox.make_job("B-1", "fetch")
    assert cli.legacy("advance", "A-1", "done", "n").rc == 0
    assert cli.python("advance", "B-1", "done", "n").rc == 0
    a, b = sandbox.state("A-1"), sandbox.state("B-1")
    for st in (a, b):
        st["ticket"] = "X"
        st["updated"] = "X"
        st["history"][-1]["ts"] = "X"
    assert a == b
