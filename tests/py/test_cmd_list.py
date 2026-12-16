"""factory list <object>: jobs, tasks, decisions."""
import json



def test_usage_needs_an_object(cli):
    r = cli.python("list")
    assert r.rc == 2
    r = cli.python("list", "widgets")
    assert r.rc == 2 and "invalid choice" in r.err


def test_happy_jobs_one_line_each(cli, sandbox):
    sandbox.make_job("A-1", "done", summary="first",
                     repos=[{"name": "r1", "status": "merged", "mr": {"number": 7}}])
    sandbox.make_job("B-2", "build")
    r = cli.python("list", "jobs")
    assert r.rc == 0
    assert r.out.splitlines() == ["A-1\tdone\tfirst\tr1 !7 (merged)", "B-2\tbuild\t\t"]


def test_happy_jobs_skips_the_project_job(cli, sandbox):
    sandbox.make_job(".project")
    sandbox.make_job("A-1")
    assert cli.python("list", "jobs").out.count("\n") == 1


def test_happy_jobs_matches_the_script(cli, sandbox):
    sandbox.make_job("A-1", "spec", summary="s")
    assert cli.python("list", "jobs").out == cli.legacy("list", "jobs").out


def test_happy_decisions_is_an_empty_list_at_first(cli):
    r = cli.python("list", "decisions")
    assert r.rc == 0 and r.out == "[]\n"


def test_happy_decisions_are_compact_json_and_can_be_filtered(cli, sandbox):
    sandbox.make_job("T-1")
    cli.python("request", "T-1", "a", "first")
    cli.python("request", "T-1", "b", "second")
    cli.python("decide", "1", "approved")
    everything = cli.python("list", "decisions").json()
    assert [d["id"] for d in everything] == [1, 2]
    only = cli.python("list", "decisions", "--pending")
    assert [d["id"] for d in only.json()] == [2] and " " not in only.out.split('"description"')[0]


def test_happy_decisions_match_the_script(cli, sandbox):
    sandbox.make_job("T-1")
    cli.python("request", "T-1", "a", "café — \"q\"")
    assert cli.python("list", "decisions").out == cli.legacy("list", "decisions").out
    assert cli.python("list", "decisions", "--pending").out == cli.legacy("list", "decisions", "--pending").out


def test_happy_worktrees_show_branch_and_uncommitted_files(cli, sandbox, repos):
    repos.plain_clone("app")
    repos.config("app")
    cli.python("checkout", "T-1", "app")
    (sandbox.job("T-1") / "worktrees" / "app" / "new.txt").write_text("x")
    r = cli.python("list", "worktrees", "T-1")
    assert r.rc == 0 and r.out == "app  branch=factory/T-1  dirty-files=1\n"
    assert r.out == cli.legacy("list", "worktrees", "T-1").out


def test_happy_worktrees_of_a_job_without_any_print_nothing(cli, sandbox):
    sandbox.make_job("T-1")
    assert cli.python("list", "worktrees", "T-1").out == ""


def test_usage_worktrees_need_a_ticket(cli):
    assert cli.python("list", "worktrees").rc == 2


def test_error_tasks_without_credentials_say_so(cli, sandbox):
    sandbox.env["JIRA_ENV_FILE"] = "/nonexistent/jira.env"
    r = cli.python("list", "tasks")
    assert r.rc == 1 and "no credentials file" in r.err
