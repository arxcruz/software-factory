// What every page imports: Preact, its hooks, the `html` template tag and the API helper.
//   import {html, render, useState, api} from "/ui/lib.mjs";
// `html` is htm bound to Preact's `h`: html`<${Card} job=${job}>text</${Card}>`.
import {h, render, Fragment} from "preact";
import {useState, useEffect, useRef, useMemo, useCallback} from "preact/hooks";
import htm from "htm";

export const html = htm.bind(h);
export {h, render, Fragment, useState, useEffect, useRef, useMemo, useCallback};

// ---- the key every POST needs ---------------------------------------------------------------
// `factory key` prints it; the owner pastes it once per browser and per port. It lives in this origin's
// localStorage and is sent only as the X-Factory-Key header of a POST: never on a GET, never in a URL,
// never in the page text or the console.
const KEY_NAME = "factory.key", KEY_HEADER = "X-Factory-Key";
export const LOCKED_HINT = "Locked: run `factory key` in a terminal and paste the key here.";
const storedKey = () => { try { return localStorage.getItem(KEY_NAME) || ""; } catch { return ""; } };
export const lockStore = createStore({locked: !storedKey()});
function lock() {                 // a rotated key: the stored one is no good any more
  try { localStorage.removeItem(KEY_NAME); } catch { /* no storage: stays locked */ }
  lockStore.set({locked: true});
}

// The one way the pages POST. `key` is for testing a pasted key before it is stored.
export async function postJSON(url, body, key) {
  const headers = {"Content-Type": "application/json"};
  const sent = key === undefined ? storedKey() : key;
  if (sent) headers[KEY_HEADER] = sent;
  const r = await fetch(url, {method: "POST", headers, body: body === undefined ? undefined : JSON.stringify(body)});
  if (key === undefined && r.status === 403 && r.clone) {
    const said = await r.clone().json().catch(() => null);
    if (said && typeof said.error === "string" && said.error.startsWith("locked")) lock();
  }
  return r;
}

// Test a pasted key; when the server takes it, keep it. Returns true or false.
export async function unlock(key) {
  key = (key || "").trim();
  if (!key) return false;
  const r = await postJSON("/api/unlock", {}, key);
  if (!r.ok) return false;
  localStorage.setItem(KEY_NAME, key);
  lockStore.set({locked: false});
  return true;
}

// The words for a failed answer. A refusal because of the key becomes a plain sentence; any other error keeps
// its own text. `body` is the answer's text, or its parsed JSON. Never holds the key or JSON braces for a refusal.
export const REFUSED_TEXT = "The key was refused. Paste the key in the bar at the top (run `factory key`).";
export function refusalText(status, body) {
  let msg = body;
  if (typeof body === "string") {
    try { const j = JSON.parse(body); msg = j && typeof j === "object" ? j.error : j; } catch { msg = body; }
  } else if (body && typeof body === "object") msg = body.error;
  msg = typeof msg === "string" ? msg : "";
  if (status === 403 && /^locked\b/i.test(msg.trim())) return REFUSED_TEXT;
  return msg;
}

// fetch JSON from the server; a failure throws an Error with `.problems` (a list) when the server sent one
export async function api(path, body) {
  const r = await (body === undefined ? fetch(path, {}) : postJSON(path, body));
  const data = await r.json().catch(() => ({error: "bad answer"}));
  if (!r.ok) throw Object.assign(new Error(refusalText(r.status, data) || data.error || r.statusText), {problems: data.problems, ask: data.ask, path: data.path});
  return data;
}

// the text of a failed api() call: its message, then each problem, joined by `sep`
export function problemText(e, sep = "\n") {
  return [e.message, ...(e.problems || [])].join(sep);
}

// A small shared state for pieces that do not have a parent in common (the old board script and a
// component, two components far apart): `store.set({...})` merges and tells every `useStore(store)`.
export function createStore(initial) {
  let state = initial;
  const listeners = new Set();
  return {
    get: () => state,
    set(patch) { state = {...state, ...patch}; listeners.forEach(fn => fn(state)); },
    subscribe(fn) { listeners.add(fn); return () => listeners.delete(fn); },
  };
}

export function useStore(store) {
  const [state, setState] = useState(store.get());
  useEffect(() => { setState(store.get()); return store.subscribe(setState); }, [store]);
  return state;
}
