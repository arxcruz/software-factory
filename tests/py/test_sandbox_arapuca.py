"""bin/sandbox-arapuca, the checks launcher for Arapuca. The factory does not ship Arapuca, so the tests
that need it run only where it is installed; the one that checks the message for a missing Arapuca
runs everywhere."""
import os
import shutil
import subprocess
from pathlib import Path

import pytest

ENGINE = Path(__file__).resolve().parents[2]
LAUNCHER = ENGINE / "bin" / "sandbox-arapuca"
ARAPUCA = os.environ.get("ARAPUCA_BIN") or shutil.which("arapuca")
BASE_PATH = "/usr/bin:/bin:/usr/sbin:/sbin"


def _can_run_arapuca():
    """True when Arapuca is installed and can start a sandbox here: macOS refuses a sandbox inside
    another, so under the factory's own checks launcher these tests skip themselves."""
    if not ARAPUCA:
        return False
    try:
        r = subprocess.run([ARAPUCA, "run", "-v", "/private/tmp" if Path("/private/tmp").exists() else "/tmp",
                            "--", "/usr/bin/true"], capture_output=True, timeout=60)
    except (OSError, subprocess.TimeoutExpired):
        return False
    return r.returncode == 0


needs_arapuca = pytest.mark.skipif(not _can_run_arapuca(), reason="needs Arapuca, outside any sandbox")


def launch(work, *args, env=None):
    """Run the launcher in `work`, as the gate does."""
    e = {"PATH": BASE_PATH, "HOME": str(work)}
    if ARAPUCA:
        e["ARAPUCA_BIN"] = ARAPUCA
    e.update(env or {})
    return subprocess.run([str(LAUNCHER), *args], cwd=work, env=e, capture_output=True, text=True, timeout=300)


def test_error_without_arapuca_it_says_how_to_install_it_and_runs_nothing(tmp_path):
    # Someone sets the launcher on a machine that has no Arapuca: the check must not run
    # unsandboxed, and the message must say where to get Arapuca and how to point at it.
    r = launch(tmp_path, "bash", "-c", "touch ran", env={"ARAPUCA_BIN": str(tmp_path / "no-arapuca")})
    assert r.returncode == 126
    assert "Arapuca is not installed" in r.stderr and "ARAPUCA_BIN" in r.stderr
    assert "github.com/LeGambiArt/arapuca" in r.stderr
    assert not (tmp_path / "ran").exists()


def test_edge_a_flag_without_its_value_is_refused(tmp_path):
    r = launch(tmp_path, "-v", env={"ARAPUCA_BIN": "/bin/echo"})
    assert r.returncode == 2 and "-v needs a value" in r.stderr


@needs_arapuca
def test_happy_a_check_runs_in_the_worktree_may_write_there_and_its_exit_code_comes_back(tmp_path):
    work = tmp_path / "work"
    work.mkdir()
    r = launch(work, "env", "FACTORY_AGENT=1", "bash", "-c", 'echo built > out.txt; echo "$FACTORY_AGENT"; exit 7')
    assert r.returncode == 7, r.stderr
    assert r.stdout.strip().endswith("1")
    assert (work / "out.txt").read_text() == "built\n"


@needs_arapuca
def test_error_a_file_outside_the_worktree_can_be_neither_read_nor_written(tmp_path):
    # The agent's code must not reach the owner's other files: a secret next to the worktree
    # stays unread, and a write beside it does not happen.
    work, outside = tmp_path / "work", tmp_path / "outside"
    work.mkdir()
    outside.mkdir()
    (outside / "secret").write_text("token\n")
    r = launch(work, "bash", "-c", f"cat {outside}/secret; touch {outside}/planted; echo done")
    assert "token" not in r.stdout
    assert not (outside / "planted").exists()


@needs_arapuca
def test_happy_a_job_worktree_can_use_git_though_its_git_folder_lives_in_the_clone(tmp_path):
    # A job's worktree keeps its git data in the clone's .git folder, outside the worktree;
    # checks such as `git diff` must still work, and the clone must stay read-only.
    clone = tmp_path / "clone"
    git = ["git", "-c", "user.name=t", "-c", "user.email=t@t"]
    subprocess.run([*git, "init", "-q", "-b", "main", str(clone)], check=True)
    subprocess.run([*git, "-C", str(clone), "commit", "-q", "--allow-empty", "-m", "first"], check=True)
    work = tmp_path / "wt"
    subprocess.run([*git, "-C", str(clone), "worktree", "add", "-q", "-b", "job", str(work)], check=True)
    r = launch(work, "bash", "-c", f"git log --format=%s -1; touch {clone}/.git/planted")
    assert "first" in r.stdout, r.stderr
    assert not (clone / ".git" / "planted").exists()


@needs_arapuca
def test_happy_flags_before_the_command_go_to_arapuca(tmp_path):
    # A project may need more than the worktree, such as a virtualenv elsewhere: its flags
    # come before the command and reach Arapuca.
    work, extra = tmp_path / "work", tmp_path / "venv"
    work.mkdir()
    extra.mkdir()
    (extra / "marker").write_text("here\n")
    r = launch(work, "-v", f"{extra}:ro", "bash", "-c", f"cat {extra}/marker; touch {extra}/x")
    assert r.stdout.strip() == "here", r.stderr
    assert not (extra / "x").exists()
