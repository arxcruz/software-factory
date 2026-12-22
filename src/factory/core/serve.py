"""Start and stop the board (dashboard/server.py). Ported from bin/serve.sh.

The board serves http://127.0.0.1:<port>/ with live job state. It is started
in the background when asked and is never required for jobs to run: stopping
it warns about jobs in flight but leaves them alone.
"""
import os
import shutil
import socket
import subprocess
import sys
import time
from pathlib import Path

from factory.core import config, paths
from factory.core.jsonio import read_json
from factory.errors import FactoryError


def _tries():
    """How many half-seconds to wait for the board to come up or go down."""
    return int(os.environ.get("FACTORY_SERVE_TRIES", 20))


def port():
    return int(os.environ.get("FACTORY_PORT") or config.get("project.dashboard_port") or 8765)


def _files(p):
    base = paths.factory_dir() / "dashboard"
    return base / f"server-{p}.log", base / f"server-{p}.pid"


def port_up(p, timeout=1):
    s = socket.socket()
    s.settimeout(timeout)
    try:
        s.connect(("127.0.0.1", p))
        return True
    except OSError:
        return False
    finally:
        s.close()


def open_browser(p):
    url = f"http://127.0.0.1:{p}/"
    opener = os.environ.get("FACTORY_DASH_OPEN_CMD")
    if opener:  # tests use it to observe the open without launching a browser
        subprocess.run(f'{opener} "$url"', shell=True, env=dict(os.environ, url=url), check=True)
    else:
        import webbrowser
        webbrowser.open(url)


def _target(hub):
    """(name, port, script, log, pidfile, environment) of the project's board, or of the hub."""
    if hub:
        from factory.core import hub as hubmod
        p, home = hubmod.hub_port(), hubmod.hub_home()
        return ("hub", p, paths.ENGINE / "dashboard" / "hub.py", home / f"hub-{p}.log",
                home / f"hub-{p}.pid", {"FACTORY_HUB_PORT": str(p)})
    p = port()
    log, pidfile = _files(p)
    return "dashboard", p, paths.ENGINE / "dashboard" / "server.py", log, pidfile, {"FACTORY_PORT": str(p)}


def run_foreground(extra, hub=False):
    """The board (or the hub) in this terminal. Replaces this process."""
    _, _, server, _, _, environment = _target(hub)
    os.environ.update(environment)
    os.execv(sys.executable, [sys.executable, str(server), *extra])


def ensure(say, warn, hub=False):
    """Start the board (or the hub) in the background unless it is already up."""
    name, p, server, log, pidfile, environment = _target(hub)
    if port_up(p):
        say(f"{name} already running at http://127.0.0.1:{p}/")
        return
    log.parent.mkdir(parents=True, exist_ok=True)
    with open(log, "w") as out:
        proc = subprocess.Popen([sys.executable, str(server), "--no-open"], stdout=out, stderr=subprocess.STDOUT,
                                stdin=subprocess.DEVNULL, start_new_session=True,
                                env=dict(os.environ, **environment))
    pidfile.write_text(f"{proc.pid}\n")
    for _ in range(_tries()):
        if port_up(p):
            say(f"{name} started at http://127.0.0.1:{p}/ (pid {proc.pid}, log {log})")
            if os.environ.get("FACTORY_DASH_NO_OPEN") != "1":
                try:
                    open_browser(p)
                except Exception:
                    warn(f"(could not open the browser — {p} is up though)")
            return
        time.sleep(0.5)
    # said to have failed, so it must not come up later behind the owner's back
    proc.terminate()
    try:
        proc.wait(timeout=5)
    except subprocess.TimeoutExpired:
        proc.kill()
    pidfile.unlink(missing_ok=True)
    raise FactoryError(f"{name} failed to start — see {log}")


def _in_flight():
    found = set()
    for sf in sorted(paths.jobs_dir().glob("*/state.json")):
        if sf.parent.name.startswith("."):  # the project's own job is not a ticket
            continue
        state = read_json(sf, {}) or {}
        if state.get("ticket") and state.get("phase") not in ("done", "merged"):
            found.add(state["ticket"])
    return sorted(found)


def _listeners(p):
    if not shutil.which("lsof"):
        return []
    out = subprocess.run(["lsof", "-ti", f"tcp:{p}", "-sTCP:LISTEN"], capture_output=True, text=True).stdout
    return [x for x in out.split() if x]


def _is_ours(pid):
    try:
        os.kill(int(pid), 0)
    except (OSError, ValueError):
        return False
    # the script's own name, not a substring: `github.py` is not `hub.py`
    return any(os.path.basename(word) in ("server.py", "hub.py") for word in _command_line(pid))


def _command_line(pid):
    """The words `pid` was started with, or [] when they cannot be read.

    Read from the kernel, not from `ps`: macOS's `ps` is setuid, and a sandbox
    such as Arapuca's will not start a setuid program, so the board could not
    be stopped from inside one."""
    pid = int(pid)
    proc = Path(f"/proc/{pid}/cmdline")
    if proc.exists():
        try:
            return [w for w in proc.read_bytes().decode(errors="replace").split("\0") if w]
        except OSError:
            return []
    if sys.platform == "darwin":
        return _darwin_command_line(pid)
    try:
        out = subprocess.run(["ps", "-p", str(pid), "-o", "command="], capture_output=True, text=True).stdout
    except OSError:
        return []
    return out.split()


def _darwin_command_line(pid):
    import ctypes
    import ctypes.util
    libc = ctypes.CDLL(ctypes.util.find_library("c"), use_errno=True)
    mib = (ctypes.c_int * 3)(1, 49, pid)  # CTL_KERN, KERN_PROCARGS2
    size = ctypes.c_size_t(0)
    if libc.sysctl(mib, 3, None, ctypes.byref(size), None, 0) != 0:
        return []
    buf = ctypes.create_string_buffer(size.value)
    if libc.sysctl(mib, 3, buf, ctypes.byref(size), None, 0) != 0:
        return []
    raw = buf.raw[:size.value]
    argc = int.from_bytes(raw[:4], sys.byteorder)
    # argc, then the executable's path, padding, then the arguments, each ending in a NUL
    words = [w for w in raw[4:].split(b"\0")[1:] if w]
    return [w.decode(errors="replace") for w in words[:argc]]


def stop(say, warn, hub=False):
    """Stop the background board (or the hub). Jobs are untouched."""
    name, p, _, log, pidfile, _ = _target(hub)
    if not port_up(p):
        pidfile.unlink(missing_ok=True)
        say(f"{name} not running")
        return
    flying = [] if hub else _in_flight()
    if flying:
        warn("warning: jobs still in flight (they keep running without the board):")
        for t in flying:
            warn(f"  - {t}")
    pids = []
    if pidfile.is_file():
        cand = pidfile.read_text().strip()
        if cand and _is_ours(cand):  # a recycled pid must not be trusted
            pids = [cand]
    if not pids:
        pids = _listeners(p)
    if not pids:
        raise FactoryError(f"{name} port {p} is up but no pid found — not stopping")
    for pid in pids:
        try:
            os.kill(int(pid), 15)
        except OSError:
            pass
    shown = pids[0]
    for _ in range(_tries()):
        if not port_up(p):
            pidfile.unlink(missing_ok=True)
            say(f"{name} stopped (pid {shown})")
            return
        time.sleep(0.5)
    try:
        os.kill(int(shown), 9)
    except OSError:
        pass
    pidfile.unlink(missing_ok=True)
    say(f"{name} stopped (pid {shown}, forced)")
