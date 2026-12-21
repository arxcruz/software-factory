"""factory interview: hands a new-issue draft to the runner ('interview')."""
from factory.cli import main

DRAFT = ".draft-20260101T000000000Z"


def test_usage_needs_a_draft(cli):
    r = cli.python("interview")
    assert r.rc == 2
    assert "usage: factory interview" in r.err


def test_usage_help_names_the_profile_flag(cli):
    r = cli.python("interview", "--help")
    assert r.rc == 0 and "--profile" in r.out


def test_happy_passes_the_draft_to_the_runner(executed):
    assert main(["interview", DRAFT]) == 0
    assert executed == [("interview", DRAFT, {})]


def test_happy_passes_the_profile(executed):
    main(["interview", DRAFT, "--profile", "work"])
    assert executed == [("interview", DRAFT, {"profile": "work"})]


def test_error_only_a_draft_can_be_interviewed(cli, executed):
    r = cli.python("interview", "PROJ-1")
    assert r.rc == 2 and "not a draft: PROJ-1" in r.err
    assert executed == []


def test_error_an_unknown_draft_fails(cli):
    r = cli.python("interview", DRAFT)
    assert r.rc == 1 and f"no such job: {DRAFT}" in r.err
