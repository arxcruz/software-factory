// Close on a click on the backdrop, but only when the press also began there:
// a drag that starts inside the card (resize handle, text selection) and ends
// outside it would otherwise count as a backdrop click.
let modalPressOnBackdrop = false;
document.getElementById("modal").addEventListener("mousedown", e => {
  modalPressOnBackdrop = e.target.id === "modal";
});
document.getElementById("modal").addEventListener("click", e => {
  if (e.target.id === "modal" && modalPressOnBackdrop) closeModal();
});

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
// An error as a toast (never a browser dialog); it stays until dismissed.
function showError(text) { flash(String(text), true); }
// A short confirmation of what an action did; failures stay until dismissed.
function flash(text, bad) {
  const t = document.createElement("div");
  t.className = "toast " + (bad ? "bad" : "good");
  t.textContent = text + (bad ? "  ✕" : "");
  t.onclick = () => t.remove();
  document.getElementById("toasts").appendChild(t);
  if (!bad) setTimeout(() => t.remove(), 5000);
}
// jsq: escape for single-quoted JS string literals in onclick attributes
// (esc's HTML entities decode back to raw quotes before JS parses them).
// Used for external data like Zuul job names.
const jsq = s => String(s ?? "").replace(/\\/g, "\\\\").replace(/'/g, "\\'");

let openCard = null;
let JOBS_BY_TICKET = {};
let DECISIONS = [];
let TODO_RULE = "";
let TODO_TICKETS = [];   // Jira tickets waiting to be picked up
let JIRA_TODO = new Set();

// who holds the task, for the card: "assigned to you", "assigned to Ana", "assigned to nobody"
function assigneeHtml(name, mine) {
  const who = mine ? "you" : (name && name !== "you" ? name : (name === "you" ? "you" : "nobody"));
  return `<div class="meta assignee${who === "you" ? "" : " warn"}">assigned to ${esc(who)}</div>`;
}

function jiraCardHtml(t) {
  return `<div class="card" draggable="true" data-ticket="${esc(t.ticket)}"
       data-jira="1" id="jira-${esc(t.ticket)}">
    <div><a class="ticket" href="${jiraUrl(t.ticket)}" target="_blank" rel="noopener"
           onclick="event.stopPropagation()">${esc(t.ticket)}</a>
      <span class="pill muted">todo</span></div>
    ${t.summary ? `<div class="sum">${esc(t.summary)}</div>` : ""}
    <div class="meta">${esc(t.project || "")}${t.status ? " · " + esc(t.status) : ""}</div>
    ${assigneeHtml(t.assignee, t.mine)}
    <div class="badges"><span class="badge">${esc(t.matched || "assigned")}</span></div>
    <div><button class="chk-btn" title="Investigate before speccing"
            onclick="event.stopPropagation(); researchTask('${jsq(t.ticket)}')">research</button>
      <button class="chk-btn" title="Fetch the task and write its spec"
            onclick="event.stopPropagation(); startTodo('${jsq(t.ticket)}')">start</button></div>
  </div>`;
}

function decisionsFor(ticket) {
  return (DECISIONS || []).filter(d => d.ticket === ticket);
}

function columnOf(j) {
  const s = j.state || {};
  if (s.repos?.some(r => ["ci-failed", "checks-failed"].includes(r.status))) return "failed";
  for (const [key, , phases] of COLS) {
    if (phases.includes(s.phase)) return key;
  }
  // "Needs me" column removed — unknown phases stay visible
  // in In progress rather than vanishing with their column.
  return "progress";
}

const PHASE_COLOR = {
  "fetch": "p-blue", "scoping": "p-blue", "spec": "p-blue",
  "build": "p-teal", "gate": "warn", "review": "p-purple",
  "submitted": "p-cyan", "ci-checking": "p-cyan",
  "changes-requested": "p-orange", "needs-refinement": "warn",
  "needs-human": "crit", "done": "ok",
};

function pill(p) {
  return `<span class="pill ${PHASE_COLOR[p] || "muted"}">${esc(p)}</span>`;
}

function cardBadges(j) {
  const s = j.state || {};
  const b = [];
  for (const r of (s.repos || [])) {
    if (r.status === "ci-failed") b.push(`<span class="badge crit">CI ✗ ${esc(r.name)}</span>`);
    else if (r.mr?.web_url || r.mr?.url) b.push(`<span class="badge">MR ${esc(r.name)}</span>`);
    else b.push(`<span class="badge">${esc(r.name)}</span>`);
    // buildset green but non-voting jobs failed/skipped.
    if (r.validation_incomplete)
      b.push(`<span class="badge crit">validation incomplete</span>`);
  }
  if (j.questions?.length && s.phase === "needs-refinement")
    b.push(`<span class="badge">${j.questions.length} questions</span>`);
  if (j.reports) b.push(`<span class="badge ok">triage ✓</span>`);
  if (j.rca?.some(r => r.has_report))
    b.push(`<span class="badge ok">RCA ✓</span>`);
  if (s.phase === "needs-refinement" || j.research_available)
    b.push(j.research_available
      ? `<span class="badge ok">research ✓</span>`
      : `<span class="badge">no research yet</span>`);
  const pend = decisionsFor(j.ticket).filter(d => d.status === "pending").length;
  if (pend) b.push(`<span class="badge crit">${pend} approval${pend > 1 ? "s" : ""}?</span>`);
  // a spec awaiting the owner's verdict is labeled explicitly.
  if (s.phase === "spec" &&
      decisionsFor(j.ticket).some(d => d.action === "spec:approve" && d.status === "pending"))
    b.push(`<span class="badge crit">spec approval?</span>`);
  return b.join("");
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

// Modal reading prefs: text size and window size, remembered in the browser.
const MODAL_PREF = "factory.modal";
function modalPrefs() { try { return JSON.parse(localStorage.getItem(MODAL_PREF)) || {}; } catch (e) { return {}; } }
function saveModalPrefs(patch) { localStorage.setItem(MODAL_PREF, JSON.stringify({...modalPrefs(), ...patch})); }
function applyModalPrefs() {
  const card = document.querySelector("#modal .modal-card"), p = modalPrefs();
  card.style.setProperty("--mz", p.zoom || 1);
  document.getElementById("modal-zl").textContent = Math.round((p.zoom || 1) * 100) + "%";
  if (p.w) card.style.setProperty("--modal-w", Math.min(p.w, innerWidth * 0.99) + "px");
  if (p.h) card.style.setProperty("--modal-h", Math.min(p.h, innerHeight * 0.96) + "px");
}
function modalZoom(step) {
  saveModalPrefs({zoom: Math.min(3, Math.max(0.6, Math.round(((modalPrefs().zoom || 1) + step) * 10) / 10))});
  applyModalPrefs();
}
function modalWide() {
  const card = document.querySelector("#modal .modal-card");
  const wide = card.offsetWidth < innerWidth * 0.9;
  saveModalPrefs({w: wide ? Math.floor(innerWidth * 0.96) : 0, h: wide ? Math.floor(innerHeight * 0.92) : 0});
  card.style.removeProperty("--modal-w"); card.style.removeProperty("--modal-h");
  applyModalPrefs();
}
document.querySelector("#modal .modal-card").addEventListener("mouseup", e => {
  const card = e.currentTarget;  // a drag on the resize handle ends here
  if (e.target === card && card.style.width !== undefined) saveModalPrefs({w: card.offsetWidth, h: card.offsetHeight});
});
document.addEventListener("keydown", e => {
  if (document.getElementById("modal").hidden || !(e.ctrlKey || e.metaKey)) return;
  if (e.key === "=" || e.key === "+") { e.preventDefault(); modalZoom(0.1); }
  else if (e.key === "-") { e.preventDefault(); modalZoom(-0.1); }
});

// The title links to the task in the tracker (Jira, GitHub or GitLab issue).
function setModalTitle(ticket, suffix) {
  const el = document.getElementById("modal-title");
  const url = ticket && ticket !== ".project" ? jiraUrl(ticket) : "#";
  el.innerHTML = ticket === ".project" ? esc(suffix || "project chat")
    : (url !== "#" ? `<a href="${esc(url)}" target="_blank" rel="noopener" title="open in the tracker">${esc(ticket)}</a>`
                   : esc(ticket)) + (suffix ? esc(suffix) : "");
}
function showModal() { applyModalPrefs(); document.getElementById("modal").hidden = false; }

function openModal(j) {
  OUTPUT_OPEN = null;
  setModalTitle(j.ticket);
  document.getElementById("modal-body").innerHTML = modalHtml(j);
  showModal();
}
function closeModal() { document.getElementById("modal").hidden = true; OUTPUT_OPEN = null; DEC_OPEN = null; LESSONS_OPEN = false; AGENTS_OPEN = false; }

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
async function viewDecisions(ticket, update) {
  const r = await fetch("/api/decisions/" + encodeURIComponent(ticket));
  if (!r.ok) { showError((await r.text()) || "no decisions"); return; }
  const list = await r.json();
  if (update && DEC_OPEN !== ticket) return;
  const keep = new Set([...document.querySelectorAll("#modal details[data-dec][open]")].map(d => d.dataset.dec));
  const seen = update && document.querySelector("#modal details[data-dec]");
  const when = ts => esc((ts || "").replace("T", " ").slice(0, 16));
  const html = list.map(d => {
    const pending = d.status === "pending";
    const pill = pending ? "warn" : d.status === "approved" ? "ok" : "crit";
    const open = seen ? keep.has(String(d.id)) : pending;
    let h = `<div class="dline desc">${esc(d.description || "")}</div>` + aboutHtml(d);
    if (d.note) h += `<div class="dline"><b>your note:</b> ${esc(d.note)}</div>`;
    if (d.report) h += `<div class="mdspec">${md(d.report)}</div>`;
    if (d.patch) h += `<div class="dline"><b>declined patch</b></div>` + diffHtml(esc(d.patch));
    if (pending)
      h += `<button onclick="decide(${d.id}, 'approved')">Approve</button> ` +
        `<button onclick="decide(${d.id}, 'declined')">Decline</button>`;
    return `<details class="out" data-dec="${d.id}" ${open ? "open" : ""}><summary>#${d.id} · ` +
      `${esc((d.action || "").replace(/^runner:/, "").split(":").slice(0, 2).join(" "))} ` +
      `<span class="pill ${pill}">${esc(d.status)}</span> · ${when(d.decided_at || d.raised_at)} UTC</summary>${h}</details>`;
  }).join("") || `<div class="dline">no decisions yet</div>`;
  if (update) {
    const el = document.getElementById("dec-list");
    if (el && el.dataset.html !== html) { el.innerHTML = html; el.dataset.html = html; }
    return;
  }
  OUTPUT_OPEN = null; DEC_OPEN = ticket;
  setModalTitle(ticket, " — decisions");
  document.getElementById("modal-body").innerHTML = `<div id="dec-list">${html}</div>`;
  document.getElementById("dec-list").dataset.html = html;
  showModal();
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

// minimal markdown → HTML for the spec modal. Security: the
// input is HTML-escaped FIRST, then markdown structure is applied to the
// escaped text — so raw HTML in a spec can never reach the DOM as
// markup. Supports what specs use: headings, fenced code blocks, bold,
// italic, inline code, links (http/https only), bullet/numbered lists,
// pipe tables, horizontal rules.
// A unified diff: tagged diff/patch, or recognisable by its headers.
function isDiff(lang, code) {
  return /^(diff|patch)$/i.test(lang) || /^(diff --git |@@ -\d)/m.test(code) ||
    (/^--- /m.test(code) && /^\+\+\+ /m.test(code) && /^@@ /m.test(code));
}
// `code` is already HTML-escaped. Rendered like a review page: one block per
// file with +/- counts, hunk headers, old/new line numbers, colored rows.
function diffHtml(code) {
  const files = [];
  let f = null, oldN = 0, newN = 0;
  const start = name => (f = {name, add: 0, del: 0, rows: []}, files.push(f));
  const row = (cls, a, b, sign, text) =>
    `<tr class="${cls}"><td class="n">${a}</td><td class="n">${b}</td><td class="c" data-s="${sign}">${text}</td></tr>`;
  const all = code.split("\n");
  for (let i = 0; i < all.length; i++) {
    const line = all[i], nextPlus = (all[i + 1] || "").startsWith("+++ ");
    let m;
    if ((m = line.match(/^diff --git a\/(.*?) b\/(.*)$/))) { start(m[2]); }
    else if (/^(index |new file|deleted file|old mode|new mode|similarity|rename |Binary )/.test(line)) { if (f) f.rows.push(row("meta", "", "", "", line)); }
    else if (nextPlus && (m = line.match(/^--- (?:a\/)?(.*)$/)) && !(f && f.hunks && !/^(\+\+\+ )/.test(all[i + 1]))) {
      if (!f || f.hunks) start(m[1]);
    }
    else if (line.startsWith("+++ ") && f && !f.hunks) { const n = line.slice(4).replace(/^b\//, ""); if (n !== "/dev/null") f.name = n; }
    else if ((m = line.match(/^@@ -(\d+)(?:,\d+)? \+(\d+)(?:,\d+)? @@(.*)$/))) {
      if (!f) start("changes");
      f.hunks = true; oldN = +m[1]; newN = +m[2];
      f.rows.push(row("hunk", "…", "…", "", line));
    }
    else if (!f) { continue; }
    else if (line.startsWith("+")) { f.add++; f.rows.push(row("add", "", newN++, "+", line.slice(1))); }
    else if (line.startsWith("-")) { f.del++; f.rows.push(row("del", oldN++, "", "−", line.slice(1))); }
    else if (line.startsWith("\\")) { f.rows.push(row("meta", "", "", "", line)); }
    else if (f.hunks) { f.rows.push(row("ctx", oldN++, newN++, "", line.slice(1))); }
  }
  if (!files.length) return `<pre class="code">${code}</pre>`;
  return files.map(x =>
    `<div class="diff"><div class="diff-file" onclick="this.parentNode.classList.toggle('collapsed')">` +
    `<span>${x.name}</span><span class="st"><span class="a">+${x.add}</span> <span class="d">&minus;${x.del}</span></span></div>` +
    `<div class="diff-body diff-scroll"><table>${x.rows.join("")}</table></div></div>`).join("");
}

function md(src) {
  const stash = [];
  let t = esc(src);
  // fenced code blocks first — their content must not be touched again
  t = t.replace(/```([a-zA-Z0-9_-]*)\n?([\s\S]*?)```/g, (_, lang, code) => {
    code = code.replace(/^\n|\n$/g, "");
    stash.push(isDiff(lang, code) ? diffHtml(code) : `<pre class="code">${code}</pre>`);
    return `\u0000${stash.length - 1}\u0000`;
  });
  const inline = s => s
    .replace(/`([^`]+)`/g, '<code>$1</code>')
    .replace(/\*\*([^*]+)\*\*/g, '<b>$1</b>')
    .replace(/\*([^*]+)\*/g, '<i>$1</i>')
    .replace(/\[([^\]]+)\]\((https?:\/\/[^)\s]+)\)/g, '<a href="$2" target="_blank" rel="noopener">$1</a>');
  const lines = t.split("\n");
  const out = [];
  let list = null, table = null;
  const flush = () => {
    if (list) { out.push(`<${list.tag}${list.start > 1 ? ` start="${list.start}"` : ""}>` + list.items.map(i => `<li>${inline(i)}</li>`).join("") + `</${list.tag}>`); list = null; }
    if (table) {
      out.push('<table class="mdtab">' + table.rows.map((r, ri) =>
        "<tr>" + r.map(c => (ri === 0 ? "<th>" : "<td>") + inline(c) + (ri === 0 ? "</th>" : "</td>")).join("") + "</tr>").join("") + "</table>");
      table = null;
    }
  };
  for (const line of lines) {
    const m = line.match(/^(#{1,4})\s+(.*)/);
    const cells = line.includes("|") ? line.replace(/^\s*\|/, "").replace(/\|\s*$/, "").split("|").map(c => c.trim()) : null;
    const quote = line.match(/^\s*&gt;\s?(.*)/);
    if (quote) { flush(); out.push(`<blockquote>${inline(quote[1])}</blockquote>`); }
    else if (m) { flush(); out.push(`<h${m[1].length + 1}>${inline(m[2])}</h${m[1].length + 1}>`); }
    else if (/^\s*\|\s*[-:]+/.test(line) && table) { /* separator row, already counted header */ }
    else if (cells && cells.length > 1 && !/^\s*$/.test(cells.join(""))) { if (!table) table = {rows: []}; table.rows.push(cells); }
    else if (/^\s*[-*]\s+/.test(line)) { if (list?.tag !== "ul") { flush(); list = {tag: "ul", items: []}; } list.items.push(line.replace(/^\s*[-*]\s+/, "")); }
    else if (/^\s*\d+\.\s+/.test(line)) { if (list?.tag !== "ol") { flush(); list = {tag: "ol", items: [], start: parseInt(line, 10)}; } list.items.push(line.replace(/^\s*\d+\.\s+/, "")); }
    else if (/^\s*(---+|\*\*\*)\s*$/.test(line)) { flush(); out.push("<hr>"); }
    else if (/^\s*$/.test(line)) { flush(); }
    else { flush(); out.push(`<p>${inline(line)}</p>`); }
  }
  flush();
  return out.join("\n").replace(/\u0000(\d+)\u0000/g, (_, i) => stash[+i]);
}

// view the job's spec in the modal; when the agent has raised
// a pending spec:approve request and the job sits at the spec phase, the
// modal also offers Approve / Request changes (feedback note rides on
// the declined decision).
async function viewSpec(ticket) {
  OUTPUT_OPEN = null;
  const r = await fetch("/api/spec/" + ticket);
  if (!r.ok) { showError((await r.text()) || "no spec"); return; }
  const d = await r.json();
  const j = JOBS_BY_TICKET[ticket];
  const pend = decisionsFor(ticket).find(
    x => x.action === "spec:approve" && x.status === "pending");
  let ctl = "";
  if (j?.state?.phase === "spec" && pend) {
    ctl = `<div class="dline" style="margin-top:8px">` +
      `<button onclick="event.stopPropagation(); decide(${pend.id}, 'approved')">Approve spec</button> ` +
      `<button onclick="event.stopPropagation(); document.getElementById('specrc-${jsq(ticket)}').hidden = false">Request changes</button>` +
      `<div id="specrc-${esc(ticket)}" hidden style="margin-top:6px">` +
      `<textarea id="specnote-${esc(ticket)}" placeholder="what should change?"></textarea>` +
      `<button onclick="event.stopPropagation(); decideSpecNote(${pend.id}, '${jsq(ticket)}')">submit feedback</button></div></div>`;
  }
  setModalTitle(ticket, " — spec");
  document.getElementById("modal-body").innerHTML =
    `<div class="mdspec">${md(d.spec)}</div>` + ctl;
  showModal();
}

async function decideSpecNote(id, ticket) {
  const ta = document.getElementById("specnote-" + ticket);
  const note = (ta.value || "").trim();
  if (!note) { showError("describe what should change"); return; }
  await decide(id, "declined", note);
  closeModal();
}

// Per-ticket output: reports and messages rendered, then the activity log.
async function viewOutput(ticket, update) {
  const r = await fetch("/api/output/" + ticket);
  if (!r.ok) { showError((await r.text()) || "no output"); return; }
  const d = await r.json();
  if (update && OUTPUT_OPEN !== ticket) return;  // closed while loading
  if (!update) {
    // built once, so refreshing never wipes what is being typed
    setModalTitle(ticket, ticket === ".project" ? "project chat" : "");
    document.getElementById("modal-body").innerHTML =
      `<div id="out-profile"></div><div id="out-reports"></div><div id="out-chat"></div><div id="out-live"></div>` +
      `<div id="out-asks"></div>` +
      `<textarea id="out-text" rows="3" placeholder="message the agent (⌘/Ctrl+Enter to send)"` +
      ` onkeydown="if (event.key === 'Enter' && (event.metaKey || event.ctrlKey)) sendChat('${jsq(ticket)}')"></textarea>` +
      `<button onclick="sendChat('${jsq(ticket)}')">send</button> ` +
      `<button title="Forget this conversation, so old context is not sent again"` +
      ` onclick="clearChat('${jsq(ticket)}')">new conversation</button> <span id="out-context"></span>`;
    showModal();
  }
  OUTPUT_OPEN = ticket;
  const when = ts => esc((ts || "").replace("T", " ").slice(0, 16));
  const set = (id, html) => {
    const el = document.getElementById(id);
    if (el && el.dataset.html !== html) { el.innerHTML = html; el.dataset.html = html; }
  };
  const p = d.profiles || {allowed: []};
  set("out-profile", p.allowed.length > 1
    ? `<div class="dline">agent profile for this ticket: <select onchange="setProfile('${jsq(ticket)}', this.value)">` +
      p.allowed.map(n => `<option value="${esc(n)}" ${n === p.chosen ? "selected" : ""}>${esc(n)}` +
        `${n === p.default ? " (default)" : ""}</option>`).join("") + `</select></div>` : "");
  let reports = d.entries.slice().reverse().map((e, i) =>
    `<details class="out" ${!d.chat.length && i === d.entries.length - 1 ? "open" : ""}>` +
    `<summary>${esc(e.title)} · ${when(e.ts)} UTC</summary><div class="mdspec">${md(e.text)}</div></details>`).join("");
  if (d.activity.length)
    reports += `<details class="out"><summary>activity</summary>` + d.activity.map(a =>
      `<div class="ev"><span class="ts">${when(a.ts)}</span> ${esc(a.text)}</div>`).join("") + `</details>`;
  set("out-reports", reports);
  set("out-chat", d.chat.map(m =>
    `<div class="chat ${esc(m.role)}"><div class="who">${m.role === "user" ? "you" : esc(m.role)} · ${when(m.ts)}</div>` +
    `<div class="mdspec">${md(m.text)}</div></div>`).join(""));
  set("out-context", d.context ? `<span class="badge ${d.context > 100000 ? "crit" : ""}">` +
    `context ≈ ${Math.round(d.context / 1000)}k tokens${d.context > 100000 ? " — consider a new conversation" : ""}</span>` : "");
  const step = d.activity[0] || {};
  set("out-live", d.running
    ? `<div class="progress"><span class="spin"></span><span>${esc(step.text || "running")}</span></div>` +
      `<div class="live">${d.live.slice(-12).map(l => `<div>${esc(l)}</div>`).join("")}</div>` : "");
  set("out-asks", (d.stopped || []).map(s =>
    `<div class="ask"><span class="badge crit">${s.retryable ? "STOPPED" : "FAILED"}</span> ` +
    `${esc(s.kind)} ${esc(s.value)}${s.description ? ` — ${esc(s.description)}` : ""} ` +
    (s.retryable ? `<button onclick="retryStep('${jsq(ticket)}', '${jsq(s.key)}')">retry</button> ` : "") +
    `<button title="Forget this step; it will not be proposed again" ` +
    `onclick="dismissStep('${jsq(ticket)}', '${jsq(s.key)}')">remove</button>` +
    (s.error ? `<details class="about" open><summary>why it stopped</summary>` +
      `<pre class="code" style="margin:4px 0">${esc(s.error)}</pre></details>` : "") + `</div>`).join("") +
    asksHtml(ticket, DECISIONS, Object.values(JOBS_BY_TICKET)));
}

// Approvals waiting anywhere (a conversation can propose on other tickets),
// plus what is running on those tickets, so a click visibly leads somewhere.
function asksHtml(open, decisions, jobs) {
  const busy = jobs.filter(j => j.running && j.ticket !== open).map(j =>
    `<div class="progress"><span class="spin"></span><span><b>${esc(j.ticket)}</b> ` +
    `${esc(((j.events || []).slice(-1)[0] || {}).text || "running")}</span></div>`).join("");
  return busy + decisions.filter(x => x.status === "pending").map(x => {
    const action = x.action || "";
    const kind = action.startsWith("runner:push:") ? "PUSH to the merge request"
      : action.startsWith("runner:reply:") ? "REPLY to a reviewer"
      : action.startsWith("runner:submit:") ? "PUSH and open merge requests"
      : action.startsWith("runner:newmr-submit:") ? "PUSH and open a NEW merge request"
      : action.startsWith("runner:newmr:") ? "PREPARE a new merge request (nothing is pushed)"
      : action.startsWith("runner:fix:") ? "EDIT locally (nothing is pushed)" : "approve";
    return `<div class="ask"><span class="badge ${kind.startsWith("PUSH") ? "crit" : ""}">${kind}</span> ` +
      `<b>${esc(x.ticket)}</b> — ${esc(x.description || action)}<br>` + aboutHtml(x) +
      `<button onclick="decide(${x.id}, 'approved')">Approve</button> ` +
      `<button onclick="decide(${x.id}, 'declined')">Decline</button>` +
      (kind.startsWith("PUSH")
        ? ` <button onclick="readDiff('${jsq(x.ticket)}')">read the diff</button>` : "") + `</div>`;
  }).join("");
}

// Open the newest fix report (its diff) of a ticket and scroll to it.
async function readDiff(ticket) {
  if (OUTPUT_OPEN !== ticket) await viewOutput(ticket);
  const all = [...document.querySelectorAll("#out-reports details.out")];
  const fixes = all.filter(d => d.querySelector("summary")?.textContent.startsWith("fix"));
  const target = fixes.length ? fixes[fixes.length - 1] : all[all.length - 1];  // newest is last
  if (!target) return;
  target.open = true;
  target.scrollIntoView({block: "start"});
}

// What approving does, in words, for the cards that edit or push.
function aboutHtml(x) {
  const a = x.about;
  if (!a) return "";
  const pre = t => `<pre class="code" style="margin:4px 0">${esc(t)}</pre>`;
  let h = "";
  if (a.kind === "fix") {
    h += `<div><b>What it will do:</b> a builder agent edits the files in this job's local copy of ` +
      `<code>${esc(a.value)}</code> and runs the checks. <b>Nothing is pushed or sent.</b> ` +
      `If it works, a second card asks to push; it replaces the merge request's one commit.</div>`;
    if (a.instructions) h += `<div><b>It is told:</b>${pre(a.instructions)}</div>`;
    else h += `<div>No file edit: only the commit message changes.</div>`;
    if (a.message) h += `<div><b>New commit message:</b>${pre(a.message)}</div>`;
  } else if (a.kind === "push" && a.info) {
    const i = a.info;
    h += `<div><b>Pushing:</b> replaces the merge request's commit <code>${esc(i.was || "?")}</code> ` +
      `with <code>${esc(i.now)}</code> (force-push to <code>${esc(a.value)}</code>). Checks passed locally.</div>`;
    h += `<div><b>Commit message:</b> ${esc(i.subject)}</div>`;
    if (i.asked) h += `<div><b>It was asked to:</b>${pre(i.asked)}</div>`;
    h += `<div><b>Files in this commit, as pushed:</b>${i.files ? pre(i.files) : " (none)"}</div>`;
  }
  return h ? `<details class="about" open><summary>what this does</summary>${h}</details>` : "";
}

function showDefaultProfile(p) {
  const el = document.getElementById("default-profile");
  if (!el || p.allowed.length < 2) return;
  const html = `default profile <select onchange="setDefaultProfile(this.value)">` + p.allowed.map(n =>
    `<option value="${esc(n)}" ${n === p.default ? "selected" : ""}>${esc(n)}</option>`).join("") + `</select>`;
  if (el.dataset.html !== html) { el.innerHTML = html; el.dataset.html = html; }
}
async function setDefaultProfile(profile) {
  const r = await fetch("/api/default-profile", {
    method: "POST", headers: {"Content-Type": "application/json"}, body: JSON.stringify({profile})});
  if (!r.ok) showError((await r.text()) || "could not switch");
}
async function retryStep(ticket, key) {
  const r = await fetch("/api/retry/" + ticket, {
    method: "POST", headers: {"Content-Type": "application/json"}, body: JSON.stringify({key})});
  if (r.ok) setTimeout(refresh, 1000); else showError((await r.text()) || "could not retry");
}
async function dismissStep(ticket, key) {
  const r = await fetch("/api/dismiss/" + ticket, {
    method: "POST", headers: {"Content-Type": "application/json"}, body: JSON.stringify({key})});
  if (r.ok) viewOutput(ticket, true); else showError((await r.text()) || "could not remove");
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

async function clearChat(ticket) {
  if (!await confirmModal("Start a new conversation? The agent forgets this one. The job's spec, reports and files stay.")) return;
  const r = await fetch("/api/chat-clear/" + ticket, {method: "POST"});
  if (!r.ok) { showError((await r.text()) || "could not clear"); return; }
  viewOutput(ticket, true);
}

async function sendChat(ticket) {
  const box = document.getElementById("out-text");
  const text = box.value.trim();
  if (!text) return;
  askNotifications();
  const r = await fetch("/api/chat/" + ticket, {
    method: "POST", headers: {"Content-Type": "application/json"},
    body: JSON.stringify({text})
  });
  if (!r.ok) { showError((await r.text()) || "could not send"); return; }
  box.value = "";
  await viewOutput(ticket, true);
  setTimeout(refresh, 1000);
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
  setModalTitle(ticket, " — RCA");
  document.getElementById("modal-body").innerHTML =
    `<div class="mdspec">${md(d.report)}</div>`;
  showModal();
}

async function viewBuildRcas() {
  OUTPUT_OPEN = null; DEC_OPEN = null; LESSONS_OPEN = false; AGENTS_OPEN = false;
  const r = await fetch("/api/build-rcas");
  const d = r.ok ? await r.json() : {builds: []};
  const when = ts => esc((ts || "").replace("T", " ").slice(0, 16));
  setModalTitle(".project", "RCA of a build");
  document.getElementById("modal-body").innerHTML =
    `<div class="dline">Paste a build link. It downloads the build's logs (Zuul: can be ~1 GB, kerberos needed) and writes a report here.</div>` +
    `<div class="dline"><input id="rca-url" type="url" placeholder="https://..." style="width:70%"> ` +
    `<button onclick="requestBuildRca()">Run RCA</button></div>` +
    `<div id="rca-status" class="live">${rcaStatusHtml(d)}</div>` +
    (d.builds.length ? `<h3>Earlier builds</h3>` + d.builds.map(b =>
      `<div class="dline"><span class="ts">${when(new Date(b.mtime * 1000).toISOString())}</span> <b>${esc(b.id)}</b> ` +
      (b.has_report ? `<button onclick="viewBuildRca('${jsq(b.id)}')">view report</button> ` :
       `<span class="pill muted">no report yet</span> `) +
      (b.logs_bytes > 0 ? `<button onclick="cleanBuildRca('${jsq(b.id)}', ${b.logs_bytes})">delete (${(b.logs_bytes / 1048576).toFixed(0)} MB)</button>` :
       `<button onclick="cleanBuildRca('${jsq(b.id)}', 0)">delete</button>`) + `</div>`).join("") : "");
  showModal();
}
function rcaStatusHtml(d) {
  const st = d.status || {};
  const ago = ts => esc((ts || "").replace("T", " ").slice(5, 19));
  let h = "";
  if (st.running) {
    h += `<div><span class="pill warn">running</span> the agent is working on a build: downloading logs, then analyzing (can take several minutes)</div>`;
    h += (st.events || []).map(e => `<div>${ago(e.ts)} ${esc(e.text)}</div>`).join("");
    h += (st.live || []).map(l => `<div>${esc(l)}</div>`).join("");
  } else if (st.log && (!d.builds.length || st.log_ts > d.builds[0].mtime)) {
    h += `<div><span class="pill crit">last run stopped</span></div><div>${esc(st.log)}</div>`;
  } else {
    h += `<div><span class="pill muted">idle</span> nothing running</div>`;
  }
  return h;
}
let rcaPoll = setInterval(async () => {
  const el = document.getElementById("rca-status");
  if (!el || document.getElementById("modal").hidden) return;
  const r = await fetch("/api/build-rcas");
  if (!r.ok) return;
  const d = await r.json();
  const h = rcaStatusHtml(d);
  if (el.dataset.h !== h) { el.innerHTML = h; el.dataset.h = h; }
}, 3000);
async function cleanBuildRca(id, bytes) {
  if (!await confirmModal(`Delete the RCA of ${id}?
The report and its downloaded logs (${(bytes / 1048576).toFixed(0)} MB) are both removed.`)) return;
  const r = await fetch("/api/build-rca-clean", {
    method: "POST", headers: {"Content-Type": "application/json"}, body: JSON.stringify({id})});
  if (!r.ok) { flash((await r.text()).replace(/^"|"$/g, "") || "delete failed", true); return; }
  flash("RCA deleted");
  viewBuildRcas();
}
async function requestBuildRca() {
  const url = document.getElementById("rca-url").value.trim();
  if (!url) return;
  askNotifications();
  const r = await fetch("/api/build-rca", {
    method: "POST", headers: {"Content-Type": "application/json"}, body: JSON.stringify({url})});
  if (!r.ok) { flash((await r.text()).replace(/^"|"$/g, "") || "rca request failed", true); return; }
  flash("RCA started");
  viewBuildRcas();
}
async function viewBuildRca(id) {
  const r = await fetch("/api/build-rcas?id=" + encodeURIComponent(id));
  if (!r.ok) { flash((await r.text()) || "no report", true); return; }
  const d = await r.json();
  setModalTitle(".project", " RCA — " + id);
  document.getElementById("modal-body").innerHTML =
    `<div class="mdspec">${md(d.report)}</div><div class="dline"><button onclick="viewBuildRcas()">&larr; back</button></div>`;
  showModal();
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

function render(jobs) {
  JOBS_BY_TICKET = Object.fromEntries(jobs.map(j => [j.ticket, j]));
  JIRA_TODO = new Set(TODO_TICKETS.map(t => t.ticket));
  const board = document.getElementById("board");
  const byCol = {};
  for (const j of jobs) (byCol[columnOf(j)] ??= []).push(j);
  board.innerHTML = COLS.map(([key, title]) => {
    const jobCards = (byCol[key] || []);
    const extra = (key === "todo") ? TODO_TICKETS.map(jiraCardHtml).join("") : "";
    const count = jobCards.length + ((key === "todo") ? TODO_TICKETS.length : 0);
    const droppable = ["failed", "jira-refine"].includes(key) ? "" : ' draggable="true" data-col="' + key + '"';
    return `<div class="col"${droppable} id="col-${key}">
      <div class="colhead"><span class="t">${title}</span><span class="c">${count}</span></div>
      ${jobCards.length ? jobCards.map(j => {
        const att = columnOf(j) === "failed" || ["needs-human", "changes-requested"].includes(j.state?.phase);
        return `<div class="card ${att ? "attention" : ""} ${openCard === j.ticket ? "open" : ""}"
             draggable="true" data-ticket="${esc(j.ticket)}" id="card-${esc(j.ticket)}">
          <div><a class="ticket" href="${jiraUrl(j.ticket)}" target="_blank" rel="noopener"
                 onclick="event.stopPropagation()">${esc(j.ticket)}</a> ${pill(j.state?.phase || "?")}
            <button class="chk-btn" title="Check this job's merge requests and CI"
                    onclick="event.stopPropagation(); requestCheck('${jsq(j.ticket)}')">check</button>
            ${["fetch", "scoping", "spec", "needs-refinement", "build", "review", "needs-human"].includes(j.state?.phase)
              && !j.running && !(j.state?.repos || []).some(r => r.mr)
              ? `<button class="chk-btn" title="Investigate before speccing"
                   onclick="event.stopPropagation(); researchTask('${jsq(j.ticket)}')">research</button>
                 <button class="chk-btn" title="Start or resume headless work on this ticket"
                   onclick="event.stopPropagation(); startWork('${jsq(j.ticket)}')">start</button>` : ""}
            <button class="chk-btn out-btn" title="Talk to the agent and read what it did"
                    onclick="event.stopPropagation(); viewOutput('${jsq(j.ticket)}')">chat</button></div>
          ${j.summary ? `<div class="sum">${esc(j.summary)}</div>` : ""}
          <div class="meta">${esc((j.state?.repos || []).map(r => r.name).join(", ") || "—")}</div>
          ${j.assigned === undefined ? "" : assigneeHtml(j.assignee, j.assigned)}
          ${j.running ? progressHtml(j) : ""}
          <div class="badges">${cardBadges(j)}</div>
          <div class="detail">${detailHtml(j)}</div>
        </div>`;
      }).join("") : ""}${extra || (count ? "" : `<div class="empty">empty${key === "todo" && TODO_RULE ? " &mdash; " + esc(TODO_RULE) : ""}</div>`)}
    </div>`;
  }).join("");
  wire();
}

function wire() {
  document.querySelectorAll(".card").forEach(c => {
    c.addEventListener("click", e => {
      if (e.target.closest("textarea, button, a")) return;
      const t = c.dataset.ticket;
      openCard = openCard === t ? null : t;
      document.querySelectorAll(".card").forEach(x => x.classList.remove("open"));
      if (openCard) c.classList.add("open");
    });
    c.addEventListener("dragstart", e => {
      e.dataTransfer.setData("text/plain", c.dataset.ticket);
      c.classList.add("dragging");
    });
    c.addEventListener("dragend", () => c.classList.remove("dragging"));
  });
  document.querySelectorAll(".col[draggable]").forEach(col => {
    col.addEventListener("dragover", e => { e.preventDefault(); col.classList.add("dragover"); });
    col.addEventListener("dragleave", () => col.classList.remove("dragover"));
    col.addEventListener("drop", async e => {
      e.preventDefault(); col.classList.remove("dragover");
      const ticket = e.dataTransfer.getData("text/plain");
      const target = col.dataset.col;
      // dropping a waiting task's card starts the job instead of
      // moving a phase — it has no job to move yet.
      // A ticket that gained a job since the last poll is a regular card.
      if (JIRA_TODO.has(ticket) && !JOBS_BY_TICKET[ticket]) {
        const r = await fetch("/api/jira-start/" + ticket, {method: "POST"});
        if (r.ok) refresh(); else showError((await r.text()) || "start failed");
        return;
      }
      const phase = {todo: "spec", progress: "build", review: "review",
                     pending: "submitted", done: "done"}[target];
      if (!phase) return;
      const r = await fetch("/api/phase/" + ticket, {
        method: "POST", headers: {"Content-Type": "application/json"},
        body: JSON.stringify({phase})
      });
      if (r.ok) refresh(); else showError((await r.text()) || "phase change failed");
    });
  });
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

document.addEventListener("keydown", e => { if (e.key === "Escape") closeModal(); });

document.getElementById("check-all").addEventListener("click", requestCheckAll);
document.getElementById("project-chat").addEventListener("click", () => viewOutput(".project"));
document.getElementById("update-repos").addEventListener("click", async e => {
  const b = e.target;
  b.disabled = true; b.textContent = "refreshing repos…";
  try {
    const r = await fetch("/api/update-repos", {method: "POST"});
    const j = await r.json();
    flash((j.output || "repos are up to date").trim(), !j.ok);
  } catch (err) { showError("update failed: " + err); }
  b.disabled = false; b.textContent = "refresh repos";
  refresh();
});
document.getElementById("refresh").addEventListener("click", async e => {
  const b = e.target;
  b.disabled = true; b.textContent = "refreshing…";
  try {
    const r = await fetch("/api/refresh", {method: "POST"});
    const j = await r.json();
    if (j.status === "already running") flash("a refresh is already running");
    else {
      const said = [`${j.checked} job${j.checked === 1 ? "" : "s"} with an open merge request checked`,
        j.waiting === null ? "waiting tasks: could not read" : `${j.waiting} waiting task${j.waiting === 1 ? "" : "s"}`];
      if ((j.errors || []).length) showError(said.join(" · ") + "\n" + j.errors.join("\n"));
      else flash(said.join(" · "));
    }
  } catch (err) { showError("refresh failed: " + err); }
  b.disabled = false; b.textContent = "refresh status";
  refresh();
});

// Progress: what a running job is doing, for how long, and a notice when it ends.
let RUNNING = new Set(), lastPoll = 0, OUTPUT_OPEN = null;

const lastStep = j => (j.events || []).slice(-1)[0] || {};
const elapsed = (ts, now) => {
  const s = Math.max(0, Math.floor((now - Date.parse(ts)) / 1000)) || 0;
  return s < 60 ? `${s}s` : `${Math.floor(s / 60)}m ${String(s % 60).padStart(2, "0")}s`;
};
function progressHtml(j) {
  const step = lastStep(j);
  return `<div class="progress"><span class="spin"></span><span>${esc(step.text || "running")} ` +
    `<span class="elapsed" data-since="${esc(step.ts || "")}">${elapsed(step.ts, Date.now())}</span></span></div>`;
}
// Jobs that were running at the last poll and are not any more.
function finishedNotices(before, jobs, decisions) {
  const quiet = j => (lastStep(j).text || "").startsWith("check: nothing new");
  return jobs.filter(j => before.has(j.ticket) && !j.running && !quiet(j)).map(j => {
    const waiting = decisions.some(d => d.ticket === j.ticket && d.status === "pending");
    return `${j.ticket}: ${lastStep(j).text || "finished"}` + (waiting ? " (approval waiting)" : "");
  });
}
function notify(text) {
  const t = document.createElement("div");
  t.className = "toast";
  t.textContent = text + "  ✕";
  t.onclick = () => t.remove();  // stays until dismissed
  document.getElementById("toasts").appendChild(t);
  if (window.Notification && Notification.permission === "granted")
    new Notification("software-factory", {body: text});
}
function askNotifications() {
  if (window.Notification && Notification.permission === "default") Notification.requestPermission();
}
const typing = () => [...document.querySelectorAll("#board textarea")].some(
  t => t === document.activeElement || t.value);
function tick() {
  const now = Date.now();
  document.querySelectorAll(".elapsed").forEach(e => { e.textContent = elapsed(e.dataset.since, now); });
  if (now - lastPoll >= (RUNNING.size ? 3000 : 15000)) refresh();
}

let SEEN_REFRESH = null;
// "refreshing…" while the board looks at its tasks (also the first time, right after it starts), then
// when it last did; an error from a refresh nobody clicked shows once as a toast
function showRefreshState(r) {
  const out = document.getElementById("refresh-state");
  if (r.running) out.textContent = "refreshing…";
  else if (r.at) out.textContent = "refreshed " + new Date(r.at).toLocaleTimeString([], {hour: "2-digit", minute: "2-digit"})
    + (r.waiting === null || r.waiting === undefined ? "" : " · " + r.waiting + " waiting");
  else out.textContent = "";
  if (!r.running && r.at && r.at !== SEEN_REFRESH) {
    SEEN_REFRESH = r.at;
    if (r.by === "timer" && (r.errors || []).length) showError("refresh: " + r.errors.join("\n"));
  }
}

async function refresh() {
  lastPoll = Date.now();
  const data = await (await fetch("/api/jobs")).json();
  DECISIONS = data.decisions || [];
  LESSONS_PENDING = data.lessons_pending || 0;
  document.getElementById("lessons-n").innerHTML = LESSONS_PENDING ? ` <span class="pill warn">${LESSONS_PENDING}</span>` : "";
  if (LESSONS_OPEN) viewLessons(true);
  if (AGENTS_OPEN) viewAgents(true);
  TODO_TICKETS = data.todo_tickets || [];
  TASK_URL = data.task_url || "";
  TODO_RULE = data.todo_rule || "";
  showRefreshState(data.refresh || {});
  showDefaultProfile(data.profiles || {allowed: []});
  finishedNotices(RUNNING, data.jobs, DECISIONS).forEach(notify);
  RUNNING = new Set(data.jobs.filter(j => j.running).map(j => j.ticket));
  document.title = (RUNNING.size ? `(${RUNNING.size} running) ` : "") + "software-factory board";
  if (!typing()) render(data.jobs);  // never wipe what is being typed
  // keep an open ticket window current (only changed parts are redrawn)
  if (OUTPUT_OPEN) viewOutput(OUTPUT_OPEN, true);
}

refresh();
setInterval(tick, 1000);
