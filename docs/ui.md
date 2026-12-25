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
  lib.mjs                       `html`, `render`, the hooks, `api()`, `createStore()`/`useStore()`: what every page imports
  ui.css                        styles of the shared components
  components/Confirm.mjs        confirmModal(text) + <ConfirmHost/>: the yes/no question
  components/Field.mjs          Field, Choice, Text, Check: form pieces
  components/Toasts.mjs         flash(), showError(), notify() and <Toasts/>: the messages in the corner
src/factory/core/hub_page/      the hub, served under /hub/
  index.html  style.css  main.mjs  settings.mjs  components/{App,ProjectCard,NewProject,Settings}.mjs
dashboard/board/                the board, served under /board/
  index.html  style.css  main.mjs  app.mjs  busy.mjs  cards.mjs  markdown.mjs  components/{Header,Board,Card,Detail,Modal,Decisions,Spec,Output,Rca,Lessons,Agents,Questions,Html}.mjs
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

## The board

Everything the board draws is a component (issue #71). `main.mjs` mounts them and starts `app.mjs`.

- **Page pieces**: `Header` (refresh buttons, shortcuts, default profile), `Board` with `Card` / `TodoCard` (which column a
  job is in, its badges and who holds it are in `cards.mjs`) and `Detail`, what an open card shows.
- **The window**: `Modal` is the frame (title, text size, width, close, remembered in the browser). What is inside is
  one of its views, chosen by name: `Decisions`, `Spec` (the spec scrolls; **Approve spec** and **Request changes** sit in a bar pinned to the bottom
  while a spec waits for you, and either decision closes the window), `Output` (reports, activity, the chat and what waits for you;
  also the project chat), `Rca` (a job's report, and the window for a build with no ticket), `Lessons` (what the
  curator proposes), `Agents` (the engine's and a pack's) and `Questions` (a job's refinement questions).
  The text-to-HTML they use is `markdown.mjs` (markdown, diffs and approval cards, tested on its own).
- **`app.mjs`** holds what the buttons do (`decide`, `requestCheck`, `startWork`, `viewOutput`, ...) and the poll: after
  each poll it hands the jobs to the board with `boardState.set(...)` and the header with `header.set(...)`, and
  reloads the open window. `busy.mjs` makes every button show it was pressed until its requests finish.
- The components reach the actions by name on `window` (`window.decide(...)`, `window.refresh()`): `main.mjs` puts them
  there once, which is also what the tests replace.

`createStore()` / `useStore()` in `ui/lib.mjs` is the small shared state that lets `app.mjs` and a component talk
without a common parent. New board work should be a component, loaded by `app.mjs` when it needs data.

## What the board shows

One column per stage of the work: To do, In progress, Review, Pending, Done, and in front of them the optional
**Backlog** (open tasks that are not waiting and have no job; see `docs/trackers.md`). Two conditions are not stages
and show on the card instead (`cards.mjs`): **needs answers** (phase `needs-refinement`, the card sits in
To do) and **CI failed** (any repository `ci-failed`; the card keeps its column and gets a red border).
To do means "nobody has started this" (`columnOf` in `cards.mjs`): a job in `fetch` is in To do until the runner
records `started` in `state.json` (the spec agent is about to run); then it is in In progress, with `scoping` and
`spec`. Claimed jobs and refused or waiting starts stay in To do. A drop on To do sets the phase `fetch` and clears
`started`; the server refuses it (409, shown as a toast) while the job runs, has a merge request, or has a spec
approval that is pending or being reviewed.
The header's **needs me (N)** and **failing (N)** switches dim every card that does not match; they are
remembered in the browser (`factory.filter`). *Needs me* means: waiting for answers, stopped for a human,
changes requested, or an approval waiting.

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
