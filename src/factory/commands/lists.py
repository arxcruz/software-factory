"""`factory list <object>` and `factory summarize`: what a person (or a
session) asks for without needing an agent."""
import json

from factory.core import tasks
from factory.registry import add_object, command, verb

verb("list", "List jobs, tasks and other things the factory tracks.")


def _execute(name):
    from factory import runner
    return runner.execute(name)


@add_object("list", "jobs", "One line per job: ticket, phase, summary, merge requests.")
def list_jobs(args):
    return _execute("jobs")


def _tasks_args(parser):
    parser.add_argument("--json", action="store_true", help="print the records as one JSON array")
    parser.add_argument("--out", metavar="FILE", help="also write the JSON array to FILE (the board's cache)")


@add_object("list", "tasks", "Tasks waiting for you in the tracker.", _tasks_args)
def list_tasks(args):
    found = tasks.todos()
    if args.out:
        tasks.save(found, args.out)
    if args.json:
        print(json.dumps(found, separators=(",", ":")))
    elif not args.out:
        for t in found:
            print(f"{t.get('ticket')}\t{t.get('status')}\t{t.get('matched')}\t{t.get('summary')}")


@command("summarize", "Summarize what the factory did lately (the standup).")
def summarize(args):
    return _execute("standup")
