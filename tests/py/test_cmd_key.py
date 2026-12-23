"""factory key: print the key the board and the hub ask for on every POST."""
import stat
from pathlib import Path


def test_usage_rejects_unknown_options(cli):
    assert cli.python("key", "--nope").rc == 2
    assert cli.python("key", "extra").rc == 2


def test_happy_prints_the_key_and_keeps_it_private(cli, sandbox):
    path = Path(sandbox.env["FACTORY_KEY_FILE"])
    r = cli.python("key")
    assert r.rc == 0 and r.out.strip() == path.read_text().strip() and r.out.strip()
    assert stat.S_IMODE(path.stat().st_mode) == 0o600


def test_happy_rotate_changes_the_key(cli, sandbox):
    first = cli.python("key").out.strip()
    second = cli.python("key", "--rotate").out.strip()
    assert second and second != first
    assert cli.python("key").out.strip() == second


def test_error_an_agent_cannot_read_the_key(cli, sandbox):
    r = cli.python("key", env={"FACTORY_AGENT": "1"})
    assert r.rc == 1 and "owner" in r.err and r.out == ""
    assert not Path(sandbox.env["FACTORY_KEY_FILE"]).exists()
