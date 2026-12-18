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
from factory.core import localonly  # noqa: E402
from factory.core import refine as refinement  # noqa: E402
from factory.core import download  # noqa: E402
from factory.core import refresh as repo_refresh  # noqa: E402
from factory.core import confirm_modal  # noqa: E402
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
def task_settings():
    try:
        return config.load()
    except SystemExit:
        return {}

# Kanban columns: key -> (title, phases that belong there).
# "failed" is derived: a job lands there when any repo is ci-failed.
COLUMNS = [
    ("todo", "To do", ["fetch", "scoping", "spec"]),
    # needs-human lives here — the "Needs me" column is gone.
    ("progress", "In progress",
     ["build", "gate", "changes-requested", "needs-human"]),
    ("review", "Review", ["review"]),
    ("pending", "Pending", ["submitted", "ci-checking"]),
    ("failed", "Failed", []),
    ("jira-refine", "Research / Refinement", ["needs-refinement"]),
    ("done", "Done", ["done"]),
]
# Drop targets map to a canonical phase (dragging changes state).
DROP_PHASE = {"todo": "spec", "progress": "build", "review": "review",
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
        found = task_cache.todos()
        task_cache.save(found, TODOS_CACHE)
        waiting = len(found)
    except FactoryError as e:
        print(f"waiting-tasks refresh failed: {e}", file=sys.stderr)
        errors.append(f"waiting tasks: {e}")
    except Exception as e:
        print(f"waiting-tasks refresh failed: {e}", file=sys.stderr)
        errors.append(f"waiting tasks: {e}")
    return {"checked": checked, "waiting": waiting, "errors": errors}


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


def _write_json(path, data):
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(data, indent=2) + "\n")
    tmp.replace(path)


def create_job(ticket):
    """Make a job for a task; an existing one is fine."""
    try:
        jobstate.create(ticket)
    except FactoryError:
        pass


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


PAGE = """<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>software-factory board</title>
<style>
:root {
  --bg: #eef0ec; --surface: #ffffff; --fg: #20241f; --muted: #6b7166;
  --line: #d9ddd6; --accent: #2f6f4f;
  --good: #1d7a3e; --warn: #9a6700; --crit: #b3261e;
  --good-bg: #e3f2e6; --warn-bg: #fdf0d5; --crit-bg: #fbe4e2;
  --blue: #1a5fb4; --blue-bg: #e2ecf9;
  --teal: #0f766e; --teal-bg: #dcefec;
  --purple: #7c3aed; --purple-bg: #ede9fb;
  --cyan: #0e7490; --cyan-bg: #dcf1f7;
  --orange: #c2410c; --orange-bg: #fbe8df;
  --colbg: #e4e7e1;
  --mono: ui-monospace, "SF Mono", Menlo, Consolas, monospace;
}
@media (prefers-color-scheme: dark) {
  :root:not([data-theme="light"]) {
    --bg: #141618; --surface: #1e2124; --fg: #e6e8e3; --muted: #9aa095;
    --line: #33373b; --accent: #6fbf94; --good: #57c078; --warn: #d9a53f;
    --crit: #e5736c; --good-bg: #1d3325; --warn-bg: #38301a; --crit-bg: #3c211f;
    --blue: #6ea8e8; --blue-bg: #1a2a3d; --teal: #4fd1c5; --teal-bg: #173230;
    --purple: #a78bfa; --purple-bg: #272138; --cyan: #67c3dc; --cyan-bg: #16323c;
    --orange: #f19a6b; --orange-bg: #382417;
    --colbg: #191c1e; color-scheme: dark;
  }
}
:root[data-theme="dark"] {
  --bg: #141618; --surface: #1e2124; --fg: #e6e8e3; --muted: #9aa095;
  --line: #33373b; --accent: #6fbf94; --good: #57c078; --warn: #d9a53f;
  --crit: #e5736c; --good-bg: #1d3325; --warn-bg: #38301a; --crit-bg: #3c211f;
  --blue: #6ea8e8; --blue-bg: #1a2a3d; --teal: #4fd1c5; --teal-bg: #173230;
  --purple: #a78bfa; --purple-bg: #272138; --cyan: #67c3dc; --cyan-bg: #16323c;
  --orange: #f19a6b; --orange-bg: #382417;
  --colbg: #191c1e; color-scheme: dark;
}
* { box-sizing: border-box; }
body {
  margin: 0; background: var(--bg); color: var(--fg);
  font: 14px/1.5 -apple-system, "Segoe UI", system-ui, sans-serif;
  padding-left: max(16px, env(safe-area-inset-left, 0px));
  padding-right: max(16px, env(safe-area-inset-right, 0px));
  padding-block: 18px;
}
.wrap { max-width: none; margin: 0 auto; }
h1 { font-size: 19px; margin: 0; letter-spacing: -0.01em; }
.head { display: flex; align-items: center; gap: 12px; }
.head button { margin-top: 0; }
.sub { color: var(--muted); font-size: 12.5px; margin: 2px 0 18px; }
.sub code { font-family: var(--mono); }
/* track count is substituted from len(COLUMNS) at serve
   time so it can never drift from the actual column list. */
.board { display: grid; grid-template-columns: repeat(__NCOLS__, 1fr); gap: 10px; }
@media (max-width: 1400px) { .board { grid-template-columns: repeat(4, 1fr); } }
@media (max-width: 1000px) { .board { grid-template-columns: repeat(3, 1fr); } }
@media (max-width: 700px) { .board { grid-template-columns: repeat(2, 1fr); } }
@media (max-width: 480px) { .board { grid-template-columns: 1fr; } }
.col {
  background: var(--colbg); border: 1px solid var(--line); border-radius: 10px;
  padding: 10px; min-width: 0; display: flex; flex-direction: column; gap: 8px;
}
.col.dragover { outline: 2px dashed var(--accent); outline-offset: -4px; }
.colhead { display: flex; align-items: baseline; gap: 8px; padding: 2px 4px; }
.colhead .t { font-size: 12px; font-weight: 700; text-transform: uppercase; letter-spacing: 0.07em; }
.colhead .c { color: var(--muted); font-size: 12px; font-variant-numeric: tabular-nums; }
.card {
  background: var(--surface); border: 1px solid var(--line); border-radius: 8px;
  padding: 10px 12px; cursor: pointer; min-width: 0;
}
.card.attention { border-color: var(--crit); }
.card.dragging { opacity: 0.5; }
.ticket { font-family: var(--mono); font-weight: 600; font-size: 13.5px; }
a.ticket { color: var(--fg); text-decoration: none; }
a.ticket:hover { color: var(--accent); text-decoration: underline; }
#modal { position: fixed; inset: 0; background: rgba(0, 0, 0, 0.45);
  display: flex; align-items: center; justify-content: center; z-index: 20;
  padding: 16px; }
#modal[hidden] { display: none; }
.modal-card { --mz: 1; width: var(--modal-w, min(1100px, 94vw)); height: var(--modal-h, auto);
  min-width: 360px; min-height: 200px; max-width: 99vw; max-height: 96vh; resize: both;
  overflow: hidden; display: flex; flex-direction: column; background: var(--surface);
  border: 1px solid var(--line); border-radius: 10px; padding: 18px; font-size: calc(14px * var(--mz)); }
#modal-body { overflow: auto; flex: 1 1 auto; min-height: 0; }
.modal-head { flex: none; padding-bottom: 8px; border-bottom: 1px solid var(--line); }
.modal-head .t a { color: var(--fg); text-decoration: none; }
.modal-head .t a:hover { color: var(--accent); text-decoration: underline; }
.modal-tools { margin-left: auto; display: flex; gap: 4px; align-items: center; }
.modal-tools button { margin: 0; background: var(--colbg); color: var(--fg); font-weight: 400; padding: 4px 9px; }
.modal-tools .zl { font: 11px var(--mono); color: var(--muted); min-width: 38px; text-align: center; }
.modal-head { display: flex; align-items: baseline; gap: 10px; margin-bottom: 8px; }
.modal-head .t { font-size: calc(15px * var(--mz)); font-weight: 700; font-family: var(--mono); }
.modal-close { margin: 0 0 0 6px; background: var(--colbg); color: var(--fg);
  font-weight: 400; padding: 4px 10px; }
.chat { margin: 10px 0; padding: 8px 10px; border-radius: 8px; border: 1px solid var(--line); }
.chat.user { background: var(--colbg); margin-left: 40px; }
.chat.system { border-style: dashed; color: var(--muted); }
.chat .who { font-size: calc(11px * var(--mz)); font-family: var(--mono); color: var(--muted); }
.live { font-size: calc(11px * var(--mz)); font-family: var(--mono); color: var(--muted); max-height: 180px; overflow-y: auto; white-space: pre-wrap; margin: 4px 0 8px; }
.ask { border: 2px solid var(--accent); border-radius: 8px; padding: 8px 10px; margin: 8px 0; font-size: calc(13px * var(--mz)); }
#out-text { font-size: calc(13px * var(--mz)); width: 100%; box-sizing: border-box; margin-top: 10px; }
details.about { margin: 6px 0; font-size: calc(12.5px * var(--mz)); }
details.about summary { cursor: pointer; color: var(--muted); font-family: var(--mono); }
details.about > div { margin: 6px 0; }
details.out { margin: 8px 0; border-top: 1px solid var(--line); padding-top: 6px; }
details.out summary { cursor: pointer; font: 700 calc(12px * var(--mz)) var(--mono); color: var(--muted); }
.mdspec blockquote { margin: 6px 0; padding-left: 10px; border-left: 3px solid var(--line); }
/* rendered spec markdown in the modal */
.mdspec { font-size: calc(13px * var(--mz)); line-height: 1.55; overflow-wrap: anywhere; }
.mdspec h2, .mdspec h3, .mdspec h4, .mdspec h5 { margin: 14px 0 6px; font-family: var(--mono); }
.mdspec p { margin: 6px 0; }
.mdspec pre.code { white-space: pre-wrap; overflow-wrap: anywhere; font: calc(12px * var(--mz))/1.5 var(--mono); }
.diff { --add: #e6ffec; --addw: #abf2bc; --del: #ffebe9; --delw: #ffc1ba; --hunk: #ddf4ff;
  border: 1px solid var(--line); border-radius: 6px; margin: 10px 0; overflow: hidden;
  font: calc(12px * var(--mz))/1.5 var(--mono); }
:root[data-theme="dark"] .diff { --add: #12261e; --addw: #1f5a35; --del: #2d1517; --delw: #6e2a2a; --hunk: #15263a; }
@media (prefers-color-scheme: dark) { :root:not([data-theme="light"]) .diff {
  --add: #12261e; --addw: #1f5a35; --del: #2d1517; --delw: #6e2a2a; --hunk: #15263a; } }
.diff-file { display: flex; gap: 10px; align-items: center; padding: 6px 10px; background: var(--colbg);
  border-bottom: 1px solid var(--line); font-weight: 700; cursor: pointer; user-select: none; }
.diff-file .st { margin-left: auto; font-weight: 400; white-space: nowrap; }
.diff-file .a { color: var(--good); } .diff-file .d { color: var(--crit); }
.diff.collapsed .diff-body { display: none; }
.diff-scroll { overflow-x: auto; }
.diff table { border-collapse: collapse; width: 100%; min-width: max-content; }
.diff td { padding: 0 8px; vertical-align: top; white-space: pre; }
.diff td.n { width: 1%; min-width: 3.2em; text-align: right; color: var(--muted); user-select: none;
  border-right: 1px solid var(--line); }
.diff tr.add td { background: var(--add); } .diff tr.add td.n { background: var(--addw); }
.diff tr.del td { background: var(--del); } .diff tr.del td.n { background: var(--delw); }
.diff tr.hunk td { background: var(--hunk); color: var(--muted); }
.diff tr.meta td { color: var(--muted); }
.diff td.c::before { content: attr(data-s); display: inline-block; width: 1.2em; color: var(--muted); user-select: none; }
.mdspec pre { background: var(--colbg); border: 1px solid var(--line);
  border-radius: 6px; padding: 8px 10px; margin: 8px 0; }
.mdspec code { font-family: var(--mono); font-size: calc(12px * var(--mz)); background: var(--colbg);
  border-radius: 4px; padding: 0 4px; }
.mdtab { border-collapse: collapse; margin: 8px 0; font-size: calc(12px * var(--mz)); }
.mdtab th, .mdtab td { border: 1px solid var(--line); padding: 4px 8px; text-align: left; }
.mdtab th { background: var(--colbg); font-family: var(--mono); }
.pill { font-size: calc(10.5px * var(--mz, 1)); padding: 1px 8px; border-radius: 99px; font-weight: 600; }
.pill.ok { background: var(--good-bg); color: var(--good); }
.pill.warn { background: var(--warn-bg); color: var(--warn); }
.pill.crit { background: var(--crit-bg); color: var(--crit); }
.pill.muted { background: var(--colbg); color: var(--muted); }
.pill.p-blue { background: var(--blue-bg); color: var(--blue); }
.pill.p-teal { background: var(--teal-bg); color: var(--teal); }
.pill.p-purple { background: var(--purple-bg); color: var(--purple); }
.pill.p-cyan { background: var(--cyan-bg); color: var(--cyan); }
.pill.p-orange { background: var(--orange-bg); color: var(--orange); }
.meta { color: var(--muted); font-size: calc(11.5px * var(--mz, 1)); margin-top: 3px; }
.assignee.warn { color: var(--warn); }
.sum { color: var(--muted); font-size: calc(12px * var(--mz, 1)); margin-top: 4px;
  display: -webkit-box; -webkit-line-clamp: 2; -webkit-box-orient: vertical;
  overflow: hidden; }
.badges { margin-top: 6px; display: flex; flex-wrap: wrap; gap: 4px; }
.badge { font-size: calc(10.5px * var(--mz, 1)); font-family: var(--mono); padding: 1px 6px; border-radius: 4px; background: var(--colbg); }
.badge.crit { background: var(--crit-bg); color: var(--crit); }
.badge.ok { background: var(--good-bg); color: var(--good); }
.progress { margin-top: 6px; font: calc(11.5px * var(--mz, 1)) var(--mono); display: flex; gap: 6px; align-items: baseline; }
.spin { display: inline-block; width: 9px; height: 9px; flex: none; border-radius: 50%;
  border: 2px solid var(--line); border-top-color: var(--accent); animation: spin 0.9s linear infinite; }
@keyframes spin { to { transform: rotate(360deg); } }
#toasts { position: fixed; right: 16px; bottom: 16px; z-index: 60; display: flex; flex-direction: column; gap: 8px; max-width: 380px; }
.toast { white-space: pre-wrap; overflow-wrap: anywhere; background: var(--surface); border: 2px solid var(--accent); border-radius: 8px; padding: 10px 12px; font-size: calc(13px * var(--mz, 1)); cursor: pointer; }
.detail { display: none; margin-top: 8px; border-top: 1px solid var(--line); padding-top: 8px; }
.card.open .detail { display: block; }
.dline { font-size: calc(12.5px * var(--mz, 1)); margin: 3px 0; min-width: 0; overflow-wrap: anywhere; }
.dline.desc { white-space: pre-wrap; }
.dline a { color: var(--accent); text-decoration: none; }
.dline a:hover { text-decoration: underline; }
.q { margin-top: 8px; }
.q .qt { font-weight: 600; font-size: calc(12.5px * var(--mz, 1)); }
.q .qw { color: var(--muted); font-size: calc(11.5px * var(--mz, 1)); margin: 1px 0 3px; }
textarea {
  width: 100%; min-height: 44px; background: var(--bg); color: var(--fg);
  border: 1px solid var(--line); border-radius: 6px; padding: 6px;
  font: calc(12px * var(--mz, 1))/1.4 var(--mono); resize: vertical;
}
textarea:focus { outline: 2px solid var(--accent); outline-offset: 0; }
button {
  background: var(--accent); color: var(--bg); border: 0; border-radius: 6px;
  padding: 6px 12px; font-size: calc(12.5px * var(--mz, 1)); font-weight: 600; cursor: pointer; margin-top: 6px;
}
button:focus-visible { outline: 2px solid var(--fg); }
button:disabled { opacity: 0.55; cursor: default; }
button.busy { opacity: 0.75; }
button.busy::before { content: ""; display: inline-block; width: 9px; height: 9px; margin-right: 6px;
  border: 2px solid currentColor; border-top-color: transparent; border-radius: 50%;
  animation: spin 0.8s linear infinite; vertical-align: -1px; }
.toast.good { border-color: var(--good); }
.toast.bad { border-color: var(--crit); }
/* cards of the Lessons view: one box per item, a coloured edge for its state */
.lcard { border: 1px solid var(--line); border-left: 4px solid var(--muted); border-radius: 8px; padding: 8px 10px;
  margin: 8px 0; background: var(--surface); font-size: calc(13px * var(--mz)); }
.lcard.ok { border-left-color: var(--good); } .lcard.crit { border-left-color: var(--crit); }
.lcard.warn { border-left-color: var(--warn); } .lcard.blue { border-left-color: var(--blue); }
.lcard .top { display: flex; flex-wrap: wrap; gap: 4px 8px; align-items: baseline; }
.lcard .top .when { margin-left: auto; color: var(--muted); font: calc(11px * var(--mz, 1)) var(--mono); }
.lcard .rule { margin: 6px 0 2px; }
.lcard .meta { color: var(--muted); font-size: calc(12px * var(--mz, 1)); margin-top: 3px; }
.lcard pre.lev { white-space: pre-wrap; overflow-wrap: anywhere; margin: 6px 0 0; font: calc(12px * var(--mz, 1)) var(--mono);
  background: var(--colbg); padding: 6px 8px; border-radius: 6px; max-height: 9em; overflow: auto; }
.lcard a { color: var(--accent); }
.msg { font-size: calc(12px * var(--mz, 1)); margin-top: 5px; color: var(--muted); min-height: 1em; }
.msg.err { color: var(--crit); }
.empty { color: var(--muted); font-size: calc(12px * var(--mz, 1)); text-align: center; padding: 14px 4px; }
.ev { font-size: calc(12px * var(--mz, 1)); color: var(--muted); overflow-wrap: anywhere;
  margin: 2px 0; }
.ev .ts { font-family: var(--mono); font-size: calc(10.5px * var(--mz, 1)); }
</style>
</head>
<body>
<div class="wrap">
<div class="head">
<h1>software-factory</h1>
<button id="refresh" title="Run bin/check.sh on jobs with submitted MRs">refresh status</button>
<span id="refresh-state" class="note"></span>
<button id="update-repos" title="Fetch remotes, rebase main branches and job worktrees (factory sync)">refresh repos</button>
<button id="project-chat" title="Ask about the whole project: standup, factory problems">project chat</button>
<button id="agents-btn" onclick="viewAgents()" title="The agents the factory runs, and the ones your pack adds">agents</button>
<button id="lessons-btn" onclick="viewLessons()" title="What the factory proposes to learn from its mistakes">lessons<span id="lessons-n"></span></button>
<button id="build-rca-btn" onclick="viewBuildRcas()" title="Root-cause a CI build from its link, no ticket needed">RCA build</button>
<span id="default-profile"></span>
<button id="check-all" title="Check every job that has a merge request">check all</button>
</div>
<div class="sub">live board &middot; drag cards between columns &middot; monitor: <code>/factory run &lt;ticket&gt; --check</code></div>
<div class="board" id="board"></div>
</div>
<div id="toasts"></div>
<div id="modal" hidden>
  <div class="modal-card" role="dialog" aria-modal="true">
    <div class="modal-head">
      <span class="t" id="modal-title"></span>
      <span class="modal-tools">
        <button onclick="modalZoom(-0.1)" title="smaller text" aria-label="smaller text">A&minus;</button>
        <span class="zl" id="modal-zl">100%</span>
        <button onclick="modalZoom(0.1)" title="larger text" aria-label="larger text">A+</button>
        <button onclick="modalWide()" title="toggle wide / default width">&harr;</button>
      </span>
      <button class="modal-close" onclick="closeModal()">close</button>
    </div>
    <div id="modal-body"></div>
  </div>
</div>
<script>
// Close on a click on the backdrop, but only when the press also began there:
// a drag that starts inside the card (resize handle, text selection) and ends
// outside it would otherwise count as a backdrop click.
let modalPressOnBackdrop = false;
document.getElementById("modal").addEventListener("mousedown", e => {
  modalPressOnBackdrop = e.target.id === "modal";
});
document.getElementById("modal").addEventListener("click", e => {
  if (e.target.id === "modal" && modalPressOnBackdrop) closeModal();
});
</script>
<script>
const COLS = __COLUMNS__;
const esc = s => String(s ?? "").replace(/[&<>"]/g, c =>
  ({"&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;"}[c]));

// Every button shows it was pressed: it turns busy (spinner, disabled) until the
// requests it started have finished, so a click is never silent.
(() => {
  if (typeof window === "undefined" || typeof document === "undefined" || !window.fetch) return;  // not a browser (tests)
  const native = window.fetch.bind(window);
  let press = null;
  const release = p => { p.btn.disabled = false; p.btn.classList.remove("busy"); };
  document.addEventListener("click", e => {
    const b = e.target.closest ? e.target.closest("button") : null;
    if (!b || b.disabled) return;
    press = {btn: b, t: Date.now(), n: 0, timer: null};
    const p = press;
    b.classList.add("busy");
    p.timer = setTimeout(() => { if (!p.n) release(p); }, 700);
  }, true);
  window.fetch = (...args) => {
    const req = native(...args);
    const p = press;
    if (!p || Date.now() - p.t > 5000 || !p.btn.isConnected) return req;
    p.n++; p.btn.disabled = true; p.btn.classList.add("busy"); clearTimeout(p.timer);
    const done = () => { if (--p.n === 0) p.timer = setTimeout(() => release(p), 350); };
    req.then(done, done);
    return req;
  };
})();
// An error as a toast (never a browser dialog); it stays until dismissed.
function showError(text) { flash(String(text), true); }
// A short confirmation of what an action did; failures stay until dismissed.
function flash(text, bad) {
  const t = document.createElement("div");
  t.className = "toast " + (bad ? "bad" : "good");
  t.textContent = text + (bad ? "  ✕" : "");
  t.onclick = () => t.remove();
  document.getElementById("toasts").appendChild(t);
  if (!bad) setTimeout(() => t.remove(), 5000);
}
// jsq: escape for single-quoted JS string literals in onclick attributes
// (esc's HTML entities decode back to raw quotes before JS parses them).
// Used for external data like Zuul job names.
const jsq = s => String(s ?? "").replace(/\\\\/g, "\\\\\\\\").replace(/'/g, "\\\\'");

let openCard = null;
let JOBS_BY_TICKET = {};
let DECISIONS = [];
let TODO_RULE = "";
let TODO_TICKETS = [];   // Jira tickets waiting to be picked up
let JIRA_TODO = new Set();

// who holds the task, for the card: "assigned to you", "assigned to Ana", "assigned to nobody"
function assigneeHtml(name, mine) {
  const who = mine ? "you" : (name && name !== "you" ? name : (name === "you" ? "you" : "nobody"));
  return `<div class="meta assignee${who === "you" ? "" : " warn"}">assigned to ${esc(who)}</div>`;
}

function jiraCardHtml(t) {
  return `<div class="card" draggable="true" data-ticket="${esc(t.ticket)}"
       data-jira="1" id="jira-${esc(t.ticket)}">
    <div><a class="ticket" href="${jiraUrl(t.ticket)}" target="_blank" rel="noopener"
           onclick="event.stopPropagation()">${esc(t.ticket)}</a>
      <span class="pill muted">todo</span></div>
    ${t.summary ? `<div class="sum">${esc(t.summary)}</div>` : ""}
    <div class="meta">${esc(t.project || "")}${t.status ? " · " + esc(t.status) : ""}</div>
    ${assigneeHtml(t.assignee, t.mine)}
    <div class="badges"><span class="badge">${esc(t.matched || "assigned")}</span></div>
    <div><button class="chk-btn" title="Investigate before speccing"
            onclick="event.stopPropagation(); researchTask('${jsq(t.ticket)}')">research</button>
      <button class="chk-btn" title="Fetch the task and write its spec"
            onclick="event.stopPropagation(); startTodo('${jsq(t.ticket)}')">start</button></div>
  </div>`;
}

function decisionsFor(ticket) {
  return (DECISIONS || []).filter(d => d.ticket === ticket);
}

function columnOf(j) {
  const s = j.state || {};
  if (s.repos?.some(r => ["ci-failed", "checks-failed"].includes(r.status))) return "failed";
  for (const [key, , phases] of COLS) {
    if (phases.includes(s.phase)) return key;
  }
  // "Needs me" column removed — unknown phases stay visible
  // in In progress rather than vanishing with their column.
  return "progress";
}

const PHASE_COLOR = {
  "fetch": "p-blue", "scoping": "p-blue", "spec": "p-blue",
  "build": "p-teal", "gate": "warn", "review": "p-purple",
  "submitted": "p-cyan", "ci-checking": "p-cyan",
  "changes-requested": "p-orange", "needs-refinement": "warn",
  "needs-human": "crit", "done": "ok",
};

function pill(p) {
  return `<span class="pill ${PHASE_COLOR[p] || "muted"}">${esc(p)}</span>`;
}

function cardBadges(j) {
  const s = j.state || {};
  const b = [];
  for (const r of (s.repos || [])) {
    if (r.status === "ci-failed") b.push(`<span class="badge crit">CI ✗ ${esc(r.name)}</span>`);
    else if (r.mr?.web_url || r.mr?.url) b.push(`<span class="badge">MR ${esc(r.name)}</span>`);
    else b.push(`<span class="badge">${esc(r.name)}</span>`);
    // buildset green but non-voting jobs failed/skipped.
    if (r.validation_incomplete)
      b.push(`<span class="badge crit">validation incomplete</span>`);
  }
  if (j.questions?.length && s.phase === "needs-refinement")
    b.push(`<span class="badge">${j.questions.length} questions</span>`);
  if (j.reports) b.push(`<span class="badge ok">triage ✓</span>`);
  if (j.rca?.some(r => r.has_report))
    b.push(`<span class="badge ok">RCA ✓</span>`);
  if (s.phase === "needs-refinement" || j.research_available)
    b.push(j.research_available
      ? `<span class="badge ok">research ✓</span>`
      : `<span class="badge">no research yet</span>`);
  const pend = decisionsFor(j.ticket).filter(d => d.status === "pending").length;
  if (pend) b.push(`<span class="badge crit">${pend} approval${pend > 1 ? "s" : ""}?</span>`);
  // a spec awaiting the owner's verdict is labeled explicitly.
  if (s.phase === "spec" &&
      decisionsFor(j.ticket).some(d => d.action === "spec:approve" && d.status === "pending"))
    b.push(`<span class="badge crit">spec approval?</span>`);
  return b.join("");
}

let TASK_URL = "";
const jiraUrl = t => TASK_URL ? TASK_URL.replace("{id}", encodeURIComponent(t))
  .replace("{n}", encodeURIComponent(String(t).replace(/^issue-/, ""))) : "#";

function modalHtml(j) {
  let out = "";
  (j.questions || []).forEach((q, i) => {
    out += `<div class="q"><div class="qt">${i + 1}. ${esc(q.question)}</div>` +
      (q.why ? `<div class="qw">${esc(q.why)}</div>` : "") +
      (q.options?.length ? `<div class="qw">options: ${esc(q.options.join(" / "))}</div>` : "") +
      `<textarea data-qid="${esc(q.id ?? i)}" placeholder="your answer"></textarea></div>`;
  });
  out += `<button onclick="saveAnswers('${esc(j.ticket)}')">Save answers &amp; resume</button>` +
    `<div class="msg" id="msg-${esc(j.ticket)}"></div>`;
  return out;
}

// Modal reading prefs: text size and window size, remembered in the browser.
const MODAL_PREF = "factory.modal";
function modalPrefs() { try { return JSON.parse(localStorage.getItem(MODAL_PREF)) || {}; } catch (e) { return {}; } }
function saveModalPrefs(patch) { localStorage.setItem(MODAL_PREF, JSON.stringify({...modalPrefs(), ...patch})); }
function applyModalPrefs() {
  const card = document.querySelector("#modal .modal-card"), p = modalPrefs();
  card.style.setProperty("--mz", p.zoom || 1);
  document.getElementById("modal-zl").textContent = Math.round((p.zoom || 1) * 100) + "%";
  if (p.w) card.style.setProperty("--modal-w", Math.min(p.w, innerWidth * 0.99) + "px");
  if (p.h) card.style.setProperty("--modal-h", Math.min(p.h, innerHeight * 0.96) + "px");
}
function modalZoom(step) {
  saveModalPrefs({zoom: Math.min(3, Math.max(0.6, Math.round(((modalPrefs().zoom || 1) + step) * 10) / 10))});
  applyModalPrefs();
}
function modalWide() {
  const card = document.querySelector("#modal .modal-card");
  const wide = card.offsetWidth < innerWidth * 0.9;
  saveModalPrefs({w: wide ? Math.floor(innerWidth * 0.96) : 0, h: wide ? Math.floor(innerHeight * 0.92) : 0});
  card.style.removeProperty("--modal-w"); card.style.removeProperty("--modal-h");
  applyModalPrefs();
}
document.querySelector("#modal .modal-card").addEventListener("mouseup", e => {
  const card = e.currentTarget;  // a drag on the resize handle ends here
  if (e.target === card && card.style.width !== undefined) saveModalPrefs({w: card.offsetWidth, h: card.offsetHeight});
});
document.addEventListener("keydown", e => {
  if (document.getElementById("modal").hidden || !(e.ctrlKey || e.metaKey)) return;
  if (e.key === "=" || e.key === "+") { e.preventDefault(); modalZoom(0.1); }
  else if (e.key === "-") { e.preventDefault(); modalZoom(-0.1); }
});

// The title links to the task in the tracker (Jira, GitHub or GitLab issue).
function setModalTitle(ticket, suffix) {
  const el = document.getElementById("modal-title");
  const url = ticket && ticket !== ".project" ? jiraUrl(ticket) : "#";
  el.innerHTML = ticket === ".project" ? esc(suffix || "project chat")
    : (url !== "#" ? `<a href="${esc(url)}" target="_blank" rel="noopener" title="open in the tracker">${esc(ticket)}</a>`
                   : esc(ticket)) + (suffix ? esc(suffix) : "");
}
function showModal() { applyModalPrefs(); document.getElementById("modal").hidden = false; }

function openModal(j) {
  OUTPUT_OPEN = null;
  setModalTitle(j.ticket);
  document.getElementById("modal-body").innerHTML = modalHtml(j);
  showModal();
}
function closeModal() { document.getElementById("modal").hidden = true; OUTPUT_OPEN = null; DEC_OPEN = null; LESSONS_OPEN = false; AGENTS_OPEN = false; }

function detailHtml(j) {
  const s = j.state || {};
  let out = "";
  for (const r of (s.repos || [])) {
    out += `<div class="dline"><b>${esc(r.name)}</b> <span class="pill muted">${esc(r.status || "")}</span></div>`;
    const url = r.mr?.web_url || r.mr?.url;
    if (url) out += `<div class="dline"><a href="${esc(url)}" target="_blank" rel="noopener">MR</a> ${esc(r.mr.state || "")} ` +
      `<button class="rca-btn" onclick="event.stopPropagation(); follow('${jsq(j.ticket)}', '${jsq(r.name)}', false)">stop following</button></div>`;
    for (const z of (r.zuul || [])) {
      out += `<div class="dline">CI ${esc(z.pipeline)}: ` +
        `<span class="pill ${z.result === "success" ? "ok" : "crit"}">${z.result === "success" ? "SUCCESS" : "FAILURE"}</span>` +
        (z.buildset_url ? ` <a href="${esc(z.buildset_url)}" target="_blank" rel="noopener">buildset</a>` : "") + `</div>`;
      for (const f of (z.failed_jobs || []))
        out += `<div class="dline">FAILED: <a href="${esc(f.url)}" target="_blank" rel="noopener">${esc(f.job)}</a>` +
          ` <button class="rca-btn" onclick="event.stopPropagation(); requestRca('${jsq(j.ticket)}', '${jsq(f.job)}')">RCA</button></div>`;
    }
  }
  for (const r of (s.replaced || []).filter(r => r.dropped_by === "owner")) {
    const url = r.mr?.web_url || r.mr?.url;
    out += `<div class="dline" style="color:var(--muted)">not followed: ${esc(r.name)} ` +
      (url ? `<a href="${esc(url)}" target="_blank" rel="noopener">MR</a> ` : "") +
      `<button class="rca-btn" onclick="event.stopPropagation(); follow('${jsq(j.ticket)}', '${jsq(r.name)}', true)">follow again</button></div>`;
  }
  // RCA report — view it, or delete the downloaded logs.
  const rcaReports = (j.rca || []).filter(r => r.has_report);
  if (j.rca?.length) {
    out += `<div class="dline" style="margin-top:6px"><b>rca</b> ${j.rca.map(r =>
      esc(r.build_id) + (r.has_report ? " ✓" : " (logs only)")).join(", ")}</div>`;
    if (rcaReports.length)
      out += `<button onclick="event.stopPropagation(); viewRca('${jsq(j.ticket)}')">view RCA report</button> `;
    out += `<button onclick="event.stopPropagation(); cleanRca('${jsq(j.ticket)}')">delete logs</button>`;
  }
  // read (and, at spec phase, approve) the spec from the page.
  if (j.has_spec)
    out += `<button onclick="event.stopPropagation(); viewSpec('${jsq(j.ticket)}')">view spec</button> `;
  const last = (s.history || []).slice(-1)[0];
  if (last?.note) out += `<div class="dline" style="color:var(--muted)">${esc(last.note)}</div>`;
  if (j.events?.length) {
    // render only the newest event — full histories made
    // expanded cards unusably tall. Full log stays in events.jsonl/API.
    const ev = j.events[j.events.length - 1];
    out += `<div class="dline" style="margin-top:6px"><b>activity</b></div>` +
      `<div class="ev"><span class="ts">${esc(ev.ts || "")}</span> ${esc(ev.text || "")}</div>`;
  }
  const dec = decisionsFor(j.ticket);
  if (dec.length) {
    const pend = dec.filter(d => d.status === "pending").length;
    out += `<div class="dline" style="margin-top:6px"><button onclick="event.stopPropagation(); viewDecisions('${jsq(j.ticket)}')">` +
      `see decisions (${dec.length})</button>` +
      (pend ? ` <span class="pill warn">${pend} waiting for you</span>` : "") + `</div>`;
  }
  if (j.findings || j.reviews?.length)
    out += `<div class="dline" style="color:var(--muted)">${j.findings ? "findings.md " : ""}${j.reviews?.join(" ") || ""}</div>`;
  if (s.phase === "needs-refinement" && j.questions?.length) {
    out += `<button onclick="event.stopPropagation(); openModal(JOBS_BY_TICKET['${esc(j.ticket)}'])">` +
      `Answer ${j.questions.length} refinement questions</button>`;
  }
  return out;
}

// The decision history of a job in the modal: one collapsible entry per
// request, with what it did (details, report, diff).
let DEC_OPEN = null;
let LES_TTL = 90, AGENTS_OPEN = false, LESSONS_PENDING = 0, LESSONS_OPEN = false, LES_FILTER = {agent: "", signal: ""};
async function viewDecisions(ticket, update) {
  const r = await fetch("/api/decisions/" + encodeURIComponent(ticket));
  if (!r.ok) { showError((await r.text()) || "no decisions"); return; }
  const list = await r.json();
  if (update && DEC_OPEN !== ticket) return;
  const keep = new Set([...document.querySelectorAll("#modal details[data-dec][open]")].map(d => d.dataset.dec));
  const seen = update && document.querySelector("#modal details[data-dec]");
  const when = ts => esc((ts || "").replace("T", " ").slice(0, 16));
  const html = list.map(d => {
    const pending = d.status === "pending";
    const pill = pending ? "warn" : d.status === "approved" ? "ok" : "crit";
    const open = seen ? keep.has(String(d.id)) : pending;
    let h = `<div class="dline desc">${esc(d.description || "")}</div>` + aboutHtml(d);
    if (d.note) h += `<div class="dline"><b>your note:</b> ${esc(d.note)}</div>`;
    if (d.report) h += `<div class="mdspec">${md(d.report)}</div>`;
    if (d.patch) h += `<div class="dline"><b>declined patch</b></div>` + diffHtml(esc(d.patch));
    if (pending)
      h += `<button onclick="decide(${d.id}, 'approved')">Approve</button> ` +
        `<button onclick="decide(${d.id}, 'declined')">Decline</button>`;
    return `<details class="out" data-dec="${d.id}" ${open ? "open" : ""}><summary>#${d.id} · ` +
      `${esc((d.action || "").replace(/^runner:/, "").split(":").slice(0, 2).join(" "))} ` +
      `<span class="pill ${pill}">${esc(d.status)}</span> · ${when(d.decided_at || d.raised_at)} UTC</summary>${h}</details>`;
  }).join("") || `<div class="dline">no decisions yet</div>`;
  if (update) {
    const el = document.getElementById("dec-list");
    if (el && el.dataset.html !== html) { el.innerHTML = html; el.dataset.html = html; }
    return;
  }
  OUTPUT_OPEN = null; DEC_OPEN = ticket;
  setModalTitle(ticket, " — decisions");
  document.getElementById("modal-body").innerHTML = `<div id="dec-list">${html}</div>`;
  document.getElementById("dec-list").dataset.html = html;
  showModal();
}

// The Lessons view: what the curator proposes to teach the agents, decided by
// the owner. Nothing here is on a job card.
async function viewLessons(update) {
  const r = await fetch("/api/lessons");
  if (!r.ok) { showError((await r.text()) || "no lessons"); return; }
  const d = await r.json();
  if (update && !LESSONS_OPEN) return;
  const editing = update && document.querySelector("#modal textarea[data-lesson]:focus");
  if (editing) return;  // never wipe what is being typed
  LES_TTL = d.ttl_days;
  const p = d.pack, pend = d.proposals.filter(x => x.status === "pending");
  const when = ts => esc((ts || "").replace("T", " ").slice(0, 16));
  let h = `<div class="dline">` +
    (!p.configured ? `<span class="pill warn">no pack</span> Lessons are stored in a pack. Create a private one with ` +
        `<code>bin/pack.sh init &lt;dir&gt;</code> and set <code>pack: &lt;dir&gt;</code> in config.yaml; ` +
        `until then you can still reject a proposal or file it as an issue.`
      : !p.usable ? `<span class="pill crit">pack not usable</span> see the dashboard log`
      : !p.writable ? `<span class="pill warn">read-only pack</span> a pinned remote pack cannot take lessons; use a local pack`
      : `pack <code>${esc(p.root)}</code> · commit: ${esc(p.commit)}`) + `</div>`;
  const lr = d.last_run, fresh = lr && lr.status === "started" && Date.now() - Date.parse(lr.ts) < 300000;
  const live = d.analyzing || fresh;
  h += `<div class="dline">${d.incidents} incident${d.incidents === 1 ? "" : "s"} recorded, ${d.new_incidents} not read yet · ` +
    `curator: ${esc(d.curator)} <button onclick="analyzeLessons()" ${d.new_incidents && !live ? "" : "disabled"}>` +
    `${live ? "analyzing…" : "analyze now"}</button>` +
    (p.uncommitted ? ` <button onclick="commitLessons()" title="git commit in the pack; nothing is pushed">commit pack changes</button>` : "") +
    `</div>`;
  h += `<div class="dline" style="color:var(--muted)">` + (live ? "the curator is reading the incidents: this takes a minute or two"
    : !lr ? (d.new_incidents ? "not run yet" : "nothing to read: incidents are recorded when a decision is declined, a fix fails or a step is dismissed")
    : lr.status === "ok" ? `last run ${when(lr.ts)} UTC: read ${lr.read} incidents, proposed ${lr.added} lesson${lr.added === 1 ? "" : "s"}` +
        (lr.added ? "" : " (it found no pattern strong enough to propose)") +
        (lr.left ? `; ${lr.left} more incidents are still unread: analyze again` : "")
    : lr.status === "failed" ? `last run ${when(lr.ts)} UTC failed: ${esc(lr.error || "")}`
    : lr.status === "none" ? "no new incidents since the last run" : "the last run did not finish: see jobs/.project/runs/") + `</div>`;
  h += `<h3>Inbox (${pend.length})</h3>` + (pend.map(x => {
    const guard = x.kind === "guard";
    return `<div class="ask"><span class="badge ${guard ? "crit" : ""}">${esc(guard ? "needs code" : "prompt lesson")}</span> ` +
      `<b>${esc(x.agent)}</b> · ${esc(x.scope)} · ${esc(x.id)}` +
      `<textarea data-lesson="${esc(x.id)}" rows="2" style="width:100%;margin:6px 0" ${guard ? "readonly" : ""}>${esc(x.rule)}</textarea>` +
      (x.why ? `<div class="dline">${esc(x.why)}</div>` : "") +
      (x.incidents.length ? `<div class="dline" style="color:var(--muted)">evidence: ${x.incidents.map(esc).join(", ")}</div>` : "") +
      (guard ? "" : `<button onclick="lessonAct('${esc(x.id)}', 'approve')" ${p.writable ? "" : "disabled"}>Approve</button> `) +
      `<button onclick="lessonAct('${esc(x.id)}', 'reject')">Reject</button> ` +
      `<button onclick="lessonAct('${esc(x.id)}', 'issue')" title="File it as a factory issue">File as issue</button></div>`;
  }).join("") || `<div class="dline">nothing waiting</div>`);
  const act = d.proposals.filter(x => x.status === "approved" && x.kind === "prompt");
  h += `<h3>Active (${act.length})</h3>`;
  const byAgent = {};
  act.forEach(x => (byAgent[x.agent] = byAgent[x.agent] || []).push(x));
  h += Object.keys(byAgent).sort().map(a => byAgent[a].map(x =>
    `<div class="lcard ${x.not_helping ? "crit" : x.expired ? "warn" : "ok"}">` +
    `<div class="top"><b>${esc(a)}</b><span class="pill muted">${esc(x.scope)}</span> <span class="meta">${esc(x.id)}</span>` +
    (x.not_helping ? `<span class="pill crit">not helping</span>` : "") +
    (x.expired ? `<span class="pill warn">review date passed</span>` : "") +
    `<span class="when">approved ${when(x.decided_at)} UTC</span></div>` +
    `<div class="rule">${esc(x.final_rule || x.rule)}</div>` +
    `<div class="meta">came back <b>${x.since}</b> time${x.since === 1 ? "" : "s"} since, <b>${x.before}</b> in the same time before` +
    (x.expired ? "" : ` · review in ${x.days_left} days`) + `</div>` +
    `<button onclick="lessonAct('${esc(x.id)}', 'renew')" title="keep it for another ${d.ttl_days} days">Keep</button> ` +
    `<button onclick="lessonAct('${esc(x.id)}', 'revoke')" title="remove it from the pack">Revoke</button></div>`).join("")).join("")
    || `<div class="dline">no lesson is in use</div>`;
  const incs = d.incident_list.filter(i => (!LES_FILTER.agent || i.agent === LES_FILTER.agent) &&
                                           (!LES_FILTER.signal || i.signal === LES_FILTER.signal));
  const opts = (key, cur) => `<option value="">all</option>` + [...new Set(d.incident_list.map(i => i[key]))].sort()
    .map(v => `<option ${v === cur ? "selected" : ""}>${esc(v)}</option>`).join("");
  const sigTone = sg => ({"declined": "crit", "dismissed": "crit", "run-failed": "crit", "step-failed": "crit"}[sg] || "warn");
  const wasOpen = update && document.getElementById("les-inc")?.open;
  h += `<h3>Incidents</h3><details class="out" id="les-inc" ${wasOpen ? "open" : ""}><summary>${incs.length} of the last ` +
    `${d.incident_list.length} (${d.incidents} recorded)</summary>` +
    `<div class="dline">agent <select onchange="LES_FILTER.agent = this.value; viewLessons(true)">${opts("agent", LES_FILTER.agent)}</select> ` +
    `signal <select onchange="LES_FILTER.signal = this.value; viewLessons(true)">${opts("signal", LES_FILTER.signal)}</select></div>` +
    incs.map(i => `<div class="lcard ${sigTone(i.signal)}"><div class="top"><b>${esc(i.agent)}</b>` +
      `<span class="pill ${sigTone(i.signal)}">${esc(i.signal)}</span><span class="meta">${esc(i.ticket)}</span>` +
      `<span class="when">${when(i.ts)} UTC</span></div>` +
      ((i.evidence || "").trim() ? `<pre class="lev">${esc((i.evidence || "").slice(0, 700))}</pre>` : "") + `</div>`).join("") +
    `</details>`;
  const done = d.proposals.filter(x => x.status !== "pending" && !(x.status === "approved" && x.kind === "prompt"));
  const tone = st => st === "approved" ? "ok" : st === "rejected" ? "crit" : st === "filed" ? "blue" : "muted";
  const decidedCard = x => `<div class="lcard ${tone(x.status)}"><div class="top"><b>${esc(x.agent)}</b>` +
    `<span class="pill ${tone(x.status) === "blue" ? "p-blue" : tone(x.status)}">${esc(x.status)}</span>` +
    `<span class="pill muted">${esc(x.kind === "guard" ? "needs code" : x.scope)}</span><span class="meta">${esc(x.id)}</span>` +
    `<span class="when">${when(x.decided_at || x.revoked_at)} UTC</span></div>` +
    `<div class="rule">${esc(x.final_rule || x.rule)}</div>` +
    (x.file ? `<div class="meta">in the pack: ${esc(x.file)}${x.merged ? " (already there)" : ""}</div>` : "") +
    (x.issue ? `<div class="meta">issue: <a href="${esc(x.issue)}" target="_blank" rel="noopener">${esc(x.issue)}</a></div>` : "") +
    `</div>`;
  if (done.length)
    h += `<h3>Decided (${done.length})</h3>` + done.slice(0, 8).map(decidedCard).join("") +
      (done.length > 8 ? `<details class="out"><summary>${done.length - 8} older</summary>${done.slice(8).map(decidedCard).join("")}</details>` : "");
  if (!update) {
    OUTPUT_OPEN = null; DEC_OPEN = null; AGENTS_OPEN = false; LESSONS_OPEN = true;
    setModalTitle(".project", "Lessons");
    document.getElementById("modal-body").innerHTML = `<div id="les-list"></div>`;
    showModal();
  }
  const el = document.getElementById("les-list");
  if (el && el.dataset.html !== h) { el.innerHTML = h; el.dataset.html = h; }
  if (live) setTimeout(() => { if (LESSONS_OPEN) viewLessons(true); }, 3000);
}
// The Agents view: the engine's own agents and the ones a pack adds. Not on cards.
async function viewAgents(update) {
  const r = await fetch("/api/agents");
  if (!r.ok) { showError((await r.text()) || "no agents"); return; }
  const d = await r.json();
  if (update && !AGENTS_OPEN) return;
  if (update && document.querySelector("#modal select:focus")) return;
  const when = ts => esc((ts || "").replace("T", " ").slice(0, 16));
  let h = `<div class="dline">${d.pack ? "a pack is in use" : "no pack: built-in agents only"} · ` +
    `automatic hooks run only for agents listed under <code>agents.enabled</code> in config.yaml</div>`;
  h += d.agents.map(a => `<div class="ask"><b>${esc(a.name)}</b> ` +
    `<span class="pill ${a.source === "pack" ? "p-blue" : "muted"}">${esc(a.source)}${a.replaced ? " prompt" : ""}</span> ` +
    (a.enabled ? `<span class="pill ok">enabled</span> ` : "") +
    (a.runs ? "" : `<span class="pill warn">hook does not run yet</span> `) +
    `<div class="dline">${esc(a.description)}</div>` +
    `<div class="dline" style="color:var(--muted)">hook: ${esc(a.hook)} · ${esc(a.permissions)} · output: ${esc(a.output)}` +
    (a.inputs.length ? ` · inputs: ${a.inputs.map(esc).join(", ")}` : "") + `</div>` +
    (a.runnable ? `<select id="ag-t-${esc(a.name)}">${d.tickets.map(t => `<option>${esc(t)}</option>`).join("")}</select> ` +
      `<button onclick="runAgent('${esc(a.name)}')">Run on this job</button>` : "") + `</div>`).join("");
  const probs = Object.entries(d.problems);
  if (probs.length) h += `<h3>Problems</h3>` + probs.map(([k, v]) => `<div class="dline"><span class="pill crit">${esc(k)}</span> ${esc(v)}</div>`).join("");
  if (d.recent.length) h += `<h3>Recent runs</h3>` + d.recent.map(x =>
    `<div class="dline"><span class="ts">${when(x.started || x.queued)}</span> <b>${esc(x.agent)}</b> on ${esc(x.ticket)} · ${esc(x.hook)} ` +
    `<span class="pill ${x.status === "done" ? "ok" : x.status === "failed" ? "crit" : "muted"}">${esc(x.status)}</span>` +
    (x.error ? ` ${esc(x.error.slice(0, 160))}` : "") + `</div>`).join("");
  if (!update) {
    OUTPUT_OPEN = null; DEC_OPEN = null; LESSONS_OPEN = false; AGENTS_OPEN = true;
    setModalTitle(".project", "Agents");
    document.getElementById("modal-body").innerHTML = `<div id="ag-list"></div>`;
    showModal();
  }
  const el = document.getElementById("ag-list");
  if (el && el.dataset.html !== h) { el.innerHTML = h; el.dataset.html = h; }
}
async function runAgent(name) {
  const ticket = document.getElementById("ag-t-" + name).value;
  const r = await fetch(`/api/agents/${name}/run`, {
    method: "POST", headers: {"Content-Type": "application/json"}, body: JSON.stringify({ticket})});
  if (!r.ok) flash((await r.text()) || "could not start", true);
  else flash(`${name} started on ${ticket}`);
  setTimeout(() => viewAgents(true), 1500);
}

async function lessonAct(id, act) {
  const body = {};
  const box = document.querySelector(`#modal textarea[data-lesson="${id}"]`);
  if (act === "approve" && box) body.rule = box.value;
  const r = await fetch(`/api/lessons/${id}/${act}`, {
    method: "POST", headers: {"Content-Type": "application/json"}, body: JSON.stringify(body)});
  if (!r.ok) { flash(`${id}: ${(await r.text()).replace(/^"|"$/g, "") || "failed"}`, true); return; }
  const out = await r.json();
  flash({approve: out.merged ? `${id} approved: the rule was already in the pack`
            : `${id} approved: written to ${out.file}` + (out.committed ? " and committed" : out.commit_error ? ` (not committed: ${out.commit_error})` : " (not committed yet)"),
         reject: `${id} rejected: it will not be proposed again`,
         issue: `${id} filed as an issue${out.issue ? ": " + out.issue : ""}`,
         revoke: `${id} revoked: agents stop seeing it`,
         renew: `${id} kept for another ${LES_TTL} days`}[act] || `${id}: done`);
  viewLessons(true); refresh();
}
async function analyzeLessons() {
  const r = await fetch("/api/lessons/analyze", {method: "POST"});
  if (!r.ok) flash((await r.text()) || "could not start", true);
  else flash("curator started: it reads the new incidents, this takes a minute or two");
  viewLessons(true);
}
async function commitLessons() {
  const r = await fetch("/api/lessons/commit", {method: "POST"});
  if (!r.ok) flash((await r.text()) || "could not commit", true);
  else flash("pack changes committed (nothing was pushed)");
  viewLessons(true);
}

async function decide(id, verdict, note) {
  const body = {decision: verdict};
  if (note) body.note = note;
  askNotifications();
  // the card goes at once, so it cannot be clicked twice
  DECISIONS = DECISIONS.map(x => x.id === id ? {...x, status: verdict} : x);
  if (OUTPUT_OPEN) viewOutput(OUTPUT_OPEN, true);
  const r = await fetch("/api/decide/" + id, {
    method: "POST", headers: {"Content-Type": "application/json"},
    body: JSON.stringify(body)
  });
  if (r.ok) { flash(verdict === "approved" ? "approved: the runner picks it up now" : "declined"); refresh(); setTimeout(refresh, 1500); }  // the runner needs a moment
  if (!r.ok) showError((await r.text()) || "decision failed");
  else if (DEC_OPEN) { viewDecisions(DEC_OPEN, true); setTimeout(() => viewDecisions(DEC_OPEN, true), 1800); }
}

// minimal markdown → HTML for the spec modal. Security: the
// input is HTML-escaped FIRST, then markdown structure is applied to the
// escaped text — so raw HTML in a spec can never reach the DOM as
// markup. Supports what specs use: headings, fenced code blocks, bold,
// italic, inline code, links (http/https only), bullet/numbered lists,
// pipe tables, horizontal rules.
// A unified diff: tagged diff/patch, or recognisable by its headers.
function isDiff(lang, code) {
  return /^(diff|patch)$/i.test(lang) || /^(diff --git |@@ -\\d)/m.test(code) ||
    (/^--- /m.test(code) && /^\\+\\+\\+ /m.test(code) && /^@@ /m.test(code));
}
// `code` is already HTML-escaped. Rendered like a review page: one block per
// file with +/- counts, hunk headers, old/new line numbers, colored rows.
function diffHtml(code) {
  const files = [];
  let f = null, oldN = 0, newN = 0;
  const start = name => (f = {name, add: 0, del: 0, rows: []}, files.push(f));
  const row = (cls, a, b, sign, text) =>
    `<tr class="${cls}"><td class="n">${a}</td><td class="n">${b}</td><td class="c" data-s="${sign}">${text}</td></tr>`;
  const all = code.split("\\n");
  for (let i = 0; i < all.length; i++) {
    const line = all[i], nextPlus = (all[i + 1] || "").startsWith("+++ ");
    let m;
    if ((m = line.match(/^diff --git a\\/(.*?) b\\/(.*)$/))) { start(m[2]); }
    else if (/^(index |new file|deleted file|old mode|new mode|similarity|rename |Binary )/.test(line)) { if (f) f.rows.push(row("meta", "", "", "", line)); }
    else if (nextPlus && (m = line.match(/^--- (?:a\\/)?(.*)$/)) && !(f && f.hunks && !/^(\\+\\+\\+ )/.test(all[i + 1]))) {
      if (!f || f.hunks) start(m[1]);
    }
    else if (line.startsWith("+++ ") && f && !f.hunks) { const n = line.slice(4).replace(/^b\\//, ""); if (n !== "/dev/null") f.name = n; }
    else if ((m = line.match(/^@@ -(\\d+)(?:,\\d+)? \\+(\\d+)(?:,\\d+)? @@(.*)$/))) {
      if (!f) start("changes");
      f.hunks = true; oldN = +m[1]; newN = +m[2];
      f.rows.push(row("hunk", "…", "…", "", line));
    }
    else if (!f) { continue; }
    else if (line.startsWith("+")) { f.add++; f.rows.push(row("add", "", newN++, "+", line.slice(1))); }
    else if (line.startsWith("-")) { f.del++; f.rows.push(row("del", oldN++, "", "−", line.slice(1))); }
    else if (line.startsWith("\\\\")) { f.rows.push(row("meta", "", "", "", line)); }
    else if (f.hunks) { f.rows.push(row("ctx", oldN++, newN++, "", line.slice(1))); }
  }
  if (!files.length) return `<pre class="code">${code}</pre>`;
  return files.map(x =>
    `<div class="diff"><div class="diff-file" onclick="this.parentNode.classList.toggle('collapsed')">` +
    `<span>${x.name}</span><span class="st"><span class="a">+${x.add}</span> <span class="d">&minus;${x.del}</span></span></div>` +
    `<div class="diff-body diff-scroll"><table>${x.rows.join("")}</table></div></div>`).join("");
}

function md(src) {
  const stash = [];
  let t = esc(src);
  // fenced code blocks first — their content must not be touched again
  t = t.replace(/```([a-zA-Z0-9_-]*)\\n?([\\s\\S]*?)```/g, (_, lang, code) => {
    code = code.replace(/^\\n|\\n$/g, "");
    stash.push(isDiff(lang, code) ? diffHtml(code) : `<pre class="code">${code}</pre>`);
    return `\\u0000${stash.length - 1}\\u0000`;
  });
  const inline = s => s
    .replace(/`([^`]+)`/g, '<code>$1</code>')
    .replace(/\\*\\*([^*]+)\\*\\*/g, '<b>$1</b>')
    .replace(/\\*([^*]+)\\*/g, '<i>$1</i>')
    .replace(/\\[([^\\]]+)\\]\\((https?:\\/\\/[^)\\s]+)\\)/g, '<a href="$2" target="_blank" rel="noopener">$1</a>');
  const lines = t.split("\\n");
  const out = [];
  let list = null, table = null;
  const flush = () => {
    if (list) { out.push(`<${list.tag}${list.start > 1 ? ` start="${list.start}"` : ""}>` + list.items.map(i => `<li>${inline(i)}</li>`).join("") + `</${list.tag}>`); list = null; }
    if (table) {
      out.push('<table class="mdtab">' + table.rows.map((r, ri) =>
        "<tr>" + r.map(c => (ri === 0 ? "<th>" : "<td>") + inline(c) + (ri === 0 ? "</th>" : "</td>")).join("") + "</tr>").join("") + "</table>");
      table = null;
    }
  };
  for (const line of lines) {
    const m = line.match(/^(#{1,4})\\s+(.*)/);
    const cells = line.includes("|") ? line.replace(/^\\s*\\|/, "").replace(/\\|\\s*$/, "").split("|").map(c => c.trim()) : null;
    const quote = line.match(/^\\s*&gt;\\s?(.*)/);
    if (quote) { flush(); out.push(`<blockquote>${inline(quote[1])}</blockquote>`); }
    else if (m) { flush(); out.push(`<h${m[1].length + 1}>${inline(m[2])}</h${m[1].length + 1}>`); }
    else if (/^\\s*\\|\\s*[-:]+/.test(line) && table) { /* separator row, already counted header */ }
    else if (cells && cells.length > 1 && !/^\\s*$/.test(cells.join(""))) { if (!table) table = {rows: []}; table.rows.push(cells); }
    else if (/^\\s*[-*]\\s+/.test(line)) { if (list?.tag !== "ul") { flush(); list = {tag: "ul", items: []}; } list.items.push(line.replace(/^\\s*[-*]\\s+/, "")); }
    else if (/^\\s*\\d+\\.\\s+/.test(line)) { if (list?.tag !== "ol") { flush(); list = {tag: "ol", items: [], start: parseInt(line, 10)}; } list.items.push(line.replace(/^\\s*\\d+\\.\\s+/, "")); }
    else if (/^\\s*(---+|\\*\\*\\*)\\s*$/.test(line)) { flush(); out.push("<hr>"); }
    else if (/^\\s*$/.test(line)) { flush(); }
    else { flush(); out.push(`<p>${inline(line)}</p>`); }
  }
  flush();
  return out.join("\\n").replace(/\\u0000(\\d+)\\u0000/g, (_, i) => stash[+i]);
}

// view the job's spec in the modal; when the agent has raised
// a pending spec:approve request and the job sits at the spec phase, the
// modal also offers Approve / Request changes (feedback note rides on
// the declined decision).
async function viewSpec(ticket) {
  OUTPUT_OPEN = null;
  const r = await fetch("/api/spec/" + ticket);
  if (!r.ok) { showError((await r.text()) || "no spec"); return; }
  const d = await r.json();
  const j = JOBS_BY_TICKET[ticket];
  const pend = decisionsFor(ticket).find(
    x => x.action === "spec:approve" && x.status === "pending");
  let ctl = "";
  if (j?.state?.phase === "spec" && pend) {
    ctl = `<div class="dline" style="margin-top:8px">` +
      `<button onclick="event.stopPropagation(); decide(${pend.id}, 'approved')">Approve spec</button> ` +
      `<button onclick="event.stopPropagation(); document.getElementById('specrc-${jsq(ticket)}').hidden = false">Request changes</button>` +
      `<div id="specrc-${esc(ticket)}" hidden style="margin-top:6px">` +
      `<textarea id="specnote-${esc(ticket)}" placeholder="what should change?"></textarea>` +
      `<button onclick="event.stopPropagation(); decideSpecNote(${pend.id}, '${jsq(ticket)}')">submit feedback</button></div></div>`;
  }
  setModalTitle(ticket, " — spec");
  document.getElementById("modal-body").innerHTML =
    `<div class="mdspec">${md(d.spec)}</div>` + ctl;
  showModal();
}

async function decideSpecNote(id, ticket) {
  const ta = document.getElementById("specnote-" + ticket);
  const note = (ta.value || "").trim();
  if (!note) { showError("describe what should change"); return; }
  await decide(id, "declined", note);
  closeModal();
}

// Per-ticket output: reports and messages rendered, then the activity log.
async function viewOutput(ticket, update) {
  const r = await fetch("/api/output/" + ticket);
  if (!r.ok) { showError((await r.text()) || "no output"); return; }
  const d = await r.json();
  if (update && OUTPUT_OPEN !== ticket) return;  // closed while loading
  if (!update) {
    // built once, so refreshing never wipes what is being typed
    setModalTitle(ticket, ticket === ".project" ? "project chat" : "");
    document.getElementById("modal-body").innerHTML =
      `<div id="out-profile"></div><div id="out-reports"></div><div id="out-chat"></div><div id="out-live"></div>` +
      `<div id="out-asks"></div>` +
      `<textarea id="out-text" rows="3" placeholder="message the agent (⌘/Ctrl+Enter to send)"` +
      ` onkeydown="if (event.key === 'Enter' && (event.metaKey || event.ctrlKey)) sendChat('${jsq(ticket)}')"></textarea>` +
      `<button onclick="sendChat('${jsq(ticket)}')">send</button> ` +
      `<button title="Forget this conversation, so old context is not sent again"` +
      ` onclick="clearChat('${jsq(ticket)}')">new conversation</button> <span id="out-context"></span>`;
    showModal();
  }
  OUTPUT_OPEN = ticket;
  const when = ts => esc((ts || "").replace("T", " ").slice(0, 16));
  const set = (id, html) => {
    const el = document.getElementById(id);
    if (el && el.dataset.html !== html) { el.innerHTML = html; el.dataset.html = html; }
  };
  const p = d.profiles || {allowed: []};
  set("out-profile", p.allowed.length > 1
    ? `<div class="dline">agent profile for this ticket: <select onchange="setProfile('${jsq(ticket)}', this.value)">` +
      p.allowed.map(n => `<option value="${esc(n)}" ${n === p.chosen ? "selected" : ""}>${esc(n)}` +
        `${n === p.default ? " (default)" : ""}</option>`).join("") + `</select></div>` : "");
  let reports = d.entries.slice().reverse().map((e, i) =>
    `<details class="out" ${!d.chat.length && i === d.entries.length - 1 ? "open" : ""}>` +
    `<summary>${esc(e.title)} · ${when(e.ts)} UTC</summary><div class="mdspec">${md(e.text)}</div></details>`).join("");
  if (d.activity.length)
    reports += `<details class="out"><summary>activity</summary>` + d.activity.map(a =>
      `<div class="ev"><span class="ts">${when(a.ts)}</span> ${esc(a.text)}</div>`).join("") + `</details>`;
  set("out-reports", reports);
  set("out-chat", d.chat.map(m =>
    `<div class="chat ${esc(m.role)}"><div class="who">${m.role === "user" ? "you" : esc(m.role)} · ${when(m.ts)}</div>` +
    `<div class="mdspec">${md(m.text)}</div></div>`).join(""));
  set("out-context", d.context ? `<span class="badge ${d.context > 100000 ? "crit" : ""}">` +
    `context ≈ ${Math.round(d.context / 1000)}k tokens${d.context > 100000 ? " — consider a new conversation" : ""}</span>` : "");
  const step = d.activity[0] || {};
  set("out-live", d.running
    ? `<div class="progress"><span class="spin"></span><span>${esc(step.text || "running")}</span></div>` +
      `<div class="live">${d.live.slice(-12).map(l => `<div>${esc(l)}</div>`).join("")}</div>` : "");
  set("out-asks", (d.stopped || []).map(s =>
    `<div class="ask"><span class="badge crit">${s.retryable ? "STOPPED" : "FAILED"}</span> ` +
    `${esc(s.kind)} ${esc(s.value)}${s.description ? ` — ${esc(s.description)}` : ""} ` +
    (s.retryable ? `<button onclick="retryStep('${jsq(ticket)}', '${jsq(s.key)}')">retry</button> ` : "") +
    `<button title="Forget this step; it will not be proposed again" ` +
    `onclick="dismissStep('${jsq(ticket)}', '${jsq(s.key)}')">remove</button>` +
    (s.error ? `<details class="about" open><summary>why it stopped</summary>` +
      `<pre class="code" style="margin:4px 0">${esc(s.error)}</pre></details>` : "") + `</div>`).join("") +
    asksHtml(ticket, DECISIONS, Object.values(JOBS_BY_TICKET)));
}

// Approvals waiting anywhere (a conversation can propose on other tickets),
// plus what is running on those tickets, so a click visibly leads somewhere.
function asksHtml(open, decisions, jobs) {
  const busy = jobs.filter(j => j.running && j.ticket !== open).map(j =>
    `<div class="progress"><span class="spin"></span><span><b>${esc(j.ticket)}</b> ` +
    `${esc(((j.events || []).slice(-1)[0] || {}).text || "running")}</span></div>`).join("");
  return busy + decisions.filter(x => x.status === "pending").map(x => {
    const action = x.action || "";
    const kind = action.startsWith("runner:push:") ? "PUSH to the merge request"
      : action.startsWith("runner:reply:") ? "REPLY to a reviewer"
      : action.startsWith("runner:submit:") ? "PUSH and open merge requests"
      : action.startsWith("runner:newmr-submit:") ? "PUSH and open a NEW merge request"
      : action.startsWith("runner:newmr:") ? "PREPARE a new merge request (nothing is pushed)"
      : action.startsWith("runner:fix:") ? "EDIT locally (nothing is pushed)" : "approve";
    return `<div class="ask"><span class="badge ${kind.startsWith("PUSH") ? "crit" : ""}">${kind}</span> ` +
      `<b>${esc(x.ticket)}</b> — ${esc(x.description || action)}<br>` + aboutHtml(x) +
      `<button onclick="decide(${x.id}, 'approved')">Approve</button> ` +
      `<button onclick="decide(${x.id}, 'declined')">Decline</button>` +
      (kind.startsWith("PUSH")
        ? ` <button onclick="readDiff('${jsq(x.ticket)}')">read the diff</button>` : "") + `</div>`;
  }).join("");
}

// Open the newest fix report (its diff) of a ticket and scroll to it.
async function readDiff(ticket) {
  if (OUTPUT_OPEN !== ticket) await viewOutput(ticket);
  const all = [...document.querySelectorAll("#out-reports details.out")];
  const fixes = all.filter(d => d.querySelector("summary")?.textContent.startsWith("fix"));
  const target = fixes.length ? fixes[fixes.length - 1] : all[all.length - 1];  // newest is last
  if (!target) return;
  target.open = true;
  target.scrollIntoView({block: "start"});
}

// What approving does, in words, for the cards that edit or push.
function aboutHtml(x) {
  const a = x.about;
  if (!a) return "";
  const pre = t => `<pre class="code" style="margin:4px 0">${esc(t)}</pre>`;
  let h = "";
  if (a.kind === "fix") {
    h += `<div><b>What it will do:</b> a builder agent edits the files in this job's local copy of ` +
      `<code>${esc(a.value)}</code> and runs the checks. <b>Nothing is pushed or sent.</b> ` +
      `If it works, a second card asks to push; it replaces the merge request's one commit.</div>`;
    if (a.instructions) h += `<div><b>It is told:</b>${pre(a.instructions)}</div>`;
    else h += `<div>No file edit: only the commit message changes.</div>`;
    if (a.message) h += `<div><b>New commit message:</b>${pre(a.message)}</div>`;
  } else if (a.kind === "push" && a.info) {
    const i = a.info;
    h += `<div><b>Pushing:</b> replaces the merge request's commit <code>${esc(i.was || "?")}</code> ` +
      `with <code>${esc(i.now)}</code> (force-push to <code>${esc(a.value)}</code>). Checks passed locally.</div>`;
    h += `<div><b>Commit message:</b> ${esc(i.subject)}</div>`;
    if (i.asked) h += `<div><b>It was asked to:</b>${pre(i.asked)}</div>`;
    h += `<div><b>Files in this commit, as pushed:</b>${i.files ? pre(i.files) : " (none)"}</div>`;
  }
  return h ? `<details class="about" open><summary>what this does</summary>${h}</details>` : "";
}

function showDefaultProfile(p) {
  const el = document.getElementById("default-profile");
  if (!el || p.allowed.length < 2) return;
  const html = `default profile <select onchange="setDefaultProfile(this.value)">` + p.allowed.map(n =>
    `<option value="${esc(n)}" ${n === p.default ? "selected" : ""}>${esc(n)}</option>`).join("") + `</select>`;
  if (el.dataset.html !== html) { el.innerHTML = html; el.dataset.html = html; }
}
async function setDefaultProfile(profile) {
  const r = await fetch("/api/default-profile", {
    method: "POST", headers: {"Content-Type": "application/json"}, body: JSON.stringify({profile})});
  if (!r.ok) showError((await r.text()) || "could not switch");
}
async function retryStep(ticket, key) {
  const r = await fetch("/api/retry/" + ticket, {
    method: "POST", headers: {"Content-Type": "application/json"}, body: JSON.stringify({key})});
  if (r.ok) setTimeout(refresh, 1000); else showError((await r.text()) || "could not retry");
}
async function dismissStep(ticket, key) {
  const r = await fetch("/api/dismiss/" + ticket, {
    method: "POST", headers: {"Content-Type": "application/json"}, body: JSON.stringify({key})});
  if (r.ok) viewOutput(ticket, true); else showError((await r.text()) || "could not remove");
}
async function startTodo(ticket) {
  if (!await confirmModal(`Start ${ticket}? It fetches the task, updates the tracker per your policy and writes a spec.`)) return;
  askNotifications();
  const r = await fetch("/api/jira-start/" + ticket, {method: "POST"});
  if (!r.ok) showError((await r.text()) || "could not start");
  setTimeout(refresh, 1000);
}
async function researchTask(ticket) {
  if (!await confirmModal(`Research ${ticket}? An agent investigates and writes notes the spec will use.`)) return;
  askNotifications();
  const r = await fetch("/api/research/" + ticket, {method: "POST"});
  if (r.ok) setTimeout(refresh, 1000); else showError((await r.text()) || "could not start");
}

async function setProfile(ticket, profile) {
  const r = await fetch("/api/profile/" + ticket, {
    method: "POST", headers: {"Content-Type": "application/json"},
    body: JSON.stringify({profile})
  });
  if (!r.ok) showError((await r.text()) || "could not switch");
  viewOutput(ticket, true);
}

async function startWork(ticket) {
  if (!await confirmModal(`Start headless work on ${ticket}? It continues from the current phase.`)) return;
  askNotifications();
  const r = await fetch("/api/start/" + ticket, {method: "POST"});
  if (r.ok) setTimeout(refresh, 1000); else showError((await r.text()) || "could not start");
}

async function follow(ticket, repo, wanted) {
  if (!wanted && !await confirmModal(`Stop following ${repo}? The factory ignores its CI and comments. The merge request itself is not touched.`)) return;
  const r = await fetch("/api/follow/" + ticket, {
    method: "POST", headers: {"Content-Type": "application/json"},
    body: JSON.stringify({repo, follow: wanted})});
  if (!r.ok) { showError((await r.text()) || "could not change"); return; }
  refresh();
}

async function clearChat(ticket) {
  if (!await confirmModal("Start a new conversation? The agent forgets this one. The job's spec, reports and files stay.")) return;
  const r = await fetch("/api/chat-clear/" + ticket, {method: "POST"});
  if (!r.ok) { showError((await r.text()) || "could not clear"); return; }
  viewOutput(ticket, true);
}

async function sendChat(ticket) {
  const box = document.getElementById("out-text");
  const text = box.value.trim();
  if (!text) return;
  askNotifications();
  const r = await fetch("/api/chat/" + ticket, {
    method: "POST", headers: {"Content-Type": "application/json"},
    body: JSON.stringify({text})
  });
  if (!r.ok) { showError((await r.text()) || "could not send"); return; }
  box.value = "";
  await viewOutput(ticket, true);
  setTimeout(refresh, 1000);
}

// RCA button — confirm, then start an analysis.
async function requestRca(ticket, job) {
  if (!await confirmModal(`Request RCA for ${job} on ${ticket}?\\n` +
               "It downloads the build's logs (Zuul: can be ~1 GB, kerberos needed)."))
    return;
  askNotifications();
  const r = await fetch("/api/rca/" + ticket, {
    method: "POST", headers: {"Content-Type": "application/json"},
    body: JSON.stringify({job})
  });
  if (r.ok) { notify(`${ticket}: RCA started for ${job}`); setTimeout(refresh, 1000); }
  else showError((await r.text()) || "rca request failed");
}

async function viewRca(ticket) {
  OUTPUT_OPEN = null;
  const r = await fetch("/api/rca/" + ticket);
  if (!r.ok) { showError((await r.text()) || "no report"); return; }
  const d = await r.json();
  setModalTitle(ticket, " — RCA");
  document.getElementById("modal-body").innerHTML =
    `<div class="mdspec">${md(d.report)}</div>`;
  showModal();
}

async function viewBuildRcas() {
  OUTPUT_OPEN = null; DEC_OPEN = null; LESSONS_OPEN = false; AGENTS_OPEN = false;
  const r = await fetch("/api/build-rcas");
  const d = r.ok ? await r.json() : {builds: []};
  const when = ts => esc((ts || "").replace("T", " ").slice(0, 16));
  setModalTitle(".project", "RCA of a build");
  document.getElementById("modal-body").innerHTML =
    `<div class="dline">Paste a build link. It downloads the build's logs (Zuul: can be ~1 GB, kerberos needed) and writes a report here.</div>` +
    `<div class="dline"><input id="rca-url" type="url" placeholder="https://..." style="width:70%"> ` +
    `<button onclick="requestBuildRca()">Run RCA</button></div>` +
    `<div id="rca-status" class="live">${rcaStatusHtml(d)}</div>` +
    (d.builds.length ? `<h3>Earlier builds</h3>` + d.builds.map(b =>
      `<div class="dline"><span class="ts">${when(new Date(b.mtime * 1000).toISOString())}</span> <b>${esc(b.id)}</b> ` +
      (b.has_report ? `<button onclick="viewBuildRca('${jsq(b.id)}')">view report</button> ` :
       `<span class="pill muted">no report yet</span> `) +
      (b.logs_bytes > 0 ? `<button onclick="cleanBuildRca('${jsq(b.id)}', ${b.logs_bytes})">delete (${(b.logs_bytes / 1048576).toFixed(0)} MB)</button>` :
       `<button onclick="cleanBuildRca('${jsq(b.id)}', 0)">delete</button>`) + `</div>`).join("") : "");
  showModal();
}
function rcaStatusHtml(d) {
  const st = d.status || {};
  const ago = ts => esc((ts || "").replace("T", " ").slice(5, 19));
  let h = "";
  if (st.running) {
    h += `<div><span class="pill warn">running</span> the agent is working on a build: downloading logs, then analyzing (can take several minutes)</div>`;
    h += (st.events || []).map(e => `<div>${ago(e.ts)} ${esc(e.text)}</div>`).join("");
    h += (st.live || []).map(l => `<div>${esc(l)}</div>`).join("");
  } else if (st.log && (!d.builds.length || st.log_ts > d.builds[0].mtime)) {
    h += `<div><span class="pill crit">last run stopped</span></div><div>${esc(st.log)}</div>`;
  } else {
    h += `<div><span class="pill muted">idle</span> nothing running</div>`;
  }
  return h;
}
let rcaPoll = setInterval(async () => {
  const el = document.getElementById("rca-status");
  if (!el || document.getElementById("modal").hidden) return;
  const r = await fetch("/api/build-rcas");
  if (!r.ok) return;
  const d = await r.json();
  const h = rcaStatusHtml(d);
  if (el.dataset.h !== h) { el.innerHTML = h; el.dataset.h = h; }
}, 3000);
async function cleanBuildRca(id, bytes) {
  if (!await confirmModal(`Delete the RCA of ${id}?\nThe report and its downloaded logs (${(bytes / 1048576).toFixed(0)} MB) are both removed.`)) return;
  const r = await fetch("/api/build-rca-clean", {
    method: "POST", headers: {"Content-Type": "application/json"}, body: JSON.stringify({id})});
  if (!r.ok) { flash((await r.text()).replace(/^"|"$/g, "") || "delete failed", true); return; }
  flash("RCA deleted");
  viewBuildRcas();
}
async function requestBuildRca() {
  const url = document.getElementById("rca-url").value.trim();
  if (!url) return;
  askNotifications();
  const r = await fetch("/api/build-rca", {
    method: "POST", headers: {"Content-Type": "application/json"}, body: JSON.stringify({url})});
  if (!r.ok) { flash((await r.text()).replace(/^"|"$/g, "") || "rca request failed", true); return; }
  flash("RCA started");
  viewBuildRcas();
}
async function viewBuildRca(id) {
  const r = await fetch("/api/build-rcas?id=" + encodeURIComponent(id));
  if (!r.ok) { flash((await r.text()) || "no report", true); return; }
  const d = await r.json();
  setModalTitle(".project", " RCA — " + id);
  document.getElementById("modal-body").innerHTML =
    `<div class="mdspec">${md(d.report)}</div><div class="dline"><button onclick="viewBuildRcas()">&larr; back</button></div>`;
  showModal();
}

async function cleanRca(ticket) {
  if (!await confirmModal(`Delete all downloaded RCA logs for ${ticket}?`)) return;
  const r = await fetch("/api/rca-clean/" + ticket, {method: "POST"});
  if (r.ok) refresh(); else showError((await r.text()) || "delete failed");
}

// check buttons — confirm, then check one job, or every job.
async function requestCheck(ticket) {
  if (!await confirmModal(`Check ${ticket}?`)) return;
  askNotifications();
  const r = await fetch("/api/check/" + ticket, {method: "POST"});
  if (r.ok) { notify(`${ticket}: check started`); setTimeout(refresh, 1000); }
  else showError((await r.text()) || "check request failed");
}
async function requestCheckAll() {
  if (Object.keys(JOBS_BY_TICKET).length === 0) { showError("no job tickets to check"); return; }
  if (!await confirmModal("Check all jobs with a merge request?")) return;
  askNotifications();
  const r = await fetch("/api/check-all", {method: "POST"});
  if (r.ok) { notify(`checks started: ${(await r.json()).checked.join(", ")}`); setTimeout(refresh, 1000); }
  else showError((await r.text()) || "check-all request failed");
}

function render(jobs) {
  JOBS_BY_TICKET = Object.fromEntries(jobs.map(j => [j.ticket, j]));
  JIRA_TODO = new Set(TODO_TICKETS.map(t => t.ticket));
  const board = document.getElementById("board");
  const byCol = {};
  for (const j of jobs) (byCol[columnOf(j)] ??= []).push(j);
  board.innerHTML = COLS.map(([key, title]) => {
    const jobCards = (byCol[key] || []);
    const extra = (key === "todo") ? TODO_TICKETS.map(jiraCardHtml).join("") : "";
    const count = jobCards.length + ((key === "todo") ? TODO_TICKETS.length : 0);
    const droppable = ["failed", "jira-refine"].includes(key) ? "" : ' draggable="true" data-col="' + key + '"';
    return `<div class="col"${droppable} id="col-${key}">
      <div class="colhead"><span class="t">${title}</span><span class="c">${count}</span></div>
      ${jobCards.length ? jobCards.map(j => {
        const att = columnOf(j) === "failed" || ["needs-human", "changes-requested"].includes(j.state?.phase);
        return `<div class="card ${att ? "attention" : ""} ${openCard === j.ticket ? "open" : ""}"
             draggable="true" data-ticket="${esc(j.ticket)}" id="card-${esc(j.ticket)}">
          <div><a class="ticket" href="${jiraUrl(j.ticket)}" target="_blank" rel="noopener"
                 onclick="event.stopPropagation()">${esc(j.ticket)}</a> ${pill(j.state?.phase || "?")}
            <button class="chk-btn" title="Check this job's merge requests and CI"
                    onclick="event.stopPropagation(); requestCheck('${jsq(j.ticket)}')">check</button>
            ${["fetch", "scoping", "spec", "needs-refinement", "build", "review", "needs-human"].includes(j.state?.phase)
              && !j.running && !(j.state?.repos || []).some(r => r.mr)
              ? `<button class="chk-btn" title="Investigate before speccing"
                   onclick="event.stopPropagation(); researchTask('${jsq(j.ticket)}')">research</button>
                 <button class="chk-btn" title="Start or resume headless work on this ticket"
                   onclick="event.stopPropagation(); startWork('${jsq(j.ticket)}')">start</button>` : ""}
            <button class="chk-btn out-btn" title="Talk to the agent and read what it did"
                    onclick="event.stopPropagation(); viewOutput('${jsq(j.ticket)}')">chat</button></div>
          ${j.summary ? `<div class="sum">${esc(j.summary)}</div>` : ""}
          <div class="meta">${esc((j.state?.repos || []).map(r => r.name).join(", ") || "—")}</div>
          ${j.assigned === undefined ? "" : assigneeHtml(j.assignee, j.assigned)}
          ${j.running ? progressHtml(j) : ""}
          <div class="badges">${cardBadges(j)}</div>
          <div class="detail">${detailHtml(j)}</div>
        </div>`;
      }).join("") : ""}${extra || (count ? "" : `<div class="empty">empty${key === "todo" && TODO_RULE ? " &mdash; " + esc(TODO_RULE) : ""}</div>`)}
    </div>`;
  }).join("");
  wire();
}

function wire() {
  document.querySelectorAll(".card").forEach(c => {
    c.addEventListener("click", e => {
      if (e.target.closest("textarea, button, a")) return;
      const t = c.dataset.ticket;
      openCard = openCard === t ? null : t;
      document.querySelectorAll(".card").forEach(x => x.classList.remove("open"));
      if (openCard) c.classList.add("open");
    });
    c.addEventListener("dragstart", e => {
      e.dataTransfer.setData("text/plain", c.dataset.ticket);
      c.classList.add("dragging");
    });
    c.addEventListener("dragend", () => c.classList.remove("dragging"));
  });
  document.querySelectorAll(".col[draggable]").forEach(col => {
    col.addEventListener("dragover", e => { e.preventDefault(); col.classList.add("dragover"); });
    col.addEventListener("dragleave", () => col.classList.remove("dragover"));
    col.addEventListener("drop", async e => {
      e.preventDefault(); col.classList.remove("dragover");
      const ticket = e.dataTransfer.getData("text/plain");
      const target = col.dataset.col;
      // dropping a waiting task's card starts the job instead of
      // moving a phase — it has no job to move yet.
      // A ticket that gained a job since the last poll is a regular card.
      if (JIRA_TODO.has(ticket) && !JOBS_BY_TICKET[ticket]) {
        const r = await fetch("/api/jira-start/" + ticket, {method: "POST"});
        if (r.ok) refresh(); else showError((await r.text()) || "start failed");
        return;
      }
      const phase = {todo: "spec", progress: "build", review: "review",
                     pending: "submitted", done: "done"}[target];
      if (!phase) return;
      const r = await fetch("/api/phase/" + ticket, {
        method: "POST", headers: {"Content-Type": "application/json"},
        body: JSON.stringify({phase})
      });
      if (r.ok) refresh(); else showError((await r.text()) || "phase change failed");
    });
  });
}

async function saveAnswers(ticket) {
  const answers = {};
  document.querySelectorAll(`#modal textarea[data-qid]`).forEach(t => {
    answers[t.dataset.qid] = t.value;
  });
  const msg = document.getElementById("msg-" + ticket);
  msg.className = "msg";
  msg.textContent = "saving…";
  const r = await fetch("/api/answers/" + ticket, {
    method: "POST", headers: {"Content-Type": "application/json"},
    body: JSON.stringify({answers})
  });
  if (r.ok) { msg.textContent = "saved — job resumed"; closeModal(); refresh(); }
  else {
    msg.className = "msg err";
    msg.textContent = await r.text();
  }
}

document.addEventListener("keydown", e => { if (e.key === "Escape") closeModal(); });

document.getElementById("check-all").addEventListener("click", requestCheckAll);
document.getElementById("project-chat").addEventListener("click", () => viewOutput(".project"));
document.getElementById("update-repos").addEventListener("click", async e => {
  const b = e.target;
  b.disabled = true; b.textContent = "refreshing repos…";
  try {
    const r = await fetch("/api/update-repos", {method: "POST"});
    const j = await r.json();
    flash((j.output || "repos are up to date").trim(), !j.ok);
  } catch (err) { showError("update failed: " + err); }
  b.disabled = false; b.textContent = "refresh repos";
  refresh();
});
document.getElementById("refresh").addEventListener("click", async e => {
  const b = e.target;
  b.disabled = true; b.textContent = "refreshing…";
  try {
    const r = await fetch("/api/refresh", {method: "POST"});
    const j = await r.json();
    if (j.status === "already running") flash("a refresh is already running");
    else {
      const said = [`${j.checked} job${j.checked === 1 ? "" : "s"} with an open merge request checked`,
        j.waiting === null ? "waiting tasks: could not read" : `${j.waiting} waiting task${j.waiting === 1 ? "" : "s"}`];
      if ((j.errors || []).length) showError(said.join(" · ") + "\\n" + j.errors.join("\\n"));
      else flash(said.join(" · "));
    }
  } catch (err) { showError("refresh failed: " + err); }
  b.disabled = false; b.textContent = "refresh status";
  refresh();
});

// Progress: what a running job is doing, for how long, and a notice when it ends.
let RUNNING = new Set(), lastPoll = 0, OUTPUT_OPEN = null;

const lastStep = j => (j.events || []).slice(-1)[0] || {};
const elapsed = (ts, now) => {
  const s = Math.max(0, Math.floor((now - Date.parse(ts)) / 1000)) || 0;
  return s < 60 ? `${s}s` : `${Math.floor(s / 60)}m ${String(s % 60).padStart(2, "0")}s`;
};
function progressHtml(j) {
  const step = lastStep(j);
  return `<div class="progress"><span class="spin"></span><span>${esc(step.text || "running")} ` +
    `<span class="elapsed" data-since="${esc(step.ts || "")}">${elapsed(step.ts, Date.now())}</span></span></div>`;
}
// Jobs that were running at the last poll and are not any more.
function finishedNotices(before, jobs, decisions) {
  const quiet = j => (lastStep(j).text || "").startsWith("check: nothing new");
  return jobs.filter(j => before.has(j.ticket) && !j.running && !quiet(j)).map(j => {
    const waiting = decisions.some(d => d.ticket === j.ticket && d.status === "pending");
    return `${j.ticket}: ${lastStep(j).text || "finished"}` + (waiting ? " (approval waiting)" : "");
  });
}
function notify(text) {
  const t = document.createElement("div");
  t.className = "toast";
  t.textContent = text + "  ✕";
  t.onclick = () => t.remove();  // stays until dismissed
  document.getElementById("toasts").appendChild(t);
  if (window.Notification && Notification.permission === "granted")
    new Notification("software-factory", {body: text});
}
function askNotifications() {
  if (window.Notification && Notification.permission === "default") Notification.requestPermission();
}
const typing = () => [...document.querySelectorAll("#board textarea")].some(
  t => t === document.activeElement || t.value);
function tick() {
  const now = Date.now();
  document.querySelectorAll(".elapsed").forEach(e => { e.textContent = elapsed(e.dataset.since, now); });
  if (now - lastPoll >= (RUNNING.size ? 3000 : 15000)) refresh();
}

let SEEN_REFRESH = null;
// "refreshing…" while the board looks at its tasks (also the first time, right after it starts), then
// when it last did; an error from a refresh nobody clicked shows once as a toast
function showRefreshState(r) {
  const out = document.getElementById("refresh-state");
  if (r.running) out.textContent = "refreshing…";
  else if (r.at) out.textContent = "refreshed " + new Date(r.at).toLocaleTimeString([], {hour: "2-digit", minute: "2-digit"})
    + (r.waiting === null || r.waiting === undefined ? "" : " · " + r.waiting + " waiting");
  else out.textContent = "";
  if (!r.running && r.at && r.at !== SEEN_REFRESH) {
    SEEN_REFRESH = r.at;
    if (r.by === "timer" && (r.errors || []).length) showError("refresh: " + r.errors.join("\\n"));
  }
}

async function refresh() {
  lastPoll = Date.now();
  const data = await (await fetch("/api/jobs")).json();
  DECISIONS = data.decisions || [];
  LESSONS_PENDING = data.lessons_pending || 0;
  document.getElementById("lessons-n").innerHTML = LESSONS_PENDING ? ` <span class="pill warn">${LESSONS_PENDING}</span>` : "";
  if (LESSONS_OPEN) viewLessons(true);
  if (AGENTS_OPEN) viewAgents(true);
  TODO_TICKETS = data.todo_tickets || [];
  TASK_URL = data.task_url || "";
  TODO_RULE = data.todo_rule || "";
  showRefreshState(data.refresh || {});
  showDefaultProfile(data.profiles || {allowed: []});
  finishedNotices(RUNNING, data.jobs, DECISIONS).forEach(notify);
  RUNNING = new Set(data.jobs.filter(j => j.running).map(j => j.ticket));
  document.title = (RUNNING.size ? `(${RUNNING.size} running) ` : "") + "software-factory board";
  if (!typing()) render(data.jobs);  // never wipe what is being typed
  // keep an open ticket window current (only changed parts are redrawn)
  if (OUTPUT_OPEN) viewOutput(OUTPUT_OPEN, true);
}

refresh();
setInterval(tick, 1000);
</script>
</body>
</html>
"""
# the yes/no question is a modal of our own, shared with the hub, never a browser dialog
PAGE = PAGE.replace("</style>", confirm_modal.CSS + "</style>", 1).replace(
    "<script>\n// Close on a click", "<script>" + confirm_modal.JS + "\n// Close on a click", 1)


class Handler(BaseHTTPRequestHandler):
    def log_message(self, fmt, *args):
        pass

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
            html = PAGE.replace("__COLUMNS__", json.dumps(
                [[k, t, p] for k, t, p in COLUMNS]))
            # grid tracks must equal the column count.
            html = html.replace("__NCOLS__", str(len(COLUMNS)))
            body = html.encode()
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
        elif self.path == "/api/jobs":
            jobs = load_jobs()
            self._json(200, {"jobs": jobs, "messages": load_messages(),
                             "decisions": load_decisions(),
                             "lessons_pending": lessons.pending_count(),
                             "todo_tickets": load_todo_tickets(
                                 {j["ticket"] for j in jobs}),
                             "task_url": tracker.url_template(task_settings()),
                             "todo_rule": todo_rule(),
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
        length = int(self.headers.get("Content-Length") or 0)
        try:
            payload = json.loads(self.rfile.read(length) or b"{}")
        except json.JSONDecodeError:
            return self._json(400, {"error": "invalid JSON"})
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
            try:
                jobstate.advance(ticket, phase, "moved on the board")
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
                    subprocess.Popen([str(ENGINE_DIR / "bin/factory"), "apply", d["ticket"]],
                                     stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                                     stderr=subprocess.DEVNULL, start_new_session=True)
            return self._json(200, {"ok": True})
        if self.path.startswith("/api/jira-start/"):
            # A waiting task dragged to a column, or its start button.
            ticket = self.path.rsplit("/", 1)[-1]
            if not tracker.valid_id(task_settings(), ticket):
                return self._json(400, "not a task id of this project's tracker")
            todos = load_todo_tickets({})  # raw cache, no job dedup
            if not any(t.get("ticket") == ticket for t in todos):
                return self._json(400, "ticket is not in the todo list")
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
