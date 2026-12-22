"""Jira (REST v2 for a task and its writes, v3 search for the waiting list)."""
import base64
import json
import os
import shlex
import subprocess
import urllib.request
from pathlib import Path

from factory.core import proc
from factory.errors import FactoryError
from factory.trackers.base import Backend, TrackerError, register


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


DEFAULT_TYPES = ["Story", "Task", "Bug"]


def _issue_types(cfg):
    """The issue types a new task of the project can have (no sub-tasks), the usual first:
    Jira 9 and Cloud list them per project, older servers in the old createmeta."""
    project = (cfg.get("tracker") or {}).get("project") or ""
    names = []
    try:
        found = _get(cfg, f"/rest/api/2/issue/createmeta/{project}/issuetypes")
        names = [t.get("name") for t in found.get("values") or found.get("issueTypes") or []
                 if isinstance(t, dict) and not t.get("subtask")]
    except (TrackerError, ValueError):
        pass
    if not names:
        try:
            found = _get(cfg, f"/rest/api/2/issue/createmeta?projectKeys={project}")
            for p in found.get("projects") or []:
                names += [t.get("name") for t in p.get("issuetypes") or [] if not t.get("subtask")]
        except (TrackerError, ValueError):
            pass
    names = [n for n in dict.fromkeys(names) if n]
    if not names:
        return list(DEFAULT_TYPES)
    usual = [n for n in DEFAULT_TYPES if n in names]
    return usual + [n for n in names if n not in usual]


def _read_env(path):
    """JIRA_URL, JIRA_USERNAME and JIRA_PASSWORD from an env-style file."""
    script = (f"source {shlex.quote(str(path))} >&2; "
              'printf "%s\\0%s\\0%s" "$JIRA_URL" "$JIRA_USERNAME" "$JIRA_PASSWORD"')
    out = subprocess.run(["bash", "-c", script], capture_output=True, text=True).stdout.split("\0")
    values = dict(zip(("JIRA_URL", "JIRA_USERNAME", "JIRA_PASSWORD"), out + ["", "", ""]))
    for key, value in values.items():
        if not value:
            raise FactoryError(f"jira-todos: {key} not set in {path}")
    return values


def _search(url, user, password, jql, matched, limit=50, me=""):
    body = json.dumps({"jql": jql, "maxResults": limit, "fields": ["summary", "status", "project", "labels", "assignee"]},
                      separators=(",", ":"))
    p = proc.run(["curl", "-sf", "--max-time", "30", "-u", f"{user}:{password}", "-X", "POST",
                  "-H", "Content-Type: application/json", "-d", body, f"{url}/rest/api/3/search/jql"])
    if p.returncode != 0:
        raise FactoryError(f"jira-todos: Jira query failed: {jql}")
    try:
        issues = json.loads(p.stdout).get("issues") or []
    except ValueError:
        raise FactoryError(f"jira-todos: Jira query failed: {jql}")
    return [{"ticket": i["key"], "summary": i["fields"].get("summary"),
             "project": ((i["fields"].get("project") or {}).get("key") or ""),
             "status": ((i["fields"].get("status") or {}).get("name") or ""), "matched": matched,
             "assignee": ((i["fields"].get("assignee") or {}).get("displayName") or ""),
             "mine": matched == "assigned" or (bool(me) and ((i["fields"].get("assignee") or {}).get("displayName") or "") == me)}
            for i in issues]


def _connect(cfg):
    """(url, user, password) once Jira has said the credentials work."""
    creds = (cfg.get("tracker") or {}).get("credentials") or "~/.config/software-factory/jira.env"
    path = Path(os.path.expanduser(os.environ.get("JIRA_ENV_FILE") or creds))
    if not path.is_file():
        raise FactoryError(f"jira-todos: no credentials file at {path}")
    env = _read_env(path)
    url, user, password = env["JIRA_URL"], env["JIRA_USERNAME"], env["JIRA_PASSWORD"]
    # /search/jql answers 200 with empty results to anonymous callers, so bad
    # credentials would silently look like "no tickets". /myself needs auth.
    p = proc.run(["curl", "-s", "-o", "/dev/null", "-w", "%{http_code}", "--max-time", "30",
                  "-u", f"{user}:{password}", f"{url}/rest/api/3/myself"])
    if p.returncode != 0:
        raise FactoryError(f"jira-todos: could not reach {url} (check JIRA_URL in {path})")
    if p.stdout.strip() != "200":
        raise FactoryError(f"jira-todos: Jira authentication failed (HTTP {p.stdout.strip()}) — "
                           f"check JIRA_USERNAME/JIRA_PASSWORD in {path}")
    return url, user, password


def _todos(cfg, rules):
    url, user, password = _connect(cfg)
    if rules["query"]:
        found = _search(url, user, password, rules["query"], "query")
    else:
        found = []
        if rules["assigned"]:
            found += _search(url, user, password, 'assignee = currentUser() AND statusCategory = "To Do"', "assigned")
        for label in rules["labels"]:
            found += _search(url, user, password, f'labels = "{label}"', "labeled")
    seen, result = set(), []
    for record in found:  # assigned first: it keeps its record when a key is in both
        if record["ticket"] not in seen:
            seen.add(record["ticket"])
            result.append(record)
    return result


def _backlog(cfg, rules, exclude):
    url, user, password = _connect(cfg)
    project = (cfg.get("tracker") or {}).get("project") or ""
    jql = f'project = "{project}" AND resolution = Unresolved'
    if rules["labels"]:
        jql += " AND labels in (" + ", ".join(f'"{l}"' for l in rules["labels"]) + ")"
    jql += " ORDER BY created DESC"
    who = proc.run(["curl", "-sf", "--max-time", "30", "-u", f"{user}:{password}", f"{url}/rest/api/3/myself"])
    try:
        me = json.loads(who.stdout).get("displayName") or ""
    except ValueError:
        me = ""
    found = _search(url, user, password, jql, "backlog", limit=min(100, rules["limit"] + len(exclude)), me=me)
    return [r for r in found if r["ticket"] not in exclude][:rules["limit"]]


@register
class Jira(Backend):
    name = "jira"
    backlog_supported = True
    id_pattern = r"[A-Z][A-Z0-9]*-[0-9]+"
    filter_keys = ("assigned", "labels", "query")     # `query` is your own JQL, replacing the other two
    task_word = "tickets"

    def validate(self, problems, section):
        section["project"] = (str(section.get("project") or "")).strip()
        if not section["project"]:
            problems.append("tracker.project: required for jira")
        section.setdefault("credentials", "~/.config/software-factory/jira.env")

    def task(self, cfg, ticket):
        return _jira_task(cfg, ticket)

    def todos(self, cfg):
        return _todos(cfg, self.todo_rules(cfg))

    def backlog(self, cfg, exclude):
        return _backlog(cfg, self.backlog_rules(cfg), exclude)

    def comment(self, cfg, ticket, text):
        _jira_comment(cfg, ticket, text)

    def labels(self, cfg, ticket):
        issue = _get(cfg, f"/rest/api/2/issue/{ticket}?fields=labels")
        return list((issue.get("fields") or {}).get("labels") or [])

    def add_label(self, cfg, ticket, label):
        _jira_label(cfg, ticket, label)

    def remove_label(self, cfg, ticket, label):
        _call(cfg, "PUT", f"/rest/api/2/issue/{ticket}", {"update": {"labels": [{"remove": label}]}})

    def transition(self, cfg, ticket, status):
        _jira_transition(cfg, ticket, status)

    def close(self, cfg, ticket, status):
        _jira_transition(cfg, ticket, status)

    def assign_to_me(self, cfg, ticket):
        me = _get(cfg, "/rest/api/2/myself")
        # Jira Cloud names a user by accountId, Server and Data Center by name
        who = {"accountId": me["accountId"]} if me.get("accountId") else {"name": me.get("name") or me.get("key")}
        if not any(who.values()):
            raise TrackerError("could not find your Jira user")
        _call(cfg, "PUT", f"/rest/api/2/issue/{ticket}/assignee", who)

    def set_points(self, cfg, ticket, points):
        field = _points_field(cfg)
        if not field:
            raise TrackerError("this tracker has no story points field")
        _call(cfg, "PUT", f"/rest/api/2/issue/{ticket}", {"fields": {field: float(points)}})

    def url_template(self, cfg):
        return _credentials(cfg)[0].rstrip("/") + "/browse/{id}"

    def new_issue_fields(self, cfg):
        return {"labels": True, "points": bool(_points_field(cfg)), "types": _issue_types(cfg), "assign": True}

    def known_labels(self, cfg):
        # Jira's labels are shared by every project of the site: the first page of them
        try:
            found = _get(cfg, "/rest/api/2/label?maxResults=100")
        except (TrackerError, ValueError):
            return []
        return [n for n in (found.get("values") or []) if isinstance(n, str) and n][:100] if isinstance(found, dict) else []

    def create_issue(self, cfg, issue):
        project = (cfg.get("tracker") or {}).get("project") or ""
        if not project:
            raise TrackerError("set tracker.project in config.yaml")
        fields = {"project": {"key": project}, "summary": issue["title"], "description": issue["body"]}
        if issue["type"]:
            fields["issuetype"] = {"name": issue["type"]}
        if issue["labels"]:
            fields["labels"] = issue["labels"]
        try:
            made = json.loads(_call(cfg, "POST", "/rest/api/2/issue", {"fields": fields}) or b"{}")
        except ValueError:
            made = {}
        ticket = made.get("key")
        if not ticket:
            raise TrackerError("Jira did not say which issue it opened")
        # points and the assignee are set after: many create screens do not offer them,
        # and the issue exists either way, so a failure there is a warning, not an error
        warnings = []
        if issue["points"] is not None:
            try:
                self.set_points(cfg, ticket, issue["points"])
            except TrackerError as e:
                warnings.append(f"story points not set: {e}")
        if issue["assign"]:
            try:
                self.assign_to_me(cfg, ticket)
            except (TrackerError, KeyError) as e:
                warnings.append(f"not assigned to you: {e}")
        return {"ticket": ticket, "url": self.url_template(cfg).replace("{id}", ticket), "warnings": warnings}
