"""factory show: print a job's state."""
import json


def test_usage_needs_a_ticket(cli):
    assert cli.python("show", "job").rc == 2


def test_happy_prints_the_state_file_as_it_is(cli, sandbox):
    sandbox.make_job("T-1", "build", summary="x")
    r = cli.python("show", "job", "T-1")
    assert r.rc == 0
    assert r.out == (sandbox.job("T-1") / "state.json").read_text()
    assert json.loads(r.out)["summary"] == "x"


def test_error_no_such_job(cli):
    r = cli.python("show", "job", "NOPE-1")
    assert r.rc == 1 and "no such job: NOPE-1" in r.err


def test_parity_with_the_script(cli, sandbox):
    sandbox.make_job("T-1")
    assert cli.python("show", "job", "T-1").out == cli.legacy("show", "job", "T-1").out
