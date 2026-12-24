"""factory verify: checks on a job's changes before review."""
import sys
from pathlib import Path

import pytest
from conftest import CONFIG, git

from factory.core.verify import NO_REGISTRY, PROJECT_VARS


def setup(sandbox, repos, files=None, config_extra=""):
    """A job whose worktree has `files` committed on main, then a branch."""
    clone, seed = repos.plain_clone("app")
    for name, text in (files or {"zuul.d/base.yaml": "a: 1\nb:\n  - x\n"}).items():
        path = clone / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text)
    git("add", "-A", cwd=clone)
    git("commit", "-q", "-m", "base files", cwd=clone)
    sandbox.write_config(CONFIG.split("repos:")[0] + "repos:\n  - {name: app" + config_extra + "}\n")
    sandbox.make_job("T-1")
    wt = sandbox.job("T-1") / "worktrees" / "app"
    git("worktree", "add", "-q", "-b", "factory/T-1", wt, "main", cwd=clone)
    return wt


def commit(wt, files, message="change"):
    for name, text in files.items():
        (wt / name).parent.mkdir(parents=True, exist_ok=True)
        (wt / name).write_text(text)
    git("add", "-A", cwd=wt)
    git("commit", "-q", "-m", message, cwd=wt)


def test_usage_needs_ticket_and_repo(cli):
    assert cli.python("verify").rc == 2
    assert cli.python("verify", "T-1").rc == 2


def test_happy_no_changed_yaml_passes(cli, sandbox, repos):
    wt = setup(sandbox, repos)
    commit(wt, {"README.md": "hi\n"})
    r = cli.python("verify", "T-1", "app")
    assert r.rc == 0 and r.out.splitlines() == ["no changed YAML files", "GATE: PASS"]


def test_happy_a_clean_yaml_change_passes(cli, sandbox, repos):
    wt = setup(sandbox, repos)
    commit(wt, {"zuul.d/base.yaml": "a: 2\nb:\n  - x\n  - y\n"})
    r = cli.python("verify", "T-1", "app")
    assert r.rc == 0
    assert "== parsing 1 changed YAML file(s)" in r.out and "  parse ok: zuul.d/base.yaml" in r.out
    assert r.out.rstrip().endswith("GATE: PASS")


def test_error_broken_yaml_fails_the_gate(cli, sandbox, repos):
    wt = setup(sandbox, repos)
    commit(wt, {"zuul.d/base.yaml": "a: {unclosed\n"})
    r = cli.python("verify", "T-1", "app")
    assert r.rc == 1 and "  PARSE FAIL: zuul.d/base.yaml" in r.out and r.out.rstrip().endswith("GATE: FAIL")


def test_happy_the_base_can_be_set_by_the_environment(cli, sandbox, repos):
    wt = setup(sandbox, repos)
    commit(wt, {"a.yaml": "x: 1\n"}, "first")
    commit(wt, {"b.yaml": "y: 2\n"}, "second")
    r = cli.python("verify", "T-1", "app", env={"GATE_BASE": "HEAD~1"})
    assert "parsing 1 changed" in r.out and "b.yaml" in r.out and "a.yaml" not in r.out


YAMLLINT = pytest.mark.skipif(
    not __import__("shutil").which("yamllint", path=__import__("os").path.dirname(__import__("sys").executable)
                                   + __import__("os").pathsep + __import__("os").environ.get("PATH", "")),
    reason="yamllint is not installed")


@YAMLLINT
def test_happy_lint_findings_on_lines_we_did_not_touch_are_not_ours(cli, sandbox, repos):
    wt = setup(sandbox, repos, files={".yamllint": "rules:\n  trailing-spaces: enable\n",
                                      "old.yaml": "a: 1   \nb: 2\n"})
    commit(wt, {"old.yaml": "a: 1   \nb: 3\n"})  # line 1 has the old problem, line 2 is ours and clean
    r = cli.python("verify", "T-1", "app")
    assert r.rc == 0 and "pre-existing findings only: old.yaml" in r.out and "NEW:" not in r.out


@YAMLLINT
def test_error_a_lint_error_on_a_line_we_wrote_fails(cli, sandbox, repos):
    wt = setup(sandbox, repos, files={".yamllint": "rules:\n  trailing-spaces: enable\n", "ok.yaml": "a: 1\n"})
    commit(wt, {"ok.yaml": "a: 1\nb: 2   \nc: 3\n"})
    r = cli.python("verify", "T-1", "app")
    assert r.rc == 1 and "  NEW: " in r.out and "trailing-spaces" in r.out


@YAMLLINT
def test_error_every_line_of_a_multi_line_change_counts(cli, sandbox, repos):
    wt = setup(sandbox, repos, files={".yamllint": "rules:\n  trailing-spaces: enable\n", "ok.yaml": "a: 1\n"})
    commit(wt, {"ok.yaml": "a: 1\nb: 2\nc: 3\nd: 4   \n"})  # the bad line is the 3rd added
    r = cli.python("verify", "T-1", "app")
    assert r.rc == 1 and "NEW:" in r.out


def test_happy_a_passing_repo_check(cli, sandbox, repos):
    wt = setup(sandbox, repos, config_extra=', checks: ["true"]')
    commit(wt, {"README.md": "x\n"})
    r = cli.python("verify", "T-1", "app")
    assert r.rc == 0 and "  running: true" in r.out and "  pass: true" in r.out


def test_happy_a_missing_tool_is_skipped(cli, sandbox, repos):
    wt = setup(sandbox, repos, config_extra=', checks: ["no-such-tool-xyz --go"]')
    commit(wt, {"README.md": "x\n"})
    r = cli.python("verify", "T-1", "app")
    assert r.rc == 0 and "SKIP (tool 'no-such-tool-xyz' not installed on this machine)" in r.out


def test_error_a_check_that_names_our_file_fails(cli, sandbox, repos, tmp_path):
    check = tmp_path / "check.sh"
    check.write_text("#!/usr/bin/env bash\necho 'src/mine.txt:3 broken'\necho 'other.txt:1 old'\nexit 1\n")
    check.chmod(0o755)
    wt = setup(sandbox, repos, config_extra=f', checks: ["{check}"]')
    commit(wt, {"src/mine.txt": "x\n"})
    r = cli.python("verify", "T-1", "app")
    assert r.rc == 1 and "CHECK FAIL (findings in our changed files)" in r.out
    assert "    src/mine.txt:3 broken" in r.out and "other.txt:1 old" not in r.out


def test_error_the_reason_is_shown_with_the_lines_that_name_our_file(cli, sandbox, repos, tmp_path):
    # seen on a real job: the builder got only the places in its test file, never the error itself
    check = tmp_path / "check.sh"
    check.write_text("#!/usr/bin/env bash\ncat <<'END'\n"
                     "tests/test_new.py:85: in head\n    return git(where)\n"
                     "/usr/lib/python3.12/subprocess.py:1955: in _execute_child\n    raise child_exception\n"
                     "E   FileNotFoundError: [Errno 2] No such file or directory: 'repos/app'\n"
                     "FAILED tests/test_new.py::test_a_missing_folder\nEND\nexit 1\n")
    check.chmod(0o755)
    wt = setup(sandbox, repos, config_extra=f', checks: ["{check}"]')
    commit(wt, {"tests/test_new.py": "x\n"})
    r = cli.python("verify", "T-1", "app")
    assert r.rc == 1 and "CHECK FAIL (findings in our changed files)" in r.out
    assert "    tests/test_new.py:85: in head" in r.out and "    FAILED tests/test_new.py::test_a_missing_folder" in r.out
    assert "E   FileNotFoundError: [Errno 2] No such file or directory: 'repos/app'" in r.out
    assert r.out.count("tests/test_new.py:85") == 1, "each line once"


@pytest.mark.parametrize("ours,said,shown", [
    ("api.h", "In file included from other.c:1:\napi.h:3:5: note: declared here\n"
              "other.c:10:5: error: too few arguments to function 'open_it'",
     "    other.c:10:5: error: too few arguments to function 'open_it'"),
    ("a.go", "# example.com/app\n./a.go:4:2: declared and not used: x\n./b.go:12:5: undefined: Foo",
     "  and 1 line(s) about files this change does not touch: ./b.go"),
])
def test_error_what_the_change_breaks_in_another_file_is_said(cli, sandbox, repos, tmp_path, ours, said, shown):
    check = tmp_path / "check.sh"
    check.write_text(f"#!/usr/bin/env bash\ncat <<'END'\n{said}\nEND\nexit 1\n")
    check.chmod(0o755)
    wt = setup(sandbox, repos, config_extra=f', checks: ["{check}"]')
    commit(wt, {ours: "x\n"})
    r = cli.python("verify", "T-1", "app")
    assert r.rc == 1 and "CHECK FAIL (findings in our changed files)" in r.out
    assert shown in r.out.splitlines()


def test_happy_a_failure_that_does_not_name_our_files_is_pre_existing(cli, sandbox, repos, tmp_path):
    check = tmp_path / "check.sh"
    check.write_text("#!/usr/bin/env bash\necho 'elsewhere.txt:1 broken'\nexit 1\n")
    check.chmod(0o755)
    wt = setup(sandbox, repos, config_extra=f', checks: ["{check}"]')
    commit(wt, {"mine.txt": "x\n"})
    r = cli.python("verify", "T-1", "app")
    assert r.rc == 0 and "PRE-EXISTING FAILURE" in r.out and r.out.rstrip().endswith("GATE: PASS")


def left_behind(sandbox):
    return (sandbox.job("T-1") / "gate-base").exists()


def test_error_a_failure_that_names_no_file_of_ours_still_blocks_when_the_base_passes(cli, sandbox, repos):
    # like this repository's own bash suite, which prints a test's name and FAIL, never a file
    wt = setup(sandbox, repos, files={"value": "good\n"},
               config_extra=', checks: ["echo running; grep -q good value || { echo issues can be filed FAIL; exit 1; }"]')
    commit(wt, {"value": "bad\n"})
    r = cli.python("verify", "T-1", "app")
    assert r.rc == 1 and "CHECK FAIL (not known to fail without this change)" in r.out
    assert "    issues can be filed FAIL" in r.out          # the builder is told what failed
    assert "PRE-EXISTING" not in r.out and r.out.rstrip().endswith("GATE: FAIL")
    assert not left_behind(sandbox)


def test_error_the_failed_test_is_named_however_much_is_printed_after_it(cli, sandbox, repos):
    # the name goes to stdout, the reason to stderr, and later tests print a lot on both
    script = ("#!/usr/bin/env bash\n"
              "grep -q good value && exit 0\n"
              "for i in $(seq 200); do echo \"early $i ok\"; done\n"
              "echo '  the reply is posted FAIL'; echo '    wanted [1] got [0]' >&2\n"
              "for i in $(seq 200); do echo \"later $i ok\"; echo \"noise $i\" >&2; done\n"
              "echo '== results: 400/401 passed'; exit 1\n")
    wt = setup(sandbox, repos, files={"value": "good\n", "suite.sh": script}, config_extra=', checks: ["bash suite.sh"]')
    commit(wt, {"value": "bad\n"})
    r = cli.python("verify", "T-1", "app")
    lines = [ln.strip() for ln in r.out.splitlines()]
    at = lines.index("the reply is posted FAIL")
    assert r.rc == 1 and lines[at + 1] == "wanted [1] got [0]"          # with its reason, in the order written
    assert "== results: 400/401 passed" in lines and "early 5 ok" not in lines and "later 50 ok" not in lines


def test_edge_the_base_is_compared_with_uncommitted_edits_too(cli, sandbox, repos):
    # the builder's edits are only staged when the gate runs
    wt = setup(sandbox, repos, files={"value": "good\n"}, config_extra=', checks: ["grep -q good value"]')
    (wt / "value").write_text("bad\n")
    git("add", "-A", cwd=wt)
    r = cli.python("verify", "T-1", "app")
    assert r.rc == 1 and "CHECK FAIL" in r.out
    assert (wt / "value").read_text() == "bad\n" and git("status", "--porcelain", cwd=wt).strip() == "M  value"


def test_happy_a_failure_the_base_has_too_shows_what_only_our_run_says(cli, sandbox, repos):
    wt = setup(sandbox, repos, files={"value": "good\n"},
               config_extra=', checks: ["echo old one FAIL in $$ ms; grep -q good value || echo new one FAIL; exit 1"]')
    commit(wt, {"value": "bad\n"})
    r = cli.python("verify", "T-1", "app")
    assert r.rc == 0 and "PRE-EXISTING FAILURE (it fails on the base commit too)" in r.out
    assert "    new one FAIL" in r.out and "old one FAIL" not in r.out.replace("echo old one FAIL", "")
    assert not left_behind(sandbox)


def test_error_a_base_that_cannot_be_checked_out_blocks(cli, sandbox, repos):
    wt = setup(sandbox, repos, config_extra=', checks: ["echo broken; exit 1"]')
    commit(wt, {"mine.txt": "x\n"})
    (sandbox.job("T-1") / "gate-base").write_text("in the way")
    r = cli.python("verify", "T-1", "app")
    assert r.rc == 1 and "CHECK FAIL" in r.out and "could not run it on the base commit" in r.out
    assert "Traceback" not in r.err


def test_edge_a_base_worktree_left_by_a_killed_run_is_replaced(cli, sandbox, repos):
    wt = setup(sandbox, repos, files={"value": "good\n"}, config_extra=', checks: ["grep -q good value"]')
    git("worktree", "add", "-q", "--detach", sandbox.job("T-1") / "gate-base" / "app", "HEAD", cwd=wt)
    commit(wt, {"value": "bad\n"})
    r = cli.python("verify", "T-1", "app")
    assert r.rc == 1 and "could not run it" not in r.out and not left_behind(sandbox)


def test_happy_the_base_comparison_runs_in_the_sandbox_too(cli, sandbox, repos, tmp_path):
    box = recording_launcher(tmp_path)
    wt = setup(sandbox, repos, files={"value": "good\n"}, config_extra=', checks: ["grep -q good value"]')
    commit(wt, {"value": "bad\n"})
    r = cli.python("verify", "T-1", "app", env={"FACTORY_AGENT_LAUNCHER": str(box)})
    called = (tmp_path / "called").read_text().splitlines()
    assert r.rc == 1 and called[0].endswith("/gate-base/app") and called[-1] == "grep -q good value"


def test_happy_a_file_named_only_in_debug_output_does_not_make_the_failure_ours(cli, sandbox, repos, tmp_path):
    check = tmp_path / "noisy"
    check.write_text('#!/usr/bin/env bash\nprintf "\\033[0;34mINFO    \\033[0m checking mine.txt\\n'
                     'DEBUG    Examining mine.txt\\nother.yaml:1 broken\\n"; exit 1\n')
    check.chmod(0o755)
    wt = setup(sandbox, repos, config_extra=f', checks: ["{check}"]')
    commit(wt, {"mine.txt": "x\n"})
    r = cli.python("verify", "T-1", "app")
    assert "PRE-EXISTING FAILURE" in r.out and r.out.rstrip().endswith("GATE: PASS")


def test_error_no_worktree(cli, sandbox):
    sandbox.make_job("T-1")
    r = cli.python("verify", "T-1", "app")
    assert r.rc == 1 and r.err.strip() == "no worktree for app (job T-1)"


def test_parity_with_the_script(cli, sandbox, repos):
    wt = setup(sandbox, repos)
    commit(wt, {"zuul.d/base.yaml": "a: 2\n"})
    a, b = cli.legacy("verify", "T-1", "app"), cli.python("verify", "T-1", "app")
    assert (a.rc, a.out.splitlines()[-1]) == (b.rc, b.out.splitlines()[-1])
    assert "parse ok: zuul.d/base.yaml" in a.out and "parse ok: zuul.d/base.yaml" in b.out


# ---- the checks run inside the sandbox launcher, like the agents ----------------------------

def recording_launcher(tmp_path):
    """A stand-in sandbox: it writes down how it was called and from where, drops its own
    options (up to `--`, when there is one), then runs the rest."""
    box = tmp_path / "box"
    box.write_text('#!/usr/bin/env bash\nprintf "%s\\n" "$PWD" "$@" > "$(dirname "$0")/called"\n'
                   'case " $* " in *" -- "*) while [ "$1" != -- ]; do shift; done; shift;; esac\nexec "$@"\n')
    box.chmod(0o755)
    return box


def test_happy_with_a_launcher_each_check_runs_through_it_in_the_worktree(cli, sandbox, repos, tmp_path):
    box = recording_launcher(tmp_path)
    wt = setup(sandbox, repos, config_extra=', checks: ["true --quietly"]')
    commit(wt, {"README.md": "x\n"})
    r = cli.python("verify", "T-1", "app", env={"FACTORY_AGENT_LAUNCHER": f"{box} --net off --"})
    assert r.rc == 0 and "  pass: true --quietly" in r.out
    assert f"  sandboxed: each check runs through the launcher ({box})" in r.out
    # the launcher's own arguments first, then the project's variables taken out and the agent marker, then the check as bash runs it
    called = (tmp_path / "called").read_text().splitlines()
    assert Path(called[0]).resolve() == wt.resolve()
    unset = [x for name in PROJECT_VARS for x in ("-u", name)]
    assert called[1:] == ["--net", "off", "--", "env", *unset, NO_REGISTRY, "FACTORY_AGENT=1", "bash", "-c", "true --quietly"]


def test_happy_with_a_launcher_a_failing_check_is_still_judged_by_its_output(cli, sandbox, repos, tmp_path):
    box = recording_launcher(tmp_path)
    wt = setup(sandbox, repos, config_extra=', checks: ["echo mine.txt:1 broken; exit 1"]')
    commit(wt, {"mine.txt": "x\n"})
    r = cli.python("verify", "T-1", "app", env={"FACTORY_AGENT_LAUNCHER": str(box)})
    assert r.rc == 1 and "CHECK FAIL (findings in our changed files)" in r.out and "mine.txt:1 broken" in r.out


def test_edge_with_a_launcher_a_tool_missing_on_the_host_is_not_skipped(cli, sandbox, repos, tmp_path):
    # what is installed on this machine says nothing about the sandbox: the check is tried there
    box = recording_launcher(tmp_path)
    wt = setup(sandbox, repos, config_extra=', checks: ["no-such-tool-xyz --go"]')
    commit(wt, {"README.md": "x\n"})
    r = cli.python("verify", "T-1", "app", env={"FACTORY_AGENT_LAUNCHER": str(box)})
    assert "SKIP" not in r.out and "  running: no-such-tool-xyz --go" in r.out
    assert (tmp_path / "called").read_text().splitlines()[-1] == "no-such-tool-xyz --go"


def test_happy_without_a_launcher_checks_run_directly_and_the_gate_says_so(cli, sandbox, repos, tmp_path):
    seen = tmp_path / "seen"
    wt = setup(sandbox, repos, config_extra=f', checks: ["printenv FACTORY_AGENT > {seen} || true"]')
    commit(wt, {"README.md": "x\n"})
    r = cli.python("verify", "T-1", "app", env={"FACTORY_AGENT_LAUNCHER": ""})
    assert r.rc == 0 and "  NOT SANDBOXED: no launcher is set, so the checks run on this machine as you" in r.out
    assert seen.read_text() == "1\n"   # marked as an agent's, as in a sandbox: `factory decide` refuses it


def test_error_a_launcher_that_is_not_installed_says_which_and_runs_nothing(cli, sandbox, repos, tmp_path):
    wt = setup(sandbox, repos, config_extra=f', checks: ["touch {tmp_path}/ran"]')
    commit(wt, {"README.md": "x\n"})
    r = cli.python("verify", "T-1", "app", env={"FACTORY_AGENT_LAUNCHER": "nosuchbox-xyz --"})
    assert r.rc == 1 and "could not start nosuchbox-xyz to run the checks" in r.err
    assert "Traceback" not in r.err and not (tmp_path / "ran").exists()


def test_error_a_launcher_with_an_open_quote_is_refused_before_any_check_runs(cli, sandbox, repos, tmp_path):
    wt = setup(sandbox, repos, config_extra=f', checks: ["touch {tmp_path}/ran"]')
    commit(wt, {"README.md": "x\n"})
    r = cli.python("verify", "T-1", "app", env={"FACTORY_AGENT_LAUNCHER": "box 'oops"})
    assert r.rc == 1 and "agent launcher is not a valid command line" in r.err
    assert not (tmp_path / "ran").exists()


def test_error_required_sandboxing_without_a_launcher_refuses_to_run_the_checks(cli, sandbox, repos, tmp_path):
    wt = setup(sandbox, repos, config_extra=f', checks: ["touch {tmp_path}/ran"]')
    sandbox.write_config("agent:\n  sandbox_checks: required\n" + Path(sandbox.env["FACTORY_CONFIG"]).read_text())
    commit(wt, {"README.md": "x\n"})
    r = cli.python("verify", "T-1", "app", env={"FACTORY_AGENT_LAUNCHER": ""})
    assert r.rc == 1 and "agent.sandbox_checks is 'required' but no launcher is set" in r.err
    assert not (tmp_path / "ran").exists()


def test_happy_required_sandboxing_with_a_launcher_runs_the_checks(cli, sandbox, repos, tmp_path):
    box = recording_launcher(tmp_path)
    wt = setup(sandbox, repos, config_extra=', checks: ["true"]')
    sandbox.write_config("agent:\n  sandbox_checks: required\n" + Path(sandbox.env["FACTORY_CONFIG"]).read_text())
    commit(wt, {"README.md": "x\n"})
    r = cli.python("verify", "T-1", "app", env={"FACTORY_AGENT_LAUNCHER": str(box)})
    assert r.rc == 0 and "  pass: true" in r.out


def test_error_a_launcher_that_starts_but_cannot_run_a_command_in_the_worktree_stops_the_gate(cli, sandbox, repos, tmp_path):
    # e.g. a sandbox with no bash, or one that starts somewhere else: every check would fail without
    # naming our files, and the gate would pass having checked nothing
    box = tmp_path / "deadbox"
    box.write_text("#!/usr/bin/env bash\necho 'no sandbox configured' >&2\nexit 3\n")
    box.chmod(0o755)
    wt = setup(sandbox, repos, config_extra=f', checks: ["touch {tmp_path}/ran"]')
    commit(wt, {"README.md": "x\n"})
    r = cli.python("verify", "T-1", "app", env={"FACTORY_AGENT_LAUNCHER": str(box)})
    assert r.rc == 1 and "GATE: PASS" not in r.out and "Traceback" not in r.err
    assert "could not run a command in the job's worktree (exit 3): no sandbox configured" in r.err
    assert not (tmp_path / "ran").exists()


# ---- whose failure: Swift Testing names a file without its folder -------------------------

def test_error_a_failure_at_our_file_name_and_line_fails_even_without_its_folder(cli, sandbox, repos, tmp_path):
    check = tmp_path / "swifty"
    check.write_text("#!/usr/bin/env bash\n"
                     "echo '✘ Test writesHome() recorded an issue at AgentTests.swift:5:2: Caught error'\nexit 1\n")
    check.chmod(0o755)
    wt = setup(sandbox, repos, config_extra=f', checks: ["{check}"]')
    commit(wt, {"Tests/CoreTests/AgentTests.swift": "x\n"})
    r = cli.python("verify", "T-1", "app")
    assert r.rc == 1 and "CHECK FAIL (findings in our changed files)" in r.out
    assert "recorded an issue at AgentTests.swift:5:2" in r.out


def test_edge_our_bare_file_name_without_a_line_number_is_not_enough(cli, sandbox, repos, tmp_path):
    # a common name turns up in all sorts of output; only `name:line` points at a finding
    check = tmp_path / "chatty"
    check.write_text("#!/usr/bin/env bash\necho 'see README.md for help'\necho 'OtherREADME.md:3 broken'\nexit 1\n")
    check.chmod(0o755)
    wt = setup(sandbox, repos, config_extra=f', checks: ["{check}"]')
    commit(wt, {"docs/README.md": "x\n"})
    r = cli.python("verify", "T-1", "app")
    assert r.rc == 0 and "PRE-EXISTING FAILURE" in r.out


# ---- a launcher for the checks alone ---------------------------------------------------------

def test_happy_the_checks_can_have_a_launcher_of_their_own(cli, sandbox, repos, tmp_path):
    box = recording_launcher(tmp_path)
    wt = setup(sandbox, repos, config_extra=', checks: ["true"]')
    commit(wt, {"README.md": "x\n"})
    r = cli.python("verify", "T-1", "app", env={"FACTORY_AGENT_LAUNCHER": "nosuchbox-xyz --",
                                                "FACTORY_CHECKS_LAUNCHER": str(box)})
    assert r.rc == 0 and f"  sandboxed: each check runs through the launcher ({box})" in r.out


def test_happy_the_checks_launcher_can_come_from_the_project_config(cli, sandbox, repos, tmp_path):
    box = recording_launcher(tmp_path)
    wt = setup(sandbox, repos, config_extra=', checks: ["true"]')
    sandbox.write_config(f"agent:\n  checks_launcher: {box} --\n" + Path(sandbox.env["FACTORY_CONFIG"]).read_text())
    commit(wt, {"README.md": "x\n"})
    r = cli.python("verify", "T-1", "app")
    assert r.rc == 0 and "  pass: true" in r.out
    assert (tmp_path / "called").read_text().splitlines()[1:3] == ["--", "env"]


# ---- a check never sees which project the factory works on --------------------------------------

SEES = 'echo \\"dir=$FACTORY_DIR project=$FACTORY_PROJECT config=$FACTORY_CONFIG jobs=$JOBS_DIR research=$RESEARCH_DIR.\\"'


@pytest.mark.parametrize("boxed", [False, True])
def test_edge_a_check_does_not_get_the_projects_variables(cli, sandbox, repos, tmp_path, boxed):
    seen = tmp_path / "seen"
    wt = setup(sandbox, repos, config_extra=f', checks: ["{SEES} > {seen}"]')
    commit(wt, {"README.md": "x\n"})
    env = {"RESEARCH_DIR": str(tmp_path)}
    if boxed:
        env["FACTORY_CHECKS_LAUNCHER"] = str(recording_launcher(tmp_path))
    r = cli.python("verify", "T-1", "app", env=env)
    assert r.rc == 0, r.out + r.err
    assert seen.read_text() == "dir= project= config= jobs= research=.\n"


@pytest.mark.parametrize("boxed", [False, True])
def test_edge_a_check_does_not_get_the_boards_settings(cli, sandbox, repos, tmp_path, boxed):
    # the hub starts a board with these; the checks of a job run from that board failed because of them
    seen = tmp_path / "seen"
    says = 'echo \\"port=$FACTORY_PORT hub=$FACTORY_HUB_PORT quiet=$FACTORY_DASH_NO_OPEN.\\"'
    wt = setup(sandbox, repos, config_extra=f', checks: ["{says} > {seen}"]')
    commit(wt, {"README.md": "x\n"})
    env = {"FACTORY_PORT": "8766", "FACTORY_HUB_PORT": "8760", "FACTORY_DASH_NO_OPEN": "1"}
    if boxed:
        env["FACTORY_CHECKS_LAUNCHER"] = str(recording_launcher(tmp_path))
    r = cli.python("verify", "T-1", "app", env=env)
    assert r.rc == 0, r.out + r.err
    assert seen.read_text() == "port= hub= quiet=.\n"


def test_error_a_check_that_runs_the_factory_does_not_land_in_the_real_project(cli, sandbox, repos, tmp_path):
    # the worktree is inside the registered project, as every job's is: a check that runs the factory
    # (its own test suite does) must not take that project for its own
    seen = tmp_path / "seen"
    where = tmp_path / "where.py"
    where.write_text("from factory.core import paths\nprint(paths.project_source()[1])\n")
    source = Path(__file__).resolve().parents[2] / "src"
    wt = setup(sandbox, repos, config_extra=f', checks: ["env PYTHONPATH={source} {sys.executable} {where} > {seen}"]')
    commit(wt, {"README.md": "x\n"})
    registry = tmp_path / "projects.yaml"
    registry.write_text(f"projects:\n  real: {wt.parents[3]}\n")
    r = cli.python("verify", "T-1", "app", env={"FACTORY_PROJECTS_FILE": str(registry)})
    assert r.rc == 0, r.out + r.err
    assert seen.read_text() == "engine\n"
