"""The yes/no question both pages ask, as a modal of our own instead of the browser's confirm().

`confirmModal(text, {yes, no})` returns a promise: true on yes, false on no, Escape or a click outside. The
buttons are "Cancel" and the first word of the question ("Start", "Delete", ...), which is red for
Delete, Remove and Stop; `yes` and `no` give them other words when the question is not a plain
do-it/cancel ("Rename them" / "Leave them"). Focus starts on the no button, so Enter alone never does
the thing asked about."""

CSS = """
.cm-overlay { position:fixed; inset:0; z-index:200; background:rgba(0,0,0,.5); display:flex; align-items:center; justify-content:center; padding:16px; }
.cm-card { background:var(--card, var(--surface, #fff)); color:var(--ink, var(--fg, inherit)); border:1px solid var(--line, #888); border-radius:10px; padding:18px 20px; max-width:460px; width:100%; box-shadow:0 8px 30px rgba(0,0,0,.35); }
.cm-text { white-space:pre-wrap; overflow-wrap:anywhere; margin:0 0 16px; }
.cm-buttons { display:flex; justify-content:flex-end; gap:8px; }
.cm-buttons button.danger { background:#b42318; border-color:#b42318; color:#fff; }
.cm-buttons button.go { background:var(--acc, #2557d6); border-color:var(--acc, #2557d6); color:#fff; }
"""

JS = """
function confirmModal(text, labels = {}) {
  return new Promise(resolve => {
    const word = String(text).trim().split(/\\s+/)[0].replace(/[^A-Za-z]/g, "") || "OK";
    const danger = ["Delete", "Remove", "Stop"].includes(word);
    const overlay = document.createElement("div");
    overlay.className = "cm-overlay";
    const card = document.createElement("div");
    card.className = "cm-card";
    card.setAttribute("role", "dialog");
    const body = document.createElement("p");
    body.className = "cm-text";
    body.textContent = String(text);
    const row = document.createElement("div");
    row.className = "cm-buttons";
    const no = document.createElement("button");
    no.type = "button"; no.textContent = labels.no || "Cancel";
    const yes = document.createElement("button");
    yes.type = "button"; yes.textContent = labels.yes || word; yes.className = danger ? "danger" : "go";
    const done = answer => { document.removeEventListener("keydown", onKey, true); overlay.remove(); resolve(answer); };
    const onKey = ev => {
      if (ev.key === "Escape") { ev.preventDefault(); done(false); }
    };
    no.onclick = () => done(false);
    yes.onclick = () => done(true);
    overlay.onclick = ev => { if (ev.target === overlay) done(false); };
    document.addEventListener("keydown", onKey, true);
    row.append(no, yes);
    card.append(body, row);
    overlay.append(card);
    document.body.append(overlay);
    no.focus();
  });
}
"""
