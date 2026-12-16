"""The directory lock the shell scripts used (`mkdir` is atomic). Python and
shell callers share it while both exist, so it keeps the same protocol."""
import contextlib
import os
import shutil
import time

from factory.errors import FactoryError


@contextlib.contextmanager
def dir_lock(path, name, tries=None, pause=0.1, busy=None):
    tries = tries or int(os.environ.get("FACTORY_LOCK_TRIES", 50))
    lock = os.path.join(str(path), name)
    os.makedirs(str(path), exist_ok=True)
    for _ in range(tries):
        try:
            os.mkdir(lock)
            break
        except FileExistsError:
            time.sleep(pause)
    else:
        raise FactoryError(busy or f"{name.lstrip('.')} busy")
    try:
        yield
    finally:
        shutil.rmtree(lock, ignore_errors=True)
