# The board

Each project has its own board page (the hub's **open** button, or `factory serve`). It shows the project's jobs
as cards in columns, and is where you steer the work. It answers only requests from your machine, and
anything that changes something needs your key (see [Unlocking the board](#unlocking-the-board)). For the
vocabulary see [concepts.md](concepts.md).

## Unlocking the board

The first time you open a board (or the hub) in a browser it shows a red bar, *Locked: run `factory key` in a
terminal and paste the key here*. The board is drawn as usual and you can read everything, but the buttons that
change something are disabled.

1. Run `factory key` in a terminal. It prints the key.
2. Paste it in the bar and press **Unlock**. A wrong key says *wrong key*.

The page keeps the key in the browser's `localStorage` and sends it only with a `POST`, as the `X-Factory-Key`
header; never in a URL and never with a read. A browser keeps one key per address and port, so you paste it once
for the hub and once for each board. If you run `factory key --rotate`, the next click is refused and the bar
comes back: paste the new key. If a program may have taken the board's port while its page was open, rotate the
key (see [sandbox.md](sandbox.md)).

The bar stays at the top, above any open window, at any scroll position, so you can unlock with a job window
open. An open window starts below the bar, so its close button is never covered. When you unlock,
every button gets back the state the page gave it meanwhile (a button that became enabled while locked is
enabled). A refused action says in a sentence that the key was refused and where to paste it, not a raw
answer.

## The top bar

| Control | What it does |
|---|---|
| **refresh status** | Looks at every job with an open merge request (state, CI, new comments) and at the waiting tasks, and says what it checked. |
| **refresh repos** | Brings the repository clones up to date (a fork's default branch is rebased on upstream). |
| **new issue** | Open a new task in the project's tracker after a short interview (see [below](#a-new-issue)). |
| **project chat** | Ask about the whole project: a standup, factory problems. |
| **agents** | The agents the factory runs and the ones your own pack adds. |
| **lessons** | What the factory proposes to learn from its mistakes; you approve or reject each. A number shows how many wait. |
| **RCA build** | Find the root cause of a CI build from its link, without a task. |
| default profile | Shown when the project allows more than one agent profile: the one new jobs use. |
| **search cards** | Type to show only the cards whose ticket or title contains what you typed (see [below](#searching-cards)). |
| **needs me**, **failing** | Dim every card that is not waiting for you, or whose CI did not pass. Click again to turn it off. The number is how many cards match. |
| **check all** | Check every job that has a merge request. |

### Searching cards

The search box in the top bar shows only the cards whose ticket or title contains every word you typed, in any
order and ignoring case, in all columns, Backlog and To do included. Each column's count follows the search, and a
column with no card left says `no match`. Press Escape or empty the box to see every card again. The text is kept
when the board refreshes, but not when the page is reloaded. It works while the board is locked, because it changes
nothing on the server. It combines with **needs me** and **failing**: those keep dimming the cards that remain, and
their numbers still count every job.

## The columns

Left to right: **Backlog** (only when switched on, see [trackers.md](trackers.md#which-issues-show-in-the-backlog)),
**To do**, **In progress**, **Review**, **Pending**, **Done**. Which phase belongs to which column is in
[concepts.md](concepts.md#phase-and-columns).

**To do** means nobody has started the job: a task you claimed, a start that was refused (a bad job or spec
profile, a held task), a start that waits for your yes to assign the task, and a task that waits for your answers
(`needs-refinement`). Once the spec agent starts, the runner records `started` and the card moves to **In
progress**. It stays there while the spec is written, reviewed and waits for your approval; the `spec approval?`
and `spec being reviewed` pills show on that card.

A job whose pull request is open (phase `submitted` or `ci-checking`) is in **Pending**, unless the factory
is working on it. The board looks at the job's `fix` and `push` steps, in every repository:

- a fix that is approved, or running, moves the card to **In progress**;
- otherwise a push that is waiting, approved or running moves it to **Review**;
- otherwise (the push is done, there is no fix, or the fix was declined, failed, stopped, skipped, dismissed or
  held) it goes back to **Pending**. A fix that is only proposed, waiting for your approval, stays in Pending
  with its `N approvals?` pill.

A `running` step counts only while the job is running. A process that was killed leaves its step `running`; the
board treats that as stopped. Other steps (checks, triage, chat, replies) never move a card, and neither do
phases other than the two above.

A stopped or dead fix or push shows a red `fix stopped` pill and counts in the **needs me** filter and count. The
red border is unchanged: it still means failing CI or a job that stopped for a human. The pill goes away when you
dismiss the step or the fix runs again.

**Retry** on a build or fix that the checks stopped goes on from its work instead of starting over. The factory
keeps the last attempt in the job's `fixes/` folder and puts it back, runs the checks on it, and only then asks
the builder, with the new report. It starts from nothing when the spec or the instructions changed, when the work
no longer fits the code, or after two continued runs that failed too. The activity says "continuing from the work
of the last run".

**Done** shows the 10 jobs that finished last, newest first, ordered by when each job moved to done. A **show N
older** button below them reveals the rest, and **show less** hides them again. The choice is kept across
refreshes but not across a reload, and it works while the board is locked. The column count still counts every
finished job. A finished job that needs you or is failing is always shown, and is not counted in N. While a
search is active, every matching finished job is shown and there is no button; clearing the search brings back
your earlier view. Nothing on disk changes.

You can drag a card to another column to move the job to that stage (dropping sets the job's phase, as before); a move the runner refuses shows the reason in
the corner. A task from the Backlog can only be dropped on To do. That *claims* it: the job is created and the
task is assigned to you (asking first when someone else holds it), and nothing else happens until you press
**start**.

Dropping a job on **To do** puts it back to not started: its phase becomes `fetch` and `started` is removed, so the
next start reads the task again and writes a new spec. It is refused, with the reason in the corner and nothing
changed, while the job is running, when a repository of the job has a merge request, and while its spec waits for
approval or is being reviewed (approve or decline the spec first).

## A card

- The ticket, its title, the repository and its state; the ticket links to the task in the tracker.
- Who holds the task: "assigned to you", a name, or "assigned to nobody".
- Pills: `needs answers`, `CI failed` (the card also gets a red border), `MR <repo>`, `triage ✓`, `RCA ✓`,
  `research ✓`, `N questions`, `N approvals?`, `spec approval?`.
- `spec approval?` opens the spec window: only the spec scrolls, and **Approve spec** (main button) and **Request
  changes** stay in a bar at the bottom. Request changes swaps the bar for a note box with **submit feedback** and
  **cancel**; approving or sending feedback closes the window. The same **Approve spec** / **Request changes** are on
  the spec's decision card and in the job's chat window; a text you typed there is kept while the board refreshes.
  The text is required: with none, the board says "describe what should change" and sends nothing. The chat does not
  change the spec: ask for spec changes with Request changes. A decision the server refuses goes back to pending.
- In the chat window only the reports, the activity and the conversation scroll. Stopped or failed steps (retry /
  remove) and approvals waiting for you (this job's first, then other jobs') sit in a fixed area between them and the
  message box, with their buttons first; the area is capped at 40% of the modal height and scrolls inside. It is absent when
  nothing waits; the lines of jobs running on other tickets are then drawn in the scrolling part. "why it stopped"
  starts folded when the error is already in the newest report, open otherwise; your choice is kept on refresh.
  The area shrinks before the message box is pushed out, the reports giving way first. This layout was measured in a
  real browser, and a test checks the CSS rules.
- Buttons that depend on the phase: **start** and **research** while nobody is working on the task, **check** to
  read CI and comments of its merge requests, and a chat.

### Deleting a finished job

A card in **Done** has a **delete** button in its details. It removes the job's folder (spec, chat, reviews, logs)
and takes its worktrees (also a left-over `gate-base/` one) off each clone's list; `factory remove job <ticket>`
does the same from the command line. The board first asks the server whether it can be done and shows the
reason if not. Otherwise it asks, listing what goes (and the uncommitted files or commits on no branch in a
worktree) and saying it cannot be undone. **No** sends nothing.

It is refused, with nothing changed, while:

- the job is not in Done;
- a run or a step holds the job's locks (a chat run too);
- an approval of the job is pending or being reviewed;
- a merge request is still open. This is asked of the forge, read only, at that moment, because the record of a
  Done job can be old: it is never refreshed, a card can be dragged to Done, and a never-merge repository's merge
  request stays `opened`. Never-merge merge requests and dropped or replaced ones count like the others. Close or
  merge it on the forge. If the forge does not answer (a timeout, an error, an unknown state), the delete is
  refused and says to try again; no answer is never taken as closed.

The delete keeps the job's recorded incidents in the ledger first. If it fails halfway it says what is left and
keeps the job's `state.json`, so the card stays; delete again to finish. A run started on a job while it is
deleted stops with "no such job".

After the delete the tracker task, the pull requests and the branches stay. A task still open in the tracker
shows again in To do. With `policy.new_task: start` the board creates a new job for it and runs the spec agent
by itself, on the old `factory/<ticket>` branch. To avoid that, close the task in the tracker or unassign it first.
The question always warns about this.

A waiting task shows as a card before it has a job. **start** creates the job; **research** investigates the task
without starting it.

## The job's window

Open a card to see its **decisions** (every request the job raised, with approve and decline for the pending
ones), what the agent **output** and did, a **chat** with the job's agent (anything it wants done comes back as a
decision, never done on its own), and its reports and root-cause analyses. The job's merge requests are listed:
**stop following** drops one the job no longer needs, without touching it on the forge, and **follow again** takes
it back.

## A new issue

**new issue** opens a window over the whole board where you describe what you want. The `interview` agent reads the repositories and
the tasks the factory already knows of, then:

1. says so when the request does not fit: it is already done, it is already a task, or the code it is about is
   not there. You decide how to go on.
2. asks a few questions, at most three rounds. Where the answer is a choice it offers options (pick one, or
   several when it says so) and a box for your own words; otherwise you type the answer. Leave a question empty
   and the agent decides it and lists it under *Assumptions*. **Write the issue now** skips the remaining
   questions.
3. drafts the issue: title, description (context, what to change, acceptance criteria, out of scope,
   assumptions) and whatever the tracker takes: labels, the issue type and story points on Jira. It is shown as
   it will read; **Edit**, beside the title, changes the title and description, or **ask the agent for changes**. The agent always
   suggests a few labels, the tracker's own first; remove them with ×, or add one of the tracker's labels with a
   click or a new one by typing it.

**Open the issue** creates it in the tracker the project is set up with (GitHub, GitLab, Jira or a local task file;
see [trackers.md](trackers.md#opening-a-task-from-the-board)) and, when ticked, assigns it to you so it shows in
To do. Nothing reaches the tracker before that click, and it asks first. The new task is on the board at once:
in To do when it is yours, else in the Backlog when the project has one. A tracker can take a while to list a new
issue (GitHub's list of issues assigned to you can lag), so for ten minutes a refresh keeps it there until the
tracker lists it. When the tracker drops the assignee, the board assigns it again, and says so if that fails. The
window then takes the issue's title, with a link to it. The interview is kept with the task
(`research/<ticket>/interview.md`), so its research and spec start from your answers instead of asking again. **Start work on it** then starts the job.

Drafts are kept: close the window and the draft is in the list when you open it again.

## Text from outside

A card or a task whose text was written by someone the project does not trust (see
[config.md](config.md#trust)) carries the author and an **outside** mark with the reason (`no permission`,
`forge refused (403)`, `unknown`, `edited since you let it through`). No agent has read that text: the agents get a
placeholder such as `[issue #7 by eve: held back, author not trusted]`, and the job's files carry only a count, ids
and authors.

- **Read and let through** on a card opens the held texts in full and raw (plain text, so an HTML comment or hidden
  markup shows). **Let through** sends the item's repository, kind and id with the hash of the text you saw; a
  text that changed since is refused. The same is `factory allow <ticket> <repo> <kind> <id> <sha256>`. It lets an
  agent read that one text; it approves no action. `ticket.md` is written again before the next run.
- **Start** on an outside task shows its title and description first; **Let through and start** records the hash
  and starts the job. If the text changes before the job fetches it, the job holds it again and stops with a
  message. The scheduler, claiming, `factory start` and `factory research` never let text through, even for a task
  assigned to you or carrying a label (issue templates can set both).
- The held view says "An agent reads an item only after you let it through"; an item you already let through shows
  a **let through** mark in place of the button (it is also dropped from the card's held count). The same applies
  to the title and description of an issue and to comments.
- A held comment stays on the board while later polls run. It is released once when you let it through or its
  author becomes trusted, and held again when its text is edited. The board's own refresh shows it once and keeps
  the item; the runner's poll then gives it to the agents once (and, for an author who is trusted now, drops the
  item). A held item belongs to one merge request: a poll of another merge request never releases, holds or
  removes it. Only a 404 from the forge for that comment itself
  removes it; a failed poll, a 403 or a comment past the latest 100 never does.

## Messages and notifications

Short messages appear in the corner and go away by themselves; an error stays until you close it. The board asks
once whether it may show desktop notifications; with them on it tells you about new approvals while the page is
in the background.

## After you update the factory

The browser keeps the page's files. Restart the board, then reload the page without the cache (Cmd or
Ctrl + Shift + R).

## Buttons

The board and the hub use three kinds of button, so what a button does is clear before reading it:

| Kind | Looks | For |
|---|---|---|
| main | solid, in the accent colour | the thing the window is for: **Open the issue**, **Send answers**, **Yes** |
| other | outlined | any other way: **No**, **Edit**, **← drafts**, **Ask the agent for changes** |
| danger | red | what deletes or stops: **Delete**, **Remove**, **Stop** |

In the new-issue window the buttons sit in a bar across its bottom: the main one first, the way back at the right.
