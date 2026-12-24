// The window the card's views open in: the frame (title, text size, width, close) as one component.
// What goes inside is a view component (VIEWS), chosen by name: app.mjs opens them with `show({open: true, view})`.
import {html, useEffect, useRef, createStore, useStore} from "/ui/lib.mjs";
import {Decisions} from "/board/components/Decisions.mjs";
import {Spec} from "/board/components/Spec.mjs";
import {Output} from "/board/components/Output.mjs";
import {Rca} from "/board/components/Rca.mjs";
import {Lessons} from "/board/components/Lessons.mjs";
import {Agents} from "/board/components/Agents.mjs";
import {Questions} from "/board/components/Questions.mjs";
import {NewIssue} from "/board/components/NewIssue.mjs";
import {Held} from "/board/components/Held.mjs";

// the windows, by the name the board asks for
export const VIEWS = {decisions: Decisions, spec: Spec, output: Output, rca: Rca, lessons: Lessons, agents: Agents, questions: Questions, newIssue: NewIssue, held: Held};

const KEY = "factory.modal";

// text size and window size, remembered in the browser
export const savedPrefs = () => { try { return JSON.parse(localStorage.getItem(KEY)) || {}; } catch (e) { return {}; } };
const remember = patch => { try { localStorage.setItem(KEY, JSON.stringify({...savedPrefs(), ...patch})); } catch (e) { /* private mode: not remembered */ } };

export const modal = createStore({open: false, view: null, ticket: "", suffix: "", url: "", zoom: 1, w: 0, h: 0});

// what the board asks for: opening re-reads the remembered size, so another tab's choice is not lost.
// `full: true` opens it over the whole window this time, without changing the size remembered for the others.
export const fullSize = () => ({w: Math.floor(innerWidth * 0.98), h: Math.floor(innerHeight * 0.96)});
export const show = patch => {
  const {full, ...rest} = patch;
  modal.set(rest.open ? {w: 0, h: 0, ...savedPrefs(), ...(full ? fullSize() : {}), ...rest} : rest);
};

export const clampZoom = z => Math.min(3, Math.max(0.6, Math.round(z * 10) / 10));

// the title: the project windows are plain text; a task's links to it in the tracker (when there is a link)
export function Title({ticket, suffix, url}) {
  if (ticket === ".project") return html`${suffix || "project chat"}`;
  return html`${url ? html`<a href=${url} target="_blank" rel="noopener" title="open in the tracker">${ticket}</a>` : ticket}${suffix || ""}`;
}

export function Modal({onClose}) {
  const m = useStore(modal);
  const card = useRef(null), pressed = useRef(false);
  const zoom = m.zoom || 1, View = VIEWS[m.view];
  const setZoom = step => { const z = clampZoom((modal.get().zoom || 1) + step); remember({zoom: z}); modal.set({zoom: z}); };
  const toggleWide = () => {
    const wide = card.current.offsetWidth < innerWidth * 0.9;
    const size = {w: wide ? Math.floor(innerWidth * 0.96) : 0, h: wide ? Math.floor(innerHeight * 0.92) : 0};
    card.current.style.removeProperty("--modal-w"); card.current.style.removeProperty("--modal-h");
    remember(size); modal.set(size);
  };
  useEffect(() => {
    const onKey = e => {
      if (e.key === "Escape" && modal.get().open) onClose();
      else if (modal.get().open && (e.ctrlKey || e.metaKey) && (e.key === "=" || e.key === "+")) { e.preventDefault(); setZoom(0.1); }
      else if (modal.get().open && (e.ctrlKey || e.metaKey) && e.key === "-") { e.preventDefault(); setZoom(-0.1); }
    };
    document.addEventListener("keydown", onKey);
    return () => document.removeEventListener("keydown", onKey);
  }, []);
  // a drag that starts inside the card (resize handle, text selection) and ends outside it is not a backdrop click
  const style = {"--mz": zoom};
  if (m.w) style["--modal-w"] = Math.min(m.w, innerWidth * 0.99) + "px";
  if (m.h) style["--modal-h"] = Math.min(m.h, innerHeight * 0.96) + "px";
  return html`<div id="modal" hidden=${!m.open}
      onMouseDown=${e => { pressed.current = e.target === e.currentTarget; }}
      onClick=${e => { if (e.target === e.currentTarget && pressed.current) onClose(); }}>
    <div class="modal-card" role="dialog" aria-modal="true" ref=${card} style=${style}
        onMouseUp=${e => { if (e.target === e.currentTarget) remember({w: e.currentTarget.offsetWidth, h: e.currentTarget.offsetHeight}); }}>
      <div class="modal-head" data-readonly="1">
        <span class="t" id="modal-title"><${Title} ticket=${m.ticket} suffix=${m.suffix} url=${m.url} /></span>
        <span class="modal-tools">
          <button title="smaller text" aria-label="smaller text" onClick=${() => setZoom(-0.1)}>A−</button>
          <span class="zl" id="modal-zl">${Math.round(zoom * 100)}%</span>
          <button title="larger text" aria-label="larger text" onClick=${() => setZoom(0.1)}>A+</button>
          <button title="toggle wide / default width" onClick=${toggleWide}>↔</button>
        </span>
        <button class="modal-close" onClick=${onClose}>close</button>
      </div>
      ${View ? html`<div id="modal-view"><${View} key=${m.ticket} /></div>` : null}
    </div>
  </div>`;
}
