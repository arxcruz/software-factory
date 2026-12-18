// Runs the hub page's script against a tiny fake DOM and checks the settings panel:
// which fields show for which tracker/CI, and what a save sends.  usage: node hub_settings.js <script.js>
const fs = require("fs");
class Node {
  constructor(tag) { this.tag = tag; this.children = []; this.hidden = false; this.style = {}; this._text = ""; this.onchange = null; }
  append(...k) { for (const c of k) this.children.push(c); }
  replaceChildren(...k) { this.children = k; }
  set textContent(v) { this._text = v; } get textContent() { return this._text; }
  // a <select>'s value is its selected option (or the first), as in a browser, unless set directly
  get value() {
    if (this._value !== undefined) return this._value;
    if (this.tag !== "select") return "";
    const chosen = this.children.find(o => o.selected) || this.children[0];
    return chosen ? (chosen._value !== undefined ? chosen._value : chosen._text) : "";
  }
  set value(v) { this._value = v; }
  scrollIntoView() {} focus() {} querySelector() { return new Node("x"); }
  all() { return this.children.flatMap(c => typeof c === "string" ? [] : [c, ...c.all()]); }
}
const byId = {};
const document = {
  createElement: tag => new Node(tag),
  getElementById: id => byId[id] ??= new Node("div"),
  querySelectorAll: () => [],
  addEventListener() {},
};
for (const [key, val] of Object.entries({location: {}, window: {open() {}}, setInterval() {}, confirm: () => true})) globalThis[key] = val;
globalThis.document = document;
let settings = null, posted = null;
globalThis.fetch = async (path, init) => {
  if (init && init.method === "POST") { posted = JSON.parse(init.body); return {ok: true, json: async () => ({ok: true, settings})}; }
  if (path === "/api/agents") return {ok: true, json: async () => ({agents: [{name: "claude", usable: true}, {name: "agy", usable: false}], profiles: ["work"]})};
  if (path.endsWith("/settings")) return {ok: true, json: async () => ({settings})};
  return {ok: true, json: async () => ({projects: []})};
};
const code = fs.readFileSync(process.argv[2], "utf8");
const run = new Function(code + "\nreturn {openSettings, settingsChanges, syncSettings, get editing() { return editing; }};");
const base = () => ({scheduler: {enabled: false, interval_minutes: 15}, policy: {push: "ask", new_task: "show"},
  profiles: {}, tracker: {type: "github", repo: "o/r"}, ci: {type: "github-actions"}});
let failed = 0;
const check = (name, ok) => { if (!ok) { failed++; console.log("FAIL", name); } };
(async () => {
  const page = run();
  settings = base();
  await page.openSettings("p");
  const e = page.editing, shown = k => !e.wraps[k].hidden;
  check("github shows repo", shown("tracker.repo"));
  check("github hides jira project and query", !shown("tracker.project") && !shown("tracker.todo.query"));
  check("github shows the todo rules", shown("tracker.todo.assigned") && shown("tracker.todo.labels"));
  check("github actions hides zuul fields", !shown("ci.api") && !shown("ci.tenant"));
  check("scheduler off hides the interval", !shown("scheduler.interval_minutes"));
  e.inputs["ci.type"].value = "zuul"; page.syncSettings();
  check("zuul shows its fields", shown("ci.api") && shown("ci.tenant"));
  e.inputs["tracker.type"].value = "jira"; page.syncSettings();
  check("jira shows project and query, hides repo", shown("tracker.project") && shown("tracker.todo.query") && !shown("tracker.repo"));
  e.inputs["tracker.type"].value = "local"; page.syncSettings();
  check("local hides every task rule", !shown("tracker.todo.assigned") && !shown("tracker.todo.labels"));
  e.inputs["scheduler.enabled"].checked = true; page.syncSettings();
  check("scheduler on shows the interval", shown("scheduler.interval_minutes"));
  // what a save sends
  settings = base(); await page.openSettings("p");
  let c = page.settingsChanges();
  check("untouched: no todo block and no interval sent", c.tracker.todo === undefined && c.scheduler.interval_minutes === undefined);
  check("untouched: no zuul keys", c.ci.api === undefined && c.tracker.repo === "o/r");
  page.editing.inputs["tracker.todo.labels"].value = "ready, next";
  page.editing.inputs["tracker.todo.assigned"].checked = false;
  c = page.settingsChanges();
  check("changed filter is sent", JSON.stringify(c.tracker.todo) === JSON.stringify({assigned: false, labels: ["ready", "next"]}));
  const tabs = document.getElementById("s-tabs").children, panels = document.getElementById("s-fields").children;
  const names = tabs.map(b => b._text);
  check("tabs: " + names.join("|"), JSON.stringify(names) === JSON.stringify(["Tasks", "CI", "Unattended work", "Approvals", "Agent accounts"]));
  const visible = () => document.getElementById("s-fields").children.map(p => !p.hidden);
  check("the first tab is the one shown", JSON.stringify(visible()) === "[true,false,false,false,false]" && tabs[0].className === "on");
  tabs[3].onclick();
  check("clicking a tab shows only it", JSON.stringify(visible()) === "[false,false,false,true,false]" && tabs[3].className === "on" && tabs[0].className === "");
  check("approvals lists the policy fields", panels[3].all().some(n => n.tag === "select"));
  check("the modal is open after opening settings", document.getElementById("overlay").hidden === false);
  document.getElementById("s-cancel").onclick();
  check("cancel closes the modal", document.getElementById("overlay").hidden === true);
  await page.openSettings("p");
  const profile = page.editing.inputs["profiles.default"];
  check("the profile choice lists (none) and the profiles on this machine", JSON.stringify(profile.children.map(o => o._value)) === '["","work"]');
  profile.value = "work";
  check("choosing a profile sends it as the default and the only one allowed", JSON.stringify(page.settingsChanges().profiles) === '{"default":"work","allowed":["work"]}');
  profile.value = "";
  check("(none) sends an empty profiles section", JSON.stringify(page.settingsChanges().profiles) === "{}");
  check("reopening starts on the first tab", JSON.stringify(visible()) === "[true,false,false,false,false]");
  console.log(failed ? failed + " failed" : "ok");
  process.exit(failed ? 1 : 0);
})();
