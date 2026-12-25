"""A job's state.json and its transitions: the one place that writes it.

Ported from bin/job.sh. Agents and the dashboard go through this instead of
editing the file by hand.
"""
from factory.core import config, paths
from factory.core.clock import now
from factory.core.jsonio import read_json, write_json
from factory.errors import FactoryError

OPEN_MR = ("submitted", "never-merge-submitted")


def _load(ticket):
    data = read_json(paths.state_file(ticket))
    if data is None:
        raise FactoryError(f"no such job: {ticket}")
    return data


def exists(ticket):
    return paths.state_file(ticket).is_file()


def create(ticket, phase="fetch"):
    """Make jobs/<ticket>/ with its first state. Returns the state file path."""
    sf = paths.state_file(ticket)
    if sf.is_file():
        raise FactoryError(f"job {ticket} already exists")
    ts = now()
    write_json(sf, {
        "ticket": ticket, "phase": phase, "created": ts, "updated": ts,
        "jira": {"labels_applied": [], "comment_ids": []},
        "repos": [],
        "history": [{"ts": ts, "from": "", "to": phase, "note": "job created"}],
    })
    return sf


def advance(ticket, to, note="", clear=()):
    """Move the job to another phase and record it in its history. `clear` names fields to remove."""
    data = _load(ticket)
    for key in clear:
        data.pop(key, None)
    ts = now()
    data["history"] = list(data.get("history") or []) + [
        {"ts": ts, "from": data.get("phase"), "to": to, "note": note}]
    data["phase"] = to
    data["updated"] = ts
    write_json(paths.state_file(ticket), data)
    return data


def scope(ticket, repo, branch=None):
    """Put a repo in the job's scope (or reset it to `scoped`)."""
    data = _load(ticket)
    branch = branch or config.branch_for(ticket)
    data["updated"] = now()
    data["repos"] = [r for r in (data.get("repos") or []) if r.get("name") != repo] + [
        {"name": repo, "branch": branch, "status": "scoped"}]
    write_json(paths.state_file(ticket), data)
    return data


def unscope(ticket, repo, force=False):
    """Take a repo out of the job's scope. Refuses while its MR is tracked."""
    data = _load(ticket)
    if not force:
        entry = next((r for r in (data.get("repos") or []) if r.get("name") == repo), None)
        if entry and entry.get("status") in OPEN_MR:
            lines = [f"refusing to remove {repo} from {ticket}: status is '{entry['status']}' "
                     "and its MR would be untracked"]
            url = (entry.get("mr") or {}).get("url")
            if url:
                lines.append(f"  tracked MR: {url}")
            lines.append("  re-add it with 'factory scope' or override with --force")
            raise FactoryError("\n".join(lines))
    data["updated"] = now()
    data["repos"] = [r for r in (data.get("repos") or []) if r.get("name") != repo]
    write_json(paths.state_file(ticket), data)
    return data


def show(ticket):
    return _load(ticket)
