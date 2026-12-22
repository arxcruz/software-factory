"""Checks on a job's worktree changes before review. Ported from bin/gate.sh.

Always: every changed YAML file must parse, and when the repo has a
`.yamllint`, its findings on lines this change touched are reported (findings
in lines we did not touch are not ours). Then the repo's own `checks:` from
config.yaml run in the worktree; a failing check only fails the gate when it
names a file this change touched.

With a sandbox launcher set (`agent.launcher`, see docs/sandbox.md), each check runs through it,
like an agent does: a builder may have written the tests and scripts a check executes. Without
one the checks run on this machine as the owner, and the gate says so.
"""
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

from factory.core import config, gitx, launcher, paths
from factory.errors import FactoryError

ANSI = re.compile(r"\x1b\[[0-9;]*m")
HUNK = re.compile(r"^@@ -\S+ \+(\d+)(?:,(\d+))? @@")


class ChecksUnrunnable(FactoryError):
    """The checks could not be run at all (a bad or missing launcher, or a refusal to run them
    unsandboxed): a setup problem for the owner, not something another edit can fix."""


def _names_ours(changed):
    """A test of whether a line of check output names one of `changed`: by its path, or by its bare
    file name with a line number (`Foo.swift:5`), as Swift Testing and others print it. A bare name
    alone is not enough: `README.md` turns up everywhere."""
    bare = {Path(f).name for f in changed}
    at = re.compile(r"(?:^|[\s/(\[\"'])(" + "|".join(re.escape(b) for b in sorted(bare)) + r"):\d") if bare else None
    return lambda ln: any(f in ln for f in changed) or bool(at and at.search(ln))


def unsandboxed_note(repo):
    """' (not sandboxed: on this machine as you)' when `repo` has checks and they would run
    without a launcher, for the board's progress line; '' otherwise (a bad launcher is reported
    by the run itself)."""
    try:
        if launcher.checks_command() or not config.repo_field(repo, "checks", []):
            return ""
    except FactoryError:
        return ""
    return " (not sandboxed: on this machine as you)"


def _changed(wt, base, *patterns):
    p = gitx.git(wt, "diff", "--name-only", "--diff-filter=ACMR", base, "--", *patterns, check=False)
    return [x for x in p.stdout.splitlines() if x]


def touched_lines(wt, base, path):
    """Line numbers of `path` this change added or modified."""
    lines = set()
    for line in gitx.git(wt, "diff", "-U0", base, "--", path, check=False).stdout.splitlines():
        m = HUNK.match(line)
        if m:
            start, count = int(m.group(1)), int(m.group(2) if m.group(2) is not None else 1)
            lines.update(range(start, start + count))
    return lines


def _yamllint(wt, file):
    """yamllint's findings for one file ('' when clean or yamllint is missing)."""
    exe = shutil.which("yamllint", path=str(Path(sys.executable).parent) + os.pathsep + os.environ.get("PATH", ""))
    if not exe:
        return None
    p = subprocess.run([exe, "-f", "parsable", "-c", ".yamllint", file], cwd=wt, capture_output=True, text=True)
    return p.stdout.strip()


def _parse(wt, file, say):
    import yaml
    try:
        with open(Path(wt) / file) as f:
            yaml.safe_load(f)
    except (yaml.YAMLError, OSError) as e:
        say(f"  PARSE FAIL: {file}")
        say("    " + str(e).replace("\n", "\n    "))
        return False
    say(f"  parse ok: {file}")
    return True


def _lint(wt, base, files, say):
    ok = True
    say(f"== yamllint (repo config, changed files only; base: {base})")
    for f in files:
        out = _yamllint(wt, f)
        if out is None:
            say(f"  SKIP (yamllint is not installed): {f}")
            continue
        if not out:
            say(f"  clean: {f}")
            continue
        touched = touched_lines(wt, base, f)
        new_error = False
        for line in out.splitlines():
            m = re.match(r"^[^:]+:(\d+)", line)
            if m and int(m.group(1)) in touched:
                say(f"  NEW: {line}")
                new_error = new_error or "error" in line
        if new_error:
            ok = False
        else:
            say(f"  pre-existing findings only: {f}")
    return ok


def _in_sandbox(wrapper, wt, command):
    # the agent marker too: code a builder wrote must not pass for the owner
    argv = [*wrapper, "env", "FACTORY_AGENT=1", "bash", "-c", command]
    try:
        return subprocess.run(argv, cwd=wt, capture_output=True, text=True)
    except OSError as e:
        raise ChecksUnrunnable(f"could not start {argv[0]} to run the checks: {e}")


def _probe(wrapper, wt):
    """A launcher that starts but cannot run bash in the worktree would make every check fail
    without naming our files, so the gate would pass having checked nothing: refuse instead."""
    p = _in_sandbox(wrapper, wt, "test -e .git")
    if p.returncode != 0:
        said = " ".join(ANSI.sub("", p.stdout + p.stderr).split())[-300:]
        raise ChecksUnrunnable(f"the checks launcher ({wrapper[0]}) could not run a command in the job's "
                               f"worktree (exit {p.returncode}){': ' + said if said else ''}")


def _run_checks(wt, base, say):
    ok = True
    checks = config.repo_field(wt.name, "checks", [])
    if not checks:
        return ok
    say("== repo-specific checks")
    try:
        wrapper = launcher.checks_command()
    except FactoryError as e:
        raise ChecksUnrunnable(str(e))
    if wrapper:
        _probe(wrapper, wt)
        say(f"  sandboxed: each check runs through the launcher ({wrapper[0]})")
    elif launcher.checks_must_be_sandboxed():
        raise ChecksUnrunnable("refusing to run the repository's checks: agent.sandbox_checks is "
                               "'required' but no launcher is set (see docs/sandbox.md)")
    else:
        say("  NOT SANDBOXED: no launcher is set, so the checks run on this machine as you")
    names_ours = _names_ours(_changed(wt, base))
    for command in checks:
        if not command.strip():
            continue
        tool = command.split()[0]
        # The host's PATH says nothing about what is installed inside the sandbox.
        if not wrapper and not shutil.which(tool):
            say(f"  SKIP (tool '{tool}' not installed on this machine): {command}")
            continue
        say(f"  running: {command}")
        if wrapper:
            p = _in_sandbox(wrapper, wt, command)
        else:
            p = subprocess.run(["bash", "-c", command], cwd=wt, capture_output=True, text=True)
        if p.returncode == 0:
            say(f"  pass: {command}")
            continue
        # Debug/info chatter names every file a linter looks at, so drop it
        # (and colour codes) before deciding whose failure this is.
        log = [ln for ln in ANSI.sub("", p.stdout + p.stderr).splitlines()
               if not re.match(r"^\s*(DEBUG|INFO)\s", ln)]
        ours = [ln for ln in log if names_ours(ln)]
        if ours:
            say(f"  CHECK FAIL (findings in our changed files): {command}")
            ours = ours[:30]
            for ln in ours:
                say(f"    {ln}")
            ok = False
        else:
            say("  PRE-EXISTING FAILURE (no findings in our changed files; likely the stack or repo "
                f"baseline): {command}")
    return ok


def run(ticket, repo, say, base=None):
    """Run the gate; returns True when it passes."""
    wt = paths.job_dir(ticket) / "worktrees" / repo
    if not (wt / ".git").exists():
        raise FactoryError(f"no worktree for {repo} (job {ticket})")
    base = base or os.environ.get("GATE_BASE") or gitx.out(
        wt, "merge-base", "HEAD", config.repo_field(repo, "default_branch", "main"))
    ok = True
    changed = _changed(wt, base, "*.yaml", "*.yml")
    if not changed:
        say("no changed YAML files")
    else:
        say(f"== parsing {len(changed)} changed YAML file(s)")
        for f in changed:
            ok = _parse(wt, f, say) and ok
        if (wt / ".yamllint").is_file():
            ok = _lint(wt, base, changed, say) and ok
    ok = _run_checks(wt, base, say) and ok
    say("GATE: PASS" if ok else "GATE: FAIL")
    return ok
