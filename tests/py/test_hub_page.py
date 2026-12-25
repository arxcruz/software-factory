"""The pages of the hub and the board: Preact components in plain files, no build step (issue #69).

The component logic runs in node against a small fake DOM (tests/js); here: those runs, what the servers
hand out, and the checks that keep the files honest (every import resolves, the vendored libraries are
the ones recorded, no browser dialogs)."""
import hashlib
import importlib.util
import json
import re
import shutil
import subprocess
from pathlib import Path

import pytest

from factory.core import hub, page
from test_hub import box, call, server  # noqa: F401  (the hub fixtures)

ROOT = Path(__file__).resolve().parents[2]
JS = ROOT / "tests" / "js"
UI = page.UI_DIR
BOARD = ROOT / "dashboard" / "board"
SKIP = pytest.mark.skipif(shutil.which("node") is None, reason="no node to run the page components")


def board_module():
    spec = importlib.util.spec_from_file_location("board_server", ROOT / "dashboard" / "server.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_happy_load_jobs_sends_only_the_fix_and_push_steps_with_three_fields(tmp_path):
    board = board_module()
    board.JOBS_DIR = tmp_path
    for name in ("a", "b", "c"):
        (tmp_path / name).mkdir()
        (tmp_path / name / "state.json").write_text(json.dumps({"phase": "submitted", "repos": []}))
    (tmp_path / "a" / "actions.json").write_text(json.dumps({
        "fix:app": {"kind": "fix", "status": "running", "value": "app", "instructions": "secret", "message": "m"},
        "push:app": {"kind": "push", "status": "waiting", "value": "app", "description": "d"},
        "check:app": {"kind": "check", "status": "stopped", "value": "app"}}))
    (tmp_path / "b" / "actions.json").write_text("{half")
    jobs = {j["ticket"]: j for j in board.load_jobs()}
    assert jobs["a"]["actions"] == [{"kind": "fix", "status": "running", "value": "app"},
                                    {"kind": "push", "status": "waiting", "value": "app"}]
    assert jobs["b"]["actions"] == []
    assert jobs["c"]["actions"] == []


def sources():
    """Every file of the two pages and of the shared parts."""
    return [f for folder in (hub.PAGE_DIR, BOARD, UI) for f in folder.rglob("*")
            if f.is_file() and f.suffix in (".mjs", ".js", ".html", ".css") and "vendor" not in f.parts]


@SKIP
@pytest.mark.parametrize("script", ["settings.mjs", "ui.mjs", "markdown.mjs", "lock.mjs"])
def test_happy_the_components_work_against_the_fake_dom(script):
    r = subprocess.run(["node", "--no-warnings", "--import", "./register.mjs", script], cwd=JS, capture_output=True, text=True, timeout=120)
    assert r.returncode == 0 and r.stdout.strip().endswith("all passed"), r.stdout + r.stderr


def test_happy_the_form_carries_the_unattended_choice_and_defaults_to_off():
    assert hub.answers_of({"unattended": True})["scheduler"] == {"enabled": True}
    assert hub.answers_of({"unattended": False})["scheduler"] == {"enabled": False}
    assert "scheduler" not in hub.answers_of({})
    assert "unattended: false" in (hub.PAGE_DIR / "components" / "NewProject.mjs").read_text()


def test_happy_the_create_form_carries_fork_and_upstream_into_the_answers():
    got = hub.answers_of({"repos": [{"name": "a", "origin": "o", "fork": True, "upstream": " u "},
                                    {"name": "b", "origin": "o", "fork": False, "upstream": ""},
                                    {"name": "c", "fork": "yes"}]})["repos"]
    assert got[0] == {"name": "a", "origin": "o", "upstream": "u", "fork": True}
    assert got[1]["fork"] is False and "fork" not in got[2]


def test_happy_the_board_cards_say_who_holds_the_task_and_the_hub_lists_the_policy():
    card = (BOARD / "components" / "Card.mjs").read_text()
    assert card.count("<${Assignee}") == 2           # the job card and the todo card
    assert "assigned to ${a.who}" in card
    assert "tracker_assign:" in (hub.PAGE_DIR / "settings.mjs").read_text()


def test_happy_no_browser_dialog_is_used_and_the_modal_is_shared():
    for f in sources():
        text = f.read_text()
        assert not re.search(r"(^|[^A-Za-z.])(alert|confirm|prompt)\(", text), f
    assert (UI / "components" / "Confirm.mjs").is_file()
    assert "alert(" not in (hub.PAGE_DIR / "components" / "App.mjs").read_text()


IMPORT = re.compile(r'(?:import|export)[^;"\']*?from\s+"([^"]+)"|import\("([^"]+)"\)')


def test_happy_every_import_is_in_the_import_map_or_a_file_that_exists():
    maps = {}
    for index in (hub.PAGE_DIR / "index.html", BOARD / "index.html"):
        maps[index] = json.loads(re.search(r'<script type="importmap">(.*?)</script>', index.read_text(), re.S).group(1))["imports"]
    names = maps[BOARD / "index.html"]
    assert maps[hub.PAGE_DIR / "index.html"] == names, "both pages use the same import map"
    prefixes = {"/ui/": UI, "/hub/": hub.PAGE_DIR, "/board/": BOARD}
    checked = 0
    for f in sources():
        if f.suffix != ".mjs":
            continue
        for first, second in IMPORT.findall(f.read_text()):
            spec = first or second
            checked += 1
            if spec in names:
                assert (UI / names[spec].removeprefix("/ui/")).is_file(), (f, spec)
                continue
            prefix = next((p for p in prefixes if spec.startswith(p)), None)
            assert prefix and (prefixes[prefix] / spec[len(prefix):]).is_file(), f"{f} imports {spec}"
    assert checked > 20


def test_happy_the_vendored_libraries_are_the_ones_recorded():
    record = (UI / "vendor" / "VENDOR.md").read_text()
    for name in ("preact.mjs", "hooks.mjs", "htm.mjs"):
        digest = hashlib.sha256((UI / "vendor" / name).read_bytes()).hexdigest()
        assert f"{digest}  {name}" in record, f"{name} was changed by hand: update VENDOR.md"
    assert (UI / "vendor" / "LICENSE-preact").is_file() and (UI / "vendor" / "LICENSE-htm").is_file()


def test_happy_the_static_route_serves_only_the_pages_own_files(tmp_path):
    prefixes = {"/ui/": UI, "/hub/": hub.PAGE_DIR}
    kind, body = page.static(prefixes, "/ui/lib.mjs?v=1")
    assert kind.startswith("text/javascript") and b"export const html" in body
    assert page.static(prefixes, "/hub/style.css")[0].startswith("text/css")
    for bad in ("/ui/../hub.py", "/hub/../../../../etc/passwd", "/ui/vendor/LICENSE-htm", "/ui/nothing.mjs", "/other/x.mjs", "/ui/", "/ui/vendor",
                "/ui/%2e%2e/hub.py", "/hub/..%2f..%2fhub.py"):
        assert page.static(prefixes, bad) is None, bad
    (tmp_path / "x.mjs").write_text("1")
    (tmp_path / "secret.txt").write_text("s")
    assert page.static({"/p/": tmp_path}, "/p/x.mjs")[1] == b"1" and page.static({"/p/": tmp_path}, "/p/secret.txt") is None


def test_happy_the_hub_serves_its_page_and_files(server):
    status, text = call(server, "/ui/components/Confirm.mjs")
    assert status == 200 and "export function confirmModal" in text
    status, text = call(server, "/hub/components/App.mjs")
    assert status == 200 and "export function App" in text
    assert call(server, "/ui/../hub.py")[0] == 404
    assert call(server, "/hub/nothing.mjs")[0] == 404


def test_happy_the_board_serves_its_page_with_the_columns_and_its_files():
    board = board_module()
    import threading
    import urllib.request
    srv = board.ThreadingHTTPServer(("127.0.0.1", 0), board.Handler)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    base = f"http://127.0.0.1:{srv.server_address[1]}"
    try:
        html = urllib.request.urlopen(base + "/").read().decode()
        assert "__BOOT__" not in html and "__NCOLS__" not in html and f"--ncols: {len(board.COLUMNS)}" in html
        boot = re.search(r'<script id="boot" type="application/json">(.*?)</script>', html, re.S).group(1)
        assert json.loads(boot)[0][0] == board.COLUMNS[0][0]
        for path, marker in (("/board/app.mjs", "export function start"), ("/board/components/Header.mjs", "export function Header"), ("/board/main.mjs", "window.confirmModal"), ("/ui/lib.mjs", "export const html"),
                             ("/board/style.css", ".board")):
            r = urllib.request.urlopen(base + path)
            assert r.status == 200 and marker in r.read().decode() and "no-store" in r.headers["Cache-Control"]
        with pytest.raises(urllib.error.HTTPError):
            urllib.request.urlopen(base + "/board/../server.py")
    finally:
        srv.shutdown()
        srv.server_close()


def test_happy_the_installed_package_carries_every_hub_and_shared_file():
    """The hub's files live inside the package: pyproject's package-data must name every one (the board is run from the clone)."""
    text = (ROOT / "pyproject.toml").read_text()
    patterns = re.findall(r'"([^"]+)"', re.search(r'\[tool\.setuptools\.package-data\]\n"factory\.core" = \[(.*?)\]', text, re.S).group(1))
    core = ROOT / "src" / "factory" / "core"
    covered = {f for pattern in patterns for f in core.glob(pattern) if f.is_file()}
    wanted = {f for folder in (core / "hub_page", core / "ui") for f in folder.rglob("*") if f.is_file() and "__pycache__" not in f.parts}
    assert wanted - covered == set()


def test_happy_the_board_has_one_column_per_stage_and_no_phase_is_in_two():
    board = board_module()
    keys = [k for k, _, _ in board.COLUMNS]
    assert keys == ["todo", "progress", "review", "pending", "done"]     # Failed and Research / Refinement are pills on the cards
    phases = [p for _, _, ps in board.COLUMNS for p in ps]
    assert len(phases) == len(set(phases))
    assert "needs-refinement" in dict((k, ps) for k, _, ps in board.COLUMNS)["todo"]
    by_key = dict((k, ps) for k, _, ps in board.COLUMNS)
    assert "spec" in by_key["progress"] and "scoping" in by_key["progress"]
    assert board.DROP_PHASE["todo"] == "fetch"
