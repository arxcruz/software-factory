// A job's decisions: every request it raised, the pending ones with Approve / Decline.
// app.mjs loads them (`loadDecisions`) when the window opens and again while it stays open.
import {html, createStore, useStore} from "/ui/lib.mjs";
import {showError} from "/ui/components/Toasts.mjs";
import {Html} from "/board/components/Html.mjs";
import {SpecApproval} from "/board/components/SpecApproval.mjs";
import {aboutHtml, diffHtml, esc, md} from "/board/markdown.mjs";

export const decisions = createStore({list: []});

// true when the list was loaded (an error is shown as a toast)
export async function loadDecisions(ticket) {
  const r = await fetch("/api/decisions/" + encodeURIComponent(ticket));
  if (!r.ok) { showError((await r.text()) || "no decisions"); return false; }
  decisions.set({list: await r.json()});
  return true;
}

const when = ts => (ts || "").replace("T", " ").slice(0, 16);
export const kindOf = action => (action || "").replace(/^runner:/, "").split(":").slice(0, 2).join(" ");
export const toneOf = d => d.status === "pending" ? "warn" : d.status === "approved" ? "ok" : d.status === "reviewing" ? "muted" : "crit";

export function Decision({d, decide}) {
  const pending = d.status === "pending", about = aboutHtml(d);
  return html`<details class="out" data-dec=${d.id} open=${pending || d.status === "reviewing"}>
    <summary>#${d.id} · ${kindOf(d.action)} <span class=${"pill " + toneOf(d)}>${d.status}</span>${d.decided_by ? html` by ${d.decided_by}` : null} · ${when(d.decided_at || d.raised_at)} UTC</summary>
    <div class="dline desc">${d.description || ""}</div>
    ${d.status === "reviewing" ? html`<div class="dline"><i>the spec reviewer is reading this spec: you can decide once it has answered</i></div>` : null}
    ${about ? html`<${Html} html=${about} />` : null}
    ${d.review ? html`<div class="dline"><b>spec reviewer:</b> ${d.review}</div>` : null}
    ${d.note ? html`<div class="dline"><b>${d.decided_by ? d.decided_by + "'s note" : "your note"}:</b> ${d.note}</div>` : null}
    ${d.report ? html`<${Html} class="mdspec" html=${md(d.report)} />` : null}
    ${d.patch ? html`<div class="dline"><b>declined patch</b></div><${Html} html=${diffHtml(esc(d.patch))} />` : null}
    ${pending && d.action === "spec:approve" ? html`<${SpecApproval} id=${d.id} />`
      : pending ? html`<button onClick=${() => decide(d.id, "approved")}>Approve</button> <button onClick=${() => decide(d.id, "declined")}>Decline</button>` : null}
  </details>`;
}

export function Decisions() {
  const {list} = useStore(decisions);
  return html`<div id="dec-list">${list.length ? list.map(d => html`<${Decision} key=${d.id} d=${d} decide=${(...a) => window.decide(...a)} />`)
    : html`<div class="dline">no decisions yet</div>`}</div>`;
}
