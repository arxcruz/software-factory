// Text to HTML for the board's windows: the spec's markdown, a diff, and what an approval card says approving does.
// Everything is HTML-escaped FIRST and only then given structure, so what an agent or a task wrote can never
// reach the page as markup. The functions return strings; a component puts them in with `Html` (components/Html.mjs).
export const esc = s => String(s ?? "").replace(/[&<>"]/g, c =>
  ({"&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;"}[c]));

// minimal markdown → HTML for the spec modal. Security: the
// input is HTML-escaped FIRST, then markdown structure is applied to the
// escaped text — so raw HTML in a spec can never reach the DOM as
// markup. Supports what specs use: headings, fenced code blocks, bold,
// italic, inline code, links (http/https only), bullet/numbered lists,
// pipe tables, horizontal rules.
// A unified diff: tagged diff/patch, or recognisable by its headers.
export function isDiff(lang, code) {
  return /^(diff|patch)$/i.test(lang) || /^(diff --git |@@ -\d)/m.test(code) ||
    (/^--- /m.test(code) && /^\+\+\+ /m.test(code) && /^@@ /m.test(code));
}
// `code` is already HTML-escaped. Rendered like a review page: one block per
// file with +/- counts, hunk headers, old/new line numbers, colored rows.
export function diffHtml(code) {
  const files = [];
  let f = null, oldN = 0, newN = 0;
  const start = name => (f = {name, add: 0, del: 0, rows: []}, files.push(f));
  const row = (cls, a, b, sign, text) =>
    `<tr class="${cls}"><td class="n">${a}</td><td class="n">${b}</td><td class="c" data-s="${sign}">${text}</td></tr>`;
  const all = code.split("\n");
  for (let i = 0; i < all.length; i++) {
    const line = all[i], nextPlus = (all[i + 1] || "").startsWith("+++ ");
    let m;
    if ((m = line.match(/^diff --git a\/(.*?) b\/(.*)$/))) { start(m[2]); }
    else if (/^(index |new file|deleted file|old mode|new mode|similarity|rename |Binary )/.test(line)) { if (f) f.rows.push(row("meta", "", "", "", line)); }
    else if (nextPlus && (m = line.match(/^--- (?:a\/)?(.*)$/)) && !(f && f.hunks && !/^(\+\+\+ )/.test(all[i + 1]))) {
      if (!f || f.hunks) start(m[1]);
    }
    else if (line.startsWith("+++ ") && f && !f.hunks) { const n = line.slice(4).replace(/^b\//, ""); if (n !== "/dev/null") f.name = n; }
    else if ((m = line.match(/^@@ -(\d+)(?:,\d+)? \+(\d+)(?:,\d+)? @@(.*)$/))) {
      if (!f) start("changes");
      f.hunks = true; oldN = +m[1]; newN = +m[2];
      f.rows.push(row("hunk", "…", "…", "", line));
    }
    else if (!f) { continue; }
    else if (line.startsWith("+")) { f.add++; f.rows.push(row("add", "", newN++, "+", line.slice(1))); }
    else if (line.startsWith("-")) { f.del++; f.rows.push(row("del", oldN++, "", "−", line.slice(1))); }
    else if (line.startsWith("\\")) { f.rows.push(row("meta", "", "", "", line)); }
    else if (f.hunks) { f.rows.push(row("ctx", oldN++, newN++, "", line.slice(1))); }
  }
  if (!files.length) return `<pre class="code">${code}</pre>`;
  return files.map(x =>
    `<div class="diff"><div class="diff-file" onclick="this.parentNode.classList.toggle('collapsed')">` +
    `<span>${x.name}</span><span class="st"><span class="a">+${x.add}</span> <span class="d">&minus;${x.del}</span></span></div>` +
    `<div class="diff-body diff-scroll"><table>${x.rows.join("")}</table></div></div>`).join("");
}

export function md(src) {
  const stash = [];
  let t = esc(src);
  // fenced code blocks first — their content must not be touched again
  t = t.replace(/```([a-zA-Z0-9_-]*)\n?([\s\S]*?)```/g, (_, lang, code) => {
    code = code.replace(/^\n|\n$/g, "");
    stash.push(isDiff(lang, code) ? diffHtml(code) : `<pre class="code">${code}</pre>`);
    return `\u0000${stash.length - 1}\u0000`;
  });
  const inline = s => s
    .replace(/`([^`]+)`/g, '<code>$1</code>')
    .replace(/\*\*([^*]+)\*\*/g, '<b>$1</b>')
    .replace(/\*([^*]+)\*/g, '<i>$1</i>')
    .replace(/\[([^\]]+)\]\((https?:\/\/[^)\s]+)\)/g, '<a href="$2" target="_blank" rel="noopener">$1</a>');
  const lines = t.split("\n");
  const out = [];
  let list = null, table = null;
  const flush = () => {
    if (list) { out.push(`<${list.tag}${list.start > 1 ? ` start="${list.start}"` : ""}>` + list.items.map(i => `<li>${inline(i)}</li>`).join("") + `</${list.tag}>`); list = null; }
    if (table) {
      out.push('<table class="mdtab">' + table.rows.map((r, ri) =>
        "<tr>" + r.map(c => (ri === 0 ? "<th>" : "<td>") + inline(c) + (ri === 0 ? "</th>" : "</td>")).join("") + "</tr>").join("") + "</table>");
      table = null;
    }
  };
  for (const line of lines) {
    const m = line.match(/^(#{1,4})\s+(.*)/);
    const cells = line.includes("|") ? line.replace(/^\s*\|/, "").replace(/\|\s*$/, "").split("|").map(c => c.trim()) : null;
    const quote = line.match(/^\s*&gt;\s?(.*)/);
    if (quote) { flush(); out.push(`<blockquote>${inline(quote[1])}</blockquote>`); }
    else if (m) { flush(); out.push(`<h${m[1].length + 1}>${inline(m[2])}</h${m[1].length + 1}>`); }
    else if (/^\s*\|\s*[-:]+/.test(line) && table) { /* separator row, already counted header */ }
    else if (cells && cells.length > 1 && !/^\s*$/.test(cells.join(""))) { if (!table) table = {rows: []}; table.rows.push(cells); }
    else if (/^\s*[-*]\s+/.test(line)) { if (list?.tag !== "ul") { flush(); list = {tag: "ul", items: []}; } list.items.push(line.replace(/^\s*[-*]\s+/, "")); }
    else if (/^\s*\d+\.\s+/.test(line)) { if (list?.tag !== "ol") { flush(); list = {tag: "ol", items: [], start: parseInt(line, 10)}; } list.items.push(line.replace(/^\s*\d+\.\s+/, "")); }
    else if (/^\s*(---+|\*\*\*)\s*$/.test(line)) { flush(); out.push("<hr>"); }
    else if (/^\s*$/.test(line)) { flush(); }
    else { flush(); out.push(`<p>${inline(line)}</p>`); }
  }
  flush();
  return out.join("\n").replace(/\u0000(\d+)\u0000/g, (_, i) => stash[+i]);
}


// What approving does, in words, for the cards that edit or push.
export function aboutHtml(x) {
  const a = x.about;
  if (!a) return "";
  const pre = t => `<pre class="code" style="margin:4px 0">${esc(t)}</pre>`;
  let h = "";
  if (a.kind === "fix") {
    h += `<div><b>What it will do:</b> a builder agent edits the files in this job's local copy of ` +
      `<code>${esc(a.value)}</code> and runs the checks. <b>Nothing is pushed or sent.</b> ` +
      `If it works, a second card asks to push; it replaces the merge request's one commit.</div>`;
    if (a.instructions) h += `<div><b>It is told:</b>${pre(a.instructions)}</div>`;
    else h += `<div>No file edit: only the commit message changes.</div>`;
    if (a.message) h += `<div><b>New commit message:</b>${pre(a.message)}</div>`;
  } else if (a.kind === "push" && a.info) {
    const i = a.info;
    h += `<div><b>Pushing:</b> replaces the merge request's commit <code>${esc(i.was || "?")}</code> ` +
      `with <code>${esc(i.now)}</code> (force-push to <code>${esc(a.value)}</code>). Checks passed locally.</div>`;
    h += `<div><b>Commit message:</b> ${esc(i.subject)}</div>`;
    if (i.asked) h += `<div><b>It was asked to:</b>${pre(i.asked)}</div>`;
    h += `<div><b>Files in this commit, as pushed:</b>${i.files ? pre(i.files) : " (none)"}</div>`;
  }
  return h ? `<details class="about" open><summary>what this does</summary>${h}</details>` : "";
}

