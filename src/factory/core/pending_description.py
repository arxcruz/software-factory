"""A new merge request description that has not reached the forge yet, kept per job and per repository.

`fixes/pending-description-<repo>.md`: a first line `head: <sha>` (the pushed branch head the text belongs to),
a blank line, then the full description. Written and rewritten atomically (temporary file, then rename).
The caller holds the job's runner lock. A missing or odd file reads as "nothing pending".

It is *in use* while its recorded head is the pushed head fetched at the start of a fix; any other head
means someone else moved the branch, and the file is stale: ignored and removed.
Imports neither runner, actions nor fixer.
"""
from pathlib import Path

HEAD = "head: "


def _path(job, repo):
    return Path(job) / "fixes" / f"pending-description-{repo}.md"


def read(job, repo):
    """(recorded head, text), or None when there is none or it is unreadable."""
    try:
        raw = _path(job, repo).read_text()
    except OSError:
        return None
    first, _, rest = raw.partition("\n")
    if not first.startswith(HEAD):
        return None
    text = rest.lstrip("\n")
    return (first[len(HEAD):].strip(), text) if text.strip() else None


def write(job, repo, head, text):
    path = _path(job, repo)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_text(f"{HEAD}{head}\n\n{text}")
    tmp.replace(path)


def drop(job, repo):
    _path(job, repo).unlink(missing_ok=True)


def in_use(job, repo, fetched):
    """The pending text when its recorded head is `fetched`; else None, and a stale file is removed."""
    got = read(job, repo)
    if got is None:
        if _path(job, repo).exists():
            drop(job, repo)
        return None
    if got[0] != fetched:
        drop(job, repo)
        return None
    return got[1]


def peek(job, repo):
    """The pending text, without looking at its head (open_worktree has just settled that)."""
    got = read(job, repo)
    return got[1] if got else None


def drop_if(job, repo, text):
    """Remove the file only when it holds exactly `text`."""
    if peek(job, repo) == text:
        drop(job, repo)


def rehead_if(job, repo, text, sha):
    """Keep the file for a retry: same text, recorded head moved to the pushed `sha`."""
    if peek(job, repo) == text:
        write(job, repo, sha, text)
