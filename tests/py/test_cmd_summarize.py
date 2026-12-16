"""factory summarize: the standup digest."""
import re

from factory.cli import main
from factory.errors import FactoryError


def test_usage_takes_no_arguments(cli):
    r = cli.python("summarize", "PROJ-1")
    assert r.rc == 2 and "unrecognized arguments" in r.err


def test_happy_asks_the_runner_for_the_standup(executed):
    assert main(["summarize"]) == 0
    assert executed == [("standup", None, {})]


def test_happy_matches_the_script_on_an_empty_factory(cli):
    strip = lambda text: re.sub(r"now [0-9T:Z-]+", "now X", text)
    new, old = cli.python("summarize"), cli.legacy("summarize")
    assert new.rc == old.rc == 0 and strip(new.out) == strip(old.out)


def test_error_runner_failure_becomes_exit_one(monkeypatch, capsys):
    from factory import runner

    def boom(*a, **k):
        raise FactoryError("runner: broken")
    monkeypatch.setattr(runner, "execute", boom)
    assert main(["summarize"]) == 1
    assert "runner: broken" in capsys.readouterr().err
