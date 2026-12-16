"""Tracker access: jira, github issues, gitlab issues or local spec files.

Reads a task and lists waiting ones; the only writes are a comment, a label
and (jira) a status transition.

  tracker.py todos     # waiting tasks as JSON, for the board
"""
import base64
import json
import os
import re
import shlex
import subprocess
import sys
import urllib.request
from pathlib import Path
from urllib.parse import quote

from factory import config


class TrackerError(Exception):
    pass


def _credentials(cfg):
    tracker = cfg.get("tracker") or {}
    path = Path(os.path.expanduser(
        os.environ.get("JIRA_ENV_FILE")
        or tracker.get("credentials") or "~/.config/software-factory/jira.env"))
    if not path.is_file():
        raise TrackerError(f"no Jira credentials file at {path}")
    script = (f"source {shlex.quote(str(path))} >&2; "
              'printf "%s\\0%s\\0%s" "$JIRA_URL" "$JIRA_USERNAME" "$JIRA_PASSWORD"')
    out = subprocess.run(["bash", "-c", script], capture_output=True, text=True).stdout
    parts = out.split("\0")
    if len(parts) != 3 or not all(parts):
        raise TrackerError(f"{path} must set JIRA_URL, JIRA_USERNAME, JIRA_PASSWORD")
    return parts


def _call(cfg, method, path, body):
    url, user, password = _credentials(cfg)
    request = urllib.request.Request(
        url.rstrip("/") + path, data=None if body is None else json.dumps(body).encode(),
        method=method,
        headers={"Content-Type": "application/json",
                 "Authorization": "Basic " + base64.b64encode(
                     f"{user}:{password}".encode()).decode()})
    try:
        with urllib.request.urlopen(request, timeout=30) as response:
            return response.read()
    except OSError as e:
        raise TrackerError(f"Jira {method} {path} failed: {e}")


def _jira_comment(cfg, ticket, text):
    _call(cfg, "POST", f"/rest/api/2/issue/{ticket}/comment", {"body": text})


def _jira_label(cfg, ticket, label):
    _call(cfg, "PUT", f"/rest/api/2/issue/{ticket}",
          {"update": {"labels": [{"add": label}]}})


def _get(cfg, path):
    return json.loads(_call(cfg, "GET", path, None) or b"{}")


def _jira_transition(cfg, ticket, status):
    options = _get(cfg, f"/rest/api/2/issue/{ticket}/transitions").get("transitions", [])
    wanted = next((t for t in options
                   if status.lower() in (t.get("name", "").lower(),
                                         (t.get("to") or {}).get("name", "").lower())), None)
    if not wanted:
        raise TrackerError(f"{ticket} has no transition to '{status}'")
    _call(cfg, "POST", f"/rest/api/2/issue/{ticket}/transitions",
          {"transition": {"id": wanted["id"]}})


def _jira_task(cfg, ticket):
    """The task as {summary, status, assigned_to_me, assignee, markdown}."""
    points_field = _points_field(cfg)
    fields = _get(cfg, f"/rest/api/2/issue/{ticket}?fields=summary,description,status,"
                       "assignee,issuetype,priority,labels,comment,issuelinks,parent,attachment"
                       + (f",{points_field}" if points_field else "")
                  ).get("fields") or {}
    me = _get(cfg, "/rest/api/2/myself")
    assignee = fields.get("assignee") or {}
    same = any(assignee.get(k) and assignee.get(k) == me.get(k)
               for k in ("accountId", "name", "key", "emailAddress"))
    name = lambda value: (value or {}).get("name", "")
    parts = [f"# {ticket} — {fields.get('summary', '')}",
             f"Type: {name(fields.get('issuetype'))} · Status: {name(fields.get('status'))} · "
             f"Priority: {name(fields.get('priority'))} · "
             f"Assignee: {assignee.get('displayName') or 'none'}",
             "Labels: " + (", ".join(fields.get("labels") or []) or "none")]
    links = []
    if fields.get("parent"):
        links.append(f"- parent {fields['parent']['key']}: "
                     f"{fields['parent'].get('fields', {}).get('summary', '')}")
    for link in fields.get("issuelinks") or []:
        for side, word in (("outwardIssue", "outward"), ("inwardIssue", "inward")):
            if link.get(side):
                links.append(f"- {link['type'].get(word, 'linked')} {link[side]['key']}: "
                             f"{link[side].get('fields', {}).get('summary', '')}")
    if links:
        parts.append("## Links\n\n" + "\n".join(links))
    parts.append("## Description\n\n" + (fields.get("description") or "(empty)"))
    comments = (fields.get("comment") or {}).get("comments") or []
    if comments:
        parts.append("## Comments\n\n" + "\n\n".join(
            f"**{(c.get('author') or {}).get('displayName', '?')}** ({c.get('created', '')[:10]}):\n"
            f"{c.get('body', '')}" for c in comments))
    if fields.get("attachment"):
        parts.append("## Attachments (not downloaded)\n\n"
                     + "\n".join(f"- {a.get('filename')}" for a in fields["attachment"]))
    return {"summary": fields.get("summary", ""), "status": name(fields.get("status")),
            "points": fields.get(points_field) if points_field else None,
            "points_supported": bool(points_field),
            "assigned_to_me": same, "assignee": assignee.get("displayName"),
            "markdown": "\n\n".join(parts) + "\n"}


def _points_field(cfg):
    """The id of the story points field: configured, or found by its name."""
    configured = (cfg.get("tracker") or {}).get("story_points_field")
    if configured:
        return configured
    try:
        fields = json.loads(_call(cfg, "GET", "/rest/api/2/field", None) or b"[]")
        return next((f["id"] for f in fields if isinstance(f, dict)
                     and f.get("name", "").lower() in ("story points", "story point estimate")), None)
    except (TrackerError, ValueError, TypeError, KeyError):
        return None


def set_points(cfg, ticket, points):
    field = _points_field(cfg)
    if kind(cfg) != "jira" or not field:
        raise TrackerError("this tracker has no story points field")
    _call(cfg, "PUT", f"/rest/api/2/issue/{ticket}", {"fields": {field: float(points)}})


def remove_label(cfg, ticket, label):
    if kind(cfg) == "jira":
        _call(cfg, "PUT", f"/rest/api/2/issue/{ticket}",
              {"update": {"labels": [{"remove": label}]}})
    elif kind(cfg) == "local":
        _local_log(cfg, ticket, f"label removed: {label}")
    elif kind(cfg) == "github":
        _api(cfg, _issue_path(cfg, ticket) + f"/labels/{quote(label, safe='')}", "DELETE")
    else:
        _api(cfg, _issue_path(cfg, ticket), "PUT", [("remove_labels", label)])


# --- github / gitlab issues ---------------------------------------------------

def settings(cfg):
    return cfg.get("tracker") or {}


def kind(cfg):
    return settings(cfg).get("type") or "jira"


def valid_id(cfg, ticket):
    """Is this a task id of the configured tracker? (also a safe file name)"""
    pattern = {"jira": r"[A-Z][A-Z0-9]*-[0-9]+", "github": r"issue-[0-9]+",
               "gitlab": r"issue-[0-9]+", "local": r"[A-Za-z0-9][\w.-]*"}.get(kind(cfg))
    return bool(pattern) and bool(re.fullmatch(pattern, ticket)) and ".." not in ticket


def _repo(cfg):
    repo = settings(cfg).get("repo") or settings(cfg).get("project") or ""
    if not re.fullmatch(r"[\w.-]+(/[\w.-]+)+", repo):
        raise TrackerError("set tracker.repo (owner/name) in config.yaml")
    default = "github.com" if kind(cfg) == "github" else "gitlab.com"
    return settings(cfg).get("host") or default, repo


def _api(cfg, path, method="GET", fields=()):
    host, _ = _repo(cfg)
    tool = "gh" if kind(cfg) == "github" else "glab"
    cmd = [tool, "api", "--hostname", host, path]
    if method != "GET":
        cmd += ["-X", method]
    for key, value in fields:
        cmd += ["-f", f"{key}={value}"]
    r = subprocess.run(cmd, capture_output=True, text=True, timeout=60)
    if r.returncode != 0:
        raise TrackerError(f"{tool} api failed: {(r.stderr or r.stdout).strip()[:300]}")
    return json.loads(r.stdout or "null")


def _issue_path(cfg, ticket):
    if not valid_id(cfg, ticket):
        raise TrackerError(f"not an issue id: {ticket} (expected issue-<number>)")
    number = ticket.split("-", 1)[1]
    _, repo = _repo(cfg)
    if kind(cfg) == "github":
        return f"repos/{repo}/issues/{number}"
    return f"projects/{quote(repo, safe='')}/issues/{number}"


def _me(cfg):
    user = _api(cfg, "user") or {}
    return user.get("login") or user.get("username")


def _forge_task(cfg, ticket):
    path = _issue_path(cfg, ticket)
    issue = _api(cfg, path)
    github = kind(cfg) == "github"
    people = [a.get("login") or a.get("username") for a in issue.get("assignees") or []]
    labels = [l["name"] if isinstance(l, dict) else l for l in issue.get("labels") or []]
    comments = _api(cfg, path + ("/comments" if github else "/notes") + "?per_page=100") or []
    parts = [f"# {ticket} — {issue.get('title', '')}",
             f"State: {issue.get('state')} · Assignees: {', '.join(people) or 'none'}",
             "Labels: " + (", ".join(labels) or "none"),
             "## Description\n\n" + ((issue.get("body") if github
                                       else issue.get("description")) or "(empty)")]
    written = [f"**{(c.get('user') or c.get('author') or {}).get('login') or (c.get('author') or {}).get('username')}**:\n"
               f"{c.get('body', '')}" for c in comments if not c.get("system")]
    if written:
        parts.append("## Comments\n\n" + "\n\n".join(written))
    return {"summary": issue.get("title", ""), "status": issue.get("state", ""),
            "assigned_to_me": _me(cfg) in people, "assignee": ", ".join(people) or None,
            "markdown": "\n\n".join(parts) + "\n"}


def _forge_todos(cfg):
    host, repo = _repo(cfg)
    me = _me(cfg)
    prefix = cfg["prefixes"]["label"]
    label = f"{prefix}:todo" if prefix else "todo"
    found = {}
    for matched, wanted in (("assigned", ("assignee", me)), ("labeled", ("labels", label))):
        key, value = wanted
        if kind(cfg) == "github":
            path = f"repos/{repo}/issues?state=open&per_page=50&{key}={quote(value)}"
        else:
            key = "assignee_username" if key == "assignee" else key
            path = (f"projects/{quote(repo, safe='')}/issues?state=opened&per_page=50"
                    f"&{key}={quote(value)}")
        for issue in _api(cfg, path) or []:
            if "pull_request" in issue:
                continue  # github lists pull requests as issues
            number = issue.get("number") or issue.get("iid")
            found.setdefault(f"issue-{number}", {
                "ticket": f"issue-{number}", "summary": issue.get("title", ""),
                "project": repo, "status": issue.get("state", ""), "matched": matched})
    return list(found.values())


# --- local spec files ---------------------------------------------------------

def _tasks_dir(cfg):
    folder = Path(os.path.expanduser(settings(cfg).get("dir") or "tasks"))
    return folder if folder.is_absolute() else config.config_path().parent / folder


def _task_file(cfg, ticket):
    if not valid_id(cfg, ticket):
        raise TrackerError(f"not a task name: {ticket}")
    path = _tasks_dir(cfg) / f"{ticket}.md"
    if not path.is_file():
        raise TrackerError(f"no task file at {path}")
    return path


def _title(text, fallback):
    first = next((l for l in text.splitlines() if l.strip()), "")
    return first.lstrip("# ").strip() or fallback


def _local_task(cfg, ticket):
    text = _task_file(cfg, ticket).read_text()
    return {"summary": _title(text, ticket), "status": "open", "assigned_to_me": True,
            "assignee": None, "markdown": text}


def _local_todos(cfg):
    out = []
    for path in sorted(_tasks_dir(cfg).glob("*.md")):
        if path.name.endswith(".log.md") or not valid_id(cfg, path.stem):
            continue
        out.append({"ticket": path.stem, "summary": _title(path.read_text(), path.stem),
                    "project": "local", "status": "open", "matched": "assigned"})
    return out


def _local_log(cfg, ticket, line):
    path = _task_file(cfg, ticket).with_suffix(".log.md")
    with open(path, "a") as f:
        f.write(line.rstrip() + "\n\n")


# --- what the runner uses -----------------------------------------------------

def task(cfg, ticket):
    if kind(cfg) == "jira":
        return _jira_task(cfg, ticket)
    if kind(cfg) == "local":
        return _local_task(cfg, ticket)
    return _forge_task(cfg, ticket)


def comment(cfg, ticket, text):
    if kind(cfg) == "jira":
        return _jira_comment(cfg, ticket, text)
    if kind(cfg) == "local":
        return _local_log(cfg, ticket, text)
    path = _issue_path(cfg, ticket) + ("/comments" if kind(cfg) == "github" else "/notes")
    _api(cfg, path, "POST", [("body", text)])


def add_label(cfg, ticket, label):
    if kind(cfg) == "jira":
        return _jira_label(cfg, ticket, label)
    if kind(cfg) == "local":
        return _local_log(cfg, ticket, f"label: {label}")
    if kind(cfg) == "github":
        _api(cfg, _issue_path(cfg, ticket) + "/labels", "POST", [("labels[]", label)])
    else:
        _api(cfg, _issue_path(cfg, ticket), "PUT", [("add_labels", label)])


def transition(cfg, ticket, status):
    if kind(cfg) == "jira":
        return _jira_transition(cfg, ticket, status)
    # issues and local files have no workflow states to move through


def url_template(cfg):
    """Link to a task; {id} is the job name, {n} the issue number."""
    try:
        if kind(cfg) == "jira":
            return _credentials(cfg)[0].rstrip("/") + "/browse/{id}"
        if kind(cfg) == "local":
            return ""
        host, repo = _repo(cfg)
    except TrackerError:
        return ""
    middle = "issues" if kind(cfg) == "github" else "-/issues"
    return f"https://{host}/{repo}/{middle}/{{n}}"


if __name__ == "__main__":
    if sys.argv[1:] != ["todos"]:
        sys.exit(__doc__)
    settings_ = config.load()
    try:
        if kind(settings_) == "jira":
            sys.exit("tracker.py: jira todos come from bin/jira-todos.sh")
        print(json.dumps(_local_todos(settings_) if kind(settings_) == "local"
                         else _forge_todos(settings_)))
    except (TrackerError, subprocess.TimeoutExpired) as e:
        sys.exit(f"todos: {e}")
