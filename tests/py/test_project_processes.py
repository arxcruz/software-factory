"""What the factory starts stays on the project it was started for."""
import json
import os
import socket
import subprocess
import sys
import time
import urllib.request
from pathlib import Path

import pytest

from conftest import ROOT, SRC
from factory import curator
from factory.core import paths, projects, setup

ANSWERS = {"tracker": {"type": "local"}}


@pytest.fixture
def two(sandbox, monkeypatch):
    for key in ("FACTORY_DIR", "FACTORY_CONFIG", "JOBS_DIR"):
        sandbox.env.pop(key)
    sandbox.env["FACTORY_PROJECTS_FILE"] = str(sandbox.root / "projects.yaml")
    monkeypatch.setattr(os, "environ", dict(sandbox.env))
    monkeypatch.setattr(setup, "make_venv", lambda folder, say: False)
    sandbox.folders = {n: projects.create(n, str(sandbox.root / n), answers=ANSWERS, say=lambda s: None)
                       for n in ("a", "b")}
    return sandbox


def in_fresh_process(box, code, cwd=None, **env):
    full = dict(box.env, PYTHONPATH=str(SRC), **env)
    p = subprocess.run([sys.executable, "-c", code], env=full, capture_output=True, text=True, cwd=cwd or box.root)
    assert p.returncode == 0, p.stderr
    return p.stdout.strip()


def test_happy_a_fresh_runner_works_on_the_project_it_was_started_for(two):
    code = "from factory import runner; print(runner.FACTORY_DIR); print(runner.JOBS_DIR)"
    for name in ("a", "b"):
        out = in_fresh_process(two, code, FACTORY_PROJECT=name).splitlines()
        assert [Path(x).resolve() for x in out] == [two.folders[name].resolve(), two.folders[name].resolve() / "jobs"]


def test_happy_a_fresh_runner_finds_its_project_from_the_directory_it_runs_in(two):
    code = "from factory import runner; print(runner.FACTORY_DIR)"
    out = in_fresh_process(two, code, cwd=two.folders["b"] / ".claude")
    assert Path(out).resolve() == two.folders["b"].resolve()


def test_happy_the_curator_starts_its_run_with_the_projects_jobs_folder(two, monkeypatch):
    seen = {}
    monkeypatch.setattr(curator.subprocess, "Popen", lambda cmd, **kw: seen.update(cmd=cmd, env=kw["env"]))
    monkeypatch.setattr(curator, "mode", lambda cfg: "auto")
    monkeypatch.setattr(curator, "new_incidents", lambda: [1])
    for name in ("a", "b"):
        monkeypatch.setenv("FACTORY_DIR", str(two.folders[name]))
        assert curator.after_job({}) is True
        assert Path(seen["env"]["JOBS_DIR"]) == two.folders[name] / "jobs" and seen["cmd"][1] == "curate"
        assert Path(seen["env"]["FACTORY_DIR"]) == two.folders[name]


def test_happy_the_agents_a_hook_starts_resolve_to_the_same_project(two):
    """runner.fire starts `factory run agent` with the parent's environment plus the jobs folder."""
    code = '''
import json, os, pathlib
from factory import runner
from factory.core import paths
seen = {}
runner.useragents.for_hook = lambda cfg, hook: [{"name": "x"}]
runner.useragents.claim = lambda *a, **k: "id"
runner.subprocess.Popen = lambda cmd, **kw: seen.update(env=kw["env"], cmd=cmd)
job = runner.JOBS_DIR / "T-1"
job.mkdir(parents=True, exist_ok=True)
runner.fire({}, job, "hook", "key")
os.environ.clear(); os.environ.update(seen["env"])      # what the child will see
print(json.dumps({"jobs": seen["env"]["JOBS_DIR"], "child_project": str(paths.factory_dir()), "cmd": seen["cmd"][1:4]}))
'''
    for name in ("a", "b"):
        out = json.loads(in_fresh_process(two, code, FACTORY_PROJECT=name))
        assert Path(out["jobs"]) == two.folders[name].resolve() / "jobs"
        assert Path(out["child_project"]).resolve() == two.folders[name].resolve()
        assert out["cmd"] == ["run", "agent", "x"]


def free_port():
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    port = s.getsockname()[1]
    s.close()
    return port


def get(port, path):
    with urllib.request.urlopen(f"http://127.0.0.1:{port}{path}", timeout=5) as r:
        return json.loads(r.read())


def test_happy_two_boards_at_once_each_show_only_their_own_jobs(two):
    """The way `factory serve` starts a board: FACTORY_DIR and FACTORY_PORT in its environment."""
    for name in ("a", "b"):
        job = two.folders[name] / "jobs" / "SAME-1"
        job.mkdir(parents=True)
        (job / "state.json").write_text(json.dumps({
            "ticket": "SAME-1", "phase": "fetch", "summary": f"only in {name}", "created": "2026-01-01T00:00:00Z",
            "updated": "2026-01-01T00:00:00Z", "repos": [], "history": []}))
    boards = {}
    try:
        for name in ("a", "b"):
            port = free_port()
            env = dict(two.env, FACTORY_DIR=str(two.folders[name]), FACTORY_PORT=str(port), PYTHONPATH=str(SRC))
            proc = subprocess.Popen([sys.executable, str(ROOT / "dashboard" / "server.py"), "--no-open"], env=env,
                                    stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, cwd=two.root)
            boards[name] = (proc, port)
        shown = {}
        for name, (proc, port) in boards.items():
            for _ in range(60):
                try:
                    shown[name] = get(port, "/api/jobs")["jobs"]
                    break
                except OSError:
                    time.sleep(0.25)
            else:
                pytest.fail(f"the board of {name} did not start")
        for name in ("a", "b"):
            assert [j["state"]["summary"] for j in shown[name]] == [f"only in {name}"]
    finally:
        for proc, _ in boards.values():
            proc.terminate()
            proc.wait(timeout=10)
