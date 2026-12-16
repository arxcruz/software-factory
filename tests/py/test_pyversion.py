"""The Python version check."""
import pytest

from factory import pyversion


def test_happy_a_new_enough_python_passes():
    pyversion.require((3, 9, 0))
    pyversion.require((3, 12, 1))
    pyversion.require()  # the Python running the tests


def test_error_an_old_python_stops_with_one_line_naming_both_versions():
    with pytest.raises(SystemExit) as stop:
        pyversion.require((3, 8, 2), "/usr/bin/python3")
    message = str(stop.value)
    assert "3.9" in message and "3.8.2" in message and "/usr/bin/python3" in message
    assert "\n" not in message


def test_the_check_runs_when_the_package_is_imported(sandbox):
    import subprocess, sys
    code = ("import sys; sys.version_info = (3, 8, 0, 'final', 0); import factory")
    r = subprocess.run([sys.executable, "-c", code], env=sandbox.env, capture_output=True, text=True)
    assert r.returncode == 1 and "needs Python 3.9" in r.stderr


def test_the_stated_minimum_is_the_same_everywhere():
    from pathlib import Path
    root = Path(__file__).resolve().parents[2]
    need = ".".join(map(str, pyversion.MINIMUM))
    assert f'requires-python = ">={need}"' in (root / "pyproject.toml").read_text()
    assert f"python3 ({need}+)" in (root / "INSTALL.md").read_text()
    assert f"Python {need} or newer" in (root / "CONTRIBUTING.md").read_text()
