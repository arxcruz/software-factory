import {html} from "/ui/lib.mjs";
import {confirmModal} from "/ui/components/Confirm.mjs";

export function stateLabel(p) {
  if (p.problem) return p.problem;
  if (p.board === "running") return "board running on " + p.port;
  if (p.board === "busy") return "port " + p.port + " is in use (another program, or a board started in a terminal)";
  return "board stopped";
}

// one project: its board state, the approvals waiting, and the buttons that fit that state
export function ProjectCard({project: p, act, openSettings, openUrl = url => window.open(url, "_blank")}) {
  const state = p.problem ? "problem" : p.board;
  const remove = async () => {
    if (await confirmModal("Remove " + p.name + " from the list? Its directory " + p.dir + " is not deleted.")) act(p.name, "remove");
  };
  return html`<div class="card">
    <div class="who"><div class="name">${p.name}</div><div class="dir">${p.dir}</div></div>
    <span class=${"chip " + state}>${stateLabel(p)}</span>
    ${p.waiting ? html`<span class="chip busy" title="decide on this project's board">${p.waiting + (p.waiting === 1 ? " approval waiting" : " approvals waiting")}</span>` : null}
    ${p.board === "running" ? html`<button onClick=${() => openUrl(p.url)}>open</button><button onClick=${() => act(p.name, "stop")}>stop</button>`
      : !p.problem ? html`<button class="primary" disabled=${p.board === "busy"} onClick=${() => act(p.name, "start")}>start board</button>` : null}
    ${!p.problem ? html`<button onClick=${() => openSettings(p.name)}>settings</button>` : null}
    ${p.board !== "running" ? html`<button title="unregister; the directory is kept" onClick=${remove}>remove</button>` : null}
  </div>`;
}
