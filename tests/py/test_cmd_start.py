"""factory start: hands the job to the runner ('start')."""
from factory.cli import main


def test_usage_needs_a_ticket(cli):
    r = cli.python("start")
    assert r.rc == 2
    assert "usage: factory start" in r.err


def test_usage_help_names_the_profile_flag(cli):
    r = cli.python("start", "--help")
    assert r.rc == 0 and "--profile" in r.out


def test_happy_passes_the_ticket_to_the_runner(executed):
    assert main(["start", "PROJ-1"]) == 0
    assert executed == [("start", "PROJ-1", {})]


def test_happy_passes_the_profile(executed):
    main(["start", "PROJ-1", "--profile", "work"])
    assert executed == [("start", "PROJ-1", {"profile": "work"})]


def test_error_unknown_job_fails_like_the_script(cli):
    new, old = cli.python("start", "NOPE-1"), cli.legacy("start", "NOPE-1")
    assert new.rc == old.rc == 1
    assert "no such job: NOPE-1" in new.err
    assert new.err == old.err
