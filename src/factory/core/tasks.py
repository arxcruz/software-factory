"""Tasks waiting for the owner in the tracker, for the board. Ported from
bin/jira-todos.sh. Read-only.

Every tracker answers through its backend (`factory.trackers`); Jira's two REST
searches (assigned to me and still To Do; carrying the `<label prefix>:todo` label,
de-duplicated, the "assigned" match winning) live in `trackers/jira.py`. Without
credentials the feature is absent (an error with a clear message, never a crash).
"""
import subprocess

from factory.core import config
from factory.core.jsonio import write_json
from factory.errors import FactoryError


def todos():
    """The waiting tasks, as a list of records."""
    from factory import tracker
    cfg = config.load()
    try:
        return tracker.todos(cfg)
    except (tracker.TrackerError, subprocess.TimeoutExpired) as e:
        raise FactoryError(f"todos: {e}")


def backlog(exclude):
    """The Backlog's tasks, or [] when the project has none."""
    from factory import tracker
    cfg = config.load()
    try:
        return tracker.backlog(cfg, exclude)
    except (tracker.TrackerError, subprocess.TimeoutExpired) as e:
        raise FactoryError(f"backlog: {e}")


def rewrite_ticket(ticket, say=lambda text: None):
    """After a text was let through: the job's ticket.md is a snapshot, so write it again before the next agent
    run. Best effort (the next fetch or research writes it too). The spec is not touched."""
    from factory.core import paths
    target = paths.job_dir(ticket) / "ticket.md"
    if not target.is_file():
        return False
    from factory import tracker
    try:
        cfg = config.load()
        task = tracker.task(cfg, ticket)
    except Exception as e:
        say(f"ticket.md was not refreshed ({e}); the next fetch will")
        return False
    target.write_text(task["markdown"])
    say("ticket.md refreshed")
    return True


def save(records, out):
    """Write the list as the board's cache file, atomically."""
    write_json(out, records, indent=None)
