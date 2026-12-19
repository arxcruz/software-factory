const COLS = JSON.parse(document.getElementById("boot").textContent);   // [key, title, phase] of each column, from the server
const esc = s => String(s ?? "").replace(/[&<>"]/g, c =>
  ({"&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;"}[c]));

// Every button shows it was pressed: it turns busy (spinner, disabled) until the
// requests it started have finished, so a click is never silent.
(() => {
  if (typeof window === "undefined" || typeof document === "undefined" || !window.fetch) return;  // not a browser (tests)
  const native = window.fetch.bind(window);
  let press = null;
  const release = p => { p.btn.disabled = false; p.btn.classList.remove("busy"); };
  document.addEventListener("click", e => {
    const b = e.target.closest ? e.target.closest("button") : null;
    if (!b || b.disabled) return;
    press = {btn: b, t: Date.now(), n: 0, timer: null};
    const p = press;
    b.classList.add("busy");
    p.timer = setTimeout(() => { if (!p.n) release(p); }, 700);
  }, true);
  window.fetch = (...args) => {
    const req = native(...args);
    const p = press;
    if (!p || Date.now() - p.t > 5000 || !p.btn.isConnected) return req;
    p.n++; p.btn.disabled = true; p.btn.classList.add("busy"); clearTimeout(p.timer);
    const done = () => { if (--p.n === 0) p.timer = setTimeout(() => release(p), 350); };
    req.then(done, done);
    return req;
  };
})();
// toasts and the notifications live in the components (main.mjs)
const {flash, showError, notify, askNotifications} = window.board;
// jsq: escape for single-quoted JS string literals in onclick attributes
// (esc's HTML entities decode back to raw quotes before JS parses them).
// Used for external data like Zuul job names.
const jsq = s => String(s ?? "").replace(/\\/g, "\\\\").replace(/'/g, "\\'");

let JOBS_BY_TICKET = {};
let DECISIONS = [];
let TODO_RULE = "";
let BACKLOG = [], BACKLOG_ON = false;
let TODO_TICKETS = [];   // Jira tickets waiting to be picked up

function decisionsFor(ticket) {
  return (DECISIONS || []).filter(d => d.ticket === ticket);
}

let TASK_URL = "";
const jiraUrl = t => TASK_URL ? TASK_URL.replace("{id}", encodeURIComponent(t))
  .replace("{n}", encodeURIComponent(String(t).replace(/^issue-/, ""))) : "#";

function modalHtml(j) {
  let out = "";
  (j.questions || []).forEach((q, i) => {
    out += `<div class="q"><div class="qt">${i + 1}. ${esc(q.question)}</div>` +
      (q.why ? `<div class="qw">${esc(q.why)}</div>` : "") +
      (q.options?.length ? `<div class="qw">options: ${esc(q.options.join(" / "))}</div>` : "") +
      `<textarea data-qid="${esc(q.id ?? i)}" placeholder="your answer"></textarea></div>`;
  });
  out += `<button onclick="saveAnswers('${esc(j.ticket)}')">Save answers &amp; resume</button>` +
    `<div class="msg" id="msg-${esc(j.ticket)}"></div>`;
  return out;
}

// The window's frame (title, text size, width, close) is the Modal component; views fill #modal-body.
function setModalTitle(ticket, suffix) {
  const url = ticket && ticket !== ".project" ? jiraUrl(ticket) : "#";
  window.board.modal({ticket: ticket || "", suffix: suffix || "", url: url !== "#" ? url : ""});
}
function showModal(view) { window.board.modal({open: true, view: view || null}); }

function openModal(j) {
  OUTPUT_OPEN = null;
  setModalTitle(j.ticket);
  document.getElementById("modal-body").innerHTML = modalHtml(j);
  showModal();
}
function closeModal() { window.board.modal({open: false, view: null}); OUTPUT_OPEN = null; DEC_OPEN = null; LESSONS_OPEN = false; AGENTS_OPEN = false; }

function detailHtml(j) {
  const s = j.state || {};
  let out = "";
  for (const r of (s.repos || [])) {
    out += `<div class="dline"><b>${esc(r.name)}</b> <span class="pill muted">${esc(r.status || "")}</span></div>`;
    const url = r.mr?.web_url || r.mr?.url;
    if (url) out += `<div class="dline"><a href="${esc(url)}" target="_blank" rel="noopener">MR</a> ${esc(r.mr.state || "")} ` +
      `<button class="rca-btn" onclick="event.stopPropagation(); follow('${jsq(j.ticket)}', '${jsq(r.name)}', false)">stop following</button></div>`;
    for (const z of (r.zuul || [])) {
      out += `<div class="dline">CI ${esc(z.pipeline)}: ` +
        `<span class="pill ${z.result === "success" ? "ok" : "crit"}">${z.result === "success" ? "SUCCESS" : "FAILURE"}</span>` +
        (z.buildset_url ? ` <a href="${esc(z.buildset_url)}" target="_blank" rel="noopener">buildset</a>` : "") + `</div>`;
      for (const f of (z.failed_jobs || []))
        out += `<div class="dline">FAILED: <a href="${esc(f.url)}" target="_blank" rel="noopener">${esc(f.job)}</a>` +
          ` <button class="rca-btn" onclick="event.stopPropagation(); requestRca('${jsq(j.ticket)}', '${jsq(f.job)}')">RCA</button></div>`;
    }
  }
  for (const r of (s.replaced || []).filter(r => r.dropped_by === "owner")) {
    const url = r.mr?.web_url || r.mr?.url;
    out += `<div class="dline" style="color:var(--muted)">not followed: ${esc(r.name)} ` +
      (url ? `<a href="${esc(url)}" target="_blank" rel="noopener">MR</a> ` : "") +
      `<button class="rca-btn" onclick="event.stopPropagation(); follow('${jsq(j.ticket)}', '${jsq(r.name)}', true)">follow again</button></div>`;
  }
  // RCA report — view it, or delete the downloaded logs.
  const rcaReports = (j.rca || []).filter(r => r.has_report);
  if (j.rca?.length) {
    out += `<div class="dline" style="margin-top:6px"><b>rca</b> ${j.rca.map(r =>
      esc(r.build_id) + (r.has_report ? " ✓" : " (logs only)")).join(", ")}</div>`;
    if (rcaReports.length)
      out += `<button onclick="event.stopPropagation(); viewRca('${jsq(j.ticket)}')">view RCA report</button> `;
    out += `<button onclick="event.stopPropagation(); cleanRca('${jsq(j.ticket)}')">delete logs</button>`;
  }
  // read (and, at spec phase, approve) the spec from the page.
  if (j.has_spec)
    out += `<button onclick="event.stopPropagation(); viewSpec('${jsq(j.ticket)}')">view spec</button> `;
  const last = (s.history || []).slice(-1)[0];
  if (last?.note) out += `<div class="dline" style="color:var(--muted)">${esc(last.note)}</div>`;
  if (j.events?.length) {
    // render only the newest event — full histories made
    // expanded cards unusably tall. Full log stays in events.jsonl/API.
    const ev = j.events[j.events.length - 1];
    out += `<div class="dline" style="margin-top:6px"><b>activity</b></div>` +
      `<div class="ev"><span class="ts">${esc(ev.ts || "")}</span> ${esc(ev.text || "")}</div>`;
  }
  const dec = decisionsFor(j.ticket);
  if (dec.length) {
    const pend = dec.filter(d => d.status === "pending").length;
    out += `<div class="dline" style="margin-top:6px"><button onclick="event.stopPropagation(); viewDecisions('${jsq(j.ticket)}')">` +
      `see decisions (${dec.length})</button>` +
      (pend ? ` <span class="pill warn">${pend} waiting for you</span>` : "") + `</div>`;
  }
  if (j.findings || j.reviews?.length)
    out += `<div class="dline" style="color:var(--muted)">${j.findings ? "findings.md " : ""}${j.reviews?.join(" ") || ""}</div>`;
  if (s.phase === "needs-refinement" && j.questions?.length) {
    out += `<button onclick="event.stopPropagation(); openModal(JOBS_BY_TICKET['${esc(j.ticket)}'])">` +
      `Answer ${j.questions.length} refinement questions</button>`;
  }
  return out;
}

// The decision history of a job in the modal: one collapsible entry per
// request, with what it did (details, report, diff).
let DEC_OPEN = null;
let LES_TTL = 90, AGENTS_OPEN = false, LESSONS_PENDING = 0, LESSONS_OPEN = false, LES_FILTER = {agent: "", signal: ""};
// The decisions window: the list is loaded here, drawn by components/Decisions.mjs
async function viewDecisions(ticket, update) {
  if (update && DEC_OPEN !== ticket) return;
  if (!await window.board.loadDecisions(ticket) || update) return;
  OUTPUT_OPEN = null; DEC_OPEN = ticket;
  setModalTitle(ticket, " — decisions");
  showModal("decisions");
}

// The Lessons view: what the curator proposes to teach the agents, decided by
// the owner. Nothing here is on a job card.
async function viewLessons(update) {
  const r = await fetch("/api/lessons");
  if (!r.ok) { showError((await r.text()) || "no lessons"); return; }
  const d = await r.json();
  if (update && !LESSONS_OPEN) return;
  const editing = update && document.querySelector("#modal textarea[data-lesson]:focus");
  if (editing) return;  // never wipe what is being typed
  LES_TTL = d.ttl_days;
  const p = d.pack, pend = d.proposals.filter(x => x.status === "pending");
  const when = ts => esc((ts || "").replace("T", " ").slice(0, 16));
  let h = `<div class="dline">` +
    (!p.configured ? `<span class="pill warn">no pack</span> Lessons are stored in a pack. Create a private one with ` +
        `<code>bin/pack.sh init &lt;dir&gt;</code> and set <code>pack: &lt;dir&gt;</code> in config.yaml; ` +
        `until then you can still reject a proposal or file it as an issue.`
      : !p.usable ? `<span class="pill crit">pack not usable</span> see the dashboard log`
      : !p.writable ? `<span class="pill warn">read-only pack</span> a pinned remote pack cannot take lessons; use a local pack`
      : `pack <code>${esc(p.root)}</code> · commit: ${esc(p.commit)}`) + `</div>`;
  const lr = d.last_run, fresh = lr && lr.status === "started" && Date.now() - Date.parse(lr.ts) < 300000;
  const live = d.analyzing || fresh;
  h += `<div class="dline">${d.incidents} incident${d.incidents === 1 ? "" : "s"} recorded, ${d.new_incidents} not read yet · ` +
    `curator: ${esc(d.curator)} <button onclick="analyzeLessons()" ${d.new_incidents && !live ? "" : "disabled"}>` +
    `${live ? "analyzing…" : "analyze now"}</button>` +
    (p.uncommitted ? ` <button onclick="commitLessons()" title="git commit in the pack; nothing is pushed">commit pack changes</button>` : "") +
    `</div>`;
  h += `<div class="dline" style="color:var(--muted)">` + (live ? "the curator is reading the incidents: this takes a minute or two"
    : !lr ? (d.new_incidents ? "not run yet" : "nothing to read: incidents are recorded when a decision is declined, a fix fails or a step is dismissed")
    : lr.status === "ok" ? `last run ${when(lr.ts)} UTC: read ${lr.read} incidents, proposed ${lr.added} lesson${lr.added === 1 ? "" : "s"}` +
        (lr.added ? "" : " (it found no pattern strong enough to propose)") +
        (lr.left ? `; ${lr.left} more incidents are still unread: analyze again` : "")
    : lr.status === "failed" ? `last run ${when(lr.ts)} UTC failed: ${esc(lr.error || "")}`
    : lr.status === "none" ? "no new incidents since the last run" : "the last run did not finish: see jobs/.project/runs/") + `</div>`;
  h += `<h3>Inbox (${pend.length})</h3>` + (pend.map(x => {
    const guard = x.kind === "guard";
    return `<div class="ask"><span class="badge ${guard ? "crit" : ""}">${esc(guard ? "needs code" : "prompt lesson")}</span> ` +
      `<b>${esc(x.agent)}</b> · ${esc(x.scope)} · ${esc(x.id)}` +
      `<textarea data-lesson="${esc(x.id)}" rows="2" style="width:100%;margin:6px 0" ${guard ? "readonly" : ""}>${esc(x.rule)}</textarea>` +
      (x.why ? `<div class="dline">${esc(x.why)}</div>` : "") +
      (x.incidents.length ? `<div class="dline" style="color:var(--muted)">evidence: ${x.incidents.map(esc).join(", ")}</div>` : "") +
      (guard ? "" : `<button onclick="lessonAct('${esc(x.id)}', 'approve')" ${p.writable ? "" : "disabled"}>Approve</button> `) +
      `<button onclick="lessonAct('${esc(x.id)}', 'reject')">Reject</button> ` +
      `<button onclick="lessonAct('${esc(x.id)}', 'issue')" title="File it as a factory issue">File as issue</button></div>`;
  }).join("") || `<div class="dline">nothing waiting</div>`);
  const act = d.proposals.filter(x => x.status === "approved" && x.kind === "prompt");
  h += `<h3>Active (${act.length})</h3>`;
  const byAgent = {};
  act.forEach(x => (byAgent[x.agent] = byAgent[x.agent] || []).push(x));
  h += Object.keys(byAgent).sort().map(a => byAgent[a].map(x =>
    `<div class="lcard ${x.not_helping ? "crit" : x.expired ? "warn" : "ok"}">` +
    `<div class="top"><b>${esc(a)}</b><span class="pill muted">${esc(x.scope)}</span> <span class="meta">${esc(x.id)}</span>` +
    (x.not_helping ? `<span class="pill crit">not helping</span>` : "") +
    (x.expired ? `<span class="pill warn">review date passed</span>` : "") +
    `<span class="when">approved ${when(x.decided_at)} UTC</span></div>` +
    `<div class="rule">${esc(x.final_rule || x.rule)}</div>` +
    `<div class="meta">came back <b>${x.since}</b> time${x.since === 1 ? "" : "s"} since, <b>${x.before}</b> in the same time before` +
    (x.expired ? "" : ` · review in ${x.days_left} days`) + `</div>` +
    `<button onclick="lessonAct('${esc(x.id)}', 'renew')" title="keep it for another ${d.ttl_days} days">Keep</button> ` +
    `<button onclick="lessonAct('${esc(x.id)}', 'revoke')" title="remove it from the pack">Revoke</button></div>`).join("")).join("")
    || `<div class="dline">no lesson is in use</div>`;
  const incs = d.incident_list.filter(i => (!LES_FILTER.agent || i.agent === LES_FILTER.agent) &&
                                           (!LES_FILTER.signal || i.signal === LES_FILTER.signal));
  const opts = (key, cur) => `<option value="">all</option>` + [...new Set(d.incident_list.map(i => i[key]))].sort()
    .map(v => `<option ${v === cur ? "selected" : ""}>${esc(v)}</option>`).join("");
  const sigTone = sg => ({"declined": "crit", "dismissed": "crit", "run-failed": "crit", "step-failed": "crit"}[sg] || "warn");
  const wasOpen = update && document.getElementById("les-inc")?.open;
  h += `<h3>Incidents</h3><details class="out" id="les-inc" ${wasOpen ? "open" : ""}><summary>${incs.length} of the last ` +
    `${d.incident_list.length} (${d.incidents} recorded)</summary>` +
    `<div class="dline">agent <select onchange="LES_FILTER.agent = this.value; viewLessons(true)">${opts("agent", LES_FILTER.agent)}</select> ` +
    `signal <select onchange="LES_FILTER.signal = this.value; viewLessons(true)">${opts("signal", LES_FILTER.signal)}</select></div>` +
    incs.map(i => `<div class="lcard ${sigTone(i.signal)}"><div class="top"><b>${esc(i.agent)}</b>` +
      `<span class="pill ${sigTone(i.signal)}">${esc(i.signal)}</span><span class="meta">${esc(i.ticket)}</span>` +
      `<span class="when">${when(i.ts)} UTC</span></div>` +
      ((i.evidence || "").trim() ? `<pre class="lev">${esc((i.evidence || "").slice(0, 700))}</pre>` : "") + `</div>`).join("") +
    `</details>`;
  const done = d.proposals.filter(x => x.status !== "pending" && !(x.status === "approved" && x.kind === "prompt"));
  const tone = st => st === "approved" ? "ok" : st === "rejected" ? "crit" : st === "filed" ? "blue" : "muted";
  const decidedCard = x => `<div class="lcard ${tone(x.status)}"><div class="top"><b>${esc(x.agent)}</b>` +
    `<span class="pill ${tone(x.status) === "blue" ? "p-blue" : tone(x.status)}">${esc(x.status)}</span>` +
    `<span class="pill muted">${esc(x.kind === "guard" ? "needs code" : x.scope)}</span><span class="meta">${esc(x.id)}</span>` +
    `<span class="when">${when(x.decided_at || x.revoked_at)} UTC</span></div>` +
    `<div class="rule">${esc(x.final_rule || x.rule)}</div>` +
    (x.file ? `<div class="meta">in the pack: ${esc(x.file)}${x.merged ? " (already there)" : ""}</div>` : "") +
    (x.issue ? `<div class="meta">issue: <a href="${esc(x.issue)}" target="_blank" rel="noopener">${esc(x.issue)}</a></div>` : "") +
    `</div>`;
  if (done.length)
    h += `<h3>Decided (${done.length})</h3>` + done.slice(0, 8).map(decidedCard).join("") +
      (done.length > 8 ? `<details class="out"><summary>${done.length - 8} older</summary>${done.slice(8).map(decidedCard).join("")}</details>` : "");
  if (!update) {
    OUTPUT_OPEN = null; DEC_OPEN = null; AGENTS_OPEN = false; LESSONS_OPEN = true;
    setModalTitle(".project", "Lessons");
    document.getElementById("modal-body").innerHTML = `<div id="les-list"></div>`;
    showModal();
  }
  const el = document.getElementById("les-list");
  if (el && el.dataset.html !== h) { el.innerHTML = h; el.dataset.html = h; }
  if (live) setTimeout(() => { if (LESSONS_OPEN) viewLessons(true); }, 3000);
}
// The Agents view: the engine's own agents and the ones a pack adds. Not on cards.
async function viewAgents(update) {
  const r = await fetch("/api/agents");
  if (!r.ok) { showError((await r.text()) || "no agents"); return; }
  const d = await r.json();
  if (update && !AGENTS_OPEN) return;
  if (update && document.querySelector("#modal select:focus")) return;
  const when = ts => esc((ts || "").replace("T", " ").slice(0, 16));
  let h = `<div class="dline">${d.pack ? "a pack is in use" : "no pack: built-in agents only"} · ` +
    `automatic hooks run only for agents listed under <code>agents.enabled</code> in config.yaml</div>`;
  h += d.agents.map(a => `<div class="ask"><b>${esc(a.name)}</b> ` +
    `<span class="pill ${a.source === "pack" ? "p-blue" : "muted"}">${esc(a.source)}${a.replaced ? " prompt" : ""}</span> ` +
    (a.enabled ? `<span class="pill ok">enabled</span> ` : "") +
    (a.runs ? "" : `<span class="pill warn">hook does not run yet</span> `) +
    `<div class="dline">${esc(a.description)}</div>` +
    `<div class="dline" style="color:var(--muted)">hook: ${esc(a.hook)} · ${esc(a.permissions)} · output: ${esc(a.output)}` +
    (a.inputs.length ? ` · inputs: ${a.inputs.map(esc).join(", ")}` : "") + `</div>` +
    (a.runnable ? `<select id="ag-t-${esc(a.name)}">${d.tickets.map(t => `<option>${esc(t)}</option>`).join("")}</select> ` +
      `<button onclick="runAgent('${esc(a.name)}')">Run on this job</button>` : "") + `</div>`).join("");
  const probs = Object.entries(d.problems);
  if (probs.length) h += `<h3>Problems</h3>` + probs.map(([k, v]) => `<div class="dline"><span class="pill crit">${esc(k)}</span> ${esc(v)}</div>`).join("");
  if (d.recent.length) h += `<h3>Recent runs</h3>` + d.recent.map(x =>
    `<div class="dline"><span class="ts">${when(x.started || x.queued)}</span> <b>${esc(x.agent)}</b> on ${esc(x.ticket)} · ${esc(x.hook)} ` +
    `<span class="pill ${x.status === "done" ? "ok" : x.status === "failed" ? "crit" : "muted"}">${esc(x.status)}</span>` +
    (x.error ? ` ${esc(x.error.slice(0, 160))}` : "") + `</div>`).join("");
  if (!update) {
    OUTPUT_OPEN = null; DEC_OPEN = null; LESSONS_OPEN = false; AGENTS_OPEN = true;
    setModalTitle(".project", "Agents");
    document.getElementById("modal-body").innerHTML = `<div id="ag-list"></div>`;
    showModal();
  }
  const el = document.getElementById("ag-list");
  if (el && el.dataset.html !== h) { el.innerHTML = h; el.dataset.html = h; }
}
async function runAgent(name) {
  const ticket = document.getElementById("ag-t-" + name).value;
  const r = await fetch(`/api/agents/${name}/run`, {
    method: "POST", headers: {"Content-Type": "application/json"}, body: JSON.stringify({ticket})});
  if (!r.ok) flash((await r.text()) || "could not start", true);
  else flash(`${name} started on ${ticket}`);
  setTimeout(() => viewAgents(true), 1500);
}

async function lessonAct(id, act) {
  const body = {};
  const box = document.querySelector(`#modal textarea[data-lesson="${id}"]`);
  if (act === "approve" && box) body.rule = box.value;
  const r = await fetch(`/api/lessons/${id}/${act}`, {
    method: "POST", headers: {"Content-Type": "application/json"}, body: JSON.stringify(body)});
  if (!r.ok) { flash(`${id}: ${(await r.text()).replace(/^"|"$/g, "") || "failed"}`, true); return; }
  const out = await r.json();
  flash({approve: out.merged ? `${id} approved: the rule was already in the pack`
            : `${id} approved: written to ${out.file}` + (out.committed ? " and committed" : out.commit_error ? ` (not committed: ${out.commit_error})` : " (not committed yet)"),
         reject: `${id} rejected: it will not be proposed again`,
         issue: `${id} filed as an issue${out.issue ? ": " + out.issue : ""}`,
         revoke: `${id} revoked: agents stop seeing it`,
         renew: `${id} kept for another ${LES_TTL} days`}[act] || `${id}: done`);
  viewLessons(true); refresh();
}
async function analyzeLessons() {
  const r = await fetch("/api/lessons/analyze", {method: "POST"});
  if (!r.ok) flash((await r.text()) || "could not start", true);
  else flash("curator started: it reads the new incidents, this takes a minute or two");
  viewLessons(true);
}
async function commitLessons() {
  const r = await fetch("/api/lessons/commit", {method: "POST"});
  if (!r.ok) flash((await r.text()) || "could not commit", true);
  else flash("pack changes committed (nothing was pushed)");
  viewLessons(true);
}

async function decide(id, verdict, note) {
  const body = {decision: verdict};
  if (note) body.note = note;
  askNotifications();
  // the card goes at once, so it cannot be clicked twice
  DECISIONS = DECISIONS.map(x => x.id === id ? {...x, status: verdict} : x);
  if (OUTPUT_OPEN) viewOutput(OUTPUT_OPEN, true);
  const r = await fetch("/api/decide/" + id, {
    method: "POST", headers: {"Content-Type": "application/json"},
    body: JSON.stringify(body)
  });
  if (r.ok) { flash(verdict === "approved" ? "approved: the runner picks it up now" : "declined"); refresh(); setTimeout(refresh, 1500); }  // the runner needs a moment
  if (!r.ok) showError((await r.text()) || "decision failed");
  else if (DEC_OPEN) { viewDecisions(DEC_OPEN, true); setTimeout(() => viewDecisions(DEC_OPEN, true), 1800); }
}

// The spec window (drawn by components/Spec.mjs); it offers Approve / Request changes while an approval waits for it
async function viewSpec(ticket) {
  OUTPUT_OPEN = null;
  const r = await fetch("/api/spec/" + ticket);
  if (!r.ok) { showError((await r.text()) || "no spec"); return; }
  const d = await r.json();
  const pend = decisionsFor(ticket).find(x => x.action === "spec:approve" && x.status === "pending");
  window.board.spec({ticket, text: d.spec, pending: JOBS_BY_TICKET[ticket]?.state?.phase === "spec" && pend ? pend.id : 0});
  setModalTitle(ticket, " — spec");
  showModal("spec");
}

// A job's window: its reports, the conversation, what waits for you (drawn by components/Output.mjs)
async function viewOutput(ticket, update) {
  if (update && OUTPUT_OPEN !== ticket) return;
  if (!await window.board.loadOutput(ticket)) return;
  if (update && OUTPUT_OPEN !== ticket) return;   // closed while loading
  if (!update) {
    setModalTitle(ticket, ticket === ".project" ? "project chat" : "");
    showModal("output");
  }
  OUTPUT_OPEN = ticket;
}

// Open the newest fix report (its diff) of a ticket and scroll to it.
async function readDiff(ticket) {
  if (OUTPUT_OPEN !== ticket) await viewOutput(ticket);
  window.board.output({diff: Date.now()});
}

async function startTodo(ticket) {
  if (!await confirmModal(`Start ${ticket}? It fetches the task, updates the tracker per your policy and writes a spec.`)) return;
  askNotifications();
  const r = await fetch("/api/jira-start/" + ticket, {method: "POST"});
  if (!r.ok) showError((await r.text()) || "could not start");
  setTimeout(refresh, 1000);
}
async function researchTask(ticket) {
  if (!await confirmModal(`Research ${ticket}? An agent investigates and writes notes the spec will use.`)) return;
  askNotifications();
  const r = await fetch("/api/research/" + ticket, {method: "POST"});
  if (r.ok) setTimeout(refresh, 1000); else showError((await r.text()) || "could not start");
}

async function setProfile(ticket, profile) {
  const r = await fetch("/api/profile/" + ticket, {
    method: "POST", headers: {"Content-Type": "application/json"},
    body: JSON.stringify({profile})
  });
  if (!r.ok) showError((await r.text()) || "could not switch");
  viewOutput(ticket, true);
}

async function startWork(ticket) {
  if (!await confirmModal(`Start headless work on ${ticket}? It continues from the current phase.`)) return;
  askNotifications();
  const r = await fetch("/api/start/" + ticket, {method: "POST"});
  if (r.ok) setTimeout(refresh, 1000); else showError((await r.text()) || "could not start");
}

async function follow(ticket, repo, wanted) {
  if (!wanted && !await confirmModal(`Stop following ${repo}? The factory ignores its CI and comments. The merge request itself is not touched.`)) return;
  const r = await fetch("/api/follow/" + ticket, {
    method: "POST", headers: {"Content-Type": "application/json"},
    body: JSON.stringify({repo, follow: wanted})});
  if (!r.ok) { showError((await r.text()) || "could not change"); return; }
  refresh();
}

// RCA button — confirm, then start an analysis.
async function requestRca(ticket, job) {
  if (!await confirmModal(`Request RCA for ${job} on ${ticket}?\n` +
               "It downloads the build's logs (Zuul: can be ~1 GB, kerberos needed)."))
    return;
  askNotifications();
  const r = await fetch("/api/rca/" + ticket, {
    method: "POST", headers: {"Content-Type": "application/json"},
    body: JSON.stringify({job})
  });
  if (r.ok) { notify(`${ticket}: RCA started for ${job}`); setTimeout(refresh, 1000); }
  else showError((await r.text()) || "rca request failed");
}

async function viewRca(ticket) {
  OUTPUT_OPEN = null;
  const r = await fetch("/api/rca/" + ticket);
  if (!r.ok) { showError((await r.text()) || "no report"); return; }
  const d = await r.json();
  window.board.rca({mode: "report", report: d.report});
  setModalTitle(ticket, " — RCA");
  showModal("rca");
}

// The RCA window for a build that has no ticket (drawn by components/Rca.mjs)
async function viewBuildRcas() {
  OUTPUT_OPEN = null; DEC_OPEN = null; LESSONS_OPEN = false; AGENTS_OPEN = false;
  const r = await fetch("/api/build-rcas");
  window.board.rca({mode: "builds", d: r.ok ? await r.json() : {builds: [], status: {}}});
  setModalTitle(".project", "RCA of a build");
  showModal("rca");
}
async function viewBuildRca(id) {
  const r = await fetch("/api/build-rcas?id=" + encodeURIComponent(id));
  if (!r.ok) { flash((await r.text()) || "no report", true); return; }
  const d = await r.json();
  window.board.rca({mode: "build", report: d.report, id});
  setModalTitle(".project", " RCA — " + id);
  showModal("rca");
}

async function cleanRca(ticket) {
  if (!await confirmModal(`Delete all downloaded RCA logs for ${ticket}?`)) return;
  const r = await fetch("/api/rca-clean/" + ticket, {method: "POST"});
  if (r.ok) refresh(); else showError((await r.text()) || "delete failed");
}

// check buttons — check one job, or every job (the click is the confirmation).
async function requestCheck(ticket) {
  askNotifications();
  const r = await fetch("/api/check/" + ticket, {method: "POST"});
  if (r.ok) { notify(`${ticket}: check started`); setTimeout(refresh, 1000); }
  else showError((await r.text()) || "check request failed");
}
async function requestCheckAll() {
  if (Object.keys(JOBS_BY_TICKET).length === 0) { showError("no job tickets to check"); return; }
  askNotifications();
  const r = await fetch("/api/check-all", {method: "POST"});
  if (r.ok) { notify(`checks started: ${(await r.json()).checked.join(", ")}`); setTimeout(refresh, 1000); }
  else showError((await r.text()) || "check-all request failed");
}

// the columns and cards are components (board/components/Board.mjs): hand them what the poll brought
function render(jobs) {
  JOBS_BY_TICKET = Object.fromEntries(jobs.map(j => [j.ticket, j]));
  window.board.state({cols: COLS, jobs, todos: TODO_TICKETS, backlog: BACKLOG, backlogEnabled: BACKLOG_ON, decisions: DECISIONS, taskUrl: TASK_URL, todoRule: TODO_RULE});
}

async function saveAnswers(ticket) {
  const answers = {};
  document.querySelectorAll(`#modal textarea[data-qid]`).forEach(t => {
    answers[t.dataset.qid] = t.value;
  });
  const msg = document.getElementById("msg-" + ticket);
  msg.className = "msg";
  msg.textContent = "saving…";
  const r = await fetch("/api/answers/" + ticket, {
    method: "POST", headers: {"Content-Type": "application/json"},
    body: JSON.stringify({answers})
  });
  if (r.ok) { msg.textContent = "saved — job resumed"; closeModal(); refresh(); }
  else {
    msg.className = "msg err";
    msg.textContent = await r.text();
  }
}


// Progress: what a running job is doing, for how long, and a notice when it ends.
let RUNNING = new Set(), lastPoll = 0, OUTPUT_OPEN = null;

const lastStep = j => (j.events || []).slice(-1)[0] || {};
// Jobs that were running at the last poll and are not any more.
function finishedNotices(before, jobs, decisions) {
  const quiet = j => (lastStep(j).text || "").startsWith("check: nothing new");
  return jobs.filter(j => before.has(j.ticket) && !j.running && !quiet(j)).map(j => {
    const waiting = decisions.some(d => d.ticket === j.ticket && d.status === "pending");
    return `${j.ticket}: ${lastStep(j).text || "finished"}` + (waiting ? " (approval waiting)" : "");
  });
}
const typing = () => [...document.querySelectorAll("#board textarea")].some(
  t => t === document.activeElement || t.value);
function tick() {
  const now = Date.now();
  if (now - lastPoll >= (RUNNING.size ? 3000 : 15000)) refresh();
}

async function refresh() {
  lastPoll = Date.now();
  const data = await (await fetch("/api/jobs")).json();
  DECISIONS = data.decisions || [];
  LESSONS_PENDING = data.lessons_pending || 0;
  if (LESSONS_OPEN) viewLessons(true);
  if (AGENTS_OPEN) viewAgents(true);
  TODO_TICKETS = data.todo_tickets || [];
  BACKLOG = data.backlog_tickets || [];
  BACKLOG_ON = !!data.backlog_enabled;
  TASK_URL = data.task_url || "";
  TODO_RULE = data.todo_rule || "";
  window.board.header({refresh: data.refresh || {}, lessonsPending: LESSONS_PENDING, profiles: data.profiles || {allowed: []}});
  finishedNotices(RUNNING, data.jobs, DECISIONS).forEach(notify);
  RUNNING = new Set(data.jobs.filter(j => j.running).map(j => j.ticket));
  document.title = (RUNNING.size ? `(${RUNNING.size} running) ` : "") + "software-factory board";
  if (!typing()) render(data.jobs);  // never wipe what is being typed
  // keep an open ticket window current (only changed parts are redrawn)
  if (OUTPUT_OPEN) viewOutput(OUTPUT_OPEN, true);
}

refresh();
setInterval(tick, 1000);
