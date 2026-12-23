"""The hub: the project list, the new-project form, starting and stopping boards."""
import json
import os
import threading
import urllib.error
import urllib.request
from pathlib import Path

import pytest
import yaml

from factory.core import hub, localonly, page, paths, project_config, projects, serve, setup


@pytest.fixture
def box(sandbox, monkeypatch):
    for key in ("FACTORY_DIR", "FACTORY_CONFIG", "JOBS_DIR"):
        sandbox.env.pop(key)
    sandbox.env["FACTORY_PROJECTS_FILE"] = str(sandbox.root / "projects.yaml")
    sandbox.env["FACTORY_PROJECTS_HOME"] = str(sandbox.root / "home" / "factory-projects")
    sandbox.env["FACTORY_HUB_HOME"] = str(sandbox.root / "hubhome")
    monkeypatch.setattr(os, "environ", dict(sandbox.env))
    monkeypatch.setattr(setup, "make_venv", lambda folder, say: False)
    # no test depends on what really listens on this machine (a board on 8765 made three of them fail)
    monkeypatch.setattr(serve, "port_up", lambda port, timeout=1: False)
    return sandbox


@pytest.fixture
def server(box, web_key):
    srv = hub.make_server(0)
    srv.key_headers = web_key.headers()
    thread = threading.Thread(target=srv.serve_forever, daemon=True)
    thread.start()
    srv.base = f"http://127.0.0.1:{srv.server_address[1]}"
    yield srv
    srv.shutdown()
    srv.server_close()


def call(server, path, body=None, headers=None, raw=None, method=None):
    """(status, parsed body) of one request to the hub. A POST carries the key (`headers` may override it)."""
    data = raw if raw is not None else (json.dumps(body).encode() if body is not None else None)
    req = urllib.request.Request(server.base + path, data=data, method=method)
    if data is not None:
        req.add_header("Content-Type", "application/json")
        for k, v in server.key_headers.items():
            req.add_header(k, v)
    for k, v in (headers or {}).items():
        req.add_header(k, v)
    try:
        with urllib.request.urlopen(req, timeout=10) as r:
            status, text = r.status, r.read().decode()
    except urllib.error.HTTPError as e:
        status, text = e.code, e.read().decode()
    try:
        return status, json.loads(text)
    except ValueError:
        return status, text


def form(**extra):
    base = {"name": "scrubby", "owner": "alice", "dir": "", "tracker": {"type": "local"}, "ci": {"type": "none"},
            "repos": [{"name": "app", "origin": "git@github.com:alice/app.git", "checks": "make test"}]}
    base.update(extra)
    return base


# ---- the page and the list -----------------------------------------------------

def test_happy_the_page_is_served(server):
    status, text = call(server, "/")
    assert status == 200 and "software-factory" in text and 'id="root"' in text and "/hub/main.mjs" in text


def test_happy_an_empty_list(server):
    status, data = call(server, "/api/projects")
    assert status == 200 and data["projects"] == [] and data["projects_file"].endswith("projects.yaml")


def test_happy_unknown_paths_are_not_found(server):
    assert call(server, "/nothing")[0] == 404
    assert call(server, "/nothing", {})[0] == 404


# ---- the form -------------------------------------------------------------------

def test_happy_the_form_makes_a_registered_project(server, box):
    status, data = call(server, "/api/projects", form())
    assert status == 200 and data["ok"]
    folder = Path(data["dir"])
    assert folder == (box.root / "home" / "factory-projects" / "scrubby").resolve()
    config = yaml.safe_load((folder / "config.yaml").read_text())
    assert config["project"] == {"name": "scrubby", "owner": "alice", "dashboard_port": 8765}
    assert config["repos"][0]["checks"] == ["make test"] and config["policy"]["push"] == "ask"
    assert (folder / ".claude" / "skills" / "factory").is_symlink()
    shown = call(server, "/api/projects")[1]["projects"]
    assert [(p["name"], p["port"], p["board"], p["problem"]) for p in shown] == [("scrubby", 8765, "stopped", "")]


def test_happy_the_form_and_the_command_line_make_the_same_file(server, box):
    call(server, "/api/projects", form())
    expected = hub.answers_of(form())
    expected["project"].update(name="scrubby", dashboard_port=8765)
    got = (box.root / "home" / "factory-projects" / "scrubby" / "config.yaml").read_text()
    assert got == project_config.render(project_config.build_config(expected))


def test_happy_each_project_gets_its_own_dashboard_port(server):
    call(server, "/api/projects", form(name="one"))
    call(server, "/api/projects", form(name="two"))
    ports = {p["name"]: p["port"] for p in call(server, "/api/projects")[1]["projects"]}
    assert ports == {"one": 8765, "two": 8766}


def test_happy_a_directory_of_your_own_inside_home(server, box):
    target = box.root / "home" / "mine" / "p"
    status, data = call(server, "/api/projects", form(dir=str(target)))
    assert status == 200 and Path(data["dir"]) == target.resolve()


def test_happy_the_form_can_name_a_tracker_ci_and_profile(server, box):
    status, data = call(server, "/api/projects", form(
        tracker={"type": "github", "repo": "alice/app", "ignored": ""}, ci={"type": "github-actions"}, profile="work"))
    assert status == 200
    config = yaml.safe_load((Path(data["dir"]) / "config.yaml").read_text())
    assert config["tracker"]["repo"] == "alice/app" and config["ci"] == {"type": "github-actions"}
    assert config["profiles"] == {"default": "work", "allowed": ["work"]}


@pytest.mark.parametrize("mutation,fragment", [
    ({"name": ""}, "project names are"),
    ({"name": "a b"}, "project names are"),
    ({"dir": "relative/path"}, "absolute path"),
    ({"dir": "/etc/factory-test"}, "inside your home"),
    ({"dir": "~/../outside"}, "without '..'"),
])
def test_error_a_bad_name_or_directory_is_refused(server, box, mutation, fragment):
    status, data = call(server, "/api/projects", form(**mutation))
    assert status == 400 and fragment in data["error"]
    assert not Path(box.env["FACTORY_PROJECTS_FILE"]).exists()


def test_error_a_directory_with_files_in_it_is_refused(server, box):
    target = box.root / "home" / "busy"
    target.mkdir(parents=True)
    (target / "x").write_text("x")
    status, data = call(server, "/api/projects", form(dir=str(target)))
    assert status == 400 and "must not exist yet, or be empty" in data["error"]


def test_error_the_engines_own_directory_is_refused(server, box, monkeypatch):
    monkeypatch.setattr(paths, "ENGINE", box.root / "home" / "engine")
    (box.root / "home" / "engine").mkdir(parents=True)
    status, data = call(server, "/api/projects", form(dir=str(box.root / "home" / "engine" / "sub")))
    assert status == 400 and "factory's own directory" in data["error"]


def test_error_the_home_directory_itself_is_refused(server, box):
    status, data = call(server, "/api/projects", form(dir=str(box.root / "home")))
    assert status == 400 and "inside your home" in data["error"]


def test_error_invalid_answers_come_back_as_a_list_of_problems(server, box):
    status, data = call(server, "/api/projects", form(tracker={"type": "github"}, repos=[{"name": "bad name"}]))
    assert status == 400 and data["error"] == "some answers are not valid"
    assert any("tracker.repo" in p for p in data["problems"]) and any("repos[0]" in p for p in data["problems"])
    assert not (box.root / "home" / "factory-projects" / "scrubby").exists()


def test_error_a_name_cannot_be_used_twice(server):
    call(server, "/api/projects", form())
    status, data = call(server, "/api/projects", form())
    assert status == 400 and "already exists" in data["error"]


def test_error_a_body_that_is_not_an_object(server):
    status, data = call(server, "/api/projects", raw=b"[1, 2]")
    assert status == 400 and "JSON object" in data["error"]


# ---- who may ask -------------------------------------------------------------------

def test_security_another_host_name_is_refused(server):
    assert call(server, "/api/projects", headers={"Host": "evil.example"})[0] == 403
    assert call(server, "/", headers={"Host": "evil.example:8760"})[0] == 403
    assert call(server, "/api/projects", form(), headers={"Host": "evil.example"})[0] == 403


def test_security_another_origin_cannot_post(server, box):
    status, data = call(server, "/api/projects", form(), headers={"Origin": "http://evil.example"})
    assert status == 403 and "this machine" in data["error"]
    assert not Path(box.env["FACTORY_PROJECTS_FILE"]).exists()


def test_security_the_pages_own_origin_may_post(server):
    host = server.base.split("//")[1]
    assert call(server, "/api/projects", form(), headers={"Origin": f"http://{host}"})[0] == 200


def test_security_a_post_needs_json(server):
    req = urllib.request.Request(server.base + "/api/projects", data=b"name=x", method="POST")
    req.add_header("Content-Type", "application/x-www-form-urlencoded")
    req.add_header(*next(iter(server.key_headers.items())))
    with pytest.raises(urllib.error.HTTPError) as e:
        urllib.request.urlopen(req, timeout=10)
    assert e.value.code == 415


def test_security_bad_and_huge_bodies(server):
    assert call(server, "/api/projects", raw=b"{not json")[0] == 400
    import http.client
    conn = http.client.HTTPConnection("127.0.0.1", server.server_address[1], timeout=10)
    conn.putrequest("POST", "/api/projects")  # claims a huge body and never sends it: refused unread
    conn.putheader("Content-Type", "application/json")
    conn.putheader(*next(iter(server.key_headers.items())))
    conn.putheader("Content-Length", "200000")
    conn.endheaders()
    assert conn.getresponse().status == 413
    conn.close()


@pytest.mark.parametrize("host,post,origin,allowed", [
    ("127.0.0.1:8760", False, None, True), ("localhost:1", False, None, True), ("[::1]:8760", False, None, True),
    ("evil.example", False, None, False), ("", False, None, False),
    ("127.0.0.1:8760", True, "http://127.0.0.1:8760", True), ("127.0.0.1:8760", True, None, True),
    ("127.0.0.1:8760", True, "http://evil.example", False)])
def test_localonly_rules(host, post, origin, allowed):
    headers = {"Host": host, **({"Origin": origin} if origin else {})}
    assert localonly.local_request(headers, post) is allowed


# ---- starting and stopping boards ----------------------------------------------------

@pytest.fixture
def two(server, box, monkeypatch):
    call(server, "/api/projects", form(name="one"))
    call(server, "/api/projects", form(name="two"))
    ran = []
    monkeypatch.setattr(hub, "run_factory", lambda *args: ran.append(args) or (True, "started"))
    server.ran = ran
    return server


def test_happy_start_and_stop_run_the_project_board_commands(two):
    assert call(two, "/api/projects/one/start", {})[1] == {"ok": True, "output": "started"}
    assert call(two, "/api/projects/one/stop", {})[0] == 200
    assert two.ran == [("--project", "one", "serve", "--background"), ("--project", "one", "stop")]


def test_happy_a_running_board_is_shown_with_its_address(two, monkeypatch):
    folder = Path(call(two, "/api/projects")[1]["projects"][0]["dir"])
    (folder / "dashboard").mkdir()
    (folder / "dashboard" / "server-8765.pid").write_text("123\n")
    monkeypatch.setattr(serve, "port_up", lambda p, timeout=1: p == 8765)
    monkeypatch.setattr(serve, "_is_ours", lambda pid: pid == "123")
    one = call(two, "/api/projects")[1]["projects"][0]
    assert (one["board"], one["url"]) == ("running", "http://127.0.0.1:8765/")


def test_error_a_port_used_by_something_else_is_busy_and_not_started(two, monkeypatch):
    monkeypatch.setattr(serve, "port_up", lambda p, timeout=1: True)
    shown = call(two, "/api/projects")[1]["projects"]
    assert [p["board"] for p in shown] == ["busy", "busy"] and shown[0]["url"] == ""
    status, data = call(two, "/api/projects/one/start", {})
    assert status == 400 and "used by something else" in data["error"] and two.ran == []
    assert call(two, "/api/projects/one/stop", {})[0] == 200  # stopping is still allowed


def test_error_a_pid_file_that_is_not_the_boards_is_busy(two, monkeypatch):
    folder = Path(call(two, "/api/projects")[1]["projects"][0]["dir"])
    (folder / "dashboard").mkdir()
    (folder / "dashboard" / "server-8765.pid").write_text("999\n")
    monkeypatch.setattr(serve, "port_up", lambda p, timeout=1: p == 8765)
    monkeypatch.setattr(serve, "_is_ours", lambda pid: False)
    assert call(two, "/api/projects")[1]["projects"][0]["board"] == "busy"


def test_error_an_unknown_project(two):
    assert call(two, "/api/projects/nope/start", {})[0] == 404
    assert call(two, "/api/projects/../start", {})[0] == 404


def test_error_a_project_with_a_problem_is_not_started(two):
    (Path(call(two, "/api/projects")[1]["projects"][0]["dir"]) / "config.yaml").unlink()
    status, data = call(two, "/api/projects/one/start", {})
    assert status == 400 and "no config.yaml" in data["error"]


def test_error_a_command_that_fails_says_why(two, monkeypatch):
    monkeypatch.setattr(hub, "run_factory", lambda *args: (False, "dashboard failed to start — see x.log"))
    status, data = call(two, "/api/projects/one/start", {})
    assert status == 400 and "failed to start" in data["error"]
    monkeypatch.setattr(hub, "run_factory", lambda *args: (False, ""))
    assert "could not stop the board of one" in call(two, "/api/projects/one/stop", {})[1]["error"]


def test_error_a_broken_config_is_shown_as_a_problem(two):
    (Path(call(two, "/api/projects")[1]["projects"][0]["dir"]) / "config.yaml").write_text("project: [unclosed\n")
    one = call(two, "/api/projects")[1]["projects"][0]
    assert one["problem"].startswith("config.yaml:") and one["board"] == "stopped"


def test_happy_run_factory_really_runs_the_command_line(box):
    ok, output = hub.run_factory("--version")
    assert ok and output.startswith("factory ")
    ok, output = hub.run_factory("--project", "nope", "get", "project.name")
    assert not ok and "no such project: nope" in output


# ---- the command line side ---------------------------------------------------------------

def test_happy_serve_hub_starts_it_detached_with_its_own_files(box, monkeypatch):
    started = {}

    class Proc:
        pid = 777

    monkeypatch.setattr(serve.subprocess, "Popen", lambda cmd, **kw: started.update(cmd=cmd, kw=kw) or Proc())
    ups = iter([False, False, True])
    monkeypatch.setattr(serve, "port_up", lambda p, timeout=1: next(ups))
    monkeypatch.setattr(serve, "open_browser", lambda p: None)
    said = []
    serve.ensure(said.append, said.append, hub=True)
    assert started["cmd"][1].endswith("dashboard/hub.py") and started["kw"]["env"]["FACTORY_HUB_PORT"] == "8760"
    assert said[0].startswith("hub started at http://127.0.0.1:8760/ (pid 777")
    assert (box.root / "hubhome" / "hub-8760.pid").read_text() == "777\n"


def test_happy_serve_hub_is_idempotent_and_stop_hub_says_when_it_is_down(box, monkeypatch):
    said = []
    monkeypatch.setattr(serve, "port_up", lambda p, timeout=1: True)
    serve.ensure(said.append, said.append, hub=True)
    assert said == ["hub already running at http://127.0.0.1:8760/"]
    monkeypatch.setattr(serve, "port_up", lambda p, timeout=1: False)
    said.clear()
    serve.stop(said.append, said.append, hub=True)
    assert said == ["hub not running"]


def test_happy_the_hub_port_can_be_chosen(box, monkeypatch):
    monkeypatch.setenv("FACTORY_HUB_PORT", "9123")
    assert hub.hub_port() == 9123


def test_happy_main_prints_the_address_and_says_bye(box, monkeypatch, capsys):
    class Fake:
        server_address = ("127.0.0.1", 4321)

        def serve_forever(self):
            raise KeyboardInterrupt
    monkeypatch.setattr(hub, "make_server", lambda: Fake())
    hub.main(["--no-open"])
    out = capsys.readouterr().out
    assert "http://127.0.0.1:4321/" in out and "bye" in out


def test_happy_next_port_skips_the_ports_projects_use(box):
    assert projects.next_port() == 8765
    for name in ("a", "b"):
        projects.create(name, str(box.root / name), answers={"tracker": {"type": "local"}}, say=lambda s: None)
    assert projects.used_ports() == {8765, 8766} and projects.next_port() == 8767


def test_happy_a_broken_config_does_not_stop_a_new_project(box):
    projects.create("a", str(box.root / "a"), answers={}, say=lambda s: None)
    (box.root / "a" / "config.yaml").write_text("project: [unclosed\n")
    projects.create("b", str(box.root / "b"), answers={}, say=lambda s: None)
    assert yaml.safe_load((box.root / "b" / "config.yaml").read_text())["project"]["dashboard_port"] == 8765


def test_happy_the_settings_carry_the_trust_setting_and_a_post_saves_it(server, box):
    folder = projects.create("a", str(box.root / "a"), answers={}, say=lambda s: None)
    status, data = call(server, "/api/projects/a/settings")
    assert status == 200 and data["settings"]["trust"] == {"users": [], "by_permission": True}
    status, data = call(server, "/api/projects/a/settings", {"trust": {"users": ["Bob", "carol"], "by_permission": False}})
    assert status == 200 and data["settings"]["trust"] == {"users": ["Bob", "carol"], "by_permission": False}
    assert yaml.safe_load((folder / "config.yaml").read_text())["trust"] == {"users": ["Bob", "carol"], "by_permission": False}
    before = (folder / "config.yaml").read_text()
    status, data = call(server, "/api/projects/a/settings", {"trust": {"users": "not a login"}})
    assert status == 400 and any("trust.users" in p for p in data["problems"])
    assert (folder / "config.yaml").read_text() == before


def test_happy_a_hidden_field_stays_hidden_whatever_its_class_sets(server):
    """Found in a browser: `.row {display:grid}` beat the hidden attribute, so the Zuul fields always showed."""
    text = call(server, "/hub/style.css")[1]
    assert "[hidden] { display:none !important; }" in text
    assert "hidden=${hidden}" in (page.UI_DIR / "components" / "Field.mjs").read_text()   # the settings fields still use the attribute
