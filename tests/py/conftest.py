"""Shared fixtures for the factory CLI tests.

Every test runs in a sandbox: its own jobs/config/profiles, fake git hosts
(glab, gh) on PATH, no network and no real agent. A test talks to the
product through `cli("verb", ...)`, in the new vocabulary. While a verb has
no Python implementation yet, `cli` runs the legacy shell script the verb
replaces (see legacy.py), so the same tests pin the behavior on both sides
of the port.
"""
import contextlib
import io
import json
import os
import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path

import pytest

import legacy

ROOT = Path(__file__).resolve().parents[2]
SRC = ROOT / "src"

CONFIG = """\
project: {owner: tester}
prefixes: {label: factory, branch: factory/}
tracker: {type: jira, project: PROJ}
ci: {type: zuul, bot: zuul-bot, api: "https://zuul.example/api", tenant: t1}
factory_issues: {repo: acme/factory}
policy: {recheck_comment: auto}
repos:
  - {name: testrepo, flags: [never-merge]}
"""

STUB = '''#!{python}
import json, os, sys
d = os.environ["FACTORY_STUBS"]
name = os.path.basename(sys.argv[0])
args = sys.argv[1:]
with open(os.path.join(d, name + ".calls"), "a") as f:
    f.write(json.dumps({{"args": args, "stdin": None}}) + "\\n")
try:
    rules = json.load(open(os.path.join(d, name + ".rules")))
except OSError:
    rules = []
line = " ".join(args)
for rule in rules:
    if line.startswith(rule["prefix"]) and rule.get("contains", "") in line:
        sys.stdout.write(rule.get("stdout", ""))
        sys.stderr.write(rule.get("stderr", ""))
        sys.exit(rule.get("rc", 0))
sys.exit(0)
'''


@dataclass
class Result:
    rc: int
    out: str
    err: str

    @property
    def ok(self):
        return self.rc == 0

    def json(self):
        return json.loads(self.out)


class Tools:
    """Recording fakes for external programs (glab, gh, ...)."""

    def __init__(self, folder, bindir):
        self.folder, self.bindir = folder, bindir

    def fake(self, name):
        path = self.bindir / name
        path.write_text(STUB.format(python=sys.executable))
        path.chmod(0o755)

    def reply(self, name, prefix, stdout="", stderr="", rc=0, contains=""):
        """When `name <prefix>...` is called (and the line holds `contains`),
        answer like this. The first rule that matches wins."""
        rules_file = self.folder / f"{name}.rules"
        rules = json.loads(rules_file.read_text()) if rules_file.exists() else []
        # the same question answered again replaces the earlier answer
        rules = [r for r in rules if (r["prefix"], r.get("contains", "")) != (prefix, contains)]
        rules.append({"prefix": prefix, "stdout": stdout, "stderr": stderr, "rc": rc, "contains": contains})
        rules_file.write_text(json.dumps(rules))

    def calls(self, name):
        """The argument lists `name` was called with, in order."""
        path = self.folder / f"{name}.calls"
        if not path.exists():
            return []
        return [json.loads(x)["args"] for x in path.read_text().splitlines()]


@dataclass
class Sandbox:
    root: Path
    env: dict
    tools: Tools

    @property
    def jobs(self):
        return Path(self.env["JOBS_DIR"])

    def job(self, ticket):
        return self.jobs / ticket

    def make_job(self, ticket, phase="fetch", **extra):
        """A job on disk, as `factory create` leaves it, plus any extra state."""
        folder = self.job(ticket)
        folder.mkdir(parents=True, exist_ok=True)
        data = {"ticket": ticket, "phase": phase, "created": "2026-01-01T00:00:00Z",
                "updated": "2026-01-01T00:00:00Z", "repos": [], "history": []}
        data.update(extra)
        (folder / "state.json").write_text(json.dumps(data))
        return folder

    def state(self, ticket):
        return json.loads((self.job(ticket) / "state.json").read_text())

    def write_config(self, text):
        Path(self.env["FACTORY_CONFIG"]).write_text(text)

    def write_engine_config(self, text):
        """The engine-level config (~/.config/software-factory/config.yaml)."""
        Path(self.env["FACTORY_ENGINE_CONFIG"]).write_text(text)


@pytest.fixture
def sandbox(tmp_path):
    stubs = tmp_path / "stubs"
    bindir = tmp_path / "bin"
    stubs.mkdir()
    bindir.mkdir()
    env = dict(os.environ)
    for key in [k for k in env if k.startswith("FACTORY_") or k in ("JOBS_DIR", "RCA_API", "RCA_TENANT")]:
        del env[key]
    env.update(
        JOBS_DIR=str(tmp_path / "jobs"),
        FACTORY_PROFILES_DIR=str(tmp_path / "profiles"),
        FACTORY_ENGINE_CONFIG=str(tmp_path / "engine-config.yaml"),  # absent unless a test writes it
        FACTORY_AGENT_ENV=str(tmp_path / "no-agent.env"),  # never start a real agent
        FACTORY_CONFIG=str(tmp_path / "config.yaml"),
        FACTORY_STUBS=str(stubs),
        FACTORY_KEY_FILE=str(tmp_path / "web.key"),   # the same file the `web_key` fixture uses: never the owner's
        HOME=str(tmp_path / "home"),
        PATH=f"{bindir}{os.pathsep}{env['PATH']}",
        PYTHONPATH=str(SRC),
        PYTHONDONTWRITEBYTECODE="1",
        FACTORY_DIR=str(tmp_path / "engine"),     # data lives here, never in the real clone
        FACTORY_ROOT=str(ROOT),                   # for the frozen scripts in tests/legacy/
        FACTORY_LEGACY=str(ROOT / "tests" / "legacy"),
    )
    (tmp_path / "jobs").mkdir()
    (tmp_path / "home").mkdir()
    (tmp_path / "engine").mkdir()
    Path(env["FACTORY_CONFIG"]).write_text(CONFIG)
    tools = Tools(stubs, bindir)
    for name in ("glab", "gh"):
        tools.fake(name)
    return Sandbox(tmp_path, env, tools)


# Verbs served by bin/lib/runner.py, which reads JOBS_DIR and friends when it is
# imported: each call needs a fresh interpreter, so they run as subprocesses.
SUBPROCESS_VERBS = {"check", "start", "research", "chat", "apply", "preflight", "rca",
                    "retry", "curate", "run", "summarize"}


def _in_process(argv, env, stdin, cwd):
    """Run `factory <argv>` in this interpreter with `env` as the environment."""
    from factory.cli import main
    saved_env, saved_in, saved_cwd = dict(os.environ), sys.stdin, os.getcwd()
    out, err = io.StringIO(), io.StringIO()
    os.environ.clear()
    os.environ.update(env)
    sys.stdin = io.StringIO(stdin or "")
    os.chdir(cwd)
    try:
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            try:
                rc = main(list(argv))
            except SystemExit as e:
                rc = e.code
                if rc is not None and not isinstance(rc, int):
                    print(rc, file=sys.stderr)
                    rc = 1
    finally:
        os.chdir(saved_cwd)
        sys.stdin = saved_in
        os.environ.clear()
        os.environ.update(saved_env)
    return Result(rc or 0, out.getvalue(), err.getvalue())


@pytest.fixture
def cli(sandbox):
    """Run one factory command: cli("create", "TEST-1") -> Result.

    Uses the Python implementation when the verb exists, else the legacy
    script. `cli.legacy(...)` always runs the old script, `cli.python(...)`
    the new command, `cli.process(...)` the new command in its own process.
    """
    def run(*args, stdin=None, env=None, legacy_only=False, python_only=False, process=False):
        full = dict(sandbox.env, **(env or {}))
        use_python = not legacy_only and (python_only or process or not args or args[0].startswith("-")
                                          or _has_python(args[0]))
        if use_python:
            runner_backed = args and (args[0] in SUBPROCESS_VERBS or args[:2] == ("list", "jobs"))
            if not process and args and not runner_backed:
                return _in_process(args, full, stdin, sandbox.root)
            argv = [sys.executable, "-m", "factory", *args]
        else:
            argv = legacy.translate(ROOT, args)
        if argv is None:
            raise AssertionError(f"no implementation for: {' '.join(args)}")
        p = subprocess.run(argv, input=stdin, capture_output=True, text=True, env=full, cwd=sandbox.root)
        return Result(p.returncode, p.stdout, p.stderr)

    run.legacy = lambda *a, **k: run(*a, legacy_only=True, **k)
    run.python = lambda *a, **k: run(*a, python_only=True, **k)
    run.process = lambda *a, **k: run(*a, process=True, **k)
    return run


def _has_python(verb):
    try:
        from factory import registry
    except ImportError:
        return False
    return registry.has(verb)


def pytest_configure(config):
    sys.path.insert(0, str(SRC))


# ---- real git, offline ------------------------------------------------------
GIT_ENV = {"GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@t", "GIT_COMMITTER_NAME": "t",
           "GIT_COMMITTER_EMAIL": "t@t", "GIT_CONFIG_GLOBAL": "/dev/null", "GIT_CONFIG_SYSTEM": "/dev/null",
           "GIT_TERMINAL_PROMPT": "0"}


def git(*args, cwd=None):
    p = subprocess.run(["git", *map(str, args)], cwd=cwd, capture_output=True, text=True,
                       env=dict(os.environ, **GIT_ENV))
    assert p.returncode == 0, f"git {' '.join(map(str, args))}: {p.stderr}"
    return p.stdout.strip()


class Git:
    """Builds repositories under the sandbox: bare remotes plus clones in
    <engine>/repos/, the way the factory lays them out."""

    def __init__(self, sandbox):
        self.sb = sandbox
        self.engine = sandbox.root / "engine"
        (self.engine / "repos").mkdir(parents=True, exist_ok=True)
        self.remotes = sandbox.root / "remotes"
        self.remotes.mkdir(exist_ok=True)

    def bare(self, name):
        path = self.remotes / f"{name}.git"
        git("init", "-q", "--bare", "-b", "main", path)
        return path

    def commit(self, clone, message="change", filename=None):
        name = filename or f"f-{message.replace(' ', '-')}.txt"
        Path(clone, name).write_text(message + "\n")
        git("add", name, cwd=clone)
        git("commit", "-q", "-m", message, cwd=clone)

    def seeded_upstream(self, name):
        up = self.bare(name + "-up")
        seed = self.sb.root / f"seed-{name}"
        git("clone", "-q", up, seed)
        self.commit(seed, "base")
        git("push", "-q", "origin", "main", cwd=seed)
        return up, seed

    def plain_clone(self, name):
        """A clone whose origin is the upstream (no fork)."""
        up, seed = self.seeded_upstream(name)
        dest = self.engine / "repos" / name
        git("clone", "-q", up, dest)
        return dest, seed

    def fork_clone(self, name):
        """A fork clone: origin is the owner's fork, upstream the original."""
        up, seed = self.seeded_upstream(name)
        fork = self.bare(name + "-fork")
        dest = self.engine / "repos" / name
        git("clone", "-q", up, dest)
        git("remote", "remove", "origin", cwd=dest)
        git("remote", "add", "origin", fork, cwd=dest)
        git("remote", "add", "upstream", up, cwd=dest)
        git("push", "-q", "-u", "origin", "main", cwd=dest)
        return dest, seed, fork

    def config(self, *names, extra=""):
        lines = "\n".join(f"  - {{name: {n}}}" for n in names)
        self.sb.write_config(CONFIG.split("repos:")[0] + f"repos:\n{lines}\n" + extra)


@pytest.fixture
def repos(sandbox):
    return Git(sandbox)


@pytest.fixture
def executed(monkeypatch):
    """What the commands hand to factory.runner.execute: [(command, ticket, options)]."""
    from factory import runner
    calls = []

    def fake(command, ticket=None, **options):
        calls.append((command, ticket, {k: v for k, v in options.items() if v is not None}))
        return 0
    monkeypatch.setattr(runner, "execute", fake)
    return calls


@pytest.fixture(autouse=True)
def no_real_clones(monkeypatch, request):
    """Creating a project clones its repos. Most tests name made-up origins, so they skip the
    clone; tests that mean it (marked `real_clone`) get the real step."""
    if request.node.get_closest_marker("real_clone"):
        return
    from factory.core import projects
    monkeypatch.setattr(projects, "clone_repos", lambda folder, say, repos=None: [])


class WebKey:
    """The secret key the board and the hub ask for on every POST, in a temp file."""
    HEADER = "X-Factory-Key"

    def __init__(self, path):
        self.path = path

    @property
    def key(self):
        from factory.core import webkey
        return webkey.load_or_create()

    def headers(self, extra=None):
        """The headers of a POST that carries the key."""
        return {self.HEADER: self.key, **(extra or {})}

    def post(self, url, body=b"{}", headers=None, keyed=True):
        """(status, text) of a POST. `keyed=False` sends no key; `headers` may override it."""
        import urllib.error
        import urllib.request
        data = body if isinstance(body, bytes) else json.dumps(body).encode()
        request = urllib.request.Request(url, data=data, method="POST")
        for name, value in {**(self.headers() if keyed else {}), **(headers or {})}.items():
            request.add_header(name, value)
        try:
            with urllib.request.urlopen(request, timeout=10) as r:
                return r.status, r.read().decode()
        except urllib.error.HTTPError as e:
            return e.code, e.read().decode()


@pytest.fixture(autouse=True)
def web_key(monkeypatch, tmp_path):
    """FACTORY_KEY_FILE points at a temp file, so no test ever touches the owner's real key."""
    path = tmp_path / "web.key"
    monkeypatch.setenv("FACTORY_KEY_FILE", str(path))
    return WebKey(path)


@pytest.fixture(autouse=True)
def held_texts_in_a_temp_folder(monkeypatch, tmp_path):
    """Text held back from the agents is kept under the jobs folder. A test that has no JOBS_DIR must never
    write one into the real project's."""
    from factory import trust
    from factory.core import held
    trust.clear_cache()
    real = held.folder
    monkeypatch.setattr(held, "folder", lambda: real() if os.environ.get("JOBS_DIR") else tmp_path / "held-store")


@pytest.fixture(autouse=True)
def no_real_profiles(monkeypatch, tmp_path_factory):
    """An in-process test that makes an agent profile must never write into the real ~/.config (a wrong
    scripted answer once left one there). Tests that run the CLI get their own folder from `sandbox`."""
    monkeypatch.setenv("FACTORY_PROFILES_DIR", str(tmp_path_factory.mktemp("profiles")))
