"""Reading a failed job's log with the gh that is installed, old or new."""
import subprocess

import pytest

from factory import forge

URL = "https://github.com/acme/app/actions/runs/1/job/42"
REFUSAL = (b"the response contains terminal escape sequences; "
           b"pass --allow-escape-sequences to output it anyway\n")


def gh(monkeypatch, answer):
    calls = []

    def run(cmd, **options):
        calls.append(cmd)
        rc, out, err = answer(cmd)
        return subprocess.CompletedProcess(cmd, rc, out, err)
    monkeypatch.setattr(forge.subprocess, "run", run)
    monkeypatch.setattr(forge, "allowed_hosts", lambda cfg: {"github.com"})
    return calls


def test_edge_a_gh_that_refuses_colours_is_asked_again_with_its_flag(monkeypatch):
    calls = gh(monkeypatch, lambda cmd: (0, b"\x1b[31mboom\x1b[0m", b"") if "--allow-escape-sequences" in cmd
               else (1, b"", REFUSAL))
    assert forge.job_log({}, URL) == ("42", "\x1b[31mboom\x1b[0m")
    assert len(calls) == 2


def test_happy_a_gh_that_answers_never_sees_the_flag(monkeypatch):
    calls = gh(monkeypatch, lambda cmd: (0, b"log", b""))
    assert forge.job_log({}, URL) == ("42", "log")
    assert len(calls) == 1 and "--allow-escape-sequences" not in calls[0]


def test_error_another_failure_is_reported_and_not_retried(monkeypatch):
    calls = gh(monkeypatch, lambda cmd: (1, b"", b"HTTP 404"))
    with pytest.raises(forge.ForgeError, match="HTTP 404"):
        forge.job_log({}, URL)
    assert len(calls) == 1
