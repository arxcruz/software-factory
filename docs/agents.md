# Agents

Two different things share the word. This page keeps them apart.

- A **program** that does the work: Claude Code, opencode, Codex CLI. You choose which one with a *profile*.
- A **role** the factory gives that program for one step: the spec writer, the builder, the reviewer. Each role is
  one folder in `agents/`: `agent.yaml` (what it is allowed to do) and `prompt.md` (what it is told).

## The programs and profiles

A *profile* names the program, the account and the model a run uses. Profiles live on your machine in
`~/.config/software-factory/profiles/`, outside any repository, and a project says which it may use
(`profiles:` in [config.md](config.md#profiles)). One is needed before any task can start. The table of programs,
and why `agy` is refused, is in [projects.md](projects.md#unattended-work-and-agent-accounts). Make one with the
new-project form, the settings' *Agent accounts* tab, or `factory create profile`. The same tab changes the model of
the profile the project uses; the card's activity shows the model each run used (`model: ...`).

With more than one allowed profile, the board's top bar shows the default and each job's window lets you pick.

## The roles

| Role | Does | May | Produces |
|---|---|---|---|
| `spec` | reads the task and writes the spec, or asks you questions | read | a report |
| `interview` | before a new issue is opened from the board: reads the repositories, says when the request does not fit, asks you a few questions and drafts the issue | read | questions, then a draft |
| `research` | investigates a task before it is specced | read | a report |
| `build` | builds the approved spec in the job's worktrees | edit files | a diff |
| `spec-review` | reads a new spec and approves it for you or sends it back; only when [`spec_review`](approvals.md) is `auto` | read | a report |
| `review` | a second agent's fresh-eyes review before anything is pushed | read | a report |
| `fix` | changes an existing merge request on your instructions | edit files | a diff |
| `triage` | explains new CI failures and reviewer comments, proposes what to do | read | proposals |
| `rca` | root-cause analysis of a failed CI build | read | a report |
| `chat` | answers you in a job's chat | read | proposals |
| `project` | the project-wide chat: standup, factory problems | read | proposals |
| `curator` | reads incidents and proposes lessons | read | proposals |

Only `build` and `fix` may edit files, and only inside the job's worktree. No role can push, comment or merge:
a role that wants an outward action *proposes* it, and your [policy](approvals.md) decides what happens. The
factory lets a program run a role only when the program's own tools can enforce that role's permission.

See which roles exist, where each comes from and what is wrong with it: `factory list agents`. See the prompt an
agent gets: `factory show prompt <agent>`.

## Lessons

When something goes wrong the factory records an *incident*. The **curator** reads new incidents and proposes
*lessons*, short rules added to the relevant role's prompt. They wait under **lessons** in the board's top bar,
and nothing changes until you approve a lesson.

## Your own pack

A *pack* is a private set of roles and lessons kept outside the engine, so you can change a prompt or add a role
without editing the factory. `factory init pack <directory>` makes a local one, `factory pull pack` fetches a remote one at a
pinned version, and `factory show pack` says which one is in use and why. With no pack, the built-in roles are
used.
