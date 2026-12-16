"""factory verify: checks on a job's changes before review."""
import pytest
from conftest import CONFIG, git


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


def test_happy_a_failure_that_does_not_name_our_files_is_pre_existing(cli, sandbox, repos, tmp_path):
    check = tmp_path / "check.sh"
    check.write_text("#!/usr/bin/env bash\necho 'elsewhere.txt:1 broken'\nexit 1\n")
    check.chmod(0o755)
    wt = setup(sandbox, repos, config_extra=f', checks: ["{check}"]')
    commit(wt, {"mine.txt": "x\n"})
    r = cli.python("verify", "T-1", "app")
    assert r.rc == 0 and "PRE-EXISTING FAILURE" in r.out and r.out.rstrip().endswith("GATE: PASS")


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
