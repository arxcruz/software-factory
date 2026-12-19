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
