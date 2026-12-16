"""Refinement: the agent's questions, the owner's answers, the phase moves
between them. Ported from bin/refine.sh."""
import json

from factory.core import paths, state
from factory.core.clock import now
from factory.core.jsonio import write_json
from factory.errors import FactoryError


def _job(ticket):
    if not state.exists(ticket):
        raise FactoryError(f"no such job: {ticket}")
    return paths.job_dir(ticket)


def _questions(folder):
    qf = folder / "questions.json"
    if not qf.is_file():
        raise FactoryError(f"missing {qf}")
    return qf, json.loads(qf.read_text())


def _missing(questions, answers):
    return [q["id"] for q in questions if not str(answers.get(q["id"], "")).strip()]


def ask(ticket):
    """Validate questions.json and park the job until the owner answers."""
    folder = _job(ticket)
    qf = folder / "questions.json"
    if not qf.is_file():
        raise FactoryError(f"missing {qf} — agent must write it first")
    questions = json.loads(qf.read_text())
    if not isinstance(questions, list) or not questions:
        raise FactoryError("questions.json must be a non-empty array")
    for i, q in enumerate(questions):
        for key in ("id", "question"):
            if not isinstance(q.get(key), str) or not q[key].strip():
                raise FactoryError(f"question {i}: missing '{key}'")
    if len({q["id"] for q in questions}) != len(questions):
        raise FactoryError("duplicate question ids")
    print(f"questions.json OK ({len(questions)} questions)")
    try:
        state.advance(ticket, "needs-refinement",
                      "parked for refinement — answer in dashboard (factory/bin/dashboard.sh)")
    except FactoryError:
        pass
    data = state.show(ticket)
    data["updated"] = now()
    data["refinement"] = {"required": True, "questions_file": "questions.json", "answered": False}
    write_json(paths.state_file(ticket), data)
    print(f"job {ticket} parked as needs-refinement")


def resume(ticket):
    """Check answers.json covers every question, then continue the job."""
    folder = _job(ticket)
    qf = folder / "questions.json"
    af = folder / "answers.json"
    if not qf.is_file():
        raise FactoryError(f"missing {qf}")
    if not af.is_file():
        raise FactoryError("no answers.json yet — answer in the dashboard first")
    _resume(ticket, json.loads(qf.read_text()), json.loads(af.read_text()).get("answers", {}))


def answer(ticket, answers_json):
    """The owner's entry point (dashboard, terminal): save the answers and resume."""
    folder = _job(ticket)
    try:
        answers = json.loads(answers_json)
    except ValueError:
        answers = None
    if not isinstance(answers, dict):
        raise FactoryError(f"not a JSON object: {answers_json}")
    qf = folder / "questions.json"
    if not qf.is_file():
        raise FactoryError(f"missing {qf} — agent must write it first")
    questions = json.loads(qf.read_text())
    missing = _missing(questions, answers)  # checked BEFORE writing: a rejected
    if missing:                             # submission must not clobber a saved one
        raise FactoryError("UNANSWERED questions: " + ", ".join(missing))
    write_json(folder / "answers.json", {"ticket": ticket, "answers": answers}, indent=2)
    _resume(ticket, questions, answers)


def _resume(ticket, questions, answers):
    missing = _missing(questions, answers)
    if missing:
        raise FactoryError("UNANSWERED questions: " + ", ".join(missing))
    print(f"answers complete ({len(questions)}/{len(questions)})")
    data = state.show(ticket)
    data["updated"] = now()
    data.setdefault("refinement", {})["answered"] = True
    write_json(paths.state_file(ticket), data)
    state.advance(ticket, "scoping", "refinement answers received — regenerate spec and continue")
