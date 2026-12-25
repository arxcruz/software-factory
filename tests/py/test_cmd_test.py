"""factory test: run the suites."""
import subprocess
from pathlib import Path

import pytest

from factory.cli import main

ROOT = Path(__file__).resolve().parents[2]


def fake_run(monkeypatch, code=0):
    seen = []
    monkeypatch.setattr(subprocess, "run", lambda cmd, **kw: seen.append(cmd) or subprocess.CompletedProcess(cmd, code))
    return seen


def test_usage_knows_its_suites(cli):
    assert cli.python("test", "everything").rc == 2


def test_happy_it_runs_bin_test_sh_with_the_suite_and_arguments(monkeypatch):
    seen = fake_run(monkeypatch)
    assert main(["test", "py", "-k", "list"]) == 0
    assert seen[0][0].endswith("bin/test.sh") and seen[0][1:] == ["py", "-k", "list"]


def test_happy_the_default_suite_is_all(monkeypatch):
    seen = fake_run(monkeypatch)
    main(["test"])
    assert seen[0][1:] == ["all"]


def test_error_a_failing_suite_fails_the_command(monkeypatch):
    fake_run(monkeypatch, code=1)
    assert main(["test", "bash"]) == 1


# ---- bin/test.sh fast: both suites at the same time ----
WAIT = 'for i in $(seq 1 100); do [ -e "$D/{other}" ] && break; sleep 0.05; done; [ -e "$D/{other}" ] || {{ echo "{me} ran alone"; exit 9; }}'


def fast(tmp_path, bash_rc=0, py_rc=0):
    """Run the real bin/test.sh on an engine whose two suites are stubs that wait for each other."""
    engine = tmp_path / "fast-engine"
    for folder in ("bin", "tests", ".venv/bin"):
        (engine / folder).mkdir(parents=True)
    script = engine / "bin" / "test.sh"
    script.write_text((ROOT / "bin" / "test.sh").read_text())
    (engine / "tests" / "run.sh").write_text(
        f'D="{engine}"; echo bash-1; touch "$D/b"; {WAIT.format(other="p", me="bash")}; echo bash-2; exit {bash_rc}\n')
    python = engine / ".venv" / "bin" / "python"
    python.write_text(f'#!/bin/bash\nD="{engine}"\nif [ "$1" = -c ]; then case "$2" in *cpu_count*) echo 4;; esac; exit 0; fi\n'
                      f'echo "py-1 $*"; touch "$D/p"; {WAIT.format(other="b", me="pytest")}; echo py-2; exit {py_rc}\n')
    python.chmod(0o755)
    return subprocess.run(["bash", str(script), "fast"], capture_output=True, text=True, timeout=60)


def test_happy_fast_runs_both_suites_at_once_and_keeps_their_output_apart(tmp_path):
    r = fast(tmp_path)
    assert r.returncode == 0, r.stdout + r.stderr
    assert r.stdout.splitlines() == ["bash-1", "bash-2", "py-1 -m pytest -n 4", "py-2"]


@pytest.mark.parametrize("bash_rc,py_rc", [(1, 0), (0, 1), (1, 1)])
def test_error_fast_fails_when_either_suite_fails_and_still_shows_both(tmp_path, bash_rc, py_rc):
    r = fast(tmp_path, bash_rc, py_rc)
    assert r.returncode == 1
    assert "bash-2" in r.stdout and "py-2" in r.stdout


def test_error_an_unknown_suite_is_refused_and_not_passed_without_a_test():
    r = subprocess.run(["bash", str(ROOT / "bin" / "test.sh"), "fsat"], capture_output=True, text=True, timeout=60)
    assert r.returncode == 2 and "unknown suite 'fsat'" in r.stderr
