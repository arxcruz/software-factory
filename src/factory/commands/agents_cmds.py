"""Verbs that start an agent stage or act on its results. Each one hands its
arguments to the runner (factory.runner.execute), which owns the job's lock,
its run history and the agent."""
from factory.errors import UsageError
from factory.registry import add_object, command, verb


def _execute(command_name, ticket, **options):
    from factory import runner
    return runner.execute(command_name, ticket, **options)


def _profile(parser):
    parser.add_argument("--profile", help="agent profile to use (default: the project's)")


def _ticket(parser):
    parser.add_argument("ticket", help="the job's ticket, e.g. PROJ-123")
    _profile(parser)


def _simple(name, runner_name, help):
    @command(name, help, arguments=_ticket)
    def run(args):
        return _execute(runner_name, args.ticket, profile=args.profile)
    run.__name__ = f"run_{name}"
    return run


_simple("check", "check", "Poll a job's merge requests and CI, then triage anything new.")
_simple("start", "start", "Start a new job: read the task, then spec it or ask questions.")
_simple("research", "research", "Investigate a task before it is specced.")
_simple("chat", "chat", "Answer the owner's pending messages on a job.")
_simple("apply", "execute", "Carry out the actions the owner has approved.")
_simple("preflight", "preflight", "Check that a run could start (profile and agent).")


def _draft_arguments(parser):
    parser.add_argument("draft", help="the draft's name, e.g. .draft-20260101T000000000Z (the board makes it)")
    _profile(parser)


@command("interview", "Interview the owner about a new issue: questions, then a draft of it.",
         arguments=_draft_arguments)
def interview(args):
    from factory.core import drafts
    if not drafts.valid(args.draft):
        raise UsageError(f"not a draft: {args.draft}")
    return _execute("interview", args.draft, profile=args.profile)


def _rca_arguments(parser):
    parser.add_argument("ticket", nargs="?", help="the job's ticket (omit with --url)")
    parser.add_argument("--job", help="name of the failed CI job (with a ticket)")
    parser.add_argument("--url", help="a build link: analyze it with no ticket")
    _profile(parser)


@command("rca", "Find the root cause of a failed CI build.", arguments=_rca_arguments)
def rca(args):
    if args.url and (args.ticket or args.job):
        raise UsageError("give either --url, or a ticket and --job, not both")
    if not args.url and not (args.ticket and args.job):
        raise UsageError("give a build link (--url) or a ticket and --job")
    return _execute("rca", args.ticket, profile=args.profile, job_name=args.job, url=args.url)


def _retry_arguments(parser):
    _ticket(parser)
    parser.add_argument("--key", required=True, help="the action to run again")


@command("retry", "Run a failed action of a job again.", arguments=_retry_arguments)
def retry(args):
    return _execute("retry", args.ticket, profile=args.profile, key=args.key)


@command("curate", "Read new incidents and propose lessons (project level).", arguments=_profile)
def curate(args):
    return _execute("curate", ".project", profile=args.profile)


verb("run", "Run something by name.")


def _run_agent_arguments(parser):
    parser.add_argument("name", help="the agent's name (see: factory list agents)")
    parser.add_argument("ticket", help="the job to run it on")
    parser.add_argument("--hook", help="what started it (default: manual)")
    parser.add_argument("--event", help="the hook event's key")
    _profile(parser)


@add_object("run", "agent", "Run one of the pack's agents on a job.", _run_agent_arguments)
def run_agent(args):
    return _execute("agent", args.ticket, profile=args.profile, agent=args.name, hook=args.hook,
                    event=args.event)
