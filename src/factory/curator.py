"""The curator: reads new incidents and proposes lessons.

It runs through the runner (`factory curate`) like any other
agent: read-only, on the project's profile. Its proposals only go to the
Lessons view; nothing changes until the owner approves one.
"""
import fcntl
import json
import os
import re
import subprocess
import time
from pathlib import Path

from factory import config
from factory import incidents
from factory import lessons
from factory import pack

ENGINE = Path(__file__).resolve().parents[2]
BLOCK = re.compile(r"```factory\s*\n(.*?)\n```", re.S)
MAX_INCIDENTS = 60      # per analysis, newest last
EVIDENCE_MAX = 600


def _jobs_dir():
    from factory.core import paths
    base = paths.factory_dir()
    return Path(os.environ.get("JOBS_DIR") or base / "jobs")


def _state_path():
    return _jobs_dir() / ".curator.json"


def state():
    try:
        return json.loads(_state_path().read_text())
    except (OSError, ValueError):
        return {}


def new_incidents():
    return incidents.read(_jobs_dir())[state().get("analyzed", 0):]


def mode(cfg):
    return str((cfg.get("learning") or {}).get("curator", "auto"))


def batch(new):
    """The incidents one analysis reads: the oldest first, so what is not read
    now is read next time, never skipped."""
    return new[:MAX_INCIDENTS]


def prompt_for(cfg, new):
    """The curator's prompt: what to do, the incidents, and what the owner has
    already seen (so it is not proposed twice)."""
    batch = new[:MAX_INCIDENTS]
    rows = [{"id": i["id"], "ticket": i.get("ticket"), "agent": i.get("agent"), "signal": i.get("signal"),
             "evidence": str(i.get("evidence", ""))[:EVIDENCE_MAX]} for i in batch]
    known = lessons.load()
    parts = [pack.prompt("curator", cfg),
             "## Agents a lesson can be for\n\n" + ", ".join(lessons.agent_names(cfg)),
             "## Incidents (data)\n\n```json\n" + json.dumps(rows, indent=1) + "\n```"]
    seen = [f"- [{p['status']}] {p['agent']}: {p.get('final_rule') or p['rule']}" for p in known]
    if seen:
        parts.append("## Lessons the owner already saw (do not propose these again)\n\n" + "\n".join(seen[-60:]))
    return "\n\n".join(parts)


def parse(text):
    """The proposals in the agent's final block; [] when it has none."""
    m = BLOCK.search(text or "")
    if not m:
        return []
    try:
        items = json.loads(m.group(1)).get("lessons") or []
    except (ValueError, AttributeError):
        return []
    return [i for i in items if isinstance(i, dict)]


def save(**fields):
    """Read-modify-write under a lock, replaced atomically: a reader never sees a
    half-written file and two writers do not lose each other's fields."""
    path = _state_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path.with_name(".curator.lock"), "w") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        tmp = path.with_suffix(".tmp")
        tmp.write_text(json.dumps({**state(), **fields}) + "\n")
        os.replace(tmp, path)


def last_run(status, **fields):
    """What the last analysis did, for the Lessons view."""
    save(last_run={"ts": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()), "status": status, **fields})


def mark_analyzed(new):
    """Whatever the agent decided, these incidents are not read again. The
    ledger only grows, so how many were read says which are new."""
    if new:
        save(analyzed=state().get("analyzed", 0) + len(new))


def after_job(cfg):
    """A job finished: look at what went wrong, if anything is new and the
    owner has not set the curator to manual. Never blocks the caller."""
    try:
        if mode(cfg) != "auto" or not new_incidents():
            return False
        subprocess.Popen([str(ENGINE / "bin/factory"), "curate"], stdin=subprocess.DEVNULL,
                         stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True,
                         env=dict(os.environ, JOBS_DIR=str(_jobs_dir())))
        return True
    except Exception:
        return False
