"""Kept so old callers (and the bash suite) can still `import profiles` or run this file.
The module lives in src/factory/profiles.py."""
import importlib
import pathlib
import runpy
import sys

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[2] / "src"))
if __name__ == "__main__":
    runpy.run_module("factory.profiles", run_name="__main__", alter_sys=True)
else:
    sys.modules[__name__] = importlib.import_module("factory.profiles")
