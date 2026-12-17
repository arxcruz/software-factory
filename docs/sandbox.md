# Running agents in a sandbox

Partly built (issue #13): the launcher below exists; no sandbox is shipped or tested yet. This page is the design brief and says what the factory already
guarantees and what still stands in the way. A sandbox such as NVIDIA OpenShell would hold the
**agent process** only. The factory itself (the orchestrator) stays on the host.

## The split

| Part | Where | Why |
|---|---|---|
| The orchestrator: `factory`, the runner, the board, the hub | host | it holds the credentials (forge and tracker logins, Kerberos, profiles) and does everything that leaves the machine: push, merge request, comment, label, transition |
| The agent: Claude Code or opencode, started by `runner.run_agent` | sandbox | it only reads, or edits files in a job's worktree, and **proposes**; it cannot push or post |

The factory already works this way: an agent has no way to push, and each proposal is carried out
under the `auto` / `ask` / `never` policy. `FACTORY_AGENT` is set in every agent's environment and
the owner-only `decide` command refuses to run for it (see CONTRIBUTING.md). A sandbox adds a wall
around what the agent can reach; it does not replace these rules.

## What a sandbox would mount

- the **project directory**, writable: `config.yaml`, `project.md`, `jobs/`, `repos/`, `research/`
- the **engine**, read-only: code, `agents/`, `schemas/`
- the agent's **profile** (its account and model), injected for the run and not stored in the project
- repositories whose `path:` points outside the project directory (see docs/projects.md), if the job uses them

It would **not** get: the owner's `gh` / `glab` logins, Kerberos tickets, the rest of the home
directory, other projects' directories, or `~/.config/software-factory/`.

## Network

The agent needs its provider's API and, to read a task or a merge request through a fetch the
factory has already made, nothing else: the factory fetches tracker, forge and CI data on the host
and hands the agent files. So the allow list for the agent is the provider's API only. The
orchestrator needs the tracker, the forge hosts and the CI API of the project.

## What stands in the way today

- **A job's files hold no host path** (checked, and kept so by `test_project_repos.py`): the factory
  works out where a worktree is from the project directory, so moving the project does not break
  `state.json`. **Git's own worktree files do hold them**: a worktree's `.git` file points at the
  clone's absolute `.git/worktrees/<name>`, and the clone points back. Mounted at a different path,
  `git` inside the sandbox fails until `git worktree repair <worktree>` is run in the clone. An agent
  that only edits files is not affected; one that runs git is. Mounting the project at the same path
  inside the sandbox avoids the question.
- **`agent.env` is read from the engine directory** when a project has no `profiles:` section. With
  profiles, the account lives in `~/.config/software-factory/profiles/`, outside the project; that
  is the arrangement to keep.
- **Read-only agents are given a list of folders to read** (other jobs, every clone: see
  `runner.read_dirs`), as absolute host paths.
- **The board and the hub write into the project** (pid files, logs under `dashboard/`) and the hub
  into `~/.config/software-factory/hub/`; they are orchestrator parts and stay outside the sandbox.

## The launcher

Every agent is started in one place, `runner.run_agent`. Set a launcher and its command line goes in
front of the agent's: `FACTORY_AGENT_LAUNCHER="box run --net off --"` in the environment, or in
`config.yaml`:

```yaml
agent:
  launcher: box run --net off --
```

The agent then runs as `box run --net off -- env FACTORY_AGENT=1 <agent command>`. The marker is
set again inside because a sandbox may clean the environment it passes on. Without a launcher
(the default) the agent starts directly, as before. If the launcher is not installed the run fails
with `could not start <launcher>`; an unbalanced quote is refused before anything starts.

What the launcher program must do is yours to decide (mounts, network, which environment it
passes). This repository does not ship one, and no sandbox has been run with it yet.

## Order of work

1. Decide: mount the project at the same path (nothing to repair), or at another path and run
   `git worktree repair` for each job's worktrees at start. `state.json` needs no change.
2. ~~A launcher interface behind `run_agent`~~ (done, above).
3. A first sandboxed run of the build agent; check the approval guard still holds (the tests in
   `tests/py/test_project_guard.py` must pass unchanged).
