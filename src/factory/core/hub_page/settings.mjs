// What the settings dialog knows, without any markup: the values it starts with, which fields apply, and
// what a save sends. Plain functions, so they are tested without a browser.

export const POLICY_CHOICES = {new_task: ["show", "start"], log_download: ["auto", "never"], spec_review: ["auto", "ask"], spec_review_rounds: ["1", "2", "3", "4", "5"]};
export const POLICY_HELP = {
  spec_review: "who approves a spec: a reviewer agent that reads it first and may send it back (auto), or you (ask)",
  spec_review_rounds: "how many times the reviewer may send a spec back before it asks you (only when spec review is auto)",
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

export const BACKLOG_LIMIT = 20;      // what the server uses when none is set
export const DEFAULT_PREFIXES = {label: "factory", branch: "factory/"};
const words = text => text.split(",").map(s => s.trim()).filter(Boolean);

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
    "profiles.default": profiles.default || "", "profiles.allowed": (profiles.allowed || []).join(", "),
    repos: repoRows(data.repos)};
  for (const [k, v] of Object.entries(data.policy)) values["policy." + k] = typeof v === "number" ? String(v) : v;
  return values;
}

// which fields apply to the chosen tracker, CI and unattended-work setting
export function applies(values) {
  const tracker = values["tracker.type"], forge = tracker === "github" || tracker === "gitlab", zuul = values["ci.type"] === "zuul";
  return {
    "tracker.repo": forge, "tracker.project": tracker === "jira", "tracker.todo.assigned": tracker !== "local",
    "tracker.todo.labels": tracker !== "local", "tracker.todo.query": tracker === "jira",
    "tracker.backlog.enabled": tracker !== "local", "tracker.backlog.labels": tracker !== "local", "tracker.backlog.limit": tracker !== "local",
    "ci.api": zuul, "ci.tenant": zuul, "scheduler.interval_minutes": values["scheduler.enabled"]};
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
  const dflt = get("profiles.default").trim(), others = words(get("profiles.allowed"));
  changes.profiles = dflt ? {default: dflt, allowed: [dflt, ...others.filter(o => o !== dflt)]} : {};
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
