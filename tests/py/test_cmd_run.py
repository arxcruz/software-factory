"""factory run agent: run one of the pack's agents on a job."""
from factory.cli import main


def test_usage_needs_an_object_a_name_and_a_ticket(cli):
    assert cli.python("run").rc == 2
    assert cli.python("run", "agent").rc == 2
    assert cli.python("run", "agent", "reviewer").rc == 2


def test_happy_runs_manually_by_default(executed):
    assert main(["run", "agent", "reviewer", "PROJ-1"]) == 0
    assert executed == [("agent", "PROJ-1", {"agent": "reviewer"})]


def test_happy_passes_hook_event_and_profile(executed):
    main(["run", "agent", "r", "PROJ-1", "--hook", "after-spec", "--event", "e1", "--profile", "p"])
    assert executed == [("agent", "PROJ-1", {"profile": "p", "agent": "r", "hook": "after-spec", "event": "e1"})]


def test_error_unknown_job(cli):
    new = cli.python("run", "agent", "r", "NOPE-1")
    old = cli.legacy("run", "agent", "r", "NOPE-1")
    assert new.rc == old.rc == 1 and new.err == old.err
