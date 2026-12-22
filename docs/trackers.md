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
| `backlog(cfg, exclude)` | the Backlog's tasks (same records, `matched` is `backlog`), only for trackers that set `backlog_supported` (github, gitlab, jira); `backlog_rules`, `validate_backlog` in the base class |
| `todos(cfg)` | waiting tasks, `[{ticket, summary, project, status, matched, assignee, mine}]`, by the `tracker.todo` rules (`todo_rules`, `filter_keys`, `validate_todo`, `todo_rule_text` in the base class) |
| `comment`, `add_label`, `remove_label` | the everyday writes (the runner applies the `ask` / `auto` / `never` policy first) |
| `transition(cfg, id, status)` | move through a workflow; trackers with none do nothing |
| `close(cfg, id, status)` | close a finished task. GitHub: `PATCH repos/<repo>/issues/<n>` with `state=closed`; GitLab: `PUT projects/<repo>/issues/<iid>` with `state_event=close`; Jira: the transition to `status` (`tracker.done_status`, default `Closed`). The base class refuses, so local tasks report an error instead of a close that did not happen |
| `assign_to_me(cfg, id)` | make the owner the only assignee. GitHub: `PATCH repos/<repo>/issues/<n>` with `assignees`; GitLab: `PUT projects/<repo>/issues/<iid>` with `assignee_ids`; Jira: `PUT /rest/api/2/issue/<key>/assignee` (accountId on Cloud, name on Server/DC); local: nothing to change |
| `set_points` | story points; refused unless the tracker has them |
| `url_template(cfg)` | link to a task (`{id}` the job name, `{n}` the issue number); empty for none |
| `new_issue_fields(cfg)` | what a new task can carry besides a title and a body: `{labels, points, types, assign}` (see [opening a task](#opening-a-task-from-the-board)) |
| `known_labels(cfg)` | the labels the tracker already has, offered first in a new task; `[]` when unknown (the base class) |
| `create_issue(cfg, issue)` | open a task from the owner's draft; returns `{ticket, url, warnings}`. The base class refuses |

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

## Which issues show in the Backlog

The To do column lists only the tasks that *wait* for you (above). A new issue that nobody holds and that has no
label is not in it, so you cannot see it on the board. The **Backlog** lists those: the open tasks that are not
waiting and have no job yet. It is off by default; a project switches it on with a `backlog:` block in `tracker:`:

```yaml
tracker:
  type: github
  repo: team/app
  backlog:
    enabled: true            # default false: no block means no Backlog
    labels: []               # empty = every open task; otherwise tasks carrying ANY of these labels
    limit: 20                # 1 to 100 (default 20): the newest N
```

- **No label filter means everything.** `labels: [low-hanging-fruit]` lists only tasks carrying that label; with
  several labels a task is listed if it carries any of them.
- **The limit counts what you would see.** The labels are applied first, then the tasks that already wait (To do)
  or have a job are left out, then the newest `limit` of what remains are kept.
- **Pull requests never appear** (GitHub lists them as issues; they are skipped).
- **Local tasks have no backlog**: asking for one is refused with a message.
- Change it with `factory edit project NAME --set 'tracker.backlog={enabled: true, labels: [ready], limit: 10}'`.
- How each tracker is asked: GitHub and GitLab read the open issues newest first, 100 at a time, at most 5 pages
  while filling the limit. Their label filter means "has all of these", so each label is its own query and the answers
  are merged. Jira runs `project = KEY AND resolution = Unresolved [AND labels in (...)] ORDER BY created DESC`.
- The board keeps it in `jobs/.backlog.json`, written when you refresh (like `.todos.json`); a refresh that cannot
  reach the tracker keeps the old file and reports the error. Turning the Backlog off removes the file.
- `/api/jobs` carries `backlog_enabled` and `backlog_tickets`.

On the board and in the settings:

- **Settings, Tasks tab**: *Show a Backlog column*, *Backlog: only tasks with one of these labels* (comma separated,
  empty = every open task) and *Backlog: show at most*. The last two are greyed while the box is off. None of them is
  shown for local tasks.
- **The column** is the first one, shown only when the Backlog is on. Its cards say who holds the task ("assigned to
  nobody", "assigned to you", or a name).
- **Start** on a Backlog card assigns the task to you (by the `tracker_assign` policy), fetches it and writes its spec.
  With `ask` there is one question to answer; once you approve it the job carries on by itself, you do not press start
  again.
- **Dragging a Backlog card to To do** only takes it: the job appears in To do, the task is assigned to you, and nothing
  else happens until you press start. Dropping it on any other column does nothing.
- **A task someone else holds always asks**, whatever the policy (even `auto`): "*issue-7 is assigned to Ana, not to you.
  Take it? This assigns it to you directly.*" Say no and nothing is changed. (`tracker_assign: never` assigns nothing and
  does not ask: the job stops saying so.)

## Opening a task from the board

The board's **new issue** button opens a task in the project's tracker after an interview (see
[board.md](board.md#a-new-issue)). Only the owner's click on **Open the issue** writes to the tracker; no
policy applies, because that click is the decision. What each tracker takes:

| Type | Opens | Labels | Type | Story points | Assign to me |
|---|---|---|---|---|---|
| `github` | `POST repos/<repo>/issues` | yes | no | no (issues have none) | yes |
| `gitlab` | `POST projects/<repo>/issues` | yes | no | no (weight is a paid feature) | yes |
| `jira` | `POST /rest/api/2/issue` in `tracker.project` | yes (no spaces) | the project's issue types (sub-tasks left out) | when the project has a story points field | yes |
| `local` | a new `<dir>/<title-slug>.md` file | no | no | no | always yours |

The labels the tracker already has are offered first: a forge's repository labels, Jira's site labels (the first
hundred). A forge makes a label that does not exist yet. A forge that drops the assignee without saying so (no
right to assign) gets it set again after the issue is opened; if that fails too, the board says so.

Jira sets the points and the assignee after the issue exists, since many create screens do not offer them;
if either fails, the issue stays opened and the board says what was not set.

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
