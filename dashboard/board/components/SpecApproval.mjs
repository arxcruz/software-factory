// Approve spec / Request changes for a pending spec:approve, drawn by the decision card and the chat window.
// What was typed and whether the box is open live in a store keyed by decision id, so the board's regular
// redraw (which can rebuild the card) does not lose them.
import {html, createStore, useStore, useRef, useEffect} from "/ui/lib.mjs";
import {showError} from "/ui/components/Toasts.mjs";

export const specAsks = createStore({});   // {[decision id]: {asking, note}}

const write = (id, v) => specAsks.set({[id]: v});   // set() merges the patch

export function SpecApproval({id}) {
  const all = useStore(specAsks);
  const {asking, note} = all[id] || {asking: false, note: ""};
  const box = useRef(null);
  useEffect(() => { if (asking && box.current) box.current.focus(); }, [asking]);
  const submit = () => {
    if (!note.trim()) { showError("describe what should change"); return; }
    window.decide(id, "declined", note.trim());
  };
  if (!asking) return html`<div class="spec-approval button-row">
    <button class="primary" onClick=${() => window.decide(id, "approved")}>Approve spec</button>
    <button class="secondary" onClick=${() => write(id, {asking: true, note})}>Request changes</button></div>`;
  return html`<div class="spec-approval button-row">
    <textarea ref=${box} placeholder="what should change?" value=${note} onInput=${ev => write(id, {asking: true, note: ev.target.value})}></textarea>
    <button class="primary" onClick=${submit}>submit feedback</button>
    <button class="secondary" onClick=${() => write(id, {asking: false, note: ""})}>cancel</button></div>`;
}
