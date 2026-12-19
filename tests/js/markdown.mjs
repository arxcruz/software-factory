// The text-to-HTML of the board's windows (dashboard/board/markdown.mjs): markdown, diffs, approval cards.
// Everything is escaped before it is given structure. usage: node --import ./register.mjs markdown.mjs
import assert from "node:assert/strict";
import {aboutHtml, diffHtml, esc, isDiff, md} from "/board/markdown.mjs";

let failed = 0;
const t = (name, fn) => { try { fn(); console.log("ok   " + name); } catch (e) { failed++; console.log("FAIL " + name + "\n" + (e.stack || e)); } };

t("esc turns the four characters that matter into entities and nothing else into text", () => {
  assert.equal(esc('<a href="x">&</a>'), "&lt;a href=&quot;x&quot;&gt;&amp;&lt;/a&gt;");
  assert.equal(esc(null), ""); assert.equal(esc(undefined), ""); assert.equal(esc(5), "5");
});
t("markdown: headings, bold, tables, links, code and diffs; raw HTML and unsafe links never become markup", () => {
  const out = md("# Title\n\n**bold** and <script>alert(1)</script>\n\n| a | b |\n|---|---|\n| 1 | 2 |\n\n[link](https://example.com) [bad](javascript:alert(1))\n\n```js\ncode <b>here</b>\n```\n\n```diff\n--- a/f.py\n+++ b/f.py\n@@ -1,2 +1,2 @@\n keep\n-old <i>\n+new\n```");
  for (const [re, what] of [
    [/^<h2>Title<\/h2>/, "heading"], [/<b>bold<\/b>/, "bold"], [/&lt;script&gt;alert\(1\)&lt;\/script&gt;/, "raw HTML escaped"],
    [/<table class="mdtab">/, "table"], [/<td>1<\/td>/, "table cell"],
    [/<a href="https:\/\/example\.com" target="_blank" rel="noopener">link<\/a>/, "safe link"],
    [/\[bad\]\(javascript:alert\(1\)\)/, "unsafe URL not linked"], [/<pre[^>]*>code &lt;b&gt;here&lt;\/b&gt;<\/pre>/, "fenced code escaped"],
    [/<span>f\.py<\/span>.*\+1<\/span> <span class="d">&minus;1/, "diff file header with counts"],
    [/<tr class="del"><td class="n">2<\/td>.*>old &lt;i&gt;<\/td>/, "diff removed line numbered and escaped"],
    [/<tr class="add"><td class="n"><\/td><td class="n">2<\/td>/, "diff added line numbered"]])
    assert.match(out, re, what);
});
t("markdown: lists (bullet, numbered from a start), quotes and rules", () => {
  assert.match(md("- a\n- b"), /^<ul><li>a<\/li><li>b<\/li><\/ul>$/);
  assert.match(md("3. x\n4. y"), /^<ol start="3"><li>x<\/li><li>y<\/li><\/ol>$/);
  assert.match(md("> quoted"), /<blockquote>quoted<\/blockquote>/);
  assert.match(md("a\n\n---\n\nb"), /<hr>/);
});
t("markdown keeps list numbering across a nested list, and quotes are escaped", () => {
  const h = md("3. three\n   - sub\n4. four\n\n> quoted <b>");
  assert.ok(h.includes('<ol start="3">') && h.includes('<ol start="4">') && h.includes("<blockquote>quoted &lt;b&gt;</blockquote>"));
});
t("diffs are recognised by tag or by headers, and a patch without files stays a plain block", () => {
  assert.ok(isDiff("diff", "x")); assert.ok(isDiff("", "diff --git a/f b/f\n")); assert.ok(isDiff("", "--- a\n+++ b\n@@ -1 +1 @@\n"));
  assert.ok(!isDiff("js", "const a = 1"));
  assert.match(diffHtml("just text"), /^<pre class="code">just text<\/pre>$/);
  assert.match(diffHtml("diff --git a/x b/x\n@@ -1 +1 @@\n-a\n+b"), /<span>x<\/span>/);
});
t("approval cards say what approving does and escape what the agent wrote", () => {
  const fix = aboutHtml({about: {kind: "fix", value: "app", instructions: "do <b>x</b>", message: "Subj"}});
  assert.ok(/Nothing is pushed or sent/.test(fix) && /do &lt;b&gt;x&lt;\/b&gt;/.test(fix) && /New commit message/.test(fix));
  const push = aboutHtml({about: {kind: "push", value: "app", info: {subject: "S", files: " a.yaml | 2 +-", was: "aaaa", now: "bbbb", asked: "q"}}});
  assert.ok(/replaces the merge request/.test(push) && /<code>aaaa<\/code>/.test(push) && /a\.yaml/.test(push));
  assert.equal(aboutHtml({}), ""); assert.equal(aboutHtml({about: {kind: "push"}}), "");
  assert.match(aboutHtml({about: {kind: "fix", value: "app"}}), /No file edit/);
});

console.log(failed ? failed + " failed" : "all passed");
process.exit(failed ? 1 : 0);
