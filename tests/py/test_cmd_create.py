"""factory create: a job's folder and first state."""
import json


def test_usage_needs_a_ticket(cli):
    r = cli.python("create", "job")
    assert r.rc == 2 and "usage: factory create job" in r.err


def test_happy_writes_state_and_prints_its_path(cli, sandbox):
    r = cli.python("create", "job", "T-1")
    assert r.rc == 0
    assert r.out.strip() == str(sandbox.job("T-1") / "state.json")
    st = sandbox.state("T-1")
    assert st["ticket"] == "T-1" and st["phase"] == "fetch" and st["repos"] == []
    assert st["jira"] == {"labels_applied": [], "comment_ids": []}
    assert st["created"] == st["updated"]
    assert [(h["from"], h["to"], h["note"]) for h in st["history"]] == [("", "fetch", "job created")]


def test_happy_first_phase_can_be_chosen(cli, sandbox):
    assert cli.python("create", "job", "T-1", "--phase", "scoping").rc == 0
    assert sandbox.state("T-1")["phase"] == "scoping"


def test_error_a_second_create_fails_and_keeps_the_job(cli, sandbox):
    cli.python("create", "job", "T-1")
    before = (sandbox.job("T-1") / "state.json").read_text()
    r = cli.python("create", "job", "T-1")
    assert r.rc == 1 and r.err.strip() == "job T-1 already exists"
    assert (sandbox.job("T-1") / "state.json").read_text() == before


def test_parity_state_matches_the_script(cli, sandbox):
    cli.legacy("create", "job", "OLD-1")
    cli.python("create", "job", "NEW-1")
    old, new = sandbox.state("OLD-1"), sandbox.state("NEW-1")
    for st, t in ((old, "OLD-1"), (new, "NEW-1")):
        st["ticket"] = st["history"][0]["ts"] = st["created"] = st["updated"] = "X"
    assert old == new
    assert list(json.loads((sandbox.job("OLD-1") / "state.json").read_text())) == \
        list(json.loads((sandbox.job("NEW-1") / "state.json").read_text()))
