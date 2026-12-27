// The settings logic of the hub page (src/factory/core/hub_page/settings.mjs), with no DOM: which fields apply,
// and what a save sends. usage: node --import ./register.mjs settings.mjs
import assert from "node:assert/strict";
import {POLICY_CHOICES, POLICY_HELP, allowedChoices, applies, checksLauncherFor, reviewerChoices, sandboxNote, sandboxOf, blankRepoRow, changesFor, initialValues, modelChanges, prefixQuestions, repoAnswers, unmadeProfile, packQuestion, packSummary} from "/hub/settings.mjs";

let failed = 0;
const t = (name, fn) => { try { fn(); console.log("ok   " + name); } catch (e) { failed++; console.log("FAIL " + name + "\n" + (e.stack || e)); } };
const base = () => ({tracker: {type: "github", repo: "o/r"}, ci: {type: "github-actions"}, scheduler: {enabled: false, interval_minutes: 15},
  policy: {push: "ask", new_task: "show"}, prefixes: {label: "factory", branch: "factory/"}, profiles: {default: "work", allowed: ["work"]}});
const shown = (values, key) => applies(values)[key] !== false;

t("github shows the repository and the todo rules, hides jira and zuul fields", () => {
  const v = initialValues(base());
  assert.ok(shown(v, "tracker.repo") && shown(v, "tracker.todo.assigned") && shown(v, "tracker.todo.labels"));
  assert.ok(!shown(v, "tracker.project") && !shown(v, "tracker.todo.query") && !shown(v, "ci.api") && !shown(v, "ci.tenant"));
  assert.ok(!shown(v, "scheduler.interval_minutes"));
});
t("zuul, jira, local and unattended work change which fields apply", () => {
  const v = initialValues(base());
  assert.ok(shown({...v, "ci.type": "zuul"}, "ci.api") && shown({...v, "ci.type": "zuul"}, "ci.tenant"));
  const jira = {...v, "tracker.type": "jira"};
  assert.ok(shown(jira, "tracker.project") && shown(jira, "tracker.todo.query") && !shown(jira, "tracker.repo"));
  const local = {...v, "tracker.type": "local"};
  assert.ok(!shown(local, "tracker.todo.assigned") && !shown(local, "tracker.todo.labels") && !shown(local, "tracker.repo"));
  assert.ok(shown({...v, "scheduler.enabled": true}, "scheduler.interval_minutes"));
});
t("untouched: no todo block, no interval, no prefixes, no zuul keys", () => {
  const data = base(), c = changesFor(data, initialValues(data));
  assert.equal(c.tracker.todo, undefined); assert.equal(c.scheduler.interval_minutes, undefined);
  assert.equal(c.prefixes, undefined); assert.equal(c.ci.api, undefined); assert.equal(c.tracker.repo, "o/r");
  assert.deepEqual(c.policy, {push: "ask", new_task: "show"});
});
t("a changed filter is sent, and the interval when unattended work is on", () => {
  const data = base(), v = initialValues(data);
  const c = changesFor(data, {...v, "tracker.todo.labels": "ready, next", "tracker.todo.assigned": false, "scheduler.enabled": true, "scheduler.interval_minutes": "5"});
  assert.deepEqual(c.tracker.todo, {assigned: false, labels: ["ready", "next"]}); assert.equal(c.scheduler.interval_minutes, "5");
});
t("a jira query goes only with jira; zuul keys only with zuul; local sends no repository or filter", () => {
  const data = base(), v = initialValues(data);
  const jira = changesFor(data, {...v, "tracker.type": "jira", "tracker.project": "K", "tracker.todo.query": " project = K "});
  assert.equal(jira.tracker.project, "K"); assert.equal(jira.tracker.todo.query, "project = K"); assert.equal(jira.tracker.repo, undefined);
  assert.equal(changesFor(data, {...v, "tracker.todo.query": "x"}).tracker.todo.query, undefined);   // github: not sent
  const zuul = changesFor(data, {...v, "ci.type": "zuul", "ci.api": "a", "ci.tenant": "t"});
  assert.deepEqual([zuul.ci.api, zuul.ci.tenant], ["a", "t"]);
  const local = changesFor(data, {...v, "tracker.type": "local", "tracker.todo.assigned": false});
  assert.deepEqual(local.tracker, {type: "local"});
});
t("the Backlog fields: shown except for local, a default form sends nothing, a switch-on or a rule is sent, an existing block keeps being sent", () => {
  const data = base(), v = initialValues(data);
  assert.deepEqual([v["tracker.backlog.enabled"], v["tracker.backlog.labels"], v["tracker.backlog.limit"]], [false, "", "20"]);
  for (const k of ["enabled", "labels", "limit"]) assert.ok(shown(v, "tracker.backlog." + k) && !shown({...v, "tracker.type": "local"}, "tracker.backlog." + k));
  assert.equal(changesFor(data, v).tracker.backlog, undefined);                                   // untouched: no block is invented
  assert.deepEqual(changesFor(data, {...v, "tracker.backlog.enabled": true}).tracker.backlog, {enabled: true, labels: [], limit: "20"});
  assert.deepEqual(changesFor(data, {...v, "tracker.backlog.enabled": true, "tracker.backlog.labels": "low-hanging-fruit, ready", "tracker.backlog.limit": " 10 "}).tracker.backlog,
    {enabled: true, labels: ["low-hanging-fruit", "ready"], limit: "10"});
  assert.deepEqual(changesFor(data, {...v, "tracker.backlog.limit": "5"}).tracker.backlog, {enabled: false, labels: [], limit: "5"});   // a rule changed while off is kept
  assert.deepEqual(changesFor(data, {...v, "tracker.backlog.enabled": true, "tracker.backlog.limit": ""}).tracker.backlog, {enabled: true, labels: []});   // empty: the server's default
  const had = {...base(), tracker: {type: "github", repo: "o/r", backlog: {enabled: true, labels: ["a"], limit: 7}}}, hv = initialValues(had);
  assert.deepEqual([hv["tracker.backlog.enabled"], hv["tracker.backlog.labels"], hv["tracker.backlog.limit"]], [true, "a", "7"]);
  assert.deepEqual(changesFor(had, {...hv, "tracker.backlog.enabled": false}).tracker.backlog, {enabled: false, labels: ["a"], limit: "7"});
  assert.equal(changesFor(data, {...v, "tracker.type": "local", "tracker.backlog.enabled": true}).tracker.backlog, undefined);       // local: never sent
});
t("the profile choice: sent as the default and the only one allowed; none sends an empty section", () => {
  const data = base(), v = initialValues(data);
  // spec_review is always sent ("" when empty): the server keeps the keys a change leaves out
  assert.deepEqual(changesFor(data, v).profiles, {default: "work", allowed: ["work"], spec: "", spec_review: ""});
  assert.deepEqual(changesFor(data, {...v, "profiles.allowed": "a, work, b"}).profiles, {default: "work", allowed: ["work", "a", "b"], spec: "", spec_review: ""});
  assert.deepEqual(changesFor(data, {...v, "profiles.default": ""}).profiles, {});
});
t("the allowed profiles are a list; a list and the old comma text give the same save and the same reviewer choices", () => {
  const data = base(), v = initialValues(data);
  assert.deepEqual(v["profiles.allowed"], ["work"]);
  assert.deepEqual(changesFor(data, {...v, "profiles.allowed": ["a", "work", "b"]}).profiles.allowed, ["work", "a", "b"]);
  assert.deepEqual(reviewerChoices({...v, "profiles.allowed": ["work", "x"]}).options, ["", "work", "x"]);
});
t("allowedChoices: the default is locked, ticked ones checked, a saved name the machine lacks is kept and marked missing", () => {
  const v = {"profiles.default": "work", "profiles.allowed": ["work", "b", "old"]};
  assert.deepEqual(allowedChoices(v, ["work", "a", "b"]), [
    {name: "work", checked: true, missing: false, locked: true},
    {name: "a", checked: false, missing: false, locked: false},
    {name: "b", checked: true, missing: false, locked: false},
    {name: "old", checked: true, missing: true, locked: false}]);
  assert.deepEqual(allowedChoices({"profiles.default": "", "profiles.allowed": []}, ["a"]), [{name: "a", checked: false, missing: false, locked: false}]);
  assert.deepEqual(allowedChoices({"profiles.default": "", "profiles.allowed": []}, []), []);
});
t("the spec reviewer's profile: loaded, kept when other settings are saved, cleared with an empty text", () => {
  const data = {...base(), profiles: {default: "work", allowed: ["work", "strong"], spec_review: "strong"}}, v = initialValues(data);
  assert.equal(v["profiles.spec_review"], "strong");
  assert.equal(changesFor(data, {...v, "scheduler.enabled": true}).profiles.spec_review, "strong");
  assert.equal(changesFor(data, {...v, "profiles.spec_review": ""}).profiles.spec_review, "");
  assert.equal(initialValues(base())["profiles.spec_review"], "");
});
t("the spec writer's profile: loaded, kept when other settings are saved, cleared with an empty text", () => {
  const data = {...base(), profiles: {default: "work", allowed: ["work", "strong"], spec: "strong"}}, v = initialValues(data);
  assert.equal(v["profiles.spec"], "strong");
  assert.equal(changesFor(data, {...v, "scheduler.enabled": true}).profiles.spec, "strong");
  assert.equal(changesFor(data, {...v, "profiles.spec": ""}).profiles.spec, "");
  assert.equal(initialValues(base())["profiles.spec"], "");
  assert.deepEqual(reviewerChoices(v, "profiles.spec").options, ["", "work", "strong"]);
});
t("the reviewer choice: same as the job, the allowed ones, and a saved one no longer allowed by name", () => {
  const v = initialValues({...base(), profiles: {default: "work", allowed: ["work", "strong"], spec_review: "strong"}});
  assert.deepEqual(reviewerChoices(v).options, ["", "work", "strong"]);
  assert.equal(reviewerChoices(v).labels[""], "same as the job");
  const gone = reviewerChoices({...v, "profiles.allowed": "work", "profiles.spec_review": "old"});
  assert.deepEqual(gone.options, ["", "work", "old"]); assert.equal(gone.labels.old, "old (not allowed)");
});
t("the label prefix is sent only when it changed, with the two questions", () => {
  const data = base(), v = initialValues(data);
  assert.equal(prefixQuestions(data, changesFor(data, v)), null);
  const c = changesFor(data, {...v, "prefixes.label": " team "});
  assert.deepEqual(c.prefixes, {label: "team", branch: "factory/"});
  const q = prefixQuestions(data, c);
  assert.ok(q.change[0].includes('"factory"') && q.change[0].includes('"team"') && q.change[0].includes("stops being listed"));
  assert.deepEqual(q.change[1], {yes: "Change it", no: "Keep it"}); assert.deepEqual(q.rename[1], {yes: "Rename them", no: "Leave them"});
});
t("a branch prefix alone is sent and asks nothing", () => {
  const data = base(), c = changesFor(data, {...initialValues(data), "prefixes.branch": "x/"});
  assert.equal(c.prefixes.branch, "x/"); assert.equal(prefixQuestions(data, c), null);
});
t("settings of an older project (no prefixes, profiles or todo) start from the defaults", () => {
  const data = base(); delete data.prefixes; delete data.profiles;
  const v = initialValues(data);
  assert.equal(v["prefixes.label"], "factory"); assert.equal(v["profiles.default"], ""); assert.equal(v["tracker.todo.assigned"], true);
});
t("new_task and log_download keep their own choices", () => {
  assert.deepEqual(POLICY_CHOICES.new_task, ["show", "start"]); assert.deepEqual(POLICY_CHOICES.log_download, ["auto", "never"]); assert.deepEqual(POLICY_CHOICES.spec_review, ["auto", "ask"], "the reviewer is on or off, never `never`"); assert.deepEqual(POLICY_CHOICES.spec_review_rounds, ["1", "2", "3", "4", "5"]); assert.deepEqual(POLICY_CHOICES.fix_rounds, ["1", "2", "3", "4", "5", "6", "7", "8", "9", "10"]); assert.ok(POLICY_HELP.fix_rounds);
  assert.equal(initialValues({...base(), policy: {spec_review_rounds: 3}})["policy.spec_review_rounds"], "3", "a number from the file is a choice of the select");
});

t("repositories: untouched sends nothing; a change sends the whole list with the rows' hidden keys kept", () => {
  const data = {...base(), repos: [{name: "app", origin: "o1", forge: "github", host: "github.com", path: "repos/app", checks: ["make"], flags: ["context-only"], default_branch: "main"},
    {name: "fk", origin: "o2", upstream: "u2", checks: []}]};
  const v = initialValues(data);
  assert.equal(v.repos.length, 2); assert.equal(v.repos[0].checks, "make"); assert.equal(v.repos[1].fork, true);
  assert.equal(changesFor(data, v).repos, undefined);
  const c = changesFor(data, {...v, repos: [{...v.repos[0], origin: " o9 ", checks: "a, b"}, v.repos[1]]});
  assert.equal(c.repos.length, 2);
  assert.deepEqual([c.repos[0].name, c.repos[0].origin, c.repos[0].checks, c.repos[0].forge, c.repos[0].path, c.repos[0].flags], ["app", "o9", "a, b", "github", "repos/app", "context-only"]);
  assert.equal(c.repos[0].old, undefined); assert.equal(c.repos[1].upstream, "u2");
});
t("repositories: unchecking fork drops the upstream, a blank branch is left out, removing and adding change the list", () => {
  const data = {...base(), repos: [{name: "fk", origin: "o2", upstream: "u2", checks: []}]};
  const v = initialValues(data);
  const own = changesFor(data, {...v, repos: [{...v.repos[0], fork: false}]}).repos[0];
  assert.equal(own.upstream, ""); assert.equal(own.fork, false); assert.equal(own.default_branch, undefined);
  assert.deepEqual(changesFor(data, {...v, repos: []}).repos, []);
  const added = changesFor(data, {...v, repos: [...v.repos, {...blankRepoRow(), name: " docs ", origin: "o3"}]}).repos;
  assert.deepEqual([added.length, added[1].name, added[1].origin, added[1].fork], [2, "docs", "o3", false]);
  assert.equal(repoAnswers([blankRepoRow()])[0].old, undefined);
});
t("repositories: an older project with none starts empty", () => {
  assert.deepEqual(initialValues(base()).repos, []);
});

t("profile models: only a changed one, of a profile that exists, trimmed; an unmade profile is one with a name or a model", () => {
  const details = {work: {agent: "claude", model: "opus"}, plain: {agent: "claude", model: ""}};
  assert.deepEqual(modelChanges(details, {}), []);
  assert.deepEqual(modelChanges(details, {work: " opus ", plain: ""}), [], "the same as the file");
  assert.deepEqual(modelChanges(details, {work: " claude-sonnet-5-5 ", plain: "x", gone: "y"}), [["work", "claude-sonnet-5-5"], ["plain", "x"]]);
  assert.deepEqual(modelChanges(details, {work: ""}), [["work", ""]], "emptied: back to the agent's default");
  assert.equal(unmadeProfile({agent: "claude", name: "", model: ""}), false);
  assert.equal(unmadeProfile({agent: "claude", name: "", model: "m"}), true); assert.equal(unmadeProfile({agent: "claude", name: " n ", model: ""}), true);
});

// ---- the checks' sandbox ----
t("a launcher in the file reads back as the choice it is, and goes back the same way", () => {
  for (const text of ["", "bin/sandbox-macos", "bin/sandbox-arapuca", "bin/sandbox-arapuca -v /private/tmp --allow-network-listeners", "box run --"]) {
    const s = sandboxOf(text);
    assert.equal(checksLauncherFor(s.kind, s.flags, s.command), text, text);
  }
  assert.deepEqual(sandboxOf("bin/sandbox-arapuca -v /private/tmp"), {kind: "arapuca", flags: "-v /private/tmp", command: ""});
  assert.equal(sandboxOf("bin/sandbox-arapucaX").kind, "own command", "a longer name is not Arapuca");
});
t("Arapuca's flags and the own command apply only to their choice", () => {
  const v = initialValues(base());
  assert.ok(!shown(v, "sandbox.flags") && !shown(v, "sandbox.command"));
  assert.ok(shown({...v, "sandbox.kind": "arapuca"}, "sandbox.flags") && shown({...v, "sandbox.kind": "own command"}, "sandbox.command"));
});
t("untouched, the sandbox is not sent; chosen, it is", () => {
  const data = {...base(), agent: {launcher: "openshell run --", checks_launcher: "bin/sandbox-macos"}};
  assert.equal(changesFor(data, initialValues(data)).agent, undefined, "a hand-written agent section is left alone");
  const v = {...initialValues(base()), "sandbox.kind": "arapuca", "sandbox.flags": " -v /private/tmp ", "sandbox.required": true};
  assert.deepEqual(changesFor(base(), v).agent, {checks_launcher: "bin/sandbox-arapuca -v /private/tmp", sandbox_checks: "required"});
  const off = {...initialValues(data), "sandbox.kind": ""};
  assert.deepEqual(changesFor(data, off).agent, {checks_launcher: "", sandbox_checks: ""}, "none: the key is emptied, the agents' launcher is not sent");
});
t("the note says when Arapuca is missing, and that without a sandbox the checks run as you", () => {
  const v = initialValues(base());
  const missing = sandboxNote({...v, "sandbox.kind": "arapuca"}, {}, {arapuca: "", sandbox_exec: true});
  assert.ok(missing.bad && missing.text.includes("not installed") && missing.text.includes("ARAPUCA_BIN"));
  assert.ok(!sandboxNote({...v, "sandbox.kind": "arapuca"}, {}, {arapuca: "/usr/local/bin/arapuca"}).bad);
  assert.ok(sandboxNote({...v, "sandbox.kind": "sandbox-exec"}, {}, {sandbox_exec: false}).bad);
  const none = sandboxNote(v, {}, {});
  assert.ok(none.bad && none.text.includes("as you"));
  assert.ok(sandboxNote(v, {launcher: "box run --"}, {}).text.includes("agents' launcher"));
  assert.ok(sandboxNote({...v, "sandbox.required": true}, {}, {}).text.includes("will not run"));
});

t("trust: the fields start from the file (or the defaults), and a save sends the section only when it changed", () => {
  const data = base(), v = initialValues(data);
  assert.deepEqual([v["trust.users"], v["trust.by_permission"]], ["", true]);                      // no trust section: the defaults
  assert.equal(changesFor(data, v).trust, undefined);                                              // untouched: nothing is invented
  const had = {...base(), trust: {users: ["Alice", "bob"], by_permission: false}}, hv = initialValues(had);
  assert.deepEqual([hv["trust.users"], hv["trust.by_permission"]], ["Alice, bob", false]);
  assert.equal(changesFor(had, hv).trust, undefined);
  assert.deepEqual(changesFor(data, {...v, "trust.users": " eve , Carol,, "}).trust, {users: ["eve", "Carol"], by_permission: true});
  assert.deepEqual(changesFor(data, {...v, "trust.by_permission": false}).trust, {users: [], by_permission: false});
  assert.deepEqual(changesFor(had, {...hv, "trust.users": ""}).trust, {users: [], by_permission: false});
});

t("the AI review's profile: loaded, sent when set or cleared, left out when never set, and offered like the spec reviewer's", () => {
  const data = {...base(), profiles: {default: "work", allowed: ["work", "strong"], review: "strong"}}, v = initialValues(data);
  assert.equal(v["profiles.review"], "strong"); assert.equal(initialValues(base())["profiles.review"], "");
  assert.equal(changesFor(data, {...v, "scheduler.enabled": true}).profiles.review, "strong");
  assert.equal(changesFor(data, {...v, "profiles.review": ""}).profiles.review, "");               // cleared: "" removes the key
  assert.equal(changesFor(base(), initialValues(base())).profiles.review, undefined);                // never set: not sent
  assert.equal(changesFor(base(), {...initialValues(base()), "profiles.review": "work"}).profiles.review, "work");
  assert.deepEqual(reviewerChoices(v, "profiles.review").options, ["", "work", "strong"]);
  const gone = reviewerChoices({...v, "profiles.allowed": "work", "profiles.review": "old"}, "profiles.review");
  assert.equal(gone.labels.old, "old (not allowed)");
});
t("the pack folder: sent only when its text changed, \"\" clears it, never sent over a remote pack", () => {
  const none = base(), v = initialValues(none);
  assert.equal(v["pack.path"], ""); assert.equal(changesFor(none, v).pack, undefined, "untouched: not sent");
  assert.equal(changesFor(none, {...v, "pack.path": " ~/packs/mine "}).pack, "~/packs/mine");
  const had = {...base(), pack: {path: "../packs/x", editable: true}}, hv = initialValues(had);
  assert.equal(hv["pack.path"], "../packs/x"); assert.equal(changesFor(had, hv).pack, undefined);
  assert.equal(changesFor(had, {...hv, "pack.path": ""}).pack, "", "cleared: \"\" removes it");
  for (const raw of [{url: "git@h:o/p.git", ref: "v1", commit: "ask"}, {path: "/p", commit: "never"}]) {
    const remote = {...base(), pack: {raw, editable: false}}, rv = initialValues(remote);
    assert.equal(changesFor(remote, rv).pack, undefined);
    assert.equal(changesFor(remote, {...rv, "pack.path": "/other"}).pack, undefined, "a hand-written pack is never replaced from the page");
  }
  assert.ok(packSummary({pack: {raw: {url: "u", ref: "v1"}, editable: false}}).includes("ref: v1"));
});
t("the question for a folder with no pack names the folder and offers Create it / Go back", () => {
  const [text, buttons] = packQuestion("/tmp/p");
  assert.ok(text.includes("There is no pack at /tmp/p"));
  assert.deepEqual(buttons, {yes: "Create it", no: "Go back"});
});
console.log(failed ? failed + " failed" : "all passed");
process.exit(failed ? 1 : 0);
