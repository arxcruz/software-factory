// What every page imports: Preact, its hooks, the `html` template tag and the API helper.
//   import {html, render, useState, api} from "/ui/lib.mjs";
// `html` is htm bound to Preact's `h`: html`<${Card} job=${job}>text</${Card}>`.
import {h, render, Fragment} from "preact";
import {useState, useEffect, useRef, useMemo, useCallback} from "preact/hooks";
import htm from "htm";

export const html = htm.bind(h);
export {h, render, Fragment, useState, useEffect, useRef, useMemo, useCallback};

// fetch JSON from the server; a failure throws an Error with `.problems` (a list) when the server sent one
export async function api(path, body) {
  const r = await fetch(path, body === undefined ? {} : {method: "POST", headers: {"Content-Type": "application/json"}, body: JSON.stringify(body)});
  const data = await r.json().catch(() => ({error: "bad answer"}));
  if (!r.ok) throw Object.assign(new Error(data.error || r.statusText), {problems: data.problems});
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
