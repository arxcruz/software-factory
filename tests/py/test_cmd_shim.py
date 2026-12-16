"""factory shim: the old script names, rewritten to the new verbs."""
import subprocess

import pytest

from conftest import ROOT
from factory import shims
from factory.errors import UsageError

CASES = [
    ("job", ["init", "T-1"], ["create", "job", "T-1"]),
    ("job", ["init", "T-1", "spec"], ["create", "job", "T-1", "--phase", "spec"]),
    ("job", ["phase", "T-1", "build", "why"], ["advance", "T-1", "build", "why"]),
    ("job", ["repo", "T-1", "r", "b"], ["scope", "T-1", "r", "b"]),
    ("job", ["repo", "--remove", "T-1", "r"], ["scope", "T-1", "r", "--remove"]),
    ("job", ["repo", "--remove", "--force", "T-1", "r"], ["scope", "T-1", "r", "--remove", "--force"]),
    ("job", ["show", "T-1"], ["show", "job", "T-1"]),
    ("dash", ["note", "T-1", "hi"], ["note", "T-1", "hi"]),
    ("dash", ["message", "hello"], ["announce", "hello"]),
    ("dash", ["message", "--job", "T-1", "hello"], ["announce", "hello", "--job", "T-1"]),
    ("dash", ["request", "T-1", "a", "d"], ["request", "T-1", "a", "d"]),
    ("dash", ["decide", "3", "approved"], ["decide", "3", "approved"]),
    ("dash", ["decide", "3", "declined", "no"], ["decide", "3", "declined", "no"]),
    ("dash", ["decisions"], ["list", "decisions"]),
    ("dash", ["decisions", "--pending"], ["list", "decisions", "--pending"]),
    ("worktree", ["create", "T-1", "r"], ["checkout", "T-1", "r"]),
    ("worktree", ["list", "T-1"], ["list", "worktrees", "T-1"]),
    ("worktree", ["remove", "T-1", "r"], ["release", "T-1", "r"]),
    ("update", [], ["sync"]),
    ("update", ["/a", "/b"], ["sync", "/a", "/b"]),
    ("bootstrap", [], ["clone"]),
    ("bootstrap", ["app"], ["clone", "app"]),
    ("bug", ["T", "body", "factory-improvement"], ["report", "T", "body", "factory-improvement"]),
    ("bug", [], ["report", "--help"]),
    ("bug", ["--help"], ["report", "--help"]),
    ("run", ["check", "T-1"], ["check", "T-1"]),
    ("run", ["check", "T-1", "--profile", "work"], ["check", "T-1", "--profile", "work"]),
    ("run", ["execute", "T-1"], ["apply", "T-1"]),
    ("run", ["jobs"], ["list", "jobs"]),
    ("run", ["tasks"], ["list", "tasks"]),
    ("run", ["standup"], ["summarize"]),
    ("run", ["curate", ".project"], ["curate"]),
    ("run", ["curate", ".project", "--profile", "p"], ["curate", "--profile", "p"]),
    ("run", ["rca", "T-1", "--job=tempest"], ["rca", "T-1", "--job", "tempest"]),
    ("run", ["rca", ".project", "--url=https://z/b/1"], ["rca", "--url", "https://z/b/1"]),
    ("run", ["rca", "--url", "https://z/b/1"], ["rca", "--url", "https://z/b/1"]),
    ("run", ["retry", "T-1", "--key=comment:a"], ["retry", "T-1", "--key", "comment:a"]),
    ("run", ["agent", "T-1", "--agent", "lint", "--hook", "after-spec", "--event", "k1"], ["run", "agent", "lint", "T-1", "--hook", "after-spec", "--event", "k1"]),
    ("serve", [], ["serve"]),
    ("serve", ["ensure"], ["serve", "--background"]),
    ("serve", ["stop"], ["stop"]),
    ("serve", ["--no-open"], ["serve", "--no-open"]),
    ("setup", [], ["setup"]),
    ("setup", ["--configure"], ["setup", "--configure"]),
    ("profile", ["list"], ["list", "profiles"]),
    ("profile", ["new", "w", "--model", "m"], ["create", "profile", "w", "--model", "m"]),
    ("profile", ["import", "w"], ["import", "profile", "w"]),
    ("pack", ["status"], ["show", "pack"]),
    ("pack", ["agents"], ["list", "agents"]),
    ("pack", ["init", "/d"], ["init", "pack", "/d"]),
    ("pack", ["sync", "--yes"], ["pull", "pack", "--yes"]),
    ("pack", ["prompt", "rca"], ["show", "prompt", "rca"]),
    ("cfg", ["get", "a.b", "d"], ["get", "a.b", "d"]),
    ("check", ["T-1"], ["refresh", "T-1"]),
    ("jira-todos", [], ["list", "tasks", "--json"]),
    ("jira-todos", ["--out", "/x/cache.json"], ["list", "tasks", "--out", "/x/cache.json", "--json"]),
    ("log-download", ["abc", "/x"], ["download", "abc", "/x"]),
    ("log-download", ["--clean", "T-1"], ["clean", "T-1"]),
    ("gate", ["T-1", "app"], ["verify", "T-1", "app"]),
    ("recheck", ["T-1"], ["recheck", "T-1"]),
    ("recheck", ["T-1", "--approved"], ["recheck", "T-1", "--approved"]),
    ("submit", ["T-1", "app", "t", "d.md", "--depends-on", "u"], ["submit", "T-1", "app", "t", "d.md", "--depends-on", "u"]),
    ("refine", ["questions", "T-1"], ["ask", "T-1"]),
    ("refine", ["answers", "T-1"], ["resume", "T-1"]),
    ("refine", ["answer", "T-1", "{}"], ["answer", "T-1", "{}"]),
]


@pytest.mark.parametrize("script,old,new", CASES)
def test_happy_old_arguments_become_the_new_verb(script, old, new):
    assert shims.translate(script, old) == new


@pytest.mark.parametrize("script,args", [
    ("job", []), ("job", ["bogus"]), ("job", ["phase", "T-1"]), ("dash", ["note", "T-1"]),
    ("dash", ["message"]), ("gate", ["T-1"]), ("check", []), ("run", []), ("run", ["agent", "T-1"]), ("run", ["bogus", "T-1"]),
    ("run", ["check"]), ("run", ["check", "--weird"]), ("profile", ["bogus"]), ("profile", ["new"]), ("pack", []),
    ("pack", ["init"]), ("cfg", ["label", "x"]), ("setup", ["--bogus"]), ("jira-todos", ["--bogus"]), ("log-download", ["abc"]),
    ("log-download", ["--abc", "x"]), ("recheck", []), ("submit", ["T-1", "app"]), ("worktree", ["create", "T-1"]), ("worktree", []), ("refine", ["questions"]), ("refine", ["answer", "T-1"]),
])
def test_usage_unknown_forms_are_refused(script, args):
    with pytest.raises(UsageError):
        shims.translate(script, args)


def test_usage_unknown_script(cli):
    r = cli.python("shim", "nope", "x")
    assert r.rc == 2


def test_happy_the_script_files_run_the_python_commands(sandbox):
    env = sandbox.env
    run = lambda *a: subprocess.run([str(ROOT / "bin" / a[0]), *a[1:]], env=env, capture_output=True, text=True)
    assert run("job.sh", "init", "S-1").returncode == 0
    assert sandbox.state("S-1")["phase"] == "fetch"
    assert run("job.sh", "phase", "S-1", "build", "n").returncode == 0
    assert sandbox.state("S-1")["phase"] == "build"
    assert run("dash.sh", "request", "S-1", "a", "d").stdout.strip() == "1"
    assert run("dash.sh", "decisions", "--pending").stdout.count('"id":1') == 1
    assert run("dash.sh", "decide", "1", "approved").returncode == 0


def test_error_a_bad_old_call_exits_with_usage(sandbox):
    r = subprocess.run([str(ROOT / "bin" / "job.sh"), "bogus"], env=sandbox.env, capture_output=True, text=True)
    assert r.returncode == 2 and "unrecognized arguments" in r.stderr


def test_happy_an_agent_still_cannot_decide_through_the_old_name(sandbox):
    sandbox.make_job("S-1")
    subprocess.run([str(ROOT / "bin" / "dash.sh"), "request", "S-1", "a", "d"], env=sandbox.env)
    r = subprocess.run([str(ROOT / "bin" / "dash.sh"), "decide", "1", "approved"],
                       env=dict(sandbox.env, FACTORY_AGENT="1"), capture_output=True, text=True)
    assert r.returncode == 1 and "owner's action" in r.stderr
