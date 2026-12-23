"""factory refresh: poll a job's merge requests, CI results and comments."""
import json
import subprocess

from conftest import CONFIG, git

ZUUL_OK = ("Build **succeeded** (**check** pipeline / **components** tenant)\n"
           "- tox https://zuul.example/t/components/build/aaa : SUCCESS in 1m\n"
           "https://zuul.example/t/components/buildset/0123abcd\n")
ZUUL_BAD = ("Build **failed** (**check** pipeline / **components** tenant)\n"
            "- tox https://zuul.example/t/components/build/bbb : FAILURE in 1m\n"
            "- docs https://zuul.example/t/components/build/ccc : SUCCESS in 1m\n"
            "https://zuul.example/t/components/buildset/feed0001\n")
ZUUL_INCOMPLETE = ("Build **succeeded** (**check** pipeline / **components** tenant)\n"
                   "- tox https://zuul.example/t/components/build/aaa : SUCCESS in 1m\n"
                   "- validate https://zuul.example/t/components/build/ddd : SKIPPED\n"
                   "https://zuul.example/t/components/buildset/0123abcd\n")


# the people whose comments these tests read: they are trusted by name (anyone else is held back)
TRUST = "trust: {users: [alice, bob, carol, someone]}\n"


def glab_note(body, ts, user="someone", system=False, position=None, nid=1, resolved=None):
    n = {"id": nid, "body": body, "created_at": ts, "author": {"username": user}, "system": system}
    if position:
        n["position"] = position
    if resolved is not None:
        n["resolved"] = resolved
    return n


def gitlab_job(sandbox, repos, ticket="T-1", status="submitted", never_merge=False, mr_state="opened",
               notes=(), mr=None, repo="app"):
    clone, seed, fork = repos.fork_clone(repo)
    git("remote", "set-url", "upstream", f"git@gitlab.example.com:acme/{repo}.git", cwd=clone)
    wt = sandbox.job(ticket) / "worktrees" / repo
    sandbox.make_job(ticket, repos=[{"name": repo, "status": status, "branch": f"factory/{ticket}",
                                     "mr": {"url": f"https://gitlab.example.com/acme/{repo}/-/merge_requests/42",
                                            "number": 42, "state": "opened"}}])
    wt.parent.mkdir(parents=True, exist_ok=True)
    git("worktree", "add", "-q", "-b", f"factory/{ticket}", wt, "main", cwd=clone)
    flags = "flags: [never-merge]" if never_merge else "flags: []"
    sandbox.write_config(CONFIG.split("repos:")[0] + TRUST + f"repos:\n  - {{name: {repo}, {flags}}}\n")
    sandbox.tools.reply("glab", f"api projects/acme%2F{repo}/merge_requests/42/notes", stdout=json.dumps(list(notes)))
    sandbox.tools.reply("glab", f"api projects/acme%2F{repo}/merge_requests/42",
                        stdout=json.dumps(mr or {"state": mr_state, "web_url": f"https://gitlab.example.com/acme/{repo}/-/merge_requests/42"}))
    return wt


def test_usage_needs_a_ticket(cli):
    assert cli.python("refresh").rc == 2


def test_happy_reports_state_and_a_failed_ci_job(cli, sandbox, repos):
    gitlab_job(sandbox, repos, notes=[glab_note(ZUUL_BAD, "2026-01-02T00:00:00Z", user="zuul-bot")])
    r = cli.python("refresh", "T-1")
    assert r.rc == 0
    assert "## app — MR !42 (opened)" in r.out
    assert "   Zuul check: FAILURE  (https://zuul.example/t/components/buildset/feed0001)" in r.out
    assert "     FAILED: tox — https://zuul.example/t/components/build/bbb" in r.out
    assert "docs" not in r.out.split("FAILED")[1] and "No new human comments." in r.out
    assert "checking app MR !42 ..." in r.err


def test_happy_the_state_follows_the_results(cli, sandbox, repos):
    gitlab_job(sandbox, repos, notes=[glab_note(ZUUL_BAD, "2026-01-02T00:00:00Z", user="zuul-bot")])
    cli.python("refresh", "T-1")
    st = sandbox.state("T-1")
    entry = st["repos"][0]
    assert entry["status"] == "ci-failed" and entry["zuul"][0]["failed_jobs"][0]["job"] == "tox"
    assert entry["branch"] == "factory/T-1"  # what the poll did not touch is kept
    assert st["last_checked_at"].endswith("Z")


def test_happy_ci_passing_again_clears_ci_failed(cli, sandbox, repos):
    gitlab_job(sandbox, repos, status="ci-failed", notes=[glab_note(ZUUL_OK, "2026-01-03T00:00:00Z", user="zuul-bot")])
    cli.python("refresh", "T-1")
    assert sandbox.state("T-1")["repos"][0]["status"] == "submitted"


def test_happy_a_never_merge_repo_goes_back_to_its_own_status(cli, sandbox, repos):
    gitlab_job(sandbox, repos, status="ci-failed", never_merge=True,
               notes=[glab_note(ZUUL_OK, "2026-01-03T00:00:00Z", user="zuul-bot")])
    cli.python("refresh", "T-1")
    assert sandbox.state("T-1")["repos"][0]["status"] == "never-merge-submitted"


def test_happy_a_merged_mr_is_merged(cli, sandbox, repos):
    gitlab_job(sandbox, repos, mr_state="merged", notes=[glab_note(ZUUL_BAD, "2026-01-02T00:00:00Z", user="zuul-bot")])
    cli.python("refresh", "T-1")
    assert sandbox.state("T-1")["repos"][0]["status"] == "merged"


def test_happy_only_the_newest_result_per_pipeline_counts(cli, sandbox, repos):
    gitlab_job(sandbox, repos, notes=[glab_note(ZUUL_OK, "2026-01-03T00:00:00Z", user="zuul-bot", nid=2),
                                      glab_note(ZUUL_BAD, "2026-01-02T00:00:00Z", user="zuul-bot", nid=1)])
    r = cli.python("refresh", "T-1")
    assert "Zuul check: SUCCESS" in r.out and "FAILED" not in r.out


def test_happy_a_green_buildset_with_skipped_jobs_is_flagged_incomplete(cli, sandbox, repos):
    gitlab_job(sandbox, repos, notes=[glab_note(ZUUL_INCOMPLETE, "2026-01-03T00:00:00Z", user="zuul-bot")])
    r = cli.python("refresh", "T-1")
    assert "validation INCOMPLETE: 1 non-voting jobs failed/skipped" in r.out
    entry = sandbox.state("T-1")["repos"][0]
    assert entry["validation_incomplete"] is True and entry["validation_incomplete_jobs"] == ["validate"]


def test_happy_human_comments_newer_than_the_last_check_are_new(cli, sandbox, repos):
    gitlab_job(sandbox, repos, notes=[
        glab_note("newer one", "2026-02-02T00:00:00Z", user="alice", nid=3),
        glab_note("system noise", "2026-02-02T00:00:00Z", user="alice", system=True, nid=4),
        glab_note("older", "2026-01-01T00:00:00Z", user="bob", nid=2)])
    st = sandbox.state("T-1")
    st["last_checked_at"] = "2026-01-15T00:00:00Z"
    (sandbox.job("T-1") / "state.json").write_text(json.dumps(st))
    r = cli.python("refresh", "T-1")
    assert "New human comments: 1" in r.out and "- alice (2026-02-02T00:00:00Z): newer one" in r.out
    assert "system noise" not in r.out and "older" not in r.out
    assert [c["id"] for c in sandbox.state("T-1")["repos"][0]["new_comments"]] == [3]


def test_happy_check_since_overrides_the_window(cli, sandbox, repos):
    gitlab_job(sandbox, repos, notes=[glab_note("old news", "2026-01-01T00:00:00Z", user="bob")])
    assert "New human comments: 1" in cli.python("refresh", "T-1", env={"CHECK_SINCE": "2025-01-01T00:00:00Z"}).out
    assert "No new human comments." in cli.python("refresh", "T-1", env={"CHECK_SINCE": "2026-06-01T00:00:00Z"}).out


def test_happy_inline_comments_say_where_they_point(cli, sandbox, repos):
    gitlab_job(sandbox, repos, notes=[glab_note("rename this", "2026-02-02T00:00:00Z", user="alice",
                                               position={"new_path": "a/b.yaml", "new_line": 12}, resolved=True)])
    cli.python("refresh", "T-1")
    c = sandbox.state("T-1")["repos"][0]["new_comments"][0]
    assert (c["file"], c["line"], c["resolved"]) == ("a/b.yaml", 12, True)


def test_happy_github_merges_conversation_inline_and_review_comments(cli, sandbox, repos):
    clone, seed, fork = repos.fork_clone("app")
    git("remote", "set-url", "upstream", "https://github.com/acme/app.git", cwd=clone)
    wt = sandbox.job("T-1") / "worktrees" / "app"
    sandbox.make_job("T-1", repos=[{"name": "app", "status": "submitted",
                                    "mr": {"url": "https://github.com/acme/app/pull/7", "number": 7, "state": "opened"}}])
    wt.parent.mkdir(parents=True, exist_ok=True)
    git("worktree", "add", "-q", "-b", "factory/T-1", wt, "main", cwd=clone)
    sandbox.write_config(CONFIG.split("repos:")[0] + TRUST + "repos:\n  - {name: app, flags: []}\n")
    user =lambda login, typ="User": {"login": login, "type": typ}
    sandbox.tools.reply("gh", "api repos/acme/app/issues/7/comments", stdout=json.dumps([
        {"id": 1, "body": "talk", "created_at": "2026-02-01T00:00:00Z", "user": user("alice")},
        {"id": 2, "body": "bot says", "created_at": "2026-02-01T01:00:00Z", "user": user("ci-bot", "Bot")}]))
    sandbox.tools.reply("gh", "api repos/acme/app/pulls/7/comments", stdout=json.dumps([
        {"id": 3, "body": "inline", "created_at": "2026-02-01T02:00:00Z", "user": user("bob"), "path": "x.py", "line": 4}]))
    sandbox.tools.reply("gh", "api repos/acme/app/pulls/7/reviews", stdout=json.dumps([
        {"id": 4, "body": "looks good", "submitted_at": "2026-02-01T03:00:00Z", "user": user("carol")},
        {"id": 5, "body": "", "submitted_at": "2026-02-01T04:00:00Z", "user": user("dave")}]))
    sandbox.tools.reply("gh", "api repos/acme/app/pulls/7", stdout=json.dumps(
        {"state": "closed", "merged": True, "html_url": "https://github.com/acme/app/pull/7"}))
    r = cli.python("refresh", "T-1")
    assert "## app — MR !7 (merged)" in r.out and "New human comments: 3" in r.out
    got = {c["author"]: c for c in sandbox.state("T-1")["repos"][0]["new_comments"]}
    assert set(got) == {"alice", "bob", "carol"} and got["bob"]["file"] == "x.py" and got["bob"]["line"] == 4
    assert sandbox.state("T-1")["repos"][0]["status"] == "merged"


def test_happy_a_failed_fetch_leaves_an_unknown_state_not_a_crash(cli, sandbox, repos):
    gitlab_job(sandbox, repos)
    sandbox.tools.reply("glab", "api", rc=1)
    sandbox.tools.rules_reset = None
    (sandbox.tools.folder / "glab.rules").write_text(json.dumps([{"prefix": "api", "stdout": "", "stderr": "", "rc": 1}]))
    r = cli.python("refresh", "T-1")
    assert r.rc == 0 and "MR !42 (unknown)" in r.out


def test_happy_no_recorded_mr_has_nothing_to_check(cli, sandbox):
    sandbox.make_job("T-1")
    r = cli.python("refresh", "T-1")
    assert r.rc == 0 and "No submitted MRs recorded for T-1 — nothing to check." in r.out
    assert sandbox.state("T-1")["last_checked_at"].endswith("Z")


def test_error_a_repo_whose_checkout_is_gone(cli, sandbox):
    sandbox.make_job("T-1", repos=[{"name": "app", "mr": {"url": "u", "number": 3}}])
    r = cli.python("refresh", "T-1")
    assert r.rc == 0 and "## app — FAILED to fetch MR !3" in r.out


def test_error_no_such_job(cli):
    r = cli.python("refresh", "NOPE-1")
    assert r.rc == 1 and r.err.strip() == "no such job: NOPE-1"


def test_parity_with_the_script(cli, sandbox, repos):
    gitlab_job(sandbox, repos, notes=[glab_note(ZUUL_BAD, "2026-01-02T00:00:00Z", user="zuul-bot"),
                                      glab_note("please fix", "2026-01-03T00:00:00Z", user="alice", nid=9)])
    a = cli.legacy("refresh", "T-1")
    st_a = sandbox.state("T-1")
    gitlab_job.__wrapped__ if False else None
    # reset the job and run the new command on the same inputs
    st = {k: v for k, v in st_a.items()}
    st["repos"] = [{k: v for k, v in st_a["repos"][0].items() if k in ("name", "status", "branch", "mr")}]
    st["repos"][0]["status"] = "submitted"
    st["repos"][0]["mr"] = {"url": "https://gitlab.example.com/acme/app/-/merge_requests/42", "number": 42, "state": "opened"}
    st.pop("last_checked_at", None)
    (sandbox.job("T-1") / "state.json").write_text(json.dumps(st))
    b = cli.python("refresh", "T-1")
    strip = lambda t: "\n".join(x for x in t.splitlines() if not x.startswith("# check report"))
    assert a.rc == b.rc == 0 and strip(a.out) == strip(b.out)
    final = sandbox.state("T-1")
    for k in ("updated", "last_checked_at"):
        final.pop(k), st_a.pop(k)
    for r in final["repos"]:
        assert r.pop("held") == []  # the script has no trust check; nobody was held back here
    assert final["repos"] == st_a["repos"]


def test_happy_your_own_repository_is_checked_through_its_origin(cli, sandbox, repos):
    gitlab_job(sandbox, repos, notes=[glab_note(ZUUL_BAD, "2026-01-02T00:00:00Z", user="zuul-bot")])
    clone = sandbox.job("T-1") / "worktrees" / "app"
    git("remote", "set-url", "origin", "git@gitlab.example.com:acme/app.git", cwd=clone)
    git("remote", "remove", "upstream", cwd=clone)
    r = cli.python("refresh", "T-1")
    assert r.rc == 0 and "## app — MR !42 (opened)" in r.out
