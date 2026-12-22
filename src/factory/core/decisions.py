"""Approval requests and board notes. Ported from bin/dash.sh.

The owner decides on the board; an agent only raises requests. `decide` is
the owner's action: see `factory decide` for the guard that keeps an agent
from calling it.
"""
import time

from factory.core import paths
from factory.core.clock import now
from factory.core.jsonio import append_jsonl, read_jsonl
from factory.core.locks import dir_lock
from factory.core import state
from factory.errors import FactoryError

VERDICTS = ("approved", "declined")


def _file():
    return paths.jobs_dir() / ".decisions.json"


def _lock():
    return dir_lock(paths.jobs_dir(), ".decisions-lock", busy="decisions lock busy")


def note(ticket, text):
    """One line on a job's activity feed."""
    if not state.exists(ticket):  # a note for a missing job would never show
        raise FactoryError(f"no such job: {ticket}")
    append_jsonl(paths.job_dir(ticket) / "events.jsonl", {"ts": now(), "text": text})


def message(text, job=""):
    """A line on the global feed above the board."""
    append_jsonl(paths.jobs_dir() / ".messages.jsonl", {"ts": now(), "job": job, "text": text})


def all_decisions():
    return read_jsonl(_file())


REVIEW_STALE = 45 * 60      # a reviewer that has not answered after this long (its run was killed) no longer holds the card


def is_reviewing(d):
    """The spec reviewer is reading this spec: it is not waiting for the owner, and the owner cannot decide it."""
    since = d.get("reviewing_since")
    return d.get("status") == "pending" and isinstance(since, (int, float)) and time.time() - since < REVIEW_STALE


def pending():
    return [d for d in all_decisions() if d.get("status") == "pending" and not is_reviewing(d)]


def set_reviewing(decision_id, on):
    """Mark a pending decision as being read by the reviewer (or free it again)."""
    with _lock():
        records = all_decisions()
        for d in records:
            if d.get("id") == decision_id:
                if on:
                    d["reviewing_since"] = time.time()
                else:
                    d.pop("reviewing_since", None)
        _write_all(records)


def request(ticket, action, description):
    """Raise a pending decision for the owner. Returns its id."""
    if not state.exists(ticket):
        raise FactoryError(f"no such job: {ticket}")
    with _lock():
        ids = [d["id"] for d in all_decisions() if isinstance(d.get("id"), int)]
        new_id = (ids[-1] if ids else 0) + 1
        append_jsonl(_file(), {"id": new_id, "ticket": ticket, "action": action,
                               "description": description, "status": "pending",
                               "raised_at": now(), "decided_at": None})
    return new_id


def attach(decision_id, field, text):
    """Add a line of context to a decision (a pending one keeps waiting for the owner)."""
    with _lock():
        records = all_decisions()
        for d in records:
            if d.get("id") == decision_id:
                d[field] = text
        _write_all(records)


def decide(decision_id, verdict, note_text="", by=""):
    """Record the owner's verdict on a pending decision. `by` names an agent the owner switched on to decide
    for them (the spec reviewer): it is kept on the record and shown, and its declines are no owner lesson."""
    if verdict not in VERDICTS:
        raise FactoryError("verdict must be approved or declined")
    with _lock():
        records = all_decisions()
        match = [d for d in records if d.get("id") == decision_id]
        if not match:
            raise FactoryError(f"no such decision: {decision_id}")
        if match[0].get("status") != "pending":
            raise FactoryError(f"decision {decision_id} is not pending")
        if match[0].get("action") == "spec:approve" and verdict == "declined" and not (note_text or "").strip():
            raise FactoryError("describe what should change: a spec cannot be declined without a text")
        if not by and is_reviewing(match[0]):
            raise FactoryError("the spec reviewer is still reading this spec: wait for its verdict, then decide")
        for d in records:
            if d.get("id") == decision_id:
                d["status"], d["decided_at"] = verdict, now()
                if note_text:
                    d["note"] = note_text
                if by:
                    d["decided_by"] = by
        _write_all(records)
    if verdict == "declined" and not by:  # a lesson for later; never blocks the decision
        try:
            from factory import incidents
            incidents.from_decision(decision_id)
        except Exception:
            pass


def _write_all(records):
    import json
    import os
    tmp = str(_file()) + ".tmp"
    with open(tmp, "w") as f:
        for d in records:
            f.write(json.dumps(d, ensure_ascii=False, separators=(",", ":")) + "\n")
    os.replace(tmp, _file())
