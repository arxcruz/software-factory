# The `factory` command

One command for every stage of the work. `factory <verb> [<object>] [arguments]`: the verb says what
to do, the object (when a verb acts on several kinds of thing) says on what. Every command has
`--help`. The shell scripts this replaced still work; the last column is the script a command took over.

| Command | What it does | Replaces |
|---|---|---|
| `factory advance` | Move a job to another phase (recorded in its history). | `bin/job.sh phase` |
| `factory announce` | Post a message on the board's global feed. | `bin/dash.sh message` |
| `factory answer` | The owner's answers: save them and continue the job. | `bin/refine.sh answer` |
| `factory apply` | Carry out the actions the owner has approved. | `bin/run.sh execute` |
| `factory ask` | Validate a job's questions and park it until the owner answers. | `bin/refine.sh questions` |
| `factory chat` | Answer the owner's pending messages on a job. | `bin/run.sh chat` |
| `factory check` | Poll a job's merge requests and CI, then triage anything new. | `bin/run.sh check` |
| `factory checkout` | Make sure a job has a worktree for a repository. | `bin/worktree.sh create` |
| `factory clean` | Delete a job's downloaded CI logs. | `bin/log-download.sh --clean` |
| `factory clone` | Clone the configured repositories, or bring existing clones up to date. | `bootstrap.sh` |
| `factory create job` | A job: its folder and first state. | `bin/job.sh init` |
| `factory create project` | A project: its directory, config.yaml, skill link and approval rules (`--dir`, `--answers`). | new |
| `factory create profile` | An agent profile (an account and model a run may use). | `bin/profile.sh new` |
| `factory curate` | Read new incidents and propose lessons (project level). | `bin/run.sh curate .project` |
| `factory decide` | Approve or decline a request. The owner's action only: never an agent's. | `bin/dash.sh decide` |
| `factory download` | Download a CI build's logs (needs ci.log_downloader and a kerberos ticket). | `bin/log-download.sh` |
| `factory get` | Print one value from config.yaml (a list prints one item per line). | `bin/cfg.sh get` |
| `factory import profile` | A profile made from this clone's agent.env. | `bin/profile.sh import` |
| `factory init pack` | A private local pack of agents and lessons. | `bin/pack.sh init` |
| `factory interview` | Interview the owner about a new issue: questions, then a draft of it. | new |
| `factory allow <ticket> <repo> <kind> <id> <sha256>` | Let one held text from an outside author reach the agents: exactly the text whose hash you saw on the board. Refuses an unknown, ambiguous or changed item. The owner's action only: never an agent's. | new |
| `factory key` | Print the secret key every POST to a board or the hub needs (made on first use); `--rotate` makes a new one. The owner's action only: never an agent's. | new |
| `factory list agents` | Every agent, where it comes from, what is wrong with it. | `bin/pack.sh agents` |
| `factory list decisions` | Every request and its verdict, as JSON. | `bin/dash.sh decisions` |
| `factory list jobs` | One line per job: ticket, phase, summary, merge requests. | `bin/run.sh jobs` |
| `factory edit project` | A project's scheduler, policy, profiles, tracker, CI, prefixes or pack folder, with `--set SECTION.KEY=VALUE` (repeatable) or `--set pack=<dir>` (a folder as typed, relative to the project's folder; `--set pack=` removes it; run `factory init pack <dir>` first, this command never makes one); `--relabel yes|no` answers the question a changed label prefix asks. The rest of its config.yaml is kept. | new |
| `factory remove project` | Unregister a project; its directory and files are kept. `--delete-dir` also deletes the directory, for good, when it is in the default place (asks first on a terminal; without one it just deletes). Refused while its board runs. | new |
| `factory remove job` | `factory remove job <ticket>` deletes a finished job (phase done) for good: its folder, and its worktrees (also a left-over `gate-base/` one) are taken off each clone's list. It lists what goes and asks `Delete it? [y/N]`; without a terminal it refuses unless `--yes` is given. Refused while the job is not in Done, a run or step holds its locks, an approval waits, or a merge request is still open: the forge is asked, read only, so a Done job's old record does not decide (never-merge and dropped or replaced merge requests count too; when the forge does not answer it refuses, try again). A failure halfway says what is left; run it again to finish. The task, pull requests and branches stay: a task still open in the tracker shows again in To do, and with `policy.new_task: start` the board starts it again by itself on the old `factory/<ticket>` branch; close or unassign the task first to avoid that. The owner's action only: an agent gets exit 1. | new |
| `factory remove profile` | `factory remove profile <name>` deletes the profile's own file, `<name>.env` in the profiles folder, and nothing else (a symlinked file loses only the link; the agent's own login and settings stay). Asks `remove profile X? [y/N]`; without a terminal it refuses unless `--yes` is given. Refused while any registered project's settings use the profile (default, allowed or a step); the message names the projects. The owner's action only: an agent gets exit 1. | new |
| `factory list projects` | The registered projects, with their directories. | new |
| `factory list profiles` | The agent profiles on this machine. | `bin/profile.sh list` |
| `factory list tasks` | Tasks waiting for you in the tracker. | `bin/jira-todos.sh` |
| `factory list worktrees` | A job's worktrees with branch and uncommitted files. | `bin/worktree.sh list` |
| `factory note` | Add a line to a job's activity feed. | `bin/dash.sh note` |
| `factory preflight` | Check that a run could start (profile and agent). | `bin/run.sh preflight` |
| `factory pull pack` | Clone or fetch the remote pack and check out its pinned ref. | `bin/pack.sh sync` |
| `factory rca` | Find the root cause of a failed CI build. | `bin/run.sh rca` |
| `factory recheck` | Post `recheck` on a job's test-only merge request(s). | `bin/recheck.sh` |
| `factory refresh` | Poll a job's merge requests: state, CI results and new comments (no agent). | `bin/check.sh` |
| `factory release` | Drop a job's worktree for a repository (the branch stays). | `bin/worktree.sh remove` |
| `factory report (alias: bug)` | File a factory problem or improvement as an issue. | `bin/bug.sh` |
| `factory request` | Ask the owner to approve something (an agent's request). | `bin/dash.sh request` |
| `factory research` | Investigate a task before it is specced. | `bin/run.sh research` |
| `factory resume` | Continue a parked job once answers.json is complete. | `bin/refine.sh answers` |
| `factory retry` | Run a failed action of a job again. | `bin/run.sh retry` |
| `factory run agent` | Run one of the pack's agents on a job. | `bin/run.sh agent` |
| `factory scope` | Put a repository in a job's scope, or take it out. | `bin/job.sh repo` |
| `factory serve` | Serve the board at http://127.0.0.1:8765/ (live job state, drag and drop), or the hub with --hub. | `bin/serve.sh` |
| `factory setup` | Prepare the engine (venv, tools); for a single clone, also its config, skill link and approval rules. | `bin/setup.sh` |
| `factory show job` | A job's state, as JSON. | `bin/job.sh show` |
| `factory show pack` | What the pack of agents and lessons is, and why. | `bin/pack.sh status` |
| `factory show prompt` | An agent's layered prompt. | `bin/pack.sh prompt` |
| `factory start` | Start a new job: read the task, then spec it or ask questions. | `bin/run.sh start` |
| `factory stop` | Stop the background board. Jobs keep running; it only warns about them. | `bin/serve.sh stop` |
| `factory submit` | Open a merge request for a job's branch (never merges). | `bin/submit.sh` |
| `factory summarize` | Summarize what the factory did lately (the standup). | `bin/run.sh standup` |
| `factory sync` | Update repository clones and job worktrees from their remotes. | `bin/update.sh` |
| `factory test` | Run the factory's test suites (no network; git hosts are faked). | `bin/test.sh` |
| `factory verify` | Check a job's changes in one repository (YAML, lint, the repo's own checks). | `bin/gate.sh` |

## Unlocking the board

Every `POST` to a project's board and to the hub (every button that changes something) needs a secret key,
sent as the `X-Factory-Key` header. The factory makes it on first use and keeps it in
`~/.config/software-factory/web.key` (`FACTORY_KEY_FILE` names another place). The file is always mode 0600.
The folder is made mode 0700 only when the factory creates it; an existing folder keeps its mode, since other
tools' files may be in it. Either way the file mode is what protects the key. It is never in an argument, an
environment variable, a log or a project folder.

- `factory key` prints it. Paste it once into each page that asks (see [board.md](board.md#unlocking-the-board)).
- `factory key --rotate` makes a new one and every page asks again. The servers read the file when it
  changes, so nothing restarts. Do it if the key may have leaked (see the port takeover in
  [sandbox.md](sandbox.md)).
- Both refuse to run when `FACTORY_AGENT` is set, as `decide` does, and setup adds `Bash(*factory key*)` to
  the deny rules of each workspace's `.claude/settings.json` next to the ones for `decide`. A deny rule is a
  guard against printing the key by accident, not the real protection: that is the key file, which a
  sandboxed check cannot read.
- **Existing workspaces** get the new rule only when setup runs again: run `factory setup` (for a project,
  `factory --project <name> setup`) in each of them.

## Conventions

- Exit code 0 is success, 1 a problem you can act on (the message says what), 2 a command used wrongly, 130 interrupted.
- Errors go to stderr as one line; output meant for another program goes to stdout.
- Nothing here merges anything, and `decide` refuses to run for an agent (`FACTORY_AGENT` is set in every agent's environment).
- `factory get factory_issues.<type|host|repo>` answers from the engine config (`~/.config/software-factory/config.yaml`, override with `FACTORY_ENGINE_CONFIG`), not from the project's `config.yaml`, and so does `factory report`. A project's own `factory_issues:` still overrides it, with a warning from `report`.
- `factory --project <name|directory> <verb>` works on another project; see [projects.md](projects.md) for how a project is chosen when the flag is not given.
- Tests: `factory test` runs the pytest suite and the older bash suite; `factory test py -k name` runs part of it. `factory test fast` runs every test of both at the same time, without the coverage report.
