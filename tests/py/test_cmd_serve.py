"""factory serve / factory stop: the board in the background."""
import socket
import subprocess
import time

import pytest

from conftest import ROOT


def free_port():
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    port = s.getsockname()[1]
    s.close()
    return port


@pytest.fixture
def board(sandbox):
    """A free port, the open command recorded to a file, and a clean stop afterwards."""
    port = free_port()
    sandbox.env.update(FACTORY_PORT=str(port), FACTORY_DASH_OPEN_CMD=f"echo >> {sandbox.root}/opened; echo",
                       FACTORY_SERVE_TRIES="30")
    yield port
    subprocess.run([str(ROOT / "bin" / "factory"), "stop"], env=sandbox.env, capture_output=True, timeout=30)


def test_usage_knows_its_flags(cli):
    assert cli.python("serve", "--bogus").rc == 2


def test_happy_background_starts_the_board_and_opens_the_browser(cli, sandbox, board):
    r = cli.process("serve", "--background")
    assert r.rc == 0, r.err
    assert f"dashboard started at http://127.0.0.1:{board}/ (pid " in r.out
    assert (sandbox.root / "opened").exists()
    pidfile = sandbox.root / "engine" / "dashboard" / f"server-{board}.pid"
    assert pidfile.read_text().strip().isdigit()
    with socket.create_connection(("127.0.0.1", board), timeout=2):
        pass


def test_happy_a_second_start_changes_nothing(cli, sandbox, board):
    cli.process("serve", "--background")
    r = cli.process("serve", "--background")
    assert r.rc == 0 and r.out.strip() == f"dashboard already running at http://127.0.0.1:{board}/"


def test_happy_the_browser_stays_closed_when_asked(cli, sandbox, board):
    r = cli.process("serve", "--background", env={"FACTORY_DASH_NO_OPEN": "1"})
    assert r.rc == 0 and not (sandbox.root / "opened").exists()


def test_error_a_board_that_does_not_come_up_in_time(cli, sandbox, board):
    r = cli.process("serve", "--background", env={"FACTORY_SERVE_TRIES": "0"})
    assert r.rc == 1 and "dashboard failed to start — see" in r.err and f"server-{board}.log" in r.err
    assert not (sandbox.root / "engine" / "dashboard" / f"server-{board}.pid").exists()
    time.sleep(1.5)                                    # long enough for a board left running to come up
    with pytest.raises(OSError):
        socket.create_connection(("127.0.0.1", board), timeout=1).close()
