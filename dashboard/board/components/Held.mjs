// What was held back from the agents because its author is not trusted: each text in full and raw, with its
// author, the "outside" mark and the reason. The text is plain text in a <pre> (never rendered Markdown), so an
// HTML comment or hidden markup shows. "Let through" sends the item's (repo, kind, id) and the hash of the
// text shown: the owner approves exactly what they saw. With `start` it also starts the job.
import {html, createStore, useStore} from "/ui/lib.mjs";

export const heldView = createStore({ticket: "", items: [], start: false});

const when = ts => (ts || "").replace("T", " ").slice(0, 16);

function Item({item, ticket, start}) {
  const where = item.file ? ` on ${item.file}${item.line ? ":" + item.line : ""}` : "";
  const label = item.kind === "title+description" ? "title and description" : item.kind;
  return html`<div class="held-item">
    <div class="dline"><b>${item.author || "unknown"}</b> <span class="badge warn">outside</span>
      <span class="pill muted">${item.reason || ""}</span></div>
    <div class="dline" style="color:var(--muted)">${item.repo} · ${label} ${item.id}${where} · ${when(item.ts)}</div>
    <pre class="held-text" style="white-space:pre-wrap;overflow-wrap:anywhere">${item.text}</pre>
    <div class="dline" style="color:var(--muted)">sha256 ${String(item.sha256 || "").slice(0, 12)}</div>
    ${item.allowed || item.released ? html`<div class="dline"><span class="pill ok">let through</span></div>`
      : html`<button onClick=${() => window.letThrough(ticket, item, start && item.kind === "title+description")}>${start && item.kind === "title+description" ? "Let through and start" : "Let through"}</button>`}
  </div>`;
}

export function Held() {
  const {ticket, items, start} = useStore(heldView);
  return html`<div class="held">
    <p class="dline">An agent reads an item only after you let it through. Letting it through lets an agent read exactly this text; it approves no action.</p>
    ${items.length ? items.map(i => html`<${Item} key=${[i.repo, i.kind, i.id].join("|")} item=${i} ticket=${ticket} start=${start} />`)
      : html`<div class="empty">nothing is held for this task</div>`}
  </div>`;
}
