"""factory recheck: tell Zuul to run a job's test-only MR again."""
import os
import time

import pytest

MR = "https://gitlab.example.com/acme/testrepo/-/merge_requests/42"


def job(sandbox, ticket="T-1", url=MR, name="testrepo"):
    return sandbox.make_job(ticket, repos=[{"name": name, "status": "never-merge-submitted", "mr": {"web_url": url}}])


def set_policy(sandbox, value):
    text = open(sandbox.env["FACTORY_CONFIG"]).read()
    sandbox.write_config(text.replace("policy: {recheck_comment: auto}", f"policy: {{recheck_comment: {value}}}"))


def test_usage_needs_a_ticket_and_knows_one_flag(cli):
    assert cli.python("recheck").rc == 2
    assert cli.python("recheck", "T-1", "--bogus").rc == 2


def test_happy_posts_one_comment_on_the_test_only_mr(cli, sandbox):
    job(sandbox)
    r = cli.python("recheck", "T-1")
    assert r.rc == 0 and r.out.strip() == "recheck: posted on acme/testrepo !42"
    [call] = sandbox.tools.calls("glab")
    assert call[:5] == ["mr", "note", "42", "--repo", "acme/testrepo"] and call[5] == "--message"
    assert call[6].startswith("recheck\n\n(bot-generated, posted by the software-factory agent")
    assert (sandbox.job("T-1") / ".recheck-stamp").read_text().strip().isdigit()


def test_happy_a_second_call_inside_the_window_posts_nothing(cli, sandbox):
    job(sandbox)
    cli.python("recheck", "T-1")
    r = cli.python("recheck", "T-1")
    assert r.rc == 0 and "posted within the last 300s — skipping (batch dedup)" in r.out
    assert len(sandbox.tools.calls("glab")) == 1


def test_happy_the_window_can_be_changed(cli, sandbox):
    job(sandbox)
    cli.python("recheck", "T-1")
    (sandbox.job("T-1") / ".recheck-stamp").write_text(f"{int(time.time()) - 10}\n")
    r = cli.python("recheck", "T-1", env={"RECHECK_DEDUP_WINDOW": "5"})
    assert "posted on" in r.out and len(sandbox.tools.calls("glab")) == 2


def test_happy_policy_never_posts_nothing(cli, sandbox):
    job(sandbox)
    set_policy(sandbox, "never")
    r = cli.python("recheck", "T-1", "--approved")
    assert r.rc == 0 and "policy is never" in r.out and not sandbox.tools.calls("glab")


def test_happy_policy_ask_waits_for_approval_then_posts(cli, sandbox):
    job(sandbox)
    set_policy(sandbox, "ask")
    assert "waiting for your approval (policy is ask)" in cli.python("recheck", "T-1").out
    assert not sandbox.tools.calls("glab")
    assert "posted on" in cli.python("recheck", "T-1", "--approved").out


def test_happy_only_zuul_gets_a_recheck(cli, sandbox):
    job(sandbox)
    sandbox.write_config(open(sandbox.env["FACTORY_CONFIG"]).read().replace("type: zuul", "type: github-actions"))
    assert "CI is not zuul — nothing to do" in cli.python("recheck", "T-1").out


def test_happy_repos_that_are_not_test_only_are_ignored(cli, sandbox):
    job(sandbox, name="app")
    assert "no test-only MR recorded for T-1 — nothing to do" in cli.python("recheck", "T-1").out


def test_happy_a_second_repo_of_the_same_name_counts(cli, sandbox):
    job(sandbox, name="testrepo~fix")
    assert "posted on acme/testrepo !42" in cli.python("recheck", "T-1").out


def test_error_a_ticket_cannot_escape_the_jobs_folder(cli):
    for bad in ("../x", "a/b"):
        r = cli.python("recheck", bad)
        assert r.rc == 1 and "invalid ticket" in r.err


def test_error_no_such_job(cli):
    r = cli.python("recheck", "NOPE-1")
    assert r.rc == 1 and r.err.strip() == "recheck: no job NOPE-1"


def test_error_a_failed_post_is_not_stamped_and_fails_when_approved(cli, sandbox):
    job(sandbox)
    sandbox.tools.reply("glab", "mr note", rc=1)
    r = cli.python("recheck", "T-1", "--approved")
    assert r.rc == 1 and "glab mr note failed for acme/testrepo !42 (continuing)" in r.err
    assert "posted 0 of 1" in r.err
    assert not (sandbox.job("T-1") / ".recheck-stamp").exists()
    assert cli.python("recheck", "T-1").rc == 0  # unapproved, auto: warns but does not fail


def test_parity_with_the_script(cli, sandbox):
    job(sandbox, "A-1")
    job(sandbox, "B-1")
    a, b = cli.legacy("recheck", "A-1"), cli.python("recheck", "B-1")
    assert (a.rc, a.out, a.err) == (b.rc, b.out, b.err)
    assert sandbox.tools.calls("glab")[0] == sandbox.tools.calls("glab")[1]
