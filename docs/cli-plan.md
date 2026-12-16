# Plan: one `factory` CLI, shell scripts replaced by Python

Status: done on the branch `factory-cli` (steps 0 to 8). See "Progress" at the end.

## Decisions (agreed)

1. **Framework:** `argparse` from the standard library. No new runtime dependency.
2. **Names:** as in the map below. `report` files a bug or improvement, with `bug` kept as an alias. `refresh` polls only. `check` polls, acts and triages. Worktrees use `checkout` and `release`.
3. **Grammar:** the top level is a verb. A verb that acts on several kinds of thing takes an object (`factory list jobs|tasks|decisions|profiles|worktrees|rcas`).
4. **Shims:** `bin/run.sh` and `bin/dash.sh` stay for now, because settings and skills name them. **Nothing inside the factory may depend on them.** Internal code calls Python directly. The other `bin/*.sh` files become temporary shims and are removed at step 8.
5. **Tooling:** pytest as a dev dependency. Minimum Python version: 3.10 (assumed; not yet confirmed).
6. **Dashboard and runner:** call Python functions **in process**, not through `factory` or the scripts.

## Where we are

- 17 shell scripts in `bin/` plus `bootstrap.sh`, about 1.9k lines. Nine use `jq`. Five are already thin wrappers over Python (`cfg`, `pack`, `run`, `profile`, `test`).
- `bin/lib/` holds about 4.5k lines of Python, mostly `runner.py` (1.3k, already an `argparse` CLI). The modules are flat siblings imported through `sys.path`, not a package.
- `dashboard/server.py` shells out to many scripts. The runner, builder and fixer shell out to others. Five `SKILL.md` files name the scripts.
- `setup.sh` writes the deny rule `Bash(*dash.sh decide*)` into each workspace's `.claude/settings.json`.
- `tests/run.sh` is about 3k lines of bash with 276 checks, using fake `glab`, `gh` and `git` on `PATH`.

## Goals and non-goals

Goals: one entry point `factory <verb>`; no `jq` or bash logic left in the engine; every command has a complete test set, enforced by CI.

Non-goals: changing behavior; splitting `dashboard/server.py`; rewriting agent prompts (they do not call the scripts).

## Design

- `src/factory/` package with a `pyproject.toml`. A console script `factory`, plus a 5-line `bin/factory` shim that picks `.venv/bin/python`.
- Each command is a module in `factory/commands/<verb>.py` with `register()` and `run()`. Discovery is automatic. Heavy imports are lazy so `factory --help` stays fast.
- Exit codes: 0 success, 1 runtime error, 2 usage error, 3 not yet approved. A `--json` flag where output is data. Errors go to stderr. One shared `FactoryError`.
- All process calls go through one module (`proc`/`gitx`/`forge`) so tests can swap in a recorder.
- Shared core, built once: `state` (the `job.sh` transitions), `events` (JSONL appends with `flock`), config access without `cfg.sh`.

## Command map

| Today | New |
|---|---|
| `setup.sh` (`--configure`, `--import`) | `factory setup` |
| `bootstrap.sh` | `factory clone [repo]` |
| `update.sh` | `factory sync` |
| `serve.sh`, `serve.sh ensure`, `serve.sh stop` | `factory serve [--background]`, `factory stop` |
| `check.sh` (poll only, no AI) | `factory refresh [TICKET...]` |
| runner `check` (poll, act, triage) | `factory check <T>` |
| runner `start`, `research`, `rca`, `chat` | `factory start`, `research`, `rca`, `chat` (same flags, including `--url`) |
| runner `execute`, `retry`, `curate`, `agent`, `preflight` | `factory apply`, `retry`, `curate`, `run agent`, `preflight` |
| runner `jobs`, `tasks`, `standup`; `jira-todos.sh` | `factory list jobs\|tasks`, `factory summarize` (the standup) |
| `job.sh init`, `phase`, `repo`, `show` | `factory create <T>`, `advance <T> <phase>`, `scope <T> <repo> [--remove]`, `show <T>` |
| `refine.sh questions`, `answers`, `answer` | `factory ask`, `resume`, `answer` |
| `worktree.sh create`, `list`, `remove` | `factory checkout`, `list worktrees`, `release` |
| `gate.sh` | `factory verify <T>` |
| `submit.sh`, `recheck.sh` | `factory submit`, `factory recheck` |
| `dash.sh note`, `message`, `request`, `decide`, `decisions` | `factory note`, `announce`, `request`, `decide`, `list decisions` |
| `log-download.sh` (download and `--clean`) | `factory download <link>`, `factory clean <T\|build>` |
| `bug.sh` | `factory report <title>` (alias `bug`) |
| `profile.sh`, `pack.sh`, `cfg.sh`, `test.sh` | `factory create\|list profile(s)`, `sync\|init pack`, `get <key>`, `test` |

## Steps

Every step ships on its own with both test suites green. Old scripts become shims that `exec factory ...`, so nothing breaks while the move is under way.

0. **Inventory and safety net (S).** A matrix of script, flag, exit path and error message. Map each section of `tests/run.sh` to its future command. Add pytest beside the bash suite, with fixtures for a sandbox (jobs, config, profiles), a recording `glab`/`gh`/`git`, and a block on network and real agents. Add characterization tests that run the old script and snapshot stdout, exit code and files written. `bin/test.sh` runs both suites.
1. **Skeleton and package (M).** `pyproject.toml`, `src/factory/`, the registry, global flags, `bin/factory`. The existing runner commands are wrapped in process so `factory rca --url` works early. *Changed from the first plan:* `bin/lib` is not moved yet. The bash suite imports it flat in 19 places, so moving it now would mean editing the safety net. The move happens at step 7, when most bash sections are gone.
2. **Shared core (M).** `state`, `events` (with locking), `proc`/`gitx`/`forge`, config access. Full unit tests.
3. **State and board commands (M).** `create`, `advance`, `scope`, `show`, `ask`, `resume`, `answer`, `note`, `announce`, `request`, `decide`, `list decisions`. `decide` gets the guard below.
4. **Git and forge commands (L).** `checkout`, `release`, `sync`, `clone`, `verify`, `recheck`, `submit`, `report`.
5. **Polling and CI (L).** `refresh`, `list tasks`, `download`, `clean`.
6. **Lifecycle (M).** `serve`, `stop`, `setup` (including settings and skill-symlink writes), profiles, pack.
7. **Rewire callers and move the engine (M).** Move `bin/lib` into `src/factory/` with relative imports, and split `runner.main()` into real commands. The dashboard, runner, builder and fixer call Python in process. Update the `SKILL.md` files and the README. `setup` migrates existing workspace `settings.json` rules.
8. **Retire shell (S).** Delete the bash suite once its pytest equivalents have run for a while. Keep `run.sh` and `dash.sh` as compatibility shims. Remove the rest.

## A complete test set, per command

1. Parser test: `--help`, missing and unknown arguments, exit code 2.
2. Happy path on real fixture directories.
3. Every error path and message of the old script, with the exact exit code.
4. Side-effect assertions: files written, and the exact arguments passed to `git`, `glab` and `gh` through an argument-preserving recorder.
5. Idempotency and locking, where the old script had them.
6. `--json` schema.
7. Parity with the old script until it is deleted.
8. Isolation: no network, no real agent, no real `config.yaml`.

CI enforces it. A meta-test fails if a registered command has no test module. Coverage on each command module must be at least 90%.

## Risks

- **The approval guard is a security control.** `decide` is the only way an agent could approve its own request.
  - The deny rule only matches `dash.sh decide`, so it must also cover `factory decide` before any agent can call the new command. `setup` rewrites it in existing workspaces.
  - Second guard: the runner sets `FACTORY_AGENT=1` in agent subprocesses and `decide` refuses to run when it is set. Test both layers.
- Bash semantics that are easy to lose: `set -e`, `flock`, `-t 0` interactivity, quoting, stdin as `-`. The characterization tests are there to catch them.
- Import churn in step 1: do it as one mechanical commit.
- Startup time (lazy imports) and agent sessions that still hold old command paths.
- Size: about 8 sessions of work, steps 4 and 5 the heaviest.

## Progress

Done, on the branch `factory-cli` (every step ran both suites green):

| Step | What landed |
|---|---|
| 0 | pytest harness beside the bash suite: sandbox, recording fakes for `glab`/`gh`/`curl`, real-git fixtures, `cli()` fixture, meta-tests that every command has usage/happy/error tests |
| 1 | `src/factory/` package, registry, `bin/factory`, the runner's stages as `check`, `start`, `research`, `chat`, `rca`, `apply`, `retry`, `curate`, `preflight`, `run agent`, `list jobs`, `summarize` |
| 2-3 | shared core (`paths`, `jsonio`, `locks`, `proc`, `gitx`), `create job`, `advance`, `scope`, `show job`, `ask`, `resume`, `answer`, `note`, `announce`, `request`, `decide`, `list decisions`, with the agent guard |
| 4 | `checkout`, `release`, `list worktrees`, `sync`, `clone`, `verify`, `recheck`, `submit`, `report` (alias `bug`) |
| 5 | `refresh`, `list tasks`, `download`, `clean` |
| 6 | `serve`, `stop`, `setup`, `create profile`, `import profile`, `list profiles`, `show pack`, `show prompt`, `init pack`, `pull pack`, `list agents`, `get`, `test` |

| 7 | the engine modules moved from `bin/lib` into `src/factory/`; `factory.runner.execute` is the one entry point behind `check`, `start`, `rca`, ... and `run.sh` is a shim; the dashboard, curator and hook runner start work through `bin/factory`; skills, README and INSTALL name the new commands |
| 8 | what is left of the shell is deliberate (see below) |

The factory's own code (runner, builder, fixer, actions, the dashboard) calls the
Python functions in process; none of it uses a shell script any more.

### What is left of the shell, and why

- `bin/factory`: five lines that pick the venv's python and run `python -m factory`. It is the entry point, so it cannot be Python. `pip install -e .` also installs a `factory` command, which needs a clone to work from (the engine is a clone, not a library).
- `bin/*.sh` and `bootstrap.sh`: one call each into `factory shim`, so settings, skills and notes that name a script keep working. Nothing in the factory calls them. They can be deleted whenever those outside references are gone.
- `bin/cfg.sh`, `bin/test.sh`: wrappers around `python -m factory.config` and the two test suites.
- `bin/lib/*.py`: forwarding stubs for the bash suite's flat imports.
- `tests/run.sh` and `tests/legacy/`: kept on purpose. The pytest suite covers every command, but the bash suite also exercises whole runner flows with fake agents, the dashboard's HTTP API and the page's JavaScript, which have no pytest equivalent yet. Retiring it means porting those sections first (see docs/cli-test-matrix.md); deleting it now would lose coverage. The frozen copies in `tests/legacy/` go with the shims they check.

### Where the plan changed

- `bin/lib` moved in step 7 rather than step 1: the bash suite imports it flat in 19 places, so the move waited until a stub could stand in for each module (`bin/lib/<name>.py` forwards to `factory.<name>`).
- `create`, `show`, `list`, `init`, `pull`, `run` and `import` are verbs with objects (`create job`, `create profile`, `show job`, `show pack`, ...), because one verb acts on several kinds of thing.
- `sync pack` became `pull pack`, since `sync` already updates repositories.
- The standup is `summarize`, because `report` files an issue.
- Each ported script was frozen in `tests/legacy/` for parity tests, and `bin/<script>.sh` became a few-line shim that calls `factory shim <script>`. Settings and skills that name a script keep working.

### Behavior differences from the old scripts (all deliberate)

- `verify`: yamllint runs in `parsable` mode and every line of a multi-line change counts (the script compared against a line count); it skips yamllint, with a message, when it is not installed; it no longer creates a venv.
- `submit`: a GitHub fork URL over https is understood (the script only handled ssh).
- `checkout`: git's own progress lines are not passed through.
- `clone`/`setup` name `factory` commands in their last line.
- `list tasks` prints the same records as the script; the cache file is compact-JSON-equivalent rather than byte-identical.
