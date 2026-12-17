"""A job's own record: create it, move it between phases, scope its repos."""
from factory.core import paths, state
from factory.registry import add_object, command, verb

verb("create", "Create a job, a project or an agent profile.")
verb("show", "Show a job, the pack, or a layered prompt.")


def _ticket(parser):
    parser.add_argument("ticket", help="the job's ticket, e.g. PROJ-123")


def _create_args(parser):
    _ticket(parser)
    parser.add_argument("--phase", default="fetch", help="first phase (default: fetch)")


@add_object("create", "job", "A job: its folder and first state.", _create_args)
def create(args):
    print(state.create(args.ticket, args.phase))


def _advance_args(parser):
    _ticket(parser)
    parser.add_argument("phase", help="the phase to move to")
    parser.add_argument("note", nargs="?", default="", help="why, for the job's history")


@command("advance", "Move a job to another phase (recorded in its history).", arguments=_advance_args)
def advance(args):
    state.advance(args.ticket, args.phase, args.note)


def _scope_args(parser):
    _ticket(parser)
    parser.add_argument("repo", help="the repository's name")
    parser.add_argument("branch", nargs="?", help="branch for the work (default: the job's)")
    parser.add_argument("--remove", action="store_true", help="take the repo out of scope")
    parser.add_argument("--force", action="store_true",
                        help="with --remove: even while a merge request is tracked")


@command("scope", "Put a repository in a job's scope, or take it out.", arguments=_scope_args)
def scope(args):
    from factory.errors import UsageError
    if args.force and not args.remove:
        raise UsageError("--force only goes with --remove")
    if args.remove:
        if args.branch:
            raise UsageError("--remove takes no branch")
        state.unscope(args.ticket, args.repo, force=args.force)
    else:
        state.scope(args.ticket, args.repo, args.branch)


@add_object("show", "job", "A job's state, as JSON.", _ticket)
def show(args):
    state.show(args.ticket)  # raises when there is no such job
    print(paths.state_file(args.ticket).read_text(), end="")
