"""factory answer: the owner's answers, saved and acted on."""
import json


def parked(sandbox, ticket="T-1"):
    sandbox.make_job(ticket, "needs-refinement", refinement={"required": True, "answered": False})
    (sandbox.job(ticket) / "questions.json").write_text(json.dumps(
        [{"id": "a", "question": "q1"}, {"id": "b", "question": "q2"}]))


def test_usage_needs_ticket_and_answers(cli):
    assert cli.python("answer").rc == 2
    assert cli.python("answer", "T-1").rc == 2


def test_happy_saves_answers_and_resumes(cli, sandbox):
    parked(sandbox)
    r = cli.python("answer", "T-1", '{"a": "one", "b": "two"}')
    assert r.rc == 0 and r.out.strip() == "answers complete (2/2)"
    assert json.loads((sandbox.job("T-1") / "answers.json").read_text()) == {
        "ticket": "T-1", "answers": {"a": "one", "b": "two"}}
    assert sandbox.state("T-1")["phase"] == "scoping"


def test_happy_answers_can_have_unicode_and_quotes(cli, sandbox):
    parked(sandbox)
    cli.python("answer", "T-1", json.dumps({"a": "café \"x\"", "b": "✓"}))
    saved = json.loads((sandbox.job("T-1") / "answers.json").read_text())
    assert saved["answers"] == {"a": "café \"x\"", "b": "✓"}


def test_error_a_rejected_submission_keeps_the_saved_answers(cli, sandbox):
    parked(sandbox)
    cli.python("answer", "T-1", '{"a": "one", "b": "two"}')
    before = (sandbox.job("T-1") / "answers.json").read_text()
    sandbox.make_job("T-1", "needs-refinement")  # parked again
    r = cli.python("answer", "T-1", '{"a": "changed"}')
    assert r.rc == 1 and "UNANSWERED questions: b" in r.err
    assert (sandbox.job("T-1") / "answers.json").read_text() == before


def test_error_not_a_json_object(cli, sandbox):
    parked(sandbox)
    for bad in ("[1]", "nope", '"s"'):
        r = cli.python("answer", "T-1", bad)
        assert r.rc == 1 and "not a JSON object" in r.err


def test_error_no_questions_or_job(cli, sandbox):
    sandbox.make_job("T-1")
    assert "missing" in cli.python("answer", "T-1", "{}").err
    assert "no such job" in cli.python("answer", "NOPE-1", "{}").err


def test_parity_with_the_script(cli, sandbox):
    parked(sandbox, "A-1")
    parked(sandbox, "B-1")
    ra = cli.legacy("answer", "A-1", '{"a":"1","b":"2"}')
    rb = cli.python("answer", "B-1", '{"a":"1","b":"2"}')
    assert ra.out == rb.out and ra.rc == rb.rc == 0
    fa = json.loads((sandbox.job("A-1") / "answers.json").read_text())
    fb = json.loads((sandbox.job("B-1") / "answers.json").read_text())
    fa["ticket"] = fb["ticket"] = "X"
    assert fa == fb
    for who in ("A-1", "B-1"):
        assert sandbox.state(who)["phase"] == "scoping"
