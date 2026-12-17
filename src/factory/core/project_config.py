"""Turn answers about a project into its config.yaml.

The interview in `factory.setup_wizard` and, later, the board's form both end
here: `build_config(answers)` checks the answers and returns the config as the
ordered dict that `render` writes, so the same answers always make the same
file. Nothing in this module reads a terminal or the project's files.

Answers (every key optional; what is missing gets the wizard's default):

    project    {name, owner, dashboard_port}
    prefixes   {label, branch}
    tracker    {type: local|github|gitlab|jira, ...fields of that type}
    ci         {type: zuul|github-actions|gitlab-ci|none, ...}
    policy     {<action>: auto|ask|never, log_download: auto|never, new_task: show|start}
    profiles   {default: <name or "">, allowed: [names]}
    scheduler  {enabled: bool, interval_minutes: int}
    repos      [{name, origin, upstream, default_branch, checks: [..], flags: [..]}]
    runner, factory_issues   kept as they are (not asked)
"""
import re
import shutil
import time
from pathlib import Path

from factory import config
from factory.errors import FactoryError

POLICY = {
    "after_spec_approval": "auto",
    "auto_fix": "ask",
    "push": "ask",
    "open_mr": "ask",
    "recheck_comment": "auto",
    "review_replies": "ask",
    "tracker_comment": "ask",
    "push_comment": "never",
    "tracker_label": "ask",
    "tracker_refine_label": "ask",
    "tracker_transition": "ask",
    "tracker_close": "ask",
    "tracker_story_points": "ask",
    "sync_fork": "auto",
}
# What the factory did before the policy existed; used by `import`.
IMPORTED_POLICY = dict(POLICY, review_replies="auto", tracker_comment="auto",
                       tracker_label="auto", tracker_transition="auto",
                       tracker_story_points="auto")

TRACKERS = ("local", "github", "gitlab", "jira")
CIS = ("zuul", "github-actions", "gitlab-ci", "none")
FLAGS = ("context-only", "never-merge")
REPO_NAME = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]*$")
SECTIONS = ("project", "prefixes", "tracker", "ci", "factory_issues", "profiles", "runner", "scheduler")

HEADER = """\
# software-factory project config. Yours to edit; ignored by git.
# Shape documented in config.yaml.example.
# Policy values: auto | ask | never. Merging, and pushing to an upstream
# default branch, are always "never" and cannot be configured.
"""

PROJECT_MD = """\
# Project rules

Instructions specific to this project, read by the factory's agents.
Ignored by git.
"""


class InvalidAnswers(FactoryError):
    """The answers do not make a config; `problems` says what is wrong with each."""

    def __init__(self, problems):
        self.problems = list(problems)
        super().__init__("invalid answers:\n" + "\n".join(f"  - {p}" for p in self.problems))


def _text(value):
    return "" if value is None else str(value).strip()


def _words(value):
    """A list of strings, from a list or from 'a, b, c'."""
    if isinstance(value, str):
        value = value.split(",")
    return [str(v).strip() for v in (value or []) if str(v).strip()]


def _one_of(problems, label, value, options):
    if value not in options:
        problems.append(f"{label}: {value!r} is not one of {', '.join(options)}")
    return value


def _whole(problems, label, value, default):
    value = default if value in (None, "") else value
    if isinstance(value, bool) or not str(value).isdigit() or int(value) < 1:
        problems.append(f"{label}: {value!r} is not a positive number")
        return default
    return int(value)


def _project(problems, answers):
    a = dict(answers.get("project") or {})
    a["name"] = _text(a.get("name"))
    if not a["name"]:
        problems.append("project.name: required")
    a["owner"] = _text(a.get("owner"))
    a["dashboard_port"] = _whole(problems, "project.dashboard_port", a.get("dashboard_port"), 8765)
    if a["dashboard_port"] > 65535:
        problems.append(f"project.dashboard_port: {a['dashboard_port']} is not a port")
    return a


def _prefixes(answers):
    a = dict(answers.get("prefixes") or {})
    default = config.DEFAULT_PREFIX
    label = a.get("label", default)
    branch = a.get("branch", default + "/")
    return {"label": "" if label is None else str(label), "branch": "" if branch is None else str(branch)}


def _tracker(problems, answers):
    t = dict(answers.get("tracker") or {})
    t["type"] = _one_of(problems, "tracker.type", t.get("type", "local"), TRACKERS)
    if t["type"] == "jira":
        t["project"] = _text(t.get("project"))
        if not t["project"]:
            problems.append("tracker.project: required for jira")
        t.setdefault("credentials", "~/.config/software-factory/jira.env")
    elif t["type"] == "local":
        t["dir"] = _text(t.get("dir")) or "tasks"
    elif t["type"] in ("github", "gitlab"):
        t["repo"] = _text(t.get("repo"))
        if not re.match(r"^[^/\s]+(/[^/\s]+)+$", t["repo"]):
            problems.append("tracker.repo: needs owner/name")
        t["host"] = _text(t.get("host")) or f"{t['type']}.com"
    return t


def _ci(problems, answers):
    ci = dict(answers.get("ci") or {})
    ci["type"] = _one_of(problems, "ci.type", ci.get("type", "none"), CIS)
    if ci["type"] in ("github-actions", "gitlab-ci"):
        return {"type": ci["type"]}
    return ci


def _policy(problems, answers):
    policy = dict(POLICY, new_task="show")
    policy.update(answers.get("policy") or {})
    for key, value in policy.items():
        if key == "log_download":
            _one_of(problems, f"policy.{key}", value, ("auto", "never"))
        elif key == "new_task":
            _one_of(problems, f"policy.{key}", value, ("show", "start"))
        else:
            _one_of(problems, f"policy.{key}", value, ("auto", "ask", "never"))
    if policy.get("log_download") is None:
        policy["log_download"] = "auto"
    return policy


def _profiles(problems, answers):
    pr = answers.get("profiles") or {}
    default = _text(pr.get("default"))
    if not default:
        return None
    names = _words(pr.get("allowed") or [default])
    return {"default": default, "allowed": names if default in names else [default, *names]}


def _flag(problems, label, value, default):
    """A yes/no: a real boolean or a word such as yes, no, true, false. "false" must not mean on."""
    if value is None or value == "":
        return default
    if isinstance(value, bool):
        return value
    word = str(value).strip().lower()
    if word in ("yes", "true", "on", "1"):
        return True
    if word in ("no", "false", "off", "0"):
        return False
    problems.append(f"{label}: {value!r} is not yes or no")
    return default


def _scheduler(problems, answers):
    sch = answers.get("scheduler") or {}
    # unattended work is opt-in, as in the interview
    return {"enabled": _flag(problems, "scheduler.enabled", sch.get("enabled"), False),
            "interval_minutes": _whole(problems, "scheduler.interval_minutes", sch.get("interval_minutes"), 15)}


def _repos(problems, answers):
    repos, seen = [], set()
    for i, r in enumerate(answers.get("repos") or []):
        name = _text(r.get("name"))
        where = f"repos[{i}]" + (f" ({name})" if name else "")
        if not REPO_NAME.match(name):
            problems.append(f"{where}: name must be letters, digits, '.', '_' or '-'")
        elif name in seen:
            problems.append(f"{where}: name is used twice")
        seen.add(name)
        flags = _words(r.get("flags"))
        for flag in flags:
            if flag not in FLAGS:
                problems.append(f"{where}: flag {flag!r} is not one of {', '.join(FLAGS)}")
        entry = {k: r[k] for k in ("path", "forge", "host", "vcs") if r.get(k)}
        entry.update(name=name, origin=_text(r.get("origin")), upstream=_text(r.get("upstream")),
                     default_branch=_text(r.get("default_branch")) or "main",
                     checks=_words(r.get("checks")), flags=flags)
        repos.append(entry)
    return config.normalize({"repos": repos})["repos"]


def ordered(cfg, policy):
    """The sections in the order a config.yaml reads best."""
    out = {k: cfg[k] for k in SECTIONS if cfg.get(k)}
    out["policy"] = policy
    out["repos"] = []
    for r in cfg["repos"]:
        entry = {k: r[k] for k in ("name", "forge", "host", "origin", "upstream",
                                   "default_branch") if r.get(k)}
        if r.get("path") != "repos/" + r["name"]:
            entry["path"] = r["path"]
        entry["checks"] = r.get("checks") or []
        if r.get("flags"):
            entry["flags"] = r["flags"]
        out["repos"].append(entry)
    return out


def build_config(answers):
    """Check the answers and return the config as an ordered dict.
    Raises InvalidAnswers listing every problem found."""
    problems = []
    cfg = {
        "project": _project(problems, answers),
        "prefixes": _prefixes(answers),
        "tracker": _tracker(problems, answers),
        "ci": _ci(problems, answers),
        "profiles": _profiles(problems, answers),
        "scheduler": _scheduler(problems, answers),
        "repos": _repos(problems, answers),
    }
    for kept in ("runner", "factory_issues"):
        cfg[kept] = answers.get(kept)
    policy = _policy(problems, answers)
    if problems:
        raise InvalidAnswers(problems)
    return ordered(cfg, policy)


def render(data):
    import yaml
    return HEADER + "\n" + yaml.safe_dump(data, sort_keys=False, width=100)


def write(path, data, say=print):
    """Write config.yaml (keeping a backup of an older one) and a project.md
    beside it when there is none."""
    path = Path(path)
    if path.is_file():
        backup = path.with_name(f"{path.name}.bak-{int(time.time())}")
        shutil.copy2(path, backup)
        say(f"backup: {backup}")
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(render(data))
    say(f"wrote {path}")
    rules = path.with_name("project.md")
    if not rules.exists():
        rules.write_text(PROJECT_MD)
        say(f"wrote {rules}")
