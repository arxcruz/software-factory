"""The secret key every POST needs (issue #117): its file, the check on every route of the board and of the hub,
what the servers never hand out, the page's use of it, `factory key`, and a sandboxed check that cannot approve."""
import ast
import http.client
import inspect
import json
import os
import re
import stat
import textwrap
import threading
import urllib.error
import urllib.request
from http.server import ThreadingHTTPServer
from pathlib import Path
from types import SimpleNamespace

import pytest

from factory.core import hub, page, webkey
from test_hub import box, form, server  # noqa: F401  (the hub fixtures)
from test_hub_page import board_module
from test_sandbox_arapuca import ENGINE, launch, needs_arapuca

HEADER = "X-Factory-Key"
UI = page.UI_DIR


# ---- the key file ----------------------------------------------------------------------------

def test_happy_the_key_is_random_private_and_in_a_private_folder(tmp_path, monkeypatch):
    path = tmp_path / "cfg" / "web.key"
    monkeypatch.setenv("FACTORY_KEY_FILE", str(path))
    key = webkey.load_or_create()
    assert len(key) >= 32 and path.read_text().strip() == key
    assert stat.S_IMODE(path.stat().st_mode) == 0o600 and stat.S_IMODE(path.parent.stat().st_mode) == 0o700
    other = tmp_path / "cfg2" / "web.key"
    monkeypatch.setenv("FACTORY_KEY_FILE", str(other))
    assert webkey.load_or_create() != key


def test_happy_a_good_key_is_never_overwritten_a_broken_file_is_replaced(tmp_path, monkeypatch):
    path = tmp_path / "web.key"
    monkeypatch.setenv("FACTORY_KEY_FILE", str(path))
    key = webkey.load_or_create()
    assert webkey.load_or_create() == key == webkey.load_or_create()
    path.write_text("short")
    fresh = webkey.load_or_create()
    assert fresh != "short" and webkey.check(fresh) and not webkey.check("short")


def test_happy_the_default_place_is_under_the_config_folder(monkeypatch, tmp_path):
    monkeypatch.delenv("FACTORY_KEY_FILE")
    monkeypatch.setenv("HOME", str(tmp_path))
    assert webkey.key_file() == tmp_path / ".config" / "software-factory" / "web.key"


def test_error_a_missing_empty_or_malformed_value_fails(web_key):
    key = web_key.key
    assert webkey.check(key)
    for bad in (None, "", " ", key + "x", key[:-1], key.upper() if key.upper() != key else "A" * len(key), "é" * 40, key + "\n", 7, b"x"):
        assert webkey.check(bad) is False, bad


def test_error_without_a_key_file_nothing_is_authorized(tmp_path, monkeypatch):
    monkeypatch.setenv("FACTORY_KEY_FILE", str(tmp_path / "none.key"))
    assert webkey.check("a" * 43) is False and not (tmp_path / "none.key").exists()


def test_security_the_comparison_is_constant_time(web_key, monkeypatch):
    seen = []
    real = webkey.hmac.compare_digest
    monkeypatch.setattr(webkey.hmac, "compare_digest", lambda a, b: seen.append((type(a), type(b))) or real(a, b))
    assert webkey.check(web_key.key) and seen == [(bytes, bytes)]
    assert "compare_digest" in inspect.getsource(webkey.check) and "==" not in inspect.getsource(webkey.check)


def test_happy_a_rotation_is_seen_without_a_restart(web_key):
    old = web_key.key
    assert webkey.check(old)
    new = webkey.rotate()
    assert new != old and webkey.check(new) and not webkey.check(old)


def test_security_the_key_is_not_put_in_the_environment_or_the_arguments(web_key):
    key = web_key.key
    assert not any(key in v for v in os.environ.values())
    for source in (ENGINE / "src" / "factory" / "runner.py", ENGINE / "src" / "factory" / "core" / "launcher.py"):
        assert "webkey" not in source.read_text()


# ---- every POST route is locked ---------------------------------------------------------------

def sample(text):
    """A concrete path for a literal, a prefix or a regex of a route."""
    text = text.strip("^$")
    def pick(group):
        group = group.replace(r"\d+", "1")
        return group.split("|")[0] if re.fullmatch(r"[\w|-]+", group) else "a1"
    text = re.sub(r"\((?:\?:)?([^()]*)\)", lambda m: pick(m.group(1)), text)
    return text + "x" if text.endswith("/") else text


def post_routes(handler, module):
    """Every route of `do_POST`, found in its source and in the patterns it names: a route added later is covered."""
    tree = ast.parse(textwrap.dedent(inspect.getsource(handler.do_POST)))
    found = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Constant) and isinstance(node.value, str) and node.value.startswith("/api/"):
            found.add(sample(node.value))
        if isinstance(node, ast.Name) and node.id.endswith("_PATH") and hasattr(module, node.id):
            found.add(sample(getattr(module, node.id).pattern))
    return found


def snapshot(folder):
    return {str(p.relative_to(folder)): p.read_bytes() for p in sorted(Path(folder).rglob("*")) if p.is_file()}


def send(base, path, key=None, headers=None, body=b"{}"):
    request = urllib.request.Request(base + path, data=body, method="POST", headers={"Content-Type": "application/json"})
    if key is not None:
        request.add_header(HEADER, key)
    for name, value in (headers or {}).items():
        request.add_header(name, value)
    try:
        with urllib.request.urlopen(request, timeout=10) as r:
            return r.status, r.read().decode(), r.headers
    except urllib.error.HTTPError as e:
        return e.code, e.read().decode(), e.headers


@pytest.fixture
def board(tmp_path, monkeypatch, web_key):
    monkeypatch.setenv("JOBS_DIR", str(tmp_path / "jobs"))
    monkeypatch.setenv("RESEARCH_DIR", str(tmp_path / "research"))
    (tmp_path / "jobs").mkdir(exist_ok=True)
    module = board_module()
    started = []
    module.start_runner = lambda *a, **k: started.append(a) or None      # nothing is ever started by a test
    srv = ThreadingHTTPServer(("127.0.0.1", 0), module.Handler)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    yield SimpleNamespace(m=module, base=f"http://127.0.0.1:{srv.server_address[1]}", started=started, root=tmp_path, key=web_key.key)
    srv.shutdown()
    srv.server_close()


@pytest.fixture
def hub_server(server, web_key):
    return SimpleNamespace(m=hub, base=server.base, root=Path(os.environ["FACTORY_PROJECTS_FILE"]).parent, key=web_key.key, started=[])


def locked_everywhere(target, floor):
    routes = post_routes(target.m.Handler, target.m)
    assert len(routes) >= floor, f"found only {sorted(routes)}"            # discovery broke: the test must not pass empty
    assert "/api/unlock" in routes, "unlock is a route like the others"
    before = snapshot(target.root)
    for path in sorted(routes):
        for label, key in (("no key", None), ("wrong key", "x" * 43), ("empty key", "")):
            status, text, headers = send(target.base, path, key)
            assert status == 403, (path, label, status, text)
            assert json.loads(text)["error"].startswith("locked"), (path, label, text)
            assert "set-cookie" not in {k.lower() for k in headers}
    assert snapshot(target.root) == before, "a refused POST changed something"
    assert target.started == []
    return routes


def test_security_every_board_post_route_needs_the_key(board):
    locked_everywhere(board, 25)


def test_security_every_hub_post_route_needs_the_key(hub_server):
    locked_everywhere(hub_server, 5)


def test_security_the_key_counts_only_as_a_header(board):
    path = "/api/decide/1"
    body = json.dumps({"decision": "approved", "key": board.key, "k": board.key}).encode()
    for headers in ({"Cookie": f"factory.key={board.key}; key={board.key}"}, {"Authorization": "Bearer " + board.key}):
        assert send(board.base, path, headers=headers, body=body)[0] == 403
    assert send(board.base, f"{path}?k={board.key}&key={board.key}", body=body)[0] == 403
    assert send(board.base, path, key=board.key.lower() + "!")[0] == 403


def test_security_the_host_and_origin_checks_still_come_first(board):
    status, text, _ = send(board.base, "/api/unlock", key=board.key, headers={"Origin": "http://evil.example"})
    assert status == 403 and "locked" not in text
    status, text, _ = send(board.base, "/api/unlock", key=board.key, headers={"Host": "evil.example"})
    assert status == 403 and "locked" not in text


# ---- a correct key works ------------------------------------------------------------------------

@pytest.mark.parametrize("target", ["board", "hub_server"])
def test_happy_unlock_answers_ok_to_the_right_key_and_sets_nothing(target, request):
    t = request.getfixturevalue(target)
    status, text, headers = send(t.base, "/api/unlock", key=t.key)
    assert status == 200 and json.loads(text) == {"ok": True}
    assert not {k.lower() for k in headers} & {"set-cookie"}
    assert send(t.base, "/api/unlock", key="y" * 43)[0] == 403


def test_happy_a_right_key_gets_the_normal_answer_not_a_refusal(board):
    status, text, _ = send(board.base, "/api/phase/T-1", key=board.key)
    assert status == 400 and "missing phase" in text                         # the route ran and answered for itself


def test_happy_a_hub_action_with_the_key_runs(hub_server):
    status, text, _ = send(hub_server.base, "/api/projects", key=hub_server.key, body=json.dumps(form()).encode())
    assert status == 200 and json.loads(text)["ok"] is True


def test_happy_a_rotated_key_is_taken_by_a_running_board(board):
    assert send(board.base, "/api/unlock", key=board.key)[0] == 200
    new = webkey.rotate()
    assert send(board.base, "/api/unlock", key=board.key)[0] == 403
    assert send(board.base, "/api/unlock", key=new)[0] == 200


# ---- the key is never served ------------------------------------------------------------------

def fetch(base, path):
    try:
        with urllib.request.urlopen(base + path, timeout=10) as r:
            return r.status, r.read().decode(errors="replace"), r.headers
    except urllib.error.HTTPError as e:
        return e.code, e.read().decode(errors="replace"), e.headers
    except (urllib.error.URLError, http.client.HTTPException, ConnectionError):
        return None


def assert_never_served(base, key, paths):
    seen = 0
    for path in paths:
        got = fetch(base, path)
        if got is None:
            continue
        seen += 1
        status, text, headers = got
        assert key not in text, path
        assert not any(key in v for v in headers.values()), path
        assert "set-cookie" not in {k.lower() for k in headers}, path
        assert status not in (301, 302, 303, 307, 308), f"{path} redirects"
    assert seen > 10


def files(folder, prefix):
    return [f"{prefix}{p.relative_to(folder)}" for p in sorted(folder.rglob("*")) if p.is_file() and "__pycache__" not in p.parts]


def test_security_the_board_never_serves_the_key(board):
    board_dir = Path(board.m.__file__).parent / "board"
    paths = ["/", "/index.html", "/api/jobs", "/api/agents", "/api/lessons", "/api/issue-drafts", "/api/issue-draft/x", "/api/build-rcas",
             "/api/spec/T-1", "/api/rca/T-1", "/api/output/T-1", "/api/decisions/T-1", "/nope", "/api/nope", "/board/../server.py", "/ui/../hub.py",
             *files(board_dir, "/board/"), *files(UI, "/ui/")]
    assert_never_served(board.base, board.key, paths)
    status, text, headers = send(board.base, "/api/decide/1")                    # the 403 body
    assert board.key not in text and status == 403


def test_security_the_hub_never_serves_the_key(hub_server):
    paths = ["/", "/index.html", "/api/projects", "/api/agents", "/api/projects/nope/settings", "/api/projects/nope/removal", "/nope", "/api/nope",
             *files(hub.PAGE_DIR, "/hub/"), *files(UI, "/ui/")]
    assert_never_served(hub_server.base, hub_server.key, paths)
    assert hub_server.key not in send(hub_server.base, "/api/projects", headers={"Origin": "http://evil.example"})[1]


# ---- the page sends the key as a header of a POST only -------------------------------------------

def page_sources():
    folders = (hub.PAGE_DIR, ENGINE / "dashboard" / "board", UI)
    return [f for folder in folders for f in folder.rglob("*.mjs") if "vendor" not in f.parts]


def test_security_no_page_file_posts_except_through_the_helper():
    lib = UI / "lib.mjs"
    for f in page_sources():
        if f == lib:
            continue
        text = f.read_text()
        assert not re.search(r"\bmethod\s*:", text), f"{f} sets a method itself: use postJSON"
        assert HEADER not in text and "KEY_HEADER" not in text and "localStorage.getItem(\"factory.key\")" not in text, f
        for call in re.finditer(r"\bfetch\(", text):
            assert "headers" not in text[call.end(): text.find(")", call.end())], f"{f}: a fetch with headers"
    source = lib.read_text()
    post = source[source.index("export async function postJSON"): source.index("export async function unlock")]
    assert 'method: "POST"' in post and "KEY_HEADER" in post
    rest = source.replace(post, "")
    assert "KEY_HEADER] =" not in rest and 'method: "POST"' not in rest, "only postJSON may send the key or POST"
    api = source[source.index("export async function api"): source.index("export function problemText")]
    assert "fetch(path, {})" in api and "KEY_HEADER" not in api


def test_security_the_key_is_not_logged_or_written_into_the_page():
    for f in page_sources():
        text = f.read_text()
        assert not re.search(r"console\.\w+\([^)]*(key|Key)", text), f
        assert "location.hash" not in text and "document.cookie" not in text, f


# ---- `factory key` -------------------------------------------------------------------------------

def test_happy_factory_key_prints_the_key_and_makes_it_when_missing(cli, sandbox):
    path = Path(sandbox.env["FACTORY_KEY_FILE"])
    assert not path.exists()
    r = cli.python("key")
    assert r.rc == 0 and path.is_file() and r.out.strip() == path.read_text().strip()
    assert stat.S_IMODE(path.stat().st_mode) == 0o600
    assert cli.python("key").out == r.out


def test_happy_rotate_makes_a_new_key_and_a_running_server_takes_it(cli, sandbox, board):
    first = cli.python("key").out.strip()
    assert first == board.key and send(board.base, "/api/unlock", key=first)[0] == 200
    second = cli.python("key", "--rotate").out.strip()
    assert second != first and Path(sandbox.env["FACTORY_KEY_FILE"]).read_text().strip() == second
    assert send(board.base, "/api/unlock", key=first)[0] == 403
    assert send(board.base, "/api/unlock", key=second)[0] == 200


@pytest.mark.parametrize("args", [(), ("--rotate",)])
def test_security_an_agent_cannot_read_or_rotate_the_key(cli, sandbox, args):
    path = Path(sandbox.env["FACTORY_KEY_FILE"])
    r = cli.python("key", *args, env={"FACTORY_AGENT": "1"})
    assert r.rc == 1 and "owner" in r.err and r.out == "" and not path.exists()
    before = cli.python("key").out
    r = cli.python("key", *args, env={"FACTORY_AGENT": "1"})
    assert r.rc == 1 and before.strip() not in r.out + r.err and path.read_text().strip() == before.strip()


# ---- a sandboxed check can neither read the key nor approve ---------------------------------------

@needs_arapuca
def test_security_a_sandboxed_check_cannot_read_the_key_or_approve(cli, sandbox, board, tmp_path):
    sandbox.make_job("T-1")
    assert cli.python("request", "T-1", "a", "approve this").rc == 0
    work = tmp_path / "work"
    work.mkdir()
    keyfile = Path(sandbox.env["FACTORY_KEY_FILE"])
    key = board.key
    assert keyfile.read_text().strip() == key
    script = ('cat "$1" 2>&1; /usr/bin/curl -s -m 10 -o /dev/null -w "%{http_code}" -X POST '
              '-H "Content-Type: application/json" -d \'{"decision":"approved"}\' "$2"')
    r = launch(work, "--allow-network-listeners", "bash", "-c", script, "_", str(keyfile), f"{board.base}/api/decide/1")
    assert key not in r.stdout + r.stderr, "the check read the key"
    assert r.stdout.strip().endswith("403"), (r.stdout, r.stderr)
    pending = cli.python("list", "decisions", "--pending").json()
    assert [d["status"] for d in pending] == ["pending"]
