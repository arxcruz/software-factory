"""factory clean: delete a job's downloaded CI logs."""
import pytest


def test_usage_needs_a_ticket(cli):
    assert cli.python("clean").rc == 2


def test_happy_removes_the_jobs_rca_folder(cli, sandbox):
    sandbox.make_job("T-1")
    logs = sandbox.job("T-1") / "rca" / "tenant" / "abc"
    logs.mkdir(parents=True)
    (logs / "job-output.txt").write_text("x")
    r = cli.python("clean", "T-1")
    assert r.rc == 0 and r.out.strip() == f"removed {sandbox.job('T-1') / 'rca'}"
    assert not (sandbox.job("T-1") / "rca").exists() and (sandbox.job("T-1") / "state.json").exists()


def test_happy_nothing_to_clean_is_not_an_error(cli, sandbox):
    sandbox.make_job("T-1")
    r = cli.python("clean", "T-1")
    assert r.rc == 0 and r.out.strip() == "no rca directory for T-1 (nothing to clean)"


@pytest.mark.parametrize("bad", ["../x", "a/b", "..", "x/.."])
def test_error_a_ticket_cannot_escape_the_jobs_folder(cli, sandbox, bad):
    victim = sandbox.root / "victim"
    victim.mkdir()
    r = cli.python("clean", bad)
    assert r.rc == 1 and "invalid ticket" in r.err and victim.exists()


def test_parity_with_the_script(cli, sandbox):
    for t in ("A-1", "B-1"):
        sandbox.make_job(t)
        (sandbox.job(t) / "rca").mkdir()
    a, b = cli.legacy("clean", "A-1"), cli.python("clean", "B-1")
    assert a.rc == b.rc == 0 and a.out.replace("A-1", "B-1") == b.out
