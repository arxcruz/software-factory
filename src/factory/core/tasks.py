"""Tasks waiting for the owner in the tracker, for the board. Ported from
bin/jira-todos.sh. Read-only.

Jira: two REST searches (assigned to me and still To Do; carrying the
`<label prefix>:todo` label), de-duplicated, the "assigned" match winning.
Other trackers answer through the engine's tracker module. Without
credentials the feature is absent (an error with a clear message, never a
crash).
"""
import json
import os
import shlex
import subprocess
from pathlib import Path

from factory.core import config, paths, proc
from factory.core.jsonio import write_json
from factory.errors import FactoryError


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


def _search(url, user, password, jql, matched):
    body = json.dumps({"jql": jql, "maxResults": 50, "fields": ["summary", "status", "project", "labels"]},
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
             "status": ((i["fields"].get("status") or {}).get("name") or ""), "matched": matched}
            for i in issues]


def _jira(cfg):
    prefix = (cfg.get("prefixes") or {}).get("label", "")
    todo_label = f"{prefix}:todo" if prefix else "todo"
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
    assigned = _search(url, user, password, 'assignee = currentUser() AND statusCategory = "To Do"', "assigned")
    labeled = _search(url, user, password, f'labels = "{todo_label}"', "labeled")
    seen, result = set(), []
    for record in assigned + labeled:  # assigned first: it keeps its record when a key is in both
        if record["ticket"] not in seen:
            seen.add(record["ticket"])
            result.append(record)
    return result


def todos():
    """The waiting tasks, as a list of records."""
    cfg = config.load()
    kind = (cfg.get("tracker") or {}).get("type", "jira")
    if kind == "jira":
        return _jira(cfg)
    from factory import tracker
    try:
        return tracker._local_todos(cfg) if kind == "local" else tracker._forge_todos(cfg)
    except (tracker.TrackerError, subprocess.TimeoutExpired) as e:
        raise FactoryError(f"todos: {e}")


def save(records, out):
    """Write the list as the board's cache file, atomically."""
    write_json(out, records, indent=None)
