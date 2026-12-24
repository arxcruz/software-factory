"""What agents and the owner say to each other on the board: notes, messages,
approval requests and the owner's decisions."""
import json
import os

from factory.core import decisions, held, tasks, webkey
from factory.errors import FactoryError
from factory.registry import add_object, command


def _note_args(parser):
    parser.add_argument("ticket")
    parser.add_argument("text", help="one line for the job's activity feed")


@command("note", "Add a line to a job's activity feed.", arguments=_note_args)
def note(args):
    if not args.text.strip():
        raise FactoryError("text required")
    decisions.note(args.ticket, args.text)
    print(f"noted on {args.ticket}")


def _announce_args(parser):
    parser.add_argument("text", help="the message")
    parser.add_argument("--job", default="", help="the ticket it is about")


@command("announce", "Post a message on the board's global feed.", arguments=_announce_args)
def announce(args):
    decisions.message(args.text, args.job)
    print("message posted")


def _request_args(parser):
    parser.add_argument("ticket")
    parser.add_argument("action", help="what would be done, e.g. spec:approve")
    parser.add_argument("description", help="what the owner is asked to approve")


@command("request", "Ask the owner to approve something (an agent's request).", arguments=_request_args)
def request(args):
    print(decisions.request(args.ticket, args.action, args.description))


def _decide_args(parser):
    parser.add_argument("id", type=int, help="the decision's number")
    parser.add_argument("verdict", choices=decisions.VERDICTS)
    parser.add_argument("note", nargs="?", default="", help="feedback with the verdict")


@command("decide", "Approve or decline a request. The owner's action only: never an agent's.",
         arguments=_decide_args)
def decide(args):
    if os.environ.get("FACTORY_AGENT"):
        raise FactoryError("decide is the owner's action: an agent cannot approve or decline a request")
    decisions.decide(args.id, args.verdict, args.note)


def _key_args(parser):
    parser.add_argument("--rotate", action="store_true", help="make a new key; every browser must be unlocked again")


@command("key", "Print the key the board and the hub ask for on every POST. The owner's action only.",
         arguments=_key_args)
def key(args):
    if os.environ.get("FACTORY_AGENT"):
        raise FactoryError("key is the owner's: an agent cannot read the key that unlocks the board")
    print(webkey.rotate() if args.rotate else webkey.load_or_create())


def _allow_args(parser):
    parser.add_argument("ticket")
    parser.add_argument("repo", help="the repository the text is in")
    parser.add_argument("kind", help="what it is: comment, review-comment, review, title+description, merge request")
    parser.add_argument("id", help="its id there")
    parser.add_argument("sha256", help="the hash of the full text, as the board shows it")


@command("allow", "Let one held text reach the agents (exactly the text you saw). The owner's action only.",
         arguments=_allow_args)
def allow(args):
    if os.environ.get("FACTORY_AGENT"):
        raise FactoryError("allow is the owner's action: an agent cannot let text from an outside author through")
    held.allow(args.ticket, args.repo, args.kind, args.id, args.sha256)
    print(f"let through: {args.repo} {args.kind} {args.id} on {args.ticket}")
    tasks.rewrite_ticket(args.ticket, print)


def _decisions_args(parser):
    parser.add_argument("--pending", action="store_true", help="only the ones waiting for the owner")


@add_object("list", "decisions", "Every request and its verdict, as JSON.", _decisions_args)
def list_decisions(args):
    items = decisions.pending() if args.pending else decisions.all_decisions()
    print(json.dumps(items, ensure_ascii=False, separators=(",", ":")))
