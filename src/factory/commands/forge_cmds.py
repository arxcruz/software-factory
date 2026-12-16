"""Things done on the forge: recheck a test-only MR, file a factory issue."""
import sys

from factory.core import recheck, report
from factory.registry import command


def _recheck_args(parser):
    parser.add_argument("ticket", help="the job's ticket")
    parser.add_argument("--approved", action="store_true", help="the owner approved the comment")


@command("recheck", "Post `recheck` on a job's test-only merge request(s).", arguments=_recheck_args)
def recheck_cmd(args):
    return recheck.run(args.ticket, args.approved, lambda s: print(s), lambda s: print(s, file=sys.stderr))


def _report_args(parser):
    parser.add_argument("title", help="the issue's title")
    parser.add_argument("body", nargs="?", default="-",
                        help='a file path, "-" for stdin (the default) or the text itself')
    parser.add_argument("label", nargs="?", default="factory-bug",
                        help="factory-bug (default) or factory-improvement")


@command("report", "File a factory problem or improvement as an issue.", arguments=_report_args,
         aliases=("bug",))
def report_cmd(args):
    print(report.file_issue(args.title, args.body, args.label), end="")


def _submit_args(parser):
    parser.add_argument("ticket", help="the job's ticket")
    parser.add_argument("repo", help="the repository's name")
    parser.add_argument("title", help="the merge request's title")
    parser.add_argument("description_file", nargs="?", help="a file with its description")
    parser.add_argument("--depends-on", action="append", default=[], metavar="URL",
                        help="a change this one depends on (repeatable)")


@command("submit", "Open a merge request for a job's branch (never merges).", arguments=_submit_args)
def submit_cmd(args):
    from factory.core import submit
    submit.run(args.ticket, args.repo, args.title, args.description_file, args.depends_on,
               lambda s: print(s), lambda s: print(s, file=sys.stderr))


def _refresh_args(parser):
    parser.add_argument("ticket", help="the job's ticket")


@command("refresh", "Poll a job's merge requests: state, CI results and new comments (no agent).",
         arguments=_refresh_args)
def refresh_cmd(args):
    from factory.core import refresh
    sys.stdout.write(refresh.run(args.ticket, print, lambda s: print(s, file=sys.stderr)))
