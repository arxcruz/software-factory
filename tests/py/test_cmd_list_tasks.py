"""factory list tasks: what is waiting for the owner in the tracker."""
import json

import pytest

from conftest import CONFIG


def issue(key, summary="s", project="PROJ", status="To Do"):
    return {"key": key, "fields": {"summary": summary, "project": {"key": project}, "status": {"name": status}}}


@pytest.fixture
def jira(sandbox, tmp_path):
    """A Jira with credentials on disk and a fake curl that answers each query."""
    env = tmp_path / "jira.env"
    env.write_text('export JIRA_URL="https://jira.example"\nexport JIRA_USERNAME="u@example.com"\n'
                   'export JIRA_PASSWORD="tok"\n')
    sandbox.env["JIRA_ENV_FILE"] = str(env)
    sandbox.tools.fake("curl")

    class Jira:
        path = env

        def auth(self, code="200"):
            sandbox.tools.reply("curl", "-s -o /dev/null", stdout=code)

        def assigned(self, *issues, rc=0):
            sandbox.tools.reply("curl", "-sf", contains="currentUser()", stdout=json.dumps({"issues": list(issues)}), rc=rc)

        def labeled(self, *issues, rc=0):
            sandbox.tools.reply("curl", "-sf", contains="factory:todo", stdout=json.dumps({"issues": list(issues)}), rc=rc)
    j = Jira()
    j.auth()
    return j


def test_usage_knows_its_flags(cli):
    assert cli.python("list", "tasks", "--bogus").rc == 2


def without_owner(records):
    """The fields that say who holds a task (assignee, mine) are new; the script never had them."""
    return [{k: v for k, v in r.items() if k not in ("assignee", "mine")} for r in records]


def test_happy_assigned_wins_and_each_task_appears_once(cli, jira):
    jira.assigned(issue("A-1", "mine"), issue("A-2", "also labeled"))
    jira.labeled(issue("A-2", "also labeled"), issue("B-3", "labeled only", status="Backlog"))
    r = cli.python("list", "tasks", "--json")
    assert r.rc == 0
    assert without_owner(r.json()) == [
        {"ticket": "A-1", "summary": "mine", "project": "PROJ", "status": "To Do", "matched": "assigned"},
        {"ticket": "A-2", "summary": "also labeled", "project": "PROJ", "status": "To Do", "matched": "assigned"},
        {"ticket": "B-3", "summary": "labeled only", "project": "PROJ", "status": "Backlog", "matched": "labeled"}]


def test_happy_the_default_output_is_one_line_per_task(cli, jira):
    jira.assigned(issue("A-1", "mine"))
    jira.labeled()
    assert cli.python("list", "tasks").out == "A-1\tTo Do\tassigned\tmine\n"


def test_happy_the_queries_ask_for_the_to_do_category_and_the_prefixed_label(cli, jira, sandbox):
    jira.assigned()
    jira.labeled()
    cli.python("list", "tasks")
    bodies = [c[c.index("-d") + 1] for c in sandbox.tools.calls("curl") if "-d" in c]
    assert json.loads(bodies[0])["jql"] == 'assignee = currentUser() AND statusCategory = "To Do"'
    assert json.loads(bodies[1])["jql"] == 'labels = "factory:todo"'
    assert json.loads(bodies[0])["maxResults"] == 50
    assert any(c[-1] == "https://jira.example/rest/api/3/myself" for c in sandbox.tools.calls("curl"))


def test_happy_out_writes_the_boards_cache_and_prints_nothing(cli, jira, tmp_path):
    jira.assigned(issue("A-1"))
    jira.labeled()
    out = tmp_path / "deep" / "cache.json"
    r = cli.python("list", "tasks", "--out", str(out))
    assert r.rc == 0 and r.out == ""
    assert without_owner(json.loads(out.read_text())) == [
        {"ticket": "A-1", "summary": "s", "project": "PROJ", "status": "To Do", "matched": "assigned"}]


def test_error_a_failed_run_keeps_the_stale_cache(cli, jira, tmp_path):
    out = tmp_path / "cache.json"
    out.write_text('["stale"]')
    jira.auth("401")
    r = cli.python("list", "tasks", "--out", str(out))
    assert r.rc == 1 and out.read_text() == '["stale"]'


def test_error_no_credentials_file(cli, sandbox):
    sandbox.env["JIRA_ENV_FILE"] = "/nonexistent/jira.env"
    r = cli.python("list", "tasks")
    assert r.rc == 1 and "no credentials file at /nonexistent/jira.env" in r.err


def test_error_a_credentials_file_missing_a_value(cli, sandbox, jira):
    jira.path.write_text('export JIRA_URL="https://jira.example"\n')
    r = cli.python("list", "tasks")
    assert r.rc == 1 and "JIRA_USERNAME not set" in r.err


def test_error_bad_credentials_are_loud_not_an_empty_list(cli, jira):
    jira.auth("401")
    r = cli.python("list", "tasks")
    assert r.rc == 1 and "Jira authentication failed (HTTP 401)" in r.err


def test_error_a_failing_query(cli, jira):
    jira.assigned(rc=22)
    r = cli.python("list", "tasks")
    assert r.rc == 1 and "Jira query failed: assignee = currentUser()" in r.err


def test_error_jira_unreachable(cli, jira, sandbox):
    sandbox.tools.reply("curl", "-s -o /dev/null", rc=7)
    r = cli.python("list", "tasks")
    assert r.rc == 1 and "could not reach https://jira.example" in r.err


def test_happy_local_tasks_come_from_markdown_files(cli, sandbox, tmp_path):
    folder = tmp_path / "tasks"
    folder.mkdir()
    (folder / "fix-login.md").write_text("# Fix the login\n\nbody\n")
    (folder / "fix-login.log.md").write_text("noise")
    sandbox.write_config(CONFIG.replace("tracker: {type: jira, project: PROJ}", f"tracker: {{type: local, dir: {folder}}}"))
    r = cli.python("list", "tasks", "--json")
    assert r.rc == 0 and [t["ticket"] for t in r.json()] == ["fix-login"]
    assert r.json()[0]["summary"] == "Fix the login"


def test_parity_with_the_script(cli, jira):
    jira.assigned(issue("A-1", "mine"))
    jira.labeled(issue("B-2", "theirs"))
    a = cli.legacy("list", "tasks")
    b = cli.python("list", "tasks", "--json")
    assert a.rc == b.rc == 0 and json.loads(a.out) == without_owner(json.loads(b.out))
