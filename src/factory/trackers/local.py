"""Local spec files: tasks/<name>.md, one file per task."""
import os
import re
from pathlib import Path

from factory import config
from factory.trackers.base import Backend, TrackerError, register


def _tasks_dir(cfg):
    folder = Path(os.path.expanduser((cfg.get("tracker") or {}).get("dir") or "tasks"))
    return folder if folder.is_absolute() else config.config_path().parent / folder


def _title(text, fallback):
    first = next((l for l in text.splitlines() if l.strip()), "")
    return first.lstrip("# ").strip() or fallback


@register
class Local(Backend):
    name = "local"
    id_pattern = r"[A-Za-z0-9][\w.-]*"
    filter_keys = ()                                  # every task file is waiting

    def validate(self, problems, section):
        section["dir"] = (str(section.get("dir") or "")).strip() or "tasks"

    def _file(self, cfg, ticket):
        if not self.valid_id(cfg, ticket):
            raise TrackerError(f"not a task name: {ticket}")
        path = _tasks_dir(cfg) / f"{ticket}.md"
        if not path.is_file():
            raise TrackerError(f"no task file at {path}")
        return path

    def _log(self, cfg, ticket, line):
        path = self._file(cfg, ticket).with_suffix(".log.md")
        with open(path, "a") as f:
            f.write(line.rstrip() + "\n\n")

    def task(self, cfg, ticket):
        text = self._file(cfg, ticket).read_text()
        return {"summary": _title(text, ticket), "status": "open", "assigned_to_me": True,
                "assignee": None, "markdown": text}

    def todos(self, cfg):
        out = []
        for path in sorted(_tasks_dir(cfg).glob("*.md")):
            if path.name.endswith(".log.md") or not self.valid_id(cfg, path.stem):
                continue
            out.append({"ticket": path.stem, "summary": _title(path.read_text(), path.stem),
                        "project": "local", "status": "open", "matched": "assigned",
                        "assignee": "", "mine": True})
        return out

    def assign_to_me(self, cfg, ticket):
        self._log(cfg, ticket, "assigned to you")      # local tasks are always yours; nothing to change

    def comment(self, cfg, ticket, text):
        self._log(cfg, ticket, text)

    def add_label(self, cfg, ticket, label):
        self._log(cfg, ticket, f"label: {label}")

    def remove_label(self, cfg, ticket, label):
        self._log(cfg, ticket, f"label removed: {label}")

    def new_issue_fields(self, cfg):
        return {"labels": False, "points": False, "types": [], "assign": False}

    def create_issue(self, cfg, issue):
        folder = _tasks_dir(cfg)
        folder.mkdir(parents=True, exist_ok=True)
        slug = re.sub(r"[^a-z0-9]+", "-", issue["title"].lower()).strip("-")[:50].strip("-") or "task"
        name, n = slug, 2
        while (folder / f"{name}.md").exists():
            name, n = f"{slug}-{n}", n + 1
        (folder / f"{name}.md").write_text(f"# {issue['title']}\n\n{issue['body']}\n")
        return {"ticket": name, "url": "", "warnings": []}
