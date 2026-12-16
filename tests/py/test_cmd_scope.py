"""factory scope: repositories in a job's scope."""
import pytest

REPO = {"name": "r1", "branch": "factory/T-1", "status": "scoped"}


def test_usage_needs_ticket_and_repo(cli):
    assert cli.python("scope").rc == 2
    assert cli.python("scope", "T-1").rc == 2


def test_usage_force_needs_remove_and_remove_takes_no_branch(cli, sandbox):
    sandbox.make_job("T-1")
    assert cli.python("scope", "T-1", "r1", "--force").rc == 2
    assert cli.python("scope", "T-1", "r1", "b", "--remove").rc == 2


def test_happy_adds_a_repo_on_the_default_branch(cli, sandbox):
    sandbox.make_job("T-1")
    assert cli.python("scope", "T-1", "r1").rc == 0
    assert sandbox.state("T-1")["repos"] == [REPO]


def test_happy_adds_a_repo_on_a_given_branch(cli, sandbox):
    sandbox.make_job("T-1")
    cli.python("scope", "T-1", "r1", "my-branch")
    assert sandbox.state("T-1")["repos"] == [{"name": "r1", "branch": "my-branch", "status": "scoped"}]


def test_happy_scoping_again_resets_that_repo_only(cli, sandbox):
    sandbox.make_job("T-1", repos=[{"name": "r1", "status": "submitted"}, {"name": "r2", "status": "scoped"}])
    cli.python("scope", "T-1", "r1")
    assert [(r["name"], r["status"]) for r in sandbox.state("T-1")["repos"]] == [("r2", "scoped"), ("r1", "scoped")]


def test_happy_remove_drops_a_scoped_repo(cli, sandbox):
    sandbox.make_job("T-1", repos=[REPO, {"name": "r2", "status": "scoped"}])
    assert cli.python("scope", "T-1", "r1", "--remove").rc == 0
    assert [r["name"] for r in sandbox.state("T-1")["repos"]] == ["r2"]


@pytest.mark.parametrize("status", ["submitted", "never-merge-submitted"])
def test_error_remove_refuses_while_a_merge_request_is_tracked(cli, sandbox, status):
    sandbox.make_job("T-1", repos=[{"name": "r1", "status": status, "mr": {"url": "https://x/mr/1"}}])
    r = cli.python("scope", "T-1", "r1", "--remove")
    assert r.rc == 1
    assert f"refusing to remove r1 from T-1: status is '{status}'" in r.err
    assert "tracked MR: https://x/mr/1" in r.err and "--force" in r.err
    assert [x["name"] for x in sandbox.state("T-1")["repos"]] == ["r1"]


def test_happy_force_removes_it_anyway(cli, sandbox):
    sandbox.make_job("T-1", repos=[{"name": "r1", "status": "submitted"}])
    assert cli.python("scope", "T-1", "r1", "--remove", "--force").rc == 0
    assert sandbox.state("T-1")["repos"] == []


def test_error_no_such_job(cli):
    r = cli.python("scope", "NOPE-1", "r1")
    assert r.rc == 1 and "no such job: NOPE-1" in r.err
    assert cli.python("scope", "NOPE-1", "r1", "--remove").rc == 1


def test_parity_with_the_script(cli, sandbox):
    for t in ("A-1", "B-1"):
        sandbox.make_job(t, repos=[{"name": "keep", "status": "scoped"}])
    cli.legacy("scope", "A-1", "r1", "br")
    cli.python("scope", "B-1", "r1", "br")
    a, b = sandbox.state("A-1"), sandbox.state("B-1")
    a["ticket"] = b["ticket"] = a["updated"] = b["updated"] = "X"
    assert a == b
    assert cli.legacy("scope", "A-1", "r1", "--remove").rc == cli.python("scope", "B-1", "r1", "--remove").rc == 0
