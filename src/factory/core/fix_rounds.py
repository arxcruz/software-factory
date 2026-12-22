"""How many CI fixes were pushed by themselves for a repository of a job (policy.fix_rounds).

Kept in jobs/<T>/fix_rounds.json as {<repo>: n}, not in runner.json: check() loads
runner.json once and writes the old copy back, which would lose a count made in
between. Every read-modify-write takes a lock. A missing or corrupt file reads as 0.
Imports neither runner nor actions, so both can use it.
"""
import json
from pathlib import Path

from factory.core.locks import dir_lock

FILE = "fix_rounds.json"
LOCK = ".fix-rounds-lock"


def _read(job):
    try:
        data = json.loads((Path(job) / FILE).read_text())
    except (OSError, ValueError):
        return {}
    if not isinstance(data, dict):
        return {}
    return {k: v for k, v in data.items() if isinstance(v, int) and not isinstance(v, bool) and v > 0}


def _write(job, data):
    (Path(job) / FILE).write_text(json.dumps(data, indent=2) + "\n")


def count(job, repo):
    return _read(job).get(repo, 0)


def bump(job, repo):
    with dir_lock(job, LOCK):
        data = _read(job)
        data[repo] = data.get(repo, 0) + 1
        _write(job, data)
        return data[repo]


def reset(job, repo):
    with dir_lock(job, LOCK):
        data = _read(job)
        if repo in data:
            del data[repo]
            _write(job, data)


def reset_all_but(job, repos):
    """CI passes: every repo not in `repos` (the ones still failing) starts again at 0."""
    keep = set(repos)
    with dir_lock(job, LOCK):
        data = _read(job)
        left = {k: v for k, v in data.items() if k in keep}
        if left != data:
            _write(job, left)
