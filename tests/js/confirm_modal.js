// The shared yes/no modal (src/factory/core/confirm_modal.py) against a tiny fake DOM.
// usage: node confirm_modal.js <the helper's js>
const fs = require("fs");
class Node {
  constructor(tag) { this.tag = tag; this.children = []; this.className = ""; this.textContent = ""; this.attrs = {}; this.removed = false; }
  append(...k) { this.children.push(...k); }
  setAttribute(k, v) { this.attrs[k] = v; }
  focus() { document.focused = this; }
  remove() { this.removed = true; document.body.children = document.body.children.filter(c => c !== this); }
  all() { return this.children.flatMap(c => [c, ...c.all()]); }
}
const listeners = [];
globalThis.document = {
  body: new Node("body"), focused: null,
  createElement: tag => new Node(tag),
  addEventListener(type, fn, capture) { listeners.push({type, fn}); },
  removeEventListener(type, fn) { const i = listeners.findIndex(l => l.type === type && l.fn === fn); if (i >= 0) listeners.splice(i, 1); },
};
const confirmModal = new Function(fs.readFileSync(process.argv[2], "utf8") + "\nreturn confirmModal;")();
let failed = 0;
const check = (name, ok) => { if (!ok) { failed++; console.log("FAIL", name); } };
const open = (text) => {
  const answer = confirmModal(text);
  const overlay = document.body.children[document.body.children.length - 1];
  const buttons = overlay.all().filter(n => n.tag === "button");
  return {answer, overlay, no: buttons[0], yes: buttons[1], card: overlay.children[0]};
};
const settle = p => Promise.race([p, new Promise(r => setTimeout(() => r("pending"), 20))]);
(async () => {
  let m = open("Delete the RCA of x?\nThe report goes too.");
  check("the question is shown as text", m.card.children[0].textContent.startsWith("Delete the RCA"));
  check("buttons: Cancel and the first word", m.no.textContent === "Cancel" && m.yes.textContent === "Delete");
  check("destructive asks are red", m.yes.className === "danger");
  check("focus starts on Cancel, so Enter alone never confirms", document.focused === m.no);
  m.yes.onclick();
  check("yes resolves true and closes", (await m.answer) === true && m.overlay.removed && listeners.length === 0);

  m = open("Start issue-1? It writes a spec.");
  check("a plain ask is not red", m.yes.textContent === "Start" && m.yes.className === "go");
  m.no.onclick();
  check("Cancel resolves false", (await m.answer) === false && m.overlay.removed);

  m = open("Check all jobs?");
  listeners.find(l => l.type === "keydown").fn({key: "Escape", preventDefault() {}});
  check("Escape resolves false", (await m.answer) === false && listeners.length === 0);

  m = open("Check x?");
  m.overlay.onclick({target: m.card});
  check("a click inside the card does nothing", (await settle(m.answer)) === "pending");
  m.overlay.onclick({target: m.overlay});
  check("a click outside resolves false", (await m.answer) === false);

  m = open("Check x?");
  listeners.find(l => l.type === "keydown").fn({key: "a", preventDefault() {}});
  check("other keys do nothing", (await settle(m.answer)) === "pending");
  m.no.onclick(); await m.answer;

  m = open("<img src=x onerror=alert(1)> Stop following?");
  check("the text is never read as HTML", m.card.children[0].textContent.includes("<img") && m.card.children[0].children.length === 0);
  m.no.onclick(); await m.answer;
  const custom = (text, labels) => {
    const answer = confirmModal(text, labels);
    const overlay = document.body.children[document.body.children.length - 1];
    const buttons = overlay.all().filter(n => n.tag === "button");
    return {answer, no: buttons[0], yes: buttons[1]};
  };
  m = custom("Rename the labels?", {yes: "Rename them", no: "Leave them"});
  check("the buttons can say other words", m.yes.textContent === "Rename them" && m.no.textContent === "Leave them" && document.focused === m.no);
  m.yes.onclick();
  check("and still answer", (await m.answer) === true);
  console.log(failed ? failed + " failed" : "ok");
  process.exit(failed ? 1 : 0);
})();
