# The project's `config.yaml`

Every project has one `config.yaml` in its directory. It is yours: the hub's settings and `factory edit project`
change only the sections they know and keep your comments and the rest. It is ignored by git. The annotated shape
is in [`config.yaml.example`](../config.yaml.example); this page says what each key means.

A small, complete example (a GitHub project with one repository of its own):

```yaml
project:
  name: scrubby
  owner: alice
  dashboard_port: 8765
tracker:
  type: github
  repo: alice/scrubby
ci:
  type: github-actions
profiles:
  default: claude
  allowed: [claude]
repos:
  - name: app
    origin: git@github.com:alice/scrubby.git
    checks: [make test]
```

Everything not written takes its default. Bad values are refused with every problem listed, by the hub, by
`factory create project` and by `factory edit project` alike.

## `project`

| Key | Meaning |
|---|---|
| `name` | the project's name |
| `owner` | your username on the tracker and the forge: tasks assigned to this user are *yours* |
| `dashboard_port` | the port of the project's board (the hub picks the first free one from 8765) |

## `prefixes`

`label` (default `factory`) is the prefix of the labels the factory puts on tasks (`factory:todo`,
`factory:in-progress`, `factory:done`); `branch` (default `factory/`) starts the names of its branches. An empty
string means no prefix. Changing the label prefix in the settings asks whether to rename the labels already on
tasks.

## `tracker`

| Key | Meaning |
|---|---|
| `type` | `jira`, `github`, `gitlab` or `local` |
| `repo`, `host` | `github`, `gitlab`: the repository that holds the issues (`owner/name`) and its host (default `github.com`) |
| `project`, `credentials`, `done_status` | `jira`: the project key, the file holding `JIRA_URL`, `JIRA_USERNAME` and `JIRA_PASSWORD`, and the status that closes a task |
| `dir` | `local`: the folder of Markdown tasks (default `tasks`) |
| `todo` | which tasks wait for you: `assigned` (default true), `labels` (any of them), and for Jira `query`, your own JQL |
| `backlog` | the optional Backlog column: `enabled`, `labels`, `limit` (1 to 100, default 20) |

`todo` and `backlog` are explained in [trackers.md](trackers.md).

## `ci`

`type` is `zuul`, `github-actions`, `gitlab-ci` or `none`. Zuul also takes `api`, `tenant`, `bot` and
`log_downloader` (see [INSTALL.md](../INSTALL.md#ci)).

## `profiles`

`default` is the agent profile new jobs use; `allowed` lists the profiles the project may use. A project needs one
before any task can start. See [projects.md](projects.md#unattended-work-and-agent-accounts).

## `agent`

Running in a sandbox (see [sandbox.md](sandbox.md#the-launcher)). Not in the hub's settings: write it in the file.

| Key | Meaning |
|---|---|
| `launcher` | a program put in front of every agent **and every repository check**, for example `box run --net off --`; the command to run inside is appended. Unset (the default), both run directly on this machine as you. `FACTORY_AGENT_LAUNCHER` in the environment wins over it |
| `checks_launcher` | the same, for the repository checks only; unset, they use `launcher`. The factory has two: `bin/sandbox-arapuca`, for [Arapuca](https://github.com/LeGambiArt/arapuca) on macOS and Linux, which you install yourself (see [sandbox.md](sandbox.md#arapuca-binsandbox-arapuca)), and `bin/sandbox-macos`, for macOS projects (see [sandbox.md](sandbox.md#macos-projects-binsandbox-macos)). `FACTORY_CHECKS_LAUNCHER` wins over it |
| `sandbox_checks` | `required` refuses to run a repository's checks when no launcher is set: the job stops and says why. Unset (the default), they run on this machine as you |

## `runner`

`timeout` (seconds per agent run, default 1800) and `max_log_downloads` (failed builds fetched per check,
default 3).

## `scheduler`

Unattended work. `enabled` (default `false`), `interval_minutes` (default 15) and `max_parallel` (default 2).
Off, nothing starts unless you start it. See [approvals.md](approvals.md#a-safe-first-setup).

## `policy`

What the factory may do without asking: `auto`, `ask` or `never` for each key, listed with their defaults in
[approvals.md](approvals.md#the-settings). Three more keys take other values: `log_download` (`auto` or `never`),
`factory_bug` (filing issues about the factory is always asked) and `new_task` (`show` waiting tasks, or `start`
them by themselves). Merging and pushing to an upstream default branch are always `never` and are not keys.

## `repos`

The repositories of the project, one entry each:

| Key | Meaning |
|---|---|
| `name` | its name (letters, digits, `.`, `_`, `-`); the clone goes in `repos/<name>` |
| `origin` | the clone URL; your own repository, or your fork |
| `upstream` | a fork only, and required for one: the original repository, where pull requests go. Leave it out for your own repository |
| `forge`, `host` | `github` or `gitlab`, and its host |
| `default_branch` | the branch to base work on (default `main`) |
| `checks` | commands run in the job's worktree before anything is pushed. An agent may have edited the code they run (tests, scripts), so with an `agent.checks_launcher` or `agent.launcher` set they run inside it; without one they run on this machine **as you**, and the gate's output says `NOT SANDBOXED`. A failing check blocks the push. The one exception: its output names none of the changed files **and** it also fails on the commit the change started from (the gate runs it there, in a temporary worktree, to find out). The gate then says `PRE-EXISTING FAILURE`, and lists the output lines that only the job's run has, so read them: a check that was already failing cannot block a new failure. The board says so too: in the job's activity, in the report under `chat` and on the approval card. The whole output of the last run is in `jobs/<ticket>/gate/<repo>.txt`. The factory's own variables that name the project (`FACTORY_DIR`, `FACTORY_PROJECT`, `FACTORY_CONFIG`, `JOBS_DIR`, `RESEARCH_DIR`) are not passed to a check, and it sees no registered projects: a check that runs the factory itself must not work on the real project. The board's own settings (`FACTORY_PORT`, `FACTORY_HUB_PORT`, `FACTORY_DASH_NO_OPEN`) are not passed either, so a check gives the same answer however the board was started. `FACTORY_AGENT=1` is always set for it, with or without a sandbox: `factory decide` refuses to run from a check |
| `flags` | `context-only` (read, never changed) and/or `never-merge` |
| `path` | where the clone lives, if not `repos/<name>` |

## Changing it

- The hub: **settings**, see [projects.md](projects.md#the-hub). It covers everything above, the list of
  repositories included (see [projects.md](projects.md#changing-the-repositories)).
- `factory edit project <name> --set SECTION.KEY=VALUE` (repeat `--set`), see [cli.md](cli.md).
- The file itself, in any editor. Commands read it each time they run.
