// A card on the board: a job (with a detail that opens on a click) or a waiting task that has no job yet.
// The detail is still built by legacy.js (`window.detailHtml`) until its views move to components.
import {html, useState, useEffect} from "/ui/lib.mjs";
import {phaseClass, assigneeOf, taskLink, elapsed, lastStep, canWork, badgesOf, needsAttention, dimmed} from "/board/cards.mjs";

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
  return html`<div class="progress"><span class="spin"></span><span>${step.text || "running"} <${Elapsed} since=${step.ts} /></span></div>`;
}

// run a legacy window function by name with the ticket, without opening the card
const act = (name, ticket) => e => { e.stopPropagation(); window[name](ticket); };
const Button = ({title, name, ticket, cls = "", children}) =>
  html`<button class=${"chk-btn " + cls} title=${title} onClick=${act(name, ticket)}>${children}</button>`;

const startDrag = ticket => e => { e.dataTransfer.setData("text/plain", ticket); e.currentTarget.classList.add("dragging"); };
const endDrag = e => e.currentTarget.classList.remove("dragging");

export function Card({job, decisions, taskUrl, open, onToggle, detail, filter = {}}) {
  const attention = needsAttention(job), dim = dimmed(job, filter, decisions);
  const toggle = e => { if (!e.target.closest("textarea, button, a")) onToggle(job.ticket); };
  return html`<div class=${"card" + (attention ? " attention" : "") + (open ? " open" : "") + (dim ? " dim" : "")} id=${"card-" + job.ticket}
      draggable="true" data-ticket=${job.ticket} onClick=${toggle} onDragStart=${startDrag(job.ticket)} onDragEnd=${endDrag}>
    <div><a class="ticket" href=${taskLink(taskUrl, job.ticket)} target="_blank" rel="noopener" onClick=${e => e.stopPropagation()}>${job.ticket}</a> <${Pill} phase=${job.state?.phase || "?"} />
      <${Button} title="Check this job's merge requests and CI" name="requestCheck" ticket=${job.ticket}>check</${Button}>
      ${canWork(job) ? html`<${Button} title="Investigate before speccing" name="researchTask" ticket=${job.ticket}>research</${Button}>
        <${Button} title="Start or resume headless work on this ticket" name="startWork" ticket=${job.ticket}>start</${Button}>` : ""}
      <${Button} title="Talk to the agent and read what it did" name="viewOutput" ticket=${job.ticket} cls="out-btn">chat</${Button}></div>
    ${job.summary ? html`<div class="sum">${job.summary}</div>` : ""}
    <div class="meta">${(job.state?.repos || []).map(r => r.name).join(", ") || "—"}</div>
    ${job.assigned === undefined ? "" : html`<${Assignee} name=${job.assignee} mine=${job.assigned} />`}
    ${job.running ? html`<${Progress} job=${job} />` : ""}
    <div class="badges">${badgesOf(job, decisions).map(b => html`<span class=${"badge" + (b.kind ? " " + b.kind : "")}>${b.text}</span>`)}</div>
    <div class="detail" dangerouslySetInnerHTML=${{__html: detail ? detail(job) : ""}}></div>
  </div>`;
}

// a task waiting in the tracker, or one from the Backlog: it has no job until it is started
export function TodoCard({task, taskUrl, filter = {}, backlog = false}) {
  const dim = Object.values(filter).some(Boolean);          // a task with no job is neither waiting for me nor failing
  return html`<div class=${"card" + (dim ? " dim" : "")} id=${"jira-" + task.ticket} draggable="true" data-ticket=${task.ticket} data-jira="1"
      onDragStart=${startDrag(task.ticket)} onDragEnd=${endDrag}>
    <div><a class="ticket" href=${taskLink(taskUrl, task.ticket)} target="_blank" rel="noopener" onClick=${e => e.stopPropagation()}>${task.ticket}</a>
      <span class="pill muted">${backlog ? "backlog" : "todo"}</span></div>
    ${task.summary ? html`<div class="sum">${task.summary}</div>` : ""}
    <div class="meta">${task.project || ""}${task.status ? " · " + task.status : ""}</div>
    <${Assignee} name=${task.assignee} mine=${task.mine} />
    ${backlog ? "" : html`<div class="badges"><span class="badge">${task.matched || "assigned"}</span></div>`}
    <div>${backlog ? "" : html`<${Button} title="Investigate before speccing" name="researchTask" ticket=${task.ticket}>research</${Button}> `}<${Button}
        title=${backlog ? "Assign it to you, fetch it and write its spec (drag it to To do to only take it)" : "Fetch the task and write its spec"}
        name="startTodo" ticket=${task.ticket}>start</${Button}></div>
  </div>`;
}
