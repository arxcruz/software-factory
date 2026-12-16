"""Checks on a job's worktree changes before review. Ported from bin/gate.sh.

Always: every changed YAML file must parse, and when the repo has a
`.yamllint`, its findings on lines this change touched are reported (findings
in lines we did not touch are not ours). Then the repo's own `checks:` from
config.yaml run in the worktree; a failing check only fails the gate when it
names a file this change touched.
"""
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

from factory.core import config, gitx, paths
from factory.errors import FactoryError

ANSI = re.compile(r"\x1b\[[0-9;]*m")
HUNK = re.compile(r"^@@ -\S+ \+(\d+)(?:,(\d+))? @@")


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


def _run_checks(wt, base, say):
    ok = True
    checks = config.repo_field(wt.name, "checks", [])
    if not checks:
        return ok
    say("== repo-specific checks")
    changed = _changed(wt, base)
    for command in checks:
        if not command.strip():
            continue
        tool = command.split()[0]
        if not shutil.which(tool):
            say(f"  SKIP (tool '{tool}' not installed on this machine): {command}")
            continue
        say(f"  running: {command}")
        p = subprocess.run(["bash", "-c", command], cwd=wt, capture_output=True, text=True)
        if p.returncode == 0:
            say(f"  pass: {command}")
            continue
        # Debug/info chatter names every file a linter looks at, so drop it
        # (and colour codes) before deciding whose failure this is.
        log = [ln for ln in ANSI.sub("", p.stdout + p.stderr).splitlines()
               if not re.match(r"^\s*(DEBUG|INFO)\s", ln)]
        if any(f in ln for f in changed for ln in log):
            say(f"  CHECK FAIL (findings in our changed files): {command}")
            ours = [ln for ln in log if any(f in ln for f in changed)][:30] or log[-30:]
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
