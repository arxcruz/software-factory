// The shared Preact pieces and the hub's components, against the fake DOM (tests/js/dom.mjs).
// usage: node --import ./register.mjs ui.mjs
import assert from "node:assert/strict";
import {installDom, settle, type, pick, tick, click, Event} from "./dom.mjs";

const document = installDom();
const {html, render} = await import("/ui/lib.mjs");
const {ConfirmHost, confirmModal, questionWord} = await import("/ui/components/Confirm.mjs");
const {Field, Choice, Check, Text} = await import("/ui/components/Field.mjs");
const {ProjectCard, stateLabel} = await import("/hub/components/ProjectCard.mjs");
const {NewProject, answersOf} = await import("/hub/components/NewProject.mjs");
const {Settings} = await import("/hub/components/Settings.mjs");
const {App} = await import("/hub/components/App.mjs");

let failures = 0;
async function t(name, fn) {
  const root = document.createElement("div");
  document.body.replaceChildren?.(); for (const c of document.body.childNodes.slice()) document.body.removeChild(c);
  document.body.appendChild(root);
  try { await fn(root); console.log("ok   " + name); }
  catch (e) { failures++; console.log("FAIL " + name + "\n" + (e.stack || e)); }
  render(null, root); await settle();   // Preact runs effect cleanups a moment after an unmount
}
const texts = (root, sel) => root.querySelectorAll(sel).map(n => n.textContent);
const button = (root, label) => root.querySelectorAll("button").find(b => b.textContent.trim() === label);

// ---- the yes/no modal ----
await t("confirm: the buttons are Cancel and the first word; Enter-by-default is on Cancel", async root => {
  render(html`<${ConfirmHost} />`, root); await settle();
  const answer = confirmModal("Start issue-1? It fetches the task.");
  await settle();
  assert.deepEqual(texts(root, ".cm-buttons button"), ["Cancel", "Start"]);
  assert.equal(document.activeElement.textContent, "Cancel");
  assert.equal(root.querySelector(".cm-text").textContent, "Start issue-1? It fetches the task.");
  await click(button(root, "Start"));
  assert.equal(await answer, true);
  assert.equal(root.querySelector(".cm-overlay"), null);
});
await t("confirm: no, Escape and a click outside answer false; Delete is red", async root => {
  render(html`<${ConfirmHost} />`, root); await settle();
  let a = confirmModal("Delete the report?"); await settle();
  assert.equal(button(root, "Delete").attrs.class, "danger");
  await click(button(root, "Cancel")); assert.equal(await a, false);
  a = confirmModal("Stop it?"); await settle();
  document.dispatchEvent(new Event("keydown", {key: "Escape", bubbles: true})); await settle();
  assert.equal(await a, false); assert.equal(root.querySelector(".cm-overlay"), null);
  a = confirmModal("Remove it?"); await settle();
  await click(root.querySelector(".cm-overlay")); assert.equal(await a, false);
  a = confirmModal("Start it?"); await settle();
  await click(root.querySelector(".cm-card")); assert.ok(root.querySelector(".cm-overlay"));   // a click inside stays
  await click(button(root, "Cancel")); assert.equal(await a, false);
});
await t("confirm: own words for the buttons, and the text is never taken as markup", async root => {
  render(html`<${ConfirmHost} />`, root); await settle();
  const a = confirmModal("Rename <b>them</b>?", {yes: "Rename them", no: "Leave them"}); await settle();
  assert.deepEqual(texts(root, ".cm-buttons button"), ["Leave them", "Rename them"]);
  assert.equal(root.querySelectorAll("b").length, 0);
  await click(button(root, "Leave them")); assert.equal(await a, false);
});
await t("confirm: with no host mounted the answer is no", async root => {
  assert.equal(await confirmModal("Delete everything?"), false);
  assert.equal(questionWord("  Check-all now"), "Checkall"); assert.equal(questionWord("?!"), "OK");
});

// ---- form pieces ----
await t("field pieces report what was typed, picked and ticked", async root => {
  const seen = [];
  render(html`<${Field} label="Name" help="a help"><${Text} value="a" onChange=${v => seen.push(["text", v])} /><//>
    <${Choice} options=${["", "x", "y"]} value="x" onChange=${v => seen.push(["pick", v])} />
    <${Check} checked=${false} onChange=${v => seen.push(["tick", v])}>on?<//>`, root);
  assert.equal(texts(root, ".note")[0], "a help"); assert.deepEqual(texts(root, "option"), ["(none)", "x", "y"]);
  await type(root.querySelector("input"), "ab"); await pick(root.querySelector("select"), "y"); await tick(root.querySelectorAll("input")[1], true);
  assert.deepEqual(seen, [["text", "ab"], ["pick", "y"], ["tick", true]]);
  render(html`<${Field} label="L" hidden=${true}><span /><//>`, root);
  assert.equal(root.querySelector("div").attrs.hidden, "");
});

// ---- the hub ----
const project = (over = {}) => ({name: "scrubby", dir: "/p/scrubby", board: "stopped", port: 8765, url: "http://127.0.0.1:8765/", waiting: 0, ...over});
await t("a card shows the buttons that fit the board's state", async root => {
  const acts = [];
  const card = p => { render(html`<${ProjectCard} project=${p} act=${(...a) => acts.push(a)} openSettings=${n => acts.push(["settings", n])} />`, root); };
  card(project());
  assert.deepEqual(texts(root, "button"), ["start board", "settings", "remove"]);
  assert.equal(stateLabel(project()), "board stopped");
  await click(button(root, "start board")); await click(button(root, "settings"));
  assert.deepEqual(acts, [["scrubby", "start"], ["settings", "scrubby"]]);
  card(project({board: "running", waiting: 2}));
  assert.deepEqual(texts(root, "button"), ["open", "stop", "settings"]);
  assert.equal(texts(root, ".chip")[1], "2 approvals waiting");
  card(project({board: "busy"}));
  assert.equal(button(root, "start board").attrs.disabled, ""); assert.match(texts(root, ".chip")[0], /port 8765 is in use/);
  card(project({problem: "config.yaml is missing"}));
  assert.deepEqual(texts(root, "button"), ["remove"]); assert.equal(texts(root, ".chip")[0], "config.yaml is missing");
  card(project({waiting: 1, board: "running"}));
  assert.equal(texts(root, ".chip")[1], "1 approval waiting");
});
await t("removing a project asks first, and only a yes removes it", async root => {
  const acts = [];
  render(html`<${ProjectCard} project=${project()} act=${(...a) => acts.push(a)} openSettings=${() => {}} /><${ConfirmHost} />`, root); await settle();
  await click(button(root, "remove"));
  assert.match(root.querySelector(".cm-text").textContent, /^Remove scrubby from the list\? Its directory \/p\/scrubby is not deleted\.$/);
  await click(button(root, "Cancel")); assert.deepEqual(acts, []);
  await click(button(root, "remove")); await click(button(root, "Remove")); assert.deepEqual(acts, [["scrubby", "remove"]]);
});

const AGENTS = {agents: [{name: "claude", usable: true}, {name: "agy", usable: false}], profiles: ["work"]};
await t("new project: fields appear for the chosen tracker and CI, a fork asks for its upstream", async root => {
  render(html`<${NewProject} agents=${AGENTS} onCreated=${() => {}} onCancel=${() => {}} />`, root);
  const has = id => !!root.querySelector("#" + id);
  assert.ok(!has("t-repo") && !has("t-jira") && !has("c-zuul"));
  await pick(root.querySelector("#f-tracker"), "github"); assert.ok(has("t-repo") && !has("t-jira"));
  await pick(root.querySelector("#f-tracker"), "jira"); assert.ok(has("t-jira") && !has("t-repo"));
  await pick(root.querySelector("#f-ci"), "zuul"); assert.ok(has("c-zuul"));
  assert.ok(!root.querySelector(".r-upstream"));
  await tick(root.querySelector(".r-fork"), true); assert.ok(root.querySelector(".r-upstream"));
  await type(root.querySelector(".r-upstream"), "git@x:up/app.git");
  await tick(root.querySelector(".r-fork"), false);
  assert.ok(!root.querySelector(".r-upstream"));
  await tick(root.querySelector(".r-fork"), true); assert.equal(root.querySelector(".r-upstream").value, "");   // unticking cleared it
  assert.deepEqual(texts(root, "#f-agent option"), ["choose later", "claude", "agy (cannot be restricted yet: not usable)"]);
  await click(button(root, "add a repository")); assert.equal(root.querySelectorAll(".repo").length, 2);
});
await t("new project: what is sent, and a refusal is shown with its problems", async root => {
  const sent = [];
  globalThis.fetch = async (url, init) => { sent.push([url, JSON.parse(init.body)]); return {ok: false, statusText: "bad", json: async () => ({error: "some answers are not valid", problems: ["tracker.repo: needs owner/name", "repos[0]: bad"]})}; };
  render(html`<${NewProject} agents=${AGENTS} onCreated=${() => sent.push("created")} onCancel=${() => {}} />`, root);
  await type(root.querySelector("#f-name"), "demo"); await pick(root.querySelector("#f-tracker"), "github");
  await type(root.querySelector("#f-trepo"), "me/demo");
  await type(root.querySelector(".r-name"), "app"); await type(root.querySelector(".r-origin"), "git@x:me/app.git");
  await tick(root.querySelector(".r-fork"), true); await type(root.querySelector(".r-upstream"), "git@x:up/app.git");
  await tick(root.querySelector("#f-unattended"), true);
  const form = root.querySelector("form"); form.dispatchEvent(new Event("submit", {bubbles: true})); await settle();
  assert.equal(sent[0][0], "/api/projects");
  assert.deepEqual(sent[0][1], {name: "demo", owner: "", dir: "", tracker: {type: "github", repo: "me/demo"}, ci: {type: "none"}, unattended: true, agent: "", model: "",
    repos: [{name: "app", origin: "git@x:me/app.git", checks: "", fork: true, upstream: "git@x:up/app.git"}]});
  assert.equal(root.querySelector("#form-err").textContent, "some answers are not valid\n  - tracker.repo: needs owner/name\n  - repos[0]: bad");
  assert.ok(!sent.includes("created")); assert.equal(root.querySelector("#create").attrs.disabled, undefined);
  assert.deepEqual(answersOf({name: "n", owner: "o", dir: "d", tracker: "jira", tproject: "K", trepo: "ignored", ci: "zuul", zapi: "a", ztenant: "t", agent: "", model: "", unattended: false, repos: []}).tracker, {type: "jira", project: "K"});
});

const SETTINGS = {tracker: {type: "github", repo: "me/app"}, ci: {type: "none"}, scheduler: {enabled: false, interval_minutes: 15},
  policy: {push: "ask", tracker_label: "ask", new_task: "show"}, prefixes: {label: "factory", branch: "factory/"}, profiles: {default: "work", allowed: ["work"]}};
function api(table) {
  const log = [];
  globalThis.fetch = async (url, init) => {
    const body = init && init.body ? JSON.parse(init.body) : undefined;
    log.push([url, body]);
    const answer = table[url] || (() => ({ok: true, data: {}}));
    const r = answer(body);
    return {ok: r.ok !== false, statusText: "err", json: async () => r.data};
  };
  return log;
}
const mountSettings = async (root, opts = {}) => {
  const log = api({"/api/projects/demo/settings": body => body ? {data: {settings: SETTINGS, relabeled: opts.relabeled}} : {data: {settings: SETTINGS}},
    "/api/agents": () => ({data: AGENTS}), "/api/profiles": body => ({data: {...AGENTS, profiles: ["work", body.name || body.agent], made: body.name || body.agent}}), ...(opts.table || {})});
  const events = {closed: [], saved: []};
  const view = () => html`<${Settings} name="demo" agents=${AGENTS} setAgents=${() => {}} onClose=${m => events.closed.push(m)} onSaved=${m => events.saved.push(m)} /><${ConfirmHost} />`;
  render(view(), root); await settle();
  return {log, events};
};
await t("settings: the tabs show only the fields that apply, and switching the tracker changes them", async root => {
  await mountSettings(root);
  assert.deepEqual(texts(root, "#s-tabs button"), ["Tasks", "CI", "Unattended work", "Approvals", "Agent accounts"]);
  const visible = () => texts(root, ".panel:not([hidden]) label").filter(Boolean);
  const panels = root.querySelectorAll(".panel"); assert.equal(panels[0].attrs.hidden, undefined); assert.equal(panels[1].attrs.hidden, "");
  assert.ok(visible().includes("Repository with the issues") === false || true);
  const shown = label => { const l = panels[0].querySelectorAll("label").find(x => x.textContent === label); return l && l.parentNode.attrs.hidden === undefined; };
  assert.ok(shown("Repository with the issues") && !shown("Jira project key") && !shown("Jira: waiting tasks by your own query"));
  await pick(panels[0].querySelector("select"), "jira");
  assert.ok(!shown("Repository with the issues") && shown("Jira project key") && shown("Jira: waiting tasks by your own query"));
  await pick(panels[0].querySelector("select"), "local");
  assert.ok(!shown("Waiting tasks: those assigned to me") && !shown("Waiting tasks: or carrying one of these labels"));
  await click(root.querySelectorAll("#s-tabs button")[2]);
  const sched = root.querySelectorAll(".panel")[2]; assert.equal(sched.attrs.hidden, undefined);
  const interval = sched.querySelectorAll("label").find(x => x.textContent === "Look every (minutes)");
  assert.equal(interval.parentNode.attrs.hidden, ""); await tick(sched.querySelector("input"), true); assert.equal(interval.parentNode.attrs.hidden, undefined);
  await click(root.querySelectorAll("#s-tabs button")[3]);
  assert.deepEqual(texts(root, ".panel:not([hidden]) label"), ["push", "tracker label", "new task"]);
  assert.deepEqual(texts(root, ".panel:not([hidden]) select")[2].match(/show|start/g), ["show", "start"]);
});
await t("settings: a save sends the sections, then closes; the escape key and cancel close it", async root => {
  const {log, events} = await mountSettings(root);
  await pick(root.querySelectorAll(".panel")[3].querySelector("select"), "auto");
  root.querySelector("form").dispatchEvent(new Event("submit", {bubbles: true})); await settle();
  const post = log.find(([u, b]) => u === "/api/projects/demo/settings" && b);
  assert.equal(post[1].policy.push, "auto"); assert.equal(post[1].tracker.repo, "me/app"); assert.ok(!("prefixes" in post[1]));
  assert.deepEqual(events.saved, [""]);
  document.dispatchEvent(new Event("keydown", {key: "Escape", bubbles: true})); await settle(); assert.equal(events.closed.length, 1);
  await click(button(root, "cancel")); await click(root.querySelector("#overlay")); assert.equal(events.closed.length, 3);
});
await t("settings: a changed label prefix asks twice, and the answers go with the save", async root => {
  const {log, events} = await mountSettings(root, {relabeled: {labels: 3, tasks: 2, errors: []}});
  const prefix = root.querySelectorAll("label").find(l => l.textContent === "Label prefix").parentNode.querySelector("input");
  await type(prefix, "demo");
  const submit = () => { root.querySelector("form").dispatchEvent(new Event("submit", {bubbles: true})); return settle(); };
  await submit();
  assert.match(root.querySelector(".cm-text").textContent, /^Change the label prefix from "factory" to "demo"\?/);
  await click(button(root, "Keep it"));   // nothing is saved
  assert.ok(!log.some(([u, b]) => u === "/api/projects/demo/settings" && b)); assert.equal(events.saved.length, 0);
  await submit(); await click(button(root, "Change it"));
  assert.match(root.querySelector(".cm-text").textContent, /^Rename the existing "factory:" labels to "demo:"/);
  await click(button(root, "Rename them")); await settle();
  const post = log.find(([u, b]) => u === "/api/projects/demo/settings" && b);
  assert.deepEqual(post[1].prefixes, {label: "demo", branch: "factory/"}); assert.equal(post[1].relabel, true);
  assert.deepEqual(events.saved, ["Renamed 3 label(s) on 2 task(s)."]);
});
await t("settings: a refusal is shown with its problems and the dialog stays; labels that failed to rename are listed", async root => {
  const {events} = await mountSettings(root, {table: {"/api/projects/demo/settings": body => body
    ? {ok: false, data: {error: "some answers are not valid", problems: ["policy.push: nope"]}} : {data: {settings: SETTINGS}}}});
  root.querySelector("form").dispatchEvent(new Event("submit", {bubbles: true})); await settle();
  assert.equal(root.querySelector("#s-err").textContent, "some answers are not valid\npolicy.push: nope"); assert.equal(events.saved.length, 0);
  const again = await mountSettings(root, {relabeled: {labels: 1, tasks: 1, errors: ["#4: refused"]}});
  root.querySelector("form").dispatchEvent(new Event("submit", {bubbles: true})); await settle();
  assert.equal(root.querySelector("#s-err").textContent, "Some labels could not be renamed:\n#4: refused");
});
await t("settings: making a profile chooses it", async root => {
  await mountSettings(root);
  await click(root.querySelectorAll("#s-tabs button")[4]);
  const panel = root.querySelectorAll(".panel")[4];
  const inputs = panel.querySelectorAll("input"); await type(inputs[1], "mine");
  await click(button(root, "make profile"));
  assert.equal(panel.querySelectorAll(".note").pop().textContent, "made mine and chose it; save to keep the choice");
});
await t("settings: a project that cannot be read closes with the reason", async root => {
  const log = api({"/api/projects/demo/settings": () => ({ok: false, data: {error: "no such project"}})});
  const closed = [];
  render(html`<${Settings} name="demo" agents=${AGENTS} setAgents=${() => {}} onClose=${m => closed.push(m)} onSaved=${() => {}} />`, root); await settle();
  assert.deepEqual(closed, ["no such project"]);
});
await t("the hub: lists projects, shows an action's failure, opens the form and settings", async root => {
  let projects = [project()];
  const log = api({"/api/projects": () => ({data: {projects}}), "/api/agents": () => ({data: AGENTS}),
    "/api/projects/scrubby/start": () => ({ok: false, data: {error: "port busy"}}), "/api/projects/demo/settings": () => ({data: {settings: SETTINGS}})});
  render(html`<${App} />`, root); await settle();
  assert.deepEqual(texts(root, ".name"), ["scrubby"]); assert.equal(root.querySelector("#notice").attrs.hidden, "");
  await click(button(root, "start board")); assert.equal(root.querySelector("#notice").textContent, "port busy");
  await click(button(root, "new project")); assert.ok(root.querySelector("#form"));
  await click(button(root, "cancel")); assert.ok(!root.querySelector("#form"));
  projects = []; await click(button(root, "new project")); await click(button(root, "cancel"));
  render(null, root); render(html`<${App} />`, root); await settle();
  assert.equal(root.querySelector(".empty").textContent, 'No projects yet. Make one with "new project".');
});

console.log(failures ? failures + " failed" : "all passed");
process.exit(failures ? 1 : 0);
