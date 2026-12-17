"""Tracker backends: see base.py. Importing this package registers the four built in; the order
below is the order the type is offered in."""
from factory.trackers.base import REGISTRY, Backend, TrackerError, register, types  # noqa: F401
from factory.trackers import local, forge, jira  # noqa: F401  (each registers itself)
