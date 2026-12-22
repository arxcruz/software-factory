"""A check that failed without blocking is said wherever the owner decides, never only in a log."""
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
