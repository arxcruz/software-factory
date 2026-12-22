"""Tracker backends. A tracker (Jira, GitHub issues, GitLab issues, local spec files) is a
`Backend` found by `tracker.type` in a registry. A new tracker is a new module here that
subclasses `Backend`, sets `name`, and calls `register`; nothing else changes (see
docs/trackers.md)."""
import re

TODO_LABEL = re.compile(r"[\w.:/-]+")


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

    # --- which tasks are "waiting" (tracker.todo) ---------------------------------------
    # A task waits if it matches ANY enabled rule: assigned to me, or carrying one of the labels.
    # No `todo:` block means: assigned, or labeled `<prefix>:todo`.
    filter_keys = ("assigned", "labels")      # the keys of `tracker.todo` this tracker understands

    def todo_rules(self, cfg):
        asked = (cfg.get("tracker") or {}).get("todo") or {}
        prefix = (cfg.get("prefixes") or {}).get("label", "")
        labels = asked["labels"] if "labels" in asked else [f"{prefix}:todo" if prefix else "todo"]
        return {"assigned": asked.get("assigned", True), "labels": list(labels or []),
                "query": asked.get("query") or ""}

    def validate_todo(self, problems, section):
        """Check `tracker.todo` of new or edited answers and normalise it (in place)."""
        if "todo" not in section or section["todo"] is None:
            section.pop("todo", None)
            return
        asked = section["todo"]
        if not self.filter_keys:
            problems.append(f"tracker.todo: not available for {self.name} tasks")
            return
        if not isinstance(asked, dict):
            problems.append("tracker.todo: expected assigned / labels")
            return
        out = {}
        for key in asked:
            if key not in self.filter_keys:
                problems.append(f"tracker.todo.{key}: not one of {', '.join(self.filter_keys)}")
        if "assigned" in asked:
            value = asked["assigned"]
            word = str(value).strip().lower()
            if isinstance(value, bool):
                out["assigned"] = value
            elif word in ("yes", "true", "on", "1", "no", "false", "off", "0"):
                out["assigned"] = word in ("yes", "true", "on", "1")
            else:
                problems.append(f"tracker.todo.assigned: {value!r} is not yes or no")
        if "labels" in asked:
            labels = asked["labels"]
            labels = [labels] if isinstance(labels, str) else labels
            if not isinstance(labels, list) or not all(isinstance(l, str) and TODO_LABEL.fullmatch(l.strip())
                                                       for l in labels):
                problems.append("tracker.todo.labels: a label or a list of labels (letters, digits, . : / _ -)")
            else:
                out["labels"] = [l.strip() for l in labels]
        if "query" in asked:
            if not isinstance(asked["query"], str) or not asked["query"].strip():
                problems.append("tracker.todo.query: expected text")
            else:
                out["query"] = asked["query"].strip()
        # an unset rule keeps its default (assigned: yes, the default label), so only an
        # explicit "assigned: no" together with no labels leaves nothing
        if not problems and not (out.get("assigned", True) or out.get("labels", ["default"]) or out.get("query")):
            problems.append("tracker.todo: turn on at least one rule (assigned, or a label)")
        if out:
            section["todo"] = out
        else:
            section.pop("todo")

    def todo_rule_text(self, cfg, where=""):
        """The rule in words, for the empty To do column."""
        rules = self.todo_rules(cfg)
        if rules["query"]:
            return f"nothing matches your query: {rules['query']}"
        parts = (["assigned to you"] if rules["assigned"] else []) + (
            ["labeled " + " or ".join(rules["labels"])] if rules["labels"] else [])
        return f"no open {self.task_word}{where} " + " or ".join(parts)

    task_word = "issues"

    # --- the Backlog: open tasks that are not waiting (tracker.backlog) ------------------
    # Off by default. `labels` empty means no filter: every open task. `limit` keeps the newest N, counted
    # after the label rule and after leaving out the tasks that already wait or have a job.
    backlog_supported = False
    backlog_keys = ("enabled", "labels", "limit")
    BACKLOG_LIMIT = 20          # the default
    BACKLOG_MAX = 100

    def backlog_rules(self, cfg):
        asked = (cfg.get("tracker") or {}).get("backlog") or {}
        return {"enabled": bool(asked.get("enabled", False)) and self.backlog_supported,
                "labels": list(asked.get("labels") or []), "limit": int(asked.get("limit") or self.BACKLOG_LIMIT)}

    def validate_backlog(self, problems, section):
        """Check `tracker.backlog` of new or edited answers and normalise it (in place)."""
        if "backlog" not in section or section["backlog"] is None:
            section.pop("backlog", None)
            return
        asked = section["backlog"]
        if not self.backlog_supported:
            problems.append(f"tracker.backlog: not available for {self.name} tasks")
            return
        if not isinstance(asked, dict):
            problems.append("tracker.backlog: expected enabled / labels / limit")
            return
        out = {}
        for key in asked:
            if key not in self.backlog_keys:
                problems.append(f"tracker.backlog.{key}: not one of {', '.join(self.backlog_keys)}")
        if "enabled" in asked:
            value = asked["enabled"]
            word = str(value).strip().lower()
            if isinstance(value, bool):
                out["enabled"] = value
            elif word in ("yes", "true", "on", "1", "no", "false", "off", "0"):
                out["enabled"] = word in ("yes", "true", "on", "1")
            else:
                problems.append(f"tracker.backlog.enabled: {value!r} is not yes or no")
        if "labels" in asked:
            labels = asked["labels"]
            labels = [labels] if isinstance(labels, str) else labels
            if not isinstance(labels, list) or not all(isinstance(l, str) and TODO_LABEL.fullmatch(l.strip()) for l in labels):
                problems.append("tracker.backlog.labels: a label or a list of labels (letters, digits, . : / _ -); empty for every open task")
            else:
                out["labels"] = [l.strip() for l in labels]
        if "limit" in asked:
            value = asked["limit"]
            number = int(value) if isinstance(value, int) and not isinstance(value, bool) else (
                int(value) if isinstance(value, str) and value.strip().isdigit() else None)
            if number is None or not 1 <= number <= self.BACKLOG_MAX:
                problems.append(f"tracker.backlog.limit: a whole number from 1 to {self.BACKLOG_MAX}")
            else:
                out["limit"] = number
        if out:
            section["backlog"] = out
        else:
            section.pop("backlog")

    def backlog(self, cfg, exclude):
        """The newest open tasks that are not in `exclude`, by the `backlog` rules, as the same records
        `todos()` gives (matched is "backlog"). Only called when the Backlog is on."""
        raise NotImplementedError

    def task(self, cfg, ticket):
        """The task as {summary, status, assigned_to_me, assignee, markdown}."""
        raise NotImplementedError

    def todos(self, cfg):
        """Waiting tasks, as [{ticket, summary, project, status, matched}]."""
        raise NotImplementedError

    def comment(self, cfg, ticket, text):
        raise NotImplementedError

    def labels(self, cfg, ticket):
        """The labels on the task, as a list of names (trackers with none answer [])."""
        return []

    def add_label(self, cfg, ticket, label):
        raise NotImplementedError

    def remove_label(self, cfg, ticket, label):
        raise NotImplementedError

    def transition(self, cfg, ticket, status):
        """Trackers with no workflow states do nothing."""

    def close(self, cfg, ticket, status):
        """Close a finished task. `status` is the closing status, for trackers with a workflow."""
        raise TrackerError(f"{self.name} tasks cannot be closed from here")

    def assign_to_me(self, cfg, ticket):
        """Make the owner the task's only assignee (replaces whoever had it)."""
        raise TrackerError(f"{self.name} tasks cannot be assigned from here")

    def set_points(self, cfg, ticket, points):
        raise TrackerError("this tracker has no story points field")

    def url_template(self, cfg):
        """Link to a task; {id} is the job name, {n} the issue number. Empty: none."""
        return ""

    # --- opening a new task (the board's "new issue" interview) ---------------------------
    def new_issue_fields(self, cfg):
        """What a new task of this tracker can carry besides a title and a body:
        {labels: bool, points: bool, types: [issue type names], assign: bool}."""
        return {"labels": False, "points": False, "types": [], "assign": False}

    def known_labels(self, cfg):
        """The labels the tracker already has, offered first when a new task is drafted; [] when unknown."""
        return []

    def create_issue(self, cfg, issue):
        """Open a task. `issue` is {title, body, labels, type, points, assign}, checked by
        `tracker.create_issue`. Returns {ticket, url, warnings}."""
        raise TrackerError(f"{self.name} tasks cannot be opened from here")


REGISTRY = {}


def register(cls):
    REGISTRY[cls.name] = cls()
    return cls


def types():
    """The tracker types that can be chosen, in the order they were registered."""
    return tuple(REGISTRY)
