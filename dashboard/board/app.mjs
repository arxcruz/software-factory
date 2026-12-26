// The board's actions and its poll: what the buttons do, and the loop that keeps the page current.
// (It was legacy.js, a classic script of globals; the views it drew are components now.)
// toasts and the notifications live in the components (main.mjs)
import {postJSON, refusalText, REFUSED_TEXT} from "/ui/lib.mjs";
import {flash, showError, notify, askNotifications} from "/ui/components/Toasts.mjs";
import {confirmModal} from "/ui/components/Confirm.mjs";
import {headline} from "/board/cards.mjs";
import {show} from "/board/components/Modal.mjs";
import {header} from "/board/components/Header.mjs";
import {boardState} from "/board/components/Board.mjs";
import {loadDecisions} from "/board/components/Decisions.mjs";
import {specView} from "/board/components/Spec.mjs";
import {loadOutput, outputView} from "/board/components/Output.mjs";
import {rcaView} from "/board/components/Rca.mjs";
import {heldView} from "/board/components/Held.mjs";
import {loadLessons} from "/board/components/Lessons.mjs";
import {loadAgents} from "/board/components/Agents.mjs";
import {questionsView} from "/board/components/Questions.mjs";
import {newIssueView, loadDrafts, loadDraft} from "/board/components/NewIssue.mjs";
let COLS = [];   // [key, title, phase] of each column, from the server
let JOBS_BY_TICKET = {};
let DECISIONS = [];
let TODO_RULE = "";
let BACKLOG = [], BACKLOG_ON = false;
let TODO_TICKETS = [];   // Jira tickets waiting to be picked up

function decisionsFor(ticket) {
  return (DECISIONS || []).filter(d => d.ticket === ticket);
}

let TASK_URL = "";
export const jiraUrl = t => TASK_URL ? TASK_URL.replace("{id}", encodeURIComponent(t))
  .replace("{n}", encodeURIComponent(String(t).replace(/^issue-/, ""))) : "#";

// The window's frame (title, text size, width, close) is the Modal component; views fill #modal-body.
export function setModalTitle(ticket, suffix) {
  const url = ticket && ticket !== ".project" ? jiraUrl(ticket) : "#";
  show({ticket: ticket || "", suffix: suffix || "", url: url !== "#" ? url : ""});
}
function showModal(view) { show({open: true, view: view || null}); }

function openModal(j) {
  OUTPUT_OPEN = null;
  questionsView.set({job: j});
  setModalTitle(j.ticket);
  showModal("questions");
}
function closeModal() { show({open: false, view: null}); OUTPUT_OPEN = null; DEC_OPEN = null; LESSONS_OPEN = false; AGENTS_OPEN = false; }

// The decision history of a job in the modal: one collapsible entry per
// request, with what it did (details, report, diff).
let DEC_OPEN = null;
let AGENTS_OPEN = false, LESSONS_PENDING = 0, LESSONS_OPEN = false;
// The decisions window: the list is loaded here, drawn by components/Decisions.mjs
async function viewDecisions(ticket, update) {
  if (update && (!ticket || DEC_OPEN !== ticket)) return;   // no ticket: closed since the update was asked for
  if (!await loadDecisions(ticket) || update) return;
  OUTPUT_OPEN = null; DEC_OPEN = ticket;
  setModalTitle(ticket, " — decisions");
  showModal("decisions");
}

// The Lessons window: what the curator proposes to teach the agents (drawn by components/Lessons.mjs)
async function viewLessons(update) {
  if (update && !LESSONS_OPEN) return;
  if (!await loadLessons()) return;
  if (update && !LESSONS_OPEN) return;
  if (!update) {
    OUTPUT_OPEN = null; DEC_OPEN = null; AGENTS_OPEN = false; LESSONS_OPEN = true;
    setModalTitle(".project", "Lessons");
    showModal("lessons");
  }
}
// The Agents window: the engine's own agents and the ones a pack adds (drawn by components/Agents.mjs)
async function viewAgents(update) {
  if (update && !AGENTS_OPEN) return;
  if (!await loadAgents()) return;
  if (update && !AGENTS_OPEN) return;
  if (!update) {
    OUTPUT_OPEN = null; DEC_OPEN = null; LESSONS_OPEN = false; AGENTS_OPEN = true;
    setModalTitle(".project", "Agents");
    showModal("agents");
  }
}

// The new-issue window (components/NewIssue.mjs): the form and the drafts, or one draft's interview
async function viewNewIssue(id) {
  OUTPUT_OPEN = null; DEC_OPEN = null; LESSONS_OPEN = false; AGENTS_OPEN = false;
  newIssueView.set({id: id || "", d: null});
  if (!await (id ? loadDraft(id) : loadDrafts())) return;
  setModalTitle(".project", "new issue");
  show({open: true, view: "newIssue", full: true});   // always over the whole window
}

async function decide(id, verdict, note) {
  const body = {decision: verdict};
  if (note) body.note = note;
  askNotifications();
  // the card goes at once, so it cannot be clicked twice
  DECISIONS = DECISIONS.map(x => x.id === id ? {...x, status: verdict} : x);
  if (OUTPUT_OPEN) viewOutput(OUTPUT_OPEN, true);
  const r = await postJSON("/api/decide/" + id, body);
  if (r.ok) { flash(verdict === "approved" ? "approved: the runner picks it up now" : "declined"); refresh(); setTimeout(refresh, 1500); }  // the runner needs a moment
  if (!r.ok) {
    const said = await r.text();
    const refused = refusalText(r.status, said);
    showError(refused === REFUSED_TEXT ? refused : said.replace(/^"|"$/g, "") || "decision failed");
    // refused: the card is pending again at once, without waiting for the next refresh
    DECISIONS = DECISIONS.map(x => x.id === id ? {...x, status: "pending"} : x);
    if (OUTPUT_OPEN) viewOutput(OUTPUT_OPEN, true);
    if (DEC_OPEN) viewDecisions(DEC_OPEN, true);
    refresh();
  } else if (DEC_OPEN) { viewDecisions(DEC_OPEN, true); setTimeout(() => viewDecisions(DEC_OPEN, true), 1800); }
}

// The spec window (drawn by components/Spec.mjs); it offers Approve / Request changes while an approval waits for it
async function viewSpec(ticket) {
  OUTPUT_OPEN = null;
  const r = await fetch("/api/spec/" + ticket);
  if (!r.ok) { showError((await r.text()) || "no spec"); return; }
  const d = await r.json();
  const pend = decisionsFor(ticket).find(x => x.action === "spec:approve" && x.status === "pending");
  specView.set({ticket, text: d.spec, pending: JOBS_BY_TICKET[ticket]?.state?.phase === "spec" && pend ? pend.id : 0, review: pend?.review || "", reviewing: decisionsFor(ticket).some(x => x.action === "spec:approve" && x.status === "reviewing")});
  setModalTitle(ticket, " — spec");
  showModal("spec");
}

// A job's window: its reports, the conversation, what waits for you (drawn by components/Output.mjs)
async function viewOutput(ticket, update) {
  if (update && OUTPUT_OPEN !== ticket) return;
  if (!await loadOutput(ticket)) return;
  if (update && OUTPUT_OPEN !== ticket) return;   // closed while loading
  if (!update) {
    outputView.set({activity: 0});            // a window opened by hand starts with its activity folded
    setModalTitle(ticket, ticket === ".project" ? "project chat" : "");
    showModal("output");
  }
  OUTPUT_OPEN = ticket;
}

// Open the newest fix report (its diff) of a ticket and scroll to it.
async function readDiff(ticket) {
  if (OUTPUT_OPEN !== ticket) await viewOutput(ticket);
  outputView.set({diff: Date.now()});
}

// "see activity" on a card: the job's window with its whole activity log open
async function viewActivity(ticket) {
  if (OUTPUT_OPEN !== ticket) await viewOutput(ticket);
  outputView.set({activity: Date.now()});
}

// What was held back from the agents (an outside author's text), raw, for the owner to read. `start` is the
// confirmation of Start on an outside task: it shows the title and description, and letting them through starts the job.
async function viewHeld(ticket, start = false) {
  const r = await fetch("/api/held/" + encodeURIComponent(ticket));
  if (!r.ok) { showError((await r.text()) || "could not read what was held"); return; }
  OUTPUT_OPEN = null; DEC_OPEN = null;
  heldView.set({ticket, items: (await r.json()).items || [], start});
  setModalTitle(ticket, " — held from outside");
  showModal("held");
}
async function letThrough(ticket, item, start) {
  const r = await postJSON("/api/allow", {ticket, repo: item.repo, kind: item.kind, id: String(item.id), sha256: item.sha256});
  if (!r.ok) { showError(refusalText(r.status, await r.text()) || "not let through"); return; }
  if (start) {
    askNotifications();
    const s = await postJSON("/api/jira-start/" + ticket);
    if (!s.ok) showError(refusalText(s.status, await s.text()) || "could not start");
    closeModal();
  } else await viewHeld(ticket);
  setTimeout(refresh, 1000);
}

async function startTodo(ticket) {
  const task = [...TODO_TICKETS, ...BACKLOG].find(t => t.ticket === ticket);
  if (task?.outside && task.reason !== "let through") { await viewHeld(ticket, true); return; }
  if (!await confirmModal(`Start ${ticket}? It fetches the task, updates the tracker per your policy and writes a spec.`)) return;
  askNotifications();
  const r = await postJSON("/api/jira-start/" + ticket);
  if (!r.ok) showError(refusalText(r.status, await r.text()) || "could not start");
  setTimeout(refresh, 1000);
}
async function researchTask(ticket) {
  if (!await confirmModal(`Research ${ticket}? An agent investigates and writes notes the spec will use.`)) return;
  askNotifications();
  const r = await postJSON("/api/research/" + ticket);
  if (r.ok) setTimeout(refresh, 1000); else showError(refusalText(r.status, await r.text()) || "could not start");
}

async function setProfile(ticket, profile) {
  const r = await postJSON("/api/profile/" + ticket, {profile});
  if (!r.ok) showError(refusalText(r.status, await r.text()) || "could not switch");
  viewOutput(ticket, true);
}

async function startWork(ticket) {
  if (!await confirmModal(`Start headless work on ${ticket}? It continues from the current phase.`)) return;
  askNotifications();
  const r = await postJSON("/api/start/" + ticket);
  if (r.ok) setTimeout(refresh, 1000); else showError(refusalText(r.status, await r.text()) || "could not start");
}

async function follow(ticket, repo, wanted) {
  if (!wanted && !await confirmModal(`Stop following ${repo}? The factory ignores its CI and comments. The merge request itself is not touched.`)) return;
  const r = await postJSON("/api/follow/" + ticket, {repo, follow: wanted});
  if (!r.ok) { showError(refusalText(r.status, await r.text()) || "could not change"); return; }
  refresh();
}

// RCA button — confirm, then start an analysis.
async function requestRca(ticket, job) {
  if (!await confirmModal(`Request RCA for ${job} on ${ticket}?\n` +
               "It downloads the build's logs (Zuul: can be ~1 GB, kerberos needed)."))
    return;
  askNotifications();
  const r = await postJSON("/api/rca/" + ticket, {job});
  if (r.ok) { notify(`${ticket}: RCA started for ${job}`); setTimeout(refresh, 1000); }
  else showError(refusalText(r.status, await r.text()) || "rca request failed");
}

async function viewRca(ticket) {
  OUTPUT_OPEN = null;
  const r = await fetch("/api/rca/" + ticket);
  if (!r.ok) { showError((await r.text()) || "no report"); return; }
  const d = await r.json();
  rcaView.set({mode: "report", report: d.report});
  setModalTitle(ticket, " — RCA");
  showModal("rca");
}

// The RCA window for a build that has no ticket (drawn by components/Rca.mjs)
async function viewBuildRcas() {
  OUTPUT_OPEN = null; DEC_OPEN = null; LESSONS_OPEN = false; AGENTS_OPEN = false;
  const r = await fetch("/api/build-rcas");
  rcaView.set({mode: "builds", d: r.ok ? await r.json() : {builds: [], status: {}}});
  setModalTitle(".project", "RCA of a build");
  showModal("rca");
}
async function viewBuildRca(id) {
  const r = await fetch("/api/build-rcas?id=" + encodeURIComponent(id));
  if (!r.ok) { flash((await r.text()) || "no report", true); return; }
  const d = await r.json();
  rcaView.set({mode: "build", report: d.report, id});
  setModalTitle(".project", " RCA — " + id);
  showModal("rca");
}

async function cleanRca(ticket) {
  if (!await confirmModal(`Delete all downloaded RCA logs for ${ticket}?`)) return;
  const r = await postJSON("/api/rca-clean/" + ticket);
  if (r.ok) refresh(); else showError(refusalText(r.status, await r.text()) || "delete failed");
}

// delete button of a card in Done — ask the board why not (it asks the forge about open merge requests), then confirm.
async function deleteJob(ticket) {
  const said = async (r, fallback) => refusalText(r.status, (await r.text()).replace(/^"|"$/g, "")) || fallback;
  const r = await fetch("/api/job-delete/" + encodeURIComponent(ticket));
  if (!r.ok) { showError(await said(r, "could not check whether it can be deleted")); return; }
  const d = await r.json();
  if (d.refusal) { showError(refusalText(r.status, d.refusal)); return; }
  const goes = (d.losses || []).map(l => "- " + l).join("\n");
  if (!await confirmModal(`Delete ${ticket} for good?\nIts spec, chat, reviews, logs and worktrees go, with:\n${goes}`, {yes: "Delete it", no: "Keep it"})) return;
  const p = await postJSON("/api/job-delete/" + encodeURIComponent(ticket));
  if (!p.ok) showError(await said(p, "could not delete"));
  refresh();
}

// check buttons — check one job, or every job (the click is the confirmation).
async function requestCheck(ticket) {
  askNotifications();
  const r = await postJSON("/api/check/" + ticket);
  if (r.ok) { notify(`${ticket}: check started`); setTimeout(refresh, 1000); }
  else showError(refusalText(r.status, await r.text()) || "check request failed");
}
async function requestCheckAll() {
  if (Object.keys(JOBS_BY_TICKET).length === 0) { showError("no job tickets to check"); return; }
  askNotifications();
  const r = await postJSON("/api/check-all");
  if (r.ok) { notify(`checks started: ${(await r.json()).checked.join(", ")}`); setTimeout(refresh, 1000); }
  else showError(refusalText(r.status, await r.text()) || "check-all request failed");
}

// the columns and cards are components (board/components/Board.mjs): hand them what the poll brought
function render(jobs) {
  JOBS_BY_TICKET = Object.fromEntries(jobs.map(j => [j.ticket, j]));
  boardState.set({cols: COLS, jobs, todos: TODO_TICKETS, backlog: BACKLOG, backlogEnabled: BACKLOG_ON, decisions: DECISIONS, taskUrl: TASK_URL, todoRule: TODO_RULE});
}

// Progress: what a running job is doing, for how long, and a notice when it ends.
let RUNNING = new Set(), lastPoll = 0, OUTPUT_OPEN = null;

const lastStep = j => (j.events || []).slice(-1)[0] || {};
// a notice is one short line: a builder that stopped explains itself at length, and that is read in the chat window
// Jobs that were running at the last poll and are not any more.
export function finishedNotices(before, jobs, decisions) {
  const quiet = j => (lastStep(j).text || "").startsWith("check: nothing new");
  return jobs.filter(j => before.has(j.ticket) && !j.running && !quiet(j)).map(j => {
    const waiting = decisions.some(d => d.ticket === j.ticket && d.status === "pending");
    return `${j.ticket}: ${headline(lastStep(j).text) || "finished"}` + (waiting ? " (approval waiting)" : "");
  });
}
const typing = () => [...document.querySelectorAll("#board textarea")].some(
  t => t === document.activeElement || t.value);
function tick() {
  const now = Date.now();
  if (now - lastPoll >= (RUNNING.size ? 3000 : 15000)) refresh();
}

async function refresh() {
  lastPoll = Date.now();
  const data = await (await fetch("/api/jobs")).json();
  DECISIONS = data.decisions || [];
  LESSONS_PENDING = data.lessons_pending || 0;
  if (LESSONS_OPEN) viewLessons(true);
  if (AGENTS_OPEN) viewAgents(true);
  TODO_TICKETS = data.todo_tickets || [];
  BACKLOG = data.backlog_tickets || [];
  BACKLOG_ON = !!data.backlog_enabled;
  TASK_URL = data.task_url || "";
  TODO_RULE = data.todo_rule || "";
  header.set({refresh: data.refresh || {}, lessonsPending: LESSONS_PENDING, profiles: data.profiles || {allowed: []}});
  finishedNotices(RUNNING, data.jobs, DECISIONS).forEach(notify);
  RUNNING = new Set(data.jobs.filter(j => j.running).map(j => j.ticket));
  document.title = (RUNNING.size ? `(${RUNNING.size} running) ` : "") + "software-factory board";
  if (!typing()) render(data.jobs);  // never wipe what is being typed
  // a window open on a job that is gone (deleted from outside): close it once, instead of failing at every poll
  if (OUTPUT_OPEN && OUTPUT_OPEN !== ".project" && !data.jobs.some(j => j.ticket === OUTPUT_OPEN)) {
    const gone = OUTPUT_OPEN; closeModal(); notify(`${gone}: the job is gone, its window was closed`);
  }
  // keep an open ticket window current (only changed parts are redrawn)
  if (OUTPUT_OPEN) viewOutput(OUTPUT_OPEN, true);
}

// the page calls this once, after the components are mounted
export function start() {
  COLS = JSON.parse(document.getElementById("boot").textContent);
  refresh();
  setInterval(tick, 1000);
}
// what the components call by name (window.*), and what the tests replace
export const actions = {decide, refresh, closeModal, openModal, viewDecisions, viewSpec, viewOutput, readDiff, viewActivity, viewLessons, viewAgents,
  viewRca, viewBuildRcas, viewBuildRca, cleanRca, deleteJob, requestRca, requestCheck, requestCheckAll, startTodo, researchTask, startWork, setProfile, follow, viewNewIssue, viewHeld, letThrough};
