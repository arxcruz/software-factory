# Concepts

The words the factory and its board use, and how they fit.

```
engine ── hub ──┬── project A ── board ── jobs (one per task)
                └── project B ── board ── jobs
```

## Engine

The clone of this repository: the code, the built-in agents and the schemas. It holds nothing that belongs to
your work, so one engine can serve many projects.

## Project

A directory of its own that holds what is specific to your work: its `config.yaml`, `project.md` (your rules
for the agents), the cloned `repos/`, the `jobs/`, local `tasks/`, `research/`. A project is the **group of
repositories that have to work together**: one or many. Two projects share nothing. See [projects.md](projects.md).

## Hub

One page, `factory serve --hub`, at http://127.0.0.1:8760/. It lists your projects, starts and stops each project's
board, opens a project's settings and has the form for a new project.

## Board

A project's own page (the first project uses http://127.0.0.1:8765/; each project has its own port). It shows the
project's jobs as cards in columns, and is where you steer the work: start a task, answer questions, approve what
leaves your machine, read what the agent did, chat with it. It has no login and only answers requests from your
machine.

## Task

A unit of work in your **tracker**: a Jira ticket, a GitHub or GitLab issue, or a Markdown file. A task is
*waiting* for you when it is assigned to you or carries the `factory:todo` label (the rule is configurable). See
[trackers.md](trackers.md).

## Job

What the factory makes for one task: a folder `jobs/<task>/` with its state, the spec, the agent's output, the
worktrees. A task has no job until you start it. The card on the board is the job.

## Phase and columns

A job is always in one **phase**, and each phase belongs to a column:

| Column | Phases | What is going on |
|---|---|---|
| Backlog (optional) | none: these are tasks, not jobs yet | open tasks that are not waiting for you |
| To do | `fetch` (not started), `needs-refinement` | nobody has started it: a claimed task, a start that was refused or waits for your yes, or questions waiting for your answers |
| In progress | `fetch` once started, `scoping`, `spec`, `build`, `gate`, `changes-requested`, `needs-human` | the spec is being written, reviewed or waits for your approval, the agent is building, or a human is needed |
| Review | `review` | a second agent reviews the change |
| Pending | `submitted`, `ci-checking` | merge requests are open, CI and reviewers are being watched |
| Done | `done` | merged by a human |

A job is **started** when its spec agent's profile has passed its check and the agent is about to run. The runner
then writes `started` (a timestamp) in the job's `state.json`, and a job in `fetch` with `started` is in In
progress. A claimed job, a start refused for a bad job or spec profile or a held task, and a start that waits for
your yes to assign the task have no `started` and stay in To do. Jobs made before this field existed work too: `fetch` is in To do, `scoping`
and `spec` in In progress.

Two conditions show on the card instead of having a column: **needs answers** (a task waiting for your answers sits
in To do) and **CI failed** (the card keeps its column and gets a red border). The header's *needs me* and *failing*
switches dim every other card.

## Decision (approval card)

Anything that leaves your machine or changes your tracker, or that you should look at first, is a *decision*: a card
on the board with **approve** and **decline**. Examples: the spec, a push, opening a merge request, assigning a
task to you, adding a label, posting a comment. A job waits for it; nothing is done until you approve.

## Policy

For each kind of outward action the project says what the factory does: `auto` (do it), `ask` (raise a decision)
or `never` (do not do it). The defaults ask. Two things are fixed and cannot be changed: **the factory never merges**,
and it never pushes to an upstream default branch. Some questions are always asked whatever the policy says, for
example taking a task that someone else holds. See *Approvals* in the project's settings.

## Agent and profile

An **agent** is the program that does the work: Claude Code, opencode and others. A **profile** says which agent,
which account and which model a run uses; profiles live on your machine, outside the repository. A project needs
one before any task can start. Agents only read, or edit files inside a job's worktree, and *propose*: they cannot
push or post.

## Own repository or fork

Each repository of a project is one or the other. Your own repository has an `origin`: branches are pushed there
and the pull request is opened inside it. A fork also has an `upstream` (the original); the branch goes to your
fork and the pull request goes to the upstream.

## When the clones are updated

The spec agent, the spec reviewer and the research agent read the clones, so before each of them starts the
factory brings every clone up to the remote's default branch (`upstream` for a fork). This is read-only: it
fetches, then fast-forwards the default branch (`merge --ff-only`). It never pushes, rebases, resets or checks
out, and never touches a job's worktree (`factory sync` is the command that does those things). When a job's
worktree is made for the build, the clone is updated as before.

A clone is left exactly as it is, with a note on the job's card naming the repository and the reason, when:

- the fetch failed or took too long (each git command gets 60 s; git never asks for a password: prompts are
  off and ssh runs with `BatchMode=yes`, unless you set `GIT_SSH_COMMAND` or `core.sshCommand` yourself);
- the clone has uncommitted changes, or is on another branch than the default branch;
- the default branch has diverged from the remote, or a rebase or merge is in progress;
- another job is updating the same clone and did not finish in time. Updates of one clone take turns through a
  lock file in `.git` (`factory-update.lock`, released if the process dies; a refresh waits 60 s, the build 120 s);
- the repository is not cloned or its folder is missing.

A clone that is only ahead of the remote is not out of date. The agent always runs, whatever the note says.

The commit of each clone as the spec agent started is written by the factory (not the agent) at the end of
`spec.md`, in a `## Written against` block with one `repo: commit` line per repository, and kept in the job's
`runner.json`. When the build starts it compares that commit with the one the job's worktree really starts from
(where its branch left the default branch). If the build starts from a newer or a different commit, a note says so
with both short commits; the build goes on. A spec written before this existed has no record and gets no note.

## Label prefix

The factory marks tasks with labels such as `factory:todo`, `factory:in-progress`, `factory:done`. `factory` is the
project's label prefix and can be changed (changing it asks what to do with labels already on tasks).
A task has one of `in-progress`, `in-review` and `done` at a time: adding one removes the others.
