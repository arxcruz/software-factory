# Trackers

A project's tasks live in a tracker, chosen by `tracker.type` in its `config.yaml`: `local`
(spec files), `github`, `gitlab` or `jira`. Each one is a **backend** in `src/factory/trackers/`
behind one interface; the rest of the factory goes through `factory.tracker`, which picks the
backend from the registry. Nothing outside a backend's module knows which tracker is in use,
except the places that explain a tracker to the owner (the hub form's fields, the docs).

| Type | Module | Tasks are | Needs |
|---|---|---|---|
| `local` | `trackers/local.py` | `<dir>/<name>.md` files | nothing |
| `github` | `trackers/forge.py` | issues, ids `issue-<n>` | `gh`, `tracker.repo` |
| `gitlab` | `trackers/forge.py` | issues, ids `issue-<n>` | `glab`, `tracker.repo` |
| `jira` | `trackers/jira.py` | issues, ids `ABC-12` | `tracker.project`, a credentials file |

## What a backend does (`trackers/base.py`, class `Backend`)

| Method | Meaning |
|---|---|
| `name`, `id_pattern` | the `tracker.type` value; what a task id looks like (also a safe file name) |
| `validate(problems, section)` | check and complete the `tracker:` answers of a new or edited project; one text per problem |
| `task(cfg, id)` | the task as `{summary, status, assigned_to_me, assignee, markdown}` |
| `todos(cfg)` | waiting tasks, `[{ticket, summary, project, status, matched}]` |
| `comment`, `add_label`, `remove_label` | the only writes (the runner applies the `ask` / `auto` / `never` policy first) |
| `transition(cfg, id, status)` | move through a workflow; trackers with none do nothing |
| `set_points` | story points; refused unless the tracker has them |
| `url_template(cfg)` | link to a task (`{id}` the job name, `{n}` the issue number); empty for none |

## Adding a tracker

1. Make `src/factory/trackers/<name>.py` with a `Backend` subclass, set `name` and `id_pattern`,
   implement what the tracker supports, and decorate it with `@register`.
2. Import the module in `src/factory/trackers/__init__.py` (the order there is the order the type is
   offered in).
3. Test it: `tests/py/test_trackers.py` shows a test-only backend registered with
   `monkeypatch.setitem(trackers.REGISTRY, ...)` that needs no change anywhere else, and the
   checks to copy for task, todos and writes.

Not covered yet: the hub's new-project form lists each type's fields in its own script, so a new
type's fields are not shown there until they are added (the command line and `--answers` work).
