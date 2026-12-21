// Root-cause analyses: a job's report, the window for a build that has no ticket (paste a link, watch the
// run, read earlier ones) and one such build's report.
import {html, useState, useEffect, createStore, useStore} from "/ui/lib.mjs";
import {flash, askNotifications} from "/ui/components/Toasts.mjs";
import {confirmModal} from "/ui/components/Confirm.mjs";
import {Html} from "/board/components/Html.mjs";
import {md} from "/board/markdown.mjs";

// mode: "report" (a job's RCA), "builds" (the form and the list), "build" (one build's report)
export const rcaView = createStore({mode: "report", report: "", id: "", d: {builds: [], status: {}}});

const when = ts => (ts || "").replace("T", " ").slice(0, 16);
const ago = ts => (ts || "").replace("T", " ").slice(5, 19);
const said = async (r, fallback) => ((await r.text()).replace(/^"|"$/g, "")) || fallback;

// what the ticketless run is doing now
export function RcaStatus({d}) {
  const st = d.status || {};
  if (st.running) return html`<div><span class="pill warn">running</span> the agent is working on a build: downloading logs, then analyzing (can take several minutes)</div>
    ${(st.events || []).map(e => html`<div>${ago(e.ts)} ${e.text}</div>`)}${(st.live || []).map(l => html`<div>${l}</div>`)}`;
  if (st.log && (!d.builds.length || st.log_ts > d.builds[0].mtime))
    return html`<div><span class="pill crit">last run stopped</span></div><div>${st.log}</div>`;
  return html`<div><span class="pill muted">idle</span> nothing running</div>`;
}

function Builds() {
  const {d} = useStore(rcaView);
  const [url, setUrl] = useState("");
  // the run's status follows while the window is open
  useEffect(() => {
    const timer = setInterval(async () => {
      const r = await fetch("/api/build-rcas");
      if (r.ok) rcaView.set({d: await r.json()});
    }, 3000);
    return () => clearInterval(timer);
  }, []);
  const run = async () => {
    const link = url.trim();
    if (!link) return;
    askNotifications();
    const r = await fetch("/api/build-rca", {method: "POST", headers: {"Content-Type": "application/json"}, body: JSON.stringify({url: link})});
    if (!r.ok) { flash(await said(r, "rca request failed"), true); return; }
    flash("RCA started"); setUrl("");
    window.viewBuildRcas();
  };
  const clean = async (id, bytes) => {
    if (!await confirmModal(`Delete the RCA of ${id}?\nThe report and its downloaded logs (${(bytes / 1048576).toFixed(0)} MB) are both removed.`)) return;
    const r = await fetch("/api/build-rca-clean", {method: "POST", headers: {"Content-Type": "application/json"}, body: JSON.stringify({id})});
    if (!r.ok) { flash(await said(r, "delete failed"), true); return; }
    flash("RCA deleted");
    window.viewBuildRcas();
  };
  return html`<div>
    <div class="dline">Paste a build link. It downloads the build's logs (Zuul: can be ~1 GB, kerberos needed) and writes a report here.</div>
    <div class="dline"><input id="rca-url" type="url" placeholder="https://..." style="width:70%" value=${url} onInput=${e => setUrl(e.target.value)} /> <button onClick=${run}>Run RCA</button></div>
    <div id="rca-status" class="live"><${RcaStatus} d=${d} /></div>
    ${d.builds.length ? html`<h3>Earlier builds</h3>${d.builds.map(b => html`<div class="dline" key=${b.id}>
      <span class="ts">${when(new Date(b.mtime * 1000).toISOString())}</span> <b>${b.id}</b>${" "}
      ${b.has_report ? html`<button onClick=${() => window.viewBuildRca(b.id)}>view report</button> ` : html`<span class="pill muted">no report yet</span> `}
      <button onClick=${() => clean(b.id, b.logs_bytes > 0 ? b.logs_bytes : 0)}>${b.logs_bytes > 0 ? `delete (${(b.logs_bytes / 1048576).toFixed(0)} MB)` : "delete"}</button></div>`)}` : null}
  </div>`;
}

export function Rca() {
  const {mode, report} = useStore(rcaView);
  if (mode === "builds") return html`<${Builds} />`;
  return html`<${Html} class="mdspec" html=${md(report)} />
    ${mode === "build" ? html`<div class="dline"><button class="secondary" onClick=${() => window.viewBuildRcas()}>← back</button></div>` : null}`;
}
