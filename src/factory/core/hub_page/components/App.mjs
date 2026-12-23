import {html, useEffect, useState, api} from "/ui/lib.mjs";
import {ConfirmHost} from "/ui/components/Confirm.mjs";
import {Lock} from "/ui/components/Lock.mjs";
import {Toasts, flash} from "/ui/components/Toasts.mjs";
import {ProjectCard} from "/hub/components/ProjectCard.mjs";
import {NewProject} from "/hub/components/NewProject.mjs";
import {Settings} from "/hub/components/Settings.mjs";

export function App() {
  const [projects, setProjects] = useState(null);
  const [agents, setAgents] = useState({agents: [], profiles: []});
  const [notice, setNotice] = useState("");
  const [formOpen, setFormOpen] = useState(false);
  const [settingsFor, setSettingsFor] = useState(null);
  const load = async () => {
    try { setProjects((await api("/api/projects")).projects); } catch (e) { setNotice(e.message); }
  };
  useEffect(() => {
    load();
    (async () => { try { setAgents(await api("/api/agents")); } catch (e) { setNotice(e.message); } })();
    const timer = setInterval(load, 5000);
    return () => clearInterval(timer);
  }, []);
  const act = async (name, what, body = {}) => {
    try {
      setNotice("");
      const done = await api("/api/projects/" + encodeURIComponent(name) + "/" + what, body);
      if (what === "remove") flash(done.output || name + " removed");      // was the directory deleted or kept
    } catch (e) { setNotice(e.message); }
    load();
  };
  return html`<${Lock} />
    <header><h1>software-factory</h1><button class="primary" id="new" onClick=${() => setFormOpen(true)}>new project</button></header>
    <main>
      ${formOpen ? html`<${NewProject} agents=${agents} onCancel=${() => setFormOpen(false)} onCreated=${() => { setFormOpen(false); load(); }} />` : null}
      ${settingsFor ? html`<${Settings} name=${settingsFor} agents=${agents} setAgents=${setAgents}
        onClose=${message => { setSettingsFor(null); if (message) setNotice(message); }}
        onSaved=${message => { setSettingsFor(null); setNotice(message); load(); }} />` : null}
      <div class="err" id="notice" hidden=${!notice}>${notice}</div>
      <div id="list">
        ${projects && !projects.length ? html`<div class="empty">No projects yet. Make one with "new project".</div>` : null}
        ${(projects || []).map(p => html`<${ProjectCard} key=${p.name} project=${p} act=${act} openSettings=${name => { setNotice(""); setSettingsFor(name); }} />`)}
      </div>
    </main>
    <${ConfirmHost} /><${Toasts} />`;
}
