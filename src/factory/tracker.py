"""Tracker access: jira, github issues, gitlab issues or local spec files.

Reads a task and lists waiting ones; the only writes are a comment, a label
and (jira) a status transition. Each tracker is a backend in `factory.trackers`;
this module picks the one `tracker.type` names and is what the rest of the factory calls.

  tracker.py todos     # waiting tasks as JSON, for the board
"""
import json
import subprocess
import sys

from factory import config
from factory.trackers import REGISTRY, TrackerError  # noqa: F401  (TrackerError: re-exported)


def settings(cfg):
    return cfg.get("tracker") or {}


def kind(cfg):
    return settings(cfg).get("type") or "jira"


def backend(cfg):
    try:
        return REGISTRY[kind(cfg)]
    except KeyError:
        raise TrackerError(f"unknown tracker type: {kind(cfg)} (known: {', '.join(REGISTRY)})")


def valid_id(cfg, ticket):
    """Is this a task id of the configured tracker? (also a safe file name)"""
    found = REGISTRY.get(kind(cfg))
    return bool(found) and found.valid_id(cfg, ticket)


def task(cfg, ticket):
    return backend(cfg).task(cfg, ticket)


def todos(cfg):
    return backend(cfg).todos(cfg)


def backlog_enabled(cfg):
    try:
        return backend(cfg).backlog_rules(cfg)["enabled"]
    except TrackerError:
        return False


def backlog(cfg, exclude=()):
    """The Backlog: newest open tasks that are not waiting or taken. [] when the project does not use one."""
    found = backend(cfg)
    return found.backlog(cfg, set(exclude)) if found.backlog_rules(cfg)["enabled"] else []


def comment(cfg, ticket, text):
    return backend(cfg).comment(cfg, ticket, text)


def labels(cfg, ticket):
    return backend(cfg).labels(cfg, ticket)


def add_label(cfg, ticket, label):
    return backend(cfg).add_label(cfg, ticket, label)


def remove_label(cfg, ticket, label):
    return backend(cfg).remove_label(cfg, ticket, label)


def transition(cfg, ticket, status):
    return backend(cfg).transition(cfg, ticket, status)


def assign_to_me(cfg, ticket):
    return backend(cfg).assign_to_me(cfg, ticket)


def set_points(cfg, ticket, points):
    return backend(cfg).set_points(cfg, ticket, points)


def url_template(cfg):
    """Link to a task; {id} is the job name, {n} the issue number."""
    try:
        return backend(cfg).url_template(cfg)
    except TrackerError:
        return ""


if __name__ == "__main__":
    if sys.argv[1:] != ["todos"]:
        sys.exit(__doc__)
    settings_ = config.load()
    try:
        if kind(settings_) == "jira":
            sys.exit("tracker.py: jira todos come from bin/jira-todos.sh")
        print(json.dumps(todos(settings_)))
    except (TrackerError, subprocess.TimeoutExpired) as e:
        sys.exit(f"todos: {e}")
