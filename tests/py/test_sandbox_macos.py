"""bin/sandbox-macos, the checks launcher for macOS projects, really holds a check in: it runs the real
sandbox-exec, so these tests run on a Mac only."""
import shutil
import socket
import subprocess
import sys
from pathlib import Path

import pytest

ENGINE = Path(__file__).resolve().parents[2]
LAUNCHER = ENGINE / "bin" / "sandbox-macos"

def _can_sandbox():
    """True when sandbox-exec can start a sandbox here. It cannot inside another sandbox (the factory's
    own checks run under Arapuca or bin/sandbox-macos), as macOS refuses to nest them."""
    if sys.platform != "darwin" or not shutil.which("sandbox-exec"):
        return False
    try:
        r = subprocess.run(["sandbox-exec", "-p", "(version 1)(allow default)", "/usr/bin/true"],
                           capture_output=True, timeout=30)
    except (OSError, subprocess.TimeoutExpired):
        return False
    return r.returncode == 0


pytestmark = pytest.mark.skipif(not _can_sandbox(), reason="needs macOS and sandbox-exec, outside any sandbox")


def sandboxed(work, home, script):
    """Run a bash script through the launcher in `work`, as the gate does, with `home` as $HOME."""
    return subprocess.run([str(LAUNCHER), "env", "FACTORY_AGENT=1", "bash", "-c", script], cwd=work,
                          env={"PATH": "/usr/bin:/bin:/usr/sbin:/sbin", "HOME": str(home)},
                          capture_output=True, text=True)


@pytest.fixture
def place(tmp_path):
    work, home = tmp_path / "work", tmp_path / "home"
    (home / ".ssh").mkdir(parents=True)
    (home / ".ssh" / "id_test").write_text("secret\n")
    (home / ".config" / "gh").mkdir(parents=True)
    (home / ".config" / "gh" / "hosts.yml").write_text("token: secret\n")
    work.mkdir()
    (work / "tests.sh").write_text("echo ran\n")
    return work, home


def test_happy_a_check_runs_in_the_worktree_and_may_write_there(place):
    work, home = place
    r = sandboxed(work, home, 'bash tests.sh && echo built > out.txt && echo "$FACTORY_AGENT"')
    assert r.returncode == 0, r.stderr
    assert r.stdout.split() == ["ran", "1"] and (work / "out.txt").read_text() == "built\n"


def test_happy_the_exit_code_of_the_check_comes_back(place):
    work, home = place
    assert sandboxed(work, home, "exit 7").returncode == 7


def test_error_logins_and_keys_in_the_home_folder_cannot_be_read(place):
    work, home = place
    for secret in (".ssh/id_test", ".config/gh/hosts.yml"):
        r = sandboxed(work, home, f'cat "$HOME/{secret}"')
        assert r.returncode != 0 and "secret" not in r.stdout, secret


def test_error_writes_outside_the_worktree_are_refused(place):
    work, home = place
    # the real home folder: the sandbox's own rules, not a fake one, decide here
    target = Path.home() / ".factory-sandbox-test-must-not-exist"
    r = subprocess.run([str(LAUNCHER), "bash", "-c", f'echo x > "{target}"'], cwd=work,
                       capture_output=True, text=True)
    assert r.returncode != 0 and not target.exists()


def test_error_the_network_is_closed(place):
    work, home = place
    server = socket.socket()
    server.bind(("127.0.0.1", 0))
    server.listen(1)
    try:
        port = server.getsockname()[1]
        r = sandboxed(work, home, f"exec 3<>/dev/tcp/127.0.0.1/{port}")
        assert r.returncode != 0
    finally:
        server.close()
