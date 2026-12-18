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
| `todos(cfg)` | waiting tasks, `[{ticket, summary, project, status, matched, assignee, mine}]`, by the `tracker.todo` rules (`todo_rules`, `filter_keys`, `validate_todo`, `todo_rule_text` in the base class) |
| `comment`, `add_label`, `remove_label` | the only writes (the runner applies the `ask` / `auto` / `never` policy first) |
| `transition(cfg, id, status)` | move through a workflow; trackers with none do nothing |
| `assign_to_me(cfg, id)` | make the owner the only assignee. GitHub: `PATCH repos/<repo>/issues/<n>` with `assignees`; GitLab: `PUT projects/<repo>/issues/<iid>` with `assignee_ids`; Jira: `PUT /rest/api/2/issue/<key>/assignee` (accountId on Cloud, name on Server/DC); local: nothing to change |
| `set_points` | story points; refused unless the tracker has them |
| `url_template(cfg)` | link to a task (`{id}` the job name, `{n}` the issue number); empty for none |

## Which tasks wait for you

The board's To do column lists the tasks that are **waiting**: by default, those assigned to you
**or** carrying the label `<label prefix>:todo` (`factory:todo` with the default prefix). A project
can change that with a `todo:` block in `tracker:`; a task waits if it matches **any** enabled rule:

```yaml
tracker:
  type: github
  repo: team/app
  todo:
    assigned: true            # assigned to me (default yes)
    labels: [factory:todo, ready]   # or carrying any of these (default: the one label above)
    # query: ...              # Jira only: your own JQL; replaces the two rules above
```

- `assigned: false` turns the assignee rule off; `labels: []` turns the label rule off. At least one
  rule must stay on.
- Local task files have no filter: every file is waiting.
- Change it with `factory edit project NAME --set 'tracker.todo={assigned: false, labels: [ready]}'`
  or in the hub's settings panel. No block means the default rule, so projects made earlier behave
  as before.
- When the column is empty the board says which rule it used.
- The board keeps the waiting tasks in `jobs/.todos.json`, written when you refresh. Older projects
  have `jobs/.jira-todos.json` (the file's first name, from when only Jira existed); it is still read
  until the next refresh writes the new file.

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

## Tasks that are not yours yet

Starting a task assigned to nobody, or to someone else, does not stop with `needs-human` any more. The runner proposes an `assign` step, gated by the `tracker_assign` policy (default `ask`):

- `ask`: a card on the board, "assign <task> to you". The job waits in the `fetch` phase; start it again after the answer. A yes assigns the task and the run carries on, a no stops it with `needs-human`.
- `auto`: assigns a task nobody holds by itself.
- `never`: the old behaviour, stop with `needs-human`.

A task someone else holds always asks, even on `auto`: it is only taken over on an explicit yes, and the card names who has it. The board shows "assigned to <who>" on To do cards and job cards.
