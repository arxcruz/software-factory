// Short messages in the corner: `flash("saved")`, `flash("failed", true)`, `showError(text)`, `notify(text)`.
// Mount <Toasts/> once per page. A good one goes by itself after 5 seconds; a bad one and a notice stay until clicked.
import {html, createStore, useStore} from "/ui/lib.mjs";

export const toasts = createStore({list: []});
let next = 1;

function add(text, kind, ttl) {
  const id = next++;
  toasts.set({list: [...toasts.get().list, {id, text: String(text), kind}]});
  if (ttl) setTimeout(() => dismiss(id), ttl);
}
export const dismiss = id => toasts.set({list: toasts.get().list.filter(t => t.id !== id)});

export const flash = (text, bad = false) => add(text, bad ? "bad" : "good", bad ? 0 : 5000);
export const showError = text => flash(text, true);
// a notice that something finished: stays, and tells the desktop too when the browser allows it
export function notify(text) {
  add(text, "note", 0);
  if (globalThis.Notification && Notification.permission === "granted") new Notification("software-factory", {body: text});
}
export function askNotifications() {
  if (globalThis.Notification && Notification.permission === "default") Notification.requestPermission();
}

export function Toasts() {
  const {list} = useStore(toasts);
  return html`<div id="toasts">${list.map(t => html`
    <div class=${"toast " + (t.kind === "note" ? "" : t.kind)} key=${t.id} onClick=${() => dismiss(t.id)}>${t.text + (t.kind === "good" ? "" : "  ✕")}</div>`)}</div>`;
}
