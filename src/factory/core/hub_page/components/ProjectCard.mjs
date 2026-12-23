import {html, useState, api} from "/ui/lib.mjs";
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
  const [looking, setLooking] = useState(false);
  const remove = async () => {
    const question = "Remove " + p.name + " from the list?";
    let kept = " Its directory " + p.dir + " is not deleted.", check;
    if (p.can_delete) {        // only a project in the default place: its directory may go too
      let r;
      setLooking(true);         // the repositories are looked at: it can take a moment
      try { r = await api("/api/projects/" + encodeURIComponent(p.name) + "/removal"); } catch (e) { r = {reason: e.message}; }
      setLooking(false);
      if (r.can_delete) {
        kept = " Its directory is kept unless you tick the box.";
        check = {label: "Also delete the directory " + r.dir, yes: "Remove and delete",
          detail: "This cannot be undone. Deleted with it:\n" + r.losses.map(l => "• " + l).join("\n")};
      } else kept += " It cannot be deleted now: " + r.reason;
    }
    const answer = await confirmModal(question + kept, {check});
    if (answer === "checked") act(p.name, "remove", {delete_dir: true});
    else if (answer) act(p.name, "remove");
  };
  return html`<div class="card">
    <div class="who"><div class="name">${p.name}</div><div class="dir">${p.dir}</div></div>
    <span class=${"chip " + state}>${stateLabel(p)}</span>
    ${p.waiting ? html`<span class="chip busy" title="decide on this project's board">${p.waiting + (p.waiting === 1 ? " approval waiting" : " approvals waiting")}</span>` : null}
    ${p.board === "running" ? html`<button data-readonly="1" onClick=${() => openUrl(p.url)}>open</button><button onClick=${() => act(p.name, "stop")}>stop</button>`
      : !p.problem ? html`<button class="primary" disabled=${p.board === "busy"} onClick=${() => act(p.name, "start")}>start board</button>` : null}
    ${!p.problem ? html`<button data-readonly="1" onClick=${() => openSettings(p.name)}>settings</button>` : null}
    ${p.board !== "running" ? html`<button title=${p.can_delete ? "unregister; you can also delete the directory" : "unregister; the directory is kept"} disabled=${looking} onClick=${remove}>${looking ? "checking…" : "remove"}</button>` : null}
  </div>`;
}
