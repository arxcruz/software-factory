"""The seam for running agents in a sandbox: a launcher program in front of the agent's command."""
import pytest

from factory import runner


class Adapter:
    name = "fake"

    def environment(self, env, config_dir, **kw):
        return dict(env)

    def command(self, env, prompt, **kw):
        return ["agent-bin", "--prompt", prompt]

    def model(self, env):
        return ""

    def parse(self, lines):
        return {"ok": True, "text": "done", "error": ""}


@pytest.fixture
def started(monkeypatch):
    seen = {}

    class Proc:
        pid, returncode = 1, 0

        def wait(self, timeout=None):
            return 0

    def popen(cmd, **kw):
        seen.update(cmd=cmd, env=kw["env"], cwd=kw["cwd"])
        return Proc()
    monkeypatch.setattr(runner.subprocess, "Popen", popen)
    monkeypatch.delenv("FACTORY_AGENT_LAUNCHER", raising=False)
    return seen


def run(tmp_path):
    (tmp_path / "runs").mkdir(exist_ok=True)
    return runner.run_agent(Adapter(), {"PATH": "/usr/bin"}, "hello", tmp_path, tmp_path / "runs" / "x.jsonl", 5)


def test_happy_without_a_launcher_the_agent_starts_directly(started, tmp_path):
    run(tmp_path)
    assert started["cmd"] == ["agent-bin", "--prompt", "hello"] and started["env"]["FACTORY_AGENT"] == "1"


def test_happy_a_launcher_goes_in_front_and_the_agent_marker_is_set_again_inside(started, tmp_path, monkeypatch):
    monkeypatch.setenv("FACTORY_AGENT_LAUNCHER", "box run --net off --")
    run(tmp_path)
    assert started["cmd"] == ["box", "run", "--net", "off", "--", "env", "FACTORY_AGENT=1",
                              "agent-bin", "--prompt", "hello"]
    assert started["env"]["FACTORY_AGENT"] == "1" and started["cwd"] == tmp_path


def test_happy_the_launcher_can_come_from_the_project_config(started, tmp_path, monkeypatch):
    monkeypatch.setattr(runner.config, "load", lambda *a: {"agent": {"launcher": "sbx --"}})
    run(tmp_path)
    assert started["cmd"][:2] == ["sbx", "--"]


def test_happy_quotes_in_the_launcher_are_kept(started, tmp_path, monkeypatch):
    monkeypatch.setenv("FACTORY_AGENT_LAUNCHER", "box --mount '/my dir:/work' --")
    assert runner.agent_launcher() == ["box", "--mount", "/my dir:/work", "--"]


def test_error_a_launcher_that_is_not_installed_says_which(started, tmp_path, monkeypatch):
    monkeypatch.setenv("FACTORY_AGENT_LAUNCHER", "nosuchbox --")

    def missing(cmd, **kw):
        raise FileNotFoundError(2, "No such file or directory")
    monkeypatch.setattr(runner.subprocess, "Popen", missing)
    with pytest.raises(runner.RunnerError, match="could not start nosuchbox"):
        run(tmp_path)


def test_error_a_launcher_with_an_open_quote_is_refused_before_anything_starts(started, tmp_path, monkeypatch):
    monkeypatch.setenv("FACTORY_AGENT_LAUNCHER", "box 'oops")
    with pytest.raises(runner.RunnerError, match="not a valid command line"):
        run(tmp_path)
    assert "cmd" not in started


# The repository's checks go through the same launcher (see test_cmd_verify.py). When they cannot
# run at all, the build stops at once: another attempt by the builder would change nothing.

def test_error_checks_that_cannot_run_stop_the_build_instead_of_asking_the_builder_again(tmp_path, monkeypatch):
    from factory import fixer
    from factory.core import verify

    def unrunnable(*a, **k):
        raise verify.ChecksUnrunnable("could not start nosuchbox to run the checks: not found")
    monkeypatch.setattr(fixer.verify, "run", unrunnable)
    with pytest.raises(fixer.FixError, match="could not start nosuchbox") as e:
        fixer.gate(tmp_path / "T-1", "app")
    assert e.value.signal == "checks-unrunnable"


def test_happy_other_gate_errors_still_count_as_a_failed_check(tmp_path, monkeypatch):
    from factory import fixer
    from factory.errors import FactoryError

    def no_worktree(*a, **k):
        raise FactoryError("no worktree for app (job T-1)")
    monkeypatch.setattr(fixer.verify, "run", no_worktree)
    assert fixer.gate(tmp_path / "T-1", "app") == (False, "no worktree for app (job T-1)\n")


def test_happy_the_boards_progress_line_says_when_the_checks_are_not_sandboxed(monkeypatch):
    from factory.core import verify
    monkeypatch.delenv("FACTORY_AGENT_LAUNCHER", raising=False)
    monkeypatch.setattr(runner.config, "load", lambda *a: {"repos": [{"name": "app", "checks": ["make test"]},
                                                                     {"name": "docs", "checks": []}]})
    assert verify.unsandboxed_note("app") == " (not sandboxed: on this machine as you)"
    assert verify.unsandboxed_note("docs") == "", "nothing runs, so there is nothing to warn about"
    monkeypatch.setenv("FACTORY_AGENT_LAUNCHER", "box --")
    assert verify.unsandboxed_note("app") == ""
    monkeypatch.setenv("FACTORY_AGENT_LAUNCHER", "box 'oops")
    assert verify.unsandboxed_note("app") == "", "a bad launcher is reported by the run itself, not here"



def test_happy_the_agent_keeps_its_own_launcher_when_the_checks_have_another(started, tmp_path, monkeypatch):
    monkeypatch.setattr(runner.config, "load", lambda *a: {"agent": {"checks_launcher": "bin/sandbox-macos"}})
    run(tmp_path)
    assert started["cmd"] == ["agent-bin", "--prompt", "hello"], "sandbox-exec allows no network: not for the agent"


def test_happy_a_relative_launcher_is_one_the_factory_ships(monkeypatch):
    from factory.core import launcher, paths
    monkeypatch.setattr(runner.config, "load", lambda *a: {"agent": {"checks_launcher": "bin/sandbox-macos"}})
    monkeypatch.delenv("FACTORY_CHECKS_LAUNCHER", raising=False)
    assert launcher.checks_command() == [str(paths.ENGINE / "bin" / "sandbox-macos")]
    assert (paths.ENGINE / "bin" / "sandbox-macos").is_file()


def test_happy_without_a_checks_launcher_the_checks_use_the_agents(monkeypatch):
    from factory.core import launcher
    monkeypatch.delenv("FACTORY_CHECKS_LAUNCHER", raising=False)
    monkeypatch.setenv("FACTORY_AGENT_LAUNCHER", "box --")
    assert launcher.checks_command() == ["box", "--"]
