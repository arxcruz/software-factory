// The key every POST needs: where it is sent, the locked page, the unlock banner (issue #117).
// usage: node --import ./register.mjs lock.mjs
import assert from "node:assert/strict";
import {installDom, settle, type, click} from "./dom.mjs";

const document = installDom();
const {html, render, api, postJSON, unlock, lockStore, LOCKED_HINT} = await import("/ui/lib.mjs");
const {Lock} = await import("/ui/components/Lock.mjs");

let failures = 0;
async function t(name, fn) {
  const root = document.createElement("div");
  for (const c of document.body.childNodes.slice()) document.body.removeChild(c);
  document.body.appendChild(root);
  try { await fn(root); console.log("ok   " + name); }
  catch (e) { failures++; console.log("FAIL " + name + "\n" + (e.stack || e)); }
  render(null, root); await settle();
}
const answer = (status, body) => ({ok: status < 400, status, json: async () => body, text: async () => JSON.stringify(body), clone() { return this; }});
const KEY = "factory.key";
const button = (root, label) => root.querySelectorAll("button").find(b => b.textContent.trim() === label);

await t("a POST carries the key in X-Factory-Key, and only a POST does", async () => {
  localStorage.setItem(KEY, "the-key"); lockStore.set({locked: false});
  const seen = [];
  globalThis.fetch = async (url, init) => { seen.push([url, init]); return answer(200, {ok: true});};
  await postJSON("/api/start/T-1");
  await postJSON("/api/decide/1", {decision: "approved"});
  await api("/api/jobs"); await api("/api/projects/x/start", {});
  assert.equal(seen[0][1].method, "POST"); assert.equal(seen[0][1].headers["X-Factory-Key"], "the-key");
  assert.equal(seen[0][1].body, undefined, "no body is no body");
  assert.equal(seen[1][1].headers["X-Factory-Key"], "the-key"); assert.equal(seen[1][1].body, '{"decision":"approved"}');
  const get = seen[2][1] || {};
  assert.equal(get.method, undefined); assert.equal(JSON.stringify(get).includes("the-key"), false, "a GET never carries the key");
  assert.equal(seen[3][1].headers["X-Factory-Key"], "the-key", "api() with a body is a POST");
  assert.ok(seen.every(([url]) => !url.includes("the-key")), "the key is never in a URL");
});

await t("locked: with no stored key the board still draws, the banner says so, the buttons are disabled and a click raises nothing", async root => {
  localStorage.removeItem(KEY); lockStore.set({locked: true});
  const clicked = [];
  render(html`<div><button id="act" title="approve" onClick=${() => clicked.push(1)}>Approve</button>
    <button id="look" data-readonly="1">view</button><${Lock} /></div>`, root); await settle();
  assert.equal(root.querySelector(".lock-text").textContent, LOCKED_HINT);
  assert.match(LOCKED_HINT, /^Locked: run `factory key` in a terminal and paste the key here\.$/);
  assert.equal(root.querySelector("#act").disabled, true); assert.equal(root.querySelector("#act").title, LOCKED_HINT);
  assert.equal(root.querySelector("#look").disabled, false, "reading stays possible");
  assert.equal(root.querySelector("#lock-go").disabled, false);
  await click(root.querySelector("#act"));                       // no error
  assert.equal(root.querySelector("#lock-key").attrs.type, "password", "the key is not shown while typed");
});

await t("a 403 locked answer to a POST brings the banner back and forgets the stored key", async root => {
  localStorage.setItem(KEY, "old"); lockStore.set({locked: false});
  render(html`<div><button id="act">Approve</button><${Lock} /></div>`, root); await settle();
  assert.equal(root.querySelector("#lock-banner"), null);
  assert.equal(root.querySelector("#act").disabled, false);
  globalThis.fetch = async () => answer(403, {error: "locked: send the key"});
  const r = await postJSON("/api/decide/1", {}); await settle();
  assert.equal(r.status, 403); assert.equal(localStorage.getItem(KEY), null);
  assert.ok(root.querySelector("#lock-banner")); assert.equal(root.querySelector("#act").disabled, true);
  globalThis.fetch = async () => answer(403, {error: "this board only answers requests from this machine"});
  localStorage.setItem(KEY, "kept"); lockStore.set({locked: false}); await settle();
  await postJSON("/api/decide/1", {}); await settle();
  assert.equal(localStorage.getItem(KEY), "kept", "another refusal is not a rotated key");
});

await t("unlock: a wrong key says so and stores nothing; the right key is tested with POST /api/unlock, stored, and the banner goes", async root => {
  localStorage.removeItem(KEY); lockStore.set({locked: true});
  const seen = [];
  globalThis.fetch = async (url, init) => { seen.push([url, init]); return init.headers["X-Factory-Key"] === "right" ? answer(200, {ok: true}) : answer(403, {error: "locked: no"}); };
  render(html`<div><button id="act">Approve</button><${Lock} /></div>`, root); await settle();
  await type(root.querySelector("#lock-key"), "wrong"); await click(button(root, "Unlock")); await settle();
  assert.equal(root.querySelector(".lock-wrong").textContent, "wrong key"); assert.equal(localStorage.getItem(KEY), null);
  assert.equal(seen[0][0], "/api/unlock"); assert.equal(seen[0][1].method, "POST");
  await type(root.querySelector("#lock-key"), "right"); await click(button(root, "Unlock")); await settle();
  assert.equal(localStorage.getItem(KEY), "right"); assert.equal(root.querySelector("#lock-banner"), null);
  assert.equal(root.querySelector("#act").disabled, false, "the buttons are given back");
  assert.equal(await unlock(""), false);
});

await t("the key never reaches the page text or the console", async root => {
  localStorage.removeItem(KEY); lockStore.set({locked: true});
  const logged = []; const real = {log: console.log, error: console.error, warn: console.warn};
  console.log = console.error = console.warn = (...a) => logged.push(a.join(" "));
  try {
    globalThis.fetch = async () => answer(200, {ok: true});
    render(html`<${Lock} />`, root); await settle();
    await type(root.querySelector("#lock-key"), "secret-key-value"); await click(button(root, "Unlock")); await settle();
  } finally { Object.assign(console, real); }
  assert.equal(root.textContent.includes("secret-key-value"), false); assert.equal(logged.join("\n").includes("secret-key-value"), false);
});

console.log(failures ? failures + " failed" : "all passed");
process.exit(failures ? 1 : 0);
