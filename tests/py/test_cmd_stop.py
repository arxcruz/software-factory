"""factory stop: the background board."""
import socket

import pytest

from test_cmd_serve import board  # noqa: F401  (a free port, and a clean stop afterwards)


def test_usage_takes_no_arguments(cli):
    assert cli.python("stop", "now").rc == 2


def test_happy_stop_when_nothing_runs(cli, sandbox, board):
    r = cli.process("stop")
    assert r.rc == 0 and r.out.strip() == "dashboard not running"


def test_happy_stop_ends_it_and_warns_about_jobs_in_flight(cli, sandbox, board):
    sandbox.make_job("T-1", "build")
    sandbox.make_job("T-2", "done")
    sandbox.make_job(".project", "fetch")
    cli.process("serve", "--background")
    r = cli.process("stop")
    assert r.rc == 0 and r.out.startswith("dashboard stopped (pid ")
    assert "jobs still in flight" in r.err and "  - T-1" in r.err
    assert "T-2" not in r.err and ".project" not in r.err
    with pytest.raises(OSError):
        socket.create_connection(("127.0.0.1", board), timeout=1)


def test_error_a_stale_pid_file_is_not_trusted(cli, sandbox, board):
    import os
    cli.process("serve", "--background")
    pidfile = sandbox.root / "engine" / "dashboard" / f"server-{board}.pid"
    pidfile.write_text(f"{os.getpid()}\n")  # a live process that is not the board
    r = cli.process("stop")
    assert r.rc == 0 and "dashboard stopped" in r.out  # found through the port instead


def test_parity_with_the_script(cli, sandbox, board):
    a = cli.legacy("stop")
    b = cli.process("stop")
    assert (a.rc, a.out) == (b.rc, b.out) == (0, "dashboard not running\n")
