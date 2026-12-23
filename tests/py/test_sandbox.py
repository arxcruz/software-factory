"""The test harness itself: isolation and the tool recorder."""
import os
import subprocess


def test_sandbox_is_isolated(sandbox):
    assert sandbox.env["JOBS_DIR"].startswith(str(sandbox.root))
    assert sandbox.env["FACTORY_CONFIG"].startswith(str(sandbox.root))
    assert sandbox.env["HOME"].startswith(str(sandbox.root))
    assert not any(k.startswith("FACTORY_") and k not in (
        "FACTORY_PROFILES_DIR", "FACTORY_AGENT_ENV", "FACTORY_CONFIG", "FACTORY_STUBS",
        "FACTORY_ROOT", "FACTORY_LEGACY", "FACTORY_DIR", "FACTORY_ENGINE_CONFIG",
        "FACTORY_KEY_FILE") for k in sandbox.env)


def test_recorder_keeps_arguments_exactly(sandbox):
    sandbox.tools.reply("glab", "issue create", stdout="https://x/1\n")
    p = subprocess.run(["glab", "issue", "create", "--title", "two words", "--description", ""],
                       env=sandbox.env, capture_output=True, text=True)
    assert p.stdout == "https://x/1\n"
    assert sandbox.tools.calls("glab") == [["issue", "create", "--title", "two words", "--description", ""]]


def test_recorder_answers_with_the_first_matching_rule(sandbox):
    sandbox.tools.reply("gh", "pr view", stdout="one", rc=0)
    sandbox.tools.reply("gh", "pr", stdout="two", rc=3)
    p = subprocess.run(["gh", "pr", "view", "5"], env=sandbox.env, capture_output=True, text=True)
    assert (p.stdout, p.returncode) == ("one", 0)
    p = subprocess.run(["gh", "pr", "list"], env=sandbox.env, capture_output=True, text=True)
    assert (p.stdout, p.returncode) == ("two", 3)


def test_unknown_verb_without_legacy_form_is_an_error(cli):
    try:
        cli("no-such-verb")
    except AssertionError as e:
        assert "no implementation" in str(e)
    else:
        raise AssertionError("expected AssertionError")
