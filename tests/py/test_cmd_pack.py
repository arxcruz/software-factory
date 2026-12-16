"""factory show pack / show prompt / init pack / pull pack / list agents."""
import subprocess


def test_usage_objects_and_arguments(cli):
    assert cli.python("show", "prompt").rc == 2
    assert cli.python("init", "pack").rc == 2
    assert cli.python("pull", "pack", "--bogus").rc == 2


def test_happy_with_no_pack_only_the_builtin_agents(cli):
    r = cli.python("show", "pack")
    assert r.rc == 0 and "no pack configured: built-in agents only" in r.out
    agents = cli.python("list", "agents")
    assert agents.rc == 0 and "rca" in agents.out and "built-in" in agents.out


def test_happy_a_prompt_is_the_agents_own_text(cli):
    r = cli.python("show", "prompt", "rca")
    assert r.rc == 0 and r.out.startswith("# Root cause analysis") and "factory" in r.out


def test_error_pull_needs_a_remote_pack(cli):
    r = cli.python("pull", "pack")
    assert r.rc == 1 and "sync is for a remote pack" in r.err


def test_parity_with_the_script(cli, sandbox):
    from conftest import ROOT
    old = subprocess.run([str(ROOT / "bin" / "pack.sh"), "agents"], env=sandbox.env, capture_output=True, text=True)
    new = cli.python("list", "agents")
    assert old.returncode == new.rc == 0 and old.stdout == new.out
