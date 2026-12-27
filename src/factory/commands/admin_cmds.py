"""Running the factory itself: the board, installation, agent profiles, the
optional pack of agents and lessons, and the tests."""
import argparse
import os
import subprocess
import sys

from factory import agents
from factory.core import agent_profiles, config, paths, project_config, projects, relabel, serve, setup
from factory.errors import FactoryError, UsageError
from factory.registry import add_object, command, verb


# ---- the board ----------------------------------------------------------------

def _serve_args(parser):
    parser.add_argument("--background", action="store_true",
                        help="start it in the background if it is not already up (idempotent)")
    parser.add_argument("--hub", action="store_true",
                        help="serve the hub (all projects, new project form) at http://127.0.0.1:8760/ "
                             "instead of one project's board")
    parser.add_argument("server_args", nargs="*", help="passed to the board (for example --no-open)")


@command("serve", "Serve the board at http://127.0.0.1:8765/ (live job state, drag and drop), or the hub with --hub.",
         arguments=_serve_args)
def serve_cmd(args):
    if args.background:
        serve.ensure(lambda s: print(s), lambda s: print(s, file=sys.stderr), args.hub)
    else:
        serve.run_foreground(args.server_args, args.hub)


def _stop_args(parser):
    parser.add_argument("--hub", action="store_true", help="stop the hub, not a project's board")


@command("stop", "Stop the background board. Jobs keep running; it only warns about them.", arguments=_stop_args)
def stop_cmd(args):
    serve.stop(lambda s: print(s), lambda s: print(s, file=sys.stderr), args.hub)


# ---- installation -----------------------------------------------------------------

def _setup_args(parser):
    group = parser.add_mutually_exclusive_group()
    group.add_argument("--configure", action="store_true", help="run the config interview again")
    group.add_argument("--import", dest="import_", action="store_true",
                       help="convert an older config.yaml (keeps a backup)")


@command("setup", "Prepare the engine (venv, tools); for a single clone, also its config, skill link and approval rules.",
         arguments=_setup_args)
def setup_cmd(args):
    mode = "import" if args.import_ else "configure" if args.configure else ""
    setup.run(mode, sys.stdin.isatty(), lambda s: print(s), lambda s: print(s, file=sys.stderr))


# ---- projects ---------------------------------------------------------------------------

def _project_args(parser):
    parser.add_argument("name", help="letters, digits, - and _")
    parser.add_argument("--dir", help="the project's directory (default: ~/.software-factory/projects/<name>)")
    parser.add_argument("--answers", metavar="FILE",
                        help="a JSON or YAML file of answers instead of the interview (see docs/projects.md)")


@add_object("create", "project", "A project: its directory, config.yaml, skill link and approval rules.",
            _project_args)
def create_project(args):
    projects.create(args.name, args.dir, args.answers, sys.stdin.isatty(), lambda s: print(s))


verb("edit", "Change a setting of something that exists.")


def _edit_args(parser):
    parser.add_argument("name", help="a registered project")
    parser.add_argument("--set", action="append", default=[], metavar="SECTION.KEY=VALUE or pack=DIR", dest="sets",
                        help="repeatable, e.g. scheduler.enabled=yes policy.push=never ci.type=none; "
                             "pack=DIR sets the folder of a local pack (made with `factory init pack`; empty "
                             "removes it); sections: " + ", ".join(project_config.EDITABLE))
    parser.add_argument("--relabel", choices=("yes", "no"),
                        help="when prefixes.label changes: rename the labels already on the project's tasks (yes) "
                             "or leave them (no). Asked on a terminal; without a terminal the answer is no")


@add_object("edit", "project", "A project's scheduler, policy, profiles, tracker, CI, prefixes or pack folder; the rest of its config.yaml is kept.",
            _edit_args)
def edit_project(args):
    import yaml
    folder = paths.registered_projects().get(args.name)
    if folder is None:
        raise FactoryError(f"no such project: {args.name}")
    if not args.sets:
        raise UsageError("nothing to change: pass --set SECTION.KEY=VALUE")
    changes = {}
    for item in args.sets:
        key, eq, value = item.partition("=")
        if key == "pack" and eq:             # a folder, taken as typed (not parsed: pack=123 is a folder)
            changes["pack"] = value.strip() or None
            continue
        section, dot, field = key.partition(".")
        if not (eq and dot and field):
            raise UsageError(f"--set {item!r}: use SECTION.KEY=VALUE")
        changes.setdefault(section, {})[field] = yaml.safe_load(value)
    old = relabel.label_prefix(folder / "config.yaml")
    new = (changes.get("prefixes") or {}).get("label", old)
    answer = args.relabel
    if new is not None and str(new) != old:
        print(f"The label prefix changes from {old!r} to {new!r}. Labels already on tasks keep {old!r}; the factory\n"
              f"only looks for {new!r} from now on, so a task labelled {relabel.name(old, 'todo')} stops being listed as waiting.")
        if answer is None and sys.stdin.isatty():
            answer = "yes" if input(f"Rename the existing {old}:* labels on this project's tasks to {new}:* now? [y/N] "
                                    ).strip().lower() in ("y", "yes") else "no"
        elif answer is None:
            print("not renaming them (no terminal to ask; pass --relabel yes to rename)")
    try:
        relabel.edit(folder / "config.yaml", changes, answer == "yes", lambda s: print(s), folder / "jobs")
    except project_config.PackNeeded as e:      # this command never makes a pack
        raise FactoryError(f"there is no pack at {e.path}: make one with `factory init pack {e.path}`, "
                           "then run this command again")


verb("remove", "Take something out of the factory's registry.")


def _remove_project_args(parser):
    parser.add_argument("name", help="a registered project")
    parser.add_argument("--delete-dir", action="store_true",
                        help="also delete its directory, for good; only for a project in the default place "
                             "(~/.software-factory/projects/<name>). Asks first on a terminal; without a "
                             "terminal it deletes")


@add_object("remove", "project", "Unregister a project. Its directory is kept unless --delete-dir.",
            _remove_project_args)
def remove_project(args):
    from factory.core import hub
    folder = paths.registered_projects().get(args.name)
    if folder is None:
        raise FactoryError(f"no such project: {args.name}")
    row = next((r for r in hub.rows() if r["name"] == args.name), None)
    if row and row["board"] == "running":
        raise FactoryError(f"the board of {args.name} is running on port {row['port']}: "
                           f"factory --project {args.name} stop")
    if args.delete_dir:
        from factory.core import project_removal
        hub.check_can_delete(args.name)
        if folder.is_dir():
            print(f"This deletes {folder} for good, with:")
            for line in project_removal.losses(folder):
                print(f"  - {line}")
            if sys.stdin.isatty():
                try:
                    answer = input("Delete it? [y/N] ").strip().lower()
                except EOFError:
                    answer = ""
                if answer not in ("y", "yes"):
                    print("nothing was changed")
                    return
        print(f"project {hub.delete_project(args.name)}")
        return
    projects.unregister(args.name)
    print(f"project {args.name} is no longer registered; {folder} was left as it is")


def _remove_profile_args(parser):
    parser.add_argument("name", help="the profile to delete (its <name>.env file only)")
    parser.add_argument("--yes", action="store_true",
                        help="do not ask (needed when there is no terminal to ask on)")


@add_object("remove", "profile", "Delete an agent profile's file. Refused while a project's settings use it. The owner's action only.",
            _remove_profile_args)
def remove_profile(args):
    if os.environ.get("FACTORY_AGENT"):
        raise FactoryError("remove profile is the owner's action: an agent cannot delete a profile")
    if not args.yes:
        if not sys.stdin.isatty():
            raise FactoryError("no terminal to ask on: nothing was changed (pass --yes to delete without asking)")
        try:
            answer = input(f"remove profile {args.name}? [y/N] ").strip().lower()
        except EOFError:
            answer = ""
        if answer not in ("y", "yes"):
            print("nothing was changed")
            return
    print(f"removed {agent_profiles.remove(args.name)}")


def _remove_job_args(parser):
    parser.add_argument("ticket", help="a job in Done")
    parser.add_argument("--yes", action="store_true",
                        help="do not ask (needed when there is no terminal to ask on)")


@add_object("remove", "job", "Delete a finished job's folder and its worktrees, for good. The owner's action only.",
            _remove_job_args)
def remove_job(args):
    from factory.core import job_removal
    if os.environ.get("FACTORY_AGENT"):
        raise FactoryError("remove job is the owner's action: an agent cannot delete a job")
    reason = job_removal.refusal(args.ticket)
    if reason:
        raise FactoryError(reason)
    print(f"This deletes {args.ticket} for good, with:")
    for line in job_removal.losses(args.ticket):
        print(f"  - {line}")
    if not args.yes:
        if not sys.stdin.isatty():
            raise FactoryError("no terminal to ask on: nothing was changed (pass --yes to delete without asking)")
        try:
            answer = input("Delete it? [y/N] ").strip().lower()
        except EOFError:
            answer = ""
        if answer not in ("y", "yes"):
            print("nothing was changed")
            return
    job_removal.delete(args.ticket)
    print(f"job {args.ticket} deleted")


@add_object("list", "projects", "The registered projects, with their directories.")
def list_projects(args):
    for name, folder, state in projects.listing():
        print(f"{name}  {folder}" + (f"  ({state})" if state else ""))


# ---- agent profiles ------------------------------------------------------------------

def _profile_new_args(parser):
    parser.add_argument("name", help="letters, digits, - and _")
    parser.add_argument("--agent", default="claude", choices=tuple(agents.ADAPTERS))
    parser.add_argument("--config-dir", default="", help="Claude's config folder for this account")
    parser.add_argument("--model", default="", help="a model (opencode: provider/model)")


@add_object("create", "profile", "An agent profile (an account and model a run may use).", _profile_new_args)
def create_profile(args):
    print(f"wrote {agent_profiles.create(args.name, args.agent, args.config_dir, args.model)}")


def _profile_import_args(parser):
    parser.add_argument("name")


verb("import", "Bring something into the factory.")


@add_object("import", "profile", "A profile made from this clone's agent.env.", _profile_import_args)
def import_profile(args):
    print(f"wrote {agent_profiles.import_current(args.name)}")


@add_object("list", "profiles", "The agent profiles on this machine.")
def list_profiles(args):
    for name in agent_profiles.names():
        print(name)


# ---- the pack ---------------------------------------------------------------------------

def _pack(argv):
    """Run the engine's pack module in this process."""
    from factory import pack
    try:
        pack.main(argv)
    except SystemExit as e:
        if e.code not in (None, 0):
            raise FactoryError(str(e.code), code=e.code if isinstance(e.code, int) else 1)


verb("init", "Set up something new, such as a pack.")
verb("pull", "Update something from its remote, such as the pack.")


@add_object("show", "pack", "What the pack of agents and lessons is, and why.")
def show_pack(args):
    _pack(["status"])


def _prompt_args(parser):
    parser.add_argument("name", help="an agent's name, e.g. rca")


@add_object("show", "prompt", "An agent's layered prompt.", _prompt_args)
def show_prompt(args):
    _pack(["prompt", args.name])


def _init_pack_args(parser):
    parser.add_argument("directory", help="where the private local pack goes (git init, no remote)")


@add_object("init", "pack", "A private local pack of agents and lessons.", _init_pack_args)
def init_pack(args):
    _pack(["init", args.directory])


def _pull_pack_args(parser):
    parser.add_argument("--yes", action="store_true", help="accept the change without asking")


@add_object("pull", "pack", "Clone or fetch the remote pack and check out its pinned ref.", _pull_pack_args)
def pull_pack(args):
    _pack(["sync", *(["--yes"] if args.yes else [])])


@add_object("list", "agents", "Every agent, where it comes from, what is wrong with it.")
def list_agents(args):
    _pack(["agents"])


# ---- reading the config, running the tests -------------------------------------------------

def _get_args(parser):
    parser.add_argument("key", help="a dotted key, e.g. tracker.project")
    parser.add_argument("default", nargs="?", default="", help="printed when the key is not set")


@command("get", "Print one value from config.yaml (a list prints one item per line).", arguments=_get_args)
def get_cmd(args):
    value = config.get(args.key, args.default)
    if isinstance(value, list):
        for item in value:
            print(item)
    elif isinstance(value, bool):
        print("true" if value else "false")
    else:
        print("" if value is None else value)


def _test_args(parser):
    parser.add_argument("suite", nargs="?", choices=("all", "bash", "py", "fast"), default="all",
                        help="fast: every test of both suites at the same time, without the coverage report")
    parser.add_argument("pytest_args", nargs=argparse.REMAINDER, help="passed to pytest")


@command("test", "Run the factory's test suites (no network; git hosts are faked).", arguments=_test_args)
def test_cmd(args):
    script = paths.ENGINE / "bin" / "test.sh"
    return subprocess.run([str(script), args.suite, *args.pytest_args]).returncode
