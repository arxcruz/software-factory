"""CI build logs: fetch them for a root-cause analysis, and clean them up."""
import sys

from factory.core import download
from factory.registry import command


def _download_args(parser):
    parser.add_argument("build", help="the build's id")
    parser.add_argument("target", help="the folder to download into")


@command("download", "Download a CI build's logs (needs ci.log_downloader and a kerberos ticket).",
         arguments=_download_args)
def download_cmd(args):
    download.run(args.build, args.target, lambda s: print(s), lambda s: print(s, file=sys.stderr))


def _clean_args(parser):
    parser.add_argument("ticket", help="the job whose downloaded logs to delete")


@command("clean", "Delete a job's downloaded CI logs.", arguments=_clean_args)
def clean_cmd(args):
    download.clean(args.ticket, lambda s: print(s))
