"""factory retry: run a failed action again."""
from factory.cli import main


def test_usage_needs_ticket_and_key(cli):
    assert cli.python("retry").rc == 2
    r = cli.python("retry", "PROJ-1")
    assert r.rc == 2 and "--key" in r.err


def test_happy_passes_ticket_key_and_profile(executed):
    assert main(["retry", "PROJ-1", "--key", "comment:a", "--profile", "p"]) == 0
    assert executed == [("retry", "PROJ-1", {"profile": "p", "key": "comment:a"})]


def test_error_unknown_job(cli):
    new, old = cli.python("retry", "NOPE-1", "--key", "k"), cli.legacy("retry", "NOPE-1", "--key", "k")
    assert new.rc == old.rc == 1 and new.err == old.err
