"""The hub: one page that lists the projects, starts and stops each one's
board, and makes a new project.

It is the engine's board, not a project's: it runs without a project chosen,
binds 127.0.0.1 only, answers only the owner's own page (see localonly), and
leaves each project's board (dashboard/server.py) as it is. A project's board
is started the way you would start it, `factory --project <name> serve
--background`, so ports, pid files and logs are the project's own.
"""
import json
import os
import re
import subprocess
import sys
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlparse

from factory import agents
from factory.core import agent_profiles, localonly, page, relabel, repo_edit, paths, project_config, project_removal, projects, serve, webkey
from factory.errors import FactoryError

DEFAULT_PORT = 8760
PAGE_DIR = Path(__file__).resolve().parent / "hub_page"
STATIC = {"/ui/": page.UI_DIR, "/hub/": PAGE_DIR}   # what the page loads: shared parts and its own files
REMOVAL_PATH = re.compile(r"^/api/projects/([A-Za-z0-9][A-Za-z0-9_-]*)/removal$")
SETTINGS_PATH = re.compile(r"^/api/projects/([A-Za-z0-9][A-Za-z0-9_-]*)/settings$")
PROFILE_MODEL_PATH = re.compile(r"^/api/profiles/([A-Za-z0-9][A-Za-z0-9_-]*)/model$")
PROFILE_DELETE_PATH = re.compile(r"^/api/profiles/([A-Za-z0-9][A-Za-z0-9_-]*)/delete$")
NAME_PATH = re.compile(r"^/api/projects/([A-Za-z0-9][A-Za-z0-9_-]*)/(start|stop|remove)$")


def hub_port():
    return int(os.environ.get("FACTORY_HUB_PORT") or DEFAULT_PORT)


def hub_home():
    """Where the hub keeps its pid file and log (the engine's, not a project's)."""
    return Path(os.environ.get("FACTORY_HUB_HOME") or Path.home() / ".config/software-factory/hub")


# ---- what the page shows ------------------------------------------------------------

def _board(folder, port):
    """running: this project's own board answers on its port. busy: the port is
    taken by something else (often another project set to the same port)."""
    if not serve.port_up(port):
        return "stopped"
    pidfile = folder / "dashboard" / f"server-{port}.pid"
    try:
        pid = pidfile.read_text().strip()
    except OSError:
        return "busy"
    return "running" if serve._is_ours(pid) else "busy"


def _waiting(folder):
    """How many approvals in this project are waiting for the owner."""
    from factory.core import decisions
    from factory.core.jsonio import read_jsonl
    return sum(1 for d in read_jsonl(folder / "jobs" / ".decisions.json") if d.get("status") == "pending" and not decisions.is_reviewing(d))


def rows():
    """One entry per registered project."""
    from factory import config
    out = []
    for name, folder, state in projects.listing():
        row = {"name": name, "dir": str(folder), "problem": state, "port": None, "board": "stopped", "url": "",
               "can_delete": folder.is_dir() and not projects.delete_refusal(name),
               "waiting": 0 if state else _waiting(folder)}
        if not state:
            try:
                row["port"] = int(config.load(folder / "config.yaml")["project"].get("dashboard_port") or 8765)
            except Exception as e:
                row["problem"] = f"config.yaml: {e}"
        if row["port"]:
            row["board"] = _board(folder, row["port"])
            row["url"] = f"http://127.0.0.1:{row['port']}/" if row["board"] == "running" else ""
        out.append(row)
    return out


def run_factory(*args):
    """Run `factory <args>` for the owner; returns (ok, what it printed)."""
    env = dict(os.environ, FACTORY_DASH_NO_OPEN="1", PYTHONPATH=str(paths.ENGINE / "src"))
    for key in ("FACTORY_DIR", "FACTORY_PROJECT", "FACTORY_PORT", "FACTORY_CONFIG", "JOBS_DIR"):
        env.pop(key, None)
    p = subprocess.run([sys.executable, "-m", "factory", *args], capture_output=True, text=True,
                       env=env, stdin=subprocess.DEVNULL, timeout=120)
    return p.returncode == 0, (p.stdout + p.stderr).strip()


def _project_row(name):
    row = next((r for r in rows() if r["name"] == name), None)
    if row is None:
        raise FactoryError(f"no such project: {name}", code=404)
    return row


def _own_board_pid(folder):
    """The pid of a board of this project that still runs, whatever its config.yaml says now."""
    for file in folder.glob("dashboard/server-*.pid"):
        port = file.stem.removeprefix("server-")
        try:
            pid = file.read_text().strip()
        except OSError:
            continue
        if port.isdigit() and serve.port_up(int(port)) and serve._is_ours(pid):
            return pid
    return ""


def check_can_delete(name):
    """Raise FactoryError saying why the project's directory cannot be deleted (now, or at all)."""
    refusal = projects.delete_refusal(name)
    if refusal:
        raise FactoryError(refusal)
    row = _project_row(name)
    folder = Path(row["dir"])
    if row["board"] == "running" or _own_board_pid(folder):
        raise FactoryError(f"stop the board of {name} first")
    if row["board"] == "busy":
        raise FactoryError(f"port {row['port']} is in use, maybe by a board of {name} started in a terminal; "
                           "stop it before deleting the directory")
    if row["port"] is None and (folder / "config.yaml").is_file():
        raise FactoryError(f"cannot tell whether the board of {name} runs ({row['problem']}); fix it first, "
                           "or remove the project and delete the directory yourself")
    project_removal.check_no_shared_clones(name, folder)
    project_removal.check_no_agent_runs(folder)


def delete_project(name):
    """Delete the project's directory and unregister it; returns what was done, in words."""
    check_can_delete(name)
    folder = project_removal.delete(name)
    return f"{name} is no longer registered; " + (f"{folder} was deleted" if folder else "its directory was already gone")


def removal(name):
    """What the remove window shows: may the directory go too, and what goes with it."""
    row = _project_row(name)
    try:
        check_can_delete(name)
    except FactoryError as e:
        return {"dir": row["dir"], "can_delete": False, "reason": str(e), "losses": []}
    return {"dir": row["dir"], "can_delete": True, "reason": "", "losses": project_removal.losses(Path(row["dir"]))}


def board_action(name, action, form=None):
    row = _project_row(name)
    if action == "remove":
        if isinstance(form, dict) and form.get("delete_dir") is True:
            return delete_project(name)
        if row["board"] == "running":
            raise FactoryError(f"stop the board of {name} first")
        projects.unregister(name)
        return f"{name} is no longer registered; {row['dir']} was left as it is"
    if row["problem"]:
        raise FactoryError(f"project {name}: {row['problem']}")
    if action == "start" and row["board"] == "busy":
        raise FactoryError(f"port {row['port']} is used by something else (or by a board of this project "
                           f"started in a terminal); stop it, or give {name} its own dashboard_port in its config.yaml")
    ok, output = run_factory("--project", name, "serve" if action == "start" else "stop",
                             *(["--background"] if action == "start" else []))
    if not ok:
        raise FactoryError(output or f"could not {action} the board of {name}")
    return output


# ---- a project's settings --------------------------------------------------------------

def _config_file(name):
    folder = paths.registered_projects().get(name)
    if folder is None:
        raise FactoryError(f"no such project: {name}", code=404)
    file = Path(folder) / "config.yaml"
    if not file.is_file():
        raise FactoryError(f"project {name}: no config.yaml")
    return file


def settings(name):
    # the sandboxes found on this machine, so the form can say when the chosen one is missing
    return dict(project_config.current(_config_file(name)), sandboxes=project_config.sandbox_tools())


def save_settings(name, form):
    if not isinstance(form, dict):
        raise FactoryError("expected an object")
    form = dict(form)
    relabel_wanted = form.pop("relabel", False) is True     # the page asked, after warning, to rename existing labels
    create_pack = form.pop("create_pack", False) is True    # the page asked, after the owner said yes, to make the pack
    file = _config_file(name)
    said = []
    repos = form.get("repos")
    before = project_config.current(file)["repos"] if repos is not None else []
    made = []
    if isinstance(repos, list) and all(isinstance(r, dict) for r in repos):   # anything else is reported by the edit below
        problems = []
        wanted = [project_config._repo_entry(r) for r in project_config._repos(problems, {"repos": repos})]
        if problems:
            raise project_config.InvalidAnswers(problems)
        made = repo_edit.prepare(file.parent, before, wanted, said.append)
    try:
        result = relabel.edit(file, form, relabel_wanted, said.append, file.parent / "jobs", create_pack=create_pack)
    except Exception:
        import shutil
        for clone in made:               # the edit failed: take the clones this made away again
            shutil.rmtree(clone, ignore_errors=True)
        raise
    if repos is not None:
        repo_edit.finish(file.parent, before, project_config.current(file)["repos"], said.append)
    return {"settings": project_config.current(file), "relabeled": result["relabeled"], "notes": said}


# ---- making a project from the form ---------------------------------------------------

def web_dir(text):
    """The directory a form asked for: new or empty, inside the owner's home, never
    the engine. Empty text means the default place."""
    text = (text or "").strip()
    if not text:
        return None
    folder = Path(text).expanduser()
    if not folder.is_absolute() or ".." in folder.parts:
        raise FactoryError("directory: give an absolute path without '..'")
    folder = folder.resolve()
    home = Path.home().resolve()
    if folder == home or home not in folder.parents:
        raise FactoryError("directory: it must be inside your home directory")
    if folder == paths.ENGINE.resolve() or paths.ENGINE.resolve() in folder.parents:
        raise FactoryError("directory: not inside the factory's own directory")
    if folder.exists() and (not folder.is_dir() or any(folder.iterdir())):
        raise FactoryError("directory: it must not exist yet, or be empty (adopt an existing project "
                           "with the command line)")
    return folder


def answers_of(form):
    """The setup answers a form carries (only the keys the form has)."""
    def text(value):
        return value.strip() if isinstance(value, str) else ""
    for section in ("tracker", "ci"):
        if form.get(section) is not None and not isinstance(form[section], dict):
            raise FactoryError(f"{section}: expected an object")
    if form.get("repos") is not None and not isinstance(form["repos"], list):
        raise FactoryError("repos: expected a list")
    tracker = {k: text(v) for k, v in (form.get("tracker") or {}).items() if text(v)}
    ci = {k: text(v) for k, v in (form.get("ci") or {}).items() if text(v)}
    def repo(r):
        entry = {k: text(v) for k, v in r.items() if k in ("name", "origin", "upstream", "default_branch", "checks")}
        if isinstance(r.get("fork"), bool):
            entry["fork"] = r["fork"]
        return entry
    repos = [repo(r) for r in form.get("repos") or [] if isinstance(r, dict) and text(r.get("name"))]
    answers = {"project": {"owner": text(form.get("owner"))}, "tracker": tracker, "ci": ci, "repos": repos}
    if form.get("unattended") is not None:
        answers["scheduler"] = {"enabled": form["unattended"] is True}
    if text(form.get("profile")):
        answers["profiles"] = {"default": text(form["profile"])}
    return answers


def agent_info():
    """The agents a profile can use, and the profiles on this machine, for the pages' choices."""
    names = [n for n in agent_profiles.names() if agent_profiles.NAME.match(n)]
    return {"agents": [{"name": n, "usable": bool(a().capabilities)} for n, a in agents.ADAPTERS.items()],
            "profiles": names, "details": {n: agent_profiles.details(n) for n in names}}


def make_profile(form):
    """Make a profile from {name (default: the agent's), agent, model}; returns its name."""
    if not isinstance(form, dict):
        raise FactoryError("expected an object")
    agent = form.get("agent") if isinstance(form.get("agent"), str) else ""
    name = form["name"].strip() if isinstance(form.get("name"), str) and form["name"].strip() else agent
    model = form.get("model").strip() if isinstance(form.get("model"), str) else ""
    if name in agent_profiles.names():
        # the trap this was: an empty name is the agent's, and "claude" is usually taken already
        raise FactoryError(f"a profile named '{name}' already exists: give the new one another name, "
                           "or change the model of the one the project uses, above")
    agent_profiles.create(name, agent, "", model)
    return name


def set_profile_model(name, form):
    """Change a profile's model from {model}; "" goes back to the agent's default."""
    if not isinstance(form, dict) or not isinstance(form.get("model", ""), str):
        raise FactoryError("expected {model}")
    agent_profiles.set_model(name, form.get("model", ""))


def create_project(form):
    """Make a project from the form's fields; returns its directory. An `agent` in the form makes
    (or reuses) a profile of that name and sets it as the project's default."""
    if not isinstance(form, dict):
        raise FactoryError("expected a JSON object")
    name = (form.get("name") or "").strip() if isinstance(form.get("name"), str) else ""
    folder = web_dir(form.get("dir"))
    answers = answers_of(form)
    made = None
    agent = form.get("agent").strip() if isinstance(form.get("agent"), str) else ""
    if agent:
        if agent not in agents.ADAPTERS:
            raise FactoryError(f"unknown agent '{agent}'")
        if agent not in agent_profiles.names():
            made = make_profile({"agent": agent, "model": form.get("model")})
        answers["profiles"] = {"default": agent, "allowed": [agent]}
    try:
        return projects.create(name, str(folder) if folder else None, answers=answers, say=lambda s: None)
    except BaseException:
        if made:                          # the profile this call made goes with the failed project
            (agent_profiles.folder() / f"{made}.env").unlink(missing_ok=True)
        raise


# ---- the server -------------------------------------------------------------------------

class Handler(BaseHTTPRequestHandler):
    def log_message(self, fmt, *args):
        pass

    def _send(self, code, body, kind):
        data = body if isinstance(body, bytes) else body.encode()
        self.send_response(code)
        self.send_header("Content-Type", kind)
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(data)

    def _json(self, code, obj):
        self._send(code, json.dumps(obj), "application/json")

    def do_GET(self):
        if not localonly.local_request(self.headers, False):
            return self._json(403, {"error": "this hub only answers requests from this machine"})
        path = urlparse(self.path).path
        if path == "/" or path.startswith("/index"):
            return self._send(200, page.index(PAGE_DIR), "text/html; charset=utf-8")
        found = page.static(STATIC, path)
        if found:
            return self._send(200, found[1], found[0])
        if path == "/api/projects":
            return self._json(200, {"projects": rows(), "projects_file": str(paths.projects_file()),
                                    "home": str(Path.home())})
        if path == "/api/agents":
            return self._json(200, agent_info())
        match = SETTINGS_PATH.match(path) or REMOVAL_PATH.match(path)
        if match:
            try:
                if match.re is REMOVAL_PATH:
                    return self._json(200, removal(match.group(1)))
                return self._json(200, {"settings": settings(match.group(1))})
            except FactoryError as e:
                return self._json(404 if e.code == 404 else 400, {"error": str(e)})
            except Exception as e:  # say so, do not drop the connection
                return self._json(500, {"error": f"{type(e).__name__}: {e}"})
        self._json(404, {"error": "not found"})

    def do_POST(self):
        if not localonly.local_request(self.headers, True):
            return self._json(403, {"error": "this hub only answers requests from this machine"})
        # one check for every POST route, before anything is read, written or started
        if not localonly.authorized(self.headers):
            return self._json(403, {"error": localonly.LOCKED})
        if "application/json" not in (self.headers.get("Content-Type") or ""):
            return self._json(415, {"error": "send JSON"})
        path = urlparse(self.path).path
        try:
            length = int(self.headers.get("Content-Length") or 0)
            if length > 100_000:
                return self._json(413, {"error": "too much data"})
            form = json.loads(self.rfile.read(length) or b"{}")
        except ValueError:
            return self._json(400, {"error": "not valid JSON"})
        if path == "/api/unlock":
            return self._json(200, {"ok": True})   # the page tests a pasted key with this; it sets nothing
        try:
            if path == "/api/projects":
                folder = create_project(form)
                return self._json(200, {"ok": True, "dir": str(folder)})
            if path == "/api/profiles":
                made = make_profile(form)           # first: the list that follows includes it
                return self._json(200, dict(agent_info(), ok=True, made=made))
            match = PROFILE_DELETE_PATH.match(path)
            if match:
                agent_profiles.remove(match.group(1))
                return self._json(200, dict(agent_info(), ok=True))
            match = PROFILE_MODEL_PATH.match(path)
            if match:
                set_profile_model(match.group(1), form)
                return self._json(200, dict(agent_info(), ok=True))
            match = SETTINGS_PATH.match(path)
            if match:
                return self._json(200, dict(save_settings(match.group(1), form), ok=True))
            match = NAME_PATH.match(path)
            if match:
                return self._json(200, {"ok": True, "output": board_action(*match.groups(), form)})
        except project_config.InvalidAnswers as e:
            return self._json(400, {"error": "some answers are not valid", "problems": e.problems})
        except project_config.PackNeeded as e:     # nothing was written: the page asks whether to make a pack there
            return self._json(400, {"error": str(e), "ask": "create_pack", "path": e.path})
        except FactoryError as e:
            return self._json(404 if e.code == 404 else 400, {"error": str(e)})
        except Exception as e:  # e.g. a folder that cannot be written: say so, do not drop the connection
            return self._json(500, {"error": f"{type(e).__name__}: {e}"})
        self._json(404, {"error": "not found"})


def make_server(port=None):
    return ThreadingHTTPServer(("127.0.0.1", hub_port() if port is None else port), Handler)


def main(argv=None):
    argv = sys.argv[1:] if argv is None else argv
    webkey.load_or_create()               # the key every POST needs; `factory key` prints it
    server = make_server()
    url = f"http://127.0.0.1:{server.server_address[1]}/"
    print(f"software-factory hub: {url} (Ctrl-C to stop)")
    if "--no-open" not in argv:
        threading.Timer(0.3, lambda: __import__("webbrowser").open(url)).start()
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\nbye")
