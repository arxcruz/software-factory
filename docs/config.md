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

`bot` is the **exact account name** (any case) of the comments that carry Zuul's results; it defaults to `zuul`.
A name that only contains `zuul` is an ordinary author. A Zuul app on GitHub is named like `name[bot]`, which
the default does not match: set `bot` to that name. Results are read from comments only when `type` is `zuul`
(a missing `type` is not Zuul), and the `bot` account is left out of the human comments only then too.

## `trust`

Who may reach the agents. On a public repository anyone can write an issue or a comment, so the factory
checks the author of every text before an agent starts, from the author's **permission on the repository**
as the forge reports it:

```yaml
trust:
  users: [alice, bob]     # always trusted, besides the project owner (compared without case)
  by_permission: true     # GitHub write, maintain or admin; GitLab Developer (30) or more
```

Both keys are optional (the defaults are the ones shown, with no `users`). The `project.owner` is always
trusted. An author who is none of these, or whose permission cannot be read (an error, a timeout, a 404, a
403), is **outside**: the text is held back from the agents and shown to you on the board, raw, with its author
and an "outside" mark. See [board.md](board.md#text-from-outside) for how you let one through.

- **Reviewers of a merge request from a fork:** GitHub answers 403 to the permission lookup unless the caller
  can push, so every reviewer there counts as outside (the board shows the reason `forge refused (403)`).
  Add the people you trust to `trust.users`.
- A successful lookup is remembered for a few minutes; a failed one never is.
- **In the hub:** the project's settings have a **Trust** tab: *Trusted logins* (comma separated; the people whose
  comments and issues reach the agents besides the owner) and *Trust anyone who can write to the repository*
  (`by_permission`). A login may hold letters, digits and `_ . [ ] @ -`. The tab sends the section only when you
  changed it; the rest of `config.yaml`, comments included, stays as it is and a backup is kept.
- **Run setup again** (`factory setup`) after updating: it adds the deny rule `Bash(*factory allow*)` to the
  workspace's `.claude/settings.json`, so a Claude session cannot let text through for you.

## `profiles`

`default` is the agent profile new jobs use; `allowed` lists the profiles the project may use. A project needs one
before any task can start. See [projects.md](projects.md#unattended-work-and-agent-accounts).

`spec` (optional, one of `allowed`) is the profile of the spec writer. It applies only to writing the spec: the
first version, a rewrite after the reviewer's findings or after you asked for changes, and the write after you
answered questions. The build, fixes, triage and chat keep the job's profile, and the job's stored profile is not
changed. Unset (or empty), the spec is written with the job's profile, as before. The activity line names the
profile and model that really ran (for example "spec agent is reading the task and repos (strong, opus)"). A name
that is not in `allowed` is refused when you save it. If the profile cannot be used when the spec is to be written
(its file is gone, it is no longer allowed, its program is missing), no agent starts and nothing is changed: the
existing spec and its card stay as they are, the reason is shown, and the job's profile is never used instead.
Retry once the profile is corrected. A stronger model is worth the cost, since everything later builds on the spec.

`spec_review` (optional, one of `allowed`) is the profile of the spec reviewer, the agent that approves specs
when `policy.spec_review` is `auto` ([approvals.md](approvals.md#a-reviewer-that-approves-specs-for-you)). It
applies to that review only: the spec agent, the build and every other step keep using the job's profile, and
the job's stored profile is not changed. Unset (or empty), the reviewer uses the job's profile, as before. The
profile may use another agent program than the job's. If the named profile cannot be used (its file is gone,
it is no longer in `allowed`, its program is missing or its settings are incomplete, for example an opencode
profile without `provider/model`), nothing is approved: the spec waits for you, with the reason on the card,
and the job's profile is never used instead. A name that is not in `allowed` is refused when you save it.

A stronger model is worth the cost here. In the issue that asked for this, a mid-size model named a known
problem in 8 of 11 faulty specs and approved two with security problems; a stronger one named one in all 6, at
about 8 times the cost per review.

`review` (optional, one of `allowed`) is the profile of the [AI review](agents.md#the-ai-review) of built changes and
of fixes. Unset (or empty), the review uses the job's profile, as before. Set, it is used for the review only, also
when the job has another profile, and the activity, the report and `reviews/review-N.md` name the profile and model
that really ran (for example "reviewer (strong, model) is reading the changes"). A name that is not in `allowed` is
refused when you save it. If the profile cannot be used when a build or a fix starts (its file is gone, it is no
longer allowed, its program is missing), the build or fix stops **before the builder runs**, with the real reason,
and nothing is spent. It never falls back to the job's profile. A stronger model than the builder's is worth the cost.

`factory edit project <name> --set profiles.<key>=...` changes that one key and keeps the others
(`--set profiles.spec=strong`, `--set profiles.spec_review=strong`, `--set profiles.review=strong`; `--set profiles.allowed=work,strong` for a list; an empty value,
`--set profiles.spec_review=`, removes the key). The settings page does the same, with a *Profile of the spec
writer* choice and a *Profile of the spec reviewer* choice that are always shown, also while the reviewer is off. Saving an empty profiles section
(`profiles: {}` from the page) still switches the section off.

## `pack`

The pack of agents and lessons (see [agents.md](agents.md#your-own-pack)). Lessons can only be approved when
the project has a **local** pack. It has three shapes:

```yaml
pack: ~/packs/mine                                     # a folder: a local pack (git optional)
pack: {path: ~/packs/mine, commit: ask}                # the same, with the commit mode
pack: {url: git@host:me/pack.git, ref: v1, commit: ask} # a remote pack at a pinned ref
```

A relative folder, and `~`, are read from the project's folder (the one holding `config.yaml`), not from the
shell's current directory. Two projects may point at the same folder and then share the pack.

The settings page (**Lessons → Pack**) and `factory edit project <name> --set pack=<dir>` set or clear only the
string form. The text is stored as you typed it, and an empty value removes the key. A folder must hold a usable
`pack.yaml`, or be missing or empty. The page offers to make a pack there (the same as `factory init pack`), and
asks first; the command never makes one, so run `factory init pack <dir>` first. A folder with other files and no
`pack.yaml`, a file, a pack made by a newer engine, and a folder inside the factory's own checkout are refused.
A dict-shaped `pack:` is kept as it is by every other save; the page shows it read-only, and only
`--set pack=<dir>` replaces it. Setting up or syncing a remote pack is done in the file and with `factory pull pack`.
A change takes effect on the next request: the board does not need a restart.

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
| `checks` | commands run in the job's worktree before anything is pushed (how to write them: [checks.md](checks.md)). An agent may have edited the code they run (tests, scripts), so with an `agent.checks_launcher` or `agent.launcher` set they run inside it; without one they run on this machine **as you**, and the gate's output says `NOT SANDBOXED`. A failing check blocks the push. The one exception: its output names none of the changed files **and** it also fails on the commit the change started from (the gate runs it there, in a temporary worktree, to find out). The gate then says `PRE-EXISTING FAILURE`, and lists the output lines that only the job's run has, so read them: a check that was already failing cannot block a new failure. The board says so too: in the job's activity, in the report under `chat` and on the approval card. The whole output of the last run is in `jobs/<ticket>/gate/<repo>.txt`. The factory's own variables that name the project (`FACTORY_DIR`, `FACTORY_PROJECT`, `FACTORY_CONFIG`, `JOBS_DIR`, `RESEARCH_DIR`) are not passed to a check, and it sees no registered projects: a check that runs the factory itself must not work on the real project. The board's own settings (`FACTORY_PORT`, `FACTORY_HUB_PORT`, `FACTORY_DASH_NO_OPEN`) are not passed either, so a check gives the same answer however the board was started. `FACTORY_AGENT=1` is always set for it, with or without a sandbox: `factory decide` refuses to run from a check |
| `flags` | `context-only` (read, never changed) and/or `never-merge` |
| `path` | where the clone lives, if not `repos/<name>` |

## Changing it

- The hub: **settings**, see [projects.md](projects.md#the-hub). It covers everything above, the list of
  repositories included (see [projects.md](projects.md#changing-the-repositories)).
- `factory edit project <name> --set SECTION.KEY=VALUE` (repeat `--set`), see [cli.md](cli.md).
- The file itself, in any editor. Commands read it each time they run.
