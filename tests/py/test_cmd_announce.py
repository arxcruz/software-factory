"""factory announce: a message on the board's global feed."""
import json


def test_usage_needs_text(cli):
    assert cli.python("announce").rc == 2


def test_happy_posts_a_message(cli, sandbox):
    r = cli.python("announce", "factory is up")
    assert r.rc == 0 and r.out.strip() == "message posted"
    rec = json.loads((sandbox.jobs / ".messages.jsonl").read_text())
    assert rec["text"] == "factory is up" and rec["job"] == "" and rec["ts"].endswith("Z")


def test_happy_a_message_can_belong_to_a_job(cli, sandbox):
    cli.python("announce", "about it", "--job", "T-1")
    assert json.loads((sandbox.jobs / ".messages.jsonl").read_text())["job"] == "T-1"


def test_happy_messages_are_appended_in_order(cli, sandbox):
    for t in ("one", "two", "three"):
        cli.python("announce", t)
    texts = [json.loads(x)["text"] for x in (sandbox.jobs / ".messages.jsonl").read_text().splitlines()]
    assert texts == ["one", "two", "three"]


def test_error_a_job_flag_without_a_ticket(cli):
    assert cli.python("announce", "x", "--job").rc == 2


def test_parity_with_the_script(cli, sandbox):
    cli.legacy("announce", "hi", "--job", "T-9")
    first = (sandbox.jobs / ".messages.jsonl").read_text()
    (sandbox.jobs / ".messages.jsonl").unlink()
    cli.python("announce", "hi", "--job", "T-9")
    second = (sandbox.jobs / ".messages.jsonl").read_text()
    a, b = json.loads(first), json.loads(second)
    a["ts"] = b["ts"] = "X"
    assert a == b and list(a) == list(b)
