// The columns. What they show comes from `boardState`, which app.mjs fills after each poll.
import {html, useState, useEffect, createStore, useStore, postJSON, refusalText} from "/ui/lib.mjs";
import {showError} from "/ui/components/Toasts.mjs";
import {byColumn, DROP_PHASE, searchWords, matchesSearch, doneView} from "/board/cards.mjs";
import {Card, TodoCard} from "/board/components/Card.mjs";
import {Detail} from "/board/components/Detail.mjs";

const FILTER_KEY = "factory.filter";
function loadFilter() { try { return JSON.parse(localStorage.getItem(FILTER_KEY)) || {}; } catch (e) { return {}; } }
export function setFilter(key, on) {
  const filter = {...boardState.get().filter, [key]: on};
  try { localStorage.setItem(FILTER_KEY, JSON.stringify(filter)); } catch (e) { /* private mode: it just does not survive a reload */ }
  boardState.set({filter});
}

// `search` is the text of the search box: kept across polls (they merge), never saved
export const boardState = createStore({cols: [], jobs: [], todos: [], backlog: [], backlogEnabled: false, decisions: [], taskUrl: "", todoRule: "", open: null, filter: loadFilter(), search: "", doneExpanded: false});
export const setSearch = text => boardState.set({search: String(text ?? "")});
// the Done column's "show N older": kept across polls (they merge), never saved
export const setDoneExpanded = on => boardState.set({doneExpanded: !!on});

// the server answers an error as a JSON string: show the text, not its quotes
const said = async (r, fallback) => refusalText(r.status, (await r.text()).replace(/^"|"$/g, "")) || fallback;

export const BACKLOG_COLUMN = ["backlog", "Backlog", []];

// what a drop does: a waiting task starts a job; a job moves to the phase of the column; a Backlog task
// dropped on To do is claimed (made yours, not started) and anywhere else stays where it is.
// A job dropped on To do goes back to not started; the server refuses it (and says why) while it runs,
// has a merge request or its spec waits for approval.
export async function drop(ticket, column, {todoTickets, jobs, backlogTickets = new Set(), refresh = () => window.refresh()}) {
  if (backlogTickets.has(ticket) && !jobs[ticket] && !todoTickets.has(ticket)) {
    if (column !== "todo") return;
    const r = await postJSON("/api/claim/" + ticket);
    if (r.ok) refresh(); else showError(await said(r, "could not take it"));
    return;
  }
  if (todoTickets.has(ticket) && !jobs[ticket]) {          // a ticket that gained a job meanwhile is a regular card
    const r = await postJSON("/api/jira-start/" + ticket);
    if (r.ok) refresh(); else showError(await said(r, "start failed"));
    return;
  }
  const phase = DROP_PHASE[column];
  if (!phase) return;
  const r = await postJSON("/api/phase/" + ticket, {phase});
  if (r.ok) refresh(); else showError(await said(r, "phase change failed"));
}

function Column({id, title, jobs, todos, over, onOver, onDrop, searching, footer, children}) {
  const count = jobs.length + todos.length;
  const droppable = id in DROP_PHASE;
  const events = droppable ? {
    onDragOver: e => { e.preventDefault(); onOver(id); },
    onDragLeave: () => onOver(null),
    onDrop: e => { e.preventDefault(); onOver(null); onDrop(e.dataTransfer.getData("text/plain"), id); },
  } : {};
  return html`<div class=${"col" + (over ? " dragover" : "")} id=${"col-" + id} data-col=${droppable ? id : undefined} ...${events}>
    <div class="colhead"><span class="t">${title}</span><span class="c">${count}</span></div>
    ${children}
    ${footer || ""}
    ${count ? "" : searching ? html`<div class="empty">no match</div>` : html`<div class="empty">empty${id === "todo" && boardState.get().todoRule ? html` — ${boardState.get().todoRule}` : ""}${id === "backlog" ? " — no open task matches the Backlog settings" : ""}</div>`}
  </div>`;
}

export function Board() {
  const st = useStore(boardState);
  const [over, setOver] = useState(null);
  const searching = searchWords(st.search).length > 0;
  const jobs = byColumn(st.jobs.filter(j => matchesSearch(j.ticket, j.summary, st.search)), st.cols);
  const todos = st.todos.filter(t => matchesSearch(t.ticket, t.title || t.summary, st.search));
  const backlog = st.backlog.filter(t => matchesSearch(t.ticket, t.title || t.summary, st.search));
  const cols = st.backlogEnabled ? [BACKLOG_COLUMN, ...st.cols] : st.cols;
  useEffect(() => {                                   // the grid has one track per column, the Backlog's included
    const el = document.getElementById("board");
    if (el) el.style.setProperty("--ncols", String(cols.length));
  }, [cols.length]);
  const toggle = ticket => boardState.set({open: st.open === ticket ? null : ticket});
  const doDrop = (ticket, column) => drop(ticket, column, {
    todoTickets: new Set(st.todos.map(t => t.ticket)), backlogTickets: new Set(st.backlog.map(t => t.ticket)), jobs: Object.fromEntries(st.jobs.map(j => [j.ticket, j]))});
  const doneAll = jobs.done || [];
  const done = doneView(doneAll, {expanded: st.doneExpanded, searching, decisions: st.decisions});
  const collapsed = doneView(doneAll, {expanded: false, searching: false, decisions: st.decisions});
  const doneButton = searching ? "" : done.hidden > 0
    ? html`<button class="done-more" data-readonly="1" onClick=${() => setDoneExpanded(true)}>show ${done.hidden} older</button>`
    : st.doneExpanded && collapsed.hidden > 0
      ? html`<button class="done-more" data-readonly="1" onClick=${() => setDoneExpanded(false)}>show less</button>`
      : "";
  const shownIn = key => key === "done" ? done.shown : (jobs[key] || []);
  return html`${cols.map(([key, title]) => html`
    <${Column} id=${key} title=${title} jobs=${jobs[key] || []} todos=${key === "todo" ? todos : key === "backlog" ? backlog : []} searching=${searching}
        footer=${key === "done" ? doneButton : ""} over=${over === key} onOver=${setOver} onDrop=${doDrop}>
      ${shownIn(key).map(j => html`<${Card} key=${j.ticket} job=${j} filter=${st.filter} decisions=${st.decisions} taskUrl=${st.taskUrl}
          open=${st.open === j.ticket} onToggle=${toggle} detail=${j => html`<${Detail} job=${j} decisions=${st.decisions} />`} />`)}
      ${key === "todo" ? todos.map(t => html`<${TodoCard} key=${t.ticket} task=${t} taskUrl=${st.taskUrl} filter=${st.filter} />`) : ""}
      ${key === "backlog" ? backlog.map(t => html`<${TodoCard} key=${t.ticket} task=${t} taskUrl=${st.taskUrl} filter=${st.filter} backlog=${true} />`) : ""}
    </${Column}>`)}`;
}
