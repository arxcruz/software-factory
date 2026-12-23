"""A check that failed without blocking is said wherever the owner decides, never only in a log."""
import pytest

from factory import fixer
from factory.core import verify

FAILED = "  PRE-EXISTING FAILURE (it fails on the base commit too): make test"


def gate_says(monkeypatch, *lines, passed=True):
    def run(ticket, repo, say, base=None):
        for line in (*lines, "GATE: PASS" if passed else "GATE: FAIL"):
            say(line)
        return passed
    monkeypatch.setattr(verify, "run", run)


def test_happy_a_clean_gate_says_passed_and_warns_of_nothing(tmp_path, monkeypatch):
    gate_says(monkeypatch, "  pass: make test")
    assert fixer.gate(tmp_path, "app")[0]
    assert fixer.checks_said(tmp_path, "app") == "Checks passed."
    assert fixer.card_warning(tmp_path, ["app"]) == ""


def test_edge_a_failure_that_did_not_block_is_in_the_report_and_on_the_card(tmp_path, monkeypatch):
    gate_says(monkeypatch, "    only ours: boom", FAILED)
    assert fixer.gate(tmp_path, "app")[0]
    said = fixer.checks_said(tmp_path, "app")
    assert "Checks passed" not in said and "1 check(s) FAILED" in said and "only ours: boom" in said
    assert "a check failed on app" in fixer.card_warning(tmp_path, ["lib", "app"])


def test_edge_a_later_clean_run_takes_the_warning_away(tmp_path, monkeypatch):
    gate_says(monkeypatch, FAILED)
    fixer.gate(tmp_path, "app")
    gate_says(monkeypatch, "  pass: make test")
    fixer.gate(tmp_path, "app")
    assert fixer.let_through(tmp_path, "app") == []


def test_edge_the_builders_progress_names_the_failed_check(tmp_path, monkeypatch):
    wt = tmp_path / "wt"
    wt.mkdir()
    (wt / ".git").write_text("gitdir: elsewhere\n")
    monkeypatch.setattr(fixer, "git", lambda path, *a, **k: "a.txt")
    monkeypatch.setattr(fixer, "prompt_for", lambda *a, **k: "")
    monkeypatch.setattr(verify, "unsandboxed_note", lambda repo: "")
    gate_says(monkeypatch, FAILED)
    steps = []
    assert fixer.edit({}, tmp_path, "app", wt, "x", lambda p, w: "done", steps.append) == "done"
    assert steps[-1] == FAILED.strip()


def edit_a_file_the_checks_run(tmp_path, monkeypatch, launcher):
    """The builder edits conftest.py, with this checks launcher. (the steps shown, how often the checks ran)"""
    wt = tmp_path / "wt"
    wt.mkdir()
    (wt / ".git").write_text("gitdir: elsewhere\n")
    monkeypatch.setattr(fixer, "git", lambda path, *a, **k: "tests/conftest.py\na.txt" if "--name-only" in a else "")
    monkeypatch.setattr(fixer, "prompt_for", lambda *a, **k: "")
    monkeypatch.setattr(verify, "unsandboxed_note", lambda repo: "")
    monkeypatch.setenv("FACTORY_CHECKS_LAUNCHER", launcher)
    monkeypatch.delenv("FACTORY_AGENT_LAUNCHER", raising=False)
    ran, steps = [], []
    monkeypatch.setattr(fixer, "gate", lambda *a: ran.append(1) or (True, ""))
    try:
        fixer.edit({}, tmp_path, "app", wt, "x", lambda p, w: "done", steps.append)
    except fixer.FixError as e:
        steps.append(f"{e.signal}: {e}")
    return steps, len(ran)


def test_error_without_a_sandbox_a_change_to_a_file_the_checks_execute_stops_before_they_run(tmp_path, monkeypatch):
    steps, ran = edit_a_file_the_checks_run(tmp_path, monkeypatch, "")
    assert ran == 0 and steps[-1].startswith("risky-edit: the change edits tests/conftest.py, which the checks execute")
    assert "sandbox" in steps[-1]       # the other way out is named


def test_happy_in_a_sandbox_such_a_change_is_checked_and_the_owner_is_told(tmp_path, monkeypatch):
    steps, ran = edit_a_file_the_checks_run(tmp_path, monkeypatch, "box run --")
    assert ran == 1
    assert "the change edits tests/conftest.py, which the checks execute: they run it in the sandbox" in steps


def test_edge_a_launcher_that_cannot_be_read_is_no_sandbox(tmp_path, monkeypatch):
    steps, ran = edit_a_file_the_checks_run(tmp_path, monkeypatch, "box 'oops")
    assert ran == 0 and steps[-1].startswith("risky-edit:")


def test_edge_many_failures_and_long_lines_are_cut_with_a_note():
    log = [f"test {i} FAIL" for i in range(500)] + ["x" * 5000]
    shown = verify._telling(log)
    assert shown[0] == "test 0 FAIL" and len(shown) <= verify.SHOWN_FAILURES + verify.SHOWN + 1
    assert any("more lines about failures" in ln for ln in shown) and max(map(len, shown)) < verify.LINE + 10


def test_edge_a_short_log_is_shown_whole_and_once():
    log = ["one ok", "two FAIL", "why", "== 1/2"]
    assert verify._telling(log) == log


def test_edge_the_builder_gets_the_start_and_the_end_of_a_long_report(tmp_path):
    report = "CHECK FAIL\nfirst test FAIL\n" + "noise\n" * 9000 + "GATE: FAIL"
    said = fixer.prompt_for(tmp_path, "app", "x", tmp_path / "none.md", failure=report)
    assert "first test FAIL" in said and said.endswith("GATE: FAIL") and "[...]" in said and len(said) < 40000


NAMED = {
    "pytest": "FAILED tests/test_a.py::test_adds - assert 1 == 2",
    "unittest": "FAIL: test_adds (tests.TestA)",
    "go": "--- FAIL: TestAdds (0.00s)",
    "cargo": "test math::adds ... FAILED",
    "gradle": "MathTest > adds FAILED",
    "maven": "[ERROR] MathTest.adds:12 expected:<1> but was:<2>",
    "tap": "not ok 3 - adds",
    "jest": "    ✕ adds numbers (3 ms)",
    "jest, the reason": "  ● math › adds numbers",
    "mocha, phpunit": "  1) math adds numbers:",
    "rspec": "rspec ./spec/math_spec.rb:12 # Math adds",
    "minitest": "  Failure:",
    "dotnet": "  Failed MathTests.Adds [12 ms]",
    "ctest": "1/3 Test #1: adds ........***Failed    0.01 sec",
    "xcode": "Test Case '-[MathTests testAdds]' failed (0.002 seconds).",
    "gcc": "math.c:3:5: error: 'x' undeclared",
    "rustc": "error[E0308]: mismatched types",
    "tsc": "src/math.ts(3,1): error TS2322: Type 'string' is not assignable to type 'number'.",
    "eslint": "  3:1  error  'x' is never used  no-unused-vars",
}


@pytest.mark.parametrize("tool", NAMED)
def test_happy_what_failed_is_shown_whatever_tool_the_project_uses(tool):
    log = [f"✓ earlier {i}" for i in range(100)] + [NAMED[tool], "the reason"] + [f"✓ later {i}" for i in range(100)]
    shown = verify._telling(log)
    assert NAMED[tool] in shown and "the reason" in shown and "✓ earlier 50" not in shown and "✓ later 20" not in shown


@pytest.mark.parametrize("line", ["✓ adds numbers (3 ms)", "ok 3 - adds", "test math::adds ... ok", "12 passed, 0 failed",
                                  "PASS src/math.test.js", "found 0 errors", "  handles an error in the input"])
def test_edge_a_line_about_what_passed_is_not_a_failure(line):
    assert not verify.FAILURE.search(line)


def test_edge_with_many_failures_their_names_are_kept_before_the_lines_around_them():
    log = [ln for i in range(100) for ln in (f"start {i}", f"test {i} FAILED", "why", "more")] + ["end"] * 40
    shown = verify._telling(log)
    assert all(f"test {i} FAILED" in shown for i in range(100)) and "why" not in shown
