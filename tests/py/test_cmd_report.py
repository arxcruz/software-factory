"""factory report: file a factory problem as an issue."""
import pytest


def test_usage_needs_a_title_and_help_exits_clean(cli):
    assert cli.python("report").rc == 2
    r = cli.python("report", "--help")
    assert r.rc == 0 and "title" in r.out


def test_usage_a_flag_cannot_become_a_title(cli):
    assert cli.python("report", "--oops").rc == 2


def test_happy_files_a_gitlab_issue_with_a_literal_body(cli, sandbox):
    sandbox.tools.reply("glab", "issue create", stdout="https://gitlab.example.com/acme/factory/-/issues/9\n")
    r = cli.python("report", "Title with spaces", "the body")
    assert r.rc == 0 and r.out.strip().endswith("/issues/9")
    assert sandbox.tools.calls("glab") == [["issue", "create", "--repo", "acme/factory", "--title",
                                            "Title with spaces", "--description", "the body",
                                            "--label", "factory-bug"]]


def test_happy_the_body_can_come_from_a_file(cli, sandbox, tmp_path):
    f = tmp_path / "body.md"
    f.write_text("from a file\nline two\n")
    cli.python("report", "T", str(f), "factory-improvement")
    call = sandbox.tools.calls("glab")[0]
    assert call[call.index("--description") + 1] == "from a file\nline two"
    assert call[call.index("--label") + 1] == "factory-improvement"


def test_happy_the_body_comes_from_stdin_by_default_and_with_a_dash(cli, sandbox):
    cli.python("report", "T", stdin="typed in\n")
    cli.python("report", "T", "-", stdin="again\n")
    bodies = [c[c.index("--description") + 1] for c in sandbox.tools.calls("glab")]
    assert bodies == ["typed in", "again"]


def test_happy_the_alias_bug_works(cli, sandbox):
    assert cli.python("bug", "T", "b").rc == 0
    assert sandbox.tools.calls("glab")


def test_happy_a_self_hosted_forge_gets_its_host(cli, sandbox, monkeypatch):
    sandbox.write_config(open(sandbox.env["FACTORY_CONFIG"]).read().replace(
        "factory_issues: {repo: acme/factory}", "factory_issues: {repo: acme/factory, host: git.example}"))
    import subprocess
    seen = {}
    real = subprocess.run

    def spy(cmd, **kw):
        seen["host"] = (kw.get("env") or {}).get("GITLAB_HOST")
        return real(cmd, **kw)
    monkeypatch.setattr(subprocess, "run", spy)
    cli.python("report", "T", "b")
    assert seen["host"] == "git.example"


def test_happy_github_issues_use_gh(cli, sandbox):
    sandbox.write_config(open(sandbox.env["FACTORY_CONFIG"]).read().replace(
        "factory_issues: {repo: acme/factory}", "factory_issues: {repo: acme/factory, type: github}"))
    assert cli.python("report", "T", "b").rc == 0
    call = sandbox.tools.calls("gh")[0]
    assert call[:4] == ["issue", "create", "--repo", "acme/factory"] and "--body" in call
    assert not sandbox.tools.calls("glab")


def test_error_issues_switched_off(cli, sandbox):
    sandbox.write_config(open(sandbox.env["FACTORY_CONFIG"]).read().replace("factory_issues: {repo: acme/factory}\n", ""))
    sandbox.write_engine_config("factory_issues: {repo: ''}\n")
    r = cli.python("report", "T", "b")
    assert r.rc == 1 and "set factory_issues.repo" in r.err and not sandbox.tools.calls("glab")
    assert not sandbox.tools.calls("gh")


def test_error_the_tool_failing_gives_a_hint(cli, sandbox):
    sandbox.tools.reply("glab", "issue create", rc=1)
    r = cli.python("report", "T", "b")
    assert r.rc == 1 and r.err.strip().splitlines()[-1] == "could not create issue (glab auth?)"
    sandbox.write_config(open(sandbox.env["FACTORY_CONFIG"]).read().replace(
        "factory_issues: {repo: acme/factory}", "factory_issues: {repo: acme/factory, type: github}"))
    sandbox.tools.reply("gh", "issue create", rc=1)
    sandbox.tools.reply("gh", "label create", rc=1)
    assert "gh auth? does the label exist?" in cli.python("report", "T", "b").err


def test_happy_a_missing_github_label_is_made_and_the_issue_filed_again(cli, sandbox):
    sandbox.write_engine_config("factory_issues: {type: github, repo: acme/factory}\n")
    sandbox.write_config("repos: []\n")
    sandbox.tools.reply("gh", "issue create", rc=1, stderr="label not found\n")
    assert cli.python("report", "T", "b", "factory-improvement").rc == 1  # still failing after the retry
    verbs = [c[:2] for c in sandbox.tools.calls("gh")]
    assert verbs == [["issue", "create"], ["label", "create"], ["issue", "create"]]
    assert sandbox.tools.calls("gh")[1][2] == "factory-improvement"


def test_happy_the_project_override_warns(cli, sandbox):
    r = cli.python("report", "T", "b")
    assert r.rc == 0 and "deprecated" in r.err


def test_parity_with_the_script(cli, sandbox):
    sandbox.tools.reply("glab", "issue create", stdout="https://x/1\n")
    a = cli.legacy("report", "T", "body text")
    b = cli.python("report", "T", "body text")
    assert (a.rc, a.out) == (b.rc, b.out)
    calls = sandbox.tools.calls("glab")
    assert calls[0] == calls[1]
