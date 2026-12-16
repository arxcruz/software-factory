"""factory import profile: a profile made from this clone's agent.env."""
import os


def profile_file(sandbox, name):
    with open(os.path.join(sandbox.env["FACTORY_PROFILES_DIR"], f"{name}.env")) as f:
        return f.read()


def test_usage_needs_an_object_and_a_name(cli):
    assert cli.python("import").rc == 2
    assert cli.python("import", "profile").rc == 2


def test_happy_import_copies_this_clones_agent_env(cli, sandbox, tmp_path):
    src = tmp_path / "agent.env"
    src.write_text("export ANTHROPIC_API_KEY=abc\n")
    sandbox.env["FACTORY_AGENT_ENV"] = str(src)
    r = cli.python("import", "profile", "legacy")
    assert r.rc == 0 and profile_file(sandbox, "legacy") == "export ANTHROPIC_API_KEY=abc\n"


def test_error_import_without_an_agent_env(cli, sandbox):
    r = cli.python("import", "profile", "legacy")
    assert r.rc == 1 and r.err.startswith("no ") and "agent" in r.err
