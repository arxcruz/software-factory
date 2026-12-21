"""A builder that stops explains itself at length: the whole reason is kept for the chat window, while the
board's activity, the job's history and the notices get one short line."""
import json

import pytest

from factory import actions, fixer

LONG = ("the builder changed nothing. It said:\n\nI've made no changes. The spec can't be met as written.\n\n"
        "**Why I stopped**\n\n" + "- a reason\n" * 200)


def test_happy_headline_is_the_first_line_with_its_lead_in_and_no_markdown():
    assert actions.headline(LONG) == ("the builder changed nothing. It said: I've made no changes. "
                                      "The spec can't be met as written. …")
    assert actions.headline("done") == "done"
    assert actions.headline("## **Title** with `code`") == "Title with code"


def test_edge_headline_cuts_a_long_line():
    one = actions.headline("x" * 500)
    assert len(one) == 200 and one.endswith("…")


def test_happy_a_stopped_action_notes_one_line_and_keeps_the_whole_reason(tmp_path, monkeypatch):
    job = tmp_path / "issue-1"
    job.mkdir()
    (job / "actions.json").write_text(json.dumps({"build:1": {"kind": "build", "value": "spec", "status": "approved"}}))
    notes = []
    monkeypatch.setattr(actions.board, "note", lambda ticket, text: notes.append(text))
    monkeypatch.setattr(actions.board, "all_decisions", lambda: [])

    def build(action):
        raise fixer.FixError(LONG, "no-edit")

    errors = actions.execute({}, job, {"build": build})
    assert errors and "a reason" in errors[0]
    assert notes == ["could not run build:1: " + actions.headline(LONG)]
    kept = json.loads((job / "actions.json").read_text())["build:1"]
    assert kept["status"] == "stopped" and "**Why I stopped**" in kept["error"], "the chat window still has all of it"


def test_happy_the_builders_machine_answer_is_not_part_of_what_it_said(tmp_path, monkeypatch):
    wt = tmp_path / "wt"
    wt.mkdir()
    (wt / ".git").write_text("gitdir: elsewhere\n")
    monkeypatch.setattr(fixer, "git", lambda path, *a, **k: "")          # nothing staged: the builder changed nothing
    monkeypatch.setattr(fixer, "prompt_for", lambda *a, **k: "")
    said = 'I stopped.\n\n```factory\n{"title": "blocked", "description": "x"}\n```\n'
    with pytest.raises(fixer.FixError) as e:
        fixer.edit({}, tmp_path, {"name": "app"}, wt, "build it", lambda prompt, worktree: said)
    assert str(e.value) == "the builder changed nothing. It said:\n\nI stopped."
