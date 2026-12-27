import {html, useEffect, useRef, useState, api, problemText} from "/ui/lib.mjs";
import {confirmModal} from "/ui/components/Confirm.mjs";
import {Check, Choice, Field, Pills, Text} from "/ui/components/Field.mjs";
import {CHECKS_HELP, CHECKS_SAVE_HELP, POLICY_CHOICES, POLICY_HELP, SANDBOXES, sandboxNote, reviewerChoices, allowedChoices, applies, modelChanges, unmadeProfile, blankRepoRow, changesFor, initialValues, prefixQuestions, packOf, packSummary, packQuestion, PACK_HELP, PACK_KEPT} from "/hub/settings.mjs";

const TABS = ["Tasks", "CI", "Unattended work", "Approvals", "Agent accounts", "Repositories", "Sandbox", "Trust", "Lessons"];

// text size and window size, remembered in the browser, like the board's windows
const KEY = "factory.settings";
export const savedPrefs = () => { try { return JSON.parse(localStorage.getItem(KEY)) || {}; } catch (e) { return {}; } };
const remember = patch => { try { localStorage.setItem(KEY, JSON.stringify({...savedPrefs(), ...patch})); } catch (e) { /* private mode: not remembered */ } };
export const clampZoom = z => Math.min(3, Math.max(0.6, Math.round(z * 10) / 10));

export function Settings({name, agents, setAgents, onClose, onSaved}) {
  const [data, setData] = useState(null);
  const [values, setValues] = useState({});
  const [tab, setTab] = useState(0);
  const [err, setErr] = useState("");
  const [made, setMade] = useState({agent: "claude", name: "", model: "", msg: "", bad: false});
  const [deleted, setDeleted] = useState({msg: "", bad: false});
  const [models, setModels] = useState({});     // a profile's model as typed here, by profile name
  const [size, setSize] = useState(() => { const p = savedPrefs(); return {zoom: p.zoom || 1, w: p.w || 0, h: p.h || 0}; });
  const card = useRef(null), pressed = useRef(false);
  const setZoom = step => setSize(prev => { const zoom = clampZoom(prev.zoom + step); remember({zoom}); return {...prev, zoom}; });
  const toggleWide = () => {
    const wide = card.current.offsetWidth < innerWidth * 0.9;
    const next = {w: wide ? Math.floor(innerWidth * 0.96) : 0, h: wide ? Math.floor(innerHeight * 0.9) : 0};
    remember(next); setSize(prev => ({...prev, ...next}));
  };
  useEffect(() => {
    let live = true;
    (async () => {
      try {
        const loaded = (await api("/api/projects/" + encodeURIComponent(name) + "/settings")).settings;
        try { setAgents(await api("/api/agents")); } catch (e) { /* the tab then only shows the current value */ }
        if (live) { setData(loaded); setValues(initialValues(loaded)); }
      } catch (e) { if (live) onClose(e.message); }
    })();
    return () => { live = false; };
  }, [name]);
  useEffect(() => {
    const onKey = ev => {
      if (ev.key === "Escape" && !ev.defaultPrevented) onClose();
      else if ((ev.ctrlKey || ev.metaKey) && (ev.key === "=" || ev.key === "+")) { ev.preventDefault(); setZoom(0.1); }
      else if ((ev.ctrlKey || ev.metaKey) && ev.key === "-") { ev.preventDefault(); setZoom(-0.1); }
    };
    document.addEventListener("keydown", onKey);
    return () => document.removeEventListener("keydown", onKey);
  }, []);
  if (!data) return null;
  const set = key => value => setValues(prev => ({...prev, [key]: value}));
  const show = applies(values);
  const shown = key => show[key] !== false;   // a field with no rule always applies
  const save = async ev => {
    ev.preventDefault();
    try {
      if (unmadeProfile(made) && !await confirmModal("\"Make a profile\" is filled in, but that profile was never made.\n\n"
        + "Save without it? To make it, use the \"make profile\" button first.", {yes: "Save without it", no: "Go back"})) return;
      for (const [profile, model] of modelChanges(agents.details, models))
        setAgents(await api("/api/profiles/" + encodeURIComponent(profile) + "/model", {model}));
      const changes = changesFor(data, values);
      const ask = prefixQuestions(data, changes);
      if (ask) {
        if (!await confirmModal(...ask.change)) return;
        changes.relabel = await confirmModal(...ask.rename);
      }
      const url = "/api/projects/" + encodeURIComponent(name) + "/settings";
      let answer;
      try { answer = await api(url, changes); }
      catch (e) {
        if (e.ask !== "create_pack") throw e;      // nothing was written: ask, then send the same changes again
        if (!await confirmModal(...packQuestion(e.path))) return;
        answer = await api(url, {...changes, create_pack: true});
      }
      const done = answer.relabeled;
      if (done && done.errors && done.errors.length) throw Object.assign(new Error("Some labels could not be renamed:"), {problems: done.errors});
      const madePack = (answer.notes || []).filter(n => String(n).startsWith("created the pack"));
      const parts = [done ? `Renamed ${done.labels} label(s) on ${done.tasks} task(s).` : "", ...madePack];
      onSaved(parts.filter(Boolean).join("\n"));
    } catch (e) { setErr(problemText(e)); }
  };
  const makeProfile = async () => {
    try {
      const r = await api("/api/profiles", {agent: made.agent, name: made.name, model: made.model});
      setAgents(r);
      const current = (values["profiles.default"] || "").trim();
      if (!current) set("profiles.default")(r.made);
      const msg = current ? "made " + r.made + "; the project still uses " + current + ". Tick it above, or choose it for a step, to use it."
        : "made " + r.made + " and chose it; save to keep the choice";
      setMade({agent: made.agent, name: "", model: "", msg, bad: false});
    } catch (e) { setMade(m => ({...m, msg: problemText(e), bad: true})); }
  };
  const deleteProfile = async n => {
    if (!await confirmModal(`Delete profile ${n}?\n\nOnly its file in the profiles folder goes; the agent's own login and settings stay. A profile a project uses cannot be deleted.`, {yes: "Delete it", no: "Keep it"})) return;
    try {
      setAgents(await api("/api/profiles/" + encodeURIComponent(n) + "/delete", {}));
      setModels(m => { const rest = {...m}; delete rest[n]; return rest; });
      setDeleted({msg: "deleted " + n, bad: false});
    } catch (e) { setDeleted({msg: problemText(e), bad: true}); }
  };
  const known = agents.profiles.slice();
  const chosen = values["profiles.default"];
  if (chosen && !known.includes(chosen)) known.push(chosen);
  const allowedRows = allowedChoices(values, agents.profiles);
  const prefixLabel = values["prefixes.label"];
  const rows = values.repos || [];
  const setRow = (i, patch) => setValues(prev => ({...prev, repos: prev.repos.map((r, n) => n === i ? {...r, ...patch, ...(patch.fork === false ? {upstream: ""} : {})} : r)}));
  const addRow = () => setValues(prev => ({...prev, repos: [...prev.repos, blankRepoRow()]}));
  const removeRow = async i => {
    const r = rows[i];
    if (r.old && !await confirmModal(`Take "${r.name}" out of this project?\n\nIts clone and any job's worktrees stay on disk; the project just stops using it. A repository a job in progress uses cannot be removed.`, {yes: "Remove it", no: "Keep it"})) return;
    setValues(prev => ({...prev, repos: prev.repos.filter((_, n) => n !== i)}));
  };
  const note = sandboxNote(values, data.agent, data.sandboxes);
  const text = (key, props) => html`<${Text} ...${props} value=${values[key]} onChange=${set(key)} />`;
  const panels = [
    html`<${Field} label="Tasks come from"><${Choice} options=${["local", "github", "gitlab", "jira"]} value=${values["tracker.type"]} onChange=${set("tracker.type")} /><//>
      <${Field} label="Repository with the issues" hidden=${!shown("tracker.repo")}>${text("tracker.repo", {placeholder: "owner/name"})}<//>
      <${Field} label="Jira project key" hidden=${!shown("tracker.project")}>${text("tracker.project", {placeholder: "KEY"})}<//>
      <${Field} label="Label prefix" help=${"the factory labels tasks " + (prefixLabel || "<prefix>") + ":todo, :in-progress, :done ... Changing it asks what to do with labels already on tasks"}>${text("prefixes.label", {placeholder: "factory"})}<//>
      <${Field} label="Branch prefix" help="branches the factory makes start with this">${text("prefixes.branch", {placeholder: "factory/"})}<//>
      <${Field} label="Waiting tasks: those assigned to me" hidden=${!shown("tracker.todo.assigned")}><${Check} checked=${values["tracker.todo.assigned"]} onChange=${set("tracker.todo.assigned")} /><//>
      <${Field} label="Waiting tasks: or carrying one of these labels" help="comma separated" hidden=${!shown("tracker.todo.labels")}>${text("tracker.todo.labels", {placeholder: "default: " + (prefixLabel ? prefixLabel + ":" : "") + "todo"})}<//>
      <${Field} label="Show a Backlog column" help="the newest open tasks that are not waiting for you and have no job yet" hidden=${!shown("tracker.backlog.enabled")}><${Check} checked=${values["tracker.backlog.enabled"]} onChange=${set("tracker.backlog.enabled")} /><//>
      <${Field} label="Backlog: only tasks with one of these labels" help="comma separated; empty shows every open task" hidden=${!shown("tracker.backlog.labels")}>${text("tracker.backlog.labels", {placeholder: "every open task", disabled: !values["tracker.backlog.enabled"]})}<//>
      <${Field} label="Backlog: show at most" help="the newest tasks, 1 to 100" hidden=${!shown("tracker.backlog.limit")}>${text("tracker.backlog.limit", {type: "number", min: "1", max: "100", disabled: !values["tracker.backlog.enabled"]})}<//>
      <${Field} label="Jira: waiting tasks by your own query" help="your own JQL; replaces the two rules above" hidden=${!shown("tracker.todo.query")}>${text("tracker.todo.query", {placeholder: "project = KEY AND ..."})}<//>`,
    html`<${Field} label="CI"><${Choice} options=${["none", "github-actions", "gitlab-ci", "zuul"]} value=${values["ci.type"]} onChange=${set("ci.type")} /><//>
      <${Field} label="Zuul API URL" hidden=${!shown("ci.api")}>${text("ci.api")}<//>
      <${Field} label="Zuul tenant" hidden=${!shown("ci.tenant")}>${text("ci.tenant")}<//>`,
    html`<${Field} label="Work on waiting tasks by itself"><${Check} checked=${values["scheduler.enabled"]} onChange=${set("scheduler.enabled")} /><//>
      <${Field} label="Look every (minutes)" hidden=${!shown("scheduler.interval_minutes")}>${text("scheduler.interval_minutes", {type: "number", min: "1"})}<//>`,
    html`${Object.keys(data.policy).map(k => html`<${Field} label=${k.replace(/_/g, " ")} help=${POLICY_HELP[k] || ""} hidden=${(k === "spec_review_rounds" && values["policy.spec_review"] !== "auto") || (k === "fix_rounds" && values["policy.auto_fix"] !== "auto")}>
      <${Pills} options=${POLICY_CHOICES[k] || ["auto", "ask", "never"]} value=${values["policy." + k]} onChange=${set("policy." + k)} /><//>`)}`,
    html`<${Field} label="Profile this project uses" help=${known.length ? "the profiles found on this machine" : "none on this machine yet: make one below"}>
        <${Choice} options=${["", ...known]} value=${values["profiles.default"]} onChange=${set("profiles.default")} /><//>
      <${Field} label="Profiles on this machine"
          help=${"Profiles belong to this machine: a changed model applies to every project that uses the profile. Empty model: the agent's default."
            + (agents.profiles.some(n => ((agents.details || {})[n] || {}).agent === "opencode") ? " For opencode the model is provider/model." : "")}>
        <table id="s-profiles"><tbody>${agents.profiles.map(n => {
          const d = (agents.details || {})[n] || {};
          return html`<tr data-profile=${n}><td>${n}</td><td>${d.agent || ""}</td>
            <td><${Text} id=${"s-model-" + n} placeholder="the agent's default" value=${n in models ? models[n] : d.model || ""} onChange=${v => setModels(m => ({...m, [n]: v}))} /></td>
            <td><button type="button" data-delete=${n} onClick=${() => deleteProfile(n)}>delete</button></td></tr>`;
        })}</tbody></table>
        <div class=${deleted.bad ? "err" : "note"} id="s-profile-msg">${deleted.msg}</div><//>
      <${Field} label="Other profiles that may be used" help=${(allowedRows.length ? "tick the ones a step may use. The one above is always allowed. A name marked missing is no longer on this machine; untick it to drop it" : "none on this machine yet: make one below")}>
        <div id="s-allowed-profiles">${allowedRows.map(r => html`<${Check} data-name=${r.name} checked=${r.checked} disabled=${r.locked}
          onChange=${on => setValues(prev => { const rest = (prev["profiles.allowed"] || []).filter(n => n !== r.name); return {...prev, "profiles.allowed": on ? [...rest, r.name] : rest}; })}>${r.name + (r.missing ? " (missing)" : "")}<//>`)}</div><//>
      <${Field} label="Profile of the spec writer" help="used only to write the spec, which the build and the reviews rest on, so a stronger model is worth it here. The build, fixes and chat keep the job's profile. Empty: the job's own profile">
        <${Choice} id="s-spec-profile" ...${reviewerChoices(values, "profiles.spec")} value=${values["profiles.spec"]} onChange=${set("profiles.spec")} /><//>
      <${Field} label="Profile of the spec reviewer" help="used only when the reviewer reads specs (Approvals). A stronger model is worth it here: it costs more per review but finds more of what is wrong with a spec. Empty: the job's own profile">
        <${Choice} id="s-spec-review-profile" ...${reviewerChoices(values)} value=${values["profiles.spec_review"]} onChange=${set("profiles.spec_review")} /><//>
      <${Field} label="Profile of the AI review" help="used when the reviewer reads built changes and fixes before they go to you. A stronger model than the builder's is worth it here. Empty: the job's own profile">
        <${Choice} id="s-review-profile" ...${reviewerChoices(values, "profiles.review")} value=${values["profiles.review"]} onChange=${set("profiles.review")} /><//>
      <h3 style="margin:14px 0 0;font-size:14px">Make a profile</h3>
      <${Field} label="Agent"><${Choice} options=${agents.agents.map(a => a.name)} value=${made.agent} onChange=${v => setMade(m => ({...m, agent: v}))} /><//>
      <${Field} label="Profile name"><${Text} placeholder="same as the agent" value=${made.name} onChange=${v => setMade(m => ({...m, name: v}))} /><//>
      <${Field} label="Model" help="opencode needs provider/model; agy cannot be used yet"><${Text} placeholder="the agent's default" value=${made.model} onChange=${v => setMade(m => ({...m, model: v}))} /><//>
      <button type="button" onClick=${makeProfile}>make profile</button><div class=${made.bad ? "err" : "note"} id="s-made-msg">${made.msg}</div>`,
    html`<div id="s-repos">${rows.map((r, i) => html`<div class="repo" data-repo=${r.name}>
        <${Text} placeholder="name" class="r-name" disabled=${r.old} value=${r.name} onChange=${v => setRow(i, {name: v})} />
        <${Text} placeholder="clone URL (git@github.com:you/app.git)" class="r-origin" value=${r.origin} onChange=${v => setRow(i, {origin: v})} />
        <${Text} placeholder="default branch (main)" class="r-branch" value=${r.default_branch || ""} onChange=${v => setRow(i, {default_branch: v})} />
        <${Text} placeholder="check commands, comma separated" class="r-checks" value=${r.checks} onChange=${v => setRow(i, {checks: v})} />
        <${Text} placeholder="flags: context-only, never-merge" class="r-flags" value=${r.flags} onChange=${v => setRow(i, {flags: v})} />
        <div class="r-forklabel"><${Check} class="r-fork" checked=${r.fork} onChange=${v => setRow(i, {fork: v})}>fork of another repository<//></div>
        ${r.fork ? html`<${Text} placeholder="upstream URL: the original repository, where pull requests go" class="r-upstream" value=${r.upstream} onChange=${v => setRow(i, {upstream: v})} />` : null}
        <button type="button" class="r-remove" onClick=${() => removeRow(i)}>remove</button>
      </div>`)}</div>
      <p class="note" id="s-checks-note">${CHECKS_HELP} ${CHECKS_SAVE_HELP}</p>
      <button type="button" id="s-add-repo" onClick=${addRow}>add a repository</button>`,
    html`<${Field} label="Run the repositories' checks in"><${Choice} id="s-sandbox" options=${SANDBOXES} value=${values["sandbox.kind"]} onChange=${set("sandbox.kind")} /><//>
      <${Field} label="More Arapuca flags" help="for what the checks need beyond the worktree, e.g. -v /private/tmp (Swift), -v /path/to/.venv:ro, --allow-network-listeners (tests that start a server)" hidden=${!shown("sandbox.flags")}>${text("sandbox.flags", {id: "s-sandbox-flags", placeholder: "none"})}<//>
      <${Field} label="Command" help="put in front of each check, which runs in the job's worktree" hidden=${!shown("sandbox.command")}>${text("sandbox.command", {id: "s-sandbox-command", placeholder: "box run --"})}<//>
      <div class=${note.bad ? "err" : "note"} id="s-sandbox-note">${note.text}</div>
      <${Field} label="Refuse to run the checks without a sandbox"><${Check} id="s-sandbox-required" checked=${values["sandbox.required"]} onChange=${set("sandbox.required")} /><//>`,
    html`<${Field} label="Trusted logins" help="comma separated: people whose comments and issues reach the agents besides the owner">${text("trust.users", {id: "s-trust-users", placeholder: "none"})}<//>
      <${Field} label="Trust anyone who can write to the repository"><${Check} id="s-trust-permission" checked=${values["trust.by_permission"]} onChange=${set("trust.by_permission")} /><//>`,
    packOf(data).editable === false
      ? html`<${Field} label="Pack" help=${PACK_KEPT}><${Text} id="s-pack" disabled=${true} value=${packSummary(data)} onChange=${() => {}} /><//>`
      : html`<${Field} label="Pack" help=${PACK_HELP}>${text("pack.path", {id: "s-pack", placeholder: "none: lessons cannot be approved"})}<//>`];
  const helps = {2: "Off: nothing starts unless you start it from the board. On: the factory looks for waiting tasks on its own and works on them, within the approvals below.",
    3: "What the factory may do without asking. ask = it waits for you on the board; auto = it just does it; never = it does not. Merging is always never.",
    5: "The code the project works on. A new repository is cloned when you save (a wrong address stops the save). Changing own repository / fork or the upstream updates the existing clone's remotes. Removing one keeps its clone and worktrees on disk. The name of an existing repository cannot be changed: remove it and add it again.",
    6: "Each repository's checks run code an agent may have written. A sandbox keeps that code to the job's worktree, away from your logins, keys and other files. Arapuca works on macOS and Linux and is installed by you; sandbox-exec is macOS's own. Chosen per project.",
    7: "Text from anyone else (comments, issues, merge requests) is held back from the agents until you let it through on the board. The owner is always trusted. Reviewers on a merge request from a fork cannot be looked up by permission: list them here.",
    8: "Lessons the curator proposes are approved on the board and stored in a local pack. Make one with `factory init pack <folder>`, or let saving make it in a missing or empty folder.",
    4: "An agent profile says which agent works on the project's tasks (claude, opencode, codex or agy) and with which model. One is needed before any task can start. Profiles belong to this machine: every project can use them."};
  // a drag that starts inside the window (the resize corner, a text selection) and ends outside it is not a backdrop click
  const style = {"--mz": size.zoom};
  if (size.w) style["--modal-w"] = Math.min(size.w, innerWidth * 0.99) + "px";
  if (size.h) style["--modal-h"] = Math.min(size.h, innerHeight * 0.96) + "px";
  return html`<div id="overlay" class="overlay" onMouseDown=${ev => { pressed.current = ev.target === ev.currentTarget; }}
      onClick=${ev => { if (ev.target === ev.currentTarget && pressed.current) onClose(); }}>
    <form id="settings" class="sized" autocomplete="off" onSubmit=${save} ref=${card} style=${style}
        onMouseUp=${ev => { if (ev.target === ev.currentTarget) { const w = ev.currentTarget.offsetWidth, h = ev.currentTarget.offsetHeight; remember({w, h}); setSize(prev => ({...prev, w, h})); } }}>
      <div class="s-head" data-readonly="1">
        <h2 id="s-title">Settings of ${name}</h2>
        <span class="s-tools">
          <button type="button" title="smaller text" aria-label="smaller text" onClick=${() => setZoom(-0.1)}>A−</button>
          <span class="zl" id="s-zl">${Math.round(size.zoom * 100)}%</span>
          <button type="button" title="larger text" aria-label="larger text" onClick=${() => setZoom(0.1)}>A+</button>
          <button type="button" title="toggle wide / default width" aria-label="toggle wide" onClick=${toggleWide}>↔</button>
        </span>
      </div>
      <div class="note">Only these sections are changed; everything else in config.yaml, comments included, stays as it is. A backup is kept.</div>
      <div class="tabs" id="s-tabs" role="tablist" data-readonly="1">${TABS.map((t, i) => html`<button type="button" role="tab" class=${i === tab ? "on" : ""} onClick=${() => setTab(i)}>${t}</button>`)}</div>
      <div id="s-fields">${panels.map((panel, i) => html`<div class="panel" role="tabpanel" hidden=${i !== tab}>
        ${helps[i] ? html`<div class="note">${helps[i]}</div>` : null}<div class="gbody">${panel}</div></div>`)}</div>
      <div class="err" id="s-err">${err}</div>
      <p><button type="submit" class="primary">save</button> <button type="button" data-readonly="1" class="secondary" id="s-cancel" onClick=${() => onClose()}>cancel</button></p>
    </form></div>`;
}
