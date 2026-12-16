"""factory create profile / import profile / list profiles."""
import os
import stat
import subprocess

import pytest


def profile_file(sandbox, name):
    with open(os.path.join(sandbox.env["FACTORY_PROFILES_DIR"], f"{name}.env")) as f:
        return f.read()


def test_usage_needs_a_name(cli):
    assert cli.python("create", "profile").rc == 2
    assert cli.python("import", "profile").rc == 2
    assert cli.python("create", "profile", "x", "--agent", "gpt").rc == 2


def test_happy_a_claude_profile(cli, sandbox):
    r = cli.python("create", "profile", "work", "--config-dir", "/acct/work", "--model", "opus")
    path = os.path.join(sandbox.env["FACTORY_PROFILES_DIR"], "work.env")
    assert r.rc == 0 and r.out.strip() == f"wrote {path}"
    assert profile_file(sandbox, "work").splitlines() == [
        "FACTORY_AGENT_TYPE=claude", "export CLAUDE_CONFIG_DIR=/acct/work", "FACTORY_MODEL=opus"]
    assert stat.S_IMODE(os.stat(path).st_mode) == 0o600  # profiles can hold credentials


def test_happy_an_opencode_profile_with_a_provider_model(cli, sandbox):
    cli.python("create", "profile", "oc", "--agent", "opencode", "--model", "my/glm")
    assert profile_file(sandbox, "oc").splitlines() == ["FACTORY_AGENT_TYPE=opencode", "FACTORY_MODEL=my/glm"]


def test_happy_odd_values_stay_one_word_when_the_file_is_sourced(cli, sandbox):
    cli.python("create", "profile", "odd", "--config-dir", "/a b/c'd", "--model", "x y")
    path = os.path.join(sandbox.env["FACTORY_PROFILES_DIR"], "odd.env")
    out = subprocess.run(["bash", "-c", 'source "$1"; printf "%s|%s" "$CLAUDE_CONFIG_DIR" "$FACTORY_MODEL"', "x", path],
                         capture_output=True, text=True).stdout
    assert out == "/a b/c'd|x y"


@pytest.mark.parametrize("bad", ["", "-x", "a b", "a/b", ".hidden"])
def test_error_bad_names_are_refused(cli, bad):
    r = cli.python("create", "profile", bad)
    assert r.rc in (1, 2)


def test_error_an_existing_profile_is_not_overwritten(cli, sandbox):
    cli.python("create", "profile", "work", "--model", "a")
    r = cli.python("create", "profile", "work", "--model", "b")
    assert r.rc == 1 and r.err.startswith("exists: ")
    assert "FACTORY_MODEL=a" in profile_file(sandbox, "work")


def test_happy_list_prints_the_names_sorted(cli, sandbox):
    assert cli.python("list", "profiles").out == ""
    for n in ("b", "a"):
        cli.python("create", "profile", n)
    assert cli.python("list", "profiles").out == "a\nb\n"


def test_parity_with_the_script(cli, sandbox):
    from conftest import ROOT
    subprocess.run([str(ROOT / "bin" / "profile.sh"), "new", "o", "--model", "m"], env=sandbox.env,
                   capture_output=True, text=True)
    cli.python("create", "profile", "n", "--model", "m")
    assert profile_file(sandbox, "o") == profile_file(sandbox, "n")
