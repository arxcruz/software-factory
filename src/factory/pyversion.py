"""The Python the factory needs. Kept free of newer syntax so that an old
Python gets this message and not a SyntaxError from some other module."""
import sys

MINIMUM = (3, 9)


def require(version=None, executable=None):
    """Stop with one line when this Python is older than MINIMUM."""
    version = tuple(version or sys.version_info[:3])
    if version[:2] >= MINIMUM:
        return
    found = ".".join(str(n) for n in version)
    need = ".".join(str(n) for n in MINIMUM)
    raise SystemExit(f"factory needs Python {need} or newer, but {executable or sys.executable} is {found}. "
                     "Install a newer Python (macOS: brew install python@3.12) and run again with it.")
