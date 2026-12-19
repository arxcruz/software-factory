# The pages: Preact components, no build step

The hub (`factory serve --hub`) and each project's board are web pages made of
[Preact](https://preactjs.com/) components written with [htm](https://github.com/developit/htm)
templates. There is **no build step and no Node needed to run the factory**: the pages are plain
files, the browser loads them as ES modules, and the libraries are committed in
[`src/factory/core/ui/vendor/`](../src/factory/core/ui/vendor/VENDOR.md) (nothing is fetched from the
internet when it runs).

```
src/factory/core/ui/            shared by both pages, served under /ui/
  vendor/                       preact, hooks, htm (pinned, hashes in VENDOR.md)
  lib.mjs                       `html`, `render`, the hooks and `api()`: what every page imports
  ui.css                        styles of the shared components
  components/Confirm.mjs        confirmModal(text) + <ConfirmHost/>: the yes/no question
  components/Field.mjs          Field, Choice, Text, Check: form pieces
src/factory/core/hub_page/      the hub, served under /hub/
  index.html  style.css  main.mjs  settings.mjs  components/{App,ProjectCard,NewProject,Settings}.mjs
dashboard/board/                the board, served under /board/
  index.html  style.css  main.mjs  legacy.js
src/factory/core/page.py        the one place that turns a URL into one of these files
```

`index.html` holds an import map (`preact`, `preact/hooks`, `htm`) and a module script. A component is a
function from props to markup:

```js
import {html, useState} from "/ui/lib.mjs";
import {confirmModal} from "/ui/components/Confirm.mjs";

export function Reset({onReset}) {
  const [busy, setBusy] = useState(false);
  const reset = async () => {
    if (!await confirmModal("Reset it?")) return;
    setBusy(true); await onReset(); setBusy(false);
  };
  return html`<button disabled=${busy} onClick=${reset}>reset</button>`;
}
```

Imports between files use absolute paths (`/ui/...`, `/hub/...`, `/board/...`), the same way in the browser
and in the tests. Put what can be used by both pages in `ui/`, what only one page needs next to it. Logic
that needs no DOM (what a form sends, which fields apply) goes in a plain module, like `hub_page/settings.mjs`,
so it is tested without a browser.

## The board is moving over

The board was one 1,100-line script. It is being moved to components a view at a time: today the
confirm modal is a component, and `dashboard/board/legacy.js` still draws the rest and calls
`window.confirmModal`. New board work should be a component; `legacy.js` shrinks as views move.

## Server side

`GET /` serves the page's `index.html` (the board fills in its columns), `/ui/...`, `/hub/...` and
`/board/...` serve files from those folders: only `.mjs`, `.js`, `.css` and `.html`, never a path that
leaves the folder. Both servers answer only requests from this machine, as before.

## Tests

`bin/factory test` runs the components in node against a small fake DOM (`tests/js/dom.mjs`), with a loader
that resolves the same names as the import map (`tests/js/loader.mjs`):

```bash
cd tests/js && node --no-warnings --import ./register.mjs ui.mjs
cd tests/js && node --no-warnings --import ./register.mjs settings.mjs
```

Python tests check what the servers hand out, that every import resolves to a file, that the vendored
files are the recorded ones, and that no browser dialog (`alert`, `confirm`, `prompt`) is used.

To update Preact or htm: see `ui/vendor/VENDOR.md`.
