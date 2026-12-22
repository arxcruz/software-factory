"""Projects: create one, register it, list them.

A project is a directory (config.yaml, project.md, jobs/, repos/, ...) named in
`~/.config/software-factory/projects.yaml`. See docs/projects.md.
"""
import os
import re
import sys
from pathlib import Path

from factory.core import paths, project_config, setup
from factory.errors import FactoryError, UsageError

NAME = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_-]*$")


def default_dir(name):
    """Where a project goes when no directory is given."""
    home = os.environ.get("FACTORY_PROJECTS_HOME") or Path.home() / ".software-factory" / "projects"
    return Path(home) / name


def check_name(name):
    if not NAME.match(name or ""):
        raise UsageError("project names are letters, digits, '_' and '-', starting with a letter or digit")


def register(name, folder):
    """Add `name` to the registry, keeping everything else in the file. Two
    creations at once (two tabs of the hub, or the hub and the command line)
    each keep their entry: the read and the write happen under a lock."""
    import fcntl
    file = paths.projects_file()
    file.parent.mkdir(parents=True, exist_ok=True)
    with open(file.with_name(file.name + ".lock"), "w") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        _register(name, folder, file)


def delete_refusal(name):
    """Why the project's directory may not be deleted with it, or "" when it may: only a directory in
    the default place for its name, whoever made it. Everything that deletes one asks here."""
    known = paths.registered_projects()
    if name not in known:
        raise FactoryError(f"no such project: {name}", code=404)
    folder, default = known[name], default_dir(name)
    # Only the parent is resolved: create() registers resolved paths, so for a default place that is a
    # link elsewhere, comparing resolved paths would accept the directory it points to.
    if not NAME.match(name) or folder != Path(os.path.realpath(default.parent)) / name:
        return f"{folder} is not in the default place ({default}): only a directory there can be deleted"
    if default.is_symlink():
        return f"{default} is a link to another place: it is not deleted"
    def same(path):   # by the files, not the spelling: "A" and "a" are one directory on a Mac
        return path == folder or (path.exists() and folder.exists() and path.samefile(folder))
    for other, where in known.items():
        where = Path(os.path.realpath(where))   # resolve() raises on a loop of links
        if other != name and any(same(p) for p in (where, *where.parents)):
            return f"{folder} also holds the project {other}: it is not deleted"
    engine = paths.ENGINE.resolve()
    if engine == folder or folder in engine.parents:
        return f"{folder} holds the factory itself: it is not deleted"
    return ""


def unregister(name):
    """Take `name` out of the registry. The project's directory is never touched."""
    import fcntl
    import tempfile
    import yaml
    file = paths.projects_file()
    if name not in paths.registered_projects():
        raise FactoryError(f"no such project: {name}", code=404)
    with open(file.with_name(file.name + ".lock"), "w") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        data = yaml.safe_load(file.read_text()) or {}
        data.get("projects", {}).pop(name, None)
        fd, tmp = tempfile.mkstemp(dir=file.parent, prefix=file.name + ".", suffix=".tmp")
        with os.fdopen(fd, "w") as out:
            out.write("# software-factory projects: name -> directory\n" + yaml.safe_dump(data, sort_keys=False))
        os.replace(tmp, file)


def _register(name, folder, file):
    import tempfile
    import yaml
    data = {}
    if file.is_file():
        try:
            data = yaml.safe_load(file.read_text()) or {}
        except yaml.YAMLError as e:
            raise FactoryError(f"{file} is not valid YAML: {e}")
        if not isinstance(data, dict):
            raise FactoryError(f"{file}: expected a mapping with a 'projects' section")
    entries = data.get("projects")
    if not isinstance(entries, dict):
        entries = {}
    entries[name] = str(folder)
    data["projects"] = entries
    fd, tmp = tempfile.mkstemp(dir=file.parent, prefix=file.name + ".", suffix=".tmp")
    with os.fdopen(fd, "w") as out:
        out.write("# software-factory projects: name -> directory\n" + yaml.safe_dump(data, sort_keys=False))
    os.replace(tmp, file)


def _read_answers(file):
    import yaml
    path = Path(file)
    if not path.is_file():
        raise FactoryError(f"no such file: {file}")
    try:
        data = yaml.safe_load(path.read_text())  # JSON is YAML
    except yaml.YAMLError as e:
        raise FactoryError(f"{file} is not valid YAML or JSON: {e}")
    if not isinstance(data, dict):
        raise FactoryError(f"{file}: expected a mapping of answers")
    return data


def used_ports():
    """The dashboard ports the registered projects are configured for."""
    from factory import config
    ports = set()
    for _, folder, state in listing():
        if not state:
            try:
                ports.add(int(config.load(folder / "config.yaml")["project"].get("dashboard_port") or 8765))
            except Exception:  # a project with a broken config must not stop another from being made
                continue
    return ports


def next_port(start=8765):
    """The first dashboard port from `start` that no registered project uses."""
    taken = used_ports()
    port = start
    while port in taken:
        port += 1
    return port


def clone_dir(folder, repo):
    """Where a repository's clone lives in a project."""
    name, configured = str(repo.get("name") or ""), repo.get("path")
    return folder / Path(str(configured)).expanduser() if configured else folder / "repos" / name.split("~", 1)[0]


def clone_repos(folder, say, repos=None):
    """Clone every repo the new project's config.yaml lists, so a wrong or missing repository
    fails creation now, with git's reason, and not on first use. A clone that is already there is
    kept. Returns the clone directories this call made (to take away again if creation fails)."""
    import subprocess
    made = []
    for repo in (project_config._load(folder / "config.yaml").get("repos") or []) if repos is None else repos:
        name, origin = str(repo.get("name") or ""), str(repo.get("origin") or "")
        if not name or not origin:
            continue
        dest = clone_dir(folder, repo)
        if (dest / ".git").exists():
            continue
        dest.parent.mkdir(parents=True, exist_ok=True)
        say(f"cloning {name}: {origin}")
        try:
            done = subprocess.run(["git", "clone", "--quiet", "--", origin, str(dest)], capture_output=True,
                                  text=True, timeout=600, env=dict(os.environ, GIT_TERMINAL_PROMPT="0"))
        except (OSError, subprocess.TimeoutExpired) as e:
            raise FactoryError(f"repo {name}: could not clone {origin}: {e}")
        if done.returncode != 0:
            import shutil
            shutil.rmtree(dest, ignore_errors=True)
            for path in made:
                shutil.rmtree(path, ignore_errors=True)
            reason = (done.stderr or done.stdout).strip().splitlines()
            raise FactoryError(f"repo {name}: could not clone {origin}: "
                               f"{reason[-1] if reason else 'git failed'}")
        made.append(dest)
        if repo.get("upstream"):
            subprocess.run(["git", "-C", str(dest), "remote", "add", "upstream", "--", str(repo["upstream"])],
                           capture_output=True)
    return made


def create(name, directory=None, answers_file=None, interactive=False, say=print, answers=None):
    """Make the project's directory, its config.yaml (from answers, an answers
    file, the interview, or the one already there), the skill link and the
    approval rules, and register it. Returns the directory.

    A project that does not say which dashboard port it wants gets the first
    one no other project uses, so their boards can run side by side."""
    check_name(name)
    known = paths.registered_projects()
    if name in known:
        raise FactoryError(f"project {name} already exists: {known[name]}")
    folder = Path(directory).expanduser() if directory else default_dir(name)
    folder = folder.resolve() if folder.is_absolute() else (Path.cwd() / folder).resolve()
    if folder.exists() and not folder.is_dir():
        raise FactoryError(f"{folder} is not a directory")
    if folder == paths.ENGINE.resolve():
        raise FactoryError("the engine's own directory is not a project directory (use a separate one)")
    for other, where in known.items():
        if where.resolve() == folder:
            raise FactoryError(f"{folder} is already the project {other}")
    if answers_file:
        answers = _read_answers(answers_file)
    config = folder / "config.yaml"
    if not config.is_file() and answers is None and not interactive:
        raise FactoryError("no terminal to ask on: pass --answers <file> (JSON or YAML)")
    # what this call makes, to take away again if it fails: the folders that did not exist and the
    # entries that were not in a folder that did
    top = folder
    while not top.exists() and not top.parent.exists():
        top = top.parent
    existed = {p.name for p in folder.iterdir()} if folder.exists() else None
    folder.mkdir(parents=True, exist_ok=True)
    clones = []
    try:
        if config.is_file():
            say("config.yaml exists: using it")
        elif answers is not None:
            answers = dict(answers)
            answers["project"] = dict(answers.get("project") or {})
            answers["project"].setdefault("name", name)
            answers["project"].setdefault("dashboard_port", next_port())
            project_config.write(config, project_config.build_config(answers), say)
        else:
            from factory import setup_wizard
            try:
                setup_wizard.do_configure(config, name, next_port())
            except SystemExit as e:
                raise FactoryError(str(e.code))
        setup.link_skill(say, folder, paths.ENGINE)
        setup.add_deny_rules(folder)
        clones.extend(clone_repos(folder, say))
        register(name, folder)
    except BaseException:
        import shutil
        for path in clones:
            shutil.rmtree(path, ignore_errors=True)
        if existed is None:
            shutil.rmtree(top, ignore_errors=True)
        else:
            for entry in folder.iterdir():
                if entry.name not in existed:
                    shutil.rmtree(entry, ignore_errors=True) if entry.is_dir() and not entry.is_symlink() \
                        else entry.unlink()
        raise
    say(f"project {name}: {folder}")
    return folder


def listing():
    """[(name, directory, state)] of the registered projects; state is "" or what is wrong."""
    rows = []
    for name, folder in sorted(paths.registered_projects().items()):
        if not folder.is_dir():
            state = "directory is missing"
        elif not (folder / "config.yaml").is_file():
            state = "no config.yaml"
        else:
            state = ""
        rows.append((name, folder, state))
    return rows
