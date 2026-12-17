"""Where things live. Read from the environment on every call, so a test (or
a second clone) can point them elsewhere."""
import os
from pathlib import Path

ENGINE = Path(__file__).resolve().parents[3]


def projects_file():
    """The registry of projects: name -> data directory."""
    return Path(os.environ.get("FACTORY_PROJECTS_FILE")
                or Path.home() / ".config/software-factory/projects.yaml")


def registered_projects():
    """{name: directory} from the registry; empty when there is none."""
    file = projects_file()
    if not file.is_file():
        return {}
    import yaml
    from factory.errors import FactoryError
    try:
        data = yaml.safe_load(file.read_text()) or {}
    except yaml.YAMLError as e:
        raise FactoryError(f"{file} is not valid YAML: {e}")
    entries = data.get("projects") if isinstance(data, dict) else None
    if not isinstance(entries, dict):
        return {}
    return {str(name): Path(str(folder)).expanduser() for name, folder in entries.items() if folder}


def find_project(name):
    """A registered project's name, or the path of a project directory."""
    from factory.errors import FactoryError
    known = registered_projects()
    if name in known:
        folder = known[name]
    elif os.sep in name or name.startswith(("~", ".")):
        folder = Path(name).expanduser()
    else:
        listed = ", ".join(sorted(known)) or "none registered"
        raise FactoryError(f"no such project: {name} ({listed}; {projects_file()})")
    if not folder.is_dir():
        raise FactoryError(f"project {name}: {folder} is not a directory")
    return folder.resolve()


def _project_around(folder):
    """The registered project whose directory holds `folder` (the deepest one)."""
    try:
        known = registered_projects()
    except Exception:
        return None
    here = folder.resolve()
    best = None
    for root in known.values():
        root = root.resolve()
        if (here == root or root in here.parents) and (best is None or len(root.parts) > len(best.parts)):
            best = root
    return best


_chosen = None  # the directory select_project exported, so it is not mistaken for a plain FACTORY_DIR


def project_source():
    """(directory, where it came from) for the project this process works on.

    In order: FACTORY_DIR (a directory, as always), FACTORY_PROJECT (a name or
    a path), the registered project the current directory is inside, and
    last the engine's own directory, so a single clone keeps working."""
    if os.environ.get("FACTORY_DIR"):
        folder = Path(os.environ["FACTORY_DIR"])
        return folder, "chosen" if _chosen is not None and folder == _chosen else "FACTORY_DIR"
    if os.environ.get("FACTORY_PROJECT"):
        return find_project(os.environ["FACTORY_PROJECT"]), "FACTORY_PROJECT"
    around = _project_around(Path.cwd())
    if around:
        return around, "cwd"
    return ENGINE, "engine"


def factory_dir():
    """The project's data directory: config.yaml, jobs/, repos/ and the rest."""
    return project_source()[0]


project_dir = factory_dir


def select_project(name=None):
    """Make `name` (the --project flag; else FACTORY_PROJECT or the current
    directory) the project of this process and of everything it starts.

    The choice is exported as FACTORY_DIR. FACTORY_CONFIG, JOBS_DIR and
    RESEARCH_DIR belong to whichever project they were set for, so a chosen
    project drops them rather than mix two projects. Returns the directory."""
    global _chosen
    _chosen = None
    if name:
        folder, where = find_project(name), "--project"
    else:
        folder, where = project_source()
        if where in ("FACTORY_DIR", "engine"):
            return folder
    os.environ["FACTORY_DIR"] = str(folder)
    _chosen = folder
    for stale in ("FACTORY_CONFIG", "JOBS_DIR", "RESEARCH_DIR"):
        os.environ.pop(stale, None)
    return folder


def jobs_dir():
    return Path(os.environ.get("JOBS_DIR") or factory_dir() / "jobs")


def job_dir(ticket):
    return jobs_dir() / ticket


def state_file(ticket):
    return job_dir(ticket) / "state.json"


def repos_dir():
    return factory_dir() / "repos"


def repo_dir(name):
    """Where a configured repository's clone is: its `path:` (relative to the
    project directory; an absolute path, or one starting with ~, can point
    anywhere), else repos/<name>. The one place that decides."""
    from factory.core import config
    configured = config.repo_field(name, "path")
    return factory_dir() / Path(configured).expanduser() if configured else repos_dir() / name.split("~", 1)[0]


def config_file():
    return Path(os.environ.get("FACTORY_CONFIG") or factory_dir() / "config.yaml")


import contextlib  # noqa: E402


@contextlib.contextmanager
def use_jobs_dir(path):
    """Work against another jobs folder for a moment (callers that were
    handed a job's own path rather than the project's)."""
    saved = os.environ.get("JOBS_DIR")
    os.environ["JOBS_DIR"] = str(path)
    try:
        yield
    finally:
        if saved is None:
            os.environ.pop("JOBS_DIR", None)
        else:
            os.environ["JOBS_DIR"] = saved
