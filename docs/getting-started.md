# Getting started

From nothing to a first task finished on the board. It takes about fifteen minutes plus the time the agent works.
The words in *italics* are explained in [concepts.md](concepts.md).

## What you need

- `git`, `jq` and Python 3.9 or newer.
- An agent installed and logged in: Claude Code, or opencode.
- For GitHub, `gh` logged in (`gh auth login`); for GitLab, `glab`. The rest of the requirements (Jira credentials,
  CI) are in [INSTALL.md](../INSTALL.md).
- A repository you can push a branch to, and a task for it: a GitHub issue is the simplest.

The factory never merges anything and never pushes to an upstream default branch. By default it asks you before
anything leaves your machine.

## 1. Install the engine

```bash
git clone <this repository's URL> factory
factory/bin/factory setup
```

`setup` prepares the *engine* (a virtual environment and a warning for each tool that is missing). Put
`factory/bin` on your `PATH` if you want to type `factory` instead of `factory/bin/factory`.

## 2. Open the hub and make a project

```bash
factory serve --hub --background
```

Open http://127.0.0.1:8760/ and press **new project**. The form asks for:

- **Name**, and **your username** on the tracker or forge (your GitHub login, for example).
- **Directory**: leave it empty for the default place (`~/.software-factory/projects/<name>`).
- **Tasks come from**: `github`, and then **the repository with the issues** (`you/app`). `local` (Markdown files),
  `gitlab` and `jira` are the other choices.
- **CI**: `none` is fine for a first try.
- **Agent that does the work**, and optionally a model. An agent is needed before any task can start; the form
  makes a *profile* named after the agent, using its login on this machine (or reuses the one that exists).
  Without one, a start is refused with "no profile configured".
- **Repositories**: for each one a name, its clone URL, an optional check command (run before anything is pushed; see [Writing checks](checks.md))
  and whether it is **a fork of another repository**. A fork needs its *upstream*, the original, where the pull
  request goes; your own repository needs nothing more.
- **Work on waiting tasks by itself**: leave it off for now.

Every problem in the form is shown at once. The same thing from the command line is
`factory create project <name> --dir <directory>` (see [projects.md](projects.md)); more agent accounts are made
with `factory create profile` ([INSTALL.md](../INSTALL.md#agents-and-accounts)). Creating a project **clones its
repositories**: if a clone fails, nothing is created and the message says why.

## 3. Start the board

In the hub, press **start board** on your project, then **open**. (Or `factory --project <name> serve`.)
You see the columns To do, In progress, Review, Pending and Done, all empty.

## 4. Give it a task

On GitHub, open an issue in the tracker repository, then either **assign it to yourself** or add the label
`factory:todo`. Back on the board press **refresh status**: the task appears in **To do** as a card with *start* and
*research* buttons.

A task that is not waiting (nobody holds it, no label) does not show. To see those too, switch on the *Backlog* in
the project's settings (Tasks tab): see [trackers.md](trackers.md#which-issues-show-in-the-backlog).

## 5. Work through it

1. Press **start**. The factory reads the task. If the task is not assigned to you it asks first (a *decision*);
   approve it.
2. The agent either **asks questions** (the card shows them: answer and save) or **writes a spec** and asks for your
   approval. Read the spec in the card's window and approve it, or request changes with a note.
3. After approval it **builds** in a separate worktree per repository, checks the result and has a second agent
   **review** it. The card moves along: In progress, then Review.
4. It asks before it **pushes** and before it **opens the pull request**. Read the diff (the card has a button for
   it), then approve. The card moves to Pending.
5. **check** the card to pick up CI results and review comments. A CI failure shows a red border; review comments
   can be fixed and answered, each fix again asking you first.
6. **You merge** the pull request yourself, on GitHub. The factory never does. The card goes to Done.

Each card's **chat** button opens a window with what the agent did and a conversation with it.

## When something is stuck

- *"no profile configured"*: choose an agent in the project's settings (Agent accounts), or make a profile with
  `factory create profile`.
- A card waits in **To do** with an approval card (for example "Take it?"): the start waits for your yes. Look for
  the badge *N approvals?*. Once the spec agent has started, the card is in **In progress**, also while the spec
  waits for your approval (badge *spec approval?*).
- The board shows old data after you updated the factory: restart the hub and the boards, and reload the page
  (Cmd or Ctrl + Shift + R).
- A port is "in use": two projects cannot share a dashboard port; the hub gives each project the first free one.

## Where to go next

- [Concepts](concepts.md): the vocabulary.
- [Projects and the hub](projects.md): settings, several repositories, forks, agent accounts.
- [Trackers](trackers.md): which tasks wait for you, the Backlog.
- Unattended work (`scheduler`) is off by default because it spends agent usage and applies your `auto` policy while
  you are away; switch it on in the settings (*Unattended work*) when you trust your approvals.
