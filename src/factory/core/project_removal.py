"""Deleting a project's directory together with its registration, and what would be lost with it.

Only a project in the default place can be deleted (`projects.delete_refusal`); see docs/projects.md.
The board's state is the hub's to check (`hub.delete_project`): this module looks at the files.
"""
import errno
import fcntl
import os
import shutil
import sys
from pathlib import Path

from factory.core import gitx, paths, project_config, projects
from factory.errors import FactoryError

GIT_TIMEOUT = 30


def check_no_agent_runs(folder):
    """Raise when a run holds the lock of a job (the hidden ones too: the curator's, the new-issue drafts')."""
    for file in sorted((folder / "jobs").glob("*/.runner-lock")):
        try:
            with open(file) as lock:
                fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            raise FactoryError(f"an agent is still working on {file.parent.name} in this project; "
                               "wait for it to finish")
        except FileNotFoundError:
            continue
        except OSError as e:
            raise FactoryError(f"cannot tell whether an agent is working on {file.parent.name}: {e}")


def check_no_shared_clones(name, folder):
    """Raise when another project keeps a repository's clone in this one's directory."""
    folder = Path(os.path.realpath(folder))
    for other, where in paths.registered_projects().items():
        if other == name:
            continue
        repos = (_config(where) or {}).get("repos")
        for repo in repos if isinstance(repos, list) else []:
            if isinstance(repo, dict) and (repo.get("path") or repo.get("name")):
                place = repo.get("path") or "repos/" + str(repo["name"]).split("~", 1)[0]
                clone = Path(os.path.realpath(where / os.path.expanduser(str(place))))
                if folder in (clone, *clone.parents):
                    raise FactoryError(f"{folder} also holds a repository of the project {other} ({clone})")


# ---- what would be lost ----------------------------------------------------------------

def _config(folder):
    """The project's config, {} when it has none, None when it cannot be read."""
    file = folder / "config.yaml"
    if not file.exists():
        return {}
    try:
        data = project_config._load(file)
    except Exception:
        return None
    return data if isinstance(data, dict) else None


def _repositories(folder):
    """(repositories, unreadable): every git repository and worktree on disk in the directory, whatever
    config.yaml says (a repository taken out of the settings keeps its clone), inside another one too
    (its ignored folders can hold worktrees), and the directories that
    could not be read. Links are not followed: they are not deleted through either. What is where a
    clone or worktree belongs but is not a repository is in the first list too, to be reported."""
    found, expected, unreadable = [], [], []
    for here, dirs, files in os.walk(folder, onerror=lambda e: unreadable.append(e.filename)):
        path = Path(here)
        parts = path.relative_to(folder).parts
        bare = {"HEAD", "objects", "refs"} <= {*dirs, *files}
        if ".git" in dirs or ".git" in files or bare:
            found.append(path)
        elif (len(parts) == 2 and parts[0] == "repos") or \
                (len(parts) == 4 and parts[0] == "jobs" and parts[2] == "worktrees"):
            expected.append(path)
        dirs[:] = [] if bare else sorted(d for d in dirs if d != ".git")
    found += [p for p in expected if not any(p in f.parents for f in found)]
    return sorted(found), unreadable


def _count(n, one, many=None):
    return f"{n} {one if n == 1 else many or one + 's'}"


def _unsaved(path):
    """What `path` has that is nowhere else, as short texts. Raises FactoryError when git cannot say."""
    # without GIT_DIR and the like, which would answer for another repository (when run from a git hook)
    env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}

    def git(*args):
        p = gitx.git(path, *args, check=False, timeout=GIT_TIMEOUT, env=env)
        if p.returncode != 0:
            raise FactoryError((p.stderr.strip().splitlines() or ["git failed"])[-1])
        return p.stdout
    # a folder with a broken .git answers for a repository further up
    if Path(git("rev-parse", "--show-toplevel").rstrip("\n")).resolve() != path.resolve():
        raise FactoryError("not a git repository")
    out = []
    dirty = len(git("status", "--porcelain", "--untracked-files=all").splitlines())
    if dirty:
        out.append(_count(dirty, "uncommitted file"))
    has_commit = gitx.git(path, "rev-parse", "--verify", "--quiet", "HEAD", check=False,
                          timeout=GIT_TIMEOUT, env=env).returncode == 0
    if has_commit:   # commits no branch has: a detached HEAD
        loose = int(git("rev-list", "--count", "HEAD", "--not", "--branches", "--remotes"))
        if loose:
            out.append(_count(loose, "commit") + " on no branch")
    if git("rev-parse", "--git-dir") != git("rev-parse", "--git-common-dir"):   # a worktree: its branches and stashes are its clone's, looked at there
        return out
    for branch in git("for-each-ref", "--format=%(refname)", "refs/heads").splitlines():
        ahead = int(git("rev-list", "--count", branch, "--not", "--remotes"))
        if ahead:
            out.append(f"{_count(ahead, 'unpushed commit')} on {branch.removeprefix('refs/heads/')}")
    stashes = len(git("stash", "list").splitlines())
    if stashes:
        out.append(_count(stashes, "stash", "stashes"))
    return out


def _local_tasks(folder):
    """How many task files of the local tracker are in the directory."""
    tracker = (_config(folder) or {}).get("tracker")
    if not isinstance(tracker, dict) or tracker.get("type") != "local":
        return 0
    tasks = Path(os.path.realpath(folder / os.path.expanduser(str(tracker.get("dir") or "tasks"))))
    if Path(os.path.realpath(folder)) not in tasks.parents:
        return 0
    return sum(1 for f in tasks.glob("*.md") if not f.name.endswith(".log.md"))


def losses(folder):
    """One line for each thing that goes with the directory. Reads local data only (no fetch)."""
    lines = ["the project's settings, job files and history"]
    tasks = _local_tasks(folder)
    if tasks:
        lines.append(f"{_count(tasks, 'local task')}, kept nowhere else")
    if _config(folder) is None:
        lines.append("could not read config.yaml: local tasks, if there are any, are not counted")
    for other, where in paths.registered_projects().items():
        if where != folder and _config(where) is None:
            lines.append(f"could not read the config.yaml of the project {other}: if it keeps a repository "
                         "in this directory, that goes too")
    repositories, unreadable = _repositories(folder)
    lines += [f"{path}: could not check for unsaved work (cannot be read)" for path in unreadable]
    for path in repositories:
        label = "the project's directory" if path == folder else str(path.relative_to(folder))
        try:
            found = _unsaved(path)
        except (FactoryError, OSError, ValueError) as e:
            found = [f"could not check for unsaved work ({e})"]
        if found:
            lines.append(f"{label}: {', '.join(found)}")
    return lines


# ---- deleting --------------------------------------------------------------------------

def _delete_tree(folder):
    """Delete `folder`. A link in it is removed as a link. Whatever cannot be deleted is named."""
    left = []

    def note(_, path, error):
        error = error[1] if isinstance(error, tuple) else error
        # a directory that is not empty only because of what is already named is no news
        if not isinstance(error, FileNotFoundError) and error.errno not in (errno.ENOTEMPTY, errno.EEXIST):
            left.append((path, error))
    shutil.rmtree(folder, **{"onexc" if sys.version_info >= (3, 12) else "onerror": note})
    if os.path.lexists(folder):
        path, error = left[0] if left else (folder, "it is still there")
        more = f" (and {len(left) - 1} more)" if len(left) > 1 else ""
        raise FactoryError(f"could not delete {path}: {getattr(error, 'strerror', None) or error}{more}; "
                           "the project is still registered, so you can try again")


def delete(name):
    """Delete the project's directory, then unregister it. Refuses, with nothing changed, when the
    directory is not in the default place or an agent is working in it. Returns the directory, or None
    when it was already gone."""
    refusal = projects.delete_refusal(name)
    if refusal:
        raise FactoryError(refusal)
    # the place that was checked, not the registry's answer to a second question
    folder = Path(os.path.realpath(projects.default_dir(name).parent)) / name
    there = folder.exists()
    if there:
        check_no_shared_clones(name, folder)
        check_no_agent_runs(folder)
        _delete_tree(folder)
    projects.unregister(name)
    return folder if there else None
