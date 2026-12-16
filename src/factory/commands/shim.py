"""`factory shim <script> ...`: what bin/<script>.sh calls (see shims.py)."""
from factory import shims
from factory.registry import command


def _args(parser):
    parser.add_argument("script", choices=sorted(shims.TRANSLATORS))
    parser.add_argument("rest", nargs="...")


@command("shim", "Run an old script's arguments through the new commands.", arguments=_args, hidden=True)
def shim(args):
    from factory.cli import main
    return main(shims.translate(args.script, args.rest))
