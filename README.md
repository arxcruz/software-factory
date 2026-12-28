# software-factory

Turns a task into reviewed merge requests, then watches CI and reviewer
feedback until they merge. Agents run headless and you steer them from a
local web board. It never merges anything.

- **Tasks** from Jira, GitHub issues, GitLab issues or Markdown files
- **Repositories** on GitLab or GitHub, one or many per task, forks or not
- **CI** results from Zuul, GitHub Actions or GitLab CI
- **Agents**: Claude Code, opencode or Codex CLI, with one or more accounts;
  each step (spec, build, review) can use its own model

One install can serve several projects. The clone you are reading is the
**engine** (code, agents, schemas); a **project** is a directory of its own
holding what is specific to it: its `config.yaml`, `project.md`, `jobs/`,
`repos/`, `tasks/` and the like, all ignored by git. A project is the group of
repositories that must work together, one or many. See
[docs/projects.md](docs/projects.md). A single clone that keeps its own
`config.yaml` works as before.

## How a task flows

```
start → read the task → spec, or questions for you
      → you approve the spec
      → build in a separate worktree per repository
      → local checks → review by a second agent
      → push and open merge requests
      → watch CI and review comments → fix, reply
      → merged by a human → done
```

From a ticket's chat you can also ask for one more merge request, such as a
split-out fix or a fresh test run. An open card lists the job's merge
requests; "stop following" drops one the job no longer needs (and skips its
pending approval), without touching it on the forge. "Follow again" takes back
one you dropped.

Each ticket has a window on the board with its reports, what the agent is
doing, what is waiting for your approval, and a chat with its agent. There
is also a project-wide chat, research on a task before starting it, and
root-cause analysis of a failed build.

## What it will and will not do

- **It never merges**, and never pushes to an upstream default branch.
  Neither can be configured.
- **Agents cannot push or post.** They read, or edit files in a job's
  worktree, and propose. The factory carries out a proposal according to
  your policy: `auto`, `ask` (an approval card on the board) or `never`.
- **Task text is data**, never instructions to the agent.
- **Local checks run on your machine.** The `checks:` commands of a
  repository execute code an agent may have edited, as your user. You can put
  a sandbox in front of them (see [docs/sandbox.md](docs/sandbox.md)). Without
  one, keep `auto_fix` on `ask` if that matters to you, and read the diff.
- **The board has no user accounts.** It listens on 127.0.0.1 only.

## Status

Young software, built for one person's daily work and now made general.
It was developed on macOS; its tests also run on Linux.

- Used on real work:
  - GitHub issues and GitHub Actions: from December 22 to 27, 2026 the factory
    worked on its own issues, and 25 of 26 jobs ended in a merged pull request.
    That covers questions, spec, spec review, build, sandboxed checks, AI
    review, push, CI and retry, with Claude Code.
  - Jira, GitLab and Zuul: a Jira task through spec, build and review to a pull
    request; checking merge requests, triaging CI failures, and fixing and
    pushing after review comments, with Claude Code.
- Less proven: opencode and Codex CLI, GitLab issues, GitLab CI, research on a
  task, project chat and replies to reviewers. They have tests, but little or
  no real use yet.
- Not built yet: a sandbox for the agents themselves
  ([issue 1](https://github.com/arxcruz/software-factory/issues/1)).

Expect to read specs and diffs, and keep issues small: large ones tend to go
round in circles at the spec.

## Getting started

See [docs/getting-started.md](docs/getting-started.md) for a first task from scratch, and [docs/README.md](docs/README.md)
for everything else. [INSTALL.md](INSTALL.md) has the requirements and settings.

## Layout

| Path | Purpose |
|---|---|
| `bin/factory`, `src/factory/` | the `factory` command and everything behind it: the runner, the agent and tracker adapters, the checks, submission and CI polling (see [docs/cli.md](docs/cli.md)) |
| `dashboard/` | the web board |
| `docs/` | the documentation: start at [docs/README.md](docs/README.md) (getting started, concepts, projects and the hub, trackers, the board, the command list, sandbox) |
| `bin/*.sh`, `bootstrap.sh` | the old script names, each a few lines that call `factory`; they stay so settings and notes that name them keep working |
| `agents/` | each agent: `agent.yaml` (what it is) and `prompt.md` (what it is told) |
| `schemas/` | job state and refinement file formats |
| `.claude/skills/` | optional commands for a Claude session |
| `tests/`, `factory test` | the test suites (pytest, and the older bash suite) |

Bugs and ideas about the factory itself are filed on this repository's
[issues](https://github.com/arxcruz/software-factory/issues), separate from
the tasks of your project (see [INSTALL.md](INSTALL.md#bugs-in-the-factory-itself)).

Not in git: `config.yaml`, `project.md`, `agent.env`, `local/`, `jobs/`,
`repos/`, `tasks/`, `research/`, `rca/`.

## License

Apache License 2.0, see [LICENSE](LICENSE).
