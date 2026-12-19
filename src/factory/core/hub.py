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
from factory.core import agent_profiles, confirm_modal, localonly, relabel, paths, project_config, projects, serve
from factory.errors import FactoryError

DEFAULT_PORT = 8760
SETTINGS_PATH = re.compile(r"^/api/projects/([A-Za-z0-9][A-Za-z0-9_-]*)/settings$")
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
    from factory.core.jsonio import read_jsonl
    return sum(1 for d in read_jsonl(folder / "jobs" / ".decisions.json") if d.get("status") == "pending")


def rows():
    """One entry per registered project."""
    from factory import config
    out = []
    for name, folder, state in projects.listing():
        row = {"name": name, "dir": str(folder), "problem": state, "port": None, "board": "stopped", "url": "",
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


def board_action(name, action):
    row = next((r for r in rows() if r["name"] == name), None)
    if row is None:
        raise FactoryError(f"no such project: {name}", code=404)
    if action == "remove":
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
    return project_config.current(_config_file(name))


def save_settings(name, form):
    if not isinstance(form, dict):
        raise FactoryError("expected an object")
    form = dict(form)
    relabel_wanted = form.pop("relabel", False) is True     # the page asked, after warning, to rename existing labels
    file = _config_file(name)
    said = []
    result = relabel.edit(file, form, relabel_wanted, said.append, file.parent / "jobs")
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
    return {"agents": [{"name": n, "usable": bool(a().capabilities)} for n, a in agents.ADAPTERS.items()],
            "profiles": agent_profiles.names()}


def make_profile(form):
    """Make a profile from {name (default: the agent's), agent, model}; returns its name."""
    if not isinstance(form, dict):
        raise FactoryError("expected an object")
    agent = form.get("agent") if isinstance(form.get("agent"), str) else ""
    name = form["name"].strip() if isinstance(form.get("name"), str) and form["name"].strip() else agent
    model = form.get("model").strip() if isinstance(form.get("model"), str) else ""
    agent_profiles.create(name, agent, "", model)
    return name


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
            return self._send(200, PAGE, "text/html; charset=utf-8")
        if path == "/api/projects":
            return self._json(200, {"projects": rows(), "projects_file": str(paths.projects_file()),
                                    "home": str(Path.home())})
        if path == "/api/agents":
            return self._json(200, agent_info())
        match = SETTINGS_PATH.match(path)
        if match:
            try:
                return self._json(200, {"settings": settings(match.group(1))})
            except FactoryError as e:
                return self._json(404 if e.code == 404 else 400, {"error": str(e)})
        self._json(404, {"error": "not found"})

    def do_POST(self):
        if not localonly.local_request(self.headers, True):
            return self._json(403, {"error": "this hub only answers requests from this machine"})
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
        try:
            if path == "/api/projects":
                folder = create_project(form)
                return self._json(200, {"ok": True, "dir": str(folder)})
            if path == "/api/profiles":
                made = make_profile(form)           # first: the list that follows includes it
                return self._json(200, dict(agent_info(), ok=True, made=made))
            match = SETTINGS_PATH.match(path)
            if match:
                return self._json(200, dict(save_settings(match.group(1), form), ok=True))
            match = NAME_PATH.match(path)
            if match:
                return self._json(200, {"ok": True, "output": board_action(*match.groups())})
        except project_config.InvalidAnswers as e:
            return self._json(400, {"error": "some answers are not valid", "problems": e.problems})
        except FactoryError as e:
            return self._json(404 if e.code == 404 else 400, {"error": str(e)})
        except Exception as e:  # e.g. a folder that cannot be written: say so, do not drop the connection
            return self._json(500, {"error": f"{type(e).__name__}: {e}"})
        self._json(404, {"error": "not found"})


def make_server(port=None):
    return ThreadingHTTPServer(("127.0.0.1", hub_port() if port is None else port), Handler)


def main(argv=None):
    argv = sys.argv[1:] if argv is None else argv
    server = make_server()
    url = f"http://127.0.0.1:{server.server_address[1]}/"
    print(f"software-factory hub: {url} (Ctrl-C to stop)")
    if "--no-open" not in argv:
        threading.Timer(0.3, lambda: __import__("webbrowser").open(url)).start()
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\nbye")


PAGE = r"""<!doctype html>
<html lang="en"><head><meta charset="utf-8"><title>software-factory</title>
<meta name="viewport" content="width=device-width, initial-scale=1">
<style>
:root { color-scheme: light dark; --bg:#f6f7f9; --card:#fff; --ink:#1c2230; --mute:#667085; --line:#d9dee7; --acc:#2557d6; --ok:#1a7f4b; --bad:#b42318; --warn:#9a6700; }
@media (prefers-color-scheme: dark) { :root { --bg:#12151c; --card:#1b2030; --ink:#e6e9f0; --mute:#98a2b3; --line:#2b3246; --acc:#7da2ff; --ok:#4cc38a; --bad:#ff8a80; --warn:#e3b341; } }
* { box-sizing: border-box; }
body { margin:0; font:15px/1.45 system-ui,sans-serif; background:var(--bg); color:var(--ink); }
header { display:flex; align-items:center; gap:12px; padding:16px 24px; border-bottom:1px solid var(--line); }
header h1 { font-size:18px; margin:0; flex:1; }
main { max-width:900px; margin:24px auto; padding:0 16px; }
button { font:inherit; padding:6px 12px; border:1px solid var(--line); border-radius:6px; background:var(--card); color:var(--ink); cursor:pointer; }
button.primary { background:var(--acc); border-color:var(--acc); color:#fff; }
button:disabled { opacity:.5; cursor:default; }
.card { background:var(--card); border:1px solid var(--line); border-radius:10px; padding:14px 16px; margin-bottom:12px; display:flex; gap:12px; align-items:center; }
.card .who { flex:1; min-width:0; } .card .name { font-weight:600; } .card .dir { color:var(--mute); font-size:13px; overflow-wrap:anywhere; }
.chip { font-size:12px; padding:2px 8px; border-radius:99px; border:1px solid var(--line); color:var(--mute); }
.chip.running { color:var(--ok); border-color:var(--ok); } .chip.busy, .chip.problem { color:var(--bad); border-color:var(--bad); }
.empty { color:var(--mute); text-align:center; padding:32px 0; }
form { background:var(--card); border:1px solid var(--line); border-radius:10px; padding:16px; margin-bottom:16px; }
[hidden] { display:none !important; }   /* a class that sets display (.row) must not show a hidden field */
label { display:block; font-size:13px; color:var(--mute); margin:10px 0 3px; }
input, select { font:inherit; width:100%; padding:6px 8px; border:1px solid var(--line); border-radius:6px; background:var(--bg); color:var(--ink); }
.row { display:grid; grid-template-columns:1fr 1fr; gap:12px; } .repo { display:grid; grid-template-columns:1fr 2fr 1fr; gap:8px; margin-bottom:6px; } .repo .r-forklabel, .repo .r-upstream { grid-column:1 / -1; }
.overlay { position:fixed; inset:0; z-index:50; background:rgba(0,0,0,.5); display:flex; align-items:flex-start; justify-content:center; padding:5vh 16px; overflow:auto; }
.overlay form { width:100%; max-width:640px; margin:0; }
.tabs { display:flex; gap:4px; flex-wrap:wrap; border-bottom:1px solid var(--line); margin:12px 0 4px; }
.tabs button { border:0; border-bottom:2px solid transparent; border-radius:6px 6px 0 0; background:none; }
.tabs button.on { border-bottom-color:var(--acc); font-weight:600; }
.panel { min-height:220px; max-height:52vh; overflow:auto; padding:0 2px 8px; }
.err { color:var(--bad); margin:10px 0 0; white-space:pre-wrap; } .note { color:var(--mute); font-size:13px; }
</style></head><body>
<header><h1>software-factory</h1><button class="primary" id="new">new project</button></header>
<main>
<form id="form" hidden autocomplete="off">
  <div class="row">
    <div><label for="f-name">Name</label><input id="f-name" required placeholder="scrubby" pattern="[A-Za-z0-9][A-Za-z0-9_-]*"></div>
    <div><label for="f-owner">Your username on the tracker/forge</label><input id="f-owner"></div>
  </div>
  <label for="f-dir">Directory <span class="note">(empty = the default place; must be new or empty, inside your home)</span></label>
  <input id="f-dir" placeholder="/Users/you/projects/scrubby">
  <div class="row">
    <div><label for="f-tracker">Tasks come from</label>
      <select id="f-tracker"><option>local</option><option>github</option><option>gitlab</option><option>jira</option></select></div>
    <div><label for="f-ci">CI</label>
      <select id="f-ci"><option>none</option><option>github-actions</option><option>gitlab-ci</option><option>zuul</option></select></div>
  </div>
  <div class="row">
    <div><label for="f-agent">Agent that does the work</label><select id="f-agent"><option value="">choose later</option></select></div>
    <div><label for="f-model">Model <span class="note">(opencode: provider/model; others: optional)</span></label><input id="f-model" placeholder="the agent's default"></div>
  </div>
  <p class="note" id="f-agent-note">An agent is needed before any task can start. This makes a profile named after the agent (using its login on this machine), or reuses the one that exists.</p>
  <div id="t-repo" hidden><label for="f-trepo">Repository with the issues (owner/name)</label><input id="f-trepo"></div>
  <div id="t-jira" hidden><label for="f-tproject">Jira project key</label><input id="f-tproject"></div>
  <div id="c-zuul" hidden class="row"><div><label for="f-zapi">Zuul API URL</label><input id="f-zapi"></div><div><label for="f-ztenant">Zuul tenant</label><input id="f-ztenant"></div></div>
  <label>Repositories <span class="note">(the code the project works on)</span></label>
  <div id="repos"></div>
  <button type="button" id="add-repo">add a repository</button>
  <label style="display:flex;gap:8px;align-items:center"><input type="checkbox" id="f-unattended" style="width:auto"> Work on waiting tasks by itself (unattended work)</label>
  <p class="note">Off by default: nothing starts unless you start it from the board. You can change it later in the project's settings.</p>
  <p class="note">Everything that leaves your machine stays on "ask": you approve it on the project's board.</p>
  <div class="err" id="form-err"></div>
  <p><button class="primary" type="submit" id="create">create project</button> <button type="button" id="cancel">cancel</button></p>
</form>
<div id="overlay" class="overlay" hidden><form id="settings" autocomplete="off">
  <h2 id="s-title" style="margin:0 0 4px;font-size:16px"></h2>
  <div class="note">Only these sections are changed; everything else in config.yaml, comments included, stays as it is. A backup is kept.</div>
  <div class="tabs" id="s-tabs" role="tablist"></div>
  <div id="s-fields"></div>
  <div class="err" id="s-err"></div>
  <p><button type="submit" class="primary">save</button> <button type="button" id="s-cancel">cancel</button></p>
</form></div>
<div class="err" id="notice" hidden></div>
<div id="list"></div>
</main>
<script>
const $ = (id) => document.getElementById(id);
function el(tag, props, ...kids) {
  const e = Object.assign(document.createElement(tag), props || {});
  for (const k of kids) e.append(k);
  return e;
}
async function api(path, body) {
  const r = await fetch(path, body === undefined ? {} : {method: "POST", headers: {"Content-Type": "application/json"}, body: JSON.stringify(body)});
  const data = await r.json().catch(() => ({error: "bad answer"}));
  if (!r.ok) throw Object.assign(new Error(data.error || r.statusText), {problems: data.problems});
  return data;
}
const POLICY_CHOICES = {new_task: ["show", "start"], log_download: ["auto", "never"]};
const POLICY_HELP = {
  after_spec_approval: "start building as soon as you approve a spec",
  auto_fix: "let the builder edit and check code locally",
  push: "push a branch to your fork",
  open_mr: "open the merge / pull request",
  recheck_comment: "comment 'recheck' on test-only merge requests (Zuul)",
  review_replies: "reply to review comments",
  tracker_comment: "comment on the task",
  push_comment: "comment on the task after each push (the merge request already shows it)",
  tracker_label: "add labels to the task",
  tracker_refine_label: "label a task that needs refining",
  tracker_assign: "assign a task to you when it is not yours yet (one held by someone else always asks)",
  tracker_transition: "move the task to In Progress",
  tracker_close: "close the task once every merge request is merged",
  tracker_story_points: "set story points on the task",
  sync_fork: "keep your forks up to date (never = update without pushing)",
  log_download: "download failed CI logs (Zuul)",
  new_task: "show new waiting tasks, or start them by itself"};
let editing = null;
function field(label, node, help) {
  const wrap = el("div", {}, el("label", {textContent: label}), node);
  if (help) wrap.append(el("div", {className: "note", textContent: help}));
  return wrap;
}
function choice(options, value) {
  const s = el("select", {});
  for (const o of options) s.append(el("option", {textContent: o || "(none)", value: o, selected: o === value}));
  return s;
}
function group(title, help) {
  const body = el("div", {className: "gbody"});
  const d = el("div", {className: "panel", role: "tabpanel"});
  if (help) d.append(el("div", {className: "note", textContent: help}));
  d.append(body);
  return {title, d, body};
}
function selectTab(i) {
  editing.tabs.forEach((g, n) => { g.d.hidden = n !== i; g.button.className = n === i ? "on" : ""; });
}
function setSettingsOpen(on) { $("overlay").hidden = !on; }
function showError(text) { $("notice").textContent = text; $("notice").hidden = !text; }
async function openSettings(name) {
  let data;
  try { data = (await api("/api/projects/" + encodeURIComponent(name) + "/settings")).settings; }
  catch (e) { showError(e.message); return; }
  showError("");
  editing = {name, data, inputs: {}, wraps: {}};
  const box = $("s-fields");
  box.replaceChildren();
  const add = (parent, key, node, label, help) => {
    editing.inputs[key] = node;
    editing.wraps[key] = field(label, node, help);
    parent.append(editing.wraps[key]);
  };
  const check = (on) => el("input", {type: "checkbox", checked: !!on, style: "width:auto"});
  $("s-title").textContent = "Settings of " + name;

  const tasks = group("Tasks");
  add(tasks.body, "tracker.type", choice(["local", "github", "gitlab", "jira"], data.tracker.type), "Tasks come from");
  add(tasks.body, "tracker.repo", el("input", {value: data.tracker.repo || "", placeholder: "owner/name"}), "Repository with the issues");
  add(tasks.body, "tracker.project", el("input", {value: data.tracker.project || "", placeholder: "KEY"}), "Jira project key");
  const prefixes = data.prefixes || {label: "factory", branch: "factory/"};
  add(tasks.body, "prefixes.label", el("input", {value: prefixes.label, placeholder: "factory"}), "Label prefix",
      "the factory labels tasks " + (prefixes.label || "<prefix>") + ":todo, :in-progress, :done ... Changing it asks what to do with labels already on tasks");
  add(tasks.body, "prefixes.branch", el("input", {value: prefixes.branch, placeholder: "factory/"}), "Branch prefix",
      "branches the factory makes start with this");
  const todo = data.tracker.todo || {};
  add(tasks.body, "tracker.todo.assigned", check(todo.assigned !== false), "Waiting tasks: those assigned to me");
  add(tasks.body, "tracker.todo.labels", el("input", {value: (todo.labels || []).join(", "), placeholder: "default: " + (prefixes.label ? prefixes.label + ":" : "") + "todo"}),
      "Waiting tasks: or carrying one of these labels", "comma separated");
  add(tasks.body, "tracker.todo.query", el("input", {value: todo.query || "", placeholder: "project = KEY AND ..."}),
      "Jira: waiting tasks by your own query", "your own JQL; replaces the two rules above");

  const ci = group("CI");
  add(ci.body, "ci.type", choice(["none", "github-actions", "gitlab-ci", "zuul"], data.ci.type), "CI");
  add(ci.body, "ci.api", el("input", {value: data.ci.api || ""}), "Zuul API URL");
  add(ci.body, "ci.tenant", el("input", {value: data.ci.tenant || ""}), "Zuul tenant");

  const sched = group("Unattended work",
    "Off: nothing starts unless you start it from the board. On: the factory looks for waiting tasks on its own and works on them, within the approvals below.");
  add(sched.body, "scheduler.enabled", check(data.scheduler.enabled), "Work on waiting tasks by itself");
  add(sched.body, "scheduler.interval_minutes", el("input", {type: "number", min: "1", value: data.scheduler.interval_minutes}), "Look every (minutes)");

  const pol = group("Approvals",
    "What the factory may do without asking. "+
    "ask = it waits for you on the board; auto = it just does it; never = it does not. Merging is always never.");
  for (const [k, v] of Object.entries(data.policy))
    add(pol.body, "policy." + k, choice(POLICY_CHOICES[k] || ["auto", "ask", "never"], v), k.replace(/_/g, " "), POLICY_HELP[k] || "");

  const pr = data.profiles || {};
  try { AGENTS = await api("/api/agents"); } catch (e) { /* the tab then only shows the current value */ }
  const prof = group("Agent accounts",
    "An agent profile says which agent works on the project's tasks (claude, opencode, codex or agy) and with which model. One is needed before any task can start.");
  const known = AGENTS.profiles.slice();
  if (pr.default && !known.includes(pr.default)) known.push(pr.default);
  add(prof.body, "profiles.default", choice(["", ...known], pr.default || ""), "Profile this project uses", known.length ? "the profiles found on this machine" : "none on this machine yet: make one below");
  add(prof.body, "profiles.allowed", el("input", {value: (pr.allowed || []).join(", ")}), "Other profiles that may be used", "comma separated; the one above is always allowed");
  prof.body.append(el("h3", {textContent: "Make a profile", style: "margin:14px 0 0;font-size:14px"}));
  const agentSel = choice(AGENTS.agents.map(a => a.name), "claude"), nameIn = el("input", {placeholder: "same as the agent"}), modelIn = el("input", {placeholder: "the agent's default"});
  prof.body.append(field("Agent", agentSel), field("Profile name", nameIn), field("Model", modelIn, "opencode needs provider/model; agy cannot be used yet"));
  const msg = el("div", {className: "note"});
  prof.body.append(el("button", {type: "button", textContent: "make profile", onclick: async () => {
    try {
      const r = await api("/api/profiles", {agent: agentSel.value, name: nameIn.value, model: modelIn.value});
      AGENTS = r;
      const sel = editing.inputs["profiles.default"];
      sel.append(el("option", {textContent: r.made, selected: true}));
      msg.textContent = "made " + r.made + " and chose it; save to keep the choice";
    } catch (e) { msg.textContent = [e.message, ...(e.problems || [])].join("\n"); }
  }}), msg);

  editing.tabs = [tasks, ci, sched, pol, prof];
  const bar = $("s-tabs");
  bar.replaceChildren();
  editing.tabs.forEach((g, i) => {
    g.button = el("button", {type: "button", textContent: g.title, role: "tab", onclick: () => selectTab(i)});
    bar.append(g.button);
    box.append(g.d);
  });
  selectTab(0);
  for (const k of ["tracker.type", "ci.type", "scheduler.enabled"]) editing.inputs[k].onchange = syncSettings;
  syncSettings();
  $("s-err").textContent = "";
  setSettingsOpen(true);
}
// show only the fields that apply to the chosen tracker, CI and unattended-work setting
function syncSettings() {
  const v = k => editing.inputs[k].type === "checkbox" ? editing.inputs[k].checked : editing.inputs[k].value;
  const tracker = v("tracker.type"), forge = tracker === "github" || tracker === "gitlab";
  const show = (k, on) => { editing.wraps[k].hidden = !on; };
  show("tracker.repo", forge);
  show("tracker.project", tracker === "jira");
  show("tracker.todo.assigned", tracker !== "local");
  show("tracker.todo.labels", tracker !== "local");
  show("tracker.todo.query", tracker === "jira");
  show("ci.api", v("ci.type") === "zuul");
  show("ci.tenant", v("ci.type") === "zuul");
  show("scheduler.interval_minutes", v("scheduler.enabled"));
}
function settingsChanges() {
  const get = k => { const n = editing.inputs[k]; return n.type === "checkbox" ? n.checked : n.value; };
  const changes = {scheduler: {enabled: get("scheduler.enabled")},
    policy: {}, ci: {type: get("ci.type")}, tracker: {type: get("tracker.type")}};
  const was = editing.data.prefixes || {label: "factory", branch: "factory/"};
  const label = get("prefixes.label").trim(), branch = get("prefixes.branch").trim();
  if (label !== was.label || branch !== was.branch) changes.prefixes = {label, branch};   // only when changed
  if (changes.scheduler.enabled) changes.scheduler.interval_minutes = get("scheduler.interval_minutes");
  for (const k of Object.keys(editing.data.policy)) changes.policy[k] = get("policy." + k);
  const dflt = get("profiles.default").trim();
  const others = get("profiles.allowed").split(",").map(s => s.trim()).filter(Boolean);
  changes.profiles = dflt ? {default: dflt, allowed: [dflt, ...others.filter(o => o !== dflt)]} : {};
  if (changes.ci.type === "zuul") { changes.ci.api = get("ci.api"); changes.ci.tenant = get("ci.tenant"); }
  if (["github", "gitlab"].includes(changes.tracker.type)) changes.tracker.repo = get("tracker.repo");
  if (changes.tracker.type === "jira") changes.tracker.project = get("tracker.project");
  if (changes.tracker.type !== "local") {
    // send the filter when there already is one, or when the owner changed it from the default
    const before = editing.data.tracker.todo, assigned = get("tracker.todo.assigned"), query = get("tracker.todo.query").trim();
    const labels = get("tracker.todo.labels").split(",").map(s => s.trim()).filter(Boolean);
    if (before || !assigned || labels.length || query) {
      const todo = {assigned, labels};
      if (changes.tracker.type === "jira" && query) todo.query = query;
      changes.tracker.todo = todo;
    }
  }
  return changes;
}
// a changed label prefix is warned about and then asked about: labels already on tasks keep the old one
async function saveSettings() {
  const changes = settingsChanges();
  const was = (editing.data.prefixes || {}).label, now = changes.prefixes && changes.prefixes.label;
  if (now !== undefined && now !== was) {
    if (!await confirmModal(`Change the label prefix from "${was}" to "${now}"?\n\nLabels already on tasks keep "${was}:". From now on the factory looks for "${now}:", so a task labelled "${was}:todo" stops being listed as waiting.`,
        {yes: "Change it", no: "Keep it"})) return false;
    changes.relabel = await confirmModal(`Rename the existing "${was}:" labels to "${now}:" on this project's tasks?\n\nIt writes to the tracker, on every task the factory has a job for and on the waiting ones. Leave them to rename by hand, or later.`,
        {yes: "Rename them", no: "Leave them"});
  }
  const answer = await api("/api/projects/" + encodeURIComponent(editing.name) + "/settings", changes);
  const done = answer.relabeled;
  if (done && done.errors && done.errors.length) throw Object.assign(new Error("Some labels could not be renamed:"), {problems: done.errors});
  showError(done ? `Renamed ${done.labels} label(s) on ${done.tasks} task(s).` : "");
  return true;
}
$("settings").onsubmit = async ev => {
  ev.preventDefault();
  try {
    if (await saveSettings()) { setSettingsOpen(false); load(); }
  } catch (e) { $("s-err").textContent = [e.message, ...(e.problems || [])].join("\n"); }
};
$("s-cancel").onclick = () => setSettingsOpen(false);
$("overlay").onclick = ev => { if (ev.target === $("overlay")) setSettingsOpen(false); };
document.addEventListener("keydown", ev => { if (ev.key === "Escape") setSettingsOpen(false); });
async function load() {
  const data = await api("/api/projects");
  const list = $("list");
  list.replaceChildren();
  if (!data.projects.length) list.append(el("div", {className: "empty", textContent: "No projects yet. Make one with \"new project\"."}));
  for (const p of data.projects) {
    const state = p.problem ? "problem" : p.board;
    const label = p.problem ? p.problem : p.board === "running" ? "board running on " + p.port : p.board === "busy" ? "port " + p.port + " is in use (another program, or a board started in a terminal)" : "board stopped";
    const card = el("div", {className: "card"},
      el("div", {className: "who"}, el("div", {className: "name", textContent: p.name}), el("div", {className: "dir", textContent: p.dir})),
      el("span", {className: "chip " + state, textContent: label}));
    if (p.waiting) card.append(el("span", {className: "chip busy", textContent: p.waiting + (p.waiting === 1 ? " approval waiting" : " approvals waiting"), title: "decide on this project's board"}));
    if (p.board === "running") {
      card.append(el("button", {textContent: "open", onclick: () => window.open(p.url, "_blank")}));
      card.append(el("button", {textContent: "stop", onclick: () => act(p.name, "stop")}));
    } else if (!p.problem) {
      card.append(el("button", {textContent: "start board", className: "primary", disabled: p.board === "busy", onclick: () => act(p.name, "start")}));
    }
    if (!p.problem) card.append(el("button", {textContent: "settings", onclick: () => openSettings(p.name)}));
    if (p.board !== "running") card.append(el("button", {textContent: "remove", title: "unregister; the directory is kept", onclick: async () => {
      if (await confirmModal("Remove " + p.name + " from the list? Its directory " + p.dir + " is not deleted.")) act(p.name, "remove");
    }}));
    list.append(card);
  }
}
async function act(name, what) {
  try { showError(""); await api("/api/projects/" + encodeURIComponent(name) + "/" + what, {}); } catch (e) { showError(e.message); }
  load();
}
function addRepo() {
  const row = el("div", {className: "repo"},
    el("input", {placeholder: "name", className: "r-name"}),
    el("input", {placeholder: "clone URL (git@github.com:you/app.git)", className: "r-origin"}),
    el("input", {placeholder: "check command", className: "r-checks"}),
    el("label", {className: "r-forklabel", style: "display:flex;gap:8px;align-items:center;margin:2px 0"},
      el("input", {type: "checkbox", className: "r-fork", style: "width:auto"}), "fork of another repository"),
    el("input", {placeholder: "upstream URL: the original repository, where pull requests go", className: "r-upstream", hidden: true}));
  const fork = row.querySelector(".r-fork"), up = row.querySelector(".r-upstream");
  fork.onchange = () => { up.hidden = !fork.checked; if (!fork.checked) up.value = ""; };
  $("repos").append(row);
}
function syncFields() {
  const t = $("f-tracker").value;
  $("t-repo").hidden = !(t === "github" || t === "gitlab");
  $("t-jira").hidden = t !== "jira";
  $("c-zuul").hidden = $("f-ci").value !== "zuul";
}
$("f-tracker").onchange = $("f-ci").onchange = syncFields;
$("new").onclick = () => { $("form").hidden = false; if (!$("repos").children.length) addRepo(); $("f-name").focus(); };
$("cancel").onclick = () => { $("form").hidden = true; };
$("add-repo").onclick = addRepo;
$("form").onsubmit = async (ev) => {
  ev.preventDefault();
  $("form-err").textContent = "";
  const tracker = {type: $("f-tracker").value};
  if ($("f-tracker").value === "jira") tracker.project = $("f-tproject").value;
  if (!$("t-repo").hidden) tracker.repo = $("f-trepo").value;
  const ci = {type: $("f-ci").value};
  if (ci.type === "zuul") { ci.api = $("f-zapi").value; ci.tenant = $("f-ztenant").value; }
  const repos = [...document.querySelectorAll("#repos .repo")].map(r => ({
    name: r.querySelector(".r-name").value, origin: r.querySelector(".r-origin").value, checks: r.querySelector(".r-checks").value,
    fork: r.querySelector(".r-fork").checked, upstream: r.querySelector(".r-upstream").value}));
  $("create").disabled = true;
  try {
    await api("/api/projects", {name: $("f-name").value, owner: $("f-owner").value, dir: $("f-dir").value, tracker, ci, repos, unattended: $("f-unattended").checked, agent: $("f-agent").value, model: $("f-model").value});
    $("form").reset(); $("repos").replaceChildren(); $("form").hidden = true; syncFields();
    load();
  } catch (e) {
    $("form-err").textContent = [e.message, ...(e.problems || [])].join("\n  - ");
  } finally { $("create").disabled = false; }
};
async function loadAgents() {
  try {
    AGENTS = await api("/api/agents");
    for (const a of AGENTS.agents) $("f-agent").append(el("option", {value: a.name, textContent: a.name + (a.usable ? "" : " (cannot be restricted yet: not usable)")}));
  } catch (e) { showError(e.message); }
}
let AGENTS = {agents: [], profiles: []};
syncFields(); loadAgents(); load(); setInterval(load, 5000);
</script></body></html>
"""
PAGE = PAGE.replace("</style>", confirm_modal.CSS + "</style>", 1).replace("<script>\n", "<script>" + confirm_modal.JS + "\n", 1)
