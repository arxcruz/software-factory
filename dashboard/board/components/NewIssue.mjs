// The "new issue" window: say what you want, the interview agent reads the repositories and asks a few
// questions (pick an option or type your own), then drafts the issue; you edit it and open it in the
// project's tracker. Nothing reaches the tracker before "Open the issue". The draft is kept on the server,
// so closing the window loses nothing: it comes back from the list of drafts.
//
// Layout: what the step is about fills the window and scrolls (.ni-body); its buttons sit in a bar across the
// bottom (.ni-actions), the main one solid and the others outlined (the button convention in ui.css).
import {html, useState, useEffect, createStore, useStore} from "/ui/lib.mjs";
import {flash, showError, askNotifications} from "/ui/components/Toasts.mjs";
import {confirmModal} from "/ui/components/Confirm.mjs";
import {Html} from "/board/components/Html.mjs";
import {show} from "/board/components/Modal.mjs";
import {md} from "/board/markdown.mjs";

// id: the open draft ("" for the list and the form); d: that draft as the server gave it
export const newIssueView = createStore({id: "", d: null, list: [], fields: {}});

const said = async (r, fallback) => ((await r.text()).replace(/^"|"$/g, "")) || fallback;
const post = (url, body) => fetch(url, {method: "POST", headers: {"Content-Type": "application/json"}, body: JSON.stringify(body || {})});
const when = ts => (ts || "").replace("T", " ").slice(0, 16);
const TRACKER = {github: "GitHub issue", gitlab: "GitLab issue", jira: "Jira ticket", local: "task file"};
const YES_NO = {yes: "Yes", no: "No"};
const draftUrl = (id, act) => `/api/issue-draft/${encodeURIComponent(id)}` + (act ? "/" + act : "");

export async function loadDrafts() {
  const r = await fetch("/api/issue-drafts");
  if (!r.ok) { showError(await said(r, "could not read the drafts")); return false; }
  const j = await r.json();
  newIssueView.set({list: j.drafts, fields: j.fields});
  return true;
}
export async function loadDraft(id) {
  const r = await fetch(draftUrl(id));
  if (!r.ok) { showError(await said(r, "no such draft")); newIssueView.set({id: "", d: null}); return false; }
  const d = await r.json();
  if (newIssueView.get().id === id) newIssueView.set({d, fields: d.fields || newIssueView.get().fields});
  return true;
}
const open = id => { newIssueView.set({id, d: null}); if (id) loadDraft(id); else loadDrafts(); };

// an answer is the options picked plus what was typed, in one line
export const answerText = (picked, other) => [...(picked || []), (other || "").trim()].filter(Boolean).join("; ");
// labels typed by hand: split on commas, trimmed, no repeats
export const splitLabels = text => [...new Set(String(text || "").split(",").map(s => s.trim()).filter(Boolean))];

// the window's title follows the draft: "new issue", then the issue's title, then the opened issue (a link)
export function titleOf(d) {
  if (d?.created_issue) return {ticket: d.created_issue.ticket, suffix: " — " + d.created_issue.title, url: d.created_issue.url || ""};
  const issue = [...(d?.turns || [])].reverse().find(t => t.role === "agent" && t.issue)?.issue;
  return {ticket: ".project", suffix: issue ? "new issue: " + issue.title : "new issue", url: ""};
}

function Frame({children, actions}) {
  return html`<div class="ni"><div class="ni-body">${children}</div><div class="ni-actions button-row">${actions}</div></div>`;
}
const Back = () => html`<button class="secondary" onClick=${() => open("")}>← drafts</button>`;

function Start() {
  const {list, fields} = useStore(newIssueView);
  const [text, setText] = useState(""), [busy, setBusy] = useState(false);
  const go = async () => {
    if (!text.trim()) { showError("say what the issue is about"); return; }
    setBusy(true); askNotifications();
    const r = await post("/api/issue-draft", {request: text});
    setBusy(false);
    if (!r.ok) { showError(await said(r, "could not start")); return; }
    const j = await r.json();
    if (j.error) showError(j.error);
    setText(""); open(j.id);
  };
  const drop = async id => {
    if (!await confirmModal("Delete this draft?", YES_NO)) return;
    const r = await post(draftUrl(id, "delete"));
    if (r.ok) loadDrafts(); else showError(await said(r, "could not delete"));
  };
  return html`<${Frame} actions=${html`<button id="ni-go" class="primary" disabled=${busy} onClick=${go}>${busy ? "starting…" : "Ask the agent"}</button>`}>
    <div id="new-issue" class="ni-start">
      <div class="dline">Describe what you want. The interview agent reads the repositories, checks the request
        makes sense and is not already a task, asks you a few questions, then drafts the ${TRACKER[fields.tracker] || "issue"}.
        Nothing is opened until you press <b>Open the issue</b>.</div>
      ${fields.error ? html`<div class="dline" style="color:var(--crit)">the tracker did not answer: ${fields.error}</div>` : null}
      <textarea id="ni-request" placeholder="What should change, and why?" value=${text} onInput=${e => setText(e.target.value)}></textarea>
      ${list.length ? html`<div class="ni-drafts"><h3>Drafts</h3>${list.map(x => html`<div class="ni-draft-row" key=${x.id}>
        <span class="ts">${when(x.created)}</span> ${x.opened ? html`<span class="pill ok">opened ${x.opened.ticket}</span>` : html`<span class="pill muted">draft</span>`}
        <b>${x.title}</b><span class="button-row"><button class="secondary" onClick=${() => open(x.id)}>open</button>
        <button class="secondary" onClick=${() => drop(x.id)}>delete</button></span></div>`)}</div>` : null}
    </div></${Frame}>`;
}

// one question: its options as choices to click (one, or several) and a box for your own words
function Question({q, n, of, value, onChange}) {
  const picked = value.picked || [], other = value.other || "";
  const toggle = opt => onChange({picked: q.multi ? (picked.includes(opt) ? picked.filter(o => o !== opt) : [...picked, opt]) : (picked[0] === opt ? [] : [opt]), other});
  const done = !!answerText(picked, other);
  return html`<div class=${"ni-q" + (done ? " done" : "")}>
    <div class="ni-qn">${n} of ${of}${q.multi ? " · pick any" : q.options?.length ? " · pick one" : ""}</div>
    <div class="ni-qt">${q.question}</div>
    ${q.why ? html`<div class="ni-why">${q.why}</div>` : null}
    ${q.options?.length ? html`<div class="ni-choices">${q.options.map(opt => html`<label key=${opt} class=${"ni-choice" + (picked.includes(opt) ? " on" : "")}>
      <input type=${q.multi ? "checkbox" : "radio"} name=${"ni-" + q.id} checked=${picked.includes(opt)} onClick=${() => toggle(opt)} /><span>${opt}</span></label>`)}</div>` : null}
    ${q.options?.length
      ? html`<input class="ni-other" type="text" placeholder=${q.multi ? "something else (optional)" : "or type your own answer"} value=${other} onInput=${e => onChange({picked, other: e.target.value})} />`
      : html`<textarea class="ni-other" rows="3" placeholder="your answer" value=${other} onInput=${e => onChange({picked, other: e.target.value})}></textarea>`}
  </div>`;
}

function Questions({id, turn, top}) {
  const [values, setValues] = useState({}), [busy, setBusy] = useState(false);
  const send = async body => {
    setBusy(true); askNotifications();
    const r = await post(draftUrl(id, "answer"), body);
    setBusy(false);
    if (!r.ok) { showError(await said(r, "could not send")); return; }
    loadDraft(id);
  };
  const answers = Object.fromEntries(turn.questions.map(q => [q.id, answerText(values[q.id]?.picked, values[q.id]?.other)]).filter(([, v]) => v));
  const count = Object.keys(answers).length, all = turn.questions.length;
  return html`<${Frame} actions=${html`
      <button id="ni-send" class="primary" disabled=${busy || !count} onClick=${() => send({answers})}>Send answers</button>
      <button class="secondary" disabled=${busy} title="Skip the rest of the questions: the agent decides what is left and lists it under Assumptions" onClick=${() => send({write_now: true})}>Write the issue now</button>
      <span class="note">${count} of ${all} answered${count && count < all ? " · the agent decides the rest" : ""}</span>
      <span class="grow"></span><${Back} />`}>
    ${top}
    <div id="ni-questions">${turn.questions.map((q, i) => html`<${Question} key=${q.id} q=${q} n=${i + 1} of=${all} value=${values[q.id] || {}} onChange=${v => setValues(x => ({...x, [q.id]: v}))} />`)}</div>
  </${Frame}>`;
}

// labels as chips: the issue's own, removable, and the tracker's known ones to add with a click
function Labels({labels, known, onChange}) {
  const [text, setText] = useState("");
  const add = names => { onChange([...new Set([...labels, ...names])]); setText(""); };
  const offered = (known || []).filter(l => !labels.includes(l)).slice(0, 20);
  return html`<div class="ni-labels">
    ${labels.map(l => html`<span class="chip" key=${l}>${l}<button class="chip-x" title=${"remove " + l} onClick=${() => onChange(labels.filter(x => x !== l))}>×</button></span>`)}
    <input id="ni-labels" type="text" placeholder="add a label" value=${text} onInput=${e => setText(e.target.value)}
      onKeyDown=${e => { if (e.key === "Enter" || e.key === ",") { e.preventDefault(); add(splitLabels(text)); } }}
      onBlur=${() => text.trim() && add(splitLabels(text))} />
    ${offered.length ? html`<div class="ni-known">${offered.map(l => html`<button class="chip add" key=${l} onClick=${() => add([l])}>+ ${l}</button>`)}</div>` : null}
  </div>`;
}

function Draft({id, turn, fields, top}) {
  const first = turn.issue;
  const [issue, setIssue] = useState({...first, labels: first.labels || [], points: first.points ?? ""});
  const [assign, setAssign] = useState(true), [editing, setEditing] = useState(false);
  const [asking, setAsking] = useState(false), [note, setNote] = useState(""), [busy, setBusy] = useState(false);
  const set = patch => setIssue(x => ({...x, ...patch}));
  const create = async () => {
    if (!issue.title.trim()) { showError("the issue needs a title"); return; }
    if (!await confirmModal(`Open "${issue.title.trim()}" as a ${TRACKER[fields.tracker] || "task"}?`, YES_NO)) return;
    setBusy(true);
    const body = {issue: {title: issue.title, body: issue.body, type: issue.type, labels: issue.labels, points: issue.points === "" ? null : issue.points}, assign};
    const r = await post(draftUrl(id, "create"), body);
    setBusy(false);
    if (!r.ok) { showError(await said(r, "could not open the issue")); return; }
    const j = await r.json();
    flash(`opened ${j.ticket}`);
    (j.warnings || []).forEach(w => showError(w));
    loadDraft(id); window.refresh && window.refresh();
  };
  const change = async () => {
    if (!note.trim()) { showError("say what should change"); return; }
    setBusy(true);
    const r = await post(draftUrl(id, "answer"), {feedback: note});
    setBusy(false);
    if (!r.ok) { showError(await said(r, "could not send")); return; }
    loadDraft(id);
  };
  const type = issue.type || fields.types?.[0];
  return html`<${Frame} actions=${asking ? html`
      <button class="primary" disabled=${busy} onClick=${change}>Send the changes</button>
      <button class="secondary" disabled=${busy} onClick=${() => setAsking(false)}>Never mind</button>`
    : html`
      <button id="ni-create" class="primary" disabled=${busy} onClick=${create}>Open the issue</button>
      <button class="secondary" disabled=${busy} onClick=${() => setAsking(true)}>Ask the agent for changes</button>
      <span class="grow"></span><${Back} />`}>
    ${top}
    <div id="ni-draft" class=${editing ? "editing" : ""}>
      <div class="ni-meta">
        ${fields.types?.length ? html`<label class="field">Type <select value=${type} onChange=${e => set({type: e.target.value})}>
          ${fields.types.map(t => html`<option value=${t} selected=${t === type}>${t}</option>`)}</select></label>` : null}
        ${fields.points ? html`<label class="field">Story points <select value=${String(issue.points)} onChange=${e => set({points: e.target.value})}>
          ${["", "1", "2", "3", "5", "8", "13"].map(p => html`<option value=${p} selected=${String(issue.points) === p}>${p || "none"}</option>`)}</select></label>` : null}
        ${fields.assign ? html`<label class="field check"><input type="checkbox" checked=${assign} onClick=${() => setAssign(!assign)} /> assign it to me (it shows in To do)</label>` : null}
      </div>
      ${fields.labels ? html`<div class="field">Labels <${Labels} labels=${issue.labels} known=${fields.known_labels} onChange=${labels => set({labels})} /></div>` : null}
      ${editing ? html`
        <div class="ni-title-row"><label class="field">Title<input id="ni-title" type="text" value=${issue.title} onInput=${e => set({title: e.target.value})} /></label>
          <button id="ni-toggle" class="secondary" onClick=${() => setEditing(false)}>Preview</button></div>
        <label class="field grow">Description<textarea id="ni-body" value=${issue.body} onInput=${e => set({body: e.target.value})}></textarea></label>`
      : html`<div class="ni-preview"><div class="ni-title-row"><h2 id="ni-title-view">${issue.title}</h2>
          <button id="ni-toggle" class="secondary" title="Edit the title and description" onClick=${() => setEditing(true)}>Edit</button></div>
        <${Html} class="mdspec" html=${md(issue.body)} /></div>`}
      ${asking ? html`<label class="field">What should change?<textarea id="ni-feedback" rows="4" value=${note} onInput=${e => setNote(e.target.value)}></textarea></label>` : null}
    </div>
  </${Frame}>`;
}

// an earlier round: what the agent found (folded) and each question with your answer
function Round({turn, next, n}) {
  return html`<div class="ni-round">
    <div class="ni-round-head">${turn.issue ? `draft ${n}` : `round ${n}`}${turn.ts ? " · " + when(turn.ts) : ""}</div>
    ${turn.notes ? html`<details><summary>what the agent found</summary><${Html} class="mdspec" html=${md(turn.notes)} /></details>` : null}
    ${(turn.questions || []).map(q => html`<div class="ni-qa" key=${q.id}><div class="q">${q.question}</div>
      <div class=${"a" + (next?.answers?.[q.id] ? "" : " none")}>${next?.answers?.[q.id] || "left to the agent"}</div></div>`)}
    ${next?.feedback ? html`<div class="ni-qa"><div class="q">you asked for changes</div><div class="a">${next.feedback}</div></div>` : null}
    ${next?.write_now ? html`<div class="ni-qa"><div class="a none">you asked for the issue to be written now</div></div>` : null}
  </div>`;
}

function Opened({d, id}) {
  const issue = [...d.turns].reverse().find(t => t.role === "agent" && t.issue)?.issue || {};
  const made = d.created_issue;
  const start = async () => {
    if (!await confirmModal(`Start ${made.ticket}? It fetches the task, updates the tracker per your policy and writes a spec.`, YES_NO)) return;
    const r = await post(draftUrl(id, "start"));
    if (!r.ok) { showError(await said(r, "could not start")); return; }
    flash(`${made.ticket} started`); window.closeModal(); window.refresh();
  };
  return html`<${Frame} actions=${html`<button id="ni-start" class="primary" onClick=${start}>Start work on it</button><span class="grow"></span><${Back} />`}>
    <div class="ni-opened"><span class="pill ok">opened</span> ${made.url ? html`<a href=${made.url} target="_blank" rel="noopener">${made.ticket}</a>` : html`<b>${made.ticket}</b>`}
      · the interview is kept with the task, so its spec starts from your answers.</div>
    <div class="ni-preview"><h2>${made.title}</h2><${Html} class="mdspec" html=${md(issue.body || "")} /></div>
  </${Frame}>`;
}

function Interview() {
  const {id, d, fields} = useStore(newIssueView);
  // follow the agent while it works
  useEffect(() => {
    const timer = setInterval(() => { const s = newIssueView.get(); if (s.id && (!s.d || s.d.running || s.d.waiting)) loadDraft(s.id); }, 2500);
    return () => clearInterval(timer);
  }, []);
  useEffect(() => { if (d) show(titleOf(d)); }, [d?.created_issue?.ticket, (d?.turns || []).length]);
  if (!d) return html`<${Frame} actions=${html`<${Back} />`}><div class="dline">loading…</div></${Frame}>`;
  if (d.created_issue) return html`<${Opened} d=${d} id=${id} />`;
  const turns = d.turns || [];
  const agentTurns = turns.map((t, i) => [t, i]).filter(([t]) => t.role === "agent");
  const last = agentTurns.length ? agentTurns[agentTurns.length - 1][0] : null;
  const earlier = agentTurns.slice(0, d.waiting ? agentTurns.length : -1);
  const retry = async () => {
    const r = await post(draftUrl(id, "retry"));
    if (!r.ok) showError(await said(r, "could not start")); else loadDraft(id);
  };
  const top = html`<details class="ni-asked"><summary>what you asked for · ${when(d.created)}</summary><div class="dline" style="white-space:pre-wrap">${d.request}</div></details>
    ${earlier.map(([t, i], n) => html`<${Round} key=${i} n=${n + 1} turn=${t} next=${turns[i + 1]} />`)}
    ${!d.waiting && last?.notes ? html`<div class="ni-found"><b>What the agent found</b><${Html} class="mdspec" html=${md(last.notes)} /></div>` : null}
    ${!d.waiting && last?.concern ? html`<div class="ni-concern"><b>Does this make sense?</b> ${last.concern}</div>` : null}`;
  if (d.error && !d.running) return html`<${Frame} actions=${html`<button class="primary" onClick=${retry}>Try again</button><span class="grow"></span><${Back} />`}>
    ${top}<div class="dline" style="color:var(--crit)">${d.error}</div></${Frame}>`;
  if (d.running || d.waiting) return html`<${Frame} actions=${html`${d.stalled ? html`<button class="primary" onClick=${retry}>Start the agent</button><span class="note">the agent has not started</span>` : null}<span class="grow"></span><${Back} />`}>
    ${top}<div class="progress"><span class="spin"></span><span>the agent is reading the repositories and the open tasks…</span></div>
    <div class="live">${(d.activity || []).map((l, n) => html`<div key=${n}>${l}</div>`)}</div></${Frame}>`;
  if (!last) return null;
  return last.issue ? html`<${Draft} key=${turns.length} id=${id} turn=${last} fields=${fields} top=${top} />`
    : html`<${Questions} key=${turns.length} id=${id} turn=${last} top=${top} />`;
}

export function NewIssue() {
  const {id} = useStore(newIssueView);
  useEffect(() => { if (!id) show({ticket: ".project", suffix: "new issue", url: ""}); }, [id]);
  return id ? html`<${Interview} key=${id} />` : html`<${Start} />`;
}
