"""Kept so old callers (and the bash suite) can still `import incidents` or run this file.
The module lives in src/factory/incidents.py."""
import importlib
import pathlib
import runpy
import sys

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[2] / "src"))
if __name__ == "__main__":
    runpy.run_module("factory.incidents", run_name="__main__", alter_sys=True)
else:
    sys.modules[__name__] = importlib.import_module("factory.incidents")
