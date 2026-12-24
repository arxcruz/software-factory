"""Checks on a job's worktree changes before review. Ported from bin/gate.sh.

Always: every changed YAML file must parse, and when the repo has a
`.yamllint`, its findings on lines this change touched are reported (findings
in lines we did not touch are not ours). Then the repo's own `checks:` from
config.yaml run in the worktree. A failing check fails the gate, with one way
out: when its output names no file this change touched, the same check is run on
the commit the change started from, and if it fails there too it is not ours.

With a sandbox launcher set (`agent.launcher`, see docs/sandbox.md), each check runs through it,
like an agent does: a builder may have written the tests and scripts a check executes. Without
one the checks run on this machine as the owner, and the gate says so.
"""
import os
import re
import shutil
import subprocess
import sys
from contextlib import contextmanager
from pathlib import Path

from factory.core import config, gitx, launcher, paths
from factory.errors import FactoryError

ANSI = re.compile(r"\x1b\[[0-9;]*m")
PRE_EXISTING = "PRE-EXISTING FAILURE"  # a check that failed and did not block
SHOWN = 30      # lines of a check's output repeated by the gate
SHOWN_FAILURES = 120   # and at most this many around the lines that say what failed
LINE = 300      # a longer line is cut
# How test runners, linters and compilers name what failed. A tool that is not here still gets the end of its output.
FAILURE = re.compile("|".join((
    r"\bFAIL(ED)?\b|\bERROR\b|\bnot ok\b|^E\s",     # pytest, unittest, Go, Cargo, Gradle, Maven, TAP
    r"[✕✖✗✘●]",                                     # Jest, Vitest, node --test
    r"^\s*\d+\)\s+\S",                              # Mocha, RSpec, PHPUnit: the numbered list of failures
    r"^\s*(Failure|Error):|^rspec \S+:\d+",          # Minitest, test-unit, RSpec
    r"^\s*Failed\s+\S|\*\*\*Failed|' failed \(",      # .NET, CTest, Xcode
    r"\berror(:|\[\w+\]|\s+\w+\d+:|  )",             # gcc, clang, rustc, tsc, ESLint
)))
PLACE = re.compile(r"^\s*(\S*\.\w+):\d+(?:[:\s]|$)")       # "path/file.ext:12: ...", as linters and compilers print a finding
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


def sandboxed():
    """True when the checks run through a launcher. One that cannot be read is no sandbox."""
    try:
        return bool(launcher.checks_command())
    except FactoryError:
        return False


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


# Which project the factory is working on. It is the factory's own business: a check that sees it
# (the factory's own test suite does) would work on the project instead of on the code it checks.
# The board's own settings go too (the hub starts every board with "do not open a browser"): a check must give
# the same answer however the board was started.
PROJECT_VARS = ("FACTORY_DIR", "FACTORY_PROJECT", "FACTORY_CONFIG", "JOBS_DIR", "RESEARCH_DIR", "GATE_BASE",
                "FACTORY_PORT", "FACTORY_HUB_PORT", "FACTORY_DASH_NO_OPEN")
# A job's worktree is inside the project's directory, and without the variables above the factory looks for
# the registered project around the current directory: it would find the real one. So a check gets no registry.
NO_REGISTRY = "FACTORY_PROJECTS_FILE=/dev/null"
# Code a builder wrote must not pass for the owner: `factory decide` refuses to run with this set. A guard, not
# a wall: code can unset it, and only a sandbox limits what a check can reach.
AGENT_MARK = "FACTORY_AGENT=1"


def _in_sandbox(wrapper, wt, command):
    # the launcher itself still gets the project's variables; only the check does not
    unset = [x for name in PROJECT_VARS for x in ("-u", name)]
    argv = [*wrapper, "env", *unset, NO_REGISTRY, AGENT_MARK, "bash", "-c", command]
    try:
        return subprocess.run(argv, cwd=wt, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
    except OSError as e:
        raise ChecksUnrunnable(f"could not start {argv[0]} to run the checks: {e}")


def _probe(wrapper, wt):
    """A launcher that starts but cannot run bash in the worktree would make every check fail
    without naming our files, so the gate would pass having checked nothing: refuse instead."""
    p = _in_sandbox(wrapper, wt, "test -e .git")
    if p.returncode != 0:
        said = " ".join(ANSI.sub("", p.stdout).split())[-300:]
        raise ChecksUnrunnable(f"the checks launcher ({wrapper[0]}) could not run a command in the job's "
                               f"worktree (exit {p.returncode}){': ' + said if said else ''}")


def _run_check(wrapper, wt, command):
    if wrapper:
        return _in_sandbox(wrapper, wt, command)
    env = {k: v for k, v in os.environ.items() if k not in PROJECT_VARS}
    env.update(x.split("=") for x in (NO_REGISTRY, AGENT_MARK))
    return subprocess.run(["bash", "-c", command], cwd=wt, env=env, stdout=subprocess.PIPE,
                          stderr=subprocess.STDOUT, text=True)


def _findings(p):
    """The check's output without colours, and without the debug/info chatter that names every
    file a linter looks at. Both streams are read as one, in the order they were written: a runner
    that prints a test's name on one and the reason on the other must not lose the name."""
    return [ln for ln in ANSI.sub("", p.stdout).splitlines()
            if ln.strip() and not re.match(r"^\s*(DEBUG|INFO)\s", ln)]


def _telling(log):
    """The lines of a failed check that help to fix it: the ones that name what failed, each with the line
    before and the two after it, then the end of the output. The builder sees nothing else of the run."""
    end = max(0, len(log) - SHOWN)
    near = sorted({j for i, ln in enumerate(log[:end]) if FAILURE.search(ln)
                   for j in range(max(0, i - 1), min(end, i + 3))})
    if len(near) > SHOWN_FAILURES:      # too many: what failed matters more than the lines around it
        near = [j for j in near if FAILURE.search(log[j])]
    out, last = [], -1
    for j in near[:SHOWN_FAILURES]:
        if j != last + 1:
            out.append("...")
        out.append(log[j])
        last = j
    if len(near) > SHOWN_FAILURES:
        out.append(f"... ({len(near) - SHOWN_FAILURES} more lines about failures)")
    elif end and last != end - 1:
        out.append("...")
    return [ln if len(ln) <= LINE else ln[:LINE] + " [cut]" for ln in out + log[end:]]


@contextmanager
def _base_tree(wt, base):
    """A temporary worktree of `base` inside the job's folder (so a launcher that mounts the
    project sees it too), removed afterwards."""
    tree = wt.parent.parent / "gate-base" / wt.name

    def drop():
        gitx.git(wt, "worktree", "remove", "--force", tree, check=False)
        shutil.rmtree(tree, ignore_errors=True)

    drop()  # one left by a run that was killed
    tree.parent.mkdir(parents=True, exist_ok=True)
    try:
        gitx.git(wt, "worktree", "add", "--force", "--detach", tree, base)
        yield tree
    finally:
        drop()
        try:
            tree.parent.rmdir()
        except OSError:
            pass


def _fails_on_base(wrapper, wt, base, command, log, say):
    """Does `command` fail without this change too? Not being able to tell counts as no."""
    say("  failed without naming our changed files; running it on the base commit to compare")
    try:
        with _base_tree(wt, base) as tree:
            if wrapper:
                _probe(wrapper, tree)
            p = _run_check(wrapper, tree, command)
    except (FactoryError, OSError) as e:
        say(f"  could not run it on the base commit: {e}")
        return False
    if p.returncode == 0:
        return False
    # both fail, maybe not in the same way: show what only our run says (numbers differ every time)
    def shape(ln):
        return re.sub(r"\d+", "0", ln).strip()
    known = {shape(ln) for ln in _findings(p)}
    new = [ln for ln in log if shape(ln) not in known]
    if new:
        say("  it fails on the base commit too, but these lines are only in our run:")
        for ln in new[:SHOWN]:
            say(f"    {ln}")
    return True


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
        p = _run_check(wrapper, wt, command)
        if p.returncode == 0:
            say(f"  pass: {command}")
            continue
        log = _findings(p)
        ours = [ln for ln in log if names_ours(ln)]
        if ours:
            say(f"  CHECK FAIL (findings in our changed files): {command}")
            for ln in ours[:SHOWN]:
                say(f"    {ln if len(ln) <= LINE else ln[:LINE] + ' [cut]'}")
            # a line that names our file is often not the one that says what went wrong
            rest = [ln for ln in log if not names_ours(ln)]
            # a change here can break a file it does not touch, so an error there is shown too; a
            # finding that does not look like an error (an old lint remark) is only counted
            aside = [ln for ln in rest if PLACE.match(ln) and not FAILURE.search(ln)]
            if rest := [ln for ln in rest if ln not in aside]:
                say("  the rest of what the check said (not all of it has to be about this change):")
                for ln in _telling(rest):
                    say(f"    {ln}")
            if aside:
                files = list(dict.fromkeys(PLACE.match(ln).group(1) for ln in aside))
                say(f"  and {len(aside)} line(s) about files this change does not touch: {', '.join(files[:10])}"
                    + (" ..." if len(files) > 10 else ""))
            ok = False
        elif _fails_on_base(wrapper, wt, base, command, log, say):
            say(f"  {PRE_EXISTING} (it fails on the base commit too): {command}")
        else:
            say(f"  CHECK FAIL (not known to fail without this change): {command}")
            for ln in _telling(log):
                say(f"    {ln}")
            ok = False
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
