// The yes/no question both pages ask, as a modal of our own, never a browser dialog.
//
//   import {confirmModal, ConfirmHost} from "/ui/components/Confirm.mjs";
//   render(html`<${ConfirmHost} />`, someElement);          // once per page
//   if (await confirmModal("Delete the report?")) ...       // anywhere
//
// confirmModal(text, {yes, no}) resolves true on yes, false on no, Escape or a click outside. The buttons are
// "Cancel" (outlined: see the button convention in ui.css) and the first word of the question ("Start",
// "Delete", ...), red for Delete, Remove and Stop;
// `yes` and `no` give them other words ("Rename them" / "Leave them"). Focus starts on the no button, so
// Enter alone never does the thing asked about.
//
// `check` adds a box, not ticked, for a further choice: {label, detail, yes}. Ticking it shows `detail` and
// gives the yes button the words in `yes`; a yes then resolves "checked" instead of true.
import {html, useEffect, useRef, useState} from "/ui/lib.mjs";

let show = null;   // set by the mounted ConfirmHost

export function confirmModal(text, labels = {}) {
  if (!show) return Promise.resolve(false);   // no host mounted: never do the thing unasked
  return new Promise(resolve => show({text: String(text), labels, resolve}));
}

export function questionWord(text) {
  return String(text).trim().split(/\s+/)[0].replace(/[^A-Za-z]/g, "") || "OK";
}

export function ConfirmHost() {
  const [ask, setAsk] = useState(null);
  const [tickedFor, setTickedFor] = useState(null);   // the question whose box is ticked: never the next one's
  const no = useRef(null);
  useEffect(() => {
    // a second question while one is open answers the first with no
    const mine = next => setAsk(open => { if (open) open.resolve(false); return next; });
    show = mine;
    return () => { if (show === mine) show = null; };
  }, []);
  useEffect(() => { if (ask && no.current) no.current.focus(); }, [ask]);
  useEffect(() => {
    if (!ask) return undefined;
    const onKey = ev => { if (ev.key === "Escape") { ev.preventDefault(); done(false); } };
    document.addEventListener("keydown", onKey, true);
    return () => document.removeEventListener("keydown", onKey, true);
  }, [ask]);
  if (!ask) return null;
  const done = answer => { ask.resolve(answer); setAsk(null); };
  const word = questionWord(ask.text);
  const danger = ["Delete", "Remove", "Stop"].includes(word);
  const check = ask.labels.check;
  const ticked = !!check && tickedFor === ask;
  return html`<div class="cm-overlay" onClick=${ev => { if (ev.target === ev.currentTarget) done(false); }}>
    <div class="cm-card" role="dialog">
      <p class="cm-text">${ask.text}</p>
      ${check ? html`<label class="cm-check"><input type="checkbox" checked=${ticked} onChange=${ev => setTickedFor(ev.target.checked ? ask : null)} /><span>${check.label}</span></label>` : null}
      ${ticked ? html`<p class="cm-text cm-detail">${check.detail}</p>` : null}
      <div class="cm-buttons">
        <button type="button" data-readonly="1" class="secondary" ref=${no} onClick=${() => done(false)}>${ask.labels.no || "Cancel"}</button>
        <button type="button" data-readonly="1" class=${danger ? "danger" : "go"} onClick=${() => done(ticked ? "checked" : true)}>${(ticked && check.yes) || ask.labels.yes || word}</button>
      </div>
    </div></div>`;
}
