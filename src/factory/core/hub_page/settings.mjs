// What the settings dialog knows, without any markup: the values it starts with, which fields apply, and
// what a save sends. Plain functions, so they are tested without a browser.

export const POLICY_CHOICES = {new_task: ["show", "start"], log_download: ["auto", "never"], spec_review: ["auto", "ask"], spec_review_rounds: ["1", "2", "3", "4", "5"],
  fix_rounds: ["1", "2", "3", "4", "5", "6", "7", "8", "9", "10"],
  review_parts: Array.from({length: 50}, (_, i) => String(i + 1))};
export const POLICY_HELP = {
  review_parts: "how many parts the AI review may split a large change into; a change needing more is not reviewed and the review cannot approve",
  spec_review: "who approves a spec: a reviewer agent that reads it first and may send it back (auto), or you (ask)",
  spec_review_rounds: "how many times the reviewer may send a spec back before it asks you (only when spec review is auto)",
  after_spec_approval: "start building as soon as you approve a spec",
  auto_fix: "let the builder edit and check code locally",
  fix_rounds: "how many fixes for failing CI are pushed by themselves per repository before the next one waits for you (only when auto fix is auto)",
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

// the help on a repository's checks, shared by the new project form and the Repositories tab so they say the same
export const CHECKS_HELP = "Checks run in a fresh worktree of the repository, so files git ignores (.venv, node_modules, .env) are not there. "
  + "A failing check blocks the push. Several commands are separated by commas; a command that contains a comma must go in config.yaml "
  + "as a list item. See \"Writing checks\" (docs/checks.md).";
export const CHECKS_SAVE_HELP = "When you change anything in this tab (edit, add or remove a row), saving rewrites every repository's checks from the boxes, "
  + "so a check with a comma written by hand in config.yaml is cut at the comma. Saving without a change here leaves them alone.";

export const BACKLOG_LIMIT = 20;  // what the server uses when none is set
export const DEFAULT_PREFIXES = {label: "factory", branch: "factory/"};
const words = text => text.split(",").map(s => s.trim()).filter(Boolean);
// names given as a list (the page) or as comma separated text (older callers)
const names = v => Array.isArray(v) ? v.map(s => String(s).trim()).filter(Boolean) : words(v || "");

// the repositories as the settings tab edits them: text where the file has a list; `forge`, `host` and `path`
// are kept as they are and sent back. `old` marks a repository that already exists (its name is its identity).
export const repoRows = repos => (repos || []).map(r => ({...r, old: true, checks: (r.checks || []).join(", "),
  flags: (r.flags || []).join(", "), fork: !!r.upstream, upstream: r.upstream || ""}));
export const blankRepoRow = () => ({name: "", origin: "", default_branch: "", checks: "", flags: "", fork: false, upstream: "", old: false});

// what a save sends for the list: every row, the way the server takes it
export function repoAnswers(rows) {
  return rows.map(({old, ...r}) => {
    const out = {...r, name: r.name.trim(), origin: r.origin.trim(), checks: r.checks, flags: r.flags, fork: !!r.fork,
      upstream: r.fork ? r.upstream.trim() : ""};
    if (!out.default_branch || !out.default_branch.trim()) delete out.default_branch;
    return out;
  });
}

// the checks' sandbox: agent.checks_launcher as a choice, plus Arapuca's extra flags or an own command
export const SANDBOXES = ["", "arapuca", "sandbox-exec", "own command"];
const ARAPUCA = "bin/sandbox-arapuca", MACOS = "bin/sandbox-macos";
export function sandboxOf(text) {
  const t = (text || "").trim();
  if (!t) return {kind: "", flags: "", command: ""};
  if (t === MACOS) return {kind: "sandbox-exec", flags: "", command: ""};
  if (t === ARAPUCA || t.startsWith(ARAPUCA + " ")) return {kind: "arapuca", flags: t.slice(ARAPUCA.length).trim(), command: ""};
  return {kind: "own command", flags: "", command: t};
}
export function checksLauncherFor(kind, flags, command) {
  if (kind === "arapuca") return (ARAPUCA + " " + (flags || "").trim()).trim();
  if (kind === "sandbox-exec") return MACOS;
  if (kind === "own command") return (command || "").trim();
  return "";
}

// what the Sandbox tab says under the choice: where the checks will really run, and what is missing.
// `tools` is what the server found on this machine ({arapuca: path or "", sandbox_exec: bool}).
export function sandboxNote(values, agent, tools) {
  const kind = values["sandbox.kind"], t = tools || {};
  if (kind === "arapuca") return t.arapuca ? {text: "Arapuca found at " + t.arapuca + "."}
    : {bad: true, text: "Arapuca is not installed on this machine. The factory does not ship it: install it from "
      + "https://github.com/LeGambiArt/arapuca/releases and put it on the PATH, or set ARAPUCA_BIN to its full path. "
      + "Until then the checks do not run at all."};
  if (kind === "sandbox-exec") return t.sandbox_exec ? {text: "macOS's sandbox-exec: no network, the home folder's logins and keys unreadable."}
    : {bad: true, text: "sandbox-exec is macOS's own; this machine does not have it, so the checks do not run."};
  if (kind === "own command") return {text: "The command each check is run through, in the job's worktree."};
  if ((agent || {}).launcher) return {text: "No sandbox of their own: the checks use the agents' launcher (" + agent.launcher + ")."};
  if (values["sandbox.required"]) return {bad: true, text: "No sandbox, and one is required: the checks will not run."};
  return {bad: true, text: "No sandbox: the checks run on this machine as you. An agent may have written the code they run."};
}

// the project's pack as the server reports it: {path, editable: true} (a folder, or "" for none) or
// {raw, editable: false} (a remote or otherwise written by hand: kept as it is)
export const packOf = data => (data && data.pack) || {path: "", editable: true};
export const PACK_HELP = "The folder of a local pack: approved lessons are stored there, and a pack may also hold agents. Empty means no pack. "
  + "A relative folder starts at the project's folder, ~ is your home. Two projects may share one pack.";
export const PACK_KEPT = "set in config.yaml; kept as it is";
// what a dict-shaped pack says in the read-only field
export function packSummary(data) {
  const raw = packOf(data).raw;
  if (raw && typeof raw === "object") return Object.entries(raw).map(([k, v]) => k + ": " + v).join(", ");
  return raw === undefined ? "" : String(raw);
}
// the question asked when the folder has no pack yet: [text, buttons] for confirmModal
export const packQuestion = path => [`There is no pack at ${path}. Create one there?`, {yes: "Create it", no: "Go back"}];

// every field's starting value, keyed "section.name"
export function initialValues(data) {
  const todo = data.tracker.todo || {}, backlog = data.tracker.backlog || {}, prefixes = data.prefixes || DEFAULT_PREFIXES, profiles = data.profiles || {};
  const values = {
    "tracker.type": data.tracker.type, "tracker.repo": data.tracker.repo || "", "tracker.project": data.tracker.project || "",
    "prefixes.label": prefixes.label, "prefixes.branch": prefixes.branch,
    "tracker.todo.assigned": todo.assigned !== false, "tracker.todo.labels": (todo.labels || []).join(", "),
    "tracker.todo.query": todo.query || "",
    "tracker.backlog.enabled": !!backlog.enabled, "tracker.backlog.labels": (backlog.labels || []).join(", "),
    "tracker.backlog.limit": String(backlog.limit || BACKLOG_LIMIT),
    "ci.type": data.ci.type, "ci.api": data.ci.api || "", "ci.tenant": data.ci.tenant || "",
    "scheduler.enabled": !!data.scheduler.enabled, "scheduler.interval_minutes": String(data.scheduler.interval_minutes),
    "profiles.default": profiles.default || "", "profiles.allowed": (profiles.allowed || []).slice(),
    "profiles.spec": profiles.spec || "", "profiles.spec_review": profiles.spec_review || "", "profiles.review": profiles.review || "",
    "trust.users": ((data.trust || {}).users || []).join(", "), "trust.by_permission": (data.trust || {}).by_permission !== false,
    "pack.path": packOf(data).path || "",
    repos: repoRows(data.repos)};
  const agent = data.agent || {}, sandbox = sandboxOf(agent.checks_launcher);
  values["sandbox.kind"] = sandbox.kind; values["sandbox.flags"] = sandbox.flags; values["sandbox.command"] = sandbox.command;
  values["sandbox.required"] = agent.sandbox_checks === "required";
  for (const [k, v] of Object.entries(data.policy)) values["policy." + k] = typeof v === "number" ? String(v) : v;
  return values;
}

// the spec reviewer's profile: "" (same as the job) and the allowed profiles; a saved one that is no
// longer allowed stays in the list, marked, so the page does not look like "same as the job"
export function reviewerChoices(values, key = "profiles.spec_review") {
  const dflt = (values["profiles.default"] || "").trim();
  const allowed = [...(dflt ? [dflt] : []), ...names(values["profiles.allowed"]).filter(o => o !== dflt)];
  const saved = (values[key] || "").trim();
  const labels = {"": "same as the job"};
  const options = ["", ...allowed];
  if (saved && !allowed.includes(saved)) { options.push(saved); labels[saved] = saved + " (not allowed)"; }
  return {options, labels};
}

// the rows of the "other profiles that may be used" list: the project's own profile (ticked, locked), then this
// machine's profiles, then saved names the machine no longer has (ticked, marked missing, so a save keeps them)
export function allowedChoices(values, profiles) {
  const dflt = (values["profiles.default"] || "").trim(), on = names(values["profiles.allowed"]), have = profiles || [];
  const rows = dflt ? [{name: dflt, checked: true, missing: false, locked: true}] : [];
  for (const name of have) if (name !== dflt) rows.push({name, checked: on.includes(name), missing: false, locked: false});
  for (const name of on) if (name !== dflt && !have.includes(name)) rows.push({name, checked: true, missing: true, locked: false});
  return rows;
}

// which fields apply to the chosen tracker, CI and unattended-work setting
export function applies(values) {
  const tracker = values["tracker.type"], forge = tracker === "github" || tracker === "gitlab", zuul = values["ci.type"] === "zuul";
  return {
    "tracker.repo": forge, "tracker.project": tracker === "jira", "tracker.todo.assigned": tracker !== "local",
    "tracker.todo.labels": tracker !== "local", "tracker.todo.query": tracker === "jira",
    "tracker.backlog.enabled": tracker !== "local", "tracker.backlog.labels": tracker !== "local", "tracker.backlog.limit": tracker !== "local",
    "ci.api": zuul, "ci.tenant": zuul, "scheduler.interval_minutes": values["scheduler.enabled"],
    "sandbox.flags": values["sandbox.kind"] === "arapuca", "sandbox.command": values["sandbox.kind"] === "own command"};
}

// the sections a save sends: only what applies, and the prefixes only when they changed
export function changesFor(data, values) {
  const get = k => values[k];
  const changes = {scheduler: {enabled: get("scheduler.enabled")}, policy: {}, ci: {type: get("ci.type")}, tracker: {type: get("tracker.type")}};
  const was = data.prefixes || DEFAULT_PREFIXES;
  const label = get("prefixes.label").trim(), branch = get("prefixes.branch").trim();
  if (label !== was.label || branch !== was.branch) changes.prefixes = {label, branch};
  if (changes.scheduler.enabled) changes.scheduler.interval_minutes = get("scheduler.interval_minutes");
  for (const k of Object.keys(data.policy)) changes.policy[k] = get("policy." + k);
  const dflt = get("profiles.default").trim(), others = names(get("profiles.allowed"));
  // spec and spec_review are always sent, "" to clear them: the server keeps the keys a change leaves out
  changes.profiles = dflt ? {default: dflt, allowed: [dflt, ...others.filter(o => o !== dflt)], spec: (get("profiles.spec") || "").trim(), spec_review: (get("profiles.spec_review") || "").trim()} : {};
  // review is sent when it is set, or was set and is being cleared ("" removes it); otherwise left out
  const review = (get("profiles.review") || "").trim();
  if (dflt && (review || ((data.profiles || {}).review))) changes.profiles.review = review;
  if (changes.ci.type === "zuul") { changes.ci.api = get("ci.api"); changes.ci.tenant = get("ci.tenant"); }
  if (["github", "gitlab"].includes(changes.tracker.type)) changes.tracker.repo = get("tracker.repo");
  if (changes.tracker.type === "jira") changes.tracker.project = get("tracker.project");
  if (changes.tracker.type !== "local") {
    // send the filter when there already is one, or when the owner changed it from the default
    const before = data.tracker.todo, assigned = get("tracker.todo.assigned"), query = get("tracker.todo.query").trim();
    const labels = words(get("tracker.todo.labels"));
    if (before || !assigned || labels.length || query) {
      const todo = {assigned, labels};
      if (changes.tracker.type === "jira" && query) todo.query = query;
      changes.tracker.todo = todo;
    }
    // the Backlog: sent when there already is a block, or when the owner switched it on or changed its rules
    const backlog = data.tracker.backlog, enabled = get("tracker.backlog.enabled"), shown = words(get("tracker.backlog.labels"));
    const limit = get("tracker.backlog.limit").trim();
    if (backlog || enabled || shown.length || (limit && limit !== String(BACKLOG_LIMIT))) {
      changes.tracker.backlog = {enabled, labels: shown};
      if (limit) changes.tracker.backlog.limit = limit;
    }
  }
  // the sandbox: sent only when it changed, so a file whose agent section was written by hand is not rewritten
  const agent = data.agent || {};
  const launcher = checksLauncherFor(get("sandbox.kind"), get("sandbox.flags"), get("sandbox.command"));
  const required = get("sandbox.required") ? "required" : "";
  if (launcher !== (agent.checks_launcher || "").trim() || required !== (agent.sandbox_checks || ""))
    changes.agent = {checks_launcher: launcher, sandbox_checks: required};
  // who may reach the agents: sent only when it changed, so a file with no trust section is not rewritten
  const trust = data.trust || {}, users = words(get("trust.users")), byPermission = !!get("trust.by_permission");
  if (JSON.stringify(users) !== JSON.stringify(trust.users || []) || byPermission !== (trust.by_permission !== false))
    changes.trust = {users, by_permission: byPermission};
  // the pack folder: sent only when its text changed, never over a pack written by hand (a remote one); "" removes it
  const pack = packOf(data);
  if (pack.editable !== false && (get("pack.path") || "").trim() !== (pack.path || "").trim()) changes.pack = (get("pack.path") || "").trim();
  // the repositories are sent as a whole list, and only when the owner changed something in it
  if (JSON.stringify(repoAnswers(get("repos"))) !== JSON.stringify(repoAnswers(repoRows(data.repos)))) changes.repos = repoAnswers(get("repos"));
  return changes;
}

// the two questions a changed label prefix is asked, or null when it did not change
export function prefixQuestions(data, changes) {
  const was = (data.prefixes || {}).label, now = changes.prefixes && changes.prefixes.label;
  if (now === undefined || now === was) return null;
  return {
    change: [`Change the label prefix from "${was}" to "${now}"?\n\nLabels already on tasks keep "${was}:". From now on the factory looks for "${now}:", so a task labelled "${was}:todo" stops being listed as waiting.`,
      {yes: "Change it", no: "Keep it"}],
    rename: [`Rename the existing "${was}:" labels to "${now}:" on this project's tasks?\n\nIt writes to the tracker, on every task the factory has a job for and on the waiting ones. Leave them to rename by hand, or later.`,
      {yes: "Rename them", no: "Leave them"}]};
}

// the profile models the owner changed: [[profile, model]] for each one that now differs from its file.
// A profile is the machine's, not the project's: it is saved to the profile, apart from the settings.
export function modelChanges(details, edits) {
  return Object.entries(edits || {}).filter(([n, m]) => (details || {})[n] && m.trim() !== (details[n].model || "")).map(([n, m]) => [n, m.trim()]);
}

// what "Make a profile" holds that was never made: a save would drop it without a word
export const unmadeProfile = made => !!((made.name || "").trim() || (made.model || "").trim());
