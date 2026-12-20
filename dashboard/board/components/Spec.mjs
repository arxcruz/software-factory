// The job's spec as a document, with Approve spec / Request changes while an approval waits for it.
import {html, useState, createStore, useStore} from "/ui/lib.mjs";
import {showError} from "/ui/components/Toasts.mjs";
import {Html} from "/board/components/Html.mjs";
import {md} from "/board/markdown.mjs";

// `pending` is the id of the spec:approve decision to offer, or 0 for none
export const specView = createStore({ticket: "", text: "", pending: 0, review: "", reviewing: false});

export function Spec() {
  const {text, pending, review, reviewing} = useStore(specView);
  const [asking, setAsking] = useState(false), [note, setNote] = useState("");
  const submit = async () => {
    if (!note.trim()) { showError("describe what should change"); return; }
    await window.decide(pending, "declined", note.trim());   // the feedback rides on the declined decision
    window.closeModal();
  };
  return html`${reviewing ? html`<div class="dline" style="color:var(--warn)"><i>the spec reviewer is reading this spec: you can approve it or ask for changes once it has answered</i></div>` : null}
    ${review ? html`<div class="dline review" style="color:var(--warn);white-space:pre-line"><b>spec reviewer:</b> ${review}</div>` : null}
    <${Html} class="mdspec" html=${md(text)} />
    ${pending ? html`<div class="dline" style="margin-top:8px">
      <button onClick=${() => window.decide(pending, "approved")}>Approve spec</button>
      <button onClick=${() => setAsking(true)}>Request changes</button>
      <div hidden=${!asking} style="margin-top:6px">
        <textarea placeholder="what should change?" value=${note} onInput=${ev => setNote(ev.target.value)}></textarea>
        <button onClick=${submit}>submit feedback</button></div></div>` : null}`;
}
