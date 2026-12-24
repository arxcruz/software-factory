// A card on the board: a job (with a detail that opens on a click) or a waiting task that has no job yet.
// The open detail is passed in (components/Detail.mjs).
import {html, useState, useEffect} from "/ui/lib.mjs";
import {phaseClass, assigneeOf, taskLink, elapsed, lastStep, headline, canWork, badgesOf, needsAttention, dimmed} from "/board/cards.mjs";

export function Pill({phase}) {
  return html`<span class=${"pill " + phaseClass(phase)}>${phase}</span>`;
}

function Assignee({name, mine}) {
  const a = assigneeOf(name, mine);
  return html`<div class=${"meta assignee" + (a.mine ? "" : " warn")}>assigned to ${a.who}</div>`;
}

// "1m 05s", counting up on its own
export function Elapsed({since}) {
  const [now, setNow] = useState(Date.now());
  useEffect(() => { const id = setInterval(() => setNow(Date.now()), 1000); return () => clearInterval(id); }, []);
  return html`<span class="elapsed">${elapsed(since, now)}</span>`;
}

function Progress({job}) {
  const step = lastStep(job);
  return html`<div class="progress"><span class="spin"></span><span>${headline(step.text) || "running"} <${Elapsed} since=${step.ts} /></span></div>`;
}

// run a board action by name with the ticket, without opening the card
const act = (name, ticket) => e => { e.stopPropagation(); window[name](ticket); };
// a small line icon before a button's word, drawn in the button's own text colour
const ICONS = {
  check: html`<path d="M20 12a8 8 0 1 1-2.3-5.6" /><path d="M20 4v4h-4" />`,
  research: html`<circle cx="11" cy="11" r="6" /><path d="m20 20-4.5-4.5" />`,
  start: html`<path d="M7 5v14l12-7z" fill="currentColor" />`,
  chat: html`<path d="M4 5h16v11H9l-5 4z" />`};
const Icon = ({name}) => html`<svg class="btn-icon" viewBox="0 0 24 24" aria-hidden="true" fill="none" stroke="currentColor"
  stroke-width="2.4" stroke-linecap="round" stroke-linejoin="round">${ICONS[name]}</svg>`;
const Button = ({title, name, ticket, cls = "", icon, children}) =>
  html`<button class=${"chk-btn " + cls} title=${title} onClick=${act(name, ticket)}>${icon ? html`<${Icon} name=${icon} />` : null}${children}</button>`;

const startDrag = ticket => e => { e.dataTransfer.setData("text/plain", ticket); e.currentTarget.classList.add("dragging"); };
const endDrag = e => e.currentTarget.classList.remove("dragging");

export function Card({job, decisions, taskUrl, open, onToggle, detail, filter = {}}) {
  const attention = needsAttention(job), dim = dimmed(job, filter, decisions);
  const badges = badgesOf(job, decisions);
  const toggle = e => { if (!e.target.closest("textarea, button, a")) onToggle(job.ticket); };
  return html`<div class=${"card" + (attention ? " attention" : "") + (open ? " open" : "") + (dim ? " dim" : "")} id=${"card-" + job.ticket}
      draggable="true" data-ticket=${job.ticket} onClick=${toggle} onDragStart=${startDrag(job.ticket)} onDragEnd=${endDrag}>
    <div class="card-top"><a class="ticket" href=${taskLink(taskUrl, job.ticket)} target="_blank" rel="noopener" onClick=${e => e.stopPropagation()}>${job.ticket}</a> <${Pill} phase=${job.state?.phase || "?"} /></div>
    ${job.summary ? html`<div class="sum">${job.summary}</div>` : ""}
    <div class="meta">${(job.state?.repos || []).map(r => r.name).join(", ") || "—"}</div>
    ${job.assigned === undefined ? "" : html`<${Assignee} name=${job.assignee} mine=${job.assigned} />`}
    ${job.running ? html`<${Progress} job=${job} />` : ""}
    ${badges.length ? html`<div class="badges">${badges.map(b => html`<span class=${"badge" + (b.kind ? " " + b.kind : "")}>${b.text}</span>`)}</div>` : ""}
    <div class="card-actions">
      <${Button} title="Check this job's merge requests and CI" name="requestCheck" ticket=${job.ticket} cls="a-check" icon="check">check</${Button}>
      ${canWork(job) ? html`<${Button} title="Investigate before speccing" name="researchTask" ticket=${job.ticket} cls="a-research" icon="research">research</${Button}>
        <${Button} title="Start or resume headless work on this ticket" name="startWork" ticket=${job.ticket} cls="a-start" icon="start">start</${Button}>` : ""}
      <${Button} title="Talk to the agent and read what it did" name="viewOutput" ticket=${job.ticket} cls="out-btn a-chat" icon="chat">chat</${Button}></div>
    <div class="detail">${detail ? detail(job) : ""}</div>
  </div>`;
}

// a task waiting in the tracker, or one from the Backlog: it has no job until it is started
export function TodoCard({task, taskUrl, filter = {}, backlog = false}) {
  // why it is waiting, unless that is only "assigned to you", which the assignee line already says
  const why = backlog || task.matched === "assigned" ? "" : task.matched || "";
  const dim = Object.values(filter).some(Boolean);          // a task with no job is neither waiting for me nor failing
  return html`<div class=${"card" + (dim ? " dim" : "")} id=${"jira-" + task.ticket} draggable="true" data-ticket=${task.ticket} data-jira="1"
      onDragStart=${startDrag(task.ticket)} onDragEnd=${endDrag}>
    <div class="card-top"><a class="ticket" href=${taskLink(taskUrl, task.ticket)} target="_blank" rel="noopener" onClick=${e => e.stopPropagation()}>${task.ticket}</a>
      <span class="pill muted">${backlog ? "backlog" : "todo"}</span></div>
    ${task.title || task.summary ? html`<div class="sum">${task.title || task.summary}</div>` : ""}
    <div class="meta">${task.project || ""}${task.status ? " · " + task.status : ""}</div>
    ${task.author ? html`<div class="meta">by ${task.author}${task.outside ? html` <span class="badge warn" title=${task.reason || ""}>outside</span> ${task.reason || ""}` : ""}</div>` : ""}
    <${Assignee} name=${task.assignee} mine=${task.mine} />
    ${why ? html`<div class="badges"><span class="badge">${why}</span></div>` : ""}
    <div class="card-actions">${backlog ? "" : html`<${Button} title="Investigate before speccing" name="researchTask" ticket=${task.ticket} cls="a-research" icon="research">research</${Button}>`}<${Button}
        title=${backlog ? "Assign it to you, fetch it and write its spec (drag it to To do to only take it)" : "Fetch the task and write its spec"}
        name="startTodo" ticket=${task.ticket} cls="a-start" icon="start">start</${Button}></div>
  </div>`;
}
