"""factory note: a line on a job's activity feed."""
import json


def test_usage_needs_ticket_and_text(cli):
    assert cli.python("note").rc == 2
    assert cli.python("note", "T-1").rc == 2


def test_happy_appends_to_the_jobs_events(cli, sandbox):
    sandbox.make_job("T-1")
    r = cli.python("note", "T-1", "reading the spec")
    assert r.rc == 0 and r.out.strip() == "noted on T-1"
    cli.python("note", "T-1", "second")
    lines = [json.loads(x) for x in (sandbox.job("T-1") / "events.jsonl").read_text().splitlines()]
    assert [x["text"] for x in lines] == ["reading the spec", "second"]
    assert all(x["ts"].endswith("Z") for x in lines)


def test_happy_text_keeps_quotes_and_unicode(cli, sandbox):
    sandbox.make_job("T-1")
    cli.python("note", "T-1", 'he said "ok" — ✓ \\ done')
    line = json.loads((sandbox.job("T-1") / "events.jsonl").read_text())
    assert line["text"] == 'he said "ok" — ✓ \\ done'


def test_error_no_such_job_writes_nothing(cli, sandbox):
    r = cli.python("note", "NOPE-1", "x")
    assert r.rc == 1 and r.err.strip() == "no such job: NOPE-1"
    assert not (sandbox.jobs / "NOPE-1").exists()


def test_error_empty_text(cli, sandbox):
    sandbox.make_job("T-1")
    assert cli.python("note", "T-1", " ").rc == 1


def test_parity_with_the_script(cli, sandbox):
    sandbox.make_job("A-1")
    sandbox.make_job("B-1")
    a = cli.legacy("note", "A-1", "hello \"x\"")
    b = cli.python("note", "B-1", "hello \"x\"")
    assert a.out.replace("A-1", "B-1") == b.out
    ra = json.loads((sandbox.job("A-1") / "events.jsonl").read_text())
    rb = json.loads((sandbox.job("B-1") / "events.jsonl").read_text())
    ra["ts"] = rb["ts"] = "X"
    assert ra == rb and list(ra) == list(rb)
