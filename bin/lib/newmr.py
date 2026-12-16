"""Kept so old callers (and the bash suite) can still `import newmr` or run this file.
The module lives in src/factory/newmr.py."""
import importlib
import pathlib
import runpy
import sys

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[2] / "src"))
if __name__ == "__main__":
    runpy.run_module("factory.newmr", run_name="__main__", alter_sys=True)
else:
    sys.modules[__name__] = importlib.import_module("factory.newmr")
