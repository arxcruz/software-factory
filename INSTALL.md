# Installing the software factory

## Requirements

- git, jq, python3 (3.9+)
- An agent, installed and logged in: Claude Code or opencode
- `glab` logged in for GitLab (`glab auth login --hostname <host>`)
- `gh` logged in for GitHub

## Setup

Make a directory for the project and clone into it **as `factory`**:

```bash
mkdir my-project && cd my-project
git clone <this repository's URL> factory
factory/bin/factory setup           # asks about your project
factory/bin/factory clone           # clones your repositories into factory/repos/
factory/bin/factory serve           # the board, at http://127.0.0.1:8765/ (--background to leave it running)
```

`factory setup` writes `config.yaml` (shape in `config.yaml.example`) and
`project.md`, where you put your project's own rules for the agents. It
also links the `/factory` skill into `my-project/.claude/` and adds a rule
there that stops a Claude session from approving anything.

Run `factory setup --configure` to change your answers.

For a fork, `factory clone` rebases its default branch on upstream and
pushes it to your fork, each time you run it. The board's **refresh repos**
button does the same. Set `policy.sync_fork: never` to update without
pushing.

## More than one project

The engine can serve several projects, each in its own directory with its own `config.yaml`.
Create one with `factory create project <name> --dir <directory>` (it asks the same questions as
`factory setup` does for a single clone), list them with `factory list projects`, and see
[docs/projects.md](docs/projects.md) for how the factory chooses one
(`factory --project <name>`, `FACTORY_PROJECT`, or the directory you are in).

The hub, `factory serve --hub`, lists the projects, starts and stops each one's board and has a
form for a new project.

## Tasks

`tracker.type` in `config.yaml`:

| Type | Where tasks come from | Job names |
|---|---|---|
| `jira` | your Jira project | the ticket key |
| `github`, `gitlab` | issues of one repository | `issue-<number>` |
| `local` | one Markdown file per task in `tasks/`, first line is the title | the file name |

A task must be assigned to you before the factory works on it.

For Jira, put `JIRA_URL`, `JIRA_USERNAME` and `JIRA_PASSWORD` (or API
token) in the file named by `tracker.credentials`, readable only by you.

## Agents and accounts

A profile says which agent, account and model a run uses. Profiles live in
`~/.config/software-factory/profiles/`, outside the repository.

```bash
factory/bin/factory create profile work --config-dir ~/.claude-work
factory/bin/factory create profile oc --agent opencode --model <provider>/<model>
factory/bin/factory list profiles
```

Then allow them in `config.yaml`:

```yaml
profiles:
  default: work
  allowed: [work, oc]
```

With more than one allowed, each ticket's window lets you pick. Without a
`profiles` section, the factory uses `factory/agent.env`
(see `agent.env.example`).

Claude Code uses the model set in `FACTORY_MODEL`, or else the one set in
that account's `settings.json`. opencode needs a model in its profile.

## Bugs in the factory itself

Problems and ideas about the factory are **not** project tasks. They are filed
(`factory report`, `/factory-bug`) on the factory's own issue repository, and
that setting belongs to the machine, not to a project. It is read from
`~/.config/software-factory/config.yaml`:

```yaml
factory_issues:
  type: github            # github | gitlab
  host: github.com        # omit for github.com
  repo: arxcruz/software-factory
```

Without the file, issues go to `arxcruz/software-factory` on GitHub. An empty
`repo:` switches filing off. Needs `gh` (or `glab`) logged in; the
`factory-bug` and `factory-improvement` labels are created on first use.
A `factory_issues:` section in a project's `config.yaml` still works, with a
warning, and wins over this file.

## CI

`ci.type`: `zuul`, `github-actions`, `gitlab-ci` or `none`.

**Zuul log downloader.** The factory does not include one. Without it,
check and RCA still run, but the agent cannot read the logs of failed jobs.
To use your own script, keep it in `factory/local/` and name it in
`ci.log_downloader` (setup asks for it). It is called as

```
<script> --api URL --tenant NAME --build-id ID --download-dir DIR
```

and writes into `DIR/NAME/ID/`. A `.py` script runs through `uv` with
`requests` and `requests_kerberos`, and needs a Kerberos ticket.

## Daily use

On the board:

1. Press **start** (or **research**) on a waiting task.
2. Answer its questions, or read and approve its spec.
3. Approve what leaves your machine.
4. **check** a ticket to pick up CI results and review comments.
5. **chat** with a ticket's agent to ask for anything else.

The scheduler checks tickets on a timer. It is off by default, because it
spends agent usage and applies your `auto` policy while you are away.

## From a Claude session (optional)

Started in `my-project/`:

```
/factory run <TICKET> [--check]
/factory research <TICKET>
/factory rca <TICKET | build link>
/factory tasks | jobs | standup
```

It drives the same runner. It never approves: you type the approval.

## Tests

```bash
factory/bin/factory test         # pytest, then the bash suite (that one needs node as well)
```
