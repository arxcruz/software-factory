"""Where factory issues go: the engine config, with a project override and a default."""
import pytest

NO_ISSUES = "project: {owner: tester}\nrepos: []\n"


def test_default_is_the_factorys_own_github_project(cli, sandbox):
    sandbox.write_config(NO_ISSUES)
    assert cli.python("get", "factory_issues.type").out.strip() == "github"
    assert cli.python("get", "factory_issues.host").out.strip() == "github.com"
    assert cli.python("get", "factory_issues.repo").out.strip() == "arxcruz/software-factory"


def test_the_engine_config_is_used_without_any_project_config(cli, sandbox):
    sandbox.env["FACTORY_CONFIG"] = str(sandbox.root / "missing.yaml")
    sandbox.write_engine_config("factory_issues: {type: gitlab, host: git.example, repo: me/factory}\n")
    assert cli.python("get", "factory_issues.repo").out.strip() == "me/factory"
    assert cli.python("get", "factory_issues.host").out.strip() == "git.example"


def test_a_github_engine_entry_defaults_its_host(cli, sandbox):
    sandbox.write_config(NO_ISSUES)
    sandbox.write_engine_config("factory_issues: {repo: me/factory}\n")
    assert cli.python("get", "factory_issues.type").out.strip() == "github"
    assert cli.python("get", "factory_issues.host").out.strip() == "github.com"


def test_an_empty_repo_switches_factory_issues_off(cli, sandbox):
    sandbox.write_config(NO_ISSUES)
    sandbox.write_engine_config("factory_issues: {repo: ''}\n")
    assert cli.python("get", "factory_issues.repo").out.strip() == ""
    sandbox.write_engine_config("factory_issues:\n")
    assert cli.python("get", "factory_issues.repo").out.strip() == ""


def test_a_project_that_names_a_repo_overrides_the_engine(cli, sandbox):
    sandbox.write_engine_config("factory_issues: {type: github, repo: me/factory}\n")
    assert cli.python("get", "factory_issues.repo").out.strip() == "acme/factory"
    assert cli.python("get", "factory_issues.type").out.strip() == "gitlab"


def test_an_old_env_file_still_names_the_repo(cli, sandbox):
    sandbox.write_config(NO_ISSUES)
    (sandbox.root / "engine" / ".env").write_text("FACTORY_GITLAB_PROJECT=old/place\n")
    assert cli.python("get", "factory_issues.repo").out.strip() == "old/place"


def test_two_projects_report_to_the_same_repository(cli, sandbox):
    sandbox.write_config(NO_ISSUES)
    sandbox.write_engine_config("factory_issues: {type: github, repo: me/factory}\n")
    first = cli.python("report", "from one", "b")
    sandbox.write_config("project: {owner: other}\nrepos: [{name: x}]\n")
    second = cli.python("report", "from two", "b")
    repos = [c[c.index("--repo") + 1] for c in sandbox.tools.calls("gh")]
    assert repos == ["me/factory", "me/factory"]
    assert "deprecated" not in first.err + second.err


def test_the_wizard_no_longer_asks_for_factory_issues():
    from pathlib import Path
    import factory.setup_wizard as w
    assert "Factory bug reports go to" not in Path(w.__file__).read_text()


def test_the_engine_config_path_can_be_overridden(sandbox, monkeypatch):
    from factory.core import engine_config
    monkeypatch.setenv("FACTORY_ENGINE_CONFIG", str(sandbox.root / "x.yaml"))
    assert engine_config.path() == sandbox.root / "x.yaml"
    monkeypatch.delenv("FACTORY_ENGINE_CONFIG")
    assert str(engine_config.path()).endswith(".config/software-factory/config.yaml")
