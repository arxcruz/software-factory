"""The commands of the CLI.

A command is a function registered with `@command(...)`; a verb that acts
on several kinds of thing (`list jobs`, `list decisions`) registers one
function per object with `add_object(verb, object, ...)`. The modules in
`factory.commands` are imported on first use, so adding a command is adding
a file there.
"""
import importlib
import pkgutil
from dataclasses import dataclass, field
from typing import Callable, Optional

_commands = {}
_loaded = False


@dataclass
class Command:
    name: str
    help: str
    run: Optional[Callable] = None
    arguments: Optional[Callable] = None
    aliases: tuple = ()
    hidden: bool = False
    objects: dict = field(default_factory=dict)


@dataclass
class Obj:
    name: str
    help: str
    run: Callable
    arguments: Optional[Callable] = None


def command(name, help, arguments=None, aliases=(), hidden=False):
    """Register `run(args) -> int | None` as the verb `name`."""
    def wrap(run):
        _commands[name] = Command(name, help, run, arguments, tuple(aliases), hidden)
        return run
    return wrap


def verb(name, help, aliases=()):
    """Declare a verb that only has objects (`factory list jobs`). Modules load
    in any order, so objects may be added before this runs."""
    cmd = _commands.setdefault(name, Command(name, help))
    cmd.help, cmd.aliases = help, tuple(aliases)
    return cmd


def add_object(verb_name, name, help, arguments=None):
    """Register `run(args)` as `factory <verb_name> <name>`."""
    def wrap(run):
        cmd = _commands.setdefault(verb_name, Command(verb_name, ""))
        cmd.objects[name] = Obj(name, help, run, arguments)
        return run
    return wrap


def load():
    global _loaded
    if _loaded:
        return
    _loaded = True
    from factory import commands
    for info in pkgutil.iter_modules(commands.__path__):
        importlib.import_module(f"factory.commands.{info.name}")


def all_commands():
    load()
    return sorted(_commands.values(), key=lambda c: c.name)


def names():
    return [c.name for c in all_commands()]


def has(name):
    load()
    return any(name == c.name or name in c.aliases for c in _commands.values())
