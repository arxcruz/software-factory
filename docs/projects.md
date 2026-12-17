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

`factory setup` prepares the engine only (its venv, and a warning for each of git, `gh`/`glab` and
Claude Code/opencode that is missing). A single clone that is its own project keeps its config and
links as before; with projects registered, `setup` run outside one just points at `create project`,
and `factory --project <name> setup` repeats the link and rules for that project.

## The registry

`~/.config/software-factory/projects.yaml` (override with `FACTORY_PROJECTS_FILE`) maps names to
directories. `create project` writes it; you can edit it by hand:

```yaml
projects:
  scrubby: /Users/alice/projects/scrubby
  work: ~/projects/work
```

## Repository paths

A repository's `path:` is relative to the project directory (default `repos/<name>`), so a project
directory holds all its repositories and worktrees. An absolute `path:` points at a clone that
already exists elsewhere.
