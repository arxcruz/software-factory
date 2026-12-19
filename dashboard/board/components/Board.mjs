// The columns. What they show comes from `boardState`, which legacy.js fills after each poll.
import {html, useState, createStore, useStore} from "/ui/lib.mjs";
import {showError} from "/ui/components/Toasts.mjs";
import {byColumn, DROP_PHASE} from "/board/cards.mjs";
import {Card, TodoCard} from "/board/components/Card.mjs";

const FILTER_KEY = "factory.filter";
function loadFilter() { try { return JSON.parse(localStorage.getItem(FILTER_KEY)) || {}; } catch (e) { return {}; } }
export function setFilter(key, on) {
  const filter = {...boardState.get().filter, [key]: on};
  try { localStorage.setItem(FILTER_KEY, JSON.stringify(filter)); } catch (e) { /* private mode: it just does not survive a reload */ }
  boardState.set({filter});
}

export const boardState = createStore({cols: [], jobs: [], todos: [], decisions: [], taskUrl: "", todoRule: "", open: null, filter: loadFilter()});

// what a drop does: a waiting task starts a job; a job moves to the phase of the column
export async function drop(ticket, column, {todoTickets, jobs, refresh = () => window.refresh()}) {
  if (todoTickets.has(ticket) && !jobs[ticket]) {          // a ticket that gained a job meanwhile is a regular card
    const r = await fetch("/api/jira-start/" + ticket, {method: "POST"});
    if (r.ok) refresh(); else showError((await r.text()) || "start failed");
    return;
  }
  const phase = DROP_PHASE[column];
  if (!phase) return;
  const r = await fetch("/api/phase/" + ticket, {method: "POST", headers: {"Content-Type": "application/json"}, body: JSON.stringify({phase})});
  if (r.ok) refresh(); else showError((await r.text()) || "phase change failed");
}

function Column({id, title, jobs, todos, over, onOver, onDrop, children}) {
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
    ${count ? "" : html`<div class="empty">empty${id === "todo" && boardState.get().todoRule ? html` — ${boardState.get().todoRule}` : ""}</div>`}
  </div>`;
}

export function Board() {
  const st = useStore(boardState);
  const [over, setOver] = useState(null);
  const jobs = byColumn(st.jobs, st.cols);
  const toggle = ticket => boardState.set({open: st.open === ticket ? null : ticket});
  const doDrop = (ticket, column) => drop(ticket, column, {
    todoTickets: new Set(st.todos.map(t => t.ticket)), jobs: Object.fromEntries(st.jobs.map(j => [j.ticket, j]))});
  return html`${st.cols.map(([key, title]) => html`
    <${Column} id=${key} title=${title} jobs=${jobs[key] || []} todos=${key === "todo" ? st.todos : []}
        over=${over === key} onOver=${setOver} onDrop=${doDrop}>
      ${(jobs[key] || []).map(j => html`<${Card} key=${j.ticket} job=${j} filter=${st.filter} decisions=${st.decisions} taskUrl=${st.taskUrl}
          open=${st.open === j.ticket} onToggle=${toggle} detail=${j => window.detailHtml(j)} />`)}
      ${key === "todo" ? st.todos.map(t => html`<${TodoCard} key=${t.ticket} task=${t} taskUrl=${st.taskUrl} filter=${st.filter} />`) : ""}
    </${Column}>`)}`;
}
