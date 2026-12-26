// What an open card shows: its merge requests and CI, the RCA reports, the spec, the last step, decisions waiting.
// The buttons call the board's actions by name (window.*), the same way the card's own buttons do.
import {html} from "/ui/lib.mjs";
import {headline} from "/board/cards.mjs";

const stop = fn => e => { e.stopPropagation(); fn(); };

export function Detail({job: j, decisions = []}) {
  const s = j.state || {};
  const dec = decisions.filter(d => d.ticket === j.ticket);
  const pend = dec.filter(d => d.status === "pending").length;
  const rcaReports = (j.rca || []).filter(r => r.has_report);
  const last = (s.history || []).slice(-1)[0];
  const ev = (j.events || []).slice(-1)[0];   // only the newest event: full histories made expanded cards unusably tall
  const heldRefs = [...(s.held || []), ...(s.repos || []).flatMap(r => r.held || [])];   // ids and authors only
  const dropped =(s.replaced || []).filter(r => r.dropped_by === "owner");
  const link = (url, text) => html`<a href=${url} target="_blank" rel="noopener">${text}</a>`;
  return html`<${"div"}>
    ${(s.repos || []).map(r => { const url = r.mr?.web_url || r.mr?.url; return html`
      <div class="dline"><b>${r.name}</b> <span class="pill muted">${r.status || ""}</span></div>
      ${url ? html`<div class="dline">${link(url, "MR")} ${r.mr.state || ""} <button class="rca-btn" onClick=${stop(() => window.follow(j.ticket, r.name, false))}>stop following</button></div>` : null}
      ${(r.zuul || []).map(z => html`<div class="dline">CI ${z.pipeline}: <span class=${"pill " + (z.result === "success" ? "ok" : "crit")}>${z.result === "success" ? "SUCCESS" : "FAILURE"}</span>
          ${z.buildset_url ? html` ${link(z.buildset_url, "buildset")}` : null}</div>
        ${(z.failed_jobs || []).map(f => html`<div class="dline">FAILED: ${link(f.url, f.job)} <button class="rca-btn" onClick=${stop(() => window.requestRca(j.ticket, f.job))}>RCA</button></div>`)}`)}`; })}
    ${dropped.map(r => { const url = r.mr?.web_url || r.mr?.url; return html`<div class="dline" style="color:var(--muted)">not followed: ${r.name}${" "}
      ${url ? html`${link(url, "MR")} ` : null}<button class="rca-btn" onClick=${stop(() => window.follow(j.ticket, r.name, true))}>follow again</button></div>`; })}
    ${j.rca?.length ? html`<div class="dline" style="margin-top:6px"><b>rca</b> ${j.rca.map(r => r.build_id + (r.has_report ? " ✓" : " (logs only)")).join(", ")}</div>
      ${rcaReports.length ? html`<button data-readonly="1" onClick=${stop(() => window.viewRca(j.ticket))}>view RCA report</button> ` : null}
      <button onClick=${stop(() => window.cleanRca(j.ticket))}>delete logs</button>` : null}
    ${heldRefs.length ? html`<div class="dline" style="margin-top:6px"><span class="badge warn">outside</span> ${heldRefs.length} held back from the agents
      (${[...new Set(heldRefs.map(h => h.author).filter(Boolean))].join(", ") || "authors not trusted"})
      <button data-readonly="1" onClick=${stop(() => window.viewHeld(j.ticket))}>read and let through</button></div>` : null}
    ${j.has_spec ? html`<button data-readonly="1" onClick=${stop(() => window.viewSpec(j.ticket))}>view spec</button> ` : null}
    ${last?.note ? html`<div class="dline" style="color:var(--muted)">${headline(last.note, 200)}</div>` : null}
    ${ev ? html`<div class="dline" style="margin-top:6px"><b>activity</b></div><div class="ev"><span class="ts">${ev.ts || ""}</span> ${headline(ev.text, 200)}</div>
      <button data-readonly="1" onClick=${stop(() => window.viewActivity(j.ticket))}>see activity</button>` : null}
    ${dec.length ? html`<div class="dline" style="margin-top:6px"><button data-readonly="1" onClick=${stop(() => window.viewDecisions(j.ticket))}>see decisions (${dec.length})</button>
      ${pend ? html` <span class="pill warn">${pend} waiting for you</span>` : null}</div>` : null}
    ${j.findings || j.reviews?.length ? html`<div class="dline" style="color:var(--muted)">${j.findings ? "findings.md " : ""}${j.reviews?.join(" ") || ""}</div>` : null}
    ${s.phase === "needs-refinement" && j.questions?.length ? html`<button data-readonly="1" onClick=${stop(() => window.openModal(j))}>Answer ${j.questions.length} refinement questions</button>` : null}
    ${s.phase === "done" ? html`<div class="dline" style="margin-top:6px"><button onClick=${stop(() => window.deleteJob(j.ticket))}>delete</button></div>` : null}
  </${"div"}>`;
}
