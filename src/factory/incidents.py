#!/usr/bin/env python3
"""Incident ledger: one JSON line per thing that went wrong or was corrected.

jobs/.incidents.jsonl is the raw material for learning (a later step reads
it). Recording must never break the step that records, so every failure
here is swallowed.

Usage:
  incidents.py from-decision <id>    # record a declined decision (`factory decide` does this)
  incidents.py backfill              # import earlier declined decisions and failed steps
"""
import fcntl
import hashlib
import json
import os
import secrets
import subprocess
import sys
import time
from pathlib import Path

from factory.core import decisions as board

ENGINE = Path(__file__).resolve().parents[2]
LEDGER = ".incidents.jsonl"
EVIDENCE_MAX = 2000

# which agent a decision on `runner:<kind>:...` is about
AGENT_OF_ACTION = {"fix": "fix", "push": "fix", "newmr": "fix", "newmr-submit": "fix",
                   "build": "build", "submit": "build", "reply": "fix", "comment": "chat",
                   "bug": "chat"}


def _jobs_dir():
    from factory.core import paths
    base = paths.factory_dir()
    return Path(os.environ.get("JOBS_DIR") or base / "jobs")


def record(jobs_dir, ticket, agent, signal, evidence="", step="", rec_id=None, ts=None):
    """Append one incident. `jobs_dir` is the folder holding the ledger."""
    try:
        rec = {"id": rec_id or time.strftime("%Y%m%dT%H%M%SZ", time.gmtime()) + "-" + secrets.token_hex(4),
               "ts": ts or time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
               "ticket": ticket, "agent": agent, "step": step, "signal": signal,
               "evidence": str(evidence or "")[:EVIDENCE_MAX]}
        path = Path(jobs_dir) / LEDGER
        path.parent.mkdir(parents=True, exist_ok=True)
        with open(path, "a") as f:
            fcntl.flock(f, fcntl.LOCK_EX)
            f.write(json.dumps(rec) + "\n")
        return rec
    except Exception:
        return None


def record_for_job(job, agent, signal, evidence="", step=""):
    """The ledger sits next to the job folders."""
    return record(Path(job).parent, Path(job).name, agent, signal, evidence, step)


def read(jobs_dir=None):
    path = Path(jobs_dir or _jobs_dir()) / LEDGER
    out = []
    try:
        for line in path.read_text().splitlines():
            try:
                out.append(json.loads(line))
            except ValueError:
                pass
    except OSError:
        pass
    return out


def agent_of_kind(kind):
    return AGENT_OF_ACTION.get(kind, kind)


def agent_of(action):
    """`runner:fix:repo:stamp` -> fix; `spec:approve` -> spec; else the action name."""
    parts = (action or "").split(":")
    if parts[0] == "runner" and len(parts) > 1:
        return agent_of_kind(parts[1])
    return agent_of_kind(parts[0]) if parts[0] else "unknown"  # push:... is the fix agent's, spec:... the spec's


def from_decision(decision_id):
    d = next((x for x in board.all_decisions() if x.get("id") == int(decision_id)), None)
    if not d or d.get("status") != "declined":
        return None
    evidence = d.get("description") or ""
    if d.get("note"):
        evidence = f"{evidence}\n\nowner's note: {d['note']}"
    return record(_jobs_dir(), d.get("ticket", ""), agent_of(d.get("action")), "declined",
                  evidence, step=d.get("action", ""))


def classify(error):
    """The signal a recorded step error stands for."""
    if "changed nothing" in error:
        return "no-edit"
    if "checks still fail" in error:
        return "checks-failed"
    if "which the checks execute" in error:
        return "risky-edit"
    return ""


def backfill(jobs_dir=None):
    """Import what happened before the ledger existed: declined decisions and
    steps that stopped or were dismissed with an error. Safe to repeat: each
    imported incident has a fixed id, and one the ledger already holds from a
    live record is not imported again. Returns how many were added."""
    d = Path(jobs_dir or _jobs_dir())
    d.mkdir(parents=True, exist_ok=True)
    with open(d / ".incidents.lock", "w") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        return _backfill(d)


def _backfill(d):
    existing = read(d)
    have = {i.get("id") for i in existing}
    live = [i for i in existing if not str(i.get("id", "")).startswith("bf-")]
    added = 0

    def seen(ticket, step, error):
        return any(i.get("ticket") == ticket and (i.get("step") == step or (
            error and str(i.get("evidence", ""))[:200] == error[:200])) for i in live)

    def put(rec_id, ticket, agent, signal, evidence, step, ts, error=""):
        nonlocal added
        if rec_id in have or seen(ticket, step, error):
            return
        if record(d, ticket, agent, signal, evidence, step, rec_id=rec_id, ts=ts):
            have.add(rec_id)
            added += 1

    try:
        lines = (d / ".decisions.json").read_text().splitlines()
    except OSError:
        lines = []
    for line in lines:
        try:
            dec = json.loads(line)
        except ValueError:
            continue
        if dec.get("status") != "declined":
            continue
        evidence = dec.get("description") or ""
        if dec.get("note"):
            evidence += f"\n\nowner's note: {dec['note']}"
        put(f"bf-d{dec.get('id')}", dec.get("ticket", ""), agent_of(dec.get("action")), "declined",
            evidence, dec.get("action", ""), dec.get("decided_at") or dec.get("raised_at"))
    for path in sorted(d.glob("*/actions.json")):
        try:
            data = json.loads(path.read_text())
        except (OSError, ValueError):
            continue
        for key, a in data.items():
            if a.get("status") in ("dismissed", "stopped", "failed") and a.get("error"):
                signal = classify(a["error"]) or ("dismissed" if a["status"] == "dismissed" else "step-failed")
                put(f"bf-a-{path.parent.name}-{hashlib.sha1(key.encode()).hexdigest()[:8]}",
                    path.parent.name, agent_of_kind(a.get("kind", "")), signal, a["error"], key, None, a["error"])
    return added


def ensure_backfilled(jobs_dir=None):
    """Import earlier history once, the first time something reads the ledger."""
    d = Path(jobs_dir or _jobs_dir())
    marker = d / ".incidents.backfilled"
    if not marker.exists():
        try:
            backfill(d)  # locked: two first readers do not both import
            marker.write_text(time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()) + "\n")
        except Exception:
            pass


def main(argv):
    if argv == ["backfill"]:
        print(f"{backfill()} incidents imported")
        return
    if len(argv) == 2 and argv[0] == "from-decision":
        try:
            from_decision(argv[1])
        except Exception:
            pass
        return
    sys.exit(__doc__)


if __name__ == "__main__":
    main(sys.argv[1:])
