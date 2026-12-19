"""The hub page's script, run against a small fake DOM (tests/js/hub_settings.js): the settings panel
shows only the fields that apply, and sends only what applies (issues #29, #30, #31)."""
import re
import shutil
import subprocess
from pathlib import Path

import pytest

from factory.core import hub


@pytest.mark.skipif(shutil.which("node") is None, reason="no node to run the page script")
def test_happy_the_settings_panel_shows_and_sends_only_what_applies(tmp_path):
    script = re.search(r"<script>(.*?)</script>", hub.PAGE, re.S).group(1)
    path = tmp_path / "page.js"
    path.write_text(script)
    from pathlib import Path
    runner = Path(__file__).resolve().parents[1] / "js" / "hub_settings.js"
    r = subprocess.run(["node", str(runner), str(path)], capture_output=True, text=True)
    assert r.returncode == 0 and r.stdout.strip() == "ok", r.stdout + r.stderr


def test_happy_the_form_carries_the_unattended_choice_and_defaults_to_off():
    assert 'id="f-unattended"' in hub.PAGE and "checked" not in re.search(r'<input[^>]*id="f-unattended"[^>]*>', hub.PAGE).group(0)
    assert hub.answers_of({"unattended": True})["scheduler"] == {"enabled": True}
    assert hub.answers_of({"unattended": False})["scheduler"] == {"enabled": False}
    assert "scheduler" not in hub.answers_of({})


def test_happy_no_browser_dialog_is_used_for_messages():
    assert "alert(" not in hub.PAGE
    assert 'id="overlay"' in hub.PAGE and 'id="s-tabs"' in hub.PAGE and "<details" not in hub.PAGE


def test_happy_the_board_cards_say_who_holds_the_task_and_the_hub_lists_the_policy():
    import importlib.util
    from pathlib import Path
    spec = importlib.util.spec_from_file_location("board2", Path(__file__).resolve().parents[2] / "dashboard" / "server.py")
    board = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(board)
    assert board.PAGE.count("assigneeHtml(") == 3        # its definition, the todo card, the job card
    assert "assigned to ${esc(who)}" in board.PAGE
    assert "tracker_assign:" in hub.PAGE



@pytest.mark.skipif(shutil.which("node") is None, reason="no node to run the page script")
def test_happy_the_yes_no_modal_answers_yes_no_escape_and_outside(tmp_path):
    from pathlib import Path
    from factory.core import confirm_modal
    helper = tmp_path / "confirm.js"
    helper.write_text(confirm_modal.JS)
    runner = Path(__file__).resolve().parents[1] / "js" / "confirm_modal.js"
    r = subprocess.run(["node", str(runner), str(helper)], capture_output=True, text=True)
    assert r.returncode == 0 and r.stdout.strip() == "ok", r.stdout + r.stderr


def test_happy_both_pages_carry_the_modal_and_no_browser_dialog():
    import importlib.util
    from pathlib import Path
    spec = importlib.util.spec_from_file_location("board", Path(__file__).resolve().parents[2] / "dashboard" / "server.py")
    board = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(board)
    for page in (hub.PAGE, board.PAGE):
        assert page.count("function confirmModal") == 1 and ".cm-overlay" in page
        assert "confirm(" not in page.replace("confirmModal(", "") and "alert(" not in page and "prompt(" not in page


def test_happy_the_create_form_carries_fork_and_upstream_into_the_answers():
    got = hub.answers_of({"repos": [{"name": "a", "origin": "o", "fork": True, "upstream": " u "},
                                    {"name": "b", "origin": "o", "fork": False, "upstream": ""},
                                    {"name": "c", "fork": "yes"}]})["repos"]
    assert got[0] == {"name": "a", "origin": "o", "upstream": "u", "fork": True}
    assert got[1]["fork"] is False and "fork" not in got[2]
    assert 'className: "r-fork"' in hub.PAGE and 'fork: r.querySelector(".r-fork").checked' in hub.PAGE


def test_happy_the_fork_checkbox_sits_beside_its_text_not_across_the_row():
    row = hub.PAGE[hub.PAGE.index('className: "r-forklabel"'):hub.PAGE.index('className: "r-upstream"')]
    assert "display:flex" in row and 'className: "r-fork", style: "width:auto"' in row


def test_happy_the_pages_are_files_served_as_one_document():
    """#69: each page is index.html + style.css + app.js, inlined at start; no asset URLs, modal included."""
    from factory.core import page
    root = Path(__file__).resolve().parents[2]
    for folder, rendered in ((root / "src/factory/core/hub_page", hub.PAGE), (root / "dashboard/board", None)):
        for name in ("index.html", "style.css", "app.js"):
            assert (folder / name).is_file()
        html = page.load(folder)
        assert "<style>" in html and "<script>" in html and 'src="app.js"' not in html and 'href="style.css"' not in html
        assert "confirmModal" in html and html.count("<script>") == 1
        if rendered:
            assert html == rendered


def test_error_a_page_folder_without_its_tags_is_refused(tmp_path):
    from factory.core import page
    for name, text in (("index.html", "<html></html>"), ("style.css", ""), ("app.js", "")):
        (tmp_path / name).write_text(text)
    with pytest.raises(ValueError, match="must contain"):
        page.load(tmp_path)
