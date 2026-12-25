# Running agents in a sandbox

Partly built (issue #13): the launcher below exists; no sandbox is shipped or tested yet. This page is the design brief and says what the factory already
guarantees and what still stands in the way. A sandbox such as NVIDIA OpenShell would hold the
**agent process** and the **repository checks** the gate runs on an agent's work. The factory itself (the orchestrator) stays on the host.

## The split

| Part | Where | Why |
|---|---|---|
| The orchestrator: `factory`, the runner, the board, the hub | host | it holds the credentials (forge and tracker logins, Kerberos, profiles) and does everything that leaves the machine: push, merge request, comment, label, transition |
| The agent: Claude Code or opencode, started by `runner.run_agent` | sandbox | it only reads, or edits files in a job's worktree, and **proposes**; it cannot push or post |
| A repository's `checks:`, run by the gate (`factory verify`) in a job's worktree | sandbox | the agent has no shell, but the checks execute code it may have written (a test, `tests/run.sh`): that code is the agent's, not the owner's |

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

Every agent is started in one place, `runner.run_agent`, and every repository check in another, the
gate (`core/verify.py`). Both read the launcher from `core/launcher.py`. Set one and its command line
goes in front: `FACTORY_AGENT_LAUNCHER="box run --net off --"` in the environment, or in
`config.yaml`:

```yaml
agent:
  launcher: box run --net off --
```

The agent then runs as `box run --net off -- env FACTORY_AGENT=1 <agent command>`, and each check as
`box run --net off -- env <-u ...> FACTORY_AGENT=1 bash -c '<check>'`, in the job's worktree in both
cases. The `-u` flags take out the factory's own project variables and the board's settings (`FACTORY_DIR`,
`FACTORY_PORT` and the like, see [config.md](config.md)).
The marker is set again inside because a sandbox may clean the environment it passes on; for a check
it means code an agent wrote cannot pass for the owner (`factory decide` refuses it). The gate says
`sandboxed: each check runs through the launcher (box)` before the first check.

The checks can have a launcher of their own, `agent.checks_launcher` (or
`FACTORY_CHECKS_LAUNCHER`); without one they use `agent.launcher`. A launcher written as a relative
path (`bin/sandbox-macos`) is one the factory ships, found in the factory's own folder.

With a launcher, a check is not skipped because its tool is missing on the host: what the host has
says nothing about the sandbox, so the check is tried there. A tool missing inside fails with
`command not found`, which names none of the job's files and happens on the base commit too, so it
shows as a `PRE-EXISTING FAILURE` and does not fail the gate, as a skipped check would not have.
Install what the checks need in the sandbox.

If the launcher is not installed the run fails with `could not start <launcher>`; an unbalanced
quote is refused before anything starts. Before the first check the gate also has the launcher run
`test -e .git` in the worktree: a launcher that starts but cannot run `bash` there (no sandbox set
up, no bash inside, a different working folder) would otherwise make every check fail, on the
base commit too, and the gate would pass having checked nothing. It fails instead with
`the checks launcher (<launcher>) could not run a command in the job's worktree`. For the checks the
build then stops at once, with that reason (incident `checks-unrunnable`), instead of asking the
builder to try again.

**Without a launcher** (the default) the agent starts directly, as before, and **the checks run on
this machine as you**, with your logins, keys and home directory: tests a builder wrote run like
anything you run. They too get `FACTORY_AGENT=1`, so `factory decide` refuses them, but code can unset
a variable, and it can read the key file that unlocks the board: only a sandbox limits what a check
can reach, and `agent.sandbox_checks: required` (below) is the answer when that matters. The gate's output says so (`NOT SANDBOXED: ...`, also in `factory verify`), and
the board's progress line reads `running checks (attempt 1/3) (not sandboxed: on this machine as
you)`. To refuse that instead, set

```yaml
agent:
  sandbox_checks: required
```

and a job whose repository has checks stops with `refusing to run the repository's checks` until a
launcher is set. It is off by default so that existing projects keep working.

Without a sandbox a change to a file the checks always execute (`conftest.py`, `setup.py`,
`pyproject.toml`, `Makefile` and the like) also stops the job before the checks run: read it by hand
first. In a sandbox the checks run it, and the job's activity names the file.

What the launcher program must do is yours to decide (mounts, network, which environment it
passes). Checks often run `git` (linters, pre-commit), so mount the project at the same path inside
(see above). `bin/setup.sh --configure` and `--import` keep the `agent:` section when they rewrite
`config.yaml`. The factory has two launchers for the checks: `bin/sandbox-arapuca`, for Arapuca on
macOS and Linux, and `bin/sandbox-macos`, for macOS projects (both below). No sandbox for agents is
shipped or tested yet.

Whether a project's checks run in a sandbox, and in which, is that project's choice: pick it in the
project's settings, tab *Sandbox* (no sandbox, Arapuca with any extra flags, macOS's sandbox-exec,
or a command of your own), which writes `agent.checks_launcher` and `agent.sandbox_checks` in its
`config.yaml`; the tab says when the chosen sandbox is not on this machine. A project that sets no
launcher runs its checks as before. The agents' own `agent.launcher` is not in the form: set it in
the file.

## Arapuca: `bin/sandbox-arapuca`

The factory supports [Arapuca](https://github.com/LeGambiArt/arapuca), a process sandbox for macOS
(Seatbelt) and Linux (Landlock, seccomp, namespaces), but does not ship it: install it yourself from
its [releases](https://github.com/LeGambiArt/arapuca/releases), put `arapuca` on the `PATH` or set
`ARAPUCA_BIN` to its full path, and name the launcher:

```yaml
agent:
  checks_launcher: bin/sandbox-arapuca
```

Without Arapuca the launcher says how to install it and exits 126, and the gate stops before any
check runs: the checks never fall back to running unsandboxed.

Inside, a check:
- may write only in the job's worktree. `HOME` and `TMPDIR` are private temporary folders, so the
  owner's logins, keys and personal files are not there to read;
- can read the system and toolchain folders Arapuca allows, the clone's `.git` folder (read-only:
  a job's worktree keeps its git data there), and on macOS Xcode's folders (read-only), which
  `/usr/bin/git` and the Swift tools need. Nothing else of the disk, other repositories included;
- has no network.

What a project needs beyond that goes in the setting as Arapuca flags, after the launcher (two examples, one per project):

```yaml
agent:
  # a Swift package: its linker writes in /private/tmp whatever TMPDIR says
  checks_launcher: bin/sandbox-arapuca -v /private/tmp
  # tests that start a server, with a virtualenv outside the worktree
  checks_launcher: bin/sandbox-arapuca --allow-network-listeners -v /path/to/.venv:ro
```

On macOS `--allow-network-listeners` is not kept to `127.0.0.1` (a Seatbelt limit), so a test server
can be reached from the network while it runs. A Swift package's check is `swift test
--disable-sandbox`, as under `bin/sandbox-macos` (below). On macOS, Arapuca 0.2.9 lets a process
signal only itself, so a suite that stops a server it started hangs; the fix is
[LeGambiArt/arapuca#126](https://github.com/LeGambiArt/arapuca/pull/126), merged on 2026-12-21 and in
no release yet (0.2.9 is older): until the next one, build Arapuca from its main branch.

Tried on a Swift app (225 tests) and on the factory's own suites (pytest, `tests/run.sh`, the
JavaScript tests).

**The listener flag also opens the way out to this machine.** With `--allow-network-listeners` a check
has no internet, but it can connect to local ports, the factory's board included. A sandboxed check
still cannot approve anything: every `POST` to a board or to the hub needs the secret key (header
`X-Factory-Key`), and the key lives in `~/.config/software-factory/web.key`, a place the launchers do not
let a check read. `factory key` prints it (the owner pastes it once into each page, see
[board.md](board.md)); an agent is refused it, and setup adds a deny rule for it to each Claude
workspace (`Bash(*factory key*)`, a guard against printing it by accident, not the real protection).
The sandbox test (`tests/py/test_webkey.py`, needs Arapuca) runs a check that tries to read the key
and to `POST /api/decide/1`: it gets 403 and the request stays pending.

**What is still open:**

- **A check can still read.** A `GET` of the board's state is not protected, only what changes
  something is.
- **A check that runs without a sandbox** runs as you and can read the key file. The answer is
  `agent.sandbox_checks: required` (above): the job stops instead of running the checks unsandboxed.
- **Local ports.** Nothing limits which local ports a sandboxed check can reach.
- **The key sits in `localStorage` of each page, per port.** You paste it once for the hub and once for
  each board. If a program takes the board's port (say, while the board restarts) the key can reach it
  in two ways: you load that program's page, which can read the `localStorage` of that address, **or**
  your page is still open and a click on it sends the key, in the `POST` header, to the new program.
  Loading its page is therefore not the only case. If this may have happened, run
  `factory key --rotate`: the old key stops working and every page asks for the new one.

### A Python project: the factory on itself

The factory's own two suites pass in the gate with this, on macOS:

```yaml
agent:
  checks_launcher: bin/sandbox-arapuca --allow-network-listeners -v /path/to/software-factory/.venv:ro
  sandbox_checks: required
repos:
  - name: software-factory
    checks:
      - "ln -sfn /path/to/software-factory/.venv .venv && bash bin/test.sh fast"
```

- `-v ...:ro` lets the checks read the virtualenv, which the worktree only links to; they cannot
  change it. Use the full path in both places.
- `fast` runs every test of the two suites at the same time. It needs `pytest-xdist` in that virtualenv
  (`pip install -e '.[dev]'`); without it pytest still runs, one test at a time.
- the listener flag is there because the suites start test boards (see above: they use a key of
  their own, in a temporary file).
- `required` makes the job stop, instead of running the checks as you, if the launcher goes missing.

Nine tests are skipped inside, those of the sandboxes themselves (`test_sandbox_arapuca.py`, 4, and
`test_sandbox_macos.py`, 5): macOS refuses a sandbox inside a sandbox. Run them outside when you
change a launcher:

```bash
.venv/bin/python -m pytest tests/py/test_sandbox_arapuca.py tests/py/test_sandbox_macos.py
```

## macOS projects: `bin/sandbox-macos`

A project that only builds on a Mac (Swift, Xcode) cannot use a Linux sandbox such as OpenShell.
For its checks the factory ships `bin/sandbox-macos`, which runs each check under macOS's own
`sandbox-exec` with the profile `sandbox/macos-checks.sb`:

```yaml
agent:
  checks_launcher: bin/sandbox-macos
repos:
  - name: app
    checks: ["swift test --disable-sandbox"]
```

Inside, a check:
- may write only in the job's worktree, the temporary folders and the Swift/Xcode build caches
  (`~/Library/Caches/org.swift.swiftpm`, `~/Library/org.swift.swiftpm`, Xcode's DerivedData);
- cannot read the home folder's logins, keys and personal files (`~/.ssh`, `~/.config`, `~/.aws`,
  `~/.claude`, the keychains, `~/Library/Application Support`, Mail, Messages, cookies, shell
  history, Documents, Desktop, Downloads, Pictures; see the profile for the whole list). The rest of
  the disk can be read: the toolchain, the SDKs and the code are all over it;
- has no network, not even to this machine (local Unix sockets only). Dependencies must already be
  fetched (`swift package resolve` outside, once) or be vendored.

It is for the checks only, not for `agent.launcher`: an agent needs the network to reach its model.

SwiftPM puts its own manifest step in a sandbox, and macOS refuses a sandbox inside a sandbox, so
a Swift package's check is `swift test --disable-sandbox`; only SwiftPM's inner sandbox is turned
off. `git` writes into the clone's `.git` folder, outside the worktree, so a check that commits or
changes the index fails; reading (`git diff`, `git status`) works. `xcodebuild` and running a built
app under it have not been tried yet.

`sandbox-exec` is marked deprecated by Apple but ships with every macOS and is still what most tools
use to sandbox a command on a Mac; Apple offers nothing else for a command (App Sandbox is for signed
apps; Apple's `container` runs Linux).

## Order of work

1. Decide: mount the project at the same path (nothing to repair), or at another path and run
   `git worktree repair` for each job's worktrees at start. `state.json` needs no change.
2. ~~A launcher interface behind `run_agent`~~, ~~and in front of the gate's checks~~, ~~a macOS
   sandbox for the checks~~ (done, above).
3. A first sandboxed run of the build agent; check the approval guard still holds (the tests in
   `tests/py/test_project_guard.py` must pass unchanged).
