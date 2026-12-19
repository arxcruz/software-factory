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


def save(records, out):
    """Write the list as the board's cache file, atomically."""
    write_json(out, records, indent=None)
