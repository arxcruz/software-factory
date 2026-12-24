"""The board's start and stop logic, without starting a real board."""
import os
import subprocess
import sys
import time

import pytest

from factory.core import serve
from factory.errors import FactoryError


@pytest.fixture
def quiet(monkeypatch, tmp_path):
    """No sleeping, a known port, and everything the board touches under tmp_path."""
    monkeypatch.setenv("FACTORY_DIR", str(tmp_path))
    monkeypatch.setenv("FACTORY_PORT", "45678")
    monkeypatch.setenv("JOBS_DIR", str(tmp_path / "jobs"))
    monkeypatch.setenv("FACTORY_SERVE_TRIES", "3")
    monkeypatch.setattr(serve.time, "sleep", lambda s: None)
    return tmp_path


def collect():
    said, warned = [], []
    return said, warned, said.append, warned.append


def test_the_port_comes_from_the_environment_then_the_config(monkeypatch, sandbox):
    monkeypatch.setenv("FACTORY_PORT", "9999")
    assert serve.port() == 9999
    monkeypatch.delenv("FACTORY_PORT")
    monkeypatch.setenv("FACTORY_CONFIG", sandbox.env["FACTORY_CONFIG"])
    assert serve.port() == 8765
    sandbox.write_config("project: {dashboard_port: 8123}\n")
    assert serve.port() == 8123


def test_ensure_starts_the_server_detached_and_opens_the_browser(quiet, monkeypatch):
    said, warned, say, warn = collect()
    started = {}

    class Proc:
        pid = 4242

    def popen(cmd, **kw):
        started.update(cmd=cmd, kw=kw)
        return Proc()
    ups = iter([False, False, True])
    monkeypatch.setattr(serve.subprocess, "Popen", popen)
    monkeypatch.setattr(serve, "port_up", lambda p, timeout=1: next(ups))
    opened = []
    monkeypatch.setattr(serve, "open_browser", lambda p: opened.append(p))
    serve.ensure(say, warn)
    assert started["cmd"][1].endswith("dashboard/server.py") and "--no-open" in started["cmd"]
    assert started["kw"]["start_new_session"] is True and started["kw"]["env"]["FACTORY_PORT"] == "45678"
    assert said == [f"dashboard started at http://127.0.0.1:45678/ (pid 4242, log {quiet}/dashboard/server-45678.log)"]
    assert opened == [45678] and (quiet / "dashboard" / "server-45678.pid").read_text() == "4242\n"


def test_ensure_does_nothing_when_the_board_is_up(quiet, monkeypatch):
    said, warned, say, warn = collect()
    monkeypatch.setattr(serve, "port_up", lambda p, timeout=1: True)
    monkeypatch.setattr(serve.subprocess, "Popen", lambda *a, **k: pytest.fail("started a second board"))
    serve.ensure(say, warn)
    assert said == ["dashboard already running at http://127.0.0.1:45678/"]


def test_ensure_without_a_browser_when_asked_not_to_open_one(quiet, monkeypatch):
    said, warned, say, warn = collect()

    class Proc:
        pid = 1
    monkeypatch.setattr(serve.subprocess, "Popen", lambda *a, **k: Proc())
    ups = iter([False, True])
    monkeypatch.setattr(serve, "port_up", lambda p, timeout=1: next(ups))
    monkeypatch.setenv("FACTORY_DASH_NO_OPEN", "1")
    monkeypatch.setattr(serve, "open_browser", lambda p: pytest.fail("opened a browser"))
    serve.ensure(say, warn)


def test_a_browser_that_cannot_open_is_a_warning_not_a_failure(quiet, monkeypatch):
    said, warned, say, warn = collect()

    class Proc:
        pid = 1
    monkeypatch.setattr(serve.subprocess, "Popen", lambda *a, **k: Proc())
    ups = iter([False, True])
    monkeypatch.setattr(serve, "port_up", lambda p, timeout=1: next(ups))

    def broken(p):
        raise OSError("no display")
    monkeypatch.setattr(serve, "open_browser", broken)
    serve.ensure(say, warn)
    assert warned == ["(could not open the browser — 45678 is up though)"]


@pytest.mark.parametrize("stubborn", [False, True])
def test_ensure_gives_up_when_the_board_never_answers_and_stops_what_it_started(quiet, monkeypatch, stubborn):
    done = []

    class Proc:
        pid = 1
        terminate = lambda self: done.append("terminate")
        kill = lambda self: done.append("kill")

        def wait(self, timeout):
            if stubborn:
                raise serve.subprocess.TimeoutExpired("server", timeout)
    monkeypatch.setattr(serve.subprocess, "Popen", lambda *a, **k: Proc())
    monkeypatch.setattr(serve, "port_up", lambda p, timeout=1: False)
    with pytest.raises(FactoryError, match="dashboard failed to start — see .*server-45678.log"):
        serve.ensure(lambda s: None, lambda s: None)
    assert done == (["terminate", "kill"] if stubborn else ["terminate"])
    assert not serve._files(45678)[1].exists()                  # no pid file left for a board that is not there


def test_open_browser_uses_the_configured_command_or_the_default(monkeypatch, tmp_path):
    out = tmp_path / "url"
    monkeypatch.setenv("FACTORY_DASH_OPEN_CMD", f"bash -c 'printf %s \"$0\" > {out}'")
    serve.open_browser(1234)
    assert out.read_text() == "http://127.0.0.1:1234/"
    monkeypatch.delenv("FACTORY_DASH_OPEN_CMD")
    import webbrowser
    seen = []
    monkeypatch.setattr(webbrowser, "open", lambda u: seen.append(u))
    serve.open_browser(1234)
    assert seen == ["http://127.0.0.1:1234/"]


def test_stop_when_nothing_runs_removes_a_stale_pid_file(quiet, monkeypatch):
    said, warned, say, warn = collect()
    pidfile = quiet / "dashboard" / "server-45678.pid"
    pidfile.parent.mkdir()
    pidfile.write_text("1\n")
    monkeypatch.setattr(serve, "port_up", lambda p, timeout=1: False)
    serve.stop(say, warn)
    assert said == ["dashboard not running"] and not pidfile.exists()


def test_stop_signals_the_recorded_pid_and_waits_for_the_port(quiet, monkeypatch):
    said, warned, say, warn = collect()
    pidfile = quiet / "dashboard" / "server-45678.pid"
    pidfile.parent.mkdir()
    pidfile.write_text("777\n")
    states = iter([True, True, False])
    monkeypatch.setattr(serve, "port_up", lambda p, timeout=1: next(states))
    monkeypatch.setattr(serve, "_is_ours", lambda pid: True)
    killed = []
    monkeypatch.setattr(serve.os, "kill", lambda pid, sig: killed.append((pid, sig)))
    serve.stop(say, warn)
    assert killed == [(777, 15)] and said == ["dashboard stopped (pid 777)"] and not pidfile.exists()


def test_stop_falls_back_to_the_listener_and_forces_when_ignored(quiet, monkeypatch):
    said, warned, say, warn = collect()
    monkeypatch.setattr(serve, "port_up", lambda p, timeout=1: True)
    monkeypatch.setattr(serve, "_listeners", lambda p: ["888"])
    killed = []
    monkeypatch.setattr(serve.os, "kill", lambda pid, sig: killed.append((pid, sig)))
    serve.stop(say, warn)
    assert killed == [(888, 15), (888, 9)] and said == ["dashboard stopped (pid 888, forced)"]


def test_stop_refuses_when_it_cannot_tell_whose_port_it_is(quiet, monkeypatch):
    monkeypatch.setattr(serve, "port_up", lambda p, timeout=1: True)
    monkeypatch.setattr(serve, "_listeners", lambda p: [])
    with pytest.raises(FactoryError, match="port 45678 is up but no pid found — not stopping"):
        serve.stop(lambda s: None, lambda s: None)


def test_stop_names_the_jobs_in_flight_but_not_the_projects_own(quiet, monkeypatch):
    jobs = quiet / "jobs"
    for name, phase in (("A-1", "build"), ("B-2", "done"), ("C-3", "merged"), (".project", "fetch")):
        (jobs / name).mkdir(parents=True)
        (jobs / name / "state.json").write_text(f'{{"ticket": "{name}", "phase": "{phase}"}}')
    said, warned, say, warn = collect()
    monkeypatch.setattr(serve, "port_up", lambda p, timeout=1: True)
    monkeypatch.setattr(serve, "_listeners", lambda p: [])
    with pytest.raises(FactoryError):
        serve.stop(say, warn)
    assert warned == ["warning: jobs still in flight (they keep running without the board):", "  - A-1"]


def test_a_pid_is_ours_only_when_it_runs_the_board():
    assert serve._is_ours(os.getpid()) is False  # a live process, but not server.py
    assert serve._is_ours("not-a-pid") is False
    assert serve._is_ours(999999999) is False


def test_happy_a_process_command_line_is_read_without_ps(monkeypatch):
    # macOS's ps is setuid and a sandbox will not start it, so the board's command line
    # must come from the kernel: with ps gone from PATH a child's words still come back whole.
    monkeypatch.setenv("PATH", "/nonexistent")
    child = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(30)", "two words"])
    try:
        deadline = time.monotonic() + 5
        words = serve._command_line(child.pid)
        while not words and time.monotonic() < deadline:
            time.sleep(0.02)
            words = serve._command_line(child.pid)
        assert words[-3:] == ["-c", "import time; time.sleep(30)", "two words"]
    finally:
        child.kill()
        child.wait()


def test_edge_the_command_line_of_a_process_that_is_gone_is_empty():
    child = subprocess.Popen([sys.executable, "-c", "pass"])
    child.wait()  # reaped, so its pid names nothing
    assert serve._command_line(child.pid) == []


def test_happy_a_pid_running_the_board_script_is_ours(tmp_path):
    script = tmp_path / "server.py"
    script.write_text("import time\ntime.sleep(30)\n")
    child = subprocess.Popen([sys.executable, str(script), "--no-open"])
    try:
        # Linux shows an empty command line for a moment while the program starts
        deadline = time.monotonic() + 5
        while not serve._command_line(child.pid) and time.monotonic() < deadline:
            time.sleep(0.02)
        assert serve._is_ours(child.pid) is True
    finally:
        child.kill()
        child.wait()


def test_listeners_ask_lsof_and_cope_without_it(monkeypatch):
    monkeypatch.setattr(serve.shutil, "which", lambda name: None)
    assert serve._listeners(1) == []
    monkeypatch.setattr(serve.shutil, "which", lambda name: "/usr/bin/lsof")
    monkeypatch.setattr(serve.subprocess, "run", lambda *a, **k: subprocess.CompletedProcess(a, 0, "12\n34\n", ""))
    assert serve._listeners(1) == ["12", "34"]


def test_run_foreground_hands_the_process_to_the_server(quiet, monkeypatch):
    seen = {}
    monkeypatch.setattr(serve.os, "execv", lambda exe, argv: seen.update(exe=exe, argv=argv))
    serve.run_foreground(["--no-open"])
    assert seen["argv"][1].endswith("dashboard/server.py") and seen["argv"][2:] == ["--no-open"]
    assert os.environ["FACTORY_PORT"] == "45678"
