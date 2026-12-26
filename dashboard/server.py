#!/usr/bin/env python3
"""software-factory dashboard server.

Serves the kanban board with live job state and accepts writes back. Work
is done by the headless runner (`factory`), started in the background.

  GET  /                         the board (rendered from jobs/, always fresh)
  GET  /api/jobs                 job state, decisions, waiting tasks
  GET  /api/output/<t>           a job's reports, chat and live activity
  GET  /api/spec/<t>             the job's spec.md
  GET  /api/rca/<t>              the job's newest rca.md
  POST /api/jira-start/<t>       create the job for a waiting task and start it
  POST /api/start/<t>            start or resume headless work
  POST /api/research/<t>         investigate a task
  POST /api/check/<t>            check one job's merge requests and CI
  POST /api/check-all            the same for every job with a merge request
  POST /api/rca/<t>              analyze a failed CI job
  POST /api/rca-clean/<t>        delete jobs/<t>/rca/ (logs)
  GET  /api/job-delete/<t>       {refusal, losses}: why a finished job cannot be deleted (the forge is asked
                                 whether its merge requests are still open), and what a delete would lose
  POST /api/job-delete/<t>       delete a job in Done: its folder and worktrees (the owner's action)
  GET  /api/build-rcas           RCAs of builds with no ticket (jobs/.project/rca/)
  GET  /api/build-rcas?id=<id>   one of those reports
  POST /api/build-rca            RCA of a build link, no ticket: {url}
  POST /api/build-rca-clean      delete a ticketless build's RCA (logs and report): {id}
  POST /api/chat/<t>             a message to the job's agent
  POST /api/chat-clear/<t>       start a new conversation
  POST /api/decide/<id>          approve or decline a request
  POST /api/retry/<t>            run a stopped step again
  POST /api/dismiss/<t>          remove a stopped or failed step from the list
  POST /api/answers/<t>          refinement answers -> refine.sh answer
  POST /api/phase/<t>            move a card -> job.sh phase
  POST /api/profile/<t>          the agent profile of one job
  POST /api/default-profile      the project's default profile
  POST /api/refresh              `factory refresh` on jobs with merge requests, and the
                                 waiting tasks (also on a timer)
  POST /api/update-repos         factory sync
  POST /api/unlock               {"ok": true} when X-Factory-Key is right (every POST needs it)
  POST /api/allow                let one held text through: {ticket, repo, kind, id, sha256}
  GET  /api/held/<t>             what was held back from the agents for a job, in full (the owner's page only)
  GET  /api/issue-drafts         the new-issue drafts, and what a new task of the tracker can carry
  GET  /api/issue-draft/<id>     one draft: the interview so far, whether the agent is working
  POST /api/issue-draft          a new issue: {request}; the interview agent starts
  POST /api/issue-draft/<id>/answer   {answers} | {feedback} | {write_now}; the agent answers
  POST /api/issue-draft/<id>/retry    run the agent again after it failed
  POST /api/issue-draft/<id>/create   open the task: {issue: {title, body, labels, type, points}, assign}
  POST /api/issue-draft/<id>/start    create the opened task's job and start it
  POST /api/issue-draft/<id>/delete   throw the draft away

Binds 127.0.0.1 only. Run: factory/bin/serve.sh
"""
import contextlib
import fcntl
import io
import json
import os
import re
import shutil
import subprocess
import sys
import threading
import time
import webbrowser
from datetime import datetime, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse

_ENGINE = Path(__file__).resolve().parent.parent
if __name__ == "__main__":
    # config.yaml needs PyYAML, which lives in the factory's venv. Without
    # this the board would silently ignore the project's settings.
    try:
        import yaml  # noqa: F401
    except ImportError:
        _python = _ENGINE / ".venv/bin/python"
        if _python.is_file() and Path(sys.prefix).resolve() != (_ENGINE / ".venv").resolve():
            os.execv(str(_python), [str(_python), *sys.argv])

sys.path.insert(0, str(_ENGINE / "src"))
from factory import actions  # noqa: E402
from factory import agentdefs  # noqa: E402
from factory import agents  # noqa: E402  (reads each agent's own output format)
from factory import config  # noqa: E402
from factory import curator  # noqa: E402
from factory import incidents  # noqa: E402
from factory import lessons  # noqa: E402
from factory import pack  # noqa: E402
from factory.core import decisions as board  # noqa: E402
from factory.core import drafts  # noqa: E402
from factory.core import localonly, webkey  # noqa: E402
from factory.core import refine as refinement  # noqa: E402
from factory.core import download  # noqa: E402
from factory.core import held  # noqa: E402
from factory.core import job_removal  # noqa: E402
from factory.core import refresh as repo_refresh  # noqa: E402
from factory.core import page  # noqa: E402
from factory.core import tasks as task_cache  # noqa: E402
from factory.core import state as jobstate  # noqa: E402
from factory.core import sync as repo_sync  # noqa: E402
from factory.errors import FactoryError  # noqa: E402
from factory import useragents  # noqa: E402
from factory import newmr  # noqa: E402
from factory import tracker  # noqa: E402

ENGINE_DIR = _ENGINE  # where the code is; FACTORY_DIR (next) is where this project's data is
FACTORY_DIR = Path(os.environ.get("FACTORY_DIR", Path(__file__).resolve().parent.parent))
JOBS_DIR = Path(os.environ.get("JOBS_DIR", str(FACTORY_DIR / "jobs")))
RESEARCH_DIR = Path(os.environ.get("RESEARCH_DIR", str(FACTORY_DIR / "research")))
PORT = int(os.environ.get("FACTORY_PORT", 8765))
CHECK_INTERVAL = int(os.environ.get("DASHBOARD_CHECK_INTERVAL", 3600))
CHECK_TIMEOUT = int(os.environ.get("DASHBOARD_CHECK_TIMEOUT", 600))
# cached Jira todo tickets. The query runs only on refresh
# (button / background cycle); /api/jobs serves the cached file.
# The file holds the waiting tasks of whatever tracker the project uses; its first name was
# ".jira-todos.json" (still read when the new one is missing; JIRA_TODOS_CACHE still names a file).
TODOS_CACHE = Path(os.environ.get("TODOS_CACHE") or os.environ.get("JIRA_TODOS_CACHE")
                   or str(JOBS_DIR / ".todos.json"))
_OLD_TODOS_CACHE = JOBS_DIR / ".jira-todos.json"
# the Backlog (open tasks that are not waiting), read from the tracker on refresh like the waiting tasks
BACKLOG_CACHE = Path(os.environ.get("BACKLOG_CACHE") or str(JOBS_DIR / ".backlog.json"))
def task_settings():
    try:
        return config.load()
    except SystemExit:
        return {}

# Kanban columns: key -> (title, phases that belong there).
# One column per stage of the work. To do means "nobody has started this": a claimed job, a start that was
# refused or waits for the owner, and a task that waits for answers (needs-refinement). Once the spec agent
# starts, the runner records `started` and a job in `fetch` with it counts as In progress (the board's
# columnOf); scoping and spec are In progress too. A failing CI shows on the card of whatever column the job
# is in: both are pills, not columns.
COLUMNS = [
    ("todo", "To do", ["fetch", "needs-refinement"]),
    # needs-human lives here — the "Needs me" column is gone.
    ("progress", "In progress",
     ["scoping", "spec", "build", "gate", "changes-requested", "needs-human"]),
    ("review", "Review", ["review"]),
    ("pending", "Pending", ["submitted", "ci-checking"]),
    ("done", "Done", ["done"]),
]
# Drop targets map to a canonical phase (dragging changes state). To do is "back to not started".
DROP_PHASE = {"todo": "fetch", "progress": "build", "review": "review",
              "pending": "submitted", "done": "done"}


def _tail_jsonl(path, n):
    """Last n JSONL records from path, oldest first; [] if missing/broken."""
    if not path.is_file():
        return []
    try:
        lines = path.read_text().splitlines()[-n:]
    except OSError:
        return []
    out = []
    for line in lines:
        try:
            out.append(json.loads(line))
        except json.JSONDecodeError:
            continue
    return out


def load_messages():
    """Global agent→page feed (bin/dash.sh message), newest last."""
    return _tail_jsonl(JOBS_DIR / ".messages.jsonl", 50)


def load_decisions():
    """Pending + decided approval requests (bin/dash.sh request/decide)."""
    decisions = _tail_jsonl(JOBS_DIR / ".decisions.json", 200)
    for d in decisions:          # the spec reviewer is reading it: nothing for the owner to decide yet
        if board.is_reviewing(d):
            d["status"] = "reviewing"
    cache = {}
    for d in decisions:  # attach what the step is about, for the card
        key = (d.get("action") or "")[len("runner:"):] if (d.get("action") or "").startswith("runner:") else ""
        ticket = d.get("ticket") or ""
        if not key or "/" in ticket or ".." in ticket:
            continue
        if ticket not in cache:
            try:
                cache[ticket] = json.loads((JOBS_DIR / ticket / "actions.json").read_text())
            except (OSError, ValueError):
                cache[ticket] = {}
        a = cache[ticket].get(key)
        if a:
            d["about"] = {k: a[k] for k in ("kind", "value", "instructions", "message", "info") if k in a}
    return decisions


def load_todo_tickets(job_tickets):
    """Tasks waiting to be picked up, from the cache file
    written on refresh. Never queries the tracker; drops tickets that already have
    a factory job (the job card wins)."""
    try:
        source = TODOS_CACHE if TODOS_CACHE.exists() or not _OLD_TODOS_CACHE.exists() else _OLD_TODOS_CACHE
        todos = json.loads(source.read_text())
    except (OSError, json.JSONDecodeError):
        return []
    if not isinstance(todos, list):
        return []
    seen = set()
    out = []
    for t in todos:
        if not (isinstance(t, dict) and t.get("ticket")):
            continue
        if t["ticket"] in job_tickets or t["ticket"] in seen:
            continue
        seen.add(t["ticket"])
        out.append(t)
    return out



def held_title(records):
    """The owner's board shows the title of an outside task (the cache holds a placeholder: no agent reads
    this file). It comes from what was held under the task's own ticket."""
    out = []
    for t in records:
        if t.get("outside") and t.get("summary") == "(held: outside author)":
            try:
                found = [i for i in held.items(t["ticket"]) if i.get("kind") == "title+description"]
            except FactoryError:
                found = []
            if found:
                t = dict(t, title=str(found[0].get("text") or "").split("\n\n", 1)[0])
        out.append(t)
    return out


def load_backlog(taken):
    """The Backlog from the cache file written on refresh; never asks the tracker. Leaves out the tasks in
    `taken` (waiting, or with a job), which may have changed since the file was written."""
    try:
        found = json.loads(BACKLOG_CACHE.read_text())
    except (OSError, json.JSONDecodeError):
        return []
    if not isinstance(found, list):
        return []
    return [t for t in found if isinstance(t, dict) and t.get("ticket") and t["ticket"] not in taken]


def rca_builds(rca_dir):
    """Build folders: rca/<tenant>/<build>/, or rca/<build>/ (older)."""
    if not rca_dir.is_dir():
        return []
    out = []
    for child in sorted(rca_dir.iterdir()):
        if not child.is_dir():
            continue
        inside = sorted(child.iterdir())
        # a folder holding only folders is a tenant; one with files is a build
        out += inside if inside and all(d.is_dir() for d in inside) else [child]
    return out


def newest_rca_report(ticket):
    """path of the most recently modified rca.md for a job,
    or None."""
    rca_dir = JOBS_DIR / ticket / "rca"
    if not rca_dir.is_dir():
        return None
    def _mtime(p):
        try:
            return p.stat().st_mtime
        except OSError:  # deleted between listing and sorting
            return -1
    reports = sorted((b / "rca.md" for b in rca_builds(rca_dir) if (b / "rca.md").is_file()),
                     key=_mtime, reverse=True)
    return reports[0] if reports else None


def build_rcas():
    """RCAs of builds run without a ticket (jobs/.project/rca/), newest first."""
    rca_dir = JOBS_DIR / ".project" / "rca"
    out = []
    for b in rca_builds(rca_dir):
        report = b / "rca.md"
        try:
            mtime = (report if report.is_file() else b).stat().st_mtime
        except OSError:
            continue
        size = sum(f.stat().st_size for f in b.rglob("*")
                   if f.is_file() and not f.is_symlink() and f != report)
        out.append({"id": str(b.relative_to(rca_dir)), "has_report": report.is_file(),
                    "mtime": mtime, "logs_bytes": size})
    return sorted(out, key=lambda x: x["mtime"], reverse=True)


def build_rca_status():
    """What the ticketless RCA is doing now: running, its notes, what the
    agent said so far, and the last output when it stopped."""
    job = JOBS_DIR / ".project"
    running = runner_active(job)
    status = {"running": running, "events": [], "live": [], "log": ""}
    status["events"] = _tail_jsonl(job / "events.jsonl", 6)
    if running:
        status["live"] = live_activity(job)[-12:]
    else:
        log = job / "runs" / "dashboard.log"
        try:
            status["log"] = "\n".join(log.read_text(errors="replace").splitlines()[-4:])
            status["log_ts"] = log.stat().st_mtime
        except OSError:
            pass
    return status


def runner_active(job_dir):
    """True while a headless run holds the job's lock."""
    path = job_dir / ".runner-lock"
    if not path.is_file():
        return False
    with open(path) as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_SH | fcntl.LOCK_NB)
        except OSError:
            return True
        fcntl.flock(lock, fcntl.LOCK_UN)
    return False


def _stamp(name):
    """20261207T102626Z -> 2026-12-07T10:26:26Z (other names unchanged)."""
    m = re.match(r"(\d{4})(\d\d)(\d\d)T(\d\d)(\d\d)(\d\d)Z$", name)
    return "{}-{}-{}T{}:{}:{}Z".format(*m.groups()) if m else name


def live_activity(job):
    """What the agent of the newest run has said and done so far."""
    runs = sorted((job / "runs").glob("*.jsonl"))
    if not runs:
        return []
    lines = runs[-1].read_text(errors="replace").splitlines()
    short = []
    for item in agents.activity(lines)[-40:]:
        short.append(item.replace(str(job) + "/", "")[:600])
    return short


def project_default(allowed, configured):
    """The default picked on the dashboard wins over config.yaml's."""
    try:
        chosen = json.loads((JOBS_DIR / ".settings.json").read_text()).get("default_profile")
    except (OSError, ValueError):
        chosen = None
    return chosen if chosen in allowed else configured


def project_profiles():
    section = task_settings().get("profiles") or {}
    allowed = section.get("allowed") or ([section["default"]] if section.get("default") else [])
    return {"allowed": allowed, "default": project_default(allowed, section.get("default"))}


def ensure_project_chat():
    folder = JOBS_DIR / ".project"
    if not (folder / "state.json").is_file():
        folder.mkdir(parents=True, exist_ok=True)
        (folder / "state.json").write_text(json.dumps(
            {"ticket": ".project", "phase": "fetch", "repos": [], "history": []}))


def profile_choices(ticket):
    """The profiles this project allows, and the one this job uses."""
    section = task_settings().get("profiles") or {}
    allowed = section.get("allowed") or ([section["default"]] if section.get("default") else [])
    default = project_default(allowed, section.get("default"))
    try:
        chosen = json.loads((JOBS_DIR / ticket / "runner.json").read_text()).get("profile")
    except (OSError, ValueError):
        chosen = None
    return {"allowed": allowed, "default": default,
            "chosen": chosen if chosen in allowed else default}


def clear_chat(ticket):
    """Start a new conversation: the transcript is kept in a file, and no
    agent session is resumed, so old context is no longer sent (or paid)."""
    job = JOBS_DIR / ticket
    chat = job / "chat.jsonl"
    if chat.is_file():
        chat.rename(job / f"chat-{datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%S%fZ')}.jsonl")
    path = job / "runner.json"
    try:
        memory = json.loads(path.read_text())
    except (OSError, ValueError):
        return
    memory["sessions"] = {k: v for k, v in (memory.get("sessions") or {}).items()
                          if not k.startswith("chat:")}
    memory.pop("chat_answered", None)
    memory.pop("chat_context", None)
    path.write_text(json.dumps(memory, indent=2) + "\n")


def chat_context(job):
    try:
        return json.loads((job / "runner.json").read_text()).get("chat_context") or 0
    except (OSError, ValueError):
        return 0


def decision_history(ticket):
    """Every approval request of one job, newest first, each with what it
    did: the step's own details and, for fixes and pushes, the fix report
    (its diff) or the declined patch."""
    job = JOBS_DIR / ticket
    items = [d for d in load_decisions() if d.get("ticket") == ticket]
    reports = []
    for f in sorted((job / "fixes").glob("*.md")):
        try:
            reports.append((_stamp(f.stem), f.read_text()))
        except OSError:
            pass
    for d in items:
        parts = (d.get("action") or "").split(":")
        kind, repo = (parts[1], parts[2]) if len(parts) > 2 and parts[0] == "runner" else ("", "")
        if kind == "push" and len(parts) > 3:
            sha = parts[3][:10]
            d["report"] = next((t for _, t in reversed(reports) if sha in t), None)
            for pf in (job / "fixes").glob(f"declined-{repo}-{parts[3][:8]}*.patch"):
                try:
                    d["patch"] = pf.read_text()
                except OSError:
                    pass
        elif kind == "fix" and d.get("status") == "approved":
            at = d.get("decided_at") or ""
            d["report"] = next((t for ts, t in reports if ts >= at and repo in t[:300]), None)
    items.sort(key=lambda d: d.get("id") or 0, reverse=True)
    return items


def lessons_state():
    """What the Lessons view shows: proposals, the pack they would go to, and
    whether the curator has something new to read."""
    cfg = task_settings()
    incidents.ensure_backfilled(JOBS_DIR)
    s = pack.settings(cfg)
    found = pack.active(cfg) if s else None
    lock = JOBS_DIR / ".project" / ".runner-lock"
    busy = False
    if lock.is_file():
        with open(lock) as f:
            try:
                fcntl.flock(f, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except OSError:
                busy = True
    ledger = incidents.read(JOBS_DIR)
    items = sorted(lessons.load(), key=lambda p: int(p["id"][1:]), reverse=True)
    live = {p["id"]: p for p in lessons.active(ledger)}
    return {"pack": {"configured": bool(s), "usable": bool(found),
                     "writable": bool(s and s.get("path") and found),
                     "root": str(found[0]) if found else "", "commit": (s or {}).get("commit", "ask"),
                     "uncommitted": lessons.uncommitted(cfg) if found else False},
            "proposals": [live.get(p["id"], p) for p in items],
            "incident_list": ledger[-300:][::-1], "ttl_days": lessons.ttl_days(cfg),
            "pending": sum(1 for p in items if p["status"] == "pending"),
            "new_incidents": len(curator.new_incidents()), "incidents": len(ledger),
            "curator": curator.mode(cfg), "analyzing": busy, "last_run": curator.state().get("last_run")}


def agents_state():
    """What the Agents view shows: every agent, whether it fires on its own,
    and the latest runs of the pack's agents across jobs."""
    cfg = task_settings()
    defs, problems = agentdefs.load(cfg)
    on = useragents.enabled(cfg)
    rows = [{"name": n, "source": d["source"], "replaced": bool(d.get("replaced_by")), "description": d["description"],
             "hook": d["trigger"]["hook"], "permissions": d["permissions"], "output": d["output"],
             "inputs": d["inputs"], "enabled": n in on,
             "runs": d["trigger"]["hook"] in ("engine",) + useragents.HOOKS_RUN,
             "runnable": d["source"] == "pack" and d["permissions"] == "read_only" and d["output"] != "diff"}
            for n, d in sorted(defs.items())]
    recent = []
    for jd in JOBS_DIR.glob("*/agent-runs.json"):
        for ident, r in useragents.runs(jd.parent).items():
            recent.append(dict(r, ticket=jd.parent.name, id=ident))
    recent.sort(key=lambda r: r.get("started") or r.get("queued") or "", reverse=True)
    return {"agents": rows, "problems": problems, "pack": bool(pack.active(cfg)), "recent": recent[:30],
            "tickets": sorted(p.parent.name for p in JOBS_DIR.glob("*/state.json") if not p.parent.name.startswith("."))}


def job_output(ticket):
    """Everything an agent produced for one job, newest first (Markdown)."""
    job = JOBS_DIR / ticket
    entries = []
    for f in (job / "triage").glob("*.md"):
        entries.append({"ts": _stamp(f.stem), "title": "triage", "text": f.read_text()})
    reports = [e["text"] for e in entries]
    for f in (job / "reviews").glob("review-*.md"):
        entries.append({"ts": datetime.fromtimestamp(f.stat().st_mtime, timezone.utc).strftime(
            "%Y-%m-%dT%H:%M:%SZ"), "title": f.stem, "text": f.read_text()})
    notes = FACTORY_DIR / "research" / ticket / "research.md"
    if notes.is_file():
        entries.append({"ts": datetime.fromtimestamp(notes.stat().st_mtime, timezone.utc).strftime(
            "%Y-%m-%dT%H:%M:%SZ"), "title": "research", "text": notes.read_text()})
    for f in (job / "fixes").glob("*.md"):
        entries.append({"ts": _stamp(f.stem), "title": "fix", "text": f.read_text()})
    for f in (job / "agents").glob("*/*.md"):
        entries.append({"ts": _stamp(f.stem), "title": f"agent: {f.parent.name}", "text": f.read_text()})
    for m in _tail_jsonl(JOBS_DIR / ".messages.jsonl", 500):
        text = m.get("text") or ""
        if m.get("job") != ticket or any(r.startswith(text) for r in reports):
            continue
        entries.append({"ts": m.get("ts") or "", "title": "message", "text": text})
    entries.sort(key=lambda e: e["ts"], reverse=True)
    running = runner_active(job)
    return {"ticket": ticket, "running": running, "entries": entries,
            "profiles": profile_choices(ticket), "stopped": actions.stopped(job),
            "context": chat_context(job),
            "chat": _tail_jsonl(job / "chat.jsonl", 100),
            "live": live_activity(job) if running else [],
            "activity": _tail_jsonl(job / "events.jsonl", 30)[::-1]}


def load_jobs():
    jobs = []
    if not JOBS_DIR.exists():
        return jobs
    for d in sorted(JOBS_DIR.iterdir()):
        sf = d / "state.json"
        if d.name.startswith(".") or not sf.is_file():
            continue
        try:
            state = json.loads(sf.read_text())
        except json.JSONDecodeError as e:
            jobs.append({"ticket": d.name, "broken": str(e), "state": {"phase": "needs-human", "repos": []}})
            continue
        job = {"ticket": d.name, "state": state}
        job["research_available"] = (RESEARCH_DIR / d.name / "research.md").is_file()
        # RCA state — build dirs under jobs/<T>/rca/, with a
        # flag for the written report (rca.md).
        rca_dir = d / "rca"
        job["rca"] = []
        for b in rca_builds(rca_dir):
            job["rca"].append({"build_id": b.name,
                               "has_report": (b / "rca.md").is_file()})
        summary = state.get("summary")
        if not summary:
            ticket_md = d / "ticket.md"
            if ticket_md.is_file():
                # first heading: "# PROJ-1874 — Some title"
                head = ticket_md.read_text().splitlines()[0]
                summary = head.lstrip("# ").split("—", 1)[-1].strip() or None
        job["summary"] = summary
        if "assigned_to_me" in state:     # recorded when the runner fetched the task
            job["assigned"], job["assignee"] = bool(state["assigned_to_me"]), state.get("assignee") or ""
        findings = d / "findings.md"
        job["findings"] = bool(findings.is_file())
        # the spec is viewable/approvable from the modal.
        job["has_spec"] = (d / "spec.md").is_file()
        reviews = sorted((d / "reviews").glob("review-*.md")) if (d / "reviews").is_dir() else []
        job["reviews"] = [r.name for r in reviews]
        questions = d / "questions.json"
        if questions.is_file():
            try:
                job["questions"] = json.loads(questions.read_text())
            except json.JSONDecodeError:
                job["questions"] = []
        job["events"] = _tail_jsonl(d / "events.jsonl", 20)
        job["running"] = runner_active(d)
        job["actions"] = actions.summary(d)
        job["reports"] = len(list((d / "triage").glob("*.md")))
        jobs.append(job)
    return jobs


# --- status refresh: run bin/check.sh without AI involvement ---

check_lock = threading.Lock()
LAST_REFRESH = {"running": False, "at": None, "checked": 0, "waiting": None, "errors": []}  # shown on the page
update_lock = threading.Lock()


def refreshable_tickets(jobs=None):
    """Tickets worth re-checking: not finished, and with a recorded MR/PR."""
    out = []
    for j in (jobs if jobs is not None else load_jobs()):
        s = j.get("state") or {}
        if s.get("phase") in ("done", "merged"):
            continue
        if any((r.get("mr") or {}).get("number") for r in s.get("repos", [])):
            out.append(j["ticket"])
    return out


def headless_work(ticket):
    """True for a job the runner started."""
    try:
        memory = json.loads((JOBS_DIR / ticket / "runner.json").read_text())
    except (OSError, ValueError):
        return False
    return bool(memory.get("pipeline"))


def start_runner(ticket, command="check", before=None, extra=()):
    """Start one stage of work for a job in the background (`factory <stage>`).
    Returns an error string when it cannot start; progress and failures land on
    the card."""
    run = str(ENGINE_DIR / "bin/factory")
    verb = {"execute": "apply"}.get(command, command)
    # a build analysed by its link has no ticket of its own
    target = [] if any(str(x).startswith("--url") for x in extra) else [ticket]
    try:
        pre = subprocess.run([run, "preflight", ticket],
                             capture_output=True, text=True, timeout=30)
        if pre.returncode != 0:
            return (pre.stderr or pre.stdout).strip() or "runner cannot start"
        if before:
            before()
        runs = JOBS_DIR / ticket / "runs"
        runs.mkdir(exist_ok=True)
        with open(runs / "dashboard.log", "a") as log:
            subprocess.Popen([run, verb, *target, *extra], stdin=subprocess.DEVNULL,
                             stdout=log, stderr=log, start_new_session=True)
    except Exception as e:
        return str(e)
    return None


def run_checks(by="timer"):
    """Run bin/check.sh for each in-scope job; per-job failures are logged,
    never fatal. Returns what happened, for the page to show:
    {"checked": N, "waiting": M, "errors": [...]}. What it did is also kept in LAST_REFRESH,
    so the page can say "refreshing" and show the result of a refresh it did not ask for
    (`by` says who asked: the timer, which includes the first refresh after the board starts, or the button)."""
    LAST_REFRESH["running"] = True
    result = {"checked": 0, "waiting": None, "errors": ["the refresh stopped unexpectedly"]}
    try:
        result = _run_checks()
        return result
    finally:
        LAST_REFRESH.update(result, running=False, by=by, at=datetime.now(timezone.utc).isoformat())


def _run_checks():
    errors, checked = [], 0
    for ticket in refreshable_tickets():
        try:
            repo_refresh.run(ticket, lambda s: None, lambda s: None)
            checked += 1
        except FactoryError as e:
            print(f"check failed for {ticket}: {e}", file=sys.stderr)
            errors.append(f"{ticket}: {e}")
        except Exception as e:  # a forge that does not answer, ...
            print(f"check error for {ticket}: {e}", file=sys.stderr)
            errors.append(f"{ticket}: {e}")
    # refresh the todo cache on the same cycle (button or
    # background). Failure is logged, never fatal — the stale cache stays.
    waiting = None
    try:
        found = _keep_just_opened("todos", task_cache.todos())
        task_cache.save(found, TODOS_CACHE)
        waiting = len(found)
    except FactoryError as e:
        print(f"waiting-tasks refresh failed: {e}", file=sys.stderr)
        errors.append(f"waiting tasks: {e}")
    except Exception as e:
        print(f"waiting-tasks refresh failed: {e}", file=sys.stderr)
        errors.append(f"waiting tasks: {e}")
    else:
        _refresh_backlog({t["ticket"] for t in found} | {j["ticket"] for j in load_jobs()}, errors)
    return {"checked": checked, "waiting": waiting, "errors": errors}


def _refresh_backlog(taken, errors):
    """Read the Backlog when the project has one (the old file stays when the tracker does not answer)."""
    if not tracker.backlog_enabled(task_settings()):
        BACKLOG_CACHE.unlink(missing_ok=True)
        return
    try:
        task_cache.save(_keep_just_opened("backlog", task_cache.backlog(taken), taken), BACKLOG_CACHE)
    except Exception as e:                      # FactoryError, or a tracker that answers nonsense
        print(f"backlog refresh failed: {e}", file=sys.stderr)
        errors.append(f"backlog: {e}")


def todo_rule(cfg=None):
    """Which tasks the To do column lists, in words (shown when it is empty)."""
    cfg = cfg if cfg is not None else task_settings()
    try:
        found = tracker.backend(cfg)
    except tracker.TrackerError:
        return ""
    if found.name == "local":
        return f"no task files waiting in {(cfg.get('tracker') or {}).get('dir') or 'tasks'}/"
    repo = (cfg.get("tracker") or {}).get("repo")
    return found.todo_rule_text(cfg, f" in {repo}" if repo else "")


def _read_json(path, default):
    try:
        return json.loads(path.read_text())
    except (OSError, ValueError):
        return default


def _write_json(path, data):
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(data, indent=2) + "\n")
    tmp.replace(path)


def forget_held_ref(ticket, repo, kind, ident):
    """The owner let one item through: drop its reference from the job's state.json (the job's own list
    and each repo's), so the card's held count no longer includes it. References carry no text."""
    path = JOBS_DIR / ticket / "state.json"
    state = _read_json(path, None)
    if not isinstance(state, dict):
        return
    want = (str(repo), str(kind), str(ident))

    def keep(refs):
        return [r for r in refs if not (isinstance(r, dict)
                                        and (str(r.get("repo")), str(r.get("kind")), str(r.get("id"))) == want)]

    changed = False
    holders = [state] + [r for r in state.get("repos") or []
                         if isinstance(r, dict) and str(r.get("name") or r.get("repo")) == str(repo)]
    for holder in holders:
        refs = holder.get("held")
        if isinstance(refs, list):
            left = keep(refs)
            if len(left) != len(refs):
                holder["held"] = left
                changed = True
    if changed:
        _write_json(path, state)


_FIELDS = {"at": 0, "value": None}
STALLED_AFTER = 20      # seconds without a run before a draft's agent counts as not started


def issue_fields():
    """What a new task of the project's tracker can carry (cached: Jira asks the server)."""
    if _FIELDS["value"] is None or time.time() - _FIELDS["at"] > 600:
        try:
            _FIELDS["value"] = tracker.new_issue_fields(task_settings())
        except (tracker.TrackerError, subprocess.SubprocessError, OSError) as e:
            return {"tracker": tracker.kind(task_settings()), "labels": False, "points": False, "types": [],
                    "assign": False, "error": str(e)[:300]}
        _FIELDS["at"] = time.time()
    return _FIELDS["value"]


def draft_view(draft_id):
    """A draft as the new-issue window shows it."""
    draft = drafts.load(draft_id)
    job = JOBS_DIR / draft_id
    running = runner_active(job)
    waiting = drafts.waiting_for_agent(draft)
    # the agent is started right after the owner's turn: only call it stalled once it has had time to start
    since = (draft.get("turns") or [{}])[-1].get("ts") or ""
    try:
        quiet = (datetime.now(timezone.utc) - datetime.strptime(since, "%Y-%m-%dT%H:%M:%SZ").replace(
            tzinfo=timezone.utc)).total_seconds()
    except ValueError:
        quiet = 0
    return {k: v for k, v in draft.items() if k != "session"} | {
        "running": running, "activity": live_activity(job) if running else [], "waiting": waiting,
        "stalled": waiting and not running and not draft.get("error") and quiet > STALLED_AFTER}


def _refresh_soon():
    """Read the waiting tasks again in the background, so a task just opened shows in To do."""
    def run():
        if check_lock.acquire(blocking=False):
            try:
                run_checks(by="timer")
            finally:
                check_lock.release()
    threading.Thread(target=run, daemon=True).start()


def open_issue(draft_id, payload):
    """Open the task in the tracker from the owner's final draft; the interview becomes its research notes."""
    draft = drafts.load(draft_id)
    if draft.get("created_issue"):
        raise drafts.DraftError("this issue is already opened")
    if runner_active(JOBS_DIR / draft_id) or drafts.waiting_for_agent(draft):
        raise drafts.DraftError("the agent is still working on this draft")
    issue = payload.get("issue")
    if not isinstance(issue, dict):
        raise drafts.DraftError("missing issue")
    cfg = task_settings()
    made = tracker.create_issue(cfg, dict(issue, assign=payload.get("assign") is True))
    draft["created_issue"] = {"ticket": made["ticket"], "url": made.get("url", ""), "at": drafts.now(),
                              "title": " ".join(str(issue.get("title")).split())}
    drafts.save(draft)
    warnings = list(made.get("warnings") or [])
    if tracker.valid_id(cfg, made["ticket"]):
        try:
            notes = RESEARCH_DIR / made["ticket"] / "interview.md"   # not research.md: the research agent rewrites that
            notes.parent.mkdir(parents=True, exist_ok=True)
            if not notes.exists():
                notes.write_text(drafts.research_notes(draft))
        except OSError as e:
            warnings.append(f"the interview was not kept as research notes: {e}")
    _list_at_once(cfg, made["ticket"], draft["created_issue"]["title"],
                  mine=payload.get("assign") is True and not any("not assigned" in w for w in warnings))
    _refresh_soon()
    return dict(draft["created_issue"], warnings=warnings)


# Tasks the board opened lately: {ticket: (list, record, when)}. A tracker's filtered lists can take a while to
# show a new issue (GitHub's "assigned to me" list did not, the minute it was opened), so a refresh keeps them
# in their list until the tracker returns them or JUST_OPENED_FOR seconds pass.
JUST_OPENED = {}
JUST_OPENED_FOR = 600


def _keep_just_opened(where, found, taken=()):
    """`found` as the tracker gave it, plus the tasks opened here lately that it does not list yet."""
    now, listed = time.time(), {t.get("ticket") for t in found if isinstance(t, dict)}
    kept = []
    for ticket, (list_, record, at) in list(JUST_OPENED.items()):
        if ticket in listed or now - at > JUST_OPENED_FOR:
            if list_ == where:
                JUST_OPENED.pop(ticket, None)          # the tracker has it now, or it is too old to keep guessing
            continue
        if list_ == where and ticket not in taken:
            kept.append(record)
    return kept + list(found)


def _list_at_once(cfg, ticket, title, mine):
    """Put a task just opened on the board now: in To do when it is the owner's (assigned, or a local task),
    else in the Backlog when the project has one. The next refresh reads the tracker as usual."""
    kind = tracker.kind(cfg)
    mine = mine or kind == "local"
    section = cfg.get("tracker") or {}
    record = {"ticket": ticket, "summary": title, "project": section.get("repo") or section.get("project") or kind,
              "status": "open", "matched": "assigned" if mine else "backlog", "assignee": "", "mine": mine}
    if mine:
        path, where = TODOS_CACHE, "todos"
    elif tracker.backlog_enabled(cfg):
        path, where = BACKLOG_CACHE, "backlog"
    else:
        return
    JUST_OPENED[ticket] = (where, record, time.time())
    listed = _read_json(path, [])
    listed = listed if isinstance(listed, list) else []
    if not any(isinstance(t, dict) and t.get("ticket") == ticket for t in listed):
        task_cache.save([record] + listed, path)


def create_job(ticket):
    """Make a job for a task; an existing one is fine."""
    try:
        jobstate.create(ticket)
    except FactoryError:
        pass


def _carry_on_after_assign(applying, ticket):
    """Approving "assign the task to you" only assigns it; the job that was waiting for it goes on from there."""
    applying.wait()
    job = JOBS_DIR / ticket
    state = _read_json(job / "state.json", {})
    if state.get("phase") == "fetch" and actions.status_of(job, "assign:me") == "done":
        error = start_runner(ticket, "start")
        if error:
            print(f"after the assignment: {ticket}: {error}", file=sys.stderr)


def follow(ticket, name, wanted):
    """Drop a merge request from a job, or take a dropped one back. Local
    record only: nothing changes on the forge. Returns an error."""
    job = JOBS_DIR / ticket
    if wanted:
        return newmr.follow_again(job, name, _write_json)
    if not newmr.stop_following(job, name, _write_json, by_owner=True):
        return "no such merge request on this job"
    for card in actions.withdraw(job, name):  # its approval card is moot now
        try:
            board.decide(int(card), "declined")
        except FactoryError:
            pass
    return None


def scheduler_settings():
    try:
        cfg = config.load()
    except SystemExit:
        return {"enabled": False}
    section = cfg.get("scheduler") or {}
    return {"enabled": section.get("enabled") is True,
            "interval": max(60, int(float(section.get("interval_minutes", 15)) * 60)),
            "max_parallel": int(section.get("max_parallel", 2)),
            "new_task": (cfg.get("policy") or {}).get("new_task", "show")}


def failing_repeatedly(ticket):
    """Three failed runs in a row: leave the job to the owner."""
    try:
        memory = json.loads((JOBS_DIR / ticket / "runner.json").read_text())
    except (OSError, ValueError):
        return False
    return memory.get("failures", 0) >= 3


def last_checked(ticket):
    """When the runner last checked this job ("" = never)."""
    try:
        memory = json.loads((JOBS_DIR / ticket / "runner.json").read_text())
    except (OSError, ValueError):
        return ""
    return memory.get("checked_at") or ""


def scheduled_tick(settings):
    """Check jobs with open MRs, and start new tasks when the policy says so.
    The runner only uses AI when something changed."""
    slots = settings["max_parallel"] - sum(1 for j in load_jobs() if j.get("running"))
    started = []
    # longest unchecked first, so max_parallel never starves a job
    for ticket in sorted(refreshable_tickets(), key=last_checked):
        if len(started) >= slots:
            return started
        if runner_active(JOBS_DIR / ticket) or failing_repeatedly(ticket):
            continue
        error = start_runner(ticket)
        if error:
            print(f"scheduler: {ticket}: {error}", file=sys.stderr)
            return started
        started.append(ticket)
    if settings["new_task"] == "start" and len(started) < slots:
        existing = {j["ticket"] for j in load_jobs()}
        for todo in load_todo_tickets(existing):
            ticket = todo.get("ticket", "")
            # only your own tasks, one per tick
            if todo.get("matched") != "assigned" or not tracker.valid_id(task_settings(), ticket):
                continue
            if todo.get("outside") and todo.get("reason") != "let through":
                continue         # text from outside the owner's circle: only the owner starts it, on the board
            create_job(ticket)
            if not start_runner(ticket, "start"):
                started.append(ticket)
            break
    return started


def _refresh_timer():
    last = None                  # None: the board has not refreshed yet, so it does at once
    while True:
        if last is not None:
            time.sleep(5)
        settings = scheduler_settings()  # re-read, so edits apply without a restart
        interval = settings["interval"] if settings["enabled"] else CHECK_INTERVAL
        if last is not None and time.monotonic() - last < interval:
            continue
        last = time.monotonic()
        with check_lock:
            try:
                run_checks()
                if settings["enabled"]:
                    scheduled_tick(settings)
            except Exception as e:  # never let the timer thread die
                print(f"refresh cycle failed: {e}", file=sys.stderr)


PAGE_DIR = Path(__file__).resolve().parent / "board"
STATIC = {"/ui/": page.UI_DIR, "/board/": PAGE_DIR}   # what the page loads: shared parts and its own files


class Handler(BaseHTTPRequestHandler):
    def log_message(self, fmt, *args):
        pass

    def _send(self, code, body, kind):
        self.send_response(code)
        self.send_header("Content-Type", kind)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def _json(self, code, obj):
        body = json.dumps(obj).encode()
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def _local_request(self, post):
        return localonly.local_request(self.headers, post)

    def do_GET(self):
        if not self._local_request(False):
            return self._json(403, "this board only answers requests from this machine")
        if self.path == "/" or self.path.startswith("/index"):
            columns = json.dumps([[k, t, p] for k, t, p in COLUMNS])
            html = page.index(PAGE_DIR).replace("__BOOT__", columns.replace("</", "<\\/"))
            html = html.replace("__NCOLS__", str(len(COLUMNS)))   # grid tracks must equal the column count
            self._send(200, html.encode(), "text/html; charset=utf-8")
        elif (found := page.static(STATIC, self.path)):
            self._send(200, found[1], found[0])
        elif self.path == "/api/jobs":
            jobs = load_jobs()
            self._json(200, {"jobs": jobs, "messages": load_messages(),
                             "decisions": load_decisions(),
                             "lessons_pending": lessons.pending_count(),
                             "todo_tickets": held_title(load_todo_tickets(
                                 {j["ticket"] for j in jobs})),
                             "task_url": tracker.url_template(task_settings()),
                             "todo_rule": todo_rule(),
                             "backlog_enabled": tracker.backlog_enabled(task_settings()),
                             "backlog_tickets": held_title(load_backlog(
                                 {j["ticket"] for j in jobs} | {t["ticket"] for t in load_todo_tickets({})})),
                             "refresh": dict(LAST_REFRESH),
                             "profiles": project_profiles(),
                             "now": datetime.now(timezone.utc).isoformat()})
        elif self.path.split("?", 1)[0] == "/api/build-rcas":
            reports = build_rcas()
            wanted = parse_qs(urlparse(self.path).query).get("id", [""])[0]
            if not wanted:
                return self._json(200, {"builds": reports, "status": build_rca_status()})
            if wanted not in {r["id"] for r in reports if r["has_report"]}:
                return self._json(404, "no such report")
            try:
                self._json(200, {"id": wanted, "report":
                                 (JOBS_DIR / ".project" / "rca" / wanted / "rca.md").read_text()})
            except OSError as e:
                return self._json(500, f"could not read report: {e}")
        elif self.path.split("?", 1)[0].startswith("/api/rca/"):
            # serve the job's newest RCA report (plain text).
            ticket = self.path.split("?", 1)[0].rsplit("/", 1)[-1]
            report = newest_rca_report(ticket)
            if report is None:
                return self._json(404, "no rca report for this job")
            try:
                self._json(200, {"ticket": ticket, "report": report.read_text()})
            except OSError as e:
                return self._json(500, f"could not read report: {e}")
        elif self.path.split("?", 1)[0].startswith("/api/held/"):
            # What was held back from the agents, in full and raw, for the owner only (this board answers
            # this machine only). Plain text: the page shows it in a <pre>, never as Markdown.
            ticket = self.path.split("?", 1)[0].rsplit("/", 1)[-1]
            try:
                found = [dict(i, allowed=held.allowed(ticket, i, i.get("sha256"))) for i in held.items(ticket)]
            except FactoryError:
                return self._json(404, "no such job")
            self._json(200, {"ticket": ticket, "items": found})
        elif self.path.split("?", 1)[0].startswith("/api/job-delete/"):
            ticket = self.path.split("?", 1)[0].rsplit("/", 1)[-1]
            kind, reason = job_removal.problem(ticket)
            if kind == "bad":
                return self._json(400, reason)
            if kind == "missing":
                return self._json(404, reason)
            if kind:    # a link: refused, and never looked into
                return self._json(200, {"refusal": reason, "losses": []})
            self._json(200, {"refusal": job_removal.refusal(ticket), "losses": job_removal.losses(ticket)})
        elif self.path == "/api/agents":
            self._json(200, agents_state())
        elif self.path == "/api/lessons":
            self._json(200, lessons_state())
        elif self.path.split("?", 1)[0].startswith("/api/decisions/"):
            ticket = self.path.split("?", 1)[0].rsplit("/", 1)[-1]
            if ".." in ticket or "/" in ticket or not (JOBS_DIR / ticket / "state.json").is_file():
                return self._json(404, "no such job")
            self._json(200, decision_history(ticket))
        elif self.path.split("?", 1)[0].startswith("/api/output/"):
            ticket = self.path.split("?", 1)[0].rsplit("/", 1)[-1]
            if ticket == ".project":
                ensure_project_chat()
            if ".." in ticket or not (JOBS_DIR / ticket / "state.json").is_file():
                return self._json(404, "no such job")
            try:
                self._json(200, job_output(ticket))
            except OSError as e:
                return self._json(500, f"could not read output: {e}")
        elif self.path == "/api/issue-drafts":
            self._json(200, {"drafts": drafts.listing(), "fields": issue_fields()})
        elif self.path.startswith("/api/issue-draft/"):
            try:
                self._json(200, dict(draft_view(self.path.rsplit("/", 1)[-1]), fields=issue_fields()))
            except drafts.DraftError as e:
                self._json(404, str(e))
        elif self.path.split("?", 1)[0].startswith("/api/spec/"):
            # serve the job's spec (plain text; the client
            # renders it escaped).
            ticket = self.path.split("?", 1)[0].rsplit("/", 1)[-1]
            spec = JOBS_DIR / ticket / "spec.md"
            if not (JOBS_DIR / ticket / "state.json").is_file():
                return self._json(404, "no such job")
            if not spec.is_file():
                return self._json(404, "no spec for this job")
            try:
                self._json(200, {"ticket": ticket, "spec": spec.read_text()})
            except OSError as e:
                return self._json(500, f"could not read spec: {e}")
        else:
            self._json(404, {"error": "not found"})

    def do_POST(self):
        if not self._local_request(True):
            return self._json(403, "this board only answers requests from its own page")
        # one check for every POST route, before anything is read, written or started
        if not localonly.authorized(self.headers):
            return self._json(403, {"error": localonly.LOCKED})
        length = int(self.headers.get("Content-Length") or 0)
        try:
            payload = json.loads(self.rfile.read(length) or b"{}")
        except json.JSONDecodeError:
            return self._json(400, {"error": "invalid JSON"})
        if self.path == "/api/unlock":
            return self._json(200, {"ok": True})   # the page tests a pasted key with this; it sets nothing
        if self.path == "/api/allow":
            # The owner let one held text through: exactly the one named by (repo, kind, id), exactly the text
            # whose hash they saw. Not a hub action, and never an agent's (it needs the key).
            fields = {k: payload.get(k) for k in ("ticket", "repo", "kind", "id", "sha256")}
            if any(not isinstance(v, (str, int)) or isinstance(v, bool) or str(v).strip() == ""
                   for v in fields.values()):
                return self._json(400, "ticket, repo, kind, id and sha256 are all needed")
            ticket = str(fields["ticket"])
            if "/" in ticket or ".." in ticket:
                return self._json(400, "not a job")
            found = held.lookup(fields["repo"], fields["kind"], fields["id"], ticket)
            if len(found) != 1:
                return self._json(404 if not found else 409,
                                  "nothing is held under that reference" if not found
                                  else "more than one item matches that reference: nothing was let through")
            try:
                held.allow(ticket, fields["repo"], fields["kind"], fields["id"], fields["sha256"])
            except FactoryError as e:
                return self._json(409, str(e).strip() or "not let through")
            forget_held_ref(ticket, fields["repo"], fields["kind"], fields["id"])
            task_cache.rewrite_ticket(ticket)      # ticket.md is a snapshot: write it again before the next run
            return self._json(200, {"ok": True})
        m = re.fullmatch(r"/api/agents/([a-z][a-z0-9-]*)/run", self.path)
        if m:
            ticket = payload.get("ticket")
            row = next((a for a in agents_state()["agents"] if a["name"] == m.group(1)), None)
            if not row or not row["runnable"]:
                return self._json(400, "that agent cannot be run from here")
            if not isinstance(ticket, str) or ".." in ticket or "/" in ticket \
                    or not (JOBS_DIR / ticket / "state.json").is_file():
                return self._json(404, "no such job")
            err = start_runner(ticket, "agent", extra=["--agent", row["name"], "--hook", "manual"])
            return self._json(500 if err else 200, err or {"ok": True})
        if self.path == "/api/lessons/analyze":
            ensure_project_chat()
            incidents.ensure_backfilled(JOBS_DIR)
            curator.last_run("started", read=len(curator.new_incidents()), added=0)
            err = start_runner(".project", "curate")
            if err:
                curator.last_run("failed", read=0, added=0, error=err[:300])
            return self._json(500 if err else 200, err or {"ok": True})
        if self.path == "/api/lessons/commit":
            try:
                lessons.commit_pack(task_settings(), "lessons approved in the dashboard")
            except (ValueError, OSError, subprocess.SubprocessError) as e:
                return self._json(400, str(e))
            return self._json(200, {"ok": True})
        m = re.fullmatch(r"/api/lessons/(L\d+)/(approve|reject|issue|revoke|renew)", self.path)
        if m:
            lid, act = m.groups()
            try:
                if act == "approve":
                    rule = payload.get("rule")
                    out = lessons.approve(lid, rule if isinstance(rule, str) else None, task_settings())
                elif act == "reject":
                    out = lessons.reject(lid)
                elif act == "revoke":
                    out = lessons.revoke(lid, task_settings())
                elif act == "renew":
                    out = lessons.renew(lid, task_settings())
                else:
                    out = lessons.file_issue(lid)
            except LookupError as e:
                return self._json(404, str(e))
            except (ValueError, OSError, subprocess.SubprocessError) as e:
                return self._json(400, str(e))
            return self._json(200, out)
        if self.path.startswith("/api/profile/"):
            ticket = self.path.rsplit("/", 1)[-1]
            name = payload.get("profile")
            if ".." in ticket or not (JOBS_DIR / ticket / "state.json").is_file():
                return self._json(404, "no such job")
            if name not in profile_choices(ticket)["allowed"]:
                return self._json(400, "this project does not allow that profile")
            if runner_active(JOBS_DIR / ticket):
                return self._json(409, "a run is in progress; switch when it finishes")
            path = JOBS_DIR / ticket / "runner.json"
            try:
                memory = json.loads(path.read_text())
            except (OSError, ValueError):
                memory = {}
            memory["profile"] = name
            path.write_text(json.dumps(memory, indent=2) + "\n")
            return self._json(200, {"ok": True})
        if self.path.startswith("/api/start/"):
            ticket = self.path.rsplit("/", 1)[-1]
            if ".." in ticket or not (JOBS_DIR / ticket / "state.json").is_file():
                return self._json(404, "no such job")
            error = start_runner(ticket, "start")
            if error:
                return self._json(409, error)
            return self._json(200, {"ok": True})
        if self.path == "/api/default-profile":
            name = payload.get("profile")
            if name not in project_profiles()["allowed"]:
                return self._json(400, "this project does not allow that profile")
            JOBS_DIR.mkdir(exist_ok=True)
            (JOBS_DIR / ".settings.json").write_text(json.dumps({"default_profile": name}))
            return self._json(200, {"ok": True})
        if self.path.startswith("/api/research/") or self.path.startswith("/api/retry/"):
            ticket = self.path.rsplit("/", 1)[-1]
            command = self.path.split("/")[2]
            # research may be the first thing done with a waiting task
            if (command == "research" and tracker.valid_id(task_settings(), ticket)
                    and not (JOBS_DIR / ticket / "state.json").is_file()
                    and any(t.get("ticket") == ticket for t in load_todo_tickets({}))):
                create_job(ticket)
            if ".." in ticket or not (JOBS_DIR / ticket / "state.json").is_file():
                return self._json(404, "no such job")
            extra = [f"--key={payload.get('key')}"] if command == "retry" else []
            error = start_runner(ticket, command, extra=extra)
            if error:
                return self._json(409, error)
            return self._json(200, {"ok": True})
        if self.path.startswith("/api/dismiss/"):
            ticket = self.path.rsplit("/", 1)[-1]
            if ".." in ticket or not (JOBS_DIR / ticket / "state.json").is_file():
                return self._json(404, "no such job")
            if not actions.dismiss(JOBS_DIR / ticket, str(payload.get("key"))):
                return self._json(409, "that step is not waiting to be retried")
            return self._json(200, {"ok": True})
        if self.path.startswith("/api/job-delete/"):
            ticket = self.path.rsplit("/", 1)[-1]
            kind, reason = job_removal.problem(ticket)
            if kind:
                return self._json({"bad": 400, "missing": 404}.get(kind, 409), reason)
            try:
                job_removal.delete(ticket)
            except job_removal.Refused as e:
                return self._json(404 if str(e).startswith("no such job") else 409, str(e))
            except FactoryError as e:
                return self._json(500, str(e).strip() or "could not delete the job")
            return self._json(200, {"ok": True})   # the next /api/jobs no longer lists it; the to-do list is not touched
        if self.path.startswith("/api/follow/"):
            ticket = self.path.rsplit("/", 1)[-1]
            if ".." in ticket or not (JOBS_DIR / ticket / "state.json").is_file():
                return self._json(404, "no such job")
            if runner_active(JOBS_DIR / ticket):
                return self._json(409, "a run is in progress; try again when it finishes")
            if not isinstance(payload.get("repo"), str):
                return self._json(400, "repo must be a name")
            error = follow(ticket, payload["repo"], payload.get("follow") is True)
            if error:
                return self._json(409, error)
            return self._json(200, {"ok": True})
        if self.path.startswith("/api/chat-clear/"):
            ticket = self.path.rsplit("/", 1)[-1]
            if ".." in ticket or not (JOBS_DIR / ticket / "state.json").is_file():
                return self._json(404, "no such job")
            if runner_active(JOBS_DIR / ticket):
                return self._json(409, "the agent is still working; clear when it finishes")
            clear_chat(ticket)
            return self._json(200, {"ok": True})
        if self.path.startswith("/api/chat/"):
            ticket = self.path.rsplit("/", 1)[-1]
            if ticket == ".project":
                ensure_project_chat()
            text = payload.get("text")
            text = text.strip() if isinstance(text, str) else ""
            if ".." in ticket or not (JOBS_DIR / ticket / "state.json").is_file():
                return self._json(404, "no such job")
            if not text:
                return self._json(400, "empty message")

            def record():
                with open(JOBS_DIR / ticket / "chat.jsonl", "a") as f:
                    f.write(json.dumps({"ts": datetime.now(timezone.utc).strftime(
                        "%Y-%m-%dT%H:%M:%SZ"), "role": "user", "text": text}) + "\n")

            error = start_runner(ticket, "chat", before=record)
            if error:
                return self._json(409, error)
            return self._json(200, {"ok": True})
        if self.path.startswith("/api/phase/"):
            ticket = self.path.rsplit("/", 1)[-1]
            phase = payload.get("phase", "")
            if not phase:
                return self._json(400, "missing phase")
            clear = ()
            if phase == "fetch":
                # back to not started: refused when that would lose work or an open decision
                if not ticket or "/" in ticket or ".." in ticket:
                    return self._json(400, "bad ticket")
                job_dir = JOBS_DIR / ticket
                if runner_active(job_dir):
                    return self._json(409, "the job is running: wait for it to stop before moving it back to To do")
                try:
                    cur = json.loads((job_dir / "state.json").read_text())
                except (OSError, ValueError):
                    cur = {}
                if any((r.get("mr") or {}).get("number") for r in cur.get("repos") or []):
                    return self._json(409, "the job has a merge request: it cannot go back to To do")
                if any(d.get("ticket") == ticket and d.get("action") == "spec:approve"
                       and d.get("status") in ("pending", "reviewing") for d in load_decisions()):
                    return self._json(409, "the spec waits for approval or is being reviewed: approve or decline it first")
                clear = ("started",)
            try:
                jobstate.advance(ticket, phase, "moved on the board", clear=clear)
            except FactoryError as e:
                return self._json(400, str(e).strip() or "phase change failed")
            return self._json(200, {"ok": True})
        if self.path.startswith("/api/answers/"):
            ticket = self.path.rsplit("/", 1)[-1]
            answers = payload.get("answers")
            if not isinstance(answers, dict):
                return self._json(400, "missing answers")
            # the whole flow (write answers.json, completeness
            # check, resume) lives in factory.core.refine.answer.
            try:
                with contextlib.redirect_stdout(io.StringIO()):
                    refinement.answer(ticket, json.dumps(answers))
            except FactoryError as e:
                return self._json(400, str(e).strip() or "answers rejected")
            start_runner(ticket, "start")  # the answers unblock the spec
            return self._json(200, {"ok": True})
        if self.path.startswith("/api/decide/"):
            # the owner's decision on an approval request.
            # optional note carries request-changes feedback.
            did = self.path.rsplit("/", 1)[-1]
            verdict = payload.get("decision")
            if verdict not in ("approved", "declined"):
                return self._json(400, "decision must be approved or declined")
            note = payload.get("note")
            note = note.strip() if isinstance(note, str) else ""
            if not did.isdigit():
                return self._json(400, "id must be a number")
            try:
                board.decide(int(did), verdict, note)
            except FactoryError as e:
                return self._json(400, str(e).strip() or "decide failed")
            # Actions raised by the runner are executed by the runner.
            for d in load_decisions():
                if (str(d.get("id")) == did and d.get("action") == "spec:approve"
                        and headless_work(d.get("ticket", ""))):
                    start_runner(d["ticket"], "start")
                if (str(d.get("id")) == did and verdict == "approved"
                        and str(d.get("action", "")).startswith("runner:")):
                    applying = subprocess.Popen([str(ENGINE_DIR / "bin/factory"), "apply", d["ticket"]],
                                                stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                                                stderr=subprocess.DEVNULL, start_new_session=True)
                    if d.get("action") == "runner:assign:me":
                        # the job was waiting for this yes: carry on once it is assigned, no second press of start
                        threading.Thread(target=_carry_on_after_assign, args=(applying, d["ticket"]), daemon=True).start()
            return self._json(200, {"ok": True})
        if self.path.startswith(("/api/jira-start/", "/api/claim/")):
            # A waiting task (or one from the Backlog) dragged to a column, or its start button; claiming
            # only makes the task the owner's and stops there.
            claim = self.path.startswith("/api/claim/")
            ticket = self.path.rsplit("/", 1)[-1]
            if not tracker.valid_id(task_settings(), ticket):
                return self._json(400, "not a task id of this project's tracker")
            listed = load_todo_tickets({}) + load_backlog(set())  # raw caches, no job dedup
            if not any(t.get("ticket") == ticket for t in listed):
                return self._json(400, "ticket is not in the todo list or the backlog")
            if claim:
                memory = JOBS_DIR / ticket / "runner.json"
                try:
                    jobstate.create(ticket)
                except FactoryError as e:
                    if "already exists" not in str(e):
                        return self._json(400, str(e).strip() or "creating the job failed")
                _write_json(memory, {**_read_json(memory, {}), "claim_only": True})
            try:
                jobstate.create(ticket)
            except FactoryError as e:
                # "job already exists" is fine — the job is there either way.
                if "already exists" not in str(e):
                    return self._json(400, str(e).strip() or "creating the job failed")
            except Exception as e:
                return self._json(400, f"creating the job failed: {e}")
            error = start_runner(ticket, "start")
            if error:
                return self._json(409, f"job created, but not started: {error}")
            return self._json(200, {"ok": True})
        if self.path.split("?", 1)[0] == "/api/build-rca-clean":
            # Delete a build's RCA entirely: its logs (~1 GB) and its report.
            wanted = (payload.get("id") or "").strip()
            if wanted not in {r["id"] for r in build_rcas()}:
                return self._json(400, "no such build")
            if runner_active(JOBS_DIR / ".project"):
                return self._json(409, "a run is in progress: wait for it to finish")
            rca_dir = JOBS_DIR / ".project" / "rca"
            folder = rca_dir / wanted
            try:
                shutil.rmtree(folder)
                parent = folder.parent
                if parent != rca_dir and not any(parent.iterdir()):
                    parent.rmdir()  # the tenant folder, once empty
            except OSError as e:
                return self._json(500, f"could not delete: {e}")
            return self._json(200, {"ok": True})
        if self.path.split("?", 1)[0] == "/api/build-rca":
            # The owner pasted a build link: RCA with no ticket. Never automatic.
            url = (payload.get("url") or "").strip()
            if not re.fullmatch(r"https?://\S+", url):
                return self._json(400, "not a build link (expected http(s)://...)")
            error = start_runner(".project", "rca", extra=[f"--url={url}"])
            if error:
                return self._json(409, error)
            return self._json(200, {"ok": True})
        if self.path.split("?", 1)[0].startswith("/api/rca/"):
            # The owner confirmed an RCA of a failed job. Never automatic.
            ticket = self.path.split("?", 1)[0].rsplit("/", 1)[-1]
            job = (payload.get("job") or "").strip()
            if not job:
                return self._json(400, "missing job")
            if not (JOBS_DIR / ticket / "state.json").is_file():
                return self._json(400, "no such job")
            error = start_runner(ticket, "rca", extra=[f"--job={job}"])
            if error:
                return self._json(409, error)
            return self._json(200, {"ok": True})
        if self.path.split("?", 1)[0].startswith("/api/check-all"):
            # Header "check all" button: jobs with a merge request.
            tickets = refreshable_tickets()
            if not tickets:
                return self._json(400, "no job tickets to check")
            for ticket in tickets:
                error = start_runner(ticket)
                if error:
                    return self._json(409, f"{ticket}: {error}")
            return self._json(200, {"ok": True, "checked": tickets})
        if self.path.split("?", 1)[0].startswith("/api/check/"):
            ticket = self.path.split("?", 1)[0].rsplit("/", 1)[-1]
            if not (JOBS_DIR / ticket / "state.json").is_file():
                return self._json(400, "no such job")
            error = start_runner(ticket)
            if error:
                return self._json(409, error)
            return self._json(200, {"ok": True})
        if self.path.split("?", 1)[0].startswith("/api/rca-clean/"):
            # delete the job's downloaded RCA logs (owner
            # action from the card; ~1 GB per build).
            ticket = self.path.split("?", 1)[0].rsplit("/", 1)[-1]
            if not (JOBS_DIR / ticket / "state.json").is_file():
                return self._json(400, "no such job")
            if not (JOBS_DIR / ticket / "rca").is_dir():
                return self._json(404, "no rca directory for this job")
            try:
                download.clean(ticket, lambda s: None)
            except FactoryError as e:
                return self._json(500, str(e).strip() or "clean failed")
            except Exception as e:
                return self._json(500, f"clean failed: {e}")
            return self._json(200, {"ok": True})
        if self.path == "/api/issue-draft":
            try:
                draft = drafts.create(payload.get("request"))
            except drafts.DraftError as e:
                return self._json(400, str(e))
            error = start_runner(draft["id"], "interview")
            if error:
                draft["error"] = error
                drafts.save(draft)
            return self._json(200, {"id": draft["id"], "error": error or ""})
        m = re.fullmatch(r"/api/issue-draft/([^/]+)/(answer|retry|create|start|delete)", self.path)
        if m:
            draft_id, act = m.groups()
            if not drafts.valid(draft_id) or not (JOBS_DIR / draft_id / "draft.json").is_file():
                return self._json(404, "no such draft")
            if act != "start" and runner_active(JOBS_DIR / draft_id):
                return self._json(409, "the agent is still working on this draft")
            try:
                if act == "answer":
                    turn = {k: payload[k] for k in ("answers", "feedback", "write_now") if k in payload}
                    drafts.add_owner_turn(drafts.load(draft_id), turn)
                elif act == "retry" and not drafts.waiting_for_agent(drafts.load(draft_id)):
                    return self._json(409, "nothing for the agent to answer")
                elif act == "create":
                    return self._json(200, open_issue(draft_id, payload))
                elif act == "delete":
                    drafts.remove(draft_id)
                    return self._json(200, {"ok": True})
                elif act == "start":
                    made = drafts.load(draft_id).get("created_issue") or {}
                    ticket = made.get("ticket") or ""
                    if not tracker.valid_id(task_settings(), ticket):
                        return self._json(409, "this draft has not been opened as a task yet")
                    create_job(ticket)
                    error = start_runner(ticket, "start")
                    return self._json(409, error) if error else self._json(200, {"ok": True, "ticket": ticket})
            except drafts.DraftError as e:
                return self._json(400, str(e))
            except (tracker.TrackerError, subprocess.SubprocessError) as e:
                return self._json(502, f"the tracker refused: {e}")
            error = start_runner(draft_id, "interview")
            return self._json(409, error) if error else self._json(200, {"ok": True})
        if self.path == "/api/refresh":
            if not check_lock.acquire(blocking=False):
                return self._json(202, {"ok": True, "status": "already running"})
            try:
                result = run_checks(by="button")
            finally:
                check_lock.release()
            return self._json(200, dict(result, ok=not result["errors"]))
        if self.path == "/api/update-repos":
            # refresh repo main branches + worktrees (factory sync)
            if not update_lock.acquire(blocking=False):
                return self._json(202, {"ok": True, "status": "already running"})
            try:
                said, complained = [], []
                ok = repo_sync.run([], said.append, complained.append)
                return self._json(200, {"ok": ok,
                                        "output": "\n".join(said + complained).strip()})
            except Exception as e:
                return self._json(500, {"ok": False, "output": f"update failed: {e}"})
            finally:
                update_lock.release()
        return self._json(404, "not found")


def main():
    drafts.jobs_dir = lambda: JOBS_DIR   # new-issue drafts live in this board's jobs/
    webkey.load_or_create()              # the key every POST needs; `factory key` prints it
    url = f"http://127.0.0.1:{PORT}/"
    print(f"software-factory board: {url} (Ctrl-C to stop)")
    threading.Thread(target=_refresh_timer, daemon=True).start()
    server = ThreadingHTTPServer(("127.0.0.1", PORT), Handler)
    if "--no-open" not in sys.argv:
        webbrowser.open(url)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\nbye")


if __name__ == "__main__":
    main()
