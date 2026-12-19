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
export const DROP_PHASE = {todo: "spec", progress: "build", review: "review", pending: "submitted", done: "done"};

// cols: [[key, title, phases], ...] from the server. A job with CI failing is in "failed"; one with an
// unknown phase stays visible in "progress".
export function columnOf(job, cols) {
  const s = job.state || {};
  if ((s.repos || []).some(r => ["ci-failed", "checks-failed"].includes(r.status))) return "failed";
  for (const [key, , phases] of cols) if (phases.includes(s.phase)) return key;
  return "progress";
}

export const needsAttention = (job, cols) =>
  columnOf(job, cols) === "failed" || ["needs-human", "changes-requested"].includes(job.state?.phase);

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
  for (const r of (s.repos || [])) {
    if (r.status === "ci-failed") out.push({text: `CI ✗ ${r.name}`, kind: "crit"});
    else if (r.mr?.web_url || r.mr?.url) out.push({text: `MR ${r.name}`, kind: ""});
    else out.push({text: r.name, kind: ""});
    if (r.validation_incomplete) out.push({text: "validation incomplete", kind: "crit"});   // green, but non-voting jobs failed
  }
  if (job.questions?.length && s.phase === "needs-refinement") out.push({text: `${job.questions.length} questions`, kind: ""});
  if (job.reports) out.push({text: "triage ✓", kind: "ok"});
  if (job.rca?.some(r => r.has_report)) out.push({text: "RCA ✓", kind: "ok"});
  if (s.phase === "needs-refinement" || job.research_available)
    out.push(job.research_available ? {text: "research ✓", kind: "ok"} : {text: "no research yet", kind: ""});
  const pending = mine.filter(d => d.status === "pending").length;
  if (pending) out.push({text: `${pending} approval${pending > 1 ? "s" : ""}?`, kind: "crit"});
  if (s.phase === "spec" && mine.some(d => d.action === "spec:approve" && d.status === "pending"))
    out.push({text: "spec approval?", kind: "crit"});
  return out;
}

// jobs per column key, in the order the server sent them
export function byColumn(jobs, cols) {
  const out = {};
  for (const j of jobs) (out[columnOf(j, cols)] ??= []).push(j);
  return out;
}
