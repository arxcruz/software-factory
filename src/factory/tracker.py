"""Tracker access: jira, github issues, gitlab issues or local spec files.

Reads a task and lists waiting ones; the writes are a comment, a label, an assignee,
(jira) a status transition and story points, and a new task the owner asked for on the
board. Each tracker is a backend in `factory.trackers`; this module picks the one
`tracker.type` names and is what the rest of the factory calls.

  tracker.py todos     # waiting tasks as JSON, for the board
"""
import json
import re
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


def close(cfg, ticket, status):
    return backend(cfg).close(cfg, ticket, status)


def assign_to_me(cfg, ticket):
    return backend(cfg).assign_to_me(cfg, ticket)


def set_points(cfg, ticket, points):
    return backend(cfg).set_points(cfg, ticket, points)


def new_issue_fields(cfg):
    """What a new task of this project's tracker can carry (see Backend.new_issue_fields),
    plus the tracker's type and the labels it already has (`known_labels`, may be empty), for the
    board's new-issue window and the interview agent."""
    fields = backend(cfg).new_issue_fields(cfg)
    return {"tracker": kind(cfg), **fields, "known_labels": backend(cfg).known_labels(cfg) if fields["labels"] else []}


def create_issue(cfg, issue):
    """Open a task in the project's tracker from the owner's final draft; returns
    {ticket, url, warnings}. Anything the tracker cannot carry is left out, not refused."""
    if not isinstance(issue, dict):
        raise TrackerError("the issue must be an object")
    title = " ".join(str(issue.get("title") or "").split())
    body = str(issue.get("body") or "").strip()
    if not title:
        raise TrackerError("the issue needs a title")
    if len(title) > 250:
        raise TrackerError("the title is too long (250 characters at most)")
    fields = {"tracker": kind(cfg), **backend(cfg).new_issue_fields(cfg)}
    labels = issue.get("labels") or []
    labels = [labels] if isinstance(labels, str) else labels
    if not isinstance(labels, list):
        raise TrackerError("labels must be a list")
    labels = list(dict.fromkeys(l.strip() for l in labels if isinstance(l, str) and l.strip()))
    if any(not re.fullmatch(r"[^,\s][^,]{0,99}", l) or (fields["tracker"] == "jira" and " " in l)
           for l in labels):
        raise TrackerError("a label is a short name without commas" + (" or spaces" if fields["tracker"] == "jira" else ""))
    points = issue.get("points")
    if points in ("", None) or not fields["points"]:
        points = None
    else:
        try:
            points = float(points)
        except (TypeError, ValueError):
            raise TrackerError("story points must be a number")
        if points < 0 or points > 1000:
            raise TrackerError("story points must be between 0 and 1000")
    kind_ = str(issue.get("type") or "").strip()
    if fields["types"]:
        if kind_ and kind_ not in fields["types"]:
            raise TrackerError(f"not an issue type of this project: {kind_} (one of {', '.join(fields['types'])})")
        kind_ = kind_ or fields["types"][0]
    else:
        kind_ = ""
    return backend(cfg).create_issue(cfg, {
        "title": title, "body": body, "labels": labels if fields["labels"] else [],
        "type": kind_, "points": points, "assign": bool(issue.get("assign")) and fields["assign"]})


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
