// Agents: the engine's own and the ones a pack adds, with a way to run one on a job. Not on the cards.
import {html, useState, createStore, useStore} from "/ui/lib.mjs";
import {flash, showError} from "/ui/components/Toasts.mjs";

export const agentsView = createStore({d: null});

// true when the agents were loaded (a refusal is shown as a toast)
export async function loadAgents() {
  const r = await fetch("/api/agents");
  if (!r.ok) { showError((await r.text()) || "no agents"); return false; }
  agentsView.set({d: await r.json()});
  return true;
}

const when = ts => (ts || "").replace("T", " ").slice(0, 16);
export const runTone = st => st === "done" ? "ok" : st === "failed" ? "crit" : "muted";

export function Agents() {
  const {d} = useStore(agentsView);
  const [chosen, setChosen] = useState({});
  if (!d) return null;
  const run = async name => {
    const ticket = chosen[name] || d.tickets[0];
    const r = await fetch(`/api/agents/${name}/run`, {method: "POST", headers: {"Content-Type": "application/json"}, body: JSON.stringify({ticket})});
    if (!r.ok) flash((await r.text()) || "could not start", true); else flash(`${name} started on ${ticket}`);
    setTimeout(() => window.viewAgents(true), 1500);
  };
  const probs = Object.entries(d.problems);
  return html`<div id="ag-list">
    <div class="dline">${d.pack ? "a pack is in use" : "no pack: built-in agents only"} · automatic hooks run only for agents listed under <code>agents.enabled</code> in config.yaml</div>
    ${d.agents.map(a => html`<div class="ask" key=${a.name}><b>${a.name}</b>${" "}
      <span class=${"pill " + (a.source === "pack" ? "p-blue" : "muted")}>${a.source}${a.replaced ? " prompt" : ""}</span>${" "}
      ${a.enabled ? html`<span class="pill ok">enabled</span> ` : null}${a.runs ? null : html`<span class="pill warn">hook does not run yet</span> `}
      <div class="dline">${a.description}</div>
      <div class="dline" style="color:var(--muted)">hook: ${a.hook} · ${a.permissions} · output: ${a.output}${a.inputs.length ? ` · inputs: ${a.inputs.join(", ")}` : ""}</div>
      ${a.runnable ? html`<select id=${"ag-t-" + a.name} value=${chosen[a.name] || d.tickets[0]} onChange=${e => setChosen(c => ({...c, [a.name]: e.target.value}))}>
        ${d.tickets.map(t => html`<option>${t}</option>`)}</select> <button onClick=${() => run(a.name)}>Run on this job</button>` : null}</div>`)}
    ${probs.length ? html`<h3>Problems</h3>${probs.map(([k, v]) => html`<div class="dline"><span class="pill crit">${k}</span> ${v}</div>`)}` : null}
    ${d.recent.length ? html`<h3>Recent runs</h3>${d.recent.map(x => html`<div class="dline"><span class="ts">${when(x.started || x.queued)}</span> <b>${x.agent}</b> on ${x.ticket} · ${x.hook}${" "}
      <span class=${"pill " + runTone(x.status)}>${x.status}</span>${x.error ? ` ${x.error.slice(0, 160)}` : ""}</div>`)}` : null}
  </div>`;
}
