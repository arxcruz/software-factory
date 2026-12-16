"""The `factory` command line."""
import argparse
import sys

from factory import __version__, registry
from factory.errors import FactoryError


def build_parser():
    parser = argparse.ArgumentParser(
        prog="factory",
        description="Turns a task into reviewed merge requests, then watches CI "
                    "and review comments until they merge.")
    parser.add_argument("--version", action="version", version=f"factory {__version__}")
    sub = parser.add_subparsers(dest="verb", metavar="<verb>", required=True)
    for cmd in registry.all_commands():
        kwargs = {"description": cmd.help, "aliases": list(cmd.aliases)}
        if not cmd.hidden:  # a sub-command without `help` is not listed
            kwargs["help"] = cmd.help
        p = sub.add_parser(cmd.name, **kwargs)
        if cmd.objects:
            osub = p.add_subparsers(dest="object", metavar="<object>", required=True)
            for obj in sorted(cmd.objects.values(), key=lambda o: o.name):
                op = osub.add_parser(obj.name, help=obj.help, description=obj.help)
                if obj.arguments:
                    obj.arguments(op)
                op.set_defaults(_run=obj.run)
        else:
            if cmd.arguments:
                cmd.arguments(p)
            p.set_defaults(_run=cmd.run)
    return parser


def main(argv=None):
    args = build_parser().parse_args(argv)
    try:
        return int(args._run(args) or 0)
    except FactoryError as e:
        print(str(e), file=sys.stderr)
        return e.code
    except KeyboardInterrupt:
        return 130
    except BrokenPipeError:
        return 0


if __name__ == "__main__":
    sys.exit(main())
