"""Tracker backends. A tracker (Jira, GitHub issues, GitLab issues, local spec files) is a
`Backend` found by `tracker.type` in a registry. A new tracker is a new module here that
subclasses `Backend`, sets `name`, and calls `register`; nothing else changes (see
docs/trackers.md)."""
import re


class TrackerError(Exception):
    pass


class Backend:
    """What the factory asks of a tracker. Every method gets the project's config (`cfg`)."""

    name = ""                 # the value of tracker.type
    id_pattern = r"[\w.-]+"   # what a task id looks like (also a safe file name)

    def valid_id(self, cfg, ticket):
        return bool(re.fullmatch(self.id_pattern, ticket)) and ".." not in ticket

    def validate(self, problems, section):
        """Check and complete the `tracker:` answers of a new or edited project (in place);
        add one text per problem."""

    def task(self, cfg, ticket):
        """The task as {summary, status, assigned_to_me, assignee, markdown}."""
        raise NotImplementedError

    def todos(self, cfg):
        """Waiting tasks, as [{ticket, summary, project, status, matched}]."""
        raise NotImplementedError

    def comment(self, cfg, ticket, text):
        raise NotImplementedError

    def add_label(self, cfg, ticket, label):
        raise NotImplementedError

    def remove_label(self, cfg, ticket, label):
        raise NotImplementedError

    def transition(self, cfg, ticket, status):
        """Trackers with no workflow states do nothing."""

    def set_points(self, cfg, ticket, points):
        raise TrackerError("this tracker has no story points field")

    def url_template(self, cfg):
        """Link to a task; {id} is the job name, {n} the issue number. Empty: none."""
        return ""


REGISTRY = {}


def register(cls):
    REGISTRY[cls.name] = cls()
    return cls


def types():
    """The tracker types that can be chosen, in the order they were registered."""
    return tuple(REGISTRY)
