"""factory test: run the suites."""
import subprocess

from factory.cli import main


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
