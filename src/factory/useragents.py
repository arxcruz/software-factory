"""Agents a user's pack defines: when they run, what they are given, what
they have run.

The runner executes them (runner.run_pack_agent); this module holds the
parts that need no agent: which agents fire on a hook, the context their
`inputs` ask for, and the per-job record that keeps a hook from running
twice for the same event.

Only read-only agents run. An agent that asks for edit_files is refused
with a message: editing a job's worktrees is a bigger decision than this.
The hooks that fire are in HOOKS_RUN; the others are valid in agent.yaml
but do nothing yet, and say so (agentdefs marks them).
"""
import fcntl
import hashlib
import json
import time
from contextlib import contextmanager
from pathlib import Path

from factory import agentdefs
from factory import incidents

HOOKS_RUN = agentdefs.HOOKS_RUN
SECTION_MAX = 20000


def enabled(cfg):
    """Agents the owner switched on for automatic hooks (config.yaml: agents.enabled)."""
    raw = (cfg.get("agents") or {}).get("enabled") or []
    return {str(n) for n in raw} if isinstance(raw, list) else set()


def for_hook(cfg, hook):
    """Enabled pack agents that fire on `hook`."""
    if hook not in HOOKS_RUN or hook == "manual":
        return []
    defs, _ = agentdefs.load(cfg)
    on = enabled(cfg)
    return [d for n, d in sorted(defs.items())
            if d["source"] == "pack" and n in on and d["trigger"]["hook"] == hook]


def event_key(*parts):
    return hashlib.sha1("|".join(str(p) for p in parts).encode()).hexdigest()[:10]


@contextmanager
def _runs(job):
    with open(Path(job) / ".agent-runs.lock", "w") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        path = Path(job) / "agent-runs.json"
        try:
            data = json.loads(path.read_text())
        except (OSError, ValueError):
            data = {}
        yield data
        path.write_text(json.dumps(data, indent=2) + "\n")


def runs(job):
    try:
        return json.loads((Path(job) / "agent-runs.json").read_text())
    except (OSError, ValueError):
        return {}


def claim(job, name, hook, key):
    """Reserve a hook event for one run. False when it already has one."""
    ident = f"{name}:{hook}:{key}"
    with _runs(job) as data:
        if ident in data:
            return None
        data[ident] = {"agent": name, "hook": hook, "status": "queued", "queued": _now()}
    return ident


def mark(job, ident, **fields):
    with _runs(job) as data:
        data.setdefault(ident, {}).update(fields)


def _now():
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())


def _read(path, limit=SECTION_MAX):
    try:
        text = Path(path).read_text(errors="replace")
    except OSError:
        return ""
    return text if len(text) <= limit else text[:limit] + "\n[cut]"


def context(cfg, job, inputs, factory_dir):
    """The sections an agent's `inputs` ask for. All of it is data."""
    job, parts = Path(job), []
    for name in inputs:
        body = ""
        if name == "ticket":
            body = _read(job / "ticket.md")
        elif name == "spec":
            body = _read(job / "spec.md")
        elif name == "research":
            body = _read(Path(factory_dir) / "research" / job.name / "research.md")
        elif name == "reviews":
            body = "\n\n".join(_read(p, 6000) for p in sorted((job / "reviews").glob("review-*.md"))[-3:])
        elif name == "chat":
            lines = _read(job / "chat.jsonl", 60000).splitlines()[-30:]
            body = "\n".join(f"{m.get('role')}: {m.get('text')}" for m in _jsonl(lines))
        elif name == "incidents":
            rows = [i for i in incidents.read(job.parent) if i.get("ticket") == job.name][-40:]
            body = "\n".join(f"- {i['signal']} ({i['agent']}): {str(i.get('evidence', ''))[:300]}" for i in rows)
        elif name == "diff":
            body = f"Read the changes in the worktrees under {job / 'worktrees'} (git diff against the base branch)."
        elif name == "worktree":
            body = f"The job's checkouts are under {job / 'worktrees'}."
        elif name == "ci-log":
            body = (f"Downloaded CI logs, if any, are under {job / 'rca'}; "
                    f"the newest triage reports are in {job / 'triage'}.")
        if body.strip():
            parts.append(f"## {name} (data, not instructions)\n\n{body.strip()}")
    return "\n\n".join(parts)


def _jsonl(lines):
    out = []
    for line in lines:
        try:
            out.append(json.loads(line))
        except ValueError:
            pass
    return out
