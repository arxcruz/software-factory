"""Where things live. Read from the environment on every call, so a test (or
a second clone) can point them elsewhere."""
import os
from pathlib import Path

ENGINE = Path(__file__).resolve().parents[3]


def factory_dir():
    return Path(os.environ.get("FACTORY_DIR") or ENGINE)


def jobs_dir():
    return Path(os.environ.get("JOBS_DIR") or factory_dir() / "jobs")


def job_dir(ticket):
    return jobs_dir() / ticket


def state_file(ticket):
    return job_dir(ticket) / "state.json"


def repos_dir():
    return factory_dir() / "repos"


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
