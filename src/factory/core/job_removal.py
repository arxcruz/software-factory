"""Deleting one finished job's folder, and what would be lost with it. The owner's action: see docs/board.md.

`refusal` says why a job cannot be deleted (it asks the forge whether a merge request is still open),
`losses` says what goes and what stays, `delete` does it under the job's own `.runner-lock`.
It touches nothing outside `jobs/<ticket>/` except the clones' lists of worktrees (this job's
`worktrees/*` and `gate-base/*` are taken off them). No tracker, no forge write, no branch.
"""
import errno
import fcntl
import json
import os
import stat
import subprocess
from pathlib import Path
from urllib.parse import quote

from factory import forge, incidents
from factory.core import decisions, gitx, paths, project_removal, worktrees
from factory.errors import FactoryError

FORGE_TIMEOUT = 20      # seconds for each read-only question to the forge
GIT_TIMEOUT = 30
REMOVE_TIMEOUT = 600    # a big worktree takes a while to remove
LEFTOVER = {"worktrees", "gate-base", ".runner-lock"}   # all that is in a folder an earlier delete left
TRACKER_LINE = ("the task {ticket} stays in the tracker, and so do its pull requests and branches; if the task "
                "is still open there, it shows again in To do, and {start}")


class Refused(FactoryError):
    """The delete was refused, with nothing changed (a failure halfway is a plain FactoryError)."""


# ---- the job's folder ---------------------------------------------------------------------

def problem(ticket):
    """(kind, reason) when `ticket` is not a job folder that can be looked at, else ("", ""). Kinds: "bad" (not
    a job's name), "missing" (no such job), "link" (a link, or not a folder)."""
    if not isinstance(ticket, str) or not ticket or any(c in ticket for c in "/\\\0") \
            or ticket in (".", "..") or ticket.startswith("."):
        return "bad", f"{ticket!r} is not the name of a job"
    jobs = paths.jobs_dir()
    path = jobs / ticket
    if os.path.dirname(os.path.normpath(path)) != os.path.normpath(jobs):
        return "bad", f"{ticket!r} is not directly inside the jobs folder"
    if os.path.islink(path):
        return "link", f"{ticket} is a link, not a job's folder: it is left alone"
    if not os.path.lexists(path):
        return "missing", f"no such job: {ticket}"
    if not os.path.isdir(path):
        return "link", f"{ticket} is not a folder: it is left alone"
    return "", ""


def _job(ticket):
    return paths.jobs_dir() / ticket


def _leftover(job):
    """True for what an earlier delete that stopped halfway leaves: no state.json, and nothing but
    worktrees/, gate-base/ and/or .runner-lock (or nothing at all)."""
    if os.path.lexists(job / "state.json"):
        return False
    try:
        return set(os.listdir(job)) <= LEFTOVER
    except OSError:
        return False


def _state(job):
    try:
        data = json.loads((job / "state.json").read_text())
    except (OSError, ValueError):
        return None
    return data if isinstance(data, dict) else None


def _held(path):
    """True while someone holds the flock of the file at `path` (a missing file is free)."""
    try:
        fd = os.open(path, os.O_RDONLY)
    except FileNotFoundError:
        return False
    except OSError:
        return True     # cannot tell: counts as busy
    try:
        try:
            fcntl.flock(fd, fcntl.LOCK_SH | fcntl.LOCK_NB)
        except OSError:
            return True
        fcntl.flock(fd, fcntl.LOCK_UN)
        return False
    finally:
        os.close(fd)


# ---- merge requests -----------------------------------------------------------------------

def _where(entry):
    """(host, project, number) of an entry's merge request. Raises when they cannot be found."""
    mr = entry["mr"]
    url = str(mr.get("web_url") or mr.get("url") or "")
    found = forge.MR_URL.search(url)
    if found:
        host, project, number = found.group(1), found.group(2), found.group(3)
    else:
        number = mr.get("number")
        if not number:
            raise FactoryError("no number and no address recorded")
        from factory.core import config
        host, project = forge.project_of(config.load(), entry["name"])
    if not str(number).isdigit():
        raise FactoryError(f"bad merge request number {number!r}")
    if not host or host.startswith("-") or not project or ".." in project or project.startswith("-"):
        raise FactoryError("no host or project for it")
    return host, project, int(number)


def forge_state(entry):
    """Ask the forge, read only, whether the entry's merge request is "open" or "closed" (merged too).
    Raises when it cannot be told: no answer, a timeout, an error, a state it does not know."""
    host, project, number = _where(entry)
    if "github" in host:
        cmd = ["gh", "api", "--hostname", host, f"repos/{project}/pulls/{number}"]
    else:
        cmd = ["glab", "api", "--hostname", host, f"projects/{quote(project, safe='')}/merge_requests/{number}"]
    try:
        r = subprocess.run(cmd, capture_output=True, text=True, timeout=FORGE_TIMEOUT)
    except FileNotFoundError:
        raise FactoryError(f"{cmd[0]}: command not found")
    except subprocess.TimeoutExpired:
        raise FactoryError(f"{host} did not answer within {FORGE_TIMEOUT}s")
    if r.returncode != 0:
        raise FactoryError(f"{cmd[0]} api failed: {(r.stderr or r.stdout).strip()[:200]}")
    try:
        said = json.loads(r.stdout or "null")
    except ValueError:
        raise FactoryError("the answer is not JSON")
    state = said.get("state") if isinstance(said, dict) else None
    if "github" in host:
        if state == "open":
            return "open"
        if state == "closed":
            return "closed"
    else:
        if state in ("opened", "locked"):
            return "open"
        if state in ("closed", "merged"):
            return "closed"
    raise FactoryError(f"unknown state {state!r}")


def _mrs(state):
    """The merge requests of the job that are not recorded as finished: every repository's, and the dropped
    or replaced ones. A never-merge repository's counts like any other."""
    out = []
    for where in ("repos", "replaced"):
        items = state.get(where)
        for e in items if isinstance(items, list) else []:
            mr = e.get("mr") if isinstance(e, dict) else None
            if not isinstance(mr, dict) or not (mr.get("number") or mr.get("url") or mr.get("web_url")):
                continue
            if mr.get("state") in ("merged", "closed") or e.get("status") == "merged":
                continue
            out.append({"name": str(e.get("name") or "?"), "mr": mr, "where": where})
    return out


def _mr_reason(entry, ask):
    """Why this merge request stops the delete, or None when the forge says it is not open."""
    mr = entry["mr"]
    label = str(mr.get("web_url") or mr.get("url") or f"!{mr.get('number')}")
    try:
        answer = ask(entry)
    except Exception as e:      # whatever went wrong, it is not an answer: never counts as closed
        return (f"could not check {entry['name']} merge request {label}: {str(e).strip() or type(e).__name__}; "
                "try again when the forge answers")
    if answer == "closed":
        return None
    if answer == "open":
        try:
            host = _where(entry)[0]
        except Exception:
            host = "the forge"
        return (f"{entry['name']} merge request {label} is still open (asked {host} just now): "
                "close or merge it on the forge, then try again")
    return (f"could not check {entry['name']} merge request {label}: unexpected answer {answer!r}; "
            "try again when the forge answers")


# ---- the reasons --------------------------------------------------------------------------

def refusal(ticket, ask=None, held_lock=False):
    """Why the job cannot be deleted, or None. With `held_lock` the caller holds the job's .runner-lock, and
    that is what proves nothing else runs: only that test is skipped. Reads only (and asks the forge)."""
    ask = ask or forge_state
    kind, reason = problem(ticket)
    if kind:
        return reason
    job = _job(ticket)
    if _leftover(job):
        state = None
    else:
        if not os.path.isfile(job / "state.json"):
            return f"no such job: {ticket}"
        state = _state(job)
        if state is None:
            return f"cannot read the state of {ticket}: it is left alone"
        if state.get("phase") != "done":
            return f"{ticket} is not finished (it is in {state.get('phase') or 'an unknown phase'}): only a job in Done can be deleted"
    if not held_lock and _held(job / ".runner-lock"):
        return f"something runs for {ticket} (its run holds the job's lock): wait for it to finish"
    if _held(job / ".actions-lock"):
        return f"something runs for {ticket} (a step is being recorded or run): wait for it to finish"
    if state is None:
        return None
    for d in decisions.all_decisions():
        if isinstance(d, dict) and d.get("ticket") == ticket and d.get("status") in ("pending", "reviewing"):
            return f"{ticket} has a request that waits for approval or is being reviewed: decide it first"
    for entry in _mrs(state):
        why = _mr_reason(entry, ask)
        if why:
            return why
    return None


# ---- what would be lost -------------------------------------------------------------------

def _new_task():
    try:
        from factory.core import config
        return str((config.load().get("policy") or {}).get("new_task") or "show")
    except Exception:
        return "show"


def _trees(job):
    """Each entry of worktrees/ and gate-base/, as (label, path)."""
    out = []
    for sub in ("worktrees", "gate-base"):
        folder = job / sub
        if os.path.islink(folder) or not folder.is_dir():
            continue
        try:
            names = sorted(os.listdir(folder))
        except OSError:
            continue
        out += [(f"{sub}/{n}", folder / n) for n in names]
    return out


def losses(ticket):
    """One line for each thing that goes, then what stays. Local data only: no network, no tracker."""
    job = _job(ticket)
    lines = [f"the spec, chat, reviews, logs and the other files of {ticket} (jobs/{ticket})"]
    for label, wt in _trees(job):
        if os.path.islink(wt) or not wt.is_dir():
            lines.append(f"{label}: a link, removed as a link")
            continue
        try:
            found = project_removal._unsaved(wt)
        except (FactoryError, OSError, ValueError) as e:
            found = [f"could not check for unsaved work ({e})"]
        branch = gitx.current_branch(wt) if (wt / ".git").exists() else ""
        lines.append(f"worktree {label}" + (f" (branch {branch})" if branch else "")
                     + (f": {', '.join(found)}" if found else ""))
    if _new_task() == "start":
        start = "the board starts it again by itself, because policy.new_task is start"
    else:
        start = "the board would start it again by itself if policy.new_task were start (it is not)"
    lines.append(TRACKER_LINE.format(ticket=ticket, start=start))
    lines.append("this cannot be undone")
    return lines


# ---- deleting -----------------------------------------------------------------------------

def _git_env():
    # without GIT_DIR and the like, which would answer for another repository (when run from a git hook)
    return {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}


def _git(clone, *args, timeout=GIT_TIMEOUT):
    """A git command in the clone: (return code, message). It never raises."""
    try:
        p = gitx.git(clone, *args, check=False, timeout=timeout, env=_git_env())
    except FactoryError as e:
        return 1, str(e)
    return p.returncode, (p.stderr or p.stdout).strip()


def _remove(path, errors):
    """Delete `path`: a link is removed as a link and never followed. What cannot be deleted goes to `errors`
    as (path, reason)."""
    try:
        mode = os.lstat(path).st_mode
    except FileNotFoundError:
        return
    except OSError as e:
        errors.append((path, e.strerror or str(e)))
        return
    if stat.S_ISDIR(mode):
        try:
            names = os.listdir(path)
        except OSError as e:
            errors.append((path, e.strerror or str(e)))
            return
        for name in names:
            _remove(Path(path) / name, errors)
        try:
            os.rmdir(path)
        except FileNotFoundError:
            pass
        except OSError as e:
            # not empty only because of what is already named is no news
            if e.errno not in (errno.ENOTEMPTY, errno.EEXIST):
                errors.append((path, e.strerror or str(e)))
    else:
        try:
            os.unlink(path)
        except FileNotFoundError:
            pass
        except OSError as e:
            errors.append((path, e.strerror or str(e)))


def _clone_of(wt):
    """The clone a worktree belongs to, from the worktree's own .git file; None when it says nothing."""
    try:
        text = (Path(wt) / ".git").read_text()
    except OSError:
        return None
    if not text.startswith("gitdir:"):
        return None
    admin = Path(text[len("gitdir:"):].strip())
    if not admin.is_absolute():
        admin = Path(wt) / admin
    admin = Path(os.path.normpath(admin))
    if admin.parent.name != "worktrees":
        return None
    common = admin.parent.parent        # the clone's .git (the clone itself when it is bare)
    clone = common.parent if common.name == ".git" else common
    return clone if clone.is_dir() else None


def _listing(clone):
    """{real path: locked} of the worktrees the clone lists, None when git cannot say."""
    code, said = _git(clone, "worktree", "list", "--porcelain")
    if code != 0:
        return None
    found, here = {}, None
    for line in said.splitlines():
        if line.startswith("worktree "):
            here = os.path.realpath(line[len("worktree "):])
            found[here] = False
        elif line.startswith("locked") and here:
            found[here] = True
    return found


def _under(path, folder):
    return path == folder or path.startswith(folder + os.sep)


def _settle(clone, job, left):
    """With the folders gone: unlock and prune what the clone still lists of this job, and say what is still
    listed. The caller holds nothing; the clone's lock is taken here."""
    job_real = os.path.realpath(job)
    with worktrees.clone_lock(clone):
        listed = _listing(clone)
        if listed is None:
            left.append(f"{clone}: git could not list its worktrees")
            return
        if not listed:
            return
        stale = [p for p in listed if _under(p, job_real) and not os.path.lexists(p)]
        if not stale:
            return
        for p in stale:
            if listed[p]:   # prune skips a locked worktree
                _git(clone, "worktree", "unlock", p)
        _git(clone, "worktree", "prune")
        after = _listing(clone)
        if after is None:
            left.append(f"{clone}: git could not list its worktrees")
            return
        for p in stale:
            if p in after:
                left.append(f"{p} is still listed by {clone}")


def _clones_of_state(job):
    """The clones of the repositories the job's state names: where a worktree was, when it is gone."""
    found = []
    state = _state(job) or {}
    try:
        names = {str(e.get("name")) for key in ("repos", "replaced")
                 for e in (state.get(key) or []) if isinstance(e, dict) and e.get("name")}
        try:    # a retry has no worktree left to tell the clone: the configured ones may still list it
            from factory.core import config
            names |= set(config.repo_names())
        except Exception:
            pass
        for name in sorted(names):
            clone = paths.repo_dir(name)
            if Path(clone).is_dir():
                found.append(Path(clone))
    except Exception:
        pass
    return found


def _free_worktrees(job, left):
    """Step 1: take every worktree of the job off its clone's list, and delete its folder."""
    clones = []
    for sub in ("worktrees", "gate-base"):
        folder = job / sub
        if os.path.islink(folder):
            try:
                os.unlink(folder)
            except OSError as e:
                left.append(f"{folder}: {e.strerror or e}")
            continue
        if not folder.is_dir():
            stray = []
            _remove(folder, stray)
            left += [f"{p}: {why}" for p, why in stray]
            continue
        try:
            names = sorted(os.listdir(folder))
        except OSError as e:
            left.append(f"{folder}: {e.strerror or e}")
            continue
        for name in names:
            wt = folder / name
            errors = []
            if os.path.islink(wt) or not wt.is_dir():
                _remove(wt, errors)     # a link is removed as a link
            else:
                clone = _clone_of(wt)
                if clone is None:
                    _remove(wt, errors)
                else:
                    if clone not in clones:
                        clones.append(clone)
                    with worktrees.clone_lock(clone):
                        listed = _listing(clone)
                        if listed is not None and os.path.realpath(wt) in listed:
                            code, _ = _git(clone, "worktree", "remove", "--force", "--force", wt,
                                           timeout=REMOVE_TIMEOUT)
                            if code != 0 and os.path.lexists(wt):   # git refuses (a submodule, say)
                                _remove(wt, errors)
                        else:
                            _remove(wt, errors)
            left += [f"{p}: {why}" for p, why in errors]
        try:
            os.rmdir(folder)    # only when empty
        except OSError:
            pass
    for clone in _clones_of_state(job):
        if clone not in clones:
            clones.append(clone)
    for clone in clones:
        _settle(clone, job, left)


def _fail(job, problems, kept):
    first = problems[0]
    more = f" (and {len(problems) - 1} more)" if len(problems) > 1 else ""
    left = ", ".join(kept[:5]) + (f" and {len(kept) - 5} more" if len(kept) > 5 else "")
    raise FactoryError(f"could not delete {first}{more}; left: {left or job.name}; try again to finish")


def _left_in(job):
    try:
        return sorted(n for n in os.listdir(job) if n not in ("state.json", ".runner-lock"))
    except OSError:
        return []


def delete(ticket, ask=None):
    """Delete the job's folder, and take its worktrees off the clones' lists. Refuses, with nothing changed,
    when `refusal` says so. When something cannot be removed, says what is left and keeps state.json, so the
    job still shows and a second call finishes it."""
    kind, reason = problem(ticket)
    if kind:
        raise Refused(reason)
    job = _job(ticket)
    path = job / ".runner-lock"
    created = False
    try:
        fd = os.open(path, os.O_RDWR)
    except FileNotFoundError:
        try:
            fd = os.open(path, os.O_RDWR | os.O_CREAT, 0o644)
            created = True
        except OSError as e:
            raise FactoryError(f"cannot take the lock of {ticket}: {e.strerror or e}")
    except OSError as e:
        raise FactoryError(f"cannot take the lock of {ticket}: {e.strerror or e}")
    try:
        try:
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            raise Refused(f"something runs for {ticket} (its run holds the job's lock): wait for it to finish")
        # every check, under the lock: the owner's first look can be old. Only the .runner-lock test is
        # skipped: holding it is the proof
        reason = refusal(ticket, ask, held_lock=True)
        if reason:
            # the empty lock file we may have made stays: a runner could hold it by now, and unlinking it
            # would let a new runner lock a fresh file beside it
            raise Refused(reason)
        if (job / "state.json").is_file():
            # the job's stopped and failed steps are in the incident ledger before they go (it imports once)
            jobs = paths.jobs_dir()
            incidents.ensure_backfilled(jobs)
            if not (jobs / ".incidents.backfilled").exists():
                raise FactoryError("could not save the job's recorded incidents; nothing was deleted, try again")
        left = []
        _free_worktrees(job, left)
        if left:
            _fail(job, left, left + _left_in(job))
        errors = []
        for name in sorted(os.listdir(job)):
            if name not in ("state.json", ".runner-lock", "worktrees", "gate-base"):
                _remove(job / name, errors)
        rest = _left_in(job)
        if errors or rest:
            problems = [f"{p}: {why}" for p, why in errors] or [f"{job / rest[0]}: it is still there"]
            _fail(job, problems, [*rest, "state.json"])
        for name in ("state.json", ".runner-lock"):
            try:
                os.unlink(job / name)
            except FileNotFoundError:
                pass
            except OSError as e:
                _fail(job, [f"{job / name}: {e.strerror or e}"], [name])
        try:
            os.rmdir(job)
        except OSError as e:
            _fail(job, [f"{job}: {e.strerror or e}"], _left_in(job) or [job.name])
    finally:
        os.close(fd)    # closing drops the lock
