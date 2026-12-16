"""factory ask: validate a job's questions and park it."""
import json

import pytest


def write_questions(sandbox, ticket, questions):
    (sandbox.job(ticket) / "questions.json").write_text(json.dumps(questions))


def test_usage_needs_a_ticket(cli):
    assert cli.python("ask").rc == 2


def test_happy_parks_the_job_for_the_owner(cli, sandbox):
    sandbox.make_job("T-1", "scoping")
    write_questions(sandbox, "T-1", [{"id": "scope", "question": "Which repos?", "options": ["a", "b"]}])
    r = cli.python("ask", "T-1")
    assert r.rc == 0
    assert r.out.splitlines() == ["questions.json OK (1 questions)", "job T-1 parked as needs-refinement"]
    st = sandbox.state("T-1")
    assert st["phase"] == "needs-refinement"
    assert st["refinement"] == {"required": True, "questions_file": "questions.json", "answered": False}
    assert st["history"][-1]["to"] == "needs-refinement"


@pytest.mark.parametrize("questions,message", [
    ([], "non-empty array"),
    ({"id": "a"}, "non-empty array"),
    ([{"question": "q"}], "question 0: missing 'id'"),
    ([{"id": "a"}], "question 0: missing 'question'"),
    ([{"id": "a", "question": " "}], "question 0: missing 'question'"),
    ([{"id": "a", "question": "q"}, {"id": "a", "question": "r"}], "duplicate question ids"),
])
def test_error_bad_questions_are_refused_and_the_job_stays(cli, sandbox, questions, message):
    sandbox.make_job("T-1", "scoping")
    write_questions(sandbox, "T-1", questions)
    r = cli.python("ask", "T-1")
    assert r.rc == 1 and message in r.err
    assert sandbox.state("T-1")["phase"] == "scoping"


def test_error_no_questions_file(cli, sandbox):
    sandbox.make_job("T-1")
    r = cli.python("ask", "T-1")
    assert r.rc == 1 and "agent must write it first" in r.err


def test_error_no_such_job(cli):
    r = cli.python("ask", "NOPE-1")
    assert r.rc == 1 and r.err.strip() == "no such job: NOPE-1"


def test_parity_with_the_script(cli, sandbox):
    for t in ("A-1", "B-1"):
        sandbox.make_job(t, "scoping")
        write_questions(sandbox, t, [{"id": "q", "question": "?"}])
    ra, rb = cli.legacy("ask", "A-1"), cli.python("ask", "B-1")
    assert ra.out.replace("A-1", "B-1") == rb.out and ra.rc == rb.rc
    a, b = sandbox.state("A-1"), sandbox.state("B-1")
    for st in (a, b):
        st["ticket"] = st["updated"] = "X"
        st["history"][-1]["ts"] = "X"
    assert a == b
