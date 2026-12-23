"""Who may reach the agents. Text written by someone the owner does not trust
never goes to an agent: this check runs in the factory's code, before any
agent starts.

An author is trusted when they are the project's owner, are named in
`trust.users`, or the forge says they can write to the repository (GitHub
write, maintain or admin; GitLab Developer, level 30, or above). Anything
else, and every failure to find out, is outside.

  trust: {users: [names], by_permission: true}
"""
import json
import time
from collections import namedtuple
from urllib.parse import quote

from factory.core import proc

Verdict = namedtuple("Verdict", "ok reason")

TTL = 300                      # seconds a successful answer is remembered, per process
TIMEOUT = 30
GITHUB_WRITE = ("write", "maintain", "admin")
GITLAB_DEVELOPER = 30

_cache = {}                    # (host, project, login) -> (expires, Verdict); successes only


def clear_cache():
    _cache.clear()


def settings(cfg):
    """(names in trust.users, lower case; whether the forge's permission counts)."""
    section = (cfg or {}).get("trust")
    section = section if isinstance(section, dict) else {}
    users = section.get("users") or []
    users = [users] if isinstance(users, str) else users
    names = [str(u).strip().lower() for u in users if str(u).strip()] if isinstance(users, list) else []
    return names, section.get("by_permission", True) is not False


def _said(p):
    return f"{p.stderr or ''} {p.stdout or ''}"


def _github(host, project, login):
    path = f"repos/{project}/collaborators/{quote(login, safe='')}/permission"
    p = proc.run(["gh", "api", *(["--hostname", host] if host else []), path], timeout=TIMEOUT)
    if p.returncode != 0:
        return Verdict(False, "forge refused (403)" if "403" in _said(p) else "unknown"), False
    data = json.loads(p.stdout)
    if not isinstance(data, dict):
        return Verdict(False, "unknown"), False
    perms = (str(data.get("permission") or "").lower(), str(data.get("role_name") or "").lower())
    if any(x in GITHUB_WRITE for x in perms):
        return Verdict(True, "permission"), True
    return Verdict(False, "no permission"), True


def _gitlab(host, project, login, user_id):
    base = ["glab", "api", *(["--hostname", host] if host else [])]
    if user_id is None:
        p = proc.run([*base, f"users?username={quote(login, safe='')}"], timeout=TIMEOUT)
        if p.returncode != 0:
            return Verdict(False, "forge refused (403)" if "403" in _said(p) else "unknown"), False
        found = json.loads(p.stdout)
        found = [u for u in found if isinstance(u, dict) and str(u.get("username", "")).lower() == login.lower()] \
            if isinstance(found, list) else []
        if not found or found[0].get("id") is None:
            return Verdict(False, "unknown"), False
        user_id = found[0]["id"]
    p = proc.run([*base, f"projects/{quote(project, safe='')}/members/all/{int(user_id)}"], timeout=TIMEOUT)
    if p.returncode != 0:
        return Verdict(False, "forge refused (403)" if "403" in _said(p) else "unknown"), False
    data = json.loads(p.stdout)
    level = data.get("access_level") if isinstance(data, dict) else None
    if isinstance(level, bool) or not isinstance(level, int):
        return Verdict(False, "unknown"), False
    if level >= GITLAB_DEVELOPER:
        return Verdict(True, "permission"), True
    return Verdict(False, "no permission"), True


def admit(cfg, host, project, ticket, repo, kind, ident, author, text, ts=None, user_id=None, file=None,
          line=None, text_sha=None, mr=None):
    """May this text reach an agent? Yes for a trusted author, and for a text the owner let through (the
    hash must match the text as it is now). Anything else is kept in jobs/.held/<ticket>.json (when the
    job is known) and the answer is (False, reason). Never raises."""
    from factory.core import held
    verdict = trusted(cfg, host, project, author, user_id)
    if verdict.ok:
        return True, verdict.reason
    try:
        digest = text_sha or held.sha(text)
        if ticket and held.allowed(ticket, {"repo": repo, "kind": kind, "id": ident}, digest):
            return True, "let through"
        if ticket:
            held.hold(ticket, repo, kind, ident, author, ts, text, verdict.reason, file, line, mr=mr)
    except Exception:
        pass
    return False, verdict.reason


def trusted(cfg, host, project, login, user_id=None):
    """A Verdict (ok, reason) for `login` on `project`. Never raises."""
    try:
        return _trusted(cfg, host, project, login, user_id)
    except Exception:
        return Verdict(False, "unknown")


def _trusted(cfg, host, project, login, user_id):
    login = str(login or "").strip()
    if not login or not project:
        return Verdict(False, "unknown")
    who = login.lower()
    owner = str(((cfg or {}).get("project") or {}).get("owner") or "").strip().lower()
    if owner and who == owner:
        return Verdict(True, "owner")
    users, by_permission = settings(cfg)
    if who in users:
        return Verdict(True, "listed")
    if not by_permission:
        return Verdict(False, "no permission")
    key = (host or "", project, who)
    hit = _cache.get(key)
    if hit and hit[0] > time.monotonic():
        return hit[1]
    try:
        verdict, cacheable = (_github(host, project, login) if "github" in (host or "")
                              else _gitlab(host, project, login, user_id))
    except Exception:           # a command error, a timeout, an answer that does not parse
        return Verdict(False, "unknown")
    if cacheable:               # a failed lookup is never remembered
        _cache[key] = (time.monotonic() + TTL, verdict)
    return verdict
