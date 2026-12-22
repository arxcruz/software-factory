// The job's spec as a document, with Approve spec / Request changes while an approval waits for it.
import {html, useState, useEffect, useRef, createStore, useStore} from "/ui/lib.mjs";
import {showError} from "/ui/components/Toasts.mjs";
import {Html} from "/board/components/Html.mjs";
import {md} from "/board/markdown.mjs";

// `pending` is the id of the spec:approve decision to offer, or 0 for none
export const specView = createStore({ticket: "", text: "", pending: 0, review: "", reviewing: false});

export function Spec() {
  const {text, pending, review, reviewing} = useStore(specView);
  const [asking, setAsking] = useState(false), [note, setNote] = useState("");
  const box = useRef(null);
  useEffect(() => { if (asking && box.current) box.current.focus(); }, [asking]);
  const approve = async () => {
    await window.decide(pending, "approved");
    window.closeModal();
  };
  const submit = async () => {
    if (!note.trim()) { showError("describe what should change"); return; }
    await window.decide(pending, "declined", note.trim());   // the feedback rides on the declined decision
    window.closeModal();
  };
  const cancel = () => { setAsking(false); setNote(""); };
  // the spec scrolls (.spec-body); the decision sits in a bar across the bottom (.spec-actions), like the new-issue window
  return html`<div class="spec-win">
    <div class="spec-body">
      ${reviewing ? html`<div class="dline" style="color:var(--warn)"><i>the spec reviewer is reading this spec: you can approve it or ask for changes once it has answered</i></div>` : null}
      ${review ? html`<div class="dline review" style="color:var(--warn);white-space:pre-line"><b>spec reviewer:</b> ${review}</div>` : null}
      <${Html} class="mdspec" html=${md(text)} />
    </div>
    ${pending ? html`<div class="spec-actions button-row">${asking ? html`
      <textarea ref=${box} placeholder="what should change?" value=${note} onInput=${ev => setNote(ev.target.value)}></textarea>
      <button class="primary" onClick=${submit}>submit feedback</button>
      <button class="secondary" onClick=${cancel}>cancel</button>` : html`
      <button class="primary" onClick=${approve}>Approve spec</button>
      <button class="secondary" onClick=${() => setAsking(true)}>Request changes</button>`}</div>` : null}
  </div>`;
}
