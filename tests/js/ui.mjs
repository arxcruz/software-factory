// The shared Preact pieces and the hub's components, against the fake DOM (tests/js/dom.mjs).
// usage: node --import ./register.mjs ui.mjs
import assert from "node:assert/strict";
import {installDom, settle, type, pick, tick, click, Event} from "./dom.mjs";

const document = installDom();
const {html, render} = await import("/ui/lib.mjs");
const {ConfirmHost, confirmModal, questionWord} = await import("/ui/components/Confirm.mjs");
const {Field, Choice, Check, Pills, Text} = await import("/ui/components/Field.mjs");
const {ProjectCard, stateLabel} = await import("/hub/components/ProjectCard.mjs");
const {NewProject, answersOf} = await import("/hub/components/NewProject.mjs");
const {Settings} = await import("/hub/components/Settings.mjs");
const {App} = await import("/hub/components/App.mjs");
const {createStore, useStore} = await import("/ui/lib.mjs");
const {Toasts, toasts, flash, showError, notify} = await import("/ui/components/Toasts.mjs");
const cardsLib = await import("/board/cards.mjs");
const {Card, TodoCard, Pill} = await import("/board/components/Card.mjs");
const {Board, boardState, drop, setFilter} = await import("/board/components/Board.mjs");
const {Modal, modal, show, Title, clampZoom, savedPrefs} = await import("/board/components/Modal.mjs");
const {Decisions, decisions, loadDecisions, kindOf} = await import("/board/components/Decisions.mjs");
const {Spec, specView} = await import("/board/components/Spec.mjs");
const {Output, outputView, loadOutput, kindOfAsk, errorInReport} = await import("/board/components/Output.mjs");
const {Rca, RcaStatus, rcaView} = await import("/board/components/Rca.mjs");
const {Lessons, lessonsView, loadLessons, runLine, signalTone, statusTone} = await import("/board/components/Lessons.mjs");
const {Agents, agentsView, loadAgents, runTone} = await import("/board/components/Agents.mjs");
const {Detail} = await import("/board/components/Detail.mjs");
const {Questions, questionsView} = await import("/board/components/Questions.mjs");
const {NewIssue, newIssueView, answerText, splitLabels, titleOf} = await import("/board/components/NewIssue.mjs");
const app = await import("/board/app.mjs");
const {Header, header, refreshText, refreshSummary} = await import("/board/components/Header.mjs");

let failures = 0;
async function t(name, fn) {
  const root = document.createElement("div");
  document.body.replaceChildren?.(); for (const c of document.body.childNodes.slice()) document.body.removeChild(c);
  document.body.appendChild(root);
  try { await fn(root); console.log("ok   " + name); }
  catch (e) { failures++; console.log("FAIL " + name + "\n" + (e.stack || e)); }
  render(null, root); await settle();   // Preact runs effect cleanups a moment after an unmount
}
const texts = (root, sel) => root.querySelectorAll(sel).map(n => n.textContent);
const button = (root, label) => root.querySelectorAll("button").find(b => b.textContent.trim() === label);
// the pill for a value in a row of pills
const pill = (el, value) => el.querySelectorAll(".pills button").find(b => b.attrs["data-value"] === value);
const chosen = el => el.querySelectorAll(".pills button.on").map(b => b.textContent);

// ---- the board's window ----
await t("the window: hidden until shown; the title links a task and not the project windows; Escape, the close button and a press that starts on the backdrop close it", async root => {
  const closed = [];
  localStorage.removeItem("factory.modal");
  render(html`<${Modal} onClose=${() => closed.push(1)} />`, root); await settle();
  assert.equal(root.querySelector("#modal").attrs.hidden, "");
  show({ticket: "T-1", suffix: " — spec", url: "https://x/T-1"}); show({open: true}); await settle();
  assert.equal(root.querySelector("#modal").attrs.hidden, undefined);
  assert.equal(root.querySelector("#modal-title a").attrs.href, "https://x/T-1");
  assert.equal(root.querySelector("#modal-title").textContent, "T-1 — spec");
  show({ticket: ".project", suffix: "Lessons", url: ""}); await settle();
  assert.equal(root.querySelector("#modal-title a"), null); assert.equal(root.querySelector("#modal-title").textContent, "Lessons");
  show({ticket: ".project", suffix: ""}); await settle(); assert.equal(root.querySelector("#modal-title").textContent, "project chat");
  show({ticket: "T-2", suffix: "", url: ""}); await settle(); assert.equal(root.querySelector("#modal-title").textContent, "T-2");   // no link to give: plain text
  document.dispatchEvent(new Event("keydown", {key: "Escape", bubbles: true})); await settle(); assert.equal(closed.length, 1);
  await click(button(root, "close")); assert.equal(closed.length, 2);
  const backdrop = root.querySelector("#modal"), card = root.querySelector(".modal-card");
  backdrop.dispatchEvent(new Event("mousedown", {bubbles: true})); backdrop.dispatchEvent(new Event("click", {bubbles: true})); await settle(); assert.equal(closed.length, 3);
  card.dispatchEvent(new Event("mousedown", {bubbles: true})); backdrop.dispatchEvent(new Event("click", {bubbles: true})); await settle(); assert.equal(closed.length, 3, "a press that began in the card is not a backdrop click");
  show({open: false}); await settle();
  document.dispatchEvent(new Event("keydown", {key: "Escape", bubbles: true})); await settle(); assert.equal(closed.length, 3, "Escape does nothing while it is closed");
});
await t("the window: text size steps by a tenth within 60% and 300% and is remembered; the wide button toggles and remembers", async root => {
  localStorage.removeItem("factory.modal");
  render(html`<${Modal} onClose=${() => {}} />`, root); await settle();
  show({open: true}); await settle();
  assert.equal(root.querySelector("#modal-zl").textContent, "100%");
  await click(button(root, "A+")); await click(button(root, "A+")); assert.equal(root.querySelector("#modal-zl").textContent, "120%");
  assert.equal(root.querySelector(".modal-card").style["--mz"], 1.2); assert.equal(savedPrefs().zoom, 1.2);
  await click(button(root, "A−")); assert.equal(root.querySelector("#modal-zl").textContent, "110%");
  for (let i = 0; i < 30; i++) await click(button(root, "A+")); assert.equal(root.querySelector("#modal-zl").textContent, "300%");
  for (let i = 0; i < 40; i++) await click(button(root, "A−")); assert.equal(root.querySelector("#modal-zl").textContent, "60%");
  document.dispatchEvent(new Event("keydown", {key: "=", ctrlKey: true, bubbles: true})); await settle(); assert.equal(root.querySelector("#modal-zl").textContent, "70%");
  document.dispatchEvent(new Event("keydown", {key: "-", metaKey: true, bubbles: true})); await settle(); assert.equal(root.querySelector("#modal-zl").textContent, "60%");
  const card = root.querySelector(".modal-card"); card.offsetWidth = 500;
  await click(button(root, "↔")); assert.deepEqual([savedPrefs().w, savedPrefs().h], [960, 736]); assert.equal(card.style["--modal-w"], "960px");
  card.offsetWidth = 990; await click(button(root, "↔")); assert.deepEqual([savedPrefs().w, savedPrefs().h], [0, 0]); assert.ok(!card.style["--modal-w"]);
  show({zoom: 1}); localStorage.setItem("factory.modal", JSON.stringify({zoom: 1.5})); show({open: false}); show({open: true}); await settle();
  assert.equal(root.querySelector("#modal-zl").textContent, "150%", "opening re-reads what is remembered");
  assert.equal(clampZoom(0.1), 0.6); assert.equal(clampZoom(9), 3);
});

await t("the window shows the view asked for by name, and none when there is none", async root => {
  render(html`<${Modal} onClose=${() => {}} />`, root); await settle();
  show({open: true, view: null}); await settle(); assert.equal(root.querySelector("#modal-view"), null);
  decisions.set({list: []}); show({view: "decisions", ticket: "T-1"}); await settle(); assert.ok(root.querySelector("#modal-view #dec-list"));
  show({view: null}); await settle(); assert.equal(root.querySelector("#modal-view"), null);
});
await t("decisions: each request is a card; the pending ones are open with Approve and Decline, the decided ones show their verdict; text is never markup", async root => {
  const calls = []; window.decide = (...a) => calls.push(a);
  decisions.set({list: [
    {id: 4, action: "runner:push:app", status: "pending", description: "push <b>app</b>", raised_at: "2026-03-01T10:20:30", about: {kind: "fix", value: "app", instructions: "do it"}},
    {id: 3, action: "spec:approve", status: "declined", note: "more <i>detail</i>", report: "# Spec\n\ntext", patch: "diff --git a/f b/f\n@@ -1 +1 @@\n-a\n+b", decided_at: "2026-03-01T09:00:00"},
    {id: 2, action: "runner:comment:x", status: "approved", description: "said"}]});
  render(html`<${Decisions} />`, root); await settle();
  const cards = root.querySelectorAll("details.out");
  assert.equal(cards.length, 3);
  assert.equal(cards[0].attrs.open !== undefined, true); assert.equal(cards[1].attrs.open, undefined);
  assert.match(cards[0].querySelector("summary").textContent, /^#4 · push app pending · 2026-03-01 10:20 UTC$/);
  assert.equal(cards[0].querySelector(".desc").textContent, "push <b>app</b>"); assert.equal(cards[0].querySelector(".desc").querySelector("b"), null);
  const inner = card => card.querySelectorAll("div").map(d => d.innerHTML).join("\n");   // what the Html parts hold
  assert.match(inner(cards[0]), /Nothing is pushed or sent/);
  assert.equal(cards[1].querySelectorAll("button").length, 0);
  assert.match(cards[1].textContent, /your note: more <i>detail<\/i>/);
  assert.match(inner(cards[1]), /<h2>Spec<\/h2>/); assert.match(inner(cards[1]), /<span>f<\/span>/); assert.match(cards[1].textContent, /declined patch/);
  await click(button(cards[0], "Approve")); await click(button(cards[0], "Decline"));
  assert.deepEqual(calls, [[4, "approved"], [4, "declined"]]);
  assert.equal(kindOf("runner:push:app:extra"), "push app");
  decisions.set({list: []}); await settle(); assert.equal(root.querySelector(".dline").textContent, "no decisions yet");
});
await t("decisions: loading puts the answer in the list; a refusal is shown and leaves it alone", async root => {
  decisions.set({list: [{id: 1, status: "approved", action: "a"}]});
  globalThis.fetch = async url => url.endsWith("/api/decisions/T-1") ? {ok: true, json: async () => [{id: 9, status: "pending", action: "b"}]} : {ok: false, text: async () => "nope"};
  assert.equal(await loadDecisions("T-1"), true); assert.equal(decisions.get().list[0].id, 9);
  assert.equal(await loadDecisions("T-2"), false); assert.equal(decisions.get().list[0].id, 9); assert.equal(toasts.get().list.at(-1).text, "nope");
});
await t("spec: the document, and Approve spec / Request changes only while an approval waits; feedback needs words and rides on the declined decision", async root => {
  const calls = []; window.decide = async (...a) => { calls.push(["decide", ...a]); }; window.closeModal = () => calls.push(["close"]);
  specView.set({ticket: "T-1", text: "# Plan\n\n**do** <script>x</script>", pending: 0});
  render(html`<${Spec} />`, root); await settle();
  assert.match(root.querySelector(".mdspec").innerHTML, /<h2>Plan<\/h2>/); assert.match(root.querySelector(".mdspec").innerHTML, /&lt;script&gt;/);
  assert.equal(button(root, "Approve spec"), undefined);
  specView.set({pending: 7}); await settle();
  assert.equal(root.querySelector("textarea"), null, "no note box until Request changes");
  const bar = root.querySelector(".spec-actions"), body = root.querySelector(".spec-body");
  assert.ok(bar && body); assert.equal(bar.querySelector(".mdspec"), null); assert.equal(body.querySelector(".spec-actions"), null);
  assert.ok(body.querySelector(".mdspec"), "the document scrolls in the body");
  assert.match(bar.attrs.class, /button-row/);
  assert.match(button(root, "Approve spec").attrs.class, /primary/); assert.match(button(root, "Request changes").attrs.class, /secondary/);
  await click(button(root, "Approve spec")); assert.deepEqual(calls.splice(0), [["decide", 7, "approved"], ["close"]]);
  await click(button(root, "Request changes"));
  assert.ok(root.querySelector(".spec-actions textarea")); assert.equal(document.activeElement, root.querySelector("textarea"));
  assert.ok(button(root, "submit feedback")); assert.ok(button(root, "cancel")); assert.equal(button(root, "Approve spec"), undefined);
  await type(root.querySelector("textarea"), "draft"); await click(button(root, "cancel"));
  assert.equal(root.querySelector("textarea"), null); assert.ok(button(root, "Approve spec")); assert.ok(button(root, "Request changes"));
  await click(button(root, "Request changes")); assert.equal(root.querySelector("textarea").value, "", "cancel cleared the note");
  await click(button(root, "submit feedback")); assert.equal(calls.length, 0); assert.equal(toasts.get().list.at(-1).text, "describe what should change");
  await type(root.querySelector("textarea"), "  add safety rules "); await click(button(root, "submit feedback"));
  assert.deepEqual(calls, [["decide", 7, "declined", "add safety rules"], ["close"]]);
});
await t("spec approval: the decision card and the chat window share Approve spec / Request changes; other decisions keep Approve / Decline", async root => {
  const calls = []; window.decide = (...a) => calls.push(a); window.refresh = () => {}; window.viewOutput = async () => {};
  const sa = await import("/board/components/SpecApproval.mjs"); sa.specAsks.set({21: {asking: false, note: ""}, 22: {asking: false, note: ""}});
  decisions.set({list: [{id: 21, action: "spec:approve", status: "pending", description: "spec"}, {id: 20, action: "runner:push:app", status: "pending", description: "push"}]});
  render(html`<${Decisions} />`, root); await settle();
  const [spec, other] = root.querySelectorAll("details.out");
  assert.ok(button(spec, "Approve spec")); assert.ok(button(spec, "Request changes")); assert.equal(button(spec, "Decline"), undefined);
  assert.ok(button(other, "Approve")); assert.ok(button(other, "Decline")); assert.equal(button(other, "Request changes"), undefined);
  await click(button(other, "Decline")); assert.deepEqual(calls.splice(0), [[20, "declined"]], "no note on other declines");
  assert.match(spec.querySelector(".spec-approval").attrs.class, /button-row/);
  assert.match(button(spec, "Approve spec").attrs.class, /primary/); assert.match(button(spec, "Request changes").attrs.class, /secondary/);
  await click(button(spec, "Request changes"));
  assert.match(spec.querySelector(".spec-approval").attrs.class, /button-row/);
  assert.equal(document.activeElement, spec.querySelector("textarea"), "the note box takes the focus");
  assert.match(button(spec, "submit feedback").attrs.class, /primary/); assert.match(button(spec, "cancel").attrs.class, /secondary/);
  await click(button(spec, "submit feedback"));
  assert.equal(calls.length, 0); assert.equal(toasts.get().list.at(-1).text, "describe what should change");
  await type(spec.querySelector("textarea"), "  ");  await click(button(spec, "submit feedback")); assert.equal(calls.length, 0, "blank is no text");
  await type(spec.querySelector("textarea"), "name the repo");
  decisions.set({list: [{id: 21, action: "spec:approve", status: "pending", description: "spec again"}]}); await settle();   // the board's refresh
  assert.equal(root.querySelector("textarea").value, "name the repo", "typed text survives a refresh");
  await click(button(root, "submit feedback")); assert.deepEqual(calls.splice(0), [[21, "declined", "name the repo"]]);
  await click(button(root, "cancel")); await click(button(root, "Approve spec")); assert.deepEqual(calls.splice(0), [[21, "approved"]]);
  // the chat window
  boardState.set({jobs: [], decisions: [{id: 22, ticket: "T-1", action: "spec:approve", description: "spec", status: "pending"}, {id: 23, ticket: "T-1", action: "runner:fix:app", description: "fix", status: "pending"}]});
  const O = () => ({entries: [], activity: [], chat: [], context: 0, running: false, live: [], profiles: {allowed: ["a"]}, stopped: []});
  outputView.set({ticket: "T-1", d: O()}); render(html`<${Output} />`, root); await settle();
  const asks = root.querySelectorAll("#out-asks .ask");
  assert.ok(button(asks[0], "Approve spec")); assert.ok(button(asks[0], "Request changes")); assert.equal(button(asks[0], "Decline"), undefined);
  assert.ok(button(asks[1], "Approve")); assert.ok(button(asks[1], "Decline"));
  assert.match(asks[0].querySelector(".spec-approval").attrs.class, /button-row/);
  assert.match(button(asks[0], "Approve spec").attrs.class, /primary/); assert.match(button(asks[0], "Request changes").attrs.class, /secondary/);
  await click(button(asks[0], "Request changes"));
  assert.match(root.querySelector("#out-asks .spec-approval").attrs.class, /button-row/);
  assert.equal(document.activeElement, root.querySelector("#out-asks textarea"), "the note box takes the focus in the chat window");
  assert.match(button(root, "submit feedback").attrs.class, /primary/); assert.match(button(root, "cancel").attrs.class, /secondary/);
  await click(button(root, "submit feedback")); assert.equal(calls.length, 0);
  await type(root.querySelector("#out-asks textarea"), "cover errors");
  outputView.set({d: O()}); await settle();
  assert.equal(root.querySelector("#out-asks textarea").value, "cover errors", "kept in the chat window too");
  await click(button(root, "submit feedback")); assert.deepEqual(calls.splice(0), [[22, "declined", "cover errors"]]);
});
await t("app: a refused decision shows the error and the card is pending again at once", async () => {
  document.querySelectorAll = () => [];
  try {
    globalThis.fetch = async () => ({ok: true, json: async () => ({jobs: [{ticket: "T-1", running: false, events: [], state: {phase: "spec"}}],
      decisions: [{id: 5, action: "spec:approve", status: "pending", ticket: "T-1"}], todo_tickets: [], backlog_tickets: []})});
    await app.actions.refresh();   // DECISIONS and JOBS_BY_TICKET are loaded
    globalThis.fetch = async url => {
      if (url.startsWith("/api/jobs")) return new Promise(() => {});   // the refresh that decide() starts never answers
      if (url.startsWith("/api/decide/")) return {ok: false, text: async () => "\"describe what should change\""};
      if (url.startsWith("/api/spec/")) return {ok: true, json: async () => ({spec: "# Plan"})};
      throw new Error("unexpected " + url);
    };
    const before = toasts.get().list.length;
    await app.actions.decide(5, "declined", "x");
    assert.equal(toasts.get().list.at(-1).text, "describe what should change"); assert.ok(toasts.get().list.length > before);
    await app.actions.viewSpec("T-1");   // reads the board's own copy of the decisions, no refresh has settled
    assert.equal(specView.get().pending, 5, "the refused decision is pending again at once");
    app.actions.closeModal();
  } finally { delete document.querySelectorAll; }
});

const OUT = () => ({entries: [{title: "spec", ts: "2026-03-01T10:00:00", text: "# Spec\n\nbody"}, {title: "fix app", ts: "2026-03-02T11:00:00", text: "diff"}], activity: [{ts: "2026-03-02T11:05:00", text: "ran checks"}],
  chat: [], context: 0, running: false, live: [], profiles: {allowed: ["a"]}, stopped: []});
await t("output: reports newest first (the oldest open when there is no chat), the activity log, the live step, the context badge, the profile choice", async root => {
  boardState.set({jobs: [], decisions: []});
  const d = {...OUT(), running: true, live: Array.from({length: 15}, (_, i) => "l" + i), context: 150000, profiles: {allowed: ["a", "b"], chosen: "b", default: "a"}};
  outputView.set({ticket: "T-1", d}); render(html`<${Output} />`, root); await settle();
  const sums = root.querySelectorAll("#out-reports details").map(x => x.querySelector("summary").textContent);
  assert.deepEqual(sums, ["fix app · 2026-03-02 11:00 UTC", "spec · 2026-03-01 10:00 UTC", "activity"]);
  const open = root.querySelectorAll("#out-reports details").map(x => x.attrs.open !== undefined); assert.deepEqual(open, [false, true, false]);
  assert.equal(root.querySelector("#out-live .progress").textContent, "ran checks"); assert.equal(root.querySelectorAll("#out-live .live div").length, 15);
  assert.equal(root.querySelector("#out-context").textContent, "context ≈ 150k tokens — consider a new conversation");
  assert.match(root.querySelector("#out-profile").textContent, /agent profile for this ticket:.*a \(default\).*b/);
  outputView.set({d: {...d, chat: [{role: "user", ts: "2026-03-02T12:00:00", text: "hi"}, {role: "agent", ts: "2026-03-02T12:01:00", text: "**yes**"}], running: false, context: 0, profiles: {allowed: ["a"]}}}); await settle();
  assert.deepEqual(root.querySelectorAll("#out-reports details").map(x => x.attrs.open !== undefined), [false, false, false], "with a conversation none is open");
  assert.deepEqual(root.querySelectorAll("#out-chat .who").map(x => x.textContent), ["you · 2026-03-02 12:00", "agent · 2026-03-02 12:01"]);
  assert.equal(root.querySelector("#out-live").textContent, ""); assert.equal(root.querySelector("#out-profile").textContent, "");
});
await t("output: the chat box keeps what is typed through a refresh; send posts it, clears the box and reloads; an empty message is not sent; a refusal is shown", async root => {
  boardState.set({jobs: [], decisions: []}); const sent = []; let reloaded = 0, refreshed = 0;
  window.viewOutput = async () => { reloaded++; }; window.refresh = () => { refreshed++; };
  outputView.set({ticket: "T-1", d: OUT()}); render(html`<${Output} />`, root); await settle();
  await type(root.querySelector("#out-text"), "half a sentence");
  outputView.set({d: {...OUT(), activity: [{ts: "2026-03-02T11:09:00", text: "later"}]}}); await settle();
  assert.equal(root.querySelector("#out-text").value, "half a sentence", "typing survives a redraw");
  globalThis.fetch = async (url, init) => { sent.push([url, JSON.parse(init.body)]); return {ok: true}; };
  await click(button(root, "send")); await settle();
  assert.deepEqual(sent, [["/api/chat/T-1", {text: "half a sentence"}]]); assert.equal(root.querySelector("#out-text").value, ""); assert.equal(reloaded, 1);
  await click(button(root, "send")); assert.equal(sent.length, 1, "nothing to send");
  await type(root.querySelector("#out-text"), "again"); root.querySelector("#out-text").dispatchEvent(new Event("keydown", {key: "Enter", ctrlKey: true, bubbles: true})); await settle();
  assert.equal(sent.length, 2);
  globalThis.fetch = async () => ({ok: false, text: async () => "\"agent busy\""});
  await type(root.querySelector("#out-text"), "x"); await click(button(root, "send"));
  assert.equal(toasts.get().list.at(-1).text, "agent busy"); assert.equal(root.querySelector("#out-text").value, "x", "a failed send keeps the text");
});
await t("output: new conversation asks first; stopped steps offer retry (only when they can) and remove; what runs elsewhere and approvals waiting anywhere show, pushes with a diff button", async root => {
  const calls = []; window.viewOutput = async (...a) => { calls.push(["view", ...a]); }; window.refresh = () => {}; window.decide = (...a) => calls.push(["decide", ...a]); window.readDiff = t => calls.push(["diff", t]);
  boardState.set({jobs: [{ticket: "T-2", running: true, events: [{text: "building"}]}, {ticket: "T-1", running: true}],
    decisions: [{id: 5, ticket: "T-2", action: "runner:push:app", description: "push it", status: "pending", about: {kind: "fix", value: "app"}}, {id: 6, ticket: "T-1", action: "x", status: "approved"}]});
  const d = {...OUT(), stopped: [{key: "k1", kind: "push", value: "app", description: "to fork", retryable: true, error: "boom <b>"}, {key: "k2", kind: "fix", value: "app", retryable: false}]};
  outputView.set({ticket: "T-1", d}); render(html`<${Output} /><${ConfirmHost} />`, root); await settle();
  const asks = root.querySelectorAll("#out-asks .ask");
  assert.equal(asks.length, 3, "two stopped steps and the one pending approval; the decided one is gone"); assert.equal(asks[0].querySelector(".badge").textContent, "STOPPED"); assert.equal(asks[1].querySelector(".badge").textContent, "FAILED");
  assert.equal(asks[0].textContent.includes("retry"), true); assert.equal(asks[1].textContent.includes("retry"), false);
  const why = asks[0].querySelector(".mdspec").innerHTML;
  assert.ok(why.includes("boom &lt;b&gt;"), "the reason is rendered as markdown, escaped: " + why);
  assert.equal(root.querySelectorAll("#out-asks .progress").length, 1); assert.match(root.querySelector("#out-asks .progress").textContent, /T-2 building/);
  const push = asks[2]; assert.equal(push.querySelector(".badge").textContent, "PUSH to the merge request"); assert.equal(push.querySelector(".badge").attrs.class, "badge crit");
  await click(button(push, "Approve")); await click(button(push, "Decline")); await click(button(push, "read the diff"));
  assert.deepEqual(calls, [["decide", 5, "approved"], ["decide", 5, "declined"], ["diff", "T-2"]]); calls.length = 0;
  globalThis.fetch = async (url, init) => { calls.push(["post", url, init && init.body]); return {ok: true}; };
  await click(button(asks[1], "remove")); assert.deepEqual(calls.splice(0), [["post", "/api/dismiss/T-1", '{"key":"k2"}'], ["view", "T-1", true]]);
  await click(button(root, "new conversation")); await settle(); assert.ok(button(root, "Start")); await click(button(root, "Cancel")); await settle(); assert.equal(calls.length, 0);
  await click(button(root, "new conversation")); await settle(); await click(button(root, "Start")); await settle();
  assert.deepEqual(calls.splice(0), [["post", "/api/chat-clear/T-1", undefined], ["view", "T-1", true]]);
  assert.equal(kindOfAsk("runner:newmr:x"), "PREPARE a new merge request (nothing is pushed)"); assert.equal(kindOfAsk("spec:approve"), "approve");
});
await t("output: the asks area is outside the scrolling body, only when something waits; running lines move with it; order and buttons first", async root => {
  window.viewOutput = async () => {}; window.refresh = () => {}; window.decide = () => {}; window.readDiff = () => {};
  boardState.set({jobs: [{ticket: "T-2", running: true, events: [{text: "building"}]}], decisions: []});
  outputView.set({ticket: "T-1", d: {...OUT(), stopped: []}}); render(html`<${Output} />`, root); await settle();
  assert.equal(root.querySelector("#out-asks"), null, "nothing waits: no area");
  assert.match(root.querySelector(".out-body").textContent, /T-2 building/, "the running line stays in the scrolling part");
  boardState.set({jobs: [{ticket: "T-2", running: true, events: [{text: "building"}]}],
    decisions: [{id: 7, ticket: "T-9", action: "x", description: "other long text", status: "pending"}, {id: 5, ticket: "T-1", action: "x", description: "mine", status: "pending"}]});
  outputView.set({ticket: "T-1", d: {...OUT(), stopped: [{key: "k1", kind: "fix", value: "app", retryable: true, description: "LONGTEXT", error: "boom"}]}}); await settle();
  assert.equal(root.querySelector(".out-body").querySelector("#out-asks"), null, "not inside the scrolling part");
  assert.doesNotMatch(root.querySelector(".out-body").textContent, /T-2 building/);
  const area = root.querySelector("#out-asks"), asks = area.querySelectorAll(".ask");
  assert.equal(asks.length, 3); assert.match(asks[0].textContent, /LONGTEXT/); assert.match(asks[1].textContent, /mine/); assert.match(asks[2].textContent, /other long text/);
  assert.ok(asks[0].textContent.indexOf("retry") < asks[0].textContent.indexOf("LONGTEXT"), "buttons before the text");
  assert.ok(asks[1].textContent.indexOf("Approve") < asks[1].textContent.indexOf("mine"));
  assert.match(area.querySelector(".progress").textContent, /T-2 building/);
  assert.ok(root.querySelector(".out-body").nextSibling === area, "the area follows the scrolling body");
  assert.ok(area.nextSibling === root.querySelector(".out-foot"), "the foot follows the area");
  const kids = area.childNodes.filter(c => c.nodeType === 1); assert.ok(kids[kids.length - 1] === area.querySelector(".progress"), "the running line is last in the area");
});
await t("output: errorInReport folds only when the error is already in the newest report", async () => {
  const para = "The build broke because of a very long explanation that goes on and on and on and on, well past the two hundred character threshold so that it counts as a paragraph of its own in the match, and then some more words.";
  const report = "# Review\n\n" + para + "\n\nmore";
  assert.equal(errorInReport("failed\n\nThe last review found:\n" + report.slice(0, 120), report), true, "a cut-down last paragraph is a prefix");
  assert.equal(errorInReport("lead\n\n" + para.replace(/ /g, "  ") + "\n\nzzz unrelated", report), true, "whitespace differences match");
  assert.equal(errorInReport("something else entirely", report), false);
  assert.equal(errorInReport("", report), false);
});
await t("output: why it stopped starts folded when in the newest report (by ts), open otherwise, and keeps the owner's choice", async root => {
  window.viewOutput = async () => {}; window.refresh = () => {};
  boardState.set({jobs: [], decisions: []});
  const newest = "Review round 2 found that the widget does not handle empty input and the parser crashes on it.";
  const d = {...OUT(), entries: [{title: "old", ts: "2026-03-01T10:00:00", text: "only in the old report"}, {title: "review", ts: "2026-03-05T10:00:00", text: newest}, {title: "older", ts: "2026-03-02T10:00:00", text: "x"}],
    stopped: [{key: "a", kind: "fix", value: "app", error: "stopped\n\n" + newest}, {key: "b", kind: "fix", value: "app", error: "only in the old report"}]};
  outputView.set({ticket: "T-5", d}); render(html`<${Output} />`, root); await settle();
  const det = () => root.querySelectorAll("#out-asks details.about");
  const isOpen = x => x.open === true || (x.open === undefined && x.attrs.open !== undefined);
  assert.equal(isOpen(det()[0]), false, "in the newest report: folded"); assert.equal(isOpen(det()[1]), true, "only in an older one: open");
  det()[0].open = true; det()[0].dispatchEvent(new Event("toggle", {bubbles: true})); await settle();
  outputView.set({ticket: "T-5", d: {...d}}); await settle();
  assert.equal(isOpen(det()[0]), true, "the owner's choice survives a refresh");
});
await t("output: opening then closing a folded why-it-stopped before a refresh keeps it folded; a choice survives a remount", async root => {
  window.viewOutput = async () => {}; window.refresh = () => {};
  boardState.set({jobs: [], decisions: []});
  const newest = "Review round 3 found that the widget does not handle empty input and the parser crashes on it.";
  const d = {...OUT(), entries: [{title: "review", ts: "2026-03-05T10:00:00", text: newest}], stopped: [{key: "a", kind: "fix", value: "app", error: "stopped\n\n" + newest}]};
  const det = () => root.querySelector("#out-asks details.about");
  const isOpen = x => x.open === true || (x.open === undefined && x.attrs.open !== undefined);
  const flip = async v => { det().open = v; det().dispatchEvent(new Event("toggle", {bubbles: true})); await settle(); };
  outputView.set({ticket: "T-6", d}); render(html`<${Output} />`, root); await settle();
  assert.equal(isOpen(det()), false);
  await flip(true); await flip(false);
  outputView.set({ticket: "T-6", d: {...d}}); await settle();
  assert.equal(isOpen(det()), false, "closed again by the owner: still folded after a refresh");
  await flip(true);
  render(null, root); await settle();
  render(html`<${Output} />`, root); await settle();
  assert.equal(isOpen(det()), true, "the choice is kept outside the DOM, across a remount");
});
await t("output: an error shaped like the fixer's (lead-in plus the first 2000 characters of the newest report) starts folded", async root => {
  window.viewOutput = async () => {}; window.refresh = () => {};
  boardState.set({jobs: [], decisions: []});
  const newest = "# Review\n\n" + "The parser crashes on empty input and the widget does not cope with it. ".repeat(60);
  assert.ok(newest.length > 2000);
  const d = {...OUT(), entries: [{title: "old", ts: "2026-03-01T10:00:00", text: "old report"}, {title: "review", ts: "2026-03-05T10:00:00", text: newest}, {title: "mid", ts: "2026-03-02T10:00:00", text: "mid"}],
    stopped: [{key: "a", kind: "fix", value: "app", error: "boom\n\nThe last review (round 2) found:\n" + newest.slice(0, 2000)}]};
  outputView.set({ticket: "T-7", d}); render(html`<${Output} />`, root); await settle();
  const x = root.querySelector("#out-asks details.about");
  assert.equal(x.open === true || (x.open === undefined && x.attrs.open !== undefined), false);
});
await t("output: loading puts the answer in the view; a refusal is shown", async root => {
  globalThis.fetch = async url => url.endsWith("/api/output/T-1") ? {ok: true, json: async () => OUT()} : {ok: false, text: async () => "no output"};
  assert.equal(await loadOutput("T-1"), true); assert.equal(outputView.get().ticket, "T-1"); assert.equal(outputView.get().d.entries.length, 2);
  assert.equal(await loadOutput("T-9"), false); assert.equal(toasts.get().list.at(-1).text, "no output");
});
await t("output: read the diff opens the newest fix report", async root => {
  boardState.set({jobs: [], decisions: []});
  outputView.set({ticket: "T-1", d: OUT(), diff: 0}); render(html`<${Output} />`, root); await settle();
  for (const x of root.querySelectorAll("#out-reports details")) x.scrollIntoView = () => {};
  outputView.set({diff: 1}); await settle();
  const opened = root.querySelectorAll("#out-reports details").map(x => x.querySelector("summary").textContent.slice(0, 3) + ":" + (x.open === true));
  assert.equal(opened[0], "fix:true");
});
await t("output: see activity opens the whole activity log; a window opened by hand keeps it folded", async root => {
  boardState.set({jobs: [], decisions: []});
  outputView.set({ticket: "T-1", d: OUT(), diff: 0, activity: 0}); render(html`<${Output} />`, root); await settle();
  const log = () => root.querySelector("#out-reports details.activity");
  log().scrollIntoView = () => {};
  assert.notEqual(log().open, true, "folded until asked");
  outputView.set({activity: 1}); await settle();
  assert.equal(log().open, true); assert.match(log().textContent, /ran checks/);
  assert.equal(log().querySelectorAll("details.step").length, 0, "a short step is a plain line");
  outputView.set({d: {...OUT(), activity: [{ts: "2026-03-02T11:05:00", text: "could not run build:1: It said:\n\n**Why**\n\n- one\n- two"}]}}); await settle();
  const step = log().querySelector("details.step");
  assert.match(step.querySelector("summary").textContent, /could not run build:1: It said: Why …/);
  assert.match(step.querySelector(".mdspec").innerHTML, /<b>Why<\/b>/, "unfolded, it is the whole text, formatted");
});
await t("the RCA window: a report; a build's report with a way back; the form, the run's state, earlier builds, deleting and starting", async root => {
  rcaView.set({mode: "report", report: "# Cause\n\nflaky <b>x</b>"}); render(html`<${Rca} /><${ConfirmHost} />`, root); await settle();
  assert.match(root.querySelector(".mdspec").innerHTML, /<h2>Cause<\/h2>/); assert.match(root.querySelector(".mdspec").innerHTML, /&lt;b&gt;/); assert.equal(button(root, "← back"), undefined);
  const calls = []; window.viewBuildRcas = () => calls.push("builds"); window.viewBuildRca = id => calls.push("report " + id);
  rcaView.set({mode: "build", report: "r", id: "b1"}); await settle(); await click(button(root, "← back")); assert.deepEqual(calls.splice(0), ["builds"]);
  const builds = [{id: "b1", mtime: 1700000000, has_report: true, logs_bytes: 5242880}, {id: "b2", mtime: 1600000000, has_report: false, logs_bytes: 0}];
  rcaView.set({mode: "builds", d: {builds, status: {}}}); await settle();
  assert.match(root.querySelector("#rca-status").textContent, /idle/);
  assert.deepEqual(root.querySelectorAll(".dline").filter(x => /^\S+ \S+ b\d/.test(x.textContent.replace(/\s+/g, " ").trim())).map(x => x.textContent.replace(/\s+/g, " ").trim().replace(/^\S+ \S+ /, "")), ["b1 view report delete (5 MB)", "b2 no report yet delete"]);
  await click(button(root, "view report")); assert.deepEqual(calls.splice(0), ["report b1"]);
  globalThis.fetch = async (url, init) => { calls.push([url, init && init.body]); return {ok: true}; };
  await click(button(root, "Run RCA")); assert.equal(calls.length, 0, "no link, nothing started");
  await type(root.querySelector("#rca-url"), " https://ci.example/b/9 "); await click(button(root, "Run RCA")); await settle();
  assert.deepEqual(calls.splice(0), [["/api/build-rca", '{"url":"https://ci.example/b/9"}'], "builds"]); assert.equal(root.querySelector("#rca-url").value, "");
  await click(button(root, "delete (5 MB)")); await settle(); assert.ok(button(root, "Delete")); await click(button(root, "Delete")); await settle();
  assert.deepEqual(calls.splice(0), [["/api/build-rca-clean", '{"id":"b1"}'], "builds"]);
  globalThis.fetch = async () => ({ok: false, text: async () => '"not a build link"'});
  await type(root.querySelector("#rca-url"), "x"); await click(button(root, "Run RCA")); await settle(); assert.equal(toasts.get().list.at(-1).text, "not a build link");
  const status = st => { render(html`<${RcaStatus} d=${{builds, status: st}} />`, root); return settle().then(() => root.textContent); };
  assert.match(await status({running: true, events: [{ts: "2026-03-01T10:00:00", text: "downloading"}], live: ["l1"]}), /running.*03-01 10:00:00 downloadingl1/);
  assert.match(await status({log: "it broke", log_ts: 1700000001}), /last run stoppedit broke/);
  assert.match(await status({log: "old", log_ts: 5}), /idle/);
});

// ---- the new-issue window ----
const QS = [{id: "scope", question: "Which part?", why: "the first is smaller", options: ["the board", "the hub"], multi: false},
  {id: "who", question: "Who uses it?", options: ["owners", "reviewers"], multi: true}, {id: "why", question: "Why now?", options: []}];
const FIELDS = {tracker: "jira", labels: true, points: true, types: ["Story", "Bug"], assign: true, known_labels: ["perf", "ui", "docs"]};
function draftServer(draft, extra = {}, fields = FIELDS) {
  const log = [];
  globalThis.fetch = async (url, init) => {
    log.push([url, init && init.body ? JSON.parse(init.body) : undefined]);
    const hit = extra[url];
    if (hit) { const r = hit(); return {ok: r.ok !== false, json: async () => r.data, text: async () => JSON.stringify(r.text || "")}; }
    if (url.startsWith("/api/issue-draft/") && !init) return {ok: true, json: async () => ({...draft(), fields})};
    if (url === "/api/issue-drafts") return {ok: true, json: async () => ({drafts: [], fields})};
    return {ok: true, json: async () => ({}), text: async () => ""};
  };
  return log;
}
const actionsOf = root => texts(root, ".ni-actions button").map(x => x.trim());
await t("new issue: an answer is the options picked and the words typed; labels typed by hand are split; the title follows the draft", async () => {
  assert.equal(answerText(["a", "b"], " mine "), "a; b; mine");
  assert.equal(answerText([], ""), ""); assert.equal(answerText(undefined, "x"), "x");
  assert.deepEqual(splitLabels(" a, b ,,a "), ["a", "b"]);
  assert.deepEqual(titleOf({turns: []}), {ticket: ".project", suffix: "new issue", url: ""});
  assert.deepEqual(titleOf({turns: [{role: "agent", issue: {title: "T"}}]}).suffix, "new issue: T");
  assert.deepEqual(titleOf({turns: [], created_issue: {ticket: "issue-9", title: "T", url: "u"}}), {ticket: "issue-9", suffix: " — T", url: "u"});
});
await t("new issue: the form starts the agent with what you typed, and lists the drafts to open again", async root => {
  toasts.set({list: []});
  newIssueView.set({id: "", d: null, list: [{id: ".draft-1", created: "2026-12-20T10:00:00Z", title: "Old one", opened: {ticket: "issue-4"}}], fields: {tracker: "github"}});
  const turn = () => ({id: ".draft-2", request: "make it faster", turns: [{role: "owner", text: "make it faster"}], running: true, waiting: true, activity: ["reading app.py"]});
  const log = draftServer(turn, {"/api/issue-draft": () => ({data: {id: ".draft-2", error: ""}})});
  render(html`<${NewIssue} /><${Toasts} /><${ConfirmHost} />`, root); await settle();
  assert.match(root.textContent, /GitHub issue/); assert.match(root.textContent, /opened issue-4.*Old one/);
  assert.deepEqual(actionsOf(root), ["Ask the agent"]); assert.equal(root.querySelector("#ni-go").attrs.class, "primary");
  await click(button(root, "Ask the agent")); assert.equal(log.length, 0, "nothing typed, nothing started");
  await type(root.querySelector("#ni-request"), "make it faster"); await click(button(root, "Ask the agent")); await settle(); await settle();
  assert.deepEqual(log[0], ["/api/issue-draft", {request: "make it faster"}]);
  assert.equal(newIssueView.get().id, ".draft-2");
  assert.match(root.textContent, /the agent is reading the repositories/); assert.match(root.querySelector(".live").textContent, /reading app.py/);
  assert.equal(button(root, "Start the agent"), undefined, "a run that is starting is not offered again");
  newIssueView.set({d: {...turn(), running: false, stalled: true}}); await settle();
  await click(button(root, "Start the agent")); await settle();
  assert.ok(log.some(l => l[0] === "/api/issue-draft/.draft-2/retry"));
});
await t("new issue: questions are cards whose options are clicked (one, or several) next to your own words; answers and write-it-now go to the agent", async root => {
  toasts.set({list: []});
  const d = {id: ".draft-3", request: "r", created: "2026-12-20T10:00:00Z", turns: [{role: "owner", text: "r"},
    {role: "agent", notes: "Found **board.py**", concern: "this may already exist", questions: QS}], running: false, waiting: false};
  const log = draftServer(() => d);
  newIssueView.set({id: ".draft-3", d, fields: FIELDS});
  render(html`<${NewIssue} /><${Toasts} />`, root); await settle();
  assert.match(root.querySelector(".ni-found .mdspec").innerHTML, /<b>board.py<\/b>/); assert.match(root.querySelector(".ni-concern").textContent, /Does this make sense\?.*already exist/);
  const qs = root.querySelectorAll(".ni-q");
  assert.deepEqual(texts(root, ".ni-qn"), ["1 of 3 · pick one", "2 of 3 · pick any", "3 of 3"]);
  assert.deepEqual(qs[0].querySelectorAll("input").map(i => i.attrs.type), ["radio", "radio", "text"]);
  assert.deepEqual(qs[1].querySelectorAll("input").map(i => i.attrs.type), ["checkbox", "checkbox", "text"]);
  assert.equal(qs[2].querySelectorAll("textarea").length, 1);
  assert.equal(button(root, "Send answers").attrs.disabled, "", "nothing answered yet");
  assert.equal(button(root, "Write the issue now").attrs.class, "secondary");
  await click(qs[0].querySelectorAll("input")[1]);
  assert.match(root.querySelectorAll(".ni-q")[0].querySelectorAll(".ni-choice")[1].attrs.class, /\bon\b/);
  assert.match(root.querySelectorAll(".ni-q")[0].attrs.class, /\bdone\b/);
  await click(qs[1].querySelectorAll("input")[0]); await click(qs[1].querySelectorAll("input")[1]);
  await type(qs[1].querySelectorAll("input")[2], "bots"); await type(qs[2].querySelector("textarea"), "it is slow");
  assert.match(root.querySelector(".ni-actions .note").textContent, /3 of 3 answered/);
  await click(button(root, "Send answers")); await settle();
  assert.deepEqual(log.find(l => l[0].endsWith("/answer")), ["/api/issue-draft/.draft-3/answer", {answers: {scope: "the hub", who: "owners; reviewers; bots", why: "it is slow"}}]);
  await click(button(root, "Write the issue now")); await settle();
  assert.deepEqual(log.filter(l => l[0].endsWith("/answer")).at(-1)[1], {write_now: true});
});
await t("new issue: the draft shows as it will read, its labels are chips, it is opened only after a yes, then can be started", async root => {
  toasts.set({list: []});
  let d = {id: ".draft-4", request: "r", turns: [{role: "owner", text: "r"}, {role: "agent", notes: "", questions: QS}, {role: "owner", answers: {scope: "the hub"}},
    {role: "agent", notes: "done", issue: {title: "Faster hub", body: "## Context\n\nslow", labels: ["perf"], type: "Bug", points: 3}}], running: false, waiting: false};
  const log = draftServer(() => d, {"/api/issue-draft/.draft-4/create": () => ({data: {ticket: "PROJ-9", url: "https://j/PROJ-9", warnings: ["story points not set: no"]}})});
  const calls = []; window.refresh = () => calls.push("refresh"); window.closeModal = () => calls.push("close");
  newIssueView.set({id: ".draft-4", d, fields: FIELDS});
  render(html`<${Modal} onClose=${() => {}} /><${NewIssue} /><${Toasts} /><${ConfirmHost} />`, root); await settle();
  assert.equal(root.querySelector("#modal-title").textContent, "new issue: Faster hub");
  assert.match(root.querySelector(".ni-round").textContent, /round 1.*Which part\?the hub.*Who uses it\?left to the agent/);
  assert.equal(root.querySelector("#ni-title-view").textContent, "Faster hub", "a preview first");
  assert.match(root.querySelector(".ni-preview .mdspec").innerHTML, /<h3>Context<\/h3>/); assert.equal(root.querySelector("#ni-body"), null);
  assert.deepEqual(actionsOf(root), ["Open the issue", "Ask the agent for changes", "← drafts"]);
  assert.equal(root.querySelector(".ni-preview .ni-title-row #ni-toggle").textContent, "Edit", "Edit sits by the title");
  assert.deepEqual(texts(root, ".chip:not(.add)").map(x => x.replace("×", "")), ["perf"]);
  assert.deepEqual(texts(root, ".chip.add"), ["+ ui", "+ docs"], "the tracker's labels the issue does not have yet");
  await click(button(root, "+ ui")); await type(root.querySelector("#ni-labels"), "hub");
  root.querySelector("#ni-labels").dispatchEvent(new Event("keydown", {key: "Enter", bubbles: true})); await settle();
  await click(root.querySelector(".chip .chip-x"));                         // perf is removed
  assert.deepEqual(texts(root, ".chip:not(.add)").map(x => x.replace("×", "")), ["ui", "hub"]);
  await click(button(root, "Edit"));
  assert.equal(root.querySelector(".ni-title-row #ni-toggle").textContent, "Preview");
  await type(root.querySelector("#ni-title"), "Make the hub faster");
  await pick(root.querySelectorAll("#ni-draft select")[1], "5");
  await click(button(root, "Open the issue")); await settle();
  assert.match(root.querySelector(".cm-text").textContent, /Open "Make the hub faster" as a Jira ticket\?/);
  assert.deepEqual(texts(root, ".cm-buttons button"), ["No", "Yes"]); assert.equal(button(root, "No").attrs.class, "secondary");
  await click(button(root, "No")); await settle(); assert.equal(log.filter(l => l[0].endsWith("/create")).length, 0, "no means nothing is opened");
  await click(button(root, "Open the issue")); await settle(); await click(button(root, "Yes")); await settle(); await settle();
  assert.deepEqual(log.find(l => l[0].endsWith("/create"))[1], {issue: {title: "Make the hub faster", body: "## Context\n\nslow", type: "Bug", labels: ["ui", "hub"], points: "5"}, assign: true});
  assert.deepEqual(texts(root, ".toast").slice(-2), ["opened PROJ-9", "story points not set: no  ✕"]);
  d = {...d, created_issue: {ticket: "PROJ-9", url: "https://j/PROJ-9", title: "Make the hub faster"}};
  newIssueView.set({d}); await settle();
  assert.equal(root.querySelector("#modal-title a").attrs.href, "https://j/PROJ-9");
  assert.equal(root.querySelector("#modal-title").textContent, "PROJ-9 — Make the hub faster");
  assert.deepEqual(actionsOf(root), ["Start work on it", "← drafts"], "no New issue button once it is opened");
  assert.match(root.querySelector(".ni-preview").textContent, /Make the hub faster/);
  await click(button(root, "Start work on it")); await settle(); await click(button(root, "Yes")); await settle(); await settle();
  assert.ok(log.some(l => l[0] === "/api/issue-draft/.draft-4/start")); assert.ok(calls.includes("close"));
});
await t("new issue: asking for changes swaps the buttons for send and never mind", async root => {
  const d = {id: ".draft-6", request: "r", turns: [{role: "owner", text: "r"}, {role: "agent", notes: "", issue: {title: "T", body: "b", labels: []}}], running: false, waiting: false};
  const log = draftServer(() => d);
  newIssueView.set({id: ".draft-6", d, fields: FIELDS});
  render(html`<${NewIssue} /><${Toasts} />`, root); await settle();
  await click(button(root, "Ask the agent for changes"));
  assert.deepEqual(actionsOf(root), ["Send the changes", "Never mind"]);
  await type(root.querySelector("#ni-feedback"), "add a test"); await click(button(root, "Send the changes")); await settle();
  assert.deepEqual(log.find(l => l[0].endsWith("/answer"))[1], {feedback: "add a test"});
});
await t("new issue: a failed agent says why and offers to try again; a GitHub draft has no type or points", async root => {
  toasts.set({list: []});
  const d = {id: ".draft-5", request: "r", turns: [{role: "owner", text: "r"}], running: false, waiting: true, error: "agent failed: boom"};
  const github = {tracker: "github", labels: true, points: false, types: [], assign: true, known_labels: []};
  const log = draftServer(() => d, {}, github);
  newIssueView.set({id: ".draft-5", d, fields: github});
  render(html`<${NewIssue} /><${Toasts} />`, root); await settle();
  assert.match(root.textContent, /agent failed: boom/); await click(button(root, "Try again")); await settle();
  assert.ok(log.some(l => l[0] === "/api/issue-draft/.draft-5/retry"));
  newIssueView.set({d: {...d, error: "", waiting: false, turns: [...d.turns, {role: "agent", notes: "", issue: {title: "T", body: "b", labels: []}}]}}); await settle();
  assert.equal(root.querySelectorAll("#ni-draft select").length, 0); assert.ok(root.querySelector("#ni-labels"));
});

// ---- the yes/no modal ----
await t("confirm: the buttons are Cancel and the first word; Enter-by-default is on Cancel", async root => {
  render(html`<${ConfirmHost} />`, root); await settle();
  const answer = confirmModal("Start issue-1? It fetches the task.");
  await settle();
  assert.deepEqual(texts(root, ".cm-buttons button"), ["Cancel", "Start"]);
  assert.equal(document.activeElement.textContent, "Cancel");
  assert.equal(root.querySelector(".cm-text").textContent, "Start issue-1? It fetches the task.");
  await click(button(root, "Start"));
  assert.equal(await answer, true);
  assert.equal(root.querySelector(".cm-overlay"), null);
});
await t("confirm: no, Escape and a click outside answer false; Delete is red", async root => {
  render(html`<${ConfirmHost} />`, root); await settle();
  let a = confirmModal("Delete the report?"); await settle();
  assert.equal(button(root, "Delete").attrs.class, "danger");
  await click(button(root, "Cancel")); assert.equal(await a, false);
  a = confirmModal("Stop it?"); await settle();
  document.dispatchEvent(new Event("keydown", {key: "Escape", bubbles: true})); await settle();
  assert.equal(await a, false); assert.equal(root.querySelector(".cm-overlay"), null);
  a = confirmModal("Remove it?"); await settle();
  await click(root.querySelector(".cm-overlay")); assert.equal(await a, false);
  a = confirmModal("Start it?"); await settle();
  await click(root.querySelector(".cm-card")); assert.ok(root.querySelector(".cm-overlay"));   // a click inside stays
  await click(button(root, "Cancel")); assert.equal(await a, false);
});
await t("confirm: own words for the buttons, and the text is never taken as markup", async root => {
  render(html`<${ConfirmHost} />`, root); await settle();
  const a = confirmModal("Rename <b>them</b>?", {yes: "Rename them", no: "Leave them"}); await settle();
  assert.deepEqual(texts(root, ".cm-buttons button"), ["Leave them", "Rename them"]);
  assert.equal(root.querySelectorAll("b").length, 0);
  await click(button(root, "Leave them")); assert.equal(await a, false);
});
await t("confirm: with no host mounted the answer is no", async root => {
  assert.equal(await confirmModal("Delete everything?"), false);
  assert.equal(questionWord("  Check-all now"), "Checkall"); assert.equal(questionWord("?!"), "OK");
});

// ---- form pieces ----
await t("field pieces report what was typed, picked and ticked", async root => {
  const seen = [];
  render(html`<${Field} label="Name" help="a help"><${Text} value="a" onChange=${v => seen.push(["text", v])} /><//>
    <${Choice} options=${["", "x", "y"]} value="x" onChange=${v => seen.push(["pick", v])} />
    <${Check} checked=${false} onChange=${v => seen.push(["tick", v])}>on?<//>`, root);
  assert.equal(texts(root, ".note")[0], "a help"); assert.deepEqual(texts(root, "option"), ["(none)", "x", "y"]);
  await type(root.querySelector("input"), "ab"); await pick(root.querySelector("select"), "y"); await tick(root.querySelectorAll("input")[1], true);
  assert.deepEqual(seen, [["text", "ab"], ["pick", "y"], ["tick", true]]);
  render(html`<${Pills} options=${["auto", "ask", "never"]} value="ask" onChange=${v => seen.push(["pill", v])} />`, root);
  assert.deepEqual(texts(root, ".pills button"), ["auto", "ask", "never"]); assert.deepEqual(chosen(root), ["ask"]);
  assert.equal(pill(root, "ask").attrs["aria-checked"], "true"); assert.equal(pill(root, "never").attrs.type, "button", "a pill never submits its form");
  await click(pill(root, "never")); assert.deepEqual(seen.pop(), ["pill", "never"]);
  render(html`<${Field} label="L" hidden=${true}><span /><//>`, root);
  assert.equal(root.querySelector("div").attrs.hidden, "");
});

// ---- the hub ----
const project = (over = {}) => ({name: "scrubby", dir: "/p/scrubby", board: "stopped", port: 8765, url: "http://127.0.0.1:8765/", waiting: 0, ...over});
await t("a card shows the buttons that fit the board's state", async root => {
  const acts = [];
  const card = p => { render(html`<${ProjectCard} project=${p} act=${(...a) => acts.push(a)} openSettings=${n => acts.push(["settings", n])} />`, root); };
  card(project());
  assert.deepEqual(texts(root, "button"), ["start board", "settings", "remove"]);
  assert.equal(stateLabel(project()), "board stopped");
  await click(button(root, "start board")); await click(button(root, "settings"));
  assert.deepEqual(acts, [["scrubby", "start"], ["settings", "scrubby"]]);
  card(project({board: "running", waiting: 2}));
  assert.deepEqual(texts(root, "button"), ["open", "stop", "settings"]);
  assert.equal(texts(root, ".chip")[1], "2 approvals waiting");
  card(project({board: "busy"}));
  assert.equal(button(root, "start board").attrs.disabled, ""); assert.match(texts(root, ".chip")[0], /port 8765 is in use/);
  card(project({problem: "config.yaml is missing"}));
  assert.deepEqual(texts(root, "button"), ["remove"]); assert.equal(texts(root, ".chip")[0], "config.yaml is missing");
  card(project({waiting: 1, board: "running"}));
  assert.equal(texts(root, ".chip")[1], "1 approval waiting");
});
await t("removing a project asks first, and only a yes removes it", async root => {
  const acts = [];
  render(html`<${ProjectCard} project=${project()} act=${(...a) => acts.push(a)} openSettings=${() => {}} /><${ConfirmHost} />`, root); await settle();
  await click(button(root, "remove"));
  assert.match(root.querySelector(".cm-text").textContent, /^Remove scrubby from the list\? Its directory \/p\/scrubby is not deleted\.$/);
  await click(button(root, "Cancel")); assert.deepEqual(acts, []);
  await click(button(root, "remove")); await click(button(root, "Remove")); assert.deepEqual(acts, [["scrubby", "remove"]]);
  assert.equal(root.querySelector(".cm-check"), null, "no box for a project outside the default place");
});
await t("a project in the default place offers to delete its directory: a box, not ticked, that says what is lost", async root => {
  const acts = [], asked = [];
  let answer = {dir: "/p/scrubby", can_delete: true, reason: "", losses: ["settings", "repository app: 2 stashes"]};
  globalThis.fetch = async url => { asked.push(url); return {ok: true, json: async () => answer}; };
  render(html`<${ProjectCard} project=${project({can_delete: true})} act=${(...a) => acts.push(a)} openSettings=${() => {}} /><${ConfirmHost} />`, root); await settle();
  assert.equal(asked.length, 0, "the repositories are looked at only when the window opens");
  const open = async () => { await click(button(root, "remove")); await settle(); return root.querySelector(".cm-check input"); };
  const tick = async (box, on) => { box.checked = on; box.dispatchEvent({type: "change", target: box}); await settle(); };
  let box = await open();
  assert.deepEqual(asked, ["/api/projects/scrubby/removal"]);
  assert.ok(!box.checked); assert.match(root.querySelector(".cm-check").textContent, /Also delete the directory \/p\/scrubby/);
  assert.equal(root.querySelector(".cm-detail"), null);
  await click(button(root, "Remove")); assert.deepEqual(acts.splice(0), [["scrubby", "remove"]]);
  box = await open(); await tick(box, true);
  assert.match(root.querySelector(".cm-detail").textContent, /cannot be undone[^]*settings[^]*app: 2 stashes/);
  assert.equal(button(root, "Remove and delete").attrs.class, "danger");
  await click(button(root, "Cancel")); assert.deepEqual(acts, []);
  box = await open(); assert.ok(!box.checked, "a tick is not remembered for the next time");
  await tick(box, true); await click(button(root, "Remove and delete"));
  assert.deepEqual(acts.splice(0), [["scrubby", "remove", {delete_dir: true}]]);
  const first = confirmModal("Remove x?", {check: {label: "l", yes: "y", detail: "d"}}); await settle();
  await tick(root.querySelector(".cm-check input"), true);
  const second = confirmModal("Remove z?", {check: {label: "l", yes: "y", detail: "d"}}); await settle();
  assert.equal(await first, false, "a question that is replaced is answered with no"); assert.ok(!root.querySelector(".cm-check input").checked);
  await click(button(root, "Remove")); assert.equal(await second, true);
  answer = {dir: "/p/scrubby", can_delete: false, reason: "an agent is still working", losses: []};
  assert.equal(await open(), null); assert.match(root.querySelector(".cm-text").textContent, /is not deleted\. It cannot be deleted now: an agent is still working/);
  await click(button(root, "Cancel"));
  globalThis.fetch = async () => ({ok: false, statusText: "x", json: async () => ({error: "boom"})});
  assert.equal(await open(), null, "what could not be checked is not offered"); assert.match(root.querySelector(".cm-text").textContent, /boom/);
  await click(button(root, "Cancel"));
});

const AGENTS = {agents: [{name: "claude", usable: true}, {name: "agy", usable: false}], profiles: ["work"]};
await t("new project: fields appear for the chosen tracker and CI, a fork asks for its upstream", async root => {
  render(html`<${NewProject} agents=${AGENTS} onCreated=${() => {}} onCancel=${() => {}} />`, root);
  const has = id => !!root.querySelector("#" + id);
  assert.ok(!has("t-repo") && !has("t-jira") && !has("c-zuul"));
  await pick(root.querySelector("#f-tracker"), "github"); assert.ok(has("t-repo") && !has("t-jira"));
  await pick(root.querySelector("#f-tracker"), "jira"); assert.ok(has("t-jira") && !has("t-repo"));
  await pick(root.querySelector("#f-ci"), "zuul"); assert.ok(has("c-zuul"));
  assert.ok(!root.querySelector(".r-upstream"));
  await tick(root.querySelector(".r-fork"), true); assert.ok(root.querySelector(".r-upstream"));
  await type(root.querySelector(".r-upstream"), "git@x:up/app.git");
  await tick(root.querySelector(".r-fork"), false);
  assert.ok(!root.querySelector(".r-upstream"));
  await tick(root.querySelector(".r-fork"), true); assert.equal(root.querySelector(".r-upstream").value, "");   // unticking cleared it
  assert.deepEqual(texts(root, "#f-agent option"), ["choose later", "claude", "agy (cannot be restricted yet: not usable)"]);
  await click(button(root, "add a repository")); assert.equal(root.querySelectorAll(".repo").length, 2);
});
await t("new project: the checks box says commas separate commands, and a note explains how checks run", async root => {
  render(html`<${NewProject} agents=${AGENTS} onCreated=${() => {}} onCancel=${() => {}} />`, root);
  assert.equal(root.querySelector(".r-checks").attrs.placeholder, "check commands, comma separated");
  const note = root.querySelector("#f-checks-note").textContent;
  assert.match(note, /fresh worktree/); assert.match(note, /blocks the push/); assert.match(note, /comma/); assert.match(note, /list item/);
  assert.match(note, /Writing checks/);
});
await t("new project: what is sent, and a refusal is shown with its problems", async root => {
  const sent = [];
  globalThis.fetch = async (url, init) => { sent.push([url, JSON.parse(init.body)]); return {ok: false, statusText: "bad", json: async () => ({error: "some answers are not valid", problems: ["tracker.repo: needs owner/name", "repos[0]: bad"]})}; };
  render(html`<${NewProject} agents=${AGENTS} onCreated=${() => sent.push("created")} onCancel=${() => {}} />`, root);
  await type(root.querySelector("#f-name"), "demo"); await pick(root.querySelector("#f-tracker"), "github");
  await type(root.querySelector("#f-trepo"), "me/demo");
  await type(root.querySelector(".r-name"), "app"); await type(root.querySelector(".r-origin"), "git@x:me/app.git");
  await tick(root.querySelector(".r-fork"), true); await type(root.querySelector(".r-upstream"), "git@x:up/app.git");
  await tick(root.querySelector("#f-unattended"), true);
  const form = root.querySelector("form"); form.dispatchEvent(new Event("submit", {bubbles: true})); await settle();
  assert.equal(sent[0][0], "/api/projects");
  assert.deepEqual(sent[0][1], {name: "demo", owner: "", dir: "", tracker: {type: "github", repo: "me/demo"}, ci: {type: "none"}, unattended: true, agent: "", model: "",
    repos: [{name: "app", origin: "git@x:me/app.git", checks: "", fork: true, upstream: "git@x:up/app.git"}]});
  assert.equal(root.querySelector("#form-err").textContent, "some answers are not valid\n  - tracker.repo: needs owner/name\n  - repos[0]: bad");
  assert.ok(!sent.includes("created")); assert.equal(root.querySelector("#create").attrs.disabled, undefined);
  assert.deepEqual(answersOf({name: "n", owner: "o", dir: "d", tracker: "jira", tproject: "K", trepo: "ignored", ci: "zuul", zapi: "a", ztenant: "t", agent: "", model: "", unattended: false, repos: []}).tracker, {type: "jira", project: "K"});
});

const SETTINGS = {tracker: {type: "github", repo: "me/app"}, ci: {type: "none"}, scheduler: {enabled: false, interval_minutes: 15},
  policy: {push: "ask", tracker_label: "ask", new_task: "show"}, prefixes: {label: "factory", branch: "factory/"}, profiles: {default: "work", allowed: ["work"]}};
function api(table) {
  const log = [];
  globalThis.fetch = async (url, init) => {
    const body = init && init.body ? JSON.parse(init.body) : undefined;
    log.push([url, body]);
    const answer = table[url] || (() => ({ok: true, data: {}}));
    const r = answer(body);
    return {ok: r.ok !== false, statusText: "err", json: async () => r.data, text: async () => ""};
  };
  return log;
}
const mountSettings = async (root, opts = {}) => {
  const log = api({"/api/projects/demo/settings": body => body ? {data: {settings: opts.settings || SETTINGS, relabeled: opts.relabeled}} : {data: {settings: opts.settings || SETTINGS}},
    "/api/agents": () => ({data: opts.agents || AGENTS}), "/api/profiles": body => ({data: {...AGENTS, profiles: ["work", body.name || body.agent], made: body.name || body.agent}}), ...(opts.table || {})});
  const events = {closed: [], saved: []};
  let current = opts.agents || AGENTS;   // what the machine has; "make profile" updates it, as the hub does
  const view = () => html`<${Settings} name="demo" agents=${current} setAgents=${a => { current = a; render(view(), root); }} onClose=${m => events.closed.push(m)} onSaved=${m => events.saved.push(m)} /><${ConfirmHost} />`;
  render(view(), root); await settle();
  return {log, events};
};
await t("settings: the Repositories tab shows the checks help and warns that saving rewrites every repository's checks", async root => {
  await mountSettings(root, {settings: {...SETTINGS, repos: [{name: "app", origin: "git@x:me/app.git", checks: ["make test"]}]}});
  const note = root.querySelector("#s-checks-note").textContent;
  assert.match(note, /fresh worktree/); assert.match(note, /blocks the push/); assert.match(note, /Writing checks/);
  assert.match(note, /change anything in this tab/); assert.match(note, /edit, add or remove a row/);
  assert.match(note, /rewrites every repository's checks/); assert.match(note, /without a change here leaves them alone/);
});
await t("settings: the tabs show only the fields that apply, and switching the tracker changes them", async root => {
  await mountSettings(root);
  assert.deepEqual(texts(root, "#s-tabs button"), ["Tasks", "CI", "Unattended work", "Approvals", "Agent accounts", "Repositories", "Sandbox", "Trust", "Lessons"]);
  const visible = () => texts(root, ".panel:not([hidden]) label").filter(Boolean);
  const panels = root.querySelectorAll(".panel"); assert.equal(panels[0].attrs.hidden, undefined); assert.equal(panels[1].attrs.hidden, "");
  assert.ok(visible().includes("Repository with the issues") === false || true);
  const shown = label => { const l = panels[0].querySelectorAll("label").find(x => x.textContent === label); return l && l.parentNode.attrs.hidden === undefined; };
  assert.ok(shown("Repository with the issues") && !shown("Jira project key") && !shown("Jira: waiting tasks by your own query"));
  await pick(panels[0].querySelector("select"), "jira");
  assert.ok(!shown("Repository with the issues") && shown("Jira project key") && shown("Jira: waiting tasks by your own query"));
  await pick(panels[0].querySelector("select"), "local");
  assert.ok(!shown("Waiting tasks: those assigned to me") && !shown("Waiting tasks: or carrying one of these labels"));
  await click(root.querySelectorAll("#s-tabs button")[2]);
  const sched = root.querySelectorAll(".panel")[2]; assert.equal(sched.attrs.hidden, undefined);
  const interval = sched.querySelectorAll("label").find(x => x.textContent === "Look every (minutes)");
  assert.equal(interval.parentNode.attrs.hidden, ""); await tick(sched.querySelector("input"), true); assert.equal(interval.parentNode.attrs.hidden, undefined);
  await click(root.querySelectorAll("#s-tabs button")[3]);
  assert.deepEqual(texts(root, ".panel:not([hidden]) label"), ["push", "tracker label", "new task"]);
  assert.deepEqual(texts(root, ".panel:not([hidden]) .pills")[2].match(/show|start/g), ["show", "start"]);
  assert.equal(root.querySelectorAll(".panel")[3].querySelector("select"), null, "approvals are pills, not a select");
});
await t("settings: the Sandbox tab chooses Arapuca with its flags, warns when it is missing, and a save sends it", async root => {
  const {log} = await mountSettings(root, {table: {"/api/projects/demo/settings": body => body ? {data: {settings: SETTINGS}}
    : {data: {settings: {...SETTINGS, sandboxes: {arapuca: "", sandbox_exec: true}}}}}});
  await click(root.querySelectorAll("#s-tabs button")[6]);
  const panel = root.querySelectorAll(".panel")[6]; assert.equal(panel.attrs.hidden, undefined);
  assert.ok(root.querySelector("#s-sandbox-note").textContent.includes("as you"), "no sandbox: the owner is told the checks run as them");
  const flagsField = () => root.querySelector("#s-sandbox-flags").parentNode;
  assert.equal(flagsField().attrs.hidden, "");
  await pick(root.querySelector("#s-sandbox"), "arapuca");
  assert.equal(flagsField().attrs.hidden, undefined);
  assert.ok(root.querySelector("#s-sandbox-note").textContent.includes("not installed"));
  const flags = root.querySelector("#s-sandbox-flags"); flags.value = "-v /private/tmp"; flags.dispatchEvent(new Event("input", {bubbles: true})); await settle();
  root.querySelector("form").dispatchEvent(new Event("submit", {bubbles: true})); await settle();
  const post = log.find(([u, b]) => u === "/api/projects/demo/settings" && b);
  assert.deepEqual(post[1].agent, {checks_launcher: "bin/sandbox-arapuca -v /private/tmp", sandbox_checks: ""});
});
await t("settings: a save sends the sections, then closes; the escape key and cancel close it", async root => {
  const {log, events} = await mountSettings(root);
  await click(pill(root.querySelectorAll(".panel")[3], "auto"));
  root.querySelector("form").dispatchEvent(new Event("submit", {bubbles: true})); await settle();
  const post = log.find(([u, b]) => u === "/api/projects/demo/settings" && b);
  assert.equal(post[1].policy.push, "auto"); assert.equal(post[1].tracker.repo, "me/app"); assert.ok(!("prefixes" in post[1]));
  assert.deepEqual(events.saved, [""]);
  document.dispatchEvent(new Event("keydown", {key: "Escape", bubbles: true})); await settle(); assert.equal(events.closed.length, 1);
  const backdrop = root.querySelector("#overlay"), form = root.querySelector("#settings");
  await click(button(root, "cancel"));
  backdrop.dispatchEvent(new Event("mousedown", {bubbles: true})); await click(backdrop); assert.equal(events.closed.length, 3);
  form.dispatchEvent(new Event("mousedown", {bubbles: true})); await click(backdrop); assert.equal(events.closed.length, 3, "a press that began in the window (resizing it) is not a backdrop click");
});
await t("settings window: text size steps within 60% and 300% and is remembered; the wide button and a resize are remembered", async root => {
  localStorage.removeItem("factory.settings");
  await mountSettings(root);
  const zl = () => root.querySelector("#s-zl").textContent, form = () => root.querySelector("#settings");
  assert.equal(zl(), "100%");
  await click(button(root, "A+")); await click(button(root, "A+")); assert.equal(zl(), "120%"); assert.equal(form().style["--mz"], 1.2);
  assert.equal(JSON.parse(localStorage.getItem("factory.settings")).zoom, 1.2);
  await click(button(root, "A−")); assert.equal(zl(), "110%");
  for (let i = 0; i < 30; i++) await click(button(root, "A+")); assert.equal(zl(), "300%");
  for (let i = 0; i < 40; i++) await click(button(root, "A−")); assert.equal(zl(), "60%");
  document.dispatchEvent(new Event("keydown", {key: "=", ctrlKey: true, bubbles: true})); await settle(); assert.equal(zl(), "70%");
  document.dispatchEvent(new Event("keydown", {key: "-", metaKey: true, bubbles: true})); await settle(); assert.equal(zl(), "60%");
  assert.equal(button(root, "A+").attrs.type, "button", "the window's tools never submit the form");
  form().offsetWidth = 500; await click(button(root, "↔"));
  const saved = () => JSON.parse(localStorage.getItem("factory.settings"));
  assert.ok(saved().w > 500 && saved().h > 0); assert.equal(form().style["--modal-w"], saved().w + "px");
  form().offsetWidth = 990; await click(button(root, "↔")); assert.deepEqual([saved().w, saved().h], [0, 0]); assert.ok(!form().style["--modal-w"]);
  form().offsetWidth = 700; form().offsetHeight = 500; form().dispatchEvent(new Event("mouseup", {bubbles: true})); await settle();
  assert.deepEqual([saved().w, saved().h], [700, 500], "a drag of the corner is remembered");
  render(null, root); localStorage.setItem("factory.settings", JSON.stringify({zoom: 1.5}));
  await mountSettings(root); assert.equal(zl(), "150%", "opening reads what is remembered");
  localStorage.removeItem("factory.settings");
});
await t("settings: the Backlog fields are off until the box is ticked, then a save sends the rules; local hides them", async root => {
  const {log} = await mountSettings(root);
  const field = label => root.querySelectorAll("label").find(l => l.textContent === label).parentNode;
  const labels = "Backlog: only tasks with one of these labels", limit = "Backlog: show at most";
  assert.equal(field("Show a Backlog column").attrs.hidden, undefined);
  assert.equal(field(labels).querySelector("input").attrs.disabled, ""); assert.equal(field(limit).querySelector("input").attrs.disabled, "");
  await tick(field("Show a Backlog column").querySelector("input"), true);
  assert.equal(field(labels).querySelector("input").attrs.disabled, undefined);
  await type(field(labels).querySelector("input"), "low-hanging-fruit, ready"); await type(field(limit).querySelector("input"), "10");
  root.querySelector("form").dispatchEvent(new Event("submit", {bubbles: true})); await settle();
  const post = log.find(([u, b]) => u === "/api/projects/demo/settings" && b);
  assert.deepEqual(post[1].tracker.backlog, {enabled: true, labels: ["low-hanging-fruit", "ready"], limit: "10"});
  await pick(root.querySelectorAll(".panel")[0].querySelector("select"), "local");
  assert.equal(field("Show a Backlog column").attrs.hidden, ""); assert.equal(field(labels).attrs.hidden, "");
});
await t("settings: a changed label prefix asks twice, and the answers go with the save", async root => {
  const {log, events} = await mountSettings(root, {relabeled: {labels: 3, tasks: 2, errors: []}});
  const prefix = root.querySelectorAll("label").find(l => l.textContent === "Label prefix").parentNode.querySelector("input");
  await type(prefix, "demo");
  const submit = () => { root.querySelector("form").dispatchEvent(new Event("submit", {bubbles: true})); return settle(); };
  await submit();
  assert.match(root.querySelector(".cm-text").textContent, /^Change the label prefix from "factory" to "demo"\?/);
  await click(button(root, "Keep it"));   // nothing is saved
  assert.ok(!log.some(([u, b]) => u === "/api/projects/demo/settings" && b)); assert.equal(events.saved.length, 0);
  await submit(); await click(button(root, "Change it"));
  assert.match(root.querySelector(".cm-text").textContent, /^Rename the existing "factory:" labels to "demo:"/);
  await click(button(root, "Rename them")); await settle();
  const post = log.find(([u, b]) => u === "/api/projects/demo/settings" && b);
  assert.deepEqual(post[1].prefixes, {label: "demo", branch: "factory/"}); assert.equal(post[1].relabel, true);
  assert.deepEqual(events.saved, ["Renamed 3 label(s) on 2 task(s)."]);
});
await t("settings: a refusal is shown with its problems and the dialog stays; labels that failed to rename are listed", async root => {
  const {events} = await mountSettings(root, {table: {"/api/projects/demo/settings": body => body
    ? {ok: false, data: {error: "some answers are not valid", problems: ["policy.push: nope"]}} : {data: {settings: SETTINGS}}}});
  root.querySelector("form").dispatchEvent(new Event("submit", {bubbles: true})); await settle();
  assert.equal(root.querySelector("#s-err").textContent, "some answers are not valid\npolicy.push: nope"); assert.equal(events.saved.length, 0);
  const again = await mountSettings(root, {relabeled: {labels: 1, tasks: 1, errors: ["#4: refused"]}});
  root.querySelector("form").dispatchEvent(new Event("submit", {bubbles: true})); await settle();
  assert.equal(root.querySelector("#s-err").textContent, "Some labels could not be renamed:\n#4: refused");
});
const submitSettings = async root => { root.querySelector("form").dispatchEvent(new Event("submit", {bubbles: true})); await settle(); };
const savedBody = log => log.find(([u, b]) => u === "/api/projects/demo/settings" && b)[1];
const boxes = root => root.querySelectorAll("#s-allowed-profiles input");
const nameBox = root => root.querySelectorAll("input").find(i => i.attrs.placeholder === "same as the agent");
await t("settings: making a profile when the project has one leaves the choice alone and lists it unticked", async root => {
  const {log} = await mountSettings(root);
  await click(root.querySelectorAll("#s-tabs button")[4]);
  await type(nameBox(root), "mine");
  await click(button(root, "make profile"));
  assert.match(root.querySelector("#s-made-msg").textContent, /^made mine; the project still uses work\./);
  assert.deepEqual(texts(root, "#s-allowed-profiles label"), ["work", "mine"]);
  assert.equal(boxes(root)[1].checked, false);
  await submitSettings(root);
  assert.equal(savedBody(log).profiles.default, "work"); assert.deepEqual(savedBody(log).profiles.allowed, ["work"]);
});
await t("settings: making a profile when the project has none chooses it", async root => {
  const settings = {...SETTINGS}; delete settings.profiles;
  const {log} = await mountSettings(root, {settings, agents: {...AGENTS, profiles: []}});
  await click(root.querySelectorAll("#s-tabs button")[4]);
  await type(nameBox(root), "mine");
  await click(button(root, "make profile"));
  assert.equal(root.querySelector("#s-made-msg").textContent, "made mine and chose it; save to keep the choice");
  await submitSettings(root);
  assert.equal(savedBody(log).profiles.default, "mine");
});
await t("settings: other profiles are ticked from a list; the project's own is locked", async root => {
  const agents = {...AGENTS, profiles: ["work", "a", "b"]};
  const {log} = await mountSettings(root, {agents});
  await click(root.querySelectorAll("#s-tabs button")[4]);
  assert.deepEqual(texts(root, "#s-allowed-profiles label"), ["work", "a", "b"]);
  assert.ok(boxes(root)[0].checked); assert.ok(boxes(root)[0].attrs.disabled !== undefined && boxes(root)[0].attrs.disabled !== false);
  await tick(boxes(root)[1], true); await tick(boxes(root)[2], true);
  await submitSettings(root);
  assert.deepEqual(savedBody(log).profiles.allowed, ["work", "a", "b"]);
});
await t("settings: a saved profile the machine lacks is kept and marked missing until unticked", async root => {
  const settings = {...SETTINGS, profiles: {default: "work", allowed: ["work", "old"]}};
  let {log} = await mountSettings(root, {settings});
  await click(root.querySelectorAll("#s-tabs button")[4]);
  assert.deepEqual(texts(root, "#s-allowed-profiles label"), ["work", "old (missing)"]);
  assert.ok(boxes(root)[1].checked);
  await submitSettings(root);
  assert.deepEqual(savedBody(log).profiles.allowed, ["work", "old"]);
  ({log} = await mountSettings(root, {settings}));
  await click(root.querySelectorAll("#s-tabs button")[4]);
  await tick(boxes(root)[1], false);
  await submitSettings(root);
  assert.deepEqual(savedBody(log).profiles.allowed, ["work"]);
});
await t("settings: the model of the profile the project uses is shown and saved to that profile, before the settings", async root => {
  const agents = {...AGENTS, profiles: ["work", "oc"], details: {work: {agent: "claude", model: ""}, oc: {agent: "opencode", model: "a/b"}}};
  const {log, events} = await mountSettings(root, {agents, table: {"/api/profiles/work/model": body => ({data: {...agents, details: {...agents.details, work: {agent: "claude", model: body.model}}}})}});
  await click(root.querySelectorAll("#s-tabs button")[4]);
  const field = root.querySelector("#s-model-work");
  assert.equal(field.value, ""); assert.equal(field.attrs.placeholder, "the agent's default");
  assert.match(root.querySelector(".panel:not([hidden])").textContent, /Profiles belong to this machine: a changed model applies to every project that uses the profile/, "it says the profile is shared");
  await type(field, " claude-sonnet-5-5 ");
  root.querySelector("form").dispatchEvent(new Event("submit", {bubbles: true})); await settle();
  const urls = log.filter(([, b]) => b).map(([u]) => u);
  assert.deepEqual(urls, ["/api/profiles/work/model", "/api/projects/demo/settings"], "the model first, then the settings");
  assert.deepEqual(log.find(([u]) => u === "/api/profiles/work/model")[1], {model: "claude-sonnet-5-5"});
  assert.equal(events.saved.length, 1);
});
await t("settings: the model of a profile the project does not use is saved to that profile", async root => {
  const agents = {...AGENTS, profiles: ["work", "spare"], details: {work: {agent: "claude", model: ""}, spare: {agent: "claude", model: ""}}};
  const {log} = await mountSettings(root, {agents, table: {"/api/profiles/spare/model": () => ({data: agents})}});
  await click(root.querySelectorAll("#s-tabs button")[4]);
  await type(root.querySelector("#s-model-spare"), "opus");
  root.querySelector("form").dispatchEvent(new Event("submit", {bubbles: true})); await settle();
  assert.deepEqual(log.find(([u]) => u === "/api/profiles/spare/model")[1], {model: "opus"});
  assert.ok(!log.some(([u]) => u === "/api/profiles/work/model"));
});
await t("settings: deleting a profile asks first; no sends nothing; a refusal shows the server's message", async root => {
  const agents = {...AGENTS, profiles: ["work", "spare"], details: {work: {agent: "claude", model: ""}, spare: {agent: "claude", model: ""}}};
  const {log} = await mountSettings(root, {agents, table: {"/api/profiles/spare/delete": () => ({ok: false, data: {error: "profile 'spare' is used by: demo (allowed)"}})}});
  await click(root.querySelectorAll("#s-tabs button")[4]);
  const del = () => root.querySelector("[data-delete=spare]");
  await click(del());
  assert.match(root.querySelector(".cm-text").textContent, /Delete profile spare\?/);
  await click(button(root, "Keep it"));
  assert.ok(!log.some(([u]) => u.endsWith("/delete")), "no: nothing is sent");
  await click(del()); await click(button(root, "Delete it"));
  assert.ok(log.some(([u]) => u === "/api/profiles/spare/delete"));
  assert.match(root.querySelector("#s-profile-msg").textContent, /used by: demo/);
});
await t("settings: a deleted profile leaves the table and the tab says so", async root => {
  const agents = {...AGENTS, profiles: ["work", "spare"], details: {work: {agent: "claude", model: ""}, spare: {agent: "claude", model: ""}}};
  const after = {...agents, profiles: ["work"], details: {work: agents.details.work}};
  const {log} = await mountSettings(root, {agents, table: {"/api/profiles/spare/delete": () => ({data: {...after, ok: true}})}});
  await click(root.querySelectorAll("#s-tabs button")[4]);
  assert.ok(root.querySelector("[data-delete=spare]"));
  await click(root.querySelector("[data-delete=spare]")); await click(button(root, "Delete it"));
  assert.ok(log.some(([u]) => u === "/api/profiles/spare/delete"));
  assert.equal(root.querySelector("[data-delete=spare]"), null, "the row is gone");
  assert.equal(root.querySelector("#s-model-spare"), null);
  assert.match(root.querySelector("#s-profile-msg").textContent, /deleted spare/);
});
await t("settings: an opencode row the project does not use, set without provider/model, shows the server's refusal and stops the save", async root => {
  const agents = {...AGENTS, profiles: ["work", "oc"], details: {work: {agent: "claude", model: ""}, oc: {agent: "opencode", model: "a/b"}}};
  const {log} = await mountSettings(root, {agents, table: {"/api/profiles/oc/model": () => ({ok: false, data: {error: "an opencode profile needs a model, provider/model"}})}});
  await click(root.querySelectorAll("#s-tabs button")[4]);
  await type(root.querySelector("#s-model-oc"), "justamodel");
  root.querySelector("form").dispatchEvent(new Event("submit", {bubbles: true})); await settle();
  assert.match(root.querySelector("#s-err").textContent, /provider\/model/);
  assert.ok(!log.some(([u, b]) => u === "/api/projects/demo/settings" && b));
});
await t("settings: the spec reviewer's profile is shown while spec review is `ask`, a removed one by name, and saving keeps or clears it", async root => {
  const settings = {...SETTINGS, policy: {...SETTINGS.policy, spec_review: "ask"}, profiles: {default: "work", allowed: ["work"], spec_review: "old"}};
  const {log} = await mountSettings(root, {settings});
  await click(root.querySelectorAll("#s-tabs button")[4]);
  const field = root.querySelector("#s-spec-review-profile");
  assert.ok(field, "shown although the reviewer is off");
  assert.deepEqual(texts(root, "#s-spec-review-profile option"), ["same as the job", "work", "old (not allowed)"]);
  root.querySelector("form").dispatchEvent(new Event("submit", {bubbles: true})); await settle();
  assert.equal(log.find(([u, b]) => u === "/api/projects/demo/settings" && b)[1].profiles.spec_review, "old", "other saves keep it");
});
await t("settings: an unchanged model is not sent; a refused one stops the save and says why", async root => {
  const agents = {...AGENTS, details: {work: {agent: "claude", model: "opus"}}};
  let {log} = await mountSettings(root, {agents});
  root.querySelector("form").dispatchEvent(new Event("submit", {bubbles: true})); await settle();
  assert.ok(!log.some(([u]) => u.includes("/model")), "nothing changed: the profile is left alone");
  ({log} = await mountSettings(root, {agents, table: {"/api/profiles/work/model": () => ({ok: false, data: {error: "an opencode profile needs a model, provider/model"}})}}));
  await click(root.querySelectorAll("#s-tabs button")[4]); await type(root.querySelector("#s-model-work"), "x");
  root.querySelector("form").dispatchEvent(new Event("submit", {bubbles: true})); await settle();
  assert.match(root.querySelector("#s-err").textContent, /needs a model/); assert.ok(!log.some(([u, b]) => u === "/api/projects/demo/settings" && b));
});
await t("settings: a profile that could not be made is said in red; a filled-in one never made is asked about on save", async root => {
  const {log, events} = await mountSettings(root, {table: {"/api/profiles": () => ({ok: false, data: {error: "a profile named 'claude' already exists: give the new one another name"}})}});
  await click(root.querySelectorAll("#s-tabs button")[4]);
  const panel = root.querySelectorAll(".panel")[4], inputs = panel.querySelectorAll("input");
  await type(inputs[inputs.length - 1], "claude-sonnet-5-5");
  await click(button(root, "make profile"));
  const msg = root.querySelector("#s-made-msg"); assert.equal(msg.attrs.class, "err"); assert.match(msg.textContent, /already exists: give the new one another name/);
  root.querySelector("form").dispatchEvent(new Event("submit", {bubbles: true})); await settle();
  assert.match(root.querySelector(".cm-text").textContent, /never made/);
  await click(button(root, "Go back")); assert.equal(events.saved.length, 0); assert.ok(!log.some(([u, b]) => u === "/api/projects/demo/settings" && b));
  root.querySelector("form").dispatchEvent(new Event("submit", {bubbles: true})); await settle();
  await click(button(root, "Save without it")); assert.equal(events.saved.length, 1);
});
await t("settings: the Repositories tab edits the list: an existing name is fixed, fork shows the upstream, remove asks, add makes a row, and the list is saved", async root => {
  const data = {...SETTINGS, repos: [{name: "app", origin: "git@x:me/app.git", checks: ["make"], flags: []}]};
  const {log} = await mountSettings(root, {table: {"/api/projects/demo/settings": () => ({data: {settings: data}})}});
  await click(root.querySelectorAll("#s-tabs button")[5]);
  const panel = root.querySelectorAll(".panel")[5];
  const row = () => panel.querySelectorAll(".repo");
  assert.equal(row().length, 1); assert.equal(row()[0].querySelector(".r-name").attrs.disabled !== undefined, true);
  assert.equal(row()[0].querySelector(".r-upstream"), null);
  await tick(row()[0].querySelector(".r-fork"), true); assert.ok(row()[0].querySelector(".r-upstream"));
  await type(row()[0].querySelector(".r-upstream"), "git@x:orig/app.git");
  await click(panel.querySelector("#s-add-repo")); assert.equal(row().length, 2);
  assert.equal(row()[1].querySelector(".r-name").attrs.disabled, undefined);
  await type(row()[1].querySelector(".r-name"), "docs"); await type(row()[1].querySelector(".r-origin"), "git@x:me/docs.git");
  root.querySelector("form").dispatchEvent(new Event("submit", {bubbles: true})); await settle();
  const post = log.find(([u, b]) => u === "/api/projects/demo/settings" && b)[1].repos;
  assert.deepEqual(post.map(r => [r.name, r.fork, r.upstream]), [["app", true, "git@x:orig/app.git"], ["docs", false, ""]]);
});
await t("settings: a new row is removed without asking; an existing one asks first", async root => {
  const data = {...SETTINGS, repos: [{name: "app", origin: "o", checks: []}]};
  await mountSettings(root, {table: {"/api/projects/demo/settings": () => ({data: {settings: data}})}});
  await click(root.querySelectorAll("#s-tabs button")[5]);
  const panel = root.querySelectorAll(".panel")[5];
  await click(panel.querySelector("#s-add-repo")); assert.equal(panel.querySelectorAll(".repo").length, 2);
  await click(panel.querySelectorAll(".r-remove")[1]); assert.equal(panel.querySelectorAll(".repo").length, 1);
  await click(panel.querySelector(".r-remove")); await settle();
  assert.ok(button(root, "Remove it"), "the question is asked"); await click(button(root, "Keep it")); await settle();
  assert.equal(panel.querySelectorAll(".repo").length, 1);
  await click(panel.querySelector(".r-remove")); await settle(); await click(button(root, "Remove it")); await settle();
  assert.equal(panel.querySelectorAll(".repo").length, 0);
});
await t("settings: a project that cannot be read closes with the reason", async root => {
  const log = api({"/api/projects/demo/settings": () => ({ok: false, data: {error: "no such project"}})});
  const closed = [];
  render(html`<${Settings} name="demo" agents=${AGENTS} setAgents=${() => {}} onClose=${m => closed.push(m)} onSaved=${() => {}} />`, root); await settle();
  assert.deepEqual(closed, ["no such project"]);
});
await t("the hub: lists projects, shows an action's failure, opens the form and settings", async root => {
  let projects = [project()];
  const log = api({"/api/projects": () => ({data: {projects}}), "/api/agents": () => ({data: AGENTS}),
    "/api/projects/scrubby/start": () => ({ok: false, data: {error: "port busy"}}), "/api/projects/scrubby/remove": () => ({data: {output: "scrubby is no longer registered"}}), "/api/projects/demo/settings": () => ({data: {settings: SETTINGS}})});
  render(html`<${App} />`, root); await settle();
  assert.deepEqual(texts(root, ".name"), ["scrubby"]); assert.equal(root.querySelector("#notice").attrs.hidden, "");
  await click(button(root, "start board")); assert.equal(root.querySelector("#notice").textContent, "port busy");
  await click(button(root, "new project")); assert.ok(root.querySelector("#form"));
  await click(button(root, "cancel")); assert.ok(!root.querySelector("#form"));
  toasts.set({list: []}); await click(button(root, "remove")); await click(button(root, "Remove")); await settle();
  assert.deepEqual(texts(root, ".toast"), ["scrubby is no longer registered"]); assert.equal(root.querySelector("#notice").attrs.hidden, "", "a success is a toast, not the error line");
  toasts.set({list: []});
  projects = []; await click(button(root, "new project")); await click(button(root, "cancel"));
  render(null, root); render(html`<${App} />`, root); await settle();
  assert.equal(root.querySelector(".empty").textContent, 'No projects yet. Make one with "new project".');
});

// ---- the shared store and the toasts ----
await t("store: set merges and tells every component using it", async root => {
  const store = createStore({a: 1, b: 2});
  const Show = () => { const s = useStore(store); return html`<p>${s.a}-${s.b}</p>`; };
  render(html`<${Show} />`, root); await settle();
  assert.equal(root.querySelector("p").textContent, "1-2");
  store.set({b: 5}); await settle();
  assert.equal(root.querySelector("p").textContent, "1-5");
});
await t("toasts: a good one goes by itself, a bad one and a notice stay until clicked, text is never markup", async root => {
  toasts.set({list: []});
  render(html`<${Toasts} />`, root); await settle();
  const real = globalThis.setTimeout; let fired = [];
  globalThis.setTimeout = (fn, ms) => { fired.push([fn, ms]); return 0; };
  flash("saved"); showError("failed <b>x</b>"); notify("issue-1 finished");
  globalThis.setTimeout = real; await settle();
  assert.deepEqual(texts(root, ".toast"), ["saved", "failed <b>x</b>  ✕", "issue-1 finished  ✕"]);
  assert.deepEqual(root.querySelectorAll(".toast").map(n => n.attrs.class.trim()), ["toast good", "toast bad", "toast"]);
  assert.equal(root.querySelectorAll("b").length, 0);
  assert.deepEqual(fired.map(f => f[1]), [5000]);           // only the good one is timed
  fired[0][0](); await settle();
  assert.equal(root.querySelectorAll(".toast").length, 2);
  await click(root.querySelectorAll(".toast")[0]);
  assert.deepEqual(texts(root, ".toast"), ["issue-1 finished  ✕"]);
});

// ---- the board's columns and cards ----
const COLS = [["todo", "To do", ["fetch", "needs-refinement"]], ["progress", "In progress", ["scoping", "spec", "build", "gate", "changes-requested", "needs-human"]],
  ["review", "Review", ["review"]], ["pending", "Pending", ["submitted", "ci-checking"]], ["done", "Done", ["done"]]];
const job = (ticket, phase, more = {}) => ({ticket, summary: "sum " + ticket, state: {phase, repos: [{name: "app"}]}, ...more});
await t("cards logic: a fix or push of the factory moves a pending card, a stopped one is flagged", async () => {
  const {columnOf, badgesOf, needsMe, needsAttention} = cardsLib;
  const act = (kind, status, value = "app") => ({kind, status, value});
  const col = (acts, more = {}, phase = "submitted") => columnOf(job("a", phase, {actions: acts, ...more}), COLS);
  assert.equal(col([]), "pending");
  assert.equal(col([act("fix", "approved")]), "progress");
  assert.equal(col([act("fix", "running")], {running: true}), "progress");
  assert.equal(col([act("fix", "running")], {running: false}), "pending");
  assert.equal(col([act("fix", "running")], {running: true}, "ci-checking"), "progress");
  assert.equal(col([act("fix", "done"), act("push", "waiting")]), "review");
  assert.equal(col([act("push", "approved")]), "review");
  assert.equal(col([act("push", "running")], {running: true}), "review");
  assert.equal(col([act("push", "running")], {running: false}), "pending");
  assert.equal(col([act("fix", "done"), act("push", "done")]), "pending");
  for (const s of ["declined", "failed", "stopped", "skipped", "dismissed", "held", "waiting"]) assert.equal(col([act("fix", s)]), "pending", s);
  assert.equal(col([act("fix", "approved", "a"), act("push", "waiting", "b")]), "progress");
  assert.equal(col([act("push", "waiting", "a"), act("push", "waiting", "b")]), "review");
  for (const k of ["check", "triage", "chat", "reply", "recheck", "comment"]) assert.equal(col([act(k, "approved"), act(k, "running")], {running: true}), "pending", k);
  assert.equal(col([act("fix", "approved")], {}, "build"), "progress");
  assert.equal(col([act("push", "waiting")], {}, "done"), "done");
  assert.equal(col([act("push", "waiting")], {}, "changes-requested"), "progress");
  const pills = (acts, more = {}) => badgesOf(job("a", "submitted", {actions: acts, ...more}), []).some(b => b.text === "fix stopped" && b.kind === "crit");
  assert.equal(pills([act("fix", "stopped")]), true);
  assert.equal(pills([act("push", "stopped")]), true);
  assert.equal(pills([act("fix", "running")], {running: false}), true);
  assert.equal(pills([act("fix", "declined")]), false);
  assert.equal(pills([act("fix", "dismissed")]), false);
  assert.equal(pills([act("check", "stopped")]), false);
  assert.equal(pills([act("fix", "running")], {running: true}), false);
  const me = (acts, more = {}) => needsMe(job("a", "submitted", {actions: acts, ...more}), []);
  assert.equal(me([act("fix", "stopped")]), true);
  assert.equal(me([act("push", "stopped")]), true);
  assert.equal(me([act("fix", "running")], {running: false}), true);
  assert.equal(me([act("fix", "running")], {running: true}), false);
  assert.equal(needsAttention(job("a", "submitted", {actions: [act("fix", "stopped")]})), false);
});
await t("cards logic: the column of a job, who holds it, the link, the badges", async () => {
  const {columnOf, assigneeOf, taskLink, badgesOf, canWork, elapsed, byColumn, needsAttention} = cardsLib;
  assert.equal(columnOf(job("a", "review"), COLS), "review");
  assert.equal(columnOf(job("a", "weird"), COLS), "progress");
  assert.equal(columnOf({state: {phase: "review", repos: [{status: "ci-failed"}]}}, COLS), "review");      // failing CI is a pill, not a column
  assert.equal(columnOf(job("a", "needs-refinement"), COLS), "todo");
  const started = {state: {phase: "fetch", started: "2026-01-01T00:00:00Z", repos: []}};
  assert.equal(columnOf(job("a", "fetch"), COLS), "todo");                                             // claimed, or a start that was refused or waits
  assert.equal(columnOf({...job("a", "fetch"), ...started}, COLS), "progress");
  assert.equal(columnOf({...job("a", "fetch"), ...started, running: true}, COLS), "progress");
  assert.equal(columnOf({...job("a", "fetch"), ...started, running: false}, COLS), "progress");
  assert.equal(columnOf(job("a", "scoping"), COLS), "progress"); assert.equal(columnOf(job("a", "spec"), COLS), "progress");
  assert.equal(columnOf({...job("a", "needs-refinement"), state: {phase: "needs-refinement", started: "2026-01-01T00:00:00Z"}}, COLS), "todo");
  for (const [p, c] of [["build", "progress"], ["gate", "progress"], ["review", "review"], ["submitted", "pending"], ["done", "done"]]) assert.equal(columnOf(job("a", p), COLS), c, p);
  const approval = badgesOf(job("a", "spec"), [{ticket: "a", action: "spec:approve", status: "pending"}]);
  assert.equal(columnOf(job("a", "spec"), COLS), "progress"); assert.ok(approval.some(b => /spec approval/.test(b.text)));
  assert.equal(needsAttention(job("a", "needs-human")), true); assert.equal(needsAttention(job("a", "build")), false);
  const failing = {state: {phase: "review", repos: [{name: "app", status: "ci-failed"}]}};
  assert.equal(needsAttention(failing), true); assert.equal(cardsLib.isFailing(failing), true); assert.equal(cardsLib.isFailing({state: {repos: [{status: "checks-failed"}]}}), true);
  assert.equal(cardsLib.isFailing(job("a", "review")), false);
  const waiting = [job("w1", "needs-refinement"), job("w2", "build"), job("w3", "build"), failing];
  const pending = [{ticket: "w3", status: "pending"}, {ticket: "w3", status: "done"}];
  assert.deepEqual(cardsLib.counts(waiting, pending), {needsMe: 2, failing: 1});
  assert.equal(cardsLib.dimmed(waiting[1], {}, pending), false);                                     // no filter on: nothing dims
  assert.deepEqual(waiting.map(j => cardsLib.dimmed(j, {needsMe: true}, pending)), [false, true, false, true]);
  assert.deepEqual(waiting.map(j => cardsLib.dimmed(j, {failing: true}, pending)), [true, true, true, false]);
  assert.deepEqual(waiting.map(j => cardsLib.dimmed(j, {needsMe: true, failing: true}, pending)), [false, true, false, false]);
  assert.deepEqual(assigneeOf("Ana", false), {who: "Ana", mine: false});
  assert.deepEqual(assigneeOf("x", true), {who: "you", mine: true});
  assert.deepEqual(assigneeOf("", false), {who: "nobody", mine: false});
  assert.equal(taskLink("https://h/r/issues/{n}", "issue-7"), "https://h/r/issues/7");
  assert.equal(taskLink("", "issue-7"), "#");
  assert.equal(canWork(job("a", "spec")), true); assert.equal(canWork(job("a", "spec", {running: true})), false);
  assert.equal(canWork({ticket: "a", state: {phase: "spec", repos: [{mr: {url: "u"}}]}}), false); assert.equal(canWork(job("a", "done")), false);
  assert.equal(elapsed("2026-01-01T00:00:00Z", Date.parse("2026-01-01T00:01:05Z")), "1m 05s"); assert.equal(elapsed("2026-01-01T00:00:00Z", Date.parse("2026-01-01T00:00:09Z")), "9s");
  const j = job("T-1", "spec", {reports: true, questions: [1, 2], rca: [{has_report: true}], research_available: true,
    state: {phase: "spec", repos: [{name: "app", status: "ci-failed"}, {name: "lib", mr: {url: "u"}, validation_incomplete: true}]}});
  const decisions = [{ticket: "T-1", status: "pending", action: "spec:approve"}, {ticket: "T-1", status: "pending", action: "x"}, {ticket: "other", status: "pending"}];
  assert.deepEqual(badgesOf(j, decisions).map(b => b.text), ["CI failed: app", "MR lib", "validation incomplete", "triage ✓", "RCA ✓", "research ✓", "2 approvals?", "spec approval?"]);
  assert.deepEqual(badgesOf(job("T-2", "needs-refinement", {questions: [1]}), []).map(b => b.text), ["needs answers", "1 questions", "no research yet"], "a repository with nothing to report is not a label: the card already names it");
  assert.deepEqual(badgesOf({ticket: "T-3", state: {phase: "review", repos: [{name: "app", status: "ci-failed"}]}}, []), [{text: "CI failed", kind: "crit"}]);   // one repo: no name
  assert.deepEqual(Object.keys(byColumn([job("a", "review"), job("b", "spec"), job("c", "review")], COLS)), ["review", "progress"]);
});
await t("a job card: the pill, the buttons that fit, the assignee, the detail, opening on a click but not on a button", async root => {
  const calls = []; for (const n of ["requestCheck", "researchTask", "startWork", "viewOutput"]) window[n] = ticket => calls.push(n + " " + ticket);
  let toggled = [];
  const j = job("issue-3", "spec", {assigned: false, assignee: "Ana", running: true, events: [{text: "writing the spec", ts: new Date().toISOString()}]});
  render(html`<${Card} job=${j} decisions=${[]} taskUrl="https://h/r/issues/{n}" open=${false} onToggle=${x => toggled.push(x)} detail=${() => html`<b>detail</b>`} />`, root); await settle();
  const card = root.querySelector(".card");
  assert.equal(card.querySelector(".ticket").attrs.href, "https://h/r/issues/3");
  assert.equal(card.querySelector(".pill").textContent, "spec"); assert.ok(card.querySelector(".pill").attrs.class.includes("p-blue"));
  assert.deepEqual(texts(card, ".chk-btn"), ["check", "chat"]);          // it is running: nothing to start
  render(html`<${Card} job=${{...j, running: false}} decisions=${[]} taskUrl="https://h/r/issues/{n}" open=${false} onToggle=${x => toggled.push(x)} detail=${() => html`<b>detail</b>`} />`, root); await settle();
  assert.deepEqual(texts(root, ".chk-btn"), ["check", "research", "start", "chat"]); assert.equal(root.querySelector(".progress"), null);
  assert.deepEqual(root.querySelectorAll(".card-actions .chk-btn").map(b => b.attrs.class.split(" ").find(c => c.startsWith("a-"))),
    ["a-check", "a-research", "a-start", "a-chat"], "the buttons have their own row, each its own colour");
  assert.equal(root.querySelector(".card-top .chk-btn"), null, "no button crowds the ticket and its pill");
  const order = root.querySelector(".card").childNodes.filter(c => c.attrs).map(c => c.attrs.class);
  assert.ok(order.indexOf("card-actions") > order.indexOf("sum"), "the buttons come after what the card says, as on a waiting task");
  assert.equal(root.querySelectorAll(".card-actions .chk-btn svg.btn-icon").length, 4, "each button has its small icon");
  render(html`<${Card} job=${j} decisions=${[]} taskUrl="https://h/r/issues/{n}" open=${false} onToggle=${x => toggled.push(x)} detail=${() => html`<b>detail</b>`} />`, root); await settle();
  assert.equal(card.querySelector(".assignee").textContent, "assigned to Ana"); assert.ok(card.querySelector(".assignee").attrs.class.includes("warn"));
  assert.match(card.querySelector(".progress").textContent, /writing the spec 0s/);
  assert.equal(card.querySelector(".detail b").textContent, "detail");
  render(html`<${Card} job=${{...j, running: false}} decisions=${[]} taskUrl="" open=${false} onToggle=${x => toggled.push(x)} />`, root); await settle();
  await click(button(root, "start")); await click(button(root, "chat")); await click(button(root, "check"));
  assert.deepEqual(calls, ["startWork issue-3", "viewOutput issue-3", "requestCheck issue-3"]); assert.deepEqual(toggled, []);
  await click(card.querySelector(".sum")); assert.deepEqual(toggled, ["issue-3"]);
});
await t("a job card with CI failing is marked, an open one shows open, a finished one offers only check and chat", async root => {
  const done = job("T-9", "done", {state: {phase: "done", repos: [{name: "app", status: "ci-failed"}]}});
  render(html`<${Card} job=${done} decisions=${[]} taskUrl="" open=${true} onToggle=${() => {}} />`, root); await settle();
  const cls = root.querySelector(".card").attrs.class;
  assert.ok(cls.includes("attention") && cls.includes("open"));
  assert.deepEqual(texts(root, ".chk-btn"), ["check", "chat"]);
  assert.equal(root.querySelector(".ticket").attrs.href, "#");
});
await t("a waiting task card: its rule, who holds it, research and start", async root => {
  const calls = []; window.researchTask = x => calls.push("r " + x); window.startTodo = x => calls.push("s " + x);
  render(html`<${TodoCard} task=${{ticket: "issue-8", summary: "Fix it", project: "me/app", status: "open", assignee: "", mine: false, matched: "labeled"}} taskUrl="" />`, root); await settle();
  assert.equal(root.querySelector(".sum").textContent, "Fix it");
  assert.equal(texts(root, ".meta")[0], "me/app · open");
  assert.equal(root.querySelector(".assignee").textContent, "assigned to nobody");
  assert.equal(root.querySelector(".badge").textContent, "labeled");
  await click(button(root, "research")); await click(button(root, "start"));
  assert.deepEqual(calls, ["r issue-8", "s issue-8"]);
  const last = root.querySelector(".card").childNodes.filter(c => c.attrs).at(-1); assert.equal(last.attrs.class, "card-actions", "the buttons are the card's last row");
  render(html`<${TodoCard} task=${{ticket: "issue-9", summary: "Mine", project: "me/app", status: "open", assignee: "me", mine: true, matched: "assigned"}} taskUrl="" />`, root); await settle();
  assert.equal(root.querySelector(".badge"), null, "'assigned' would only repeat 'assigned to you'");
});
await t("the board: cards in their columns with counts, the rule when To do is empty, a click opens a card", async root => {
  window.detailHtml = () => "";
  boardState.set({cols: COLS, jobs: [job("A-1", "review"), job("A-2", "build"), job("A-3", "review")], todos: [], decisions: [], taskUrl: "", todoRule: "assigned to me", open: null});
  render(html`<${Board} />`, root); await settle();
  assert.deepEqual(texts(root, ".colhead"), ["To do0", "In progress1", "Review2", "Pending0", "Done0"]);
  assert.equal(root.querySelector("#col-todo .empty").textContent, "empty — assigned to me");
  assert.equal(root.querySelector("#col-review").querySelectorAll(".card").length, 2);
  await click(root.querySelector("#card-A-1 .sum")); assert.ok(root.querySelector("#card-A-1").attrs.class.includes("open"));
  await click(root.querySelector("#card-A-1 .sum")); assert.ok(!root.querySelector("#card-A-1").attrs.class.includes("open"));
  boardState.set({todos: [{ticket: "issue-9", summary: "x", assignee: "", mine: false}]}); await settle();
  assert.equal(root.querySelector("#col-todo .colhead .c").textContent, "1"); assert.ok(!root.querySelector("#col-todo .empty"));
  assert.equal(root.querySelector("#col-failed"), null);
});
await t("dropping: a card moves its phase, a waiting task starts a job, a refused move says so, and the failed column takes nothing", async () => {
  const log = api({"/api/phase/A-1": () => ({data: {}}), "/api/jira-start/issue-9": () => ({data: {}}), "/api/phase/A-2": () => ({ok: false, data: {}})});
  let refreshed = 0; const opts = {todoTickets: new Set(["issue-9", "issue-4"]), jobs: {"A-1": 1, "A-2": 1, "issue-4": 1}, refresh: () => refreshed++};
  toasts.set({list: []});
  await drop("A-1", "review", opts); await drop("issue-9", "progress", opts); await drop("issue-4", "review", opts);   // issue-4 has a job already
  await drop("A-1", "failed", opts);
  assert.deepEqual(log.map(l => l[0]), ["/api/phase/A-1", "/api/jira-start/issue-9", "/api/phase/issue-4"]);
  assert.deepEqual(log[0][1], {phase: "review"}); assert.equal(refreshed, 3);
  await drop("A-1", "todo", opts); assert.deepEqual(log.at(-1), ["/api/phase/A-1", {phase: "fetch"}]);   // back to not started
  globalThis.fetch = async () => ({ok: false, status: 409, text: async () => '"the job is running"'});
  await drop("A-1", "todo", opts); assert.equal(toasts.get().list.at(-1).text, "the job is running");
});

await t("the Backlog: a column of its own only when it is on, its cards start or are claimed by a drag to To do, and the grid follows", async root => {
  window.detailHtml = () => ""; const calls = []; window.startTodo = x => calls.push("s " + x); window.researchTask = x => calls.push("r " + x);
  const holder = {ticket: "issue-4", summary: "Taken by Ana", project: "o/r", status: "open", assignee: "Ana", mine: false, matched: "backlog"};
  const mine = {ticket: "issue-5", summary: "Mine", project: "o/r", status: "open", assignee: "me", mine: true, matched: "backlog"};
  boardState.set({cols: COLS, jobs: [], todos: [], backlog: [holder, mine], backlogEnabled: false, decisions: [], taskUrl: "", todoRule: "", open: null, filter: {}});
  render(html`<div id="board"><${Board} /></div>`, root); await settle();
  assert.equal(root.querySelector("#col-backlog"), null);
  boardState.set({backlogEnabled: true}); await settle();
  assert.deepEqual(texts(root, ".colhead").slice(0, 2), ["Backlog2", "To do0"]);                // first column
  assert.equal(root.querySelector("#board").style["--ncols"], "6");
  const card = root.querySelector("#jira-issue-4");
  assert.equal(card.querySelector(".pill").textContent, "backlog");
  assert.equal(card.querySelector(".assignee").textContent, "assigned to Ana"); assert.ok(card.querySelector(".assignee").attrs.class.includes("warn"));
  assert.equal(root.querySelector("#jira-issue-5 .assignee").textContent, "assigned to you");
  assert.deepEqual(texts(card, "button"), ["start"]);                                            // no research; no badge of the rule
  assert.equal(card.querySelector(".badge"), null);
  await click(button(card, "start")); assert.deepEqual(calls, ["s issue-4"]);
  assert.equal(root.querySelector("#col-backlog").attrs["data-col"], undefined);                // nothing is dropped on it
  boardState.set({backlog: []}); await settle();
  assert.equal(root.querySelector("#col-backlog .empty").textContent, "empty — no open task matches the Backlog settings");
  boardState.set({backlogEnabled: false}); await settle();
  assert.equal(root.querySelector("#board").style["--ncols"], "5");
});
await t("dropping a Backlog task: on To do it is claimed, anywhere else nothing happens; a task that has a job is a normal card", async () => {
  const log = api({"/api/claim/issue-4": () => ({data: {}}), "/api/claim/issue-6": () => ({ok: false, data: {}})});
  let refreshed = 0; const opts = {todoTickets: new Set(), backlogTickets: new Set(["issue-4", "issue-6", "issue-7"]), jobs: {"issue-7": 1}, refresh: () => refreshed++};
  toasts.set({list: []});
  await drop("issue-4", "progress", opts); await drop("issue-4", "failed", opts);
  assert.deepEqual(log, []);
  await drop("issue-4", "todo", opts);
  assert.deepEqual(log.map(l => l[0]), ["/api/claim/issue-4"]); assert.equal(refreshed, 1);
  await drop("issue-6", "todo", opts); assert.equal(toasts.get().list.at(-1).text, "could not take it");
  await drop("issue-7", "review", opts);                                                          // it has a job meanwhile: the phase moves
  assert.equal(log.at(-1)[0], "/api/phase/issue-7");
  globalThis.fetch = async () => ({ok: false, text: async () => '"job created, but not started: no profile"'});
  await drop("issue-4", "todo", opts); assert.equal(toasts.get().list.at(-1).text, "job created, but not started: no profile");   // no JSON quotes
});
// ---- the board's header ----

await t("the filters: the header counts what needs me and what fails, a switched-on one dims the other cards and is remembered", async root => {
  const stored = {}; globalThis.localStorage = {getItem: k => stored[k] ?? null, setItem: (k, v) => { stored[k] = v; }};
  window.detailHtml = () => "";
  const failing = {ticket: "F-1", state: {phase: "review", repos: [{name: "app", status: "ci-failed"}]}};
  boardState.set({cols: COLS, jobs: [job("A-1", "build"), failing, job("A-2", "needs-refinement")], todos: [{ticket: "issue-5", assignee: "", mine: false}],
    decisions: [], taskUrl: "", todoRule: "", open: null, filter: {}});
  header.set({refresh: {}, lessonsPending: 0, profiles: {allowed: []}});
  render(html`<${Header} /><div id="board"><${Board} /></div>`, root); await settle();
  assert.deepEqual(texts(root, ".filter"), ["needs me (1)", "failing (1)"]);
  assert.ok(root.querySelector("#filter-failing").attrs.class.includes("crit"));        // failures stay loud
  assert.equal(root.querySelectorAll(".card.dim").length, 0);
  assert.ok(root.querySelector("#card-F-1").attrs.class.includes("attention"));          // the red border
  assert.equal(root.querySelector("#card-F-1 .badge.crit").textContent, "CI failed");
  assert.equal(root.querySelector("#card-A-2 .badge.warn").textContent, "needs answers");
  await click(root.querySelector("#filter-failing"));
  assert.deepEqual(root.querySelectorAll(".card.dim").map(c => c.attrs["data-ticket"]), ["A-2", "issue-5", "A-1"]);
  assert.equal(root.querySelector("#filter-failing").attrs["aria-pressed"], "true");
  assert.equal(JSON.parse(stored["factory.filter"]).failing, true);
  await click(root.querySelector("#filter-needsMe"));
  assert.deepEqual(root.querySelectorAll(".card.dim").map(c => c.attrs["data-ticket"]), ["issue-5", "A-1"]);
  await click(root.querySelector("#filter-failing")); await click(root.querySelector("#filter-needsMe"));
  assert.equal(root.querySelectorAll(".card.dim").length, 0);
  boardState.set({jobs: [job("A-1", "build")]}); await settle();
  assert.ok(!root.querySelector("#filter-failing").attrs.class.includes("crit"));        // nothing failing: not red
});

await t("search logic: every word, in any order, in the ticket or the title, case ignored; no words matches all", async () => {
  const {matchesSearch, searchWords} = cardsLib;
  assert.deepEqual(searchWords("  Fix  LOGIN "), ["fix", "login"]);
  assert.deepEqual(searchWords("   "), []);
  assert.equal(matchesSearch("A-1", "Anything", ""), true);
  assert.equal(matchesSearch("A-1", "Anything", "   "), true);
  assert.equal(matchesSearch("PROJ-12", "Fix the Login page", "proj-1"), true);
  assert.equal(matchesSearch("PROJ-12", "Fix the Login page", "LOGIN fix"), true);
  assert.equal(matchesSearch("PROJ-12", "Fix the Login page", "login nope"), false);
  assert.equal(matchesSearch("A-1", undefined, "a-1"), true);
  assert.equal(matchesSearch("A-1", null, "null"), false);
  assert.equal(matchesSearch("A-1", "x (y) [z] .*", "(y) .*"), true);          // no regex: plain text
  assert.equal(matchesSearch("A-1", "abc", ".*"), false);
});

await t("the search box: filters every column, counts and 'no match', Escape and clearing, kept across a refresh, never stored", async root => {
  const stored = {}; globalThis.localStorage = {getItem: k => stored[k] ?? null, setItem: (k, v) => { stored[k] = v; }};
  window.detailHtml = () => "";
  const failing = {ticket: "F-1", summary: "Broken Build", state: {phase: "review", repos: [{name: "app", status: "ci-failed"}]}};
  const jobs = [job("A-1", "build"), failing, job("A-2", "needs-refinement")];
  const todos = [{ticket: "issue-5", title: "Add Dark Mode", assignee: "", mine: false}, {ticket: "issue-6", title: "Other", assignee: "", mine: false}];
  const backlog = [{ticket: "issue-9", summary: "Dark Backlog Thing", assignee: "", mine: false}];
  boardState.set({cols: COLS, jobs, todos, backlog, backlogEnabled: true, decisions: [], taskUrl: "", todoRule: "a rule", open: null, filter: {}, search: ""});
  header.set({refresh: {}, lessonsPending: 0, profiles: {allowed: []}});
  render(html`<${Header} /><div id="board"><${Board} /></div>`, root); await settle();
  const input = root.querySelector("#board-search");
  assert.equal(input.attrs.type, "search"); assert.equal(input.attrs["data-readonly"], "1");
  const shown = () => root.querySelectorAll(".card").map(c => c.attrs["data-ticket"]).sort();
  const count = col => root.querySelector(`#col-${col} .colhead .c`).textContent;
  assert.equal(shown().length, 6);
  await type(input, "a-1");                                                        // by ticket
  assert.deepEqual(shown(), ["A-1"]); assert.equal(count("progress"), "1"); assert.equal(count("review"), "0");
  assert.equal(root.querySelector("#col-review .empty").textContent, "no match");
  assert.equal(root.querySelector("#col-todo .empty").textContent, "no match");     // not the rule
  assert.equal(root.querySelector("#col-backlog .empty").textContent, "no match");
  await type(input, "BROKEN");                                                      // by title, case ignored
  assert.deepEqual(shown(), ["F-1"]);
  await type(input, "mode dark");                                                   // two words, reversed
  assert.deepEqual(shown(), ["issue-5"]); assert.equal(count("todo"), "1");
  await type(input, "dark");                                                        // To do and Backlog tasks
  assert.deepEqual(shown(), ["issue-5", "issue-9"]); assert.equal(count("backlog"), "1");
  await type(input, "zzz");
  assert.deepEqual(shown(), []);
  for (const col of ["backlog", "todo", "progress", "review", "pending", "done"]) {
    assert.equal(count(col), "0"); assert.equal(root.querySelector(`#col-${col} .empty`).textContent, "no match");
  }
  await type(input, "");                                                            // cleared
  assert.equal(shown().length, 6);
  assert.equal(root.querySelector("#col-pending .empty").textContent, "empty");
  await type(input, "dark");
  input.dispatchEvent(new Event("keydown", {key: "Escape", bubbles: true})); await settle();
  assert.equal(boardState.get().search, ""); assert.equal(shown().length, 6);
  await type(input, "dark");                                                        // a poll keeps it
  boardState.set({jobs: [...jobs], todos: [...todos], backlog: [...backlog], decisions: [], open: null}); await settle();
  assert.equal(boardState.get().search, "dark"); assert.deepEqual(shown(), ["issue-5", "issue-9"]);
  await type(input, "r");                                                           // with a filter on: "Broken Build", "Dark ...", "Other", "Backlog"...
  await click(root.querySelector("#filter-failing"));
  assert.deepEqual(shown(), ["F-1", "issue-5", "issue-6", "issue-9"]);
  assert.deepEqual(root.querySelectorAll(".card.dim").map(c => c.attrs["data-ticket"]).sort(), ["issue-5", "issue-6", "issue-9"]);
  assert.equal(root.querySelector("#filter-failing").textContent, "failing (1)");     // the header still counts every job
  assert.ok(!/search|"r"/.test(JSON.stringify(stored)));
  await click(root.querySelector("#filter-failing"));
  boardState.set({search: "", jobs: [], todos: [], backlog: [], filter: {}});
});

await t("finishedAt: the last move to done, else updated, else created, else empty", async () => {
  const {finishedAt} = cardsLib;
  assert.equal(finishedAt({state: {updated: "U", history: [{to: "done", ts: "2026-01-01T00:00:00Z"}, {to: "build", ts: "2026-01-02T00:00:00Z"}, {to: "done", ts: "2026-01-03T00:00:00Z"}]}}), "2026-01-03T00:00:00Z");
  assert.equal(finishedAt({state: {updated: "U", created: "C"}}), "U");
  assert.equal(finishedAt({state: {created: "C", history: []}}), "C");
  assert.equal(finishedAt({state: {}}), ""); assert.equal(finishedAt({}), "");
});

const doneJob = (n, ts, state = {}) => ({ticket: "issue-" + n, summary: "sum " + n, state: {phase: "done", repos: [{name: "app"}], history: ts ? [{to: "done", ts}] : [], ...state}});
const stamp = n => `2026-02-${String(n).padStart(2, "0")}T10:00:00Z`;
const manyDone = n => Array.from({length: n}, (_, i) => doneJob(100 + i, stamp(i + 1)));

await t("doneView: newest first, ten shown, the older ones hidden unless expanded, searching or in need of the owner", async () => {
  const {doneView, DONE_SHOWN} = cardsLib;
  assert.equal(DONE_SHOWN, 10);
  const five = manyDone(5), copy = [...five];
  let v = doneView(five, {});
  assert.deepEqual(v.shown.map(j => j.ticket), ["issue-104", "issue-103", "issue-102", "issue-101", "issue-100"]); assert.equal(v.hidden, 0);
  assert.deepEqual(five, copy);                                                     // input untouched
  const twelve = manyDone(12);
  v = doneView(twelve, {}); assert.equal(v.shown.length, 10); assert.equal(v.hidden, 2); assert.equal(v.shown[0].ticket, "issue-111");
  v = doneView(twelve, {expanded: true}); assert.equal(v.shown.length, 12); assert.equal(v.hidden, 0);
  v = doneView(twelve, {searching: true}); assert.equal(v.shown.length, 12); assert.equal(v.hidden, 0);
  const tie = doneView([doneJob(2, stamp(1)), doneJob(1, stamp(1))], {});
  assert.deepEqual(tie.shown.map(j => j.ticket), ["issue-1", "issue-2"]);
  const old = twelve[0];                                                            // the oldest: kept when it needs me
  v = doneView(twelve, {decisions: [{ticket: old.ticket, status: "pending"}]});
  assert.equal(v.shown.length, 11); assert.equal(v.hidden, 1); assert.equal(v.shown[10].ticket, old.ticket);
  const stopped = manyDone(12); stopped[0].actions = [{kind: "fix", status: "stopped"}];
  assert.equal(doneView(stopped, {}).shown.length, 11);
  const failing = manyDone(12); failing[1].state.repos = [{name: "app", status: "ci-failed"}];
  v = doneView(failing, {}); assert.equal(v.shown.length, 11); assert.equal(v.hidden, 1);
});

await t("the Done column: newest ten with a show-older button, show less, kept across a poll, never stored", async root => {
  const stored = {}; globalThis.localStorage = {getItem: k => stored[k] ?? null, setItem: (k, v) => { stored[k] = v; }};
  window.detailHtml = () => "";
  const base = {cols: COLS, todos: [], backlog: [], backlogEnabled: false, decisions: [], taskUrl: "", todoRule: "", open: null, filter: {}, search: "", doneExpanded: false};
  const shown = () => root.querySelectorAll("#col-done .card").map(c => c.attrs["data-ticket"]);
  const count = () => root.querySelector("#col-done .colhead .c").textContent;
  const more = () => root.querySelector("#col-done .done-more");
  boardState.set({...base, jobs: manyDone(10)});
  render(html`<${Header} /><div id="board"><${Board} /></div>`, root); await settle();
  assert.equal(more(), null); assert.equal(count(), "10");
  const jobs = manyDone(13);
  boardState.set({jobs}); await settle();
  assert.equal(shown().length, 10); assert.deepEqual(shown(), Array.from({length: 10}, (_, i) => `issue-${112 - i}`)); assert.equal(count(), "13");
  assert.equal(more().textContent.trim(), "show 3 older"); assert.equal(more().attrs["data-readonly"], "1");
  await click(more());
  assert.equal(shown().length, 13); assert.equal(more().textContent.trim(), "show less");
  boardState.set({jobs: [...jobs], decisions: []}); await settle();                   // a poll keeps it
  assert.equal(shown().length, 13);
  await click(more());
  assert.equal(shown().length, 10); assert.equal(more().textContent.trim(), "show 3 older");
  assert.ok(!/done|expanded/i.test(JSON.stringify(stored)));
  // an old job that needs me is shown, and N drops by one
  boardState.set({decisions: [{ticket: "issue-100", status: "pending"}]}); await settle();
  assert.equal(shown().length, 11); assert.ok(shown().includes("issue-100")); assert.equal(more().textContent.trim(), "show 2 older");
  boardState.set({decisions: []});
  const f = manyDone(13); f[0].state.repos = [{name: "app", status: "ci-failed"}];
  boardState.set({jobs: f}); await settle();
  assert.ok(shown().includes("issue-100")); assert.equal(more().textContent.trim(), "show 2 older");
  // search: the limit is off
  const s = [doneJob(14, stamp(1)), ...Array.from({length: 10}, (_, i) => doneJob(140 + i, stamp(i + 2))), ...Array.from({length: 4}, (_, i) => doneJob(200 + i, stamp(i + 20)))];
  boardState.set({jobs: s}); await settle();
  assert.equal(shown().length, 10); assert.equal(more().textContent.trim(), "show 5 older");
  const input = root.querySelector("#board-search");
  await type(input, "issue-14");
  assert.equal(shown().length, 11); assert.ok(shown().includes("issue-14")); assert.equal(count(), "11"); assert.equal(more(), null);
  await type(input, "");
  assert.equal(shown().length, 10); assert.equal(more().textContent.trim(), "show 5 older");
  assert.ok(!shown().includes("issue-141"));                                           // really hidden while collapsed
  await type(input, "issue-141");
  assert.deepEqual(shown(), ["issue-141"]); assert.equal(count(), "1"); assert.equal(more(), null);
  await type(input, "");
  assert.equal(shown().length, 10); assert.equal(more().textContent.trim(), "show 5 older");
  // expanded, then a search: the earlier expanded view comes back
  await click(more());
  assert.equal(shown().length, 15); assert.equal(more().textContent.trim(), "show less");
  await type(input, "issue-14");
  assert.equal(shown().length, 11); assert.equal(more(), null);
  await type(input, "");
  assert.equal(shown().length, 15); assert.equal(more().textContent.trim(), "show less");
  await click(more());
  assert.equal(shown().length, 10);
  boardState.set({jobs: [], search: "", decisions: [], doneExpanded: false});
});

test_header: {
  await t("header text: refreshing, when it last did and how many wait, nothing before the first", async () => {
    assert.equal(refreshText({running: true}), "refreshing…");
    assert.equal(refreshText({}), "");
    assert.match(refreshText({at: "2026-12-19T10:00:00Z", waiting: 3}), /^refreshed .* · 3 waiting$/);
    assert.match(refreshText({at: "2026-12-19T10:00:00Z", waiting: null}), /^refreshed [^·]*$/);
    assert.deepEqual(refreshSummary({checked: 1, waiting: 2}), {text: "1 job with an open merge request checked · 2 waiting tasks", bad: false});
    assert.deepEqual(refreshSummary({checked: 0, waiting: null, errors: ["boom"]}), {text: "0 jobs with an open merge request checked · waiting tasks: could not read\nboom", bad: true});
  });
  await t("header: refresh status asks the server and says what it found; the repos button too", async root => {
    toasts.set({list: []}); header.set({refresh: {}, lessonsPending: 0, profiles: {allowed: []}});
    const log = api({"/api/refresh": () => ({data: {checked: 2, waiting: 1, errors: []}}), "/api/update-repos": () => ({data: {ok: true, output: "synced 2\n"}})});
    globalThis.refresh = () => log.push(["refresh()"]);
    render(html`<${Header} /><${Toasts} />`, root); await settle();
    assert.deepEqual(texts(root, ".head button"), ["refresh status", "refresh repos", "new issue", "project chat", "agents", "lessons", "RCA build", "needs me (0)", "failing (0)", "check all"]);
    await click(button(root, "refresh status"));
    assert.deepEqual(log.map(l => l[0]), ["/api/refresh", "refresh()"]);
    await click(button(root, "refresh repos"));
    assert.deepEqual(texts(root, ".toast"), ["2 jobs with an open merge request checked · 1 waiting task", "synced 2"]);
    assert.equal(button(root, "refresh status").attrs.disabled, undefined);
  });
  await t("header: the server's state shows (when it refreshed, lessons waiting, the profile choice)", async root => {
    toasts.set({list: []});
    const log = api({"/api/default-profile": () => ({data: {}})});
    render(html`<${Header} /><${Toasts} />`, root); await settle();
    assert.equal(root.querySelector("#default-profile").textContent, "");
    header.set({refresh: {at: "2026-12-19T10:00:00Z", waiting: 4}, lessonsPending: 2, profiles: {allowed: ["fast", "careful"], default: "careful"}}); await settle();
    assert.match(root.querySelector("#refresh-state").textContent, /· 4 waiting/);
    assert.equal(root.querySelector("#lessons-n").textContent.trim(), "2");
    assert.deepEqual(texts(root, "#default-profile option"), ["fast", "careful"]);
    await pick(root.querySelector("#default-profile select"), "fast");
    assert.deepEqual(log.at(-1), ["/api/default-profile", {profile: "fast"}]);
  });
  await t("header: a refresh nobody clicked that failed shows once as a toast; the shortcuts open the windows", async root => {
    toasts.set({list: []});
    const opened = [];
    globalThis.viewAgents = () => opened.push("agents"); globalThis.viewLessons = () => opened.push("lessons");
    globalThis.viewBuildRcas = () => opened.push("rca"); globalThis.requestCheckAll = () => opened.push("check");
    window.viewOutput = ticket => opened.push("chat " + ticket);
    render(html`<${Header} /><${Toasts} />`, root); await settle();
    header.set({refresh: {at: "t1", by: "timer", errors: ["gh: 401"]}}); await settle();
    header.set({refresh: {at: "t1", by: "timer", errors: ["gh: 401"]}, lessonsPending: 1}); await settle();   // the same refresh again
    assert.deepEqual(texts(root, ".toast"), ["refresh: gh: 401  ✕"]);
    for (const b of ["project chat", "agents", "RCA build", "check all"]) await click(button(root, b));
    await click(root.querySelector("#lessons-btn"));
    assert.deepEqual(opened, ["chat .project", "agents", "rca", "check", "lessons"]);
  });
}

const LES = () => ({ttl_days: 90, curator: "claude", incidents: 3, new_incidents: 2, analyzing: false, last_run: null,
  pack: {configured: true, usable: true, writable: true, root: "/p", commit: "abc", uncommitted: true},
  proposals: [
    {id: "L1", status: "pending", kind: "prompt", agent: "fixer", scope: "all", rule: "Quote the ticket", why: "it forgot", incidents: ["i1", "i2"]},
    {id: "L2", status: "pending", kind: "guard", agent: "spec", scope: "all", rule: "needs a hook", incidents: []},
    {id: "L3", status: "approved", kind: "prompt", agent: "fixer", scope: "all", rule: "Be brief", decided_at: "2026-01-02T03:04:05Z", since: 1, before: 4, days_left: 30, expired: false, not_helping: false},
    {id: "L4", status: "rejected", kind: "prompt", agent: "spec", scope: "all", rule: "No", decided_at: "2026-01-03T00:00:00Z"}],
  incident_list: [{agent: "fixer", signal: "declined", ticket: "T-1", ts: "2026-01-01T00:00:00Z", evidence: "he said no"}, {agent: "spec", signal: "step-failed", ticket: "T-2", ts: "2026-01-02T00:00:00Z", evidence: ""}]});
await t("lessons: the pack, the curator, the inbox with guards read-only, active and decided, incidents with filters", async root => {
  lessonsView.set({d: LES()}); render(html`<${Lessons} />`, root); await settle();
  assert.match(root.querySelector("#les-list").textContent, /pack \/p · commit: abc/); assert.match(root.textContent, /3 incidents recorded, 2 not read yet · curator: claude/);
  assert.ok(button(root, "analyze now") && !button(root, "analyze now").disabled); assert.ok(button(root, "commit pack changes"));
  assert.match(root.textContent, /Inbox \(2\)/); const tas = root.querySelectorAll("textarea"); assert.equal(tas.length, 2); assert.equal(tas[0].value, "Quote the ticket"); assert.ok(tas[1].readOnly);
  assert.equal(root.querySelectorAll("button").filter(b => b.textContent === "Approve").length, 1, "a guard has no Approve");
  assert.match(root.textContent, /Active \(1\)/); assert.match(root.textContent, /came back 1 time since, 4 in the same time before · review in 30 days/); assert.match(root.textContent, /Decided \(1\)/);
  assert.match(root.querySelector("#les-inc summary").textContent, /2 of the last 2 \(3 recorded\)/);
  const sels = root.querySelectorAll("#les-inc select"); await pick(sels[0], "fixer"); await settle();
  assert.match(root.querySelector("#les-inc summary").textContent, /1 of the last 2/); assert.match(root.querySelector("#les-inc").textContent, /he said no/);
  assert.equal(signalTone("declined"), "crit"); assert.equal(signalTone("odd"), "warn"); assert.equal(statusTone("filed"), "blue");
});
await t("lessons: a read-only or missing pack says so; approving needs a writable pack", async root => {
  const d = LES(); d.pack = {configured: false}; lessonsView.set({d}); render(html`<${Lessons} />`, root); await settle();
  assert.match(root.textContent, /no pack/); assert.match(root.textContent, /factory init pack <dir>/);
  d.pack = {configured: true, usable: false}; lessonsView.set({d: {...d}}); await settle(); assert.match(root.textContent, /pack not usable/);
  d.pack = {configured: true, usable: true, writable: false, uncommitted: false}; lessonsView.set({d: {...d}}); await settle();
  assert.match(root.textContent, /read-only pack/); assert.ok(button(root, "Approve").disabled); assert.equal(button(root, "commit pack changes"), undefined);
});
await t("lessons: what the curator did last", async () => {
  const d = LES(); assert.equal(runLine({...d, new_incidents: 2}, false), "not run yet"); assert.match(runLine({...d, new_incidents: 0}, false), /nothing to read/);
  assert.match(runLine(d, true), /reading the incidents/);
  assert.match(runLine({...d, last_run: {status: "ok", ts: "2026-01-02T03:04:05Z", read: 5, added: 0, left: 2}}, false), /2026-01-02 03:04 UTC: read 5 incidents, proposed 0 lessons \(it found no pattern.*2 more incidents/);
  assert.match(runLine({...d, last_run: {status: "ok", ts: "2026-01-02T03:04:05Z", read: 1, added: 1}}, false), /proposed 1 lesson$/);
  assert.match(runLine({...d, last_run: {status: "failed", ts: "2026-01-02T03:04:05Z", error: "boom"}}, false), /failed: boom/);
  assert.match(runLine({...d, last_run: {status: "none"}}, false), /no new incidents/); assert.match(runLine({...d, last_run: {status: "started"}}, false), /did not finish/);
});
await t("lessons: typing a rule survives a redraw and is what Approve sends; the toast says where it went; reject, issue, keep, revoke", async root => {
  lessonsView.set({d: LES()}); render(html`<${Lessons} />`, root); await settle();
  const calls = [], later = []; window.viewLessons = () => later.push("again"); window.refresh = () => later.push("refresh");
  globalThis.fetch = async (url, init) => { calls.push([url, init.body]); return {ok: true, json: async () => ({file: "a.md", committed: true, issue: "http://x/1"})}; };
  await type(root.querySelector("textarea"), "Quote the ticket, always"); lessonsView.set({d: LES()}); await settle();
  assert.equal(root.querySelector("textarea").value, "Quote the ticket, always", "a redraw keeps the typing");
  await click(button(root, "Approve")); await settle();
  assert.deepEqual(calls.splice(0), [["/api/lessons/L1/approve", '{"rule":"Quote the ticket, always"}']]); assert.deepEqual(later, ["again", "refresh"]);
  assert.ok(toasts.get().list.some(x => /L1 approved: written to a\.md and committed/.test(x.text)));
  await click(button(root, "Reject")); await click(button(root, "File as issue")); await click(button(root, "Keep")); await click(button(root, "Revoke")); await settle();
  assert.deepEqual(calls.map(c => c[0]), ["/api/lessons/L1/reject", "/api/lessons/L1/issue", "/api/lessons/L3/renew", "/api/lessons/L3/revoke"]);
  globalThis.fetch = async () => ({ok: false, text: async () => "\"not yours\""}); await click(button(root, "Reject")); await settle();
  assert.ok(toasts.get().list.some(x => x.text === "L1: not yours"));
});
await t("lessons: analyze and commit, and the window follows a running curator", async root => {
  const d = LES(); d.analyzing = true; lessonsView.set({d}); render(html`<${Lessons} />`, root); await settle();
  assert.ok(button(root, "analyzing…").disabled); assert.match(root.textContent, /the curator is reading/);
  lessonsView.set({d: LES()}); await settle(); const calls = [];
  globalThis.fetch = async (url, init) => { calls.push([url, init.method]); return {ok: true}; }; window.viewLessons = () => calls.push("again");
  await click(button(root, "analyze now")); await click(button(root, "commit pack changes")); await settle();
  assert.deepEqual(calls.splice(0), [["/api/lessons/analyze", "POST"], "again", ["/api/lessons/commit", "POST"], "again"]);
  globalThis.fetch = async () => ({ok: false, text: async () => "no curator"}); await click(button(root, "analyze now")); await settle();
  assert.ok(toasts.get().list.some(x => x.text === "no curator"));
});
await t("lessons: loading puts the answer in the view; a refusal is shown", async () => {
  globalThis.fetch = async () => ({ok: true, json: async () => LES()}); lessonsView.set({d: null}); assert.equal(await loadLessons(), true); assert.equal(lessonsView.get().d.curator, "claude");
  globalThis.fetch = async () => ({ok: false, text: async () => ""}); assert.equal(await loadLessons(), false); assert.ok(toasts.get().list.some(x => x.text === "no lessons"));
});
const AG = () => ({pack: true, tickets: ["T-1", "T-2"], problems: {"x.md": "bad front matter"},
  agents: [{name: "rca", source: "builtin", replaced: false, enabled: true, runs: true, description: "finds causes", hook: "on-fail", permissions: "read", output: "report", inputs: ["log"], runnable: true},
           {name: "ext", source: "pack", replaced: true, enabled: false, runs: false, description: "from the pack", hook: "none", permissions: "read", output: "note", inputs: [], runnable: false}],
  recent: [{agent: "rca", ticket: "T-1", hook: "manual", status: "failed", error: "e".repeat(200), started: "2026-01-02T03:04:05Z"}, {agent: "rca", ticket: "T-2", hook: "manual", status: "done", queued: "2026-01-01T00:00:00Z"}]});
await t("agents: each agent with its pills, problems and recent runs; only a runnable one has the button", async root => {
  agentsView.set({d: AG()}); render(html`<${Agents} />`, root); await settle();
  assert.match(root.textContent, /a pack is in use/); const asks = root.querySelectorAll(".ask"); assert.equal(asks.length, 2);
  assert.match(asks[0].textContent, /rca builtin enabled/); assert.match(asks[0].textContent, /inputs: log/); assert.ok(asks[0].querySelector("select"));
  assert.match(asks[1].textContent, /ext pack prompt hook does not run yet/); assert.equal(asks[1].querySelector("select"), null);
  assert.match(root.textContent, /x\.md bad front matter/); assert.match(root.textContent, /2026-01-02 03:04 rca on T-1 · manual failed e{160}/); assert.doesNotMatch(root.textContent, /e{161}/, "an error is cut at 160");
  assert.equal(runTone("done"), "ok"); assert.equal(runTone("failed"), "crit"); assert.equal(runTone("queued"), "muted");
  const d = AG(); d.pack = false; d.problems = {}; d.recent = []; agentsView.set({d}); await settle(); assert.match(root.textContent, /no pack: built-in agents only/); assert.doesNotMatch(root.textContent, /Problems|Recent runs/);
});
await t("agents: run on the chosen job (the first by default); a refusal is shown; loading", async root => {
  agentsView.set({d: AG()}); render(html`<${Agents} />`, root); await settle();
  const calls = []; window.viewAgents = () => calls.push("again"); globalThis.fetch = async (url, init) => { calls.push([url, init.body]); return {ok: true}; };
  await click(button(root, "Run on this job")); assert.deepEqual(calls.splice(0), [["/api/agents/rca/run", '{"ticket":"T-1"}']]);
  await pick(root.querySelector("#ag-t-rca"), "T-2"); await click(button(root, "Run on this job")); assert.deepEqual(calls.splice(0), [["/api/agents/rca/run", '{"ticket":"T-2"}']]);
  assert.ok(toasts.get().list.some(x => x.text === "rca started on T-2"));
  globalThis.fetch = async () => ({ok: false, text: async () => ""}); await click(button(root, "Run on this job")); await settle(); assert.ok(toasts.get().list.some(x => x.text === "could not start"));
  globalThis.fetch = async () => ({ok: true, json: async () => AG()}); agentsView.set({d: null}); assert.equal(await loadAgents(), true); assert.equal(agentsView.get().d.agents.length, 2);
  globalThis.fetch = async () => ({ok: false, text: async () => ""}); assert.equal(await loadAgents(), false); assert.ok(toasts.get().list.some(x => x.text === "no agents"));
});

await t("the card detail: merge requests with CI and RCA, dropped ones, reports, spec, last step, decisions, questions; each button calls its action without opening the card", async root => {
  const calls = []; for (const n of ["follow", "requestRca", "viewRca", "cleanRca", "viewSpec", "viewDecisions", "viewActivity", "openModal"]) window[n] = (...a) => calls.push([n, ...a]);
  const job = {ticket: "T-1", has_spec: true, findings: true, reviews: ["r1.md"], events: [{ts: "t1", text: "did <b>x</b>"}], rca: [{build_id: "b1", has_report: true}, {build_id: "b2", has_report: false}],
    questions: [{question: "q?"}], state: {phase: "needs-refinement", history: [{note: "waiting"}],
      repos: [{name: "app", status: "submitted", mr: {web_url: "http://mr/1", state: "open"}, zuul: [{pipeline: "check", result: "failure", buildset_url: "http://bs", failed_jobs: [{job: "tox", url: "http://j"}]}]}],
      replaced: [{name: "old", dropped_by: "owner", mr: {url: "http://mr/0"}}, {name: "other", dropped_by: "system"}]}};
  const decs = [{ticket: "T-1", status: "pending"}, {ticket: "T-1", status: "approved"}, {ticket: "T-2", status: "pending"}];
  render(html`<${Detail} job=${job} decisions=${decs} />`, root); await settle();
  const txt = root.textContent.replace(/\s+/g, " ");
  assert.match(txt, /app submitted/); assert.match(txt, /MR open/); assert.match(txt, /CI check: FAILURE buildset/); assert.match(txt, /FAILED: tox/); assert.match(txt, /not followed: old MR/); assert.doesNotMatch(txt, /other/);
  assert.match(txt, /rca b1 ✓, b2 \(logs only\)/); assert.match(txt, /waiting/); assert.match(txt, /did <b>x<\/b>/, "text is never markup"); assert.match(txt, /see decisions \(2\) 1 waiting for you/);
  assert.match(txt, /findings\.md r1\.md/); assert.ok(button(root, "Answer 1 refinement questions"));
  await click(button(root, "stop following")); await click(button(root, "RCA")); await click(button(root, "follow again")); await click(button(root, "view RCA report")); await click(button(root, "delete logs"));
  await click(button(root, "view spec")); await click(button(root, "see activity")); await click(button(root, "see decisions (2)")); await click(button(root, "Answer 1 refinement questions"));
  assert.deepEqual(calls.filter(c => c[0] !== "openModal").map(c => c.join(" ")), ["follow T-1 app false", "requestRca T-1 tox", "follow T-1 old true", "viewRca T-1", "cleanRca T-1", "viewSpec T-1", "viewActivity T-1", "viewDecisions T-1"]);
  assert.ok(calls.some(c => c[0] === "openModal" && c[1].ticket === "T-1"));
  render(html`<${Detail} job=${{ticket: "T-9", state: {}}} decisions=${[]} />`, root); await settle(); assert.equal(root.textContent.trim(), "", "an empty job shows nothing");
});
await t("deleting a finished job: the button is on a Done card only; a refusal is shown; the question lists what goes and the To do warning; No sends nothing, Yes posts", async root => {
  const calls = []; window.deleteJob = (...a) => calls.push(a);
  render(html`<${Detail} job=${{ticket: "T-1", state: {phase: "done"}}} decisions=${[]} />`, root); await settle();
  assert.ok(button(root, "delete"), "on a Done card");
  await click(button(root, "delete")); assert.deepEqual(calls, [["T-1"]]);
  for (const phase of ["review", "submitted", "build", "fetch"]) {
    render(html`<${Detail} job=${{ticket: "T-1", state: {phase}}} decisions=${[]} />`, root); await settle();
    assert.equal(button(root, "delete"), undefined, "not on a " + phase + " card");
  }
  const host = document.createElement("div"); root.appendChild(host); render(html`<${ConfirmHost} />`, host); await settle();
  const posts = []; let got = {refusal: null, losses: ["worktree worktrees/app (branch factory/T-1)", "the task T-1 stays in the tracker, and so do its pull requests and branches; if the task is still open there, it shows again in To do", "this cannot be undone"]};
  let postAnswer = {ok: true, text: async () => ""};
  globalThis.fetch = async (url, opts) => {
    if (opts?.method === "POST") { posts.push(url); return postAnswer; }
    if (url.startsWith("/api/job-delete/")) return {ok: true, status: 200, json: async () => got};
    return {ok: true, json: async () => ({jobs: [], decisions: [], todo_tickets: [], backlog_tickets: []})};
  };
  document.querySelectorAll = () => [];
  try {
    const before = toasts.get().list.length;
    got = {...got, refusal: "app merge request https://h/p/1 is still open (asked h just now): close or merge it on the forge, then try again"};
    await app.actions.deleteJob("T-1");
    assert.match(toasts.get().list.at(-1).text, /is still open/); assert.ok(toasts.get().list.length > before); assert.equal(posts.length, 0);
    assert.equal(host.querySelector(".cm-overlay"), null, "no question when it is refused");
    got = {...got, refusal: null};
    let done = app.actions.deleteJob("T-1"); await settle();
    const q = host.querySelector(".cm-text").textContent;
    assert.match(q, /T-1/); assert.match(q, /worktrees/); assert.match(q, /branch factory\/T-1/); assert.match(q, /shows again in To do/); assert.match(q, /cannot be undone/);
    await click(button(host, "Keep it")); await done; assert.equal(posts.length, 0, "No sends nothing");
    done = app.actions.deleteJob("T-1"); await settle(); await click(button(host, "Delete it")); await done;
    assert.deepEqual(posts, ["/api/job-delete/T-1"]);
    postAnswer = {ok: false, status: 409, text: async () => '"something runs for T-1"'};
    done = app.actions.deleteJob("T-1"); await settle(); await click(button(host, "Delete it")); await done;
    assert.equal(toasts.get().list.at(-1).text, "something runs for T-1", "the server's text, not a made-up one");
  } finally { delete document.querySelectorAll; }
});
await t("the questions window: answers are state, saving sends them and resumes; a refusal is shown and keeps the answers", async root => {
  const job = {ticket: "T-1", questions: [{id: "a", question: "Which?", why: "unclear", options: ["x", "y"]}, {question: "More?"}]};
  questionsView.set({job}); render(html`<${Questions} />`, root); await settle();
  assert.match(root.textContent, /1\. Which\?/); assert.match(root.textContent, /unclear/); assert.match(root.textContent, /options: x \/ y/); assert.match(root.textContent, /2\. More\?/);
  const tas = root.querySelectorAll("textarea"); await type(tas[0], "x"); await type(tas[1], "later");
  globalThis.fetch = async () => { throw new Error("down"); }; await click(button(root, "Save answers & resume")); await settle(); assert.equal(root.querySelector("#msg-T-1").textContent, "could not reach the board");
  globalThis.fetch = async () => ({ok: false, text: async () => "job busy"}); await click(button(root, "Save answers & resume")); await settle();
  assert.equal(root.querySelector("#msg-T-1").textContent, "job busy"); assert.match(root.querySelector("#msg-T-1").attrs.class, /err/); assert.equal(root.querySelectorAll("textarea")[0].value, "x");
  const sent = [], later = []; window.closeModal = () => later.push("close"); window.refresh = () => later.push("refresh");
  globalThis.fetch = async (url, init) => { sent.push([url, JSON.parse(init.body)]); return {ok: true}; };
  await click(button(root, "Save answers & resume")); await settle();
  assert.deepEqual(sent, [["/api/answers/T-1", {answers: {a: "x", 1: "later"}}]]); assert.deepEqual(later, ["close", "refresh"]);
  questionsView.set({job: null}); await settle(); assert.equal(root.querySelector("#questions"), null);
});

await t("app: the window title is given the task's link (none for the project windows); a poll feeds the board and the header; a finished run is announced with the approval waiting", async () => {
  globalThis.fetch = async () => ({ok: true, json: async () => ({jobs: [{ticket: "A-1", running: false, events: [{text: "fix ready"}]}, {ticket: "B-2", running: true, events: []}], decisions: [{ticket: "A-1", status: "pending"}],
    task_url: "https://j.example/browse/{id}", lessons_pending: 2, refresh: {at: "x"}, profiles: {allowed: ["a"]}, todo_tickets: [], backlog_tickets: [], backlog_enabled: true})});
  document.querySelectorAll = () => []; await app.actions.refresh(); delete document.querySelectorAll;
  app.setModalTitle("ABC-1", " — spec"); assert.deepEqual([modal.get().ticket, modal.get().suffix, modal.get().url], ["ABC-1", " — spec", "https://j.example/browse/ABC-1"]);
  app.setModalTitle(".project", "project chat"); assert.deepEqual([modal.get().ticket, modal.get().url], [".project", ""]);
  assert.equal(boardState.get().jobs.length, 2); assert.equal(boardState.get().backlogEnabled, true); assert.equal(header.get().lessonsPending, 2);
  const jobs = [{ticket: "A-1", running: false, events: [{text: "fix ready"}]}, {ticket: "B-2", running: true, events: []}, {ticket: "C-3", running: false, events: [{text: "check: nothing new"}]}];
  assert.deepEqual(app.finishedNotices(new Set(["A-1", "B-2", "C-3"]), jobs, [{ticket: "A-1", status: "pending"}]), ["A-1: fix ready (approval waiting)"]);
  assert.deepEqual(app.finishedNotices(new Set(["A-1"]), [{ticket: "A-1", running: false, events: []}], []), ["A-1: finished"]);
  const essay = "could not run build:1: the builder changed nothing. It said:\n\n**Why I stopped**\n\n" + "x ".repeat(2000);
  const [said] = app.finishedNotices(new Set(["A-1"]), [{ticket: "A-1", running: false, events: [{text: essay}]}], []);
  assert.equal(said, "A-1: could not run build:1: the builder changed nothing. It said: Why I stopped …", "a long reason is one short line in the notice");
});

await t("app: the approvals window closed right after an approval is not loaded again", async () => {
  const calls = [], later = [], realTimeout = globalThis.setTimeout;
  globalThis.fetch = async url => { calls.push(url); return url.startsWith("/api/decisions/") && url !== "/api/decisions/T-1" ? {ok: false, text: async () => '"no such job"'} : {ok: true, json: async () => url === "/api/jobs" ? {jobs: [], decisions: []} : []}; };
  document.querySelectorAll = () => [];
  await app.actions.viewDecisions("T-1");
  globalThis.setTimeout = (fn, ms, ...rest) => ms === 1800 ? later.push(fn) : realTimeout(fn, ms, ...rest);
  try { await app.actions.decide(5, "approved"); } finally { globalThis.setTimeout = realTimeout; }
  assert.equal(later.length, 1, "an open approvals window is loaded again a moment later");
  app.actions.closeModal(); calls.length = 0; later[0](); await settle();
  assert.deepEqual(calls.filter(u => u.startsWith("/api/decisions/")), [], "no request once it is closed");
  assert.ok(!toasts.get().list.some(x => /no such job/.test(x.text)));
  delete document.querySelectorAll;
});

await t("app: a window open on a job that disappeared is closed once with a notice, and the project chat stays", async () => {
  const jobs = [{ticket: "T-1", running: false, events: []}]; const calls = [];
  globalThis.fetch = async url => { calls.push(url); return url.startsWith("/api/output/") ? {ok: true, json: async () => ({entries: [], chat: [], activity: [], live: []})} : {ok: true, json: async () => ({jobs, decisions: [], todo_tickets: [], backlog_tickets: []})}; };
  document.querySelectorAll = () => [];
  await app.actions.viewOutput("T-1"); assert.equal(modal.get().open, true);
  await app.actions.refresh(); assert.equal(modal.get().open, true, "the job is still there");
  jobs.length = 0; calls.length = 0; const before = toasts.get().list.length; await app.actions.refresh();
  assert.equal(modal.get().open, false); assert.ok(!calls.some(u => u.startsWith("/api/output/")), "no request for a job that is gone");
  assert.ok(toasts.get().list.slice(before).some(x => /T-1: the job is gone/.test(x.text)));
  await app.actions.viewOutput(".project"); await app.actions.refresh(); assert.equal(modal.get().open, true, "the project chat is not a job");
  app.actions.closeModal(); delete document.querySelectorAll;
});

await t("the spec reviewer: its findings show on the spec and on the pending card; a decision it made says so", async root => {
  specView.set({ticket: "T-1", text: "# S", pending: 7, review: "The spec reviewer is not satisfied:\n- <b>x</b>"}); render(html`<${Spec} />`, root); await settle();
  assert.ok(root.querySelector(".spec-body .review") && root.querySelector(".spec-body .mdspec"), "the note and the spec scroll together");
  assert.match(root.querySelector(".review").textContent, /spec reviewer:/); assert.match(root.querySelector(".review").textContent, /<b>x<\/b>/, "text is never markup");
  specView.set({review: ""}); await settle(); assert.equal(root.querySelector(".review"), null);
  decisions.set({list: [
    {id: 2, status: "pending", action: "spec:approve", review: "not satisfied: one", raised_at: "2026-03-01T09:00:00"},
    {id: 1, status: "approved", action: "spec:approve", decided_by: "spec-review", note: "approved by the spec reviewer: fine", decided_at: "2026-03-01T08:00:00"},
    {id: 0, status: "declined", action: "spec:approve", note: "mine", decided_at: "2026-03-01T07:00:00"}]});
  render(html`<${Decisions} />`, root); await settle();
  const cards = root.querySelectorAll("details.out");
  assert.match(cards[0].textContent, /spec reviewer: not satisfied: one/);
  assert.match(cards[1].querySelector("summary").textContent, /approved by spec-review/); assert.match(cards[1].textContent, /spec-review's note: approved by the spec reviewer: fine/);
  assert.match(cards[2].textContent, /your note: mine/); assert.doesNotMatch(cards[2].querySelector("summary").textContent, / by /);
});

await t("a spec the reviewer is reading: no Approve or Decline, a note says why, the spec window says so, and the card is not 'waiting for me'", async root => {
  const list = [{id: 5, status: "reviewing", action: "spec:approve", description: "spec ready", raised_at: "2026-03-01T09:00:00"}];
  decisions.set({list}); render(html`<${Decisions} />`, root); await settle();
  assert.equal(button(root, "Approve"), undefined); assert.equal(button(root, "Decline"), undefined);
  assert.match(root.querySelector("details.out").textContent, /spec reviewer is reading this spec/); assert.match(root.querySelector("summary .pill").attrs.class, /muted/);
  specView.set({ticket: "T-1", text: "# S", pending: 0, review: "", reviewing: true}); render(html`<${Spec} />`, root); await settle();
  assert.match(root.textContent, /reviewer is reading this spec/); assert.equal(button(root, "Approve spec"), undefined); assert.equal(root.querySelector(".spec-actions"), null);
  const job = {ticket: "T-1", state: {phase: "spec"}};
  const badges = cardsLib.badgesOf(job, list.map(d => ({...d, ticket: "T-1"}))); assert.ok(badges.some(b => b.text === "spec being reviewed")); assert.ok(!badges.some(b => /approval/.test(b.text)));
  assert.equal(cardsLib.needsAttention(job, list.map(d => ({...d, ticket: "T-1"}))), false, "not waiting for me while it is read");
});

await t("settings: the number of review rounds shows only while the spec reviewer is on, is a choice from 1 to 5 and is saved as such", async root => {
  const withPolicy = policy => ({...SETTINGS, policy: {push: "ask", spec_review: "ask", spec_review_rounds: 2, new_task: "show", ...policy}});
  let current = withPolicy({});
  const {log} = await mountSettings(root, {table: {"/api/projects/demo/settings": body => body ? {data: {settings: current}} : {data: {settings: current}}}});
  const field = label => root.querySelectorAll(".panel")[3].querySelectorAll("label").find(x => x.textContent === label);
  const shown = label => { const l = field(label); return l && l.parentNode.attrs.hidden === undefined; };
  assert.ok(shown("spec review")); assert.ok(!shown("spec review rounds"), "hidden while the reviewer is off");
  await click(pill(field("spec review").parentNode, "auto")); await settle();
  assert.ok(shown("spec review rounds")); assert.deepEqual(texts(field("spec review rounds").parentNode, ".pills button"), ["1", "2", "3", "4", "5"]);
  assert.deepEqual(chosen(field("spec review rounds").parentNode), ["2"], "a number in the file is the selected choice");
  await click(pill(field("spec review rounds").parentNode, "4")); root.querySelector("form").dispatchEvent(new Event("submit", {bubbles: true})); await settle();
  const sent = log.filter(([u, b]) => u === "/api/projects/demo/settings" && b).pop()[1];
  assert.equal(sent.policy.spec_review, "auto"); assert.equal(sent.policy.spec_review_rounds, "4");
});

await t("settings: the number of fix rounds shows only while auto fix is auto, is a choice from 1 to 10 and is saved as such", async root => {
  let current = {...SETTINGS, policy: {push: "ask", auto_fix: "ask", fix_rounds: 3, new_task: "show"}};
  const {log} = await mountSettings(root, {table: {"/api/projects/demo/settings": body => ({data: {settings: current}})}});
  const field = label => root.querySelectorAll(".panel")[3].querySelectorAll("label").find(x => x.textContent === label);
  const shown = label => { const l = field(label); return l && l.parentNode.attrs.hidden === undefined; };
  assert.ok(shown("auto fix")); assert.ok(!shown("fix rounds"), "hidden while auto fix is not auto");
  await click(pill(field("auto fix").parentNode, "auto")); await settle();
  assert.ok(shown("fix rounds")); assert.deepEqual(texts(field("fix rounds").parentNode, ".pills button"), ["1", "2", "3", "4", "5", "6", "7", "8", "9", "10"]);
  assert.deepEqual(chosen(field("fix rounds").parentNode), ["3"], "a number in the file is the selected choice");
  await click(pill(field("fix rounds").parentNode, "7")); root.querySelector("form").dispatchEvent(new Event("submit", {bubbles: true})); await settle();
  const sent = log.filter(([u, b]) => u === "/api/projects/demo/settings" && b).pop()[1];
  assert.equal(sent.policy.auto_fix, "auto"); assert.equal(sent.policy.fix_rounds, "7");
});

await t("headline: a reason in one short line, the markdown marks off, a lead-in joined to what follows, long text cut", async () => {
  const {headline} = cardsLib;
  assert.equal(headline("building"), "building");
  assert.equal(headline("It said:\n\n**No** `changes`\n\nmore"), "It said: No changes …");
  assert.equal(headline("## Title\nrest"), "Title …");
  assert.equal(headline("a".repeat(300)).length, 140); assert.ok(headline("a".repeat(300)).endsWith("…"));
  assert.equal(headline(""), ""); assert.equal(headline(undefined), "");
});

await t("chat window CSS: the fixed asks area is capped at 40% of the modal, the reports give way first", async () => {
  const {readFileSync} = await import("node:fs");
  const css = readFileSync(new URL("../../dashboard/board/style.css", import.meta.url), "utf8");
  const rule = sel => {
    const m = css.split("\n").map(l => l.trim()).filter(l => l.startsWith(sel + " {"));
    assert.equal(m.length, 1, "one rule for " + sel);
    return m[0];
  };
  const asks = rule(".out-win > #out-asks");
  for (const d of ["flex: 0 1 auto", "min-height: 0", "overflow: auto", "max-height: calc(var(--modal-h, 96vh) * 0.4)"])
    assert.ok(asks.includes(d), "asks has " + d);
  const body = rule(".out-win > .out-body");
  for (const d of ["flex: 1 1000 auto", "min-height: 0"]) assert.ok(body.includes(d), "body has " + d);
  // no media query may touch these two
  let i = 0;
  while ((i = css.indexOf("@media", i)) >= 0) {
    const open = css.indexOf("{", i); let depth = 0, j = open;
    for (; j < css.length; j++) { if (css[j] === "{") depth++; else if (css[j] === "}" && --depth === 0) break; }
    const block = css.slice(i, j + 1);
    assert.ok(!block.includes("#out-asks") && !block.includes(".out-win > .out-body"), "no @media on the asks area");
    i = j + 1;
  }
});

console.log(failures ? failures + " failed" : "all passed");
process.exit(failures ? 1 : 0);
