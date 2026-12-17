#!/usr/bin/env python3
"""The hub: the page that lists the projects and makes new ones.
Binds 127.0.0.1 only. Run: factory serve --hub (see src/factory/core/hub.py)."""
import os
import sys
from pathlib import Path

_ENGINE = Path(__file__).resolve().parent.parent
try:
    import yaml  # noqa: F401
except ImportError:
    _python = _ENGINE / ".venv/bin/python"
    if _python.is_file() and Path(sys.prefix).resolve() != (_ENGINE / ".venv").resolve():
        os.execv(str(_python), [str(_python), *sys.argv])

sys.path.insert(0, str(_ENGINE / "src"))
from factory.core import hub  # noqa: E402

if __name__ == "__main__":
    hub.main()
