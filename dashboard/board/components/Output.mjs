// A job's window ("output"): its reports, the activity log, the conversation with its agent and what is
// waiting for you. The same window serves the project chat (ticket ".project"). The chat box keeps what you
// typed while the page refreshes the rest, because this component is not rebuilt, only redrawn.
import {html, useState, useEffect, useRef, createStore, useStore, postJSON, refusalText} from "/ui/lib.mjs";
import {showError, askNotifications} from "/ui/components/Toasts.mjs";
import {confirmModal} from "/ui/components/Confirm.mjs";
import {boardState} from "/board/components/Board.mjs";
import {Html} from "/board/components/Html.mjs";
import {SpecApproval} from "/board/components/SpecApproval.mjs";
import {aboutHtml, md} from "/board/markdown.mjs";
import {headline} from "/board/cards.mjs";

export const outputView = createStore({ticket: "", d: null, diff: 0, activity: 0});

// true when the output was loaded (a refusal is shown as a toast)
export async function loadOutput(ticket) {
  const r = await fetch("/api/output/" + ticket);
  if (!r.ok) { showError(await said(r, "no output")); return false; }
  outputView.set({ticket, d: await r.json()});
  return true;
}

const when = ts => (ts || "").replace("T", " ").slice(0, 16);
// the server answers an error as a JSON string: show the text, not its quotes
const said = async (r, fallback) => refusalText(r.status, (await r.text()).replace(/^"|"$/g, "")) || fallback;
const post = (url, body) => postJSON(url, body);

// what an approval card is about, in capitals: the pushes are the ones to read twice
export function kindOfAsk(action) {
  const a = action || "";
  return a.startsWith("runner:push:") ? "PUSH to the merge request"
    : a.startsWith("runner:reply:") ? "REPLY to a reviewer"
    : a.startsWith("runner:submit:") ? "PUSH and open merge requests"
    : a.startsWith("runner:newmr-submit:") ? "PUSH and open a NEW merge request"
    : a.startsWith("runner:newmr:") ? "PREPARE a new merge request (nothing is pushed)"
    : a.startsWith("runner:fix:") ? "EDIT locally (nothing is pushed)" : "approve";
}

const squash = t => String(t || "").replace(/\s+/g, " ").trim();

// is the error of a stopped step already in the report? Paragraphs of the error (long ones, and the last one
// whatever its length) are looked for as plain strings in the report, whitespace normalised.
export function errorInReport(error, report) {
  const rep = squash(report);
  if (!rep) return false;
  const paras = String(error || "").split(/\n\s*\n/).map(squash).filter(Boolean);
  if (!paras.length) return false;
  const last = paras[paras.length - 1];
  return paras.some(p => p.length >= 200 && rep.includes(p)) || rep.includes(last);
}

// the report with the greatest ts (the server sends them newest first, but do not rely on the position)
function newestReport(entries) {
  let best = null;
  for (const e of entries || []) if (!best || String(e.ts || "") > String(best.ts || "")) best = e;
  return best ? best.text : "";
}

// what the owner chose for each "why it stopped" (kept across redraws); absent: the default of the moment
const foldChoice = new Map();

// stopped or failed steps of this job, pending approvals of this job, then those of other jobs
function waiting(ticket, d, board) {
  const stopped = d.stopped || [];
  const pending = board.decisions.filter(x => x.status === "pending");
  return {stopped, approvals: [...pending.filter(x => x.ticket === ticket), ...pending.filter(x => x.ticket !== ticket)]};
}

function Busy({ticket, board}) {
  return board.jobs.filter(j => j.running && j.ticket !== ticket).map(j => html`<div class="progress" key=${"busy-" + j.ticket}><span class="spin"></span><span><b>${j.ticket}</b> ${headline(((j.events || []).slice(-1)[0] || {}).text) || "running"}</span></div>`);
}

// steps that stopped or failed, what runs on other tickets, and the approvals waiting anywhere
// (a conversation can propose on other tickets)
function Asks({ticket, d, board, stopped, approvals}) {
  const newest = newestReport(d.entries);
  const retry = async key => {
    const r = await post("/api/retry/" + ticket, {key});
    if (r.ok) setTimeout(() => window.refresh(), 1000); else showError(await said(r, "could not retry"));
  };
  const dismiss = async key => {
    const r = await post("/api/dismiss/" + ticket, {key});
    if (r.ok) window.viewOutput(ticket, true); else showError(await said(r, "could not remove"));
  };
  const decide = (...a) => window.decide(...a);
  return html`<div id="out-asks">
    ${stopped.map(s => {
      const fk = ticket + "|" + s.key;
      const dflt = !errorInReport(s.error, newest);
      const open = foldChoice.has(fk) ? foldChoice.get(fk) : dflt;
      const toggled = e => { if (e.target.open === dflt) foldChoice.delete(fk); else foldChoice.set(fk, e.target.open); };
      return html`<div class="ask" key=${s.key}><span class="badge crit">${s.retryable ? "STOPPED" : "FAILED"}</span>
      ${s.retryable ? html`<button onClick=${() => retry(s.key)}>retry</button> ` : null}
      <button title="Forget this step; it will not be proposed again" onClick=${() => dismiss(s.key)}>remove</button>
      <div>${s.kind} ${s.value}${s.description ? ` — ${s.description}` : ""}</div>
      ${s.error ? html`<details class="about" open=${open} onToggle=${toggled}><summary>why it stopped</summary><${Html} class="mdspec" html=${md(s.error)} /></details>` : null}</div>`;
    })}
    ${approvals.map(x => {
      const kind = kindOfAsk(x.action), about = aboutHtml(x);
      return html`<div class="ask" key=${x.id}><span class=${"badge " + (kind.startsWith("PUSH") ? "crit" : "")}>${kind}</span>
        <b>${x.ticket}</b>
        ${x.action === "spec:approve" ? html`<${SpecApproval} id=${x.id} />`
          : html`<button onClick=${() => decide(x.id, "approved")}>Approve</button> <button onClick=${() => decide(x.id, "declined")}>Decline</button>`}
        ${kind.startsWith("PUSH") ? html` <button onClick=${() => window.readDiff(x.ticket)}>read the diff</button>` : null}
        <div>${x.description || x.action}</div>${about ? html`<${Html} tag="div" html=${about} />` : null}</div>`;
    })}
    <${Busy} ticket=${ticket} board=${board} /></div>`;
}

// one line of the activity log: a long step (a builder that stopped says why at length) unfolds to all of it
function Step({at, text}) {
  const line = headline(text, 200);
  if (line === text.trim()) return html`<div class="ev"><span class="ts">${at}</span> ${text}</div>`;
  return html`<details class="ev step"><summary><span class="ts">${at}</span> ${line}</summary><${Html} class="mdspec" html=${md(text)} /></details>`;
}

// what the agent is doing right now: it takes the free room of the window and follows the newest line,
// until you scroll up to read
function Live({step, lines}) {
  const log = useRef(null), x = log.current;
  const atEnd = !x || x.scrollHeight - x.scrollTop - x.clientHeight < 30;      // measured before the new lines are drawn
  useEffect(() => { if (atEnd) log.current.scrollTop = log.current.scrollHeight; }, [lines]);
  return html`<div class="progress"><span class="spin"></span><span>${step || "running"}</span></div>
    <div class="live" ref=${log}>${lines.map(l => html`<div>${l}</div>`)}</div>`;
}

export function Output() {
  const {ticket, d, diff, activity} = useStore(outputView);
  const board = useStore(boardState);
  const [text, setText] = useState("");
  const reports = useRef(null), body = useRef(null), seen = useRef(null);
  // "read the diff": open the newest fix report and scroll to it (the newest is the last one)
  useEffect(() => {
    if (!diff || !reports.current) return;
    const all = [...reports.current.querySelectorAll("details.out")];
    const fixes = all.filter(x => x.querySelector("summary")?.textContent.startsWith("fix"));
    const target = fixes.length ? fixes[fixes.length - 1] : all[all.length - 1];
    if (!target) return;
    target.open = true;
    target.scrollIntoView({block: "start"});
  }, [diff]);
  // "see activity" on a card: open the whole activity log and scroll to it
  useEffect(() => {
    const log = activity && reports.current && reports.current.querySelector("details.activity");
    if (!log) return;
    log.open = true;
    log.scrollIntoView({block: "start"});
  }, [activity, !!d]);
  // a message you just sent is scrolled into view (the box you typed it in stays at the bottom of the window)
  const chat = d ? d.chat : null;
  useEffect(() => {
    if (!chat) return;
    const before = seen.current;
    seen.current = chat.length;
    if (before !== null && chat.slice(before).some(m => m.role === "user")) body.current.scrollTop = body.current.scrollHeight;
  }, [chat && chat.length]);
  if (!d) return null;
  const p = d.profiles || {allowed: []};
  const send = async () => {
    const message = text.trim();
    if (!message) return;
    askNotifications();
    const r = await post("/api/chat/" + ticket, {text: message});
    if (!r.ok) { showError(await said(r, "could not send")); return; }
    setText("");
    await window.viewOutput(ticket, true);
    setTimeout(() => window.refresh(), 1000);
  };
  const clear = async () => {
    if (!await confirmModal("Start a new conversation? The agent forgets this one. The job's spec, reports and files stay.")) return;
    const r = await postJSON("/api/chat-clear/" + ticket);
    if (!r.ok) { showError(await said(r, "could not clear")); return; }
    window.viewOutput(ticket, true);
  };
  const step = d.activity[0] || {};
  const w = waiting(ticket, d, board), waits = w.stopped.length + w.approvals.length > 0;
  return html`<div class="out-win"><div class="out-body" ref=${body}>
    <div id="out-profile">${p.allowed.length > 1 ? html`<div class="dline">agent profile for this ticket: <select onChange=${e => window.setProfile(ticket, e.target.value)}>
      ${p.allowed.map(n => html`<option value=${n} selected=${n === p.chosen}>${n}${n === p.default ? " (default)" : ""}</option>`)}</select></div>` : null}</div>
    <div id="out-reports" ref=${reports}>
      ${d.entries.slice().reverse().map((e, i) => html`<details class="out" key=${e.ts + e.title} open=${!d.chat.length && i === d.entries.length - 1}>
        <summary>${e.title} · ${when(e.ts)} UTC</summary><${Html} class="mdspec" html=${md(e.text)} /></details>`)}
      ${d.activity.length ? html`<details class="out activity"><summary>activity</summary>${d.activity.map(a => html`<${Step} at=${when(a.ts)} text=${a.text || ""} />`)}</details>` : null}
    </div>
    <div id="out-chat">${d.chat.map(m => html`<div class=${"chat " + m.role}><div class="who">${m.role === "user" ? "you" : m.role} · ${when(m.ts)}</div>
      <${Html} class="mdspec" html=${md(m.text)} /></div>`)}</div>
    <div id="out-live">${d.running ? html`<${Live} step=${step.text} lines=${d.live} />` : null}</div>
    ${waits ? null : html`<${Busy} ticket=${ticket} board=${board} />`}
    </div>${waits ? html`<${Asks} ticket=${ticket} d=${d} board=${board} stopped=${w.stopped} approvals=${w.approvals} />` : null}<div class="out-foot">
    <textarea id="out-text" rows="3" placeholder="message the agent (⌘/Ctrl+Enter to send)" value=${text}
      onInput=${e => setText(e.target.value)} onKeyDown=${e => { if (e.key === "Enter" && (e.metaKey || e.ctrlKey)) send(); }}></textarea>
    <button onClick=${send}>send</button>${" "}
    <button title="Forget this conversation, so old context is not sent again" onClick=${clear}>new conversation</button>${" "}
    <span id="out-context">${d.context ? html`<span class=${"badge " + (d.context > 100000 ? "crit" : "")}>context ≈ ${Math.round(d.context / 1000)}k tokens${d.context > 100000 ? " — consider a new conversation" : ""}</span>` : null}</span>
  </div></div>`;
}
