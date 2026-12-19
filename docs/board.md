# The board

Each project has its own board page (the hub's **open** button, or `factory serve`). It shows the project's jobs
as cards in columns, and is where you steer the work. It has no login and answers only requests from your
machine. For the vocabulary see [concepts.md](concepts.md).

## The top bar

| Control | What it does |
|---|---|
| **refresh status** | Looks at every job with an open merge request (state, CI, new comments) and at the waiting tasks, and says what it checked. |
| **refresh repos** | Brings the repository clones up to date (a fork's default branch is rebased on upstream). |
| **project chat** | Ask about the whole project: a standup, factory problems. |
| **agents** | The agents the factory runs and the ones your own pack adds. |
| **lessons** | What the factory proposes to learn from its mistakes; you approve or reject each. A number shows how many wait. |
| **RCA build** | Find the root cause of a CI build from its link, without a task. |
| default profile | Shown when the project allows more than one agent profile: the one new jobs use. |
| **needs me**, **failing** | Dim every card that is not waiting for you, or whose CI did not pass. Click again to turn it off. The number is how many cards match. |
| **check all** | Check every job that has a merge request. |

## The columns

Left to right: **Backlog** (only when switched on, see [trackers.md](trackers.md#which-issues-show-in-the-backlog)),
**To do**, **In progress**, **Review**, **Pending**, **Done**. Which phase belongs to which column is in
[concepts.md](concepts.md#phase-and-columns).

You can drag a card to another column to move the job to that stage; a move the runner refuses shows the reason in
the corner. A task from the Backlog can only be dropped on To do. That *claims* it: the job is created and the
task is assigned to you (asking first when someone else holds it), and nothing else happens until you press
**start**.

## A card

- The ticket, its title, the repository and its state; the ticket links to the task in the tracker.
- Who holds the task: "assigned to you", a name, or "assigned to nobody".
- Pills: `needs answers`, `CI failed` (the card also gets a red border), `MR <repo>`, `triage ✓`, `RCA ✓`,
  `research ✓`, `N questions`, `N approvals?`, `spec approval?`.
- Buttons that depend on the phase: **start** and **research** while nobody is working on the task, **check** to
  read CI and comments of its merge requests, and a chat.

A waiting task shows as a card before it has a job. **start** creates the job; **research** investigates the task
without starting it.

## The job's window

Open a card to see its **decisions** (every request the job raised, with approve and decline for the pending
ones), what the agent **output** and did, a **chat** with the job's agent (anything it wants done comes back as a
decision, never done on its own), and its reports and root-cause analyses. The job's merge requests are listed:
**stop following** drops one the job no longer needs, without touching it on the forge, and **follow again** takes
it back.

## Messages and notifications

Short messages appear in the corner and go away by themselves; an error stays until you close it. The board asks
once whether it may show desktop notifications; with them on it tells you about new approvals while the page is
in the background.

## After you update the factory

The browser keeps the page's files. Restart the board, then reload the page without the cache (Cmd or
Ctrl + Shift + R).
