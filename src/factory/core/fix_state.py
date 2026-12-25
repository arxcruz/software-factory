"""What a fix leaves behind between steps, kept per job and per repository.

Two things, each in a file of its own under the job's `fixes/` folder, never in runner.json (check()
loads runner.json once and writes that copy back after run_actions, which would lose a change made in
between, or bring a cleared mark back; see core/fix_rounds.py):

- the editing mark (`.editing.json`, {repo: stamp}): "the factory is editing here". It is written
  before the first edit of a fix and removed when the fix ends, however it ends. A fix that finds it
  knows the uncommitted leftover is the factory's own unfinished edit.
- the unapproved-fix record (`.unapproved.json`, {repo: [{"n", "at", "text"}]}): "this branch may hold
  a fix that was not approved". It holds the findings or reasons of every such fix since it was last
  cleared and no hash or commit id (a rebase would make one stale).

Every read and every write reads the file fresh, under the job's lock. A missing, unreadable or odd
file reads as "no mark" / "no record". Imports neither runner, actions nor fixer.
"""
import json
import time
from pathlib import Path

from factory.core.locks import dir_lock

LOCK = ".fix-state-lock"
MARK_FILE = ".editing.json"
RECORD_FILE = ".unapproved.json"


def _path(job, name):
    return Path(job) / "fixes" / name


def _read(job, name):
    try:
        data = json.loads(_path(job, name).read_text())
    except (OSError, ValueError):
        return {}
    return data if isinstance(data, dict) else {}


def _write(job, name, data):
    path = _path(job, name)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_text(json.dumps(data, indent=2) + "\n")
    tmp.replace(path)        # atomic: a reader sees the old file or the new one


# ---- the editing mark -------------------------------------------------------------------------

def mark(job, repo):
    with dir_lock(job, LOCK):
        data = _read(job, MARK_FILE)
        data[repo] = time.strftime("%Y%m%dT%H%M%SZ", time.gmtime())
        _write(job, MARK_FILE, data)


def unmark(job, repo):
    with dir_lock(job, LOCK):
        data = _read(job, MARK_FILE)
        if repo in data:
            del data[repo]
            _write(job, MARK_FILE, data)


def marked(job, repo):
    with dir_lock(job, LOCK):
        return repo in _read(job, MARK_FILE)


# ---- the unapproved-fix record ----------------------------------------------------------------

def _entries(data, repo):
    got = data.get(repo)
    return [e for e in got if isinstance(e, dict)] if isinstance(got, list) else []


def record_add(job, repo, text):
    """One read-modify-write under the lock: the earlier entries are kept, this one is added."""
    with dir_lock(job, LOCK):
        data = _read(job, RECORD_FILE)
        entries = _entries(data, repo)
        entries.append({"n": len(entries) + 1, "at": time.strftime("%Y-%m-%d %H:%M:%SZ", time.gmtime()),
                        "text": str(text).strip() or "(no reason given)"})
        data[repo] = entries
        _write(job, RECORD_FILE, data)


def record_clear(job, repo):
    with dir_lock(job, LOCK):
        data = _read(job, RECORD_FILE)
        if repo in data:
            del data[repo]
            _write(job, RECORD_FILE, data)


def record_of(job, repo):
    """The entries of this repository's record, oldest first; [] when there is none. Read fresh."""
    with dir_lock(job, LOCK):
        return _entries(_read(job, RECORD_FILE), repo)


def record_text(entries):
    """The record as the card shows it: every entry in order."""
    return "\n\n".join(f"{e.get('n')}. ({e.get('at')}) {e.get('text')}" for e in entries)
