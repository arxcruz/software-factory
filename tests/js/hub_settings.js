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
  scrollIntoView() {} focus() {} querySelector() { return new Node("x"); } remove() {} setAttribute() {}
  all() { return this.children.flatMap(c => typeof c === "string" ? [] : [c, ...c.all()]); }
}
const byId = {};
// the yes/no modal: each time the page asks, the next scripted answer is "pressed" and the question is kept
const asked = [], answers = [];
const body = new Node("body");
body.append = (overlay) => {
  const buttons = overlay.all().filter(n => n.tag === "button");
  asked.push({text: overlay.all().find(n => n.className === "cm-text")._text, no: buttons[0]._text, yes: buttons[1]._text});
  (answers.shift() ? buttons[1] : buttons[0]).onclick();
};
const document = {
  body,
  removeEventListener() {},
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
const run = new Function(code + "\nreturn {openSettings, settingsChanges, syncSettings, saveSettings, get editing() { return editing; }};");
const base = () => ({scheduler: {enabled: false, interval_minutes: 15}, policy: {push: "ask", new_task: "show"},
  prefixes: {label: "factory", branch: "factory/"}, profiles: {}, tracker: {type: "github", repo: "o/r"}, ci: {type: "github-actions"}});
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
  // label prefix: shown with its real default, sent only when changed, warned about and asked about
  settings = base(); await page.openSettings("p");
  const ph = page.editing.inputs["tracker.todo.labels"].placeholder;
  check("the label default shows the real prefix: " + ph, ph === "default: factory:todo");
  check("prefixes shown in the Tasks tab", page.editing.wraps["prefixes.label"] && page.editing.inputs["prefixes.label"].value === "factory"
    && page.editing.inputs["prefixes.branch"].value === "factory/");
  check("untouched prefixes are not sent", page.settingsChanges().prefixes === undefined);
  page.editing.inputs["prefixes.label"].value = "team";
  check("a changed prefix is sent", JSON.stringify(page.settingsChanges().prefixes) === '{"label":"team","branch":"factory/"}');
  asked.length = 0; posted = null; answers.push(false);
  check("saying no to the warning sends nothing", (await page.saveSettings()) === false && posted === null && asked.length === 1);
  check("the warning names both prefixes and the consequence", asked[0].text.includes('"factory"') && asked[0].text.includes('"team"') && asked[0].text.includes("stops being listed"));
  asked.length = 0; answers.push(true, true);
  await page.saveSettings();
  check("yes then rename: asked twice, relabel true sent", asked.length === 2 && posted.relabel === true && posted.prefixes.label === "team");
  check("the second question has its own words", asked[1].yes === "Rename them" && asked[1].no === "Leave them");
  asked.length = 0; answers.push(true, false);
  await page.saveSettings();
  check("yes then leave them: relabel false sent", posted.relabel === false);
  page.editing.inputs["prefixes.label"].value = "factory"; page.editing.inputs["prefixes.branch"].value = "x/";
  asked.length = 0; posted = null;
  await page.saveSettings();
  check("a branch prefix alone asks nothing and sends no relabel", asked.length === 0 && posted.relabel === undefined && posted.prefixes.branch === "x/");
  console.log(failed ? failed + " failed" : "ok");
  process.exit(failed ? 1 : 0);
})();
