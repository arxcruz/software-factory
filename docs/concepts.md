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
| To do | `fetch`, `scoping`, `spec`, `needs-refinement` | reading the task, asking you questions, writing the spec |
| In progress | `build`, `gate`, `changes-requested`, `needs-human` | the agent is building, or a human is needed |
| Review | `review` | a second agent reviews the change |
| Pending | `submitted`, `ci-checking` | merge requests are open, CI and reviewers are being watched |
| Done | `done` | merged by a human |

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

## Label prefix

The factory marks tasks with labels such as `factory:todo`, `factory:in-progress`, `factory:done`. `factory` is the
project's label prefix and can be changed (changing it asks what to do with labels already on tasks).
