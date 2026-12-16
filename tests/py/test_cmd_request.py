"""factory request: ask the owner to approve something."""
import json
import threading


def read(sandbox):
    return [json.loads(x) for x in (sandbox.jobs / ".decisions.json").read_text().splitlines()]


def test_usage_needs_ticket_action_and_description(cli):
    assert cli.python("request").rc == 2
    assert cli.python("request", "T-1", "a").rc == 2


def test_happy_numbers_requests_from_one(cli, sandbox):
    sandbox.make_job("T-1")
    assert cli.python("request", "T-1", "spec:approve", "approve the spec").out.strip() == "1"
    assert cli.python("request", "T-1", "push", "push it").out.strip() == "2"
    first = read(sandbox)[0]
    assert first == {"id": 1, "ticket": "T-1", "action": "spec:approve",
                     "description": "approve the spec", "status": "pending",
                     "raised_at": first["raised_at"], "decided_at": None}
    assert list(first) == ["id", "ticket", "action", "description", "status", "raised_at", "decided_at"]


def test_happy_ids_continue_after_the_last_one(cli, sandbox):
    sandbox.make_job("T-1")
    (sandbox.jobs / ".decisions.json").write_text('{"id": 41, "status": "approved"}\n')
    assert cli.python("request", "T-1", "a", "d").out.strip() == "42"


def test_happy_a_lock_left_behind_is_not_left_by_us(cli, sandbox):
    sandbox.make_job("T-1")
    cli.python("request", "T-1", "a", "d")
    assert not (sandbox.jobs / ".decisions-lock").exists()


def test_happy_parallel_requests_get_distinct_ids(cli, sandbox):
    sandbox.make_job("T-1")
    results = []

    def go():
        results.append(cli.process("request", "T-1", "a", "d").out.strip())
    threads = [threading.Thread(target=go) for _ in range(6)]
    [t.start() for t in threads]
    [t.join() for t in threads]
    assert sorted(int(x) for x in results) == [1, 2, 3, 4, 5, 6]
    assert sorted(d["id"] for d in read(sandbox)) == [1, 2, 3, 4, 5, 6]


def test_error_no_such_job(cli, sandbox):
    r = cli.python("request", "NOPE-1", "a", "d")
    assert r.rc == 1 and r.err.strip() == "no such job: NOPE-1"
    assert not (sandbox.jobs / ".decisions.json").exists()


def test_error_a_lock_that_stays_makes_it_give_up(cli, sandbox):
    sandbox.make_job("T-1")
    (sandbox.jobs / ".decisions-lock").mkdir()
    r = cli.python("request", "T-1", "a", "d", env={"FACTORY_LOCK_TRIES": "2"})
    assert r.rc == 1 and "decisions lock busy" in r.err


def test_parity_with_the_script(cli, sandbox):
    sandbox.make_job("T-1")
    a = cli.legacy("request", "T-1", "x", "y")
    (sandbox.jobs / ".decisions.json").rename(sandbox.jobs / "legacy.json")
    b = cli.python("request", "T-1", "x", "y")
    assert a.out == b.out
    ra = json.loads((sandbox.jobs / "legacy.json").read_text())
    rb = read(sandbox)[0]
    ra["raised_at"] = rb["raised_at"] = "X"
    assert ra == rb and list(ra) == list(rb)
