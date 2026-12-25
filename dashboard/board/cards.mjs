// What the board decides about a job, with no page in sight: which column it is in, how its pills read,
// who holds it, what can be done with it. The components draw it; tests run it directly.

export const PHASE_COLOR = {
  "fetch": "p-blue", "scoping": "p-blue", "spec": "p-blue",
  "build": "p-teal", "gate": "warn", "review": "p-purple",
  "submitted": "p-cyan", "ci-checking": "p-cyan",
  "changes-requested": "p-orange", "needs-refinement": "warn",
  "needs-human": "crit", "done": "ok",
};
export const phaseClass = phase => PHASE_COLOR[phase] || "muted";

// dropping a card on a column sets this phase (a column missing here is no drop target)
// (To do means "back to not started": the server clears `started`, and refuses when that would lose work)
export const DROP_PHASE = {todo: "fetch", progress: "build", review: "review", pending: "submitted", done: "done"};

// cols: [[key, title, phases], ...] from the server. A job with an unknown phase stays visible in "progress".
export function columnOf(job, cols) {
  const phase = job.state?.phase;
  let col = "progress";
  for (const [key, , phases] of cols) if (phases.includes(phase)) { col = key; break; }
  if (phase === "fetch" && job.state?.started) return "progress";   // the spec agent has begun on it
  if (col !== "pending") return col;
  // an open pull request: the factory's own fix and push say where the work is
  const acts = fixPush(job), live = a => a.status === "running" && job.running;
  if (acts.some(a => a.kind === "fix" && (a.status === "approved" || live(a)))) return "progress";
  if (acts.some(a => a.kind === "push" && (["waiting", "approved"].includes(a.status) || live(a)))) return "review";
  return col;
}

const fixPush = job => (job.actions || []).filter(a => a.kind === "fix" || a.kind === "push");

// a fix or push that stopped, or is left "running" by a process that is gone
export const stoppedFix = job => fixPush(job).some(a => a.status === "stopped" || (a.status === "running" && !job.running));

// CI is failing on any of the job's repositories
export const isFailing = job => (job.state?.repos || []).some(r => ["ci-failed", "checks-failed"].includes(r.status));

const pendingDecisions = (job, decisions) => (decisions || []).filter(d => d.ticket === job.ticket && d.status === "pending").length;

// the task waits for the owner: answers to give, a human to step in, changes to look at, or an approval
export const needsMe = (job, decisions) =>
  ["needs-refinement", "needs-human", "changes-requested"].includes(job.state?.phase) || pendingDecisions(job, decisions) > 0 || stoppedFix(job);

// the red border: failing CI, or a job that stopped for a human
export const needsAttention = job => isFailing(job) || ["needs-human", "changes-requested"].includes(job.state?.phase);

// the two header filters: a card that is not matched by a switched-on filter is dimmed
export const FILTERS = {needsMe: "needs me", failing: "failing"};
export function counts(jobs, decisions) {
  return {needsMe: jobs.filter(j => needsMe(j, decisions)).length, failing: jobs.filter(isFailing).length};
}
export function dimmed(job, filter, decisions) {
  const on = Object.keys(FILTERS).filter(k => filter[k]);
  if (!on.length) return false;
  return !on.some(k => k === "needsMe" ? needsMe(job, decisions) : isFailing(job));
}

// the board's search box: every word must be in the ticket or the title, in any order, case ignored.
// Plain substring tests only: the text may come from outside.
export const searchWords = text => String(text ?? "").toLowerCase().split(/\s+/).filter(Boolean);
export function matchesSearch(ticket, title, text) {
  const words = searchWords(text);
  if (!words.length) return true;
  const hay = `${ticket ?? ""} ${title ?? ""}`.toLowerCase();
  return words.every(w => hay.includes(w));
}

// who holds the task, as the card says it: "you", a name, or "nobody"
export function assigneeOf(name, mine) {
  const who = mine ? "you" : (name && name !== "you" ? name : (name === "you" ? "you" : "nobody"));
  return {who, mine: who === "you"};
}

// the link to a task in the tracker; {id} is the job name, {n} the issue number
export const taskLink = (template, ticket) => template
  ? template.replace("{id}", encodeURIComponent(ticket)).replace("{n}", encodeURIComponent(String(ticket).replace(/^issue-/, "")))
  : "#";

export const lastStep = job => (job.events || []).slice(-1)[0] || {};

// a step or a reason in one short line, for a toast, a card or a progress line: its first line with the markdown
// marks taken off, cut at `max`. The whole text stays where it is read in full (the chat window).
export function headline(text, max = 140) {
  const plain = l => l.replace(/\*\*|__|`/g, "").replace(/^#+\s*/, "").trim();
  const lines = String(text ?? "").split("\n").map(plain).filter(Boolean);
  // "... It said:" is only a lead-in: what was said comes with it
  const used = lines.length > 1 && lines[0].endsWith(":") ? 2 : 1;
  const one = lines.slice(0, used).join(" ");
  if (one.length > max) return one.slice(0, max - 1).trimEnd() + "…";
  return one + (lines.length > used ? " …" : "");
}
export function elapsed(ts, now) {
  const s = Math.max(0, Math.floor((now - Date.parse(ts)) / 1000)) || 0;
  return s < 60 ? `${s}s` : `${Math.floor(s / 60)}m ${String(s % 60).padStart(2, "0")}s`;
}

// research and start are offered while there is work to do and nobody is running it or has a merge request
const OPEN_PHASES = ["fetch", "scoping", "spec", "needs-refinement", "build", "review", "needs-human"];
export const canWork = job => OPEN_PHASES.includes(job.state?.phase) && !job.running && !(job.state?.repos || []).some(r => r.mr);

// the small labels under a card: [{text, kind}], kind "" | "ok" | "crit"
export function badgesOf(job, decisions) {
  const s = job.state || {}, out = [];
  const mine = (decisions || []).filter(d => d.ticket === job.ticket);
  if (s.phase === "needs-refinement") out.push({text: "needs answers", kind: "warn"});
  for (const r of (s.repos || [])) {
    if (["ci-failed", "checks-failed"].includes(r.status)) out.push({text: (s.repos.length > 1 ? `CI failed: ${r.name}` : "CI failed"), kind: "crit"});
    else if (r.mr?.web_url || r.mr?.url) out.push({text: `MR ${r.name}`, kind: ""});
    // a repository with nothing to say is not a label: the card's line under the summary already names it
    if (r.validation_incomplete) out.push({text: "validation incomplete", kind: "crit"});   // green, but non-voting jobs failed
  }
  if (job.questions?.length && s.phase === "needs-refinement") out.push({text: `${job.questions.length} questions`, kind: ""});
  if (job.reports) out.push({text: "triage ✓", kind: "ok"});
  if (job.rca?.some(r => r.has_report)) out.push({text: "RCA ✓", kind: "ok"});
  if (s.phase === "needs-refinement" || job.research_available)
    out.push(job.research_available ? {text: "research ✓", kind: "ok"} : {text: "no research yet", kind: ""});
  const pending = mine.filter(d => d.status === "pending").length;
  if (pending) out.push({text: `${pending} approval${pending > 1 ? "s" : ""}?`, kind: "crit"});
  if (stoppedFix(job)) out.push({text: "fix stopped", kind: "crit"});
  if (s.phase === "spec" && mine.some(d => d.action === "spec:approve" && d.status === "pending"))
    out.push({text: "spec approval?", kind: "crit"});
  if (mine.some(d => d.action === "spec:approve" && d.status === "reviewing"))
    out.push({text: "spec being reviewed", kind: ""});      // the reviewer agent has it: not yet waiting for you
  return out;
}

// the Done column shows the newest finished jobs only
export const DONE_SHOWN = 10;

// when a job finished: the last move to "done" in its history, else updated, else created, else ""
export function finishedAt(job) {
  const s = job?.state || {};
  const hist = Array.isArray(s.history) ? s.history : [];
  for (let i = hist.length - 1; i >= 0; i--) {
    if (hist[i] && hist[i].to === "done" && hist[i].ts) return String(hist[i].ts);
  }
  return String(s.updated || s.created || "");
}

// newest first (ties by ticket); the older ones are hidden unless expanded, searching, or they need the owner
export function doneView(jobs, {expanded, searching, decisions} = {}) {
  const sorted = [...jobs].sort((a, b) => {
    const fa = finishedAt(a), fb = finishedAt(b);
    if (fa !== fb) return fa < fb ? 1 : -1;
    const ta = String(a.ticket ?? ""), tb = String(b.ticket ?? "");
    return ta < tb ? -1 : ta > tb ? 1 : 0;
  });
  if (searching || expanded) return {shown: sorted, hidden: 0};
  const shown = sorted.filter((j, i) => i < DONE_SHOWN || needsMe(j, decisions) || isFailing(j));
  return {shown, hidden: sorted.length - shown.length};
}

// jobs per column key, in the order the server sent them
export function byColumn(jobs, cols) {
  const out = {};
  for (const j of jobs) (out[columnOf(j, cols)] ??= []).push(j);
  return out;
}
