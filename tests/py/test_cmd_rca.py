"""factory rca: root cause of a failed build, with a ticket or from a link."""
from factory.cli import main


def test_usage_needs_a_link_or_a_ticket_and_job(cli):
    r = cli.python("rca")
    assert r.rc == 2 and "build link" in r.err
    assert cli.python("rca", "PROJ-1").rc == 2  # a ticket without --job


def test_usage_link_and_ticket_are_exclusive(cli):
    r = cli.python("rca", "PROJ-1", "--job", "j", "--url", "https://x/y")
    assert r.rc == 2 and "not both" in r.err


def test_happy_with_a_ticket_and_job(executed):
    assert main(["rca", "PROJ-1", "--job", "tempest"]) == 0
    assert executed == [("rca", "PROJ-1", {"job_name": "tempest"})]


def test_happy_with_a_build_link_and_no_ticket(executed):
    main(["rca", "--url", "https://zuul.example/t/x/build/abc", "--profile", "p"])
    assert executed == [("rca", None, {"profile": "p", "url": "https://zuul.example/t/x/build/abc"})]


def test_error_unknown_job(cli):
    new = cli.python("rca", "NOPE-1", "--job", "j")
    old = cli.legacy("rca", "NOPE-1", "--job", "j")
    assert new.rc == old.rc == 1 and new.err == old.err
