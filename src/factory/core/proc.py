"""Running other programs. Everything that calls git, glab, gh or a script
goes through here, so a test can see (or fake) every call."""
import subprocess

from factory.errors import FactoryError


def run(cmd, cwd=None, env=None, timeout=None, input=None):
    """Run `cmd`; return the CompletedProcess whatever its exit code was.
    A program that is missing or too slow raises FactoryError."""
    try:
        return subprocess.run([str(c) for c in cmd], cwd=cwd, env=env, timeout=timeout, input=input,
                              capture_output=True, text=True)
    except FileNotFoundError:
        raise FactoryError(f"{cmd[0]}: command not found")
    except subprocess.TimeoutExpired:
        raise FactoryError(f"{cmd[0]}: timed out after {timeout}s")


def check(cmd, **kw):
    """Like run, but a non-zero exit raises FactoryError with the program's own message."""
    p = run(cmd, **kw)
    if p.returncode != 0:
        said = (p.stderr or p.stdout).strip()
        raise FactoryError(said or f"{cmd[0]} failed ({p.returncode})")
    return p


def stream(cmd, cwd=None, env=None):
    """Run `cmd` showing its output as it comes (long git operations). Returns the exit code."""
    try:
        return subprocess.run([str(c) for c in cmd], cwd=cwd, env=env, stdin=subprocess.DEVNULL).returncode
    except FileNotFoundError:
        raise FactoryError(f"{cmd[0]}: command not found")
