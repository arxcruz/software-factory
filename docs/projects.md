# Projects

One factory install can serve several projects. The **engine** is this repository: the code, the
built-in agents and the schemas. A **project** is a directory of data the engine works on: its
`config.yaml`, `project.md`, `jobs/`, `repos/`, `tasks/`, `research/`, `local/` and `agent.env`.

A project is the **group of repositories that must work in harmony**, not one repository. Its
`config.yaml` lists them under `repos:`, each with its own forge, host, checks and flags
(`context-only`, `never-merge`). A job's scope picks the repositories it touches, with one worktree
and branch each. A monorepo is a project with a single entry. A task that spans repositories of two
different projects is not supported: put those repositories in one project.

Two projects share nothing: they can use the same ticket key and the same repository name.

## Choosing the project

The first rule that applies wins:

1. `factory --project <name|directory> <verb> ...` (the flag goes before the verb).
2. `FACTORY_DIR=<directory>` in the environment (what the factory sets for the agents and
   background processes it starts, so they stay on the project that started them).
3. `FACTORY_PROJECT=<name|directory>` in the environment.
4. The registered project whose directory contains the current directory (the deepest one, if
   projects are nested).
5. The engine's own directory, as before. A single clone that holds its own `config.yaml` keeps
   working with nothing registered and nothing set.

A name must be in the registry; a directory is used as it is. An unknown name or a missing
directory stops the command with a message that lists the registered projects.

When a project is chosen by 1, 3 or 4, the factory exports it as `FACTORY_DIR` and drops
`FACTORY_CONFIG`, `JOBS_DIR` and `RESEARCH_DIR`, which belong to whichever project they were set
for.

## Creating and listing projects

```
factory create project scrubby --dir /Users/alice/projects/scrubby
factory list projects
```

`create project` makes the directory (default `~/.software-factory/projects/<name>`), asks the setup
questions to write its `config.yaml` and `project.md`, links the `/factory` skill into the
directory's `.claude/`, adds the rules that stop a Claude session from approving anything, and
registers the project. A directory that already has a `config.yaml` is adopted as it is. A project
name is letters, digits, `_` and `-`; a directory belongs to one project; the engine's own directory
cannot be one.

Without a terminal, give the answers in a JSON or YAML file instead of the interview:
`factory create project scrubby --dir DIR --answers answers.json`. Every key is optional;
the project's name defaults to the name given on the command line:

```json
{
  "project":   {"owner": "alice", "dashboard_port": 8765},
  "prefixes":  {"label": "factory", "branch": "factory/"},
  "tracker":   {"type": "github", "repo": "alice/scrubby"},
  "ci":        {"type": "github-actions"},
  "policy":    {"push": "ask"},
  "profiles":  {"default": "work", "allowed": ["work"]},
  "scheduler": {"enabled": false, "interval_minutes": 15},
  "repos":     [{"name": "app", "origin": "git@github.com:alice/scrubby.git",
                 "checks": ["make test"], "flags": []}]
}
```

Bad answers are refused with every problem listed, and nothing is created.

**Your own repository or a fork.** Each repository is one or the other, and the setup asks.
A repository of your own has only an `origin`: the factory pushes its branch there and opens the
pull request (or merge request) inside it. A **fork** also has an `upstream`, the original repository,
and it is required: the branch goes to your fork and the pull request goes to the upstream. In the
answers add `"fork": true` with `"upstream": "..."`, or `"fork": false` (no upstream); leaving
`fork` out means a fork when an upstream is given. A fork without an upstream, or an own
repository with one, is refused. The setup question, the board's create form and `config.yaml` all
use the same rule. Later changes are made in the project's settings, *Repositories* tab (below), or in `config.yaml`.

Creating a project also **clones every repository** in `repos:` (into `repos/<name>`, or its
`path:`). A repository that cannot be cloned (wrong address, no access, does not exist) refuses the
whole creation with git's reason, and nothing is left behind. A project with no repositories has
nothing to clone. Later, `factory clone` brings the clones up to date.

`factory setup` prepares the engine only (its venv, and a warning for each of git, `gh`/`glab` and
Claude Code/opencode that is missing). A single clone that is its own project keeps its config and
links as before; with projects registered, `setup` run outside one just points at `create project`,
and `factory --project <name> setup` repeats the link and rules for that project.

## The hub

`factory serve --hub` (add `--background` to leave it running; `factory stop --hub` stops it) serves
one page at http://127.0.0.1:8760/ (`FACTORY_HUB_PORT` changes the port) that works without a
project chosen:

- the registered projects, each with the state of its board: stopped, running (with an `open`
  button), or busy when its dashboard port is taken by something else, for example another project
  set to the same port;
- **start board** and **stop**, which run `factory --project <name> serve --background` and
  `factory --project <name> stop`, so each project's board keeps its own port, pid file and log in
  its own directory;
- a **settings** button: a window over the page with one tab per section: *Tasks* (where they come
  from and which ones are waiting), *CI*, *Unattended work*, *Approvals* (what the factory may do
  without asking, each with a line of help), *Agent accounts*, *Repositories* and *Sandbox* (where the
  repositories' checks run: no sandbox, Arapuca, macOS's sandbox-exec or a command of your own; see
  [sandbox.md](sandbox.md)), *Trust* and *Lessons* (the **Pack** folder where approved lessons are
  stored; see [config.md](config.md#pack)). Cancel, Escape or a click outside
  closes it. Only the fields that apply to the chosen tracker and CI are shown (Zuul's only for Zuul,
  a repository only for GitHub and GitLab). The same as `factory edit project` (below);
- a **remove** button (and `factory remove project <name>`): takes the project out of the list. It is
  refused while the project's board runs. Its directory is kept, unless you ask for it to go too
  (below);
- how many approvals are waiting in each project, so you know which board needs you;
- **new project**, a form that makes a project like `factory create project --answers`: name, owner,
  directory, where tasks come from, CI and the repositories. It is checked by the same code as the
  command line, and every problem is shown at once.

Every project gets the first dashboard port (from 8765) that no other registered project uses, so
boards can run side by side.

Like a project's board, the hub has no login. It binds 127.0.0.1 only and answers only requests
whose `Host` and `Origin` are this machine's, so a web page on another site cannot make it create
projects. A directory typed in the form must be new or empty, inside your home directory and not
inside the factory's own; to adopt an existing directory use the command line.

## Deleting a project's directory

A project in the default place (`~/.software-factory/projects/<name>`, or under
`FACTORY_PROJECTS_HOME`) can be deleted with its directory: tick **Also delete the directory** in the
hub's remove window, or run `factory remove project <name> --delete-dir`. Only the place counts, so a
directory you filled yourself and adopted there can be deleted too. A project anywhere else does not
get the choice: remove it, then delete the directory yourself.

It is permanent: nothing goes to the trash. Before you confirm, the factory lists what goes with the
directory: settings, job files and history, the tasks of a local tracker, and each git repository or job
worktree found in it with uncommitted files, commits that are on no remote, or stashes. That warns; it does not stop you.
On the command line it asks only on a terminal: from a script, `--delete-dir` deletes without asking.

It is refused, with nothing changed, while the project's board runs, while its port is in use by
something the factory cannot identify, when a broken config.yaml hides that port, while an agent is working on one of its jobs, when the default
place is a link to somewhere else, and when the directory holds another registered project, one of its repositories, or the factory itself. Links
inside the directory are removed, not followed. A board you started in a terminal on another port with
`FACTORY_PORT` is not noticed: stop it yourself first. If something cannot be deleted, the project stays
registered and the error names it.

## Changing the repositories

Settings, **Repositories** tab: one row per repository with its name, clone URL, default branch, check commands,
flags and whether it is a fork (and then its upstream). Add a row, change one, or remove one, then **save**. The
list is saved as a whole, with the same checks as a new project's repositories, and a backup of `config.yaml`.
Only when a row was edited, added or removed does saving rewrite every repository's checks from the boxes, which
cuts a check written with a comma by hand; saving without a change in this tab leaves them alone. See [Writing checks](checks.md#commas).

- **A new repository is cloned when you save.** A wrong address or no access stops the save with git's reason and
  changes nothing.
- **Changing an address, or own repository / fork**, updates the existing clone's `origin` and `upstream` remote to
  match; unchecking *fork* removes the `upstream` remote.
- **Removing a repository** only takes it out of the project: its clone and any job's worktrees stay on disk. It is
  refused while a job that is not done still has the repository in its scope.
- **The name of an existing repository cannot be changed** (jobs and worktrees are named after it). Remove it and
  add it again.

`factory edit project --set` does not take the list: use the settings or edit `config.yaml`.

## The registry

`~/.config/software-factory/projects.yaml` (override with `FACTORY_PROJECTS_FILE`) maps names to
directories. `create project` writes it; you can edit it by hand:

```yaml
projects:
  scrubby: /Users/alice/projects/scrubby
  work: ~/projects/work
```

## Moving a project

Move the directory, change its entry in `~/.config/software-factory/projects.yaml` (or remove it and
`create project --dir <new>`, which keeps the `config.yaml`), then for each job with worktrees run
`git worktree repair <worktree>` in the clone (`repos/<name>`). Until then git cannot read the
worktree and `list worktrees` shows no branch for it.

## Moving an existing single clone into a project directory

You do not have to: a clone that keeps its own `config.yaml` works as before. To move one:

1. Finish or drop the jobs in flight, or expect to repair them: a job's own files hold no host
   path, and the factory finds a worktree by where it should be, but git's own worktree files do
   (see "Moving a project" below).
2. Make the project directory and move into it what is specific to your project: `config.yaml`,
   `project.md`, `tasks/`, `research/`, `local/`, and `repos/` if you want the clones inside it
   (or leave them where they are and give each repository an absolute `path:`).
3. `factory create project <name> --dir <directory>`: it sees the `config.yaml`, keeps it, links the
   skill, adds the approval rules and registers the project.
4. `git worktree prune` in each moved clone, and check with `factory --project <name> list worktrees <ticket>`.

Nothing is rewritten for you; this has been checked for the adoption step only.

## Unattended work and agent accounts

- **Unattended work** is the scheduler (`scheduler:` in `config.yaml`). Off, nothing starts unless
  you start it from the board; on, the factory looks for waiting tasks every N minutes and works
  on them, within the approvals. A new project has it **off**; the new-project form has a checkbox
  for it (and the interview asks), and settings change it later.
- The **agent** is chosen with a *profile*: a small file in `~/.config/software-factory/profiles/`
  that says which agent works on the tasks and with which model. **One is needed before any task
  can start**: without it a start is refused with `no profile configured`. The agents are:

  | Agent | Runs | Notes |
  |---|---|---|
  | `claude` | Claude Code | its login on this machine, or a config folder |
  | `opencode` | opencode | needs a model, `provider/model` |
  | `codex` | Codex CLI | its own sandbox enforces read-only / workspace-only writes; its config is not read |
  | `agy` | Antigravity CLI | can be named but is **refused for every stage** until it can be restricted (#47, see below) |

  **Why `agy` is refused** (checked by hand with `agy` in print mode, 2026): none of its switches
  enforces a limit the factory could rely on. `--settings '{"permissions":{"deny":[...]}}'` was ignored
  (it still created a file); `--mode plan` writes its plan outside the work folder and relies on the
  model keeping to it; `--sandbox` restricts only the *shell* (a write to the home folder failed there,
  while a write to a sibling folder in the temp directory worked), and the file tool is not covered
  (it created a file in the home folder under `--sandbox`). The factory only lets an agent run when
  the agent's own tool enforces the stage's permissions (read-only for the spec, writes only in the
  work folder for the build), so `agy` stays refused until it offers that, or the whole run is put in
  an operating-system sandbox (#13).

  Choose it when you make the project (the form's *Agent* box, or the interview's question): that
  makes a profile named after the agent, or reuses the one that exists, and sets it as the project's
  default. Later, the settings window's *Agent accounts* tab lists the profiles on this machine,
  switches the project's, changes the model of the one it uses, and makes new ones. The other profiles the
  project may use are ticked from a list of this machine's profiles; the project's own is always ticked.
  A saved name the machine no longer has stays in the list, ticked and marked *(missing)*, and saving
  keeps it until you untick it. Making a profile chooses it for the project only when the project has
  none yet; otherwise the project keeps its profile, and you tick the new one or choose it for a step.
  The *Profiles on this machine* table lists every profile with its agent and a model box (saved with
  *save*; opencode needs `provider/model`), whether or not this project uses it. Its *delete* button asks
  first, then removes only the profile's `<name>.env` file (the agent's own login and settings stay; a
  symlinked profile file loses only the link). Delete is refused while any registered project's settings use
  the profile, as default, allowed or for a step, and the message names those projects; `factory remove
  profile NAME` does the same from a terminal (`--yes` skips the question). A model left empty is
  the agent's default (for claude, the model in your Claude settings, often opus). A profile belongs to the
  machine, so its model changes for every project that uses it; for a model of its own, make a new profile
  under another name (`claude` is usually taken). By hand: `factory create profile work --agent codex
  --model <model>`, then `factory edit project NAME --set 'profiles={default: work, allowed: [work]}'`.

## Changing a project's settings

```
factory edit project scrubby --set scheduler.enabled=yes --set scheduler.interval_minutes=5 \
                             --set policy.push=never --set ci.type=none
```

Sections you can change: `scheduler`, `policy`, `profiles`, `tracker`, `ci`, `prefixes` (repositories and the
project's name and port are edited in `config.yaml` by hand). The values are checked by the same code
as a new project's answers and every problem is shown at once. Only the text of the sections you
change is rewritten: comments, the order of the file and sections the factory does not know stay as
you wrote them (comments *inside* a changed section are lost). The result is read back and compared
before anything is written, an older copy is kept as `config.yaml.bak-<time>`, and a change that
would touch anything else is refused. Policy keys you do not mention keep their value; changing the
kind of tracker or CI starts that section afresh. A board that is already running may need a restart
to see the change (not checked).

### Changing the label prefix

The factory labels tasks `<prefix>:todo`, `:in-progress`, `:in-review`, `:ci-failed`, `:done` and `:needs-refinement` (called `:jira-refine` before; a task that has the old one is renamed too)
(`prefixes.label`, default `factory`; empty means bare names). Changing it only changes what the factory
looks for from then on: labels already on tasks keep the old prefix, and a task labelled `factory:todo`
stops being listed as waiting. So the change warns and asks whether to rename them:
(Of `:in-progress`, `:in-review` and `:done`, a task keeps only the latest one: adding one removes the others.)

```
factory edit project scrubby --set prefixes.label=team --relabel yes   # rename the existing labels too
factory edit project scrubby --set prefixes.label=team --relabel no    # leave them
```

On a terminal without `--relabel` it asks; without a terminal the answer is no, with a note. The hub's
settings (Tasks tab) warn and ask with two questions in a window. A rename covers the tasks that have a job
and the waiting ones, adds the new label and removes the old one, per tracker (GitHub, GitLab, Jira), and
reports a task it could not change without stopping on it. It does not happen when `policy.tracker_label`
is `never`. Labels you list yourself in `tracker.todo.labels` are not touched. Branch names are not renamed.

## Repository paths

A repository's `path:` is relative to the project directory (default `repos/<name>`), so a project
directory holds all its repositories and worktrees. An absolute `path:` points at a clone that
already exists elsewhere.
