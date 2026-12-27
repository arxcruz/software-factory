"""Changing a project's label prefix, and renaming the labels the factory already put on its tasks.

The factory adds `<prefix>:todo`, `<prefix>:in-progress` and so on. Changing the prefix in config.yaml
changes what it looks for from then on, so the labels already on tasks would be left behind (and a task
carrying `<old>:todo` would stop being listed as waiting). This renames them, but only when asked:
it is a write to every task in the tracker.
"""
from pathlib import Path

from factory import config, tracker
from factory.core import project_config

NAMES = ("todo", "in-progress", "in-review", "ci-failed", "done", "needs-refinement")   # what the factory adds
STAGES = ("in-progress", "in-review", "done")   # in order: a task has one of these at a time


def name(prefix, label):
    return f"{prefix}:{label}" if prefix else label


RENAMED = {"needs-refinement": "jira-refine"}      # the old name of a label: moved along with the prefix


def label_prefix(path):
    """The label prefix in the config.yaml at `path`, the default when it has none."""
    return config.load(path)["prefixes"]["label"]


def tickets(cfg, jobs_dir):
    """The tasks of the project the factory knows: those with a job, and those waiting."""
    found = []
    jobs = Path(jobs_dir)
    if jobs.is_dir():
        found += [j.name for j in sorted(jobs.iterdir()) if j.is_dir() and not j.name.startswith(".")]
    try:
        found += [t["ticket"] for t in tracker.todos(cfg)]
    except Exception:          # waiting tasks are a courtesy: a tracker that cannot answer must not stop the edit
        pass
    return list(dict.fromkeys(found))


def rename(cfg, ticket_list, old, new, say):
    """Rename `<old>:<name>` to `<new>:<name>` on each task. Returns {"tasks": n, "labels": n, "errors": [...]};
    a task that fails is reported and the rest go on."""
    done = {"tasks": 0, "labels": 0, "errors": []}
    for ticket in ticket_list:
        try:
            have = set(tracker.labels(cfg, ticket))
            moved = 0
            for label in NAMES:
                after = name(new, label)
                for before in (name(old, label), name(old, RENAMED.get(label, label))):
                    if before in have and before != after:
                        tracker.add_label(cfg, ticket, after)
                        tracker.remove_label(cfg, ticket, before)
                        moved += 1
                        break
        except Exception as e:      # one task failing must not leave the others half done
            done["errors"].append(f"{ticket}: {str(e).strip()[:200]}")
            continue
        if moved:
            done["tasks"] += 1
            done["labels"] += moved
            say(f"{ticket}: {moved} label(s) renamed")
    return done


def edit(path, changes, relabel, say, jobs_dir=None, create_pack=False):
    """project_config.edit, and when the label prefix changes and `relabel` is true, the rename too.
    Returns {"changed": bool, "from": old, "to": new, "relabeled": {...} or None}."""
    path = Path(path)
    old = label_prefix(path)
    new = (changes.get("prefixes") or {}).get("label", old)
    moving = new is not None and str(new) != old
    cfg_before = config.load(path)
    asked = bool(relabel) and moving
    if (cfg_before.get("policy") or {}).get("tracker_label") == "never":
        asked = False                       # the owner said the factory never writes labels
    todo = tickets(cfg_before, jobs_dir or path.parent / "jobs") if asked else []
    changed = project_config.edit(path, changes, say, create_pack=create_pack)
    result = {"changed": changed, "from": old, "to": label_prefix(path), "relabeled": None}
    if moving and relabel and not asked:
        say("labels left as they are: policy.tracker_label is never")
    if asked:
        result["relabeled"] = rename(config.load(path), todo, old, result["to"], say)
        for error in result["relabeled"]["errors"]:
            say(f"could not rename: {error}")
    return result
