import {html, useState, api, problemText} from "/ui/lib.mjs";
import {Check, Choice, Text} from "/ui/components/Field.mjs";
import {CHECKS_HELP} from "/hub/settings.mjs";

const blankRepo = () => ({name: "", origin: "", checks: "", fork: false, upstream: ""});
const blank = () => ({name: "", owner: "", dir: "", tracker: "local", ci: "none", agent: "", model: "", trepo: "", tproject: "",
  zapi: "", ztenant: "", unattended: false, repos: [blankRepo()]});

// the answers the server's create call takes, from what the form holds
export function answersOf(f) {
  const tracker = {type: f.tracker};
  if (f.tracker === "jira") tracker.project = f.tproject;
  if (f.tracker === "github" || f.tracker === "gitlab") tracker.repo = f.trepo;
  const ci = {type: f.ci};
  if (f.ci === "zuul") { ci.api = f.zapi; ci.tenant = f.ztenant; }
  return {name: f.name, owner: f.owner, dir: f.dir, tracker, ci, unattended: f.unattended, agent: f.agent, model: f.model,
    repos: f.repos.map(r => ({name: r.name, origin: r.origin, checks: r.checks, fork: r.fork, upstream: r.upstream}))};
}

export function NewProject({agents, onCreated, onCancel}) {
  const [f, setF] = useState(blank);
  const [err, setErr] = useState("");
  const [busy, setBusy] = useState(false);
  const set = key => value => setF(prev => ({...prev, [key]: value}));
  const setRepo = (i, key) => value => setF(prev => ({...prev, repos: prev.repos.map((r, n) => n === i
    ? {...r, [key]: value, ...(key === "fork" && !value ? {upstream: ""} : {})} : r)}));
  const submit = async ev => {
    ev.preventDefault();
    setErr(""); setBusy(true);
    try {
      await api("/api/projects", answersOf(f));
      onCreated();
    } catch (e) { setErr(problemText(e, "\n  - ")); }
    finally { setBusy(false); }
  };
  const forge = f.tracker === "github" || f.tracker === "gitlab";
  return html`<form id="form" autocomplete="off" onSubmit=${submit}>
    <div class="row">
      <div><label for="f-name">Name</label><input id="f-name" required placeholder="my-project" pattern="[A-Za-z0-9][A-Za-z0-9_-]*" value=${f.name} onInput=${ev => set("name")(ev.target.value)} /></div>
      <div><label for="f-owner">Your username on the tracker/forge</label><${Text} id="f-owner" value=${f.owner} onChange=${set("owner")} /></div>
    </div>
    <label for="f-dir">Directory <span class="note">(empty = the default place; must be new or empty, inside your home)</span></label>
    <${Text} id="f-dir" placeholder="/Users/you/projects/my-project" value=${f.dir} onChange=${set("dir")} />
    <div class="row">
      <div><label for="f-tracker">Tasks come from</label><${Choice} id="f-tracker" options=${["local", "github", "gitlab", "jira"]} value=${f.tracker} onChange=${set("tracker")} /></div>
      <div><label for="f-ci">CI</label><${Choice} id="f-ci" options=${["none", "github-actions", "gitlab-ci", "zuul"]} value=${f.ci} onChange=${set("ci")} /></div>
    </div>
    <div class="row">
      <div><label for="f-agent">Agent that does the work</label>
        <select id="f-agent" value=${f.agent} onChange=${ev => set("agent")(ev.target.value)}>
          <option value="">choose later</option>
          ${agents.agents.map(a => html`<option value=${a.name} selected=${a.name === f.agent}>${a.name + (a.usable ? "" : " (cannot be restricted yet: not usable)")}</option>`)}
        </select></div>
      <div><label for="f-model">Model <span class="note">(opencode: provider/model; others: optional)</span></label><${Text} id="f-model" placeholder="the agent's default" value=${f.model} onChange=${set("model")} /></div>
    </div>
    <p class="note" id="f-agent-note">An agent is needed before any task can start. This makes a profile named after the agent (using its login on this machine), or reuses the one that exists.</p>
    ${forge ? html`<div id="t-repo"><label for="f-trepo">Repository with the issues (owner/name)</label><${Text} id="f-trepo" value=${f.trepo} onChange=${set("trepo")} /></div>` : null}
    ${f.tracker === "jira" ? html`<div id="t-jira"><label for="f-tproject">Jira project key</label><${Text} id="f-tproject" value=${f.tproject} onChange=${set("tproject")} /></div>` : null}
    ${f.ci === "zuul" ? html`<div id="c-zuul" class="row"><div><label for="f-zapi">Zuul API URL</label><${Text} id="f-zapi" value=${f.zapi} onChange=${set("zapi")} /></div><div><label for="f-ztenant">Zuul tenant</label><${Text} id="f-ztenant" value=${f.ztenant} onChange=${set("ztenant")} /></div></div>` : null}
    <label>Repositories <span class="note">(the code the project works on)</span></label>
    <div id="repos">${f.repos.map((r, i) => html`<div class="repo">
      <${Text} placeholder="name" class="r-name" value=${r.name} onChange=${setRepo(i, "name")} />
      <${Text} placeholder="clone URL (git@github.com:you/app.git)" class="r-origin" value=${r.origin} onChange=${setRepo(i, "origin")} />
      <${Text} placeholder="check commands, comma separated" class="r-checks" value=${r.checks} onChange=${setRepo(i, "checks")} />
      <div class="r-forklabel"><${Check} class="r-fork" checked=${r.fork} onChange=${setRepo(i, "fork")}>fork of another repository<//></div>
      ${r.fork ? html`<${Text} placeholder="upstream URL: the original repository, where pull requests go" class="r-upstream" value=${r.upstream} onChange=${setRepo(i, "upstream")} />` : null}
    </div>`)}</div>
    <p class="note" id="f-checks-note">${CHECKS_HELP}</p>
    <button type="button" id="add-repo" onClick=${() => setF(prev => ({...prev, repos: [...prev.repos, blankRepo()]}))}>add a repository</button>
    <div><${Check} id="f-unattended" checked=${f.unattended} onChange=${set("unattended")}>Work on waiting tasks by itself (unattended work)<//></div>
    <p class="note">Off by default: nothing starts unless you start it from the board. You can change it later in the project's settings.</p>
    <p class="note">Everything that leaves your machine stays on "ask": you approve it on the project's board.</p>
    <div class="err" id="form-err">${err}</div>
    <p><button class="primary" type="submit" id="create" disabled=${busy}>create project</button> <button type="button" data-readonly="1" class="secondary" id="cancel" onClick=${onCancel}>cancel</button></p>
  </form>`;
}
