"""factory chat: hands the job to the runner ('chat')."""
from factory.cli import main


def test_usage_needs_a_ticket(cli):
    r = cli.python("chat")
    assert r.rc == 2
    assert "usage: factory chat" in r.err


def test_usage_help_names_the_profile_flag(cli):
    r = cli.python("chat", "--help")
    assert r.rc == 0 and "--profile" in r.out


def test_happy_passes_the_ticket_to_the_runner(executed):
    assert main(["chat", "PROJ-1"]) == 0
    assert executed == [("chat", "PROJ-1", {})]


def test_happy_passes_the_profile(executed):
    main(["chat", "PROJ-1", "--profile", "work"])
    assert executed == [("chat", "PROJ-1", {"profile": "work"})]


def test_error_unknown_job_fails_like_the_script(cli):
    new, old = cli.python("chat", "NOPE-1"), cli.legacy("chat", "NOPE-1")
    assert new.rc == old.rc == 1
    assert "no such job: NOPE-1" in new.err
    assert new.err == old.err
