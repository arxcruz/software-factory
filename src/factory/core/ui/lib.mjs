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
