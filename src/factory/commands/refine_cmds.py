"""Refinement: an agent's questions and the owner's answers."""
from factory.core import refine
from factory.registry import command


def _ticket(parser):
    parser.add_argument("ticket", help="the job's ticket")


@command("ask", "Validate a job's questions and park it until the owner answers.", arguments=_ticket)
def ask(args):
    refine.ask(args.ticket)


@command("resume", "Continue a parked job once answers.json is complete.", arguments=_ticket)
def resume(args):
    refine.resume(args.ticket)


def _answer_args(parser):
    _ticket(parser)
    parser.add_argument("answers", help='the answers as a JSON object: {"question-id": "answer"}')


@command("answer", "The owner's answers: save them and continue the job.", arguments=_answer_args)
def answer(args):
    refine.answer(args.ticket, args.answers)
