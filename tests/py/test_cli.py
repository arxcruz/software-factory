"""The command line frame: parser, errors, exit codes, help."""
import pytest

from factory import __version__, registry
from factory.cli import build_parser, main
from factory.errors import FactoryError, NotApproved, UsageError


def test_version(cli):
    r = cli.python("--version")
    assert r.rc == 0 and __version__ in r.out


def test_no_verb_is_a_usage_error(cli):
    assert cli.python("--help").rc == 0
    r = cli.python()  # no verb
    assert r.rc == 2


def test_help_lists_every_visible_verb(cli):
    out = cli.python("--help").out
    for c in registry.all_commands():
        if not c.hidden:
            assert c.name in out


def test_unknown_verb_is_a_usage_error(cli):
    r = cli.python("frobnicate")
    assert r.rc == 2 and "invalid choice" in r.err


def test_a_factory_error_prints_its_message_and_sets_the_exit_code(monkeypatch, capsys):
    @registry.command("boom-test", "test only", hidden=True)
    def boom(args):
        raise FactoryError("it broke")
    try:
        assert main(["boom-test"]) == 1
        assert capsys.readouterr().err == "it broke\n"
    finally:
        registry._commands.pop("boom-test")


def test_exit_codes_by_error_kind():
    assert FactoryError("x").code == 1
    assert UsageError("x").code == 2
    assert NotApproved("x").code == 3
    assert FactoryError("x", code=9).code == 9


def test_a_command_returning_a_number_sets_the_exit_code():
    @registry.command("code-test", "test only", hidden=True)
    def run(args):
        return 7
    try:
        assert main(["code-test"]) == 7
    finally:
        registry._commands.pop("code-test")


def test_keyboard_interrupt_exits_130():
    @registry.command("int-test", "test only", hidden=True)
    def run(args):
        raise KeyboardInterrupt
    try:
        assert main(["int-test"]) == 130
    finally:
        registry._commands.pop("int-test")


def test_hidden_commands_stay_out_of_help(capsys):
    @registry.command("hidden-test", "secret", hidden=True)
    def run(args):
        return 0
    try:
        with pytest.raises(SystemExit):
            main(["--help"])
        assert "hidden-test" not in capsys.readouterr().out
        assert main(["hidden-test"]) == 0
    finally:
        registry._commands.pop("hidden-test")


def test_every_verb_has_help_text():
    for c in registry.all_commands():
        assert c.help.strip(), c.name
        assert c.help.rstrip().endswith("."), f"{c.name}: help should be a sentence"


def test_every_verb_is_lowercase_and_short():
    for c in registry.all_commands():
        assert c.name == c.name.lower() and " " not in c.name


def test_parser_builds_without_running_anything():
    assert build_parser().prog == "factory"
