// Lessons: what the curator proposes to teach the agents, decided by you. Nothing here is on a job card.
// The rule boxes and the incident filters are the component's own state, so the page redrawing the rest never
// wipes what is being typed.
import {html, useState, useEffect, createStore, useStore, postJSON, refusalText} from "/ui/lib.mjs";
import {flash, showError} from "/ui/components/Toasts.mjs";

export const lessonsView = createStore({d: null});

// true when the lessons were loaded (a refusal is shown as a toast)
export async function loadLessons() {
  const r = await fetch("/api/lessons");
  if (!r.ok) { showError((await r.text()) || "no lessons"); return false; }
  lessonsView.set({d: await r.json()});
  return true;
}

const when = ts => (ts || "").replace("T", " ").slice(0, 16);
const said = async (r, fallback) => refusalText(r.status, (await r.text()).replace(/^"|"$/g, "")) || fallback;
const plural = (n, word) => `${n} ${word}${n === 1 ? "" : "s"}`;
export const signalTone = sg => ({"declined": "crit", "dismissed": "crit", "run-failed": "crit", "step-failed": "crit"}[sg] || "warn");
export const statusTone = st => st === "approved" ? "ok" : st === "rejected" ? "crit" : st === "filed" ? "blue" : "muted";

// what the status line under the curator says
export function runLine(d, live) {
  const lr = d.last_run;
  if (live) return "the curator is reading the incidents: this takes a minute or two";
  if (!lr) return d.new_incidents ? "not run yet" : "nothing to read: incidents are recorded when a decision is declined, a fix fails or a step is dismissed";
  if (lr.status === "ok") return `last run ${when(lr.ts)} UTC: read ${lr.read} incidents, proposed ${plural(lr.added, "lesson")}` +
    (lr.added ? "" : " (it found no pattern strong enough to propose)") + (lr.left ? `; ${lr.left} more incidents are still unread: analyze again` : "");
  if (lr.status === "failed") return `last run ${when(lr.ts)} UTC failed: ${lr.error || ""}`;
  if (lr.status === "none") return "no new incidents since the last run";
  return "the last run did not finish: see jobs/.project/runs/";
}

function Pack({p}) {
  if (!p.configured) return html`<span class="pill warn">no pack</span> Lessons are stored in a pack. Create a private one with <code>${"factory init pack <dir>"}</code>, then set it in this project's settings in the hub (the Pack field, under Lessons) or with <code>${"factory edit project <name> --set pack=<dir>"}</code>; until then you can still reject a proposal or file it as an issue.`;
  if (!p.usable) return html`<span class="pill crit">pack not usable</span> see the dashboard log`;
  if (!p.writable) return html`<span class="pill warn">read-only pack</span> a pinned remote pack cannot take lessons; use a local pack`;
  return html`pack <code>${p.root}</code> · commit: ${p.commit}`;
}

function Decided({x}) {
  const tone = statusTone(x.status);
  return html`<div class=${"lcard " + tone}><div class="top"><b>${x.agent}</b>
    <span class=${"pill " + (tone === "blue" ? "p-blue" : tone)}>${x.status}</span>
    <span class="pill muted">${x.kind === "guard" ? "needs code" : x.scope}</span><span class="meta">${x.id}</span>
    <span class="when">${when(x.decided_at || x.revoked_at)} UTC</span></div>
    <div class="rule">${x.final_rule || x.rule}</div>
    ${x.file ? html`<div class="meta">in the pack: ${x.file}${x.merged ? " (already there)" : ""}</div>` : null}
    ${x.issue ? html`<div class="meta">issue: <a href=${x.issue} target="_blank" rel="noopener">${x.issue}</a></div>` : null}</div>`;
}

export function Lessons() {
  const {d} = useStore(lessonsView);
  const [rules, setRules] = useState({}), [filter, setFilter] = useState({agent: "", signal: ""});
  const lr = d && d.last_run;
  const live = !!d && (d.analyzing || (lr && lr.status === "started" && Date.now() - Date.parse(lr.ts) < 300000));
  // while the curator reads, look again every few seconds
  useEffect(() => {
    if (!live) return;
    const timer = setTimeout(() => window.viewLessons(true), 3000);
    return () => clearTimeout(timer);
  }, [live, d]);
  if (!d) return null;
  const p = d.pack, pend = d.proposals.filter(x => x.status === "pending");
  const act = async (id, what) => {
    const body = {};
    if (what === "approve" && rules[id] !== undefined) body.rule = rules[id];
    const r = await postJSON(`/api/lessons/${id}/${what}`, body);
    if (!r.ok) { flash(`${id}: ${await said(r, "failed")}`, true); return; }
    const out = await r.json();
    flash({approve: out.merged ? `${id} approved: the rule was already in the pack`
              : `${id} approved: written to ${out.file}` + (out.committed ? " and committed" : out.commit_error ? ` (not committed: ${out.commit_error})` : " (not committed yet)"),
           reject: `${id} rejected: it will not be proposed again`,
           issue: `${id} filed as an issue${out.issue ? ": " + out.issue : ""}`,
           revoke: `${id} revoked: agents stop seeing it`,
           renew: `${id} kept for another ${d.ttl_days} days`}[what] || `${id}: done`);
    window.viewLessons(true); window.refresh();
  };
  const post = async (url, good, bad) => {
    const r = await postJSON(url);
    if (!r.ok) flash(refusalText(r.status, await r.text()) || bad, true); else flash(good);
    window.viewLessons(true);
  };
  const active = d.proposals.filter(x => x.status === "approved" && x.kind === "prompt");
  const byAgent = {};
  active.forEach(x => (byAgent[x.agent] = byAgent[x.agent] || []).push(x));
  const incs = d.incident_list.filter(i => (!filter.agent || i.agent === filter.agent) && (!filter.signal || i.signal === filter.signal));
  const options = (key, cur) => html`<option value="">all</option>${[...new Set(d.incident_list.map(i => i[key]))].sort().map(v => html`<option selected=${v === cur}>${v}</option>`)}`;
  const done = d.proposals.filter(x => x.status !== "pending" && !(x.status === "approved" && x.kind === "prompt"));
  return html`<div id="les-list">
    <div class="dline"><${Pack} p=${p} /></div>
    <div class="dline">${plural(d.incidents, "incident")} recorded, ${d.new_incidents} not read yet · curator: ${d.curator}${" "}
      <button disabled=${!(d.new_incidents && !live)} onClick=${() => post("/api/lessons/analyze", "curator started: it reads the new incidents, this takes a minute or two", "could not start")}>${live ? "analyzing…" : "analyze now"}</button>
      ${p.uncommitted ? html` <button title="git commit in the pack; nothing is pushed" onClick=${() => post("/api/lessons/commit", "pack changes committed (nothing was pushed)", "could not commit")}>commit pack changes</button>` : null}</div>
    <div class="dline" style="color:var(--muted)">${runLine(d, live)}</div>
    <h3>Inbox (${pend.length})</h3>
    ${pend.length ? pend.map(x => { const guard = x.kind === "guard"; return html`<div class="ask" key=${x.id}>
      <span class=${"badge " + (guard ? "crit" : "")}>${guard ? "needs code" : "prompt lesson"}</span> <b>${x.agent}</b> · ${x.scope} · ${x.id}
      <textarea data-lesson=${x.id} rows="2" style="width:100%;margin:6px 0" readonly=${guard} value=${rules[x.id] ?? x.rule} onInput=${e => setRules(r => ({...r, [x.id]: e.target.value}))}></textarea>
      ${x.why ? html`<div class="dline">${x.why}</div>` : null}
      ${x.incidents.length ? html`<div class="dline" style="color:var(--muted)">evidence: ${x.incidents.join(", ")}</div>` : null}
      ${guard ? null : html`<button disabled=${!p.writable} onClick=${() => act(x.id, "approve")}>Approve</button> `}
      <button onClick=${() => act(x.id, "reject")}>Reject</button> <button title="File it as a factory issue" onClick=${() => act(x.id, "issue")}>File as issue</button></div>`; })
      : html`<div class="dline">nothing waiting</div>`}
    <h3>Active (${active.length})</h3>
    ${active.length ? Object.keys(byAgent).sort().map(a => byAgent[a].map(x => html`<div class=${"lcard " + (x.not_helping ? "crit" : x.expired ? "warn" : "ok")} key=${x.id}>
      <div class="top"><b>${a}</b><span class="pill muted">${x.scope}</span> <span class="meta">${x.id}</span>
        ${x.not_helping ? html`<span class="pill crit">not helping</span>` : null}${x.expired ? html`<span class="pill warn">review date passed</span>` : null}
        <span class="when">approved ${when(x.decided_at)} UTC</span></div>
      <div class="rule">${x.final_rule || x.rule}</div>
      <div class="meta">came back <b>${x.since}</b> time${x.since === 1 ? "" : "s"} since, <b>${x.before}</b> in the same time before${x.expired ? "" : ` · review in ${x.days_left} days`}</div>
      <button title=${`keep it for another ${d.ttl_days} days`} onClick=${() => act(x.id, "renew")}>Keep</button> <button title="remove it from the pack" onClick=${() => act(x.id, "revoke")}>Revoke</button></div>`))
      : html`<div class="dline">no lesson is in use</div>`}
    <h3>Incidents</h3>
    <details class="out" id="les-inc"><summary>${incs.length} of the last ${d.incident_list.length} (${d.incidents} recorded)</summary>
      <div class="dline">agent <select onChange=${e => setFilter(f => ({...f, agent: e.target.value}))}>${options("agent", filter.agent)}</select>${" "}
        signal <select onChange=${e => setFilter(f => ({...f, signal: e.target.value}))}>${options("signal", filter.signal)}</select></div>
      ${incs.map(i => html`<div class=${"lcard " + signalTone(i.signal)}><div class="top"><b>${i.agent}</b><span class=${"pill " + signalTone(i.signal)}>${i.signal}</span>
        <span class="meta">${i.ticket}</span><span class="when">${when(i.ts)} UTC</span></div>
        ${(i.evidence || "").trim() ? html`<pre class="lev">${(i.evidence || "").slice(0, 700)}</pre>` : null}</div>`)}</details>
    ${done.length ? html`<h3>Decided (${done.length})</h3>${done.slice(0, 8).map(x => html`<${Decided} key=${x.id} x=${x} />`)}
      ${done.length > 8 ? html`<details class="out"><summary>${done.length - 8} older</summary>${done.slice(8).map(x => html`<${Decided} key=${x.id} x=${x} />`)}</details>` : null}` : null}
  </div>`;
}
