"""factory resume: continue a parked job once the answers are all there."""
import json


def parked(sandbox, ticket="T-1", answers=None):
    sandbox.make_job(ticket, "needs-refinement", refinement={"required": True, "answered": False})
    (sandbox.job(ticket) / "questions.json").write_text(json.dumps(
        [{"id": "a", "question": "q1"}, {"id": "b", "question": "q2"}]))
    if answers is not None:
        (sandbox.job(ticket) / "answers.json").write_text(json.dumps({"ticket": ticket, "answers": answers}))


def test_usage_needs_a_ticket(cli):
    assert cli.python("resume").rc == 2


def test_happy_complete_answers_move_the_job_on(cli, sandbox):
    parked(sandbox, answers={"a": "x", "b": "y"})
    r = cli.python("resume", "T-1")
    assert r.rc == 0 and r.out.strip() == "answers complete (2/2)"
    st = sandbox.state("T-1")
    assert st["phase"] == "scoping" and st["refinement"]["answered"] is True
    assert "refinement answers received" in st["history"][-1]["note"]


def test_error_an_unanswered_question_stops_it(cli, sandbox):
    parked(sandbox, answers={"a": "x", "b": "  "})
    r = cli.python("resume", "T-1")
    assert r.rc == 1 and "UNANSWERED questions: b" in r.err
    assert sandbox.state("T-1")["phase"] == "needs-refinement"


def test_error_no_answers_yet(cli, sandbox):
    parked(sandbox)
    r = cli.python("resume", "T-1")
    assert r.rc == 1 and "no answers.json yet" in r.err


def test_error_no_questions(cli, sandbox):
    sandbox.make_job("T-1")
    r = cli.python("resume", "T-1")
    assert r.rc == 1 and "questions.json" in r.err


def test_error_no_such_job(cli):
    assert cli.python("resume", "NOPE-1").rc == 1


def test_parity_with_the_script(cli, sandbox):
    parked(sandbox, "A-1", {"a": "x", "b": "y"})
    parked(sandbox, "B-1", {"a": "x", "b": "y"})
    ra, rb = cli.legacy("resume", "A-1"), cli.python("resume", "B-1")
    assert ra.out == rb.out and ra.rc == rb.rc == 0
    a, b = sandbox.state("A-1"), sandbox.state("B-1")
    for st in (a, b):
        st["ticket"] = st["updated"] = "X"
        st["history"][-1]["ts"] = "X"
    assert a == b
