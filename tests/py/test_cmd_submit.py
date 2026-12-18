"""factory submit: open a merge request for a job's branch."""
import json

import pytest
from conftest import CONFIG, git

MR = "https://gitlab.example.com/acme/app/-/merge_requests/42"
PR = "https://github.com/acme/app/pull/7"


def setup_job(sandbox, repos, forge="gitlab", name="app", ticket="T-1", never_merge=False):
    """A job with a worktree on its factory branch, pushed to a local bare origin."""
    clone, seed, fork = repos.fork_clone(name)
    flags = "flags: [never-merge], " if never_merge else ""
    sandbox.write_config(CONFIG.split("repos:")[0] + f"repos:\n  - {{name: {name}, forge: {forge}, {flags}}}\n")
    sandbox.make_job(ticket)
    from factory.core.jsonio import write_json  # noqa: F401
    assert sandbox.job(ticket).is_dir()
    # the job's worktree, made the way `factory checkout` makes it
    import subprocess
    p = subprocess.run(["git", "-C", str(clone), "worktree", "add", "-b", f"factory/{ticket}",
                        str(sandbox.job(ticket) / "worktrees" / name), "main"],
                       capture_output=True, text=True)
    assert p.returncode == 0, p.stderr
    wt = sandbox.job(ticket) / "worktrees" / name
    repos.commit(wt, "the change")
    st = sandbox.state(ticket)
    st["repos"] = [{"name": name, "branch": f"factory/{ticket}", "status": "scoped"}]
    (sandbox.job(ticket) / "state.json").write_text(json.dumps(st))
    return wt, fork


def test_usage_needs_ticket_repo_and_title(cli):
    assert cli.python("submit").rc == 2
    assert cli.python("submit", "T-1", "app").rc == 2
    assert cli.python("submit", "T-1", "app", "t", "--bogus").rc == 2


def test_happy_gitlab_pushes_opens_and_records_the_mr(cli, sandbox, repos):
    wt, fork = setup_job(sandbox, repos)
    sandbox.tools.reply("glab", "mr create", stdout=f"Creating merge request\n{MR}\n")
    r = cli.python("submit", "T-1", "app", "My title")
    assert r.rc == 0 and MR in r.out
    assert "factory/T-1" in git("branch", "--list", cwd=fork)
    call = sandbox.tools.calls("glab")[0]
    assert call == ["mr", "create", "--source-branch", "factory/T-1", "--target-branch", "main",
                    "--title", "My title", "--yes"]
    entry = sandbox.state("T-1")["repos"][0]
    assert entry["status"] == "submitted"
    assert entry["mr"] == {"url": MR, "number": 42, "state": "opened", "web_url": MR}


def test_happy_a_multi_word_description_stays_one_argument(cli, sandbox, repos, tmp_path):
    setup_job(sandbox, repos)
    sandbox.tools.reply("glab", "mr create", stdout=MR + "\n")
    d = tmp_path / "d.md"
    d.write_text("first line\n\nsecond paragraph with spaces\n")
    cli.python("submit", "T-1", "app", "A title with spaces", str(d))
    call = sandbox.tools.calls("glab")[0]
    assert call[call.index("--title") + 1] == "A title with spaces"
    assert call[call.index("--description") + 1] == "first line\n\nsecond paragraph with spaces"


def test_happy_depends_on_trailers_are_added_once_and_written_back(cli, sandbox, repos, tmp_path):
    setup_job(sandbox, repos)
    sandbox.tools.reply("glab", "mr create", stdout=MR + "\n")
    d = tmp_path / "d.md"
    d.write_text("body\n")
    args = ("submit", "T-1", "app", "t", str(d), "--depends-on", "https://x/dep/1", "--depends-on", "https://x/dep/12")
    r = cli.python(*args)
    assert f"description (with Depends-On trailers) written to {d}" in r.out
    assert d.read_text() == "body\n\nDepends-On: https://x/dep/1\n\nDepends-On: https://x/dep/12\n"
    before = d.read_text()
    r = cli.python(*args)
    assert "written to" not in r.out and d.read_text() == before


def test_happy_a_url_that_prefixes_another_is_not_already_present(cli, sandbox, repos, tmp_path):
    setup_job(sandbox, repos)
    sandbox.tools.reply("glab", "mr create", stdout=MR + "\n")
    d = tmp_path / "d.md"
    d.write_text("body\n\nDepends-On: https://x/dep/12\n")
    cli.python("submit", "T-1", "app", "t", str(d), "--depends-on", "https://x/dep/1")
    assert d.read_text().rstrip().endswith("Depends-On: https://x/dep/1")


def test_happy_trailers_without_a_description_file_get_one_in_the_job(cli, sandbox, repos):
    setup_job(sandbox, repos)
    sandbox.tools.reply("glab", "mr create", stdout=MR + "\n")
    cli.python("submit", "T-1", "app", "t", "--depends-on", "https://x/dep/1")
    assert (sandbox.job("T-1") / "mr-app-description.md").read_text() == "Depends-On: https://x/dep/1\n"


def test_happy_no_trailers_leaves_everything_untouched(cli, sandbox, repos, tmp_path):
    setup_job(sandbox, repos)
    sandbox.tools.reply("glab", "mr create", stdout=MR + "\n")
    d = tmp_path / "d.md"
    d.write_text("body")
    cli.python("submit", "T-1", "app", "t", str(d))
    assert d.read_text() == "body" and not (sandbox.job("T-1") / "mr-app-description.md").exists()


def test_happy_a_never_merge_repo_gets_its_own_status(cli, sandbox, repos):
    setup_job(sandbox, repos, never_merge=True)
    sandbox.tools.reply("glab", "mr create", stdout=MR + "\n")
    cli.python("submit", "T-1", "app", "t")
    assert sandbox.state("T-1")["repos"][0]["status"] == "never-merge-submitted"


def test_happy_github_opens_a_pull_request_from_the_fork(cli, sandbox, repos):
    wt, fork = setup_job(sandbox, repos, forge="github")
    git("remote", "set-url", "upstream", "git@github.com:acme/app.git", cwd=wt)
    git("remote", "set-url", "--push", "upstream", "/dev/null", cwd=wt)
    git("remote", "set-url", "origin", "git@github.com:me/app.git", cwd=wt)
    git("remote", "set-url", "--push", "origin", str(fork), cwd=wt)
    sandbox.tools.reply("gh", "pr create", stdout=PR + "\n")
    r = cli.python("submit", "T-1", "app", "t", "")
    assert r.rc == 0
    call = sandbox.tools.calls("gh")[0]
    assert call == ["pr", "create", "--repo", "acme/app", "--head", "me:factory/T-1", "--base", "main", "--title", "t"]
    assert sandbox.state("T-1")["repos"][0]["mr"]["number"] == 7


def test_happy_the_forge_falls_back_to_the_origin_url(cli, sandbox, repos):
    wt, fork = setup_job(sandbox, repos)
    sandbox.write_config(CONFIG)  # the repo is not in config any more
    git("remote", "set-url", "origin", "git@gitlab.example.com:me/app.git", cwd=wt)
    git("remote", "set-url", "--push", "origin", str(fork), cwd=wt)
    sandbox.tools.reply("glab", "mr create", stdout=MR + "\n")
    assert cli.python("submit", "T-1", "app", "t").rc == 0


def test_happy_the_test_only_mr_is_told_to_recheck(cli, sandbox, repos):
    setup_job(sandbox, repos)
    sandbox.tools.reply("glab", "mr create", stdout=MR + "\n")
    st = sandbox.state("T-1")
    st["repos"].append({"name": "testrepo", "status": "never-merge-submitted",
                        "mr": {"web_url": "https://gitlab.example.com/acme/testrepo/-/merge_requests/9"}})
    (sandbox.job("T-1") / "state.json").write_text(json.dumps(st))
    sandbox.write_config(open(sandbox.env["FACTORY_CONFIG"]).read() + "  - {name: testrepo, flags: [never-merge]}\n")
    r = cli.python("submit", "T-1", "app", "t")
    assert "recheck: posted on acme/testrepo !9" in r.out


def test_error_no_worktree(cli, sandbox):
    sandbox.make_job("T-1")
    r = cli.python("submit", "T-1", "app", "t")
    assert r.rc == 1 and r.err.strip() == "no worktree for app (job T-1)"


def test_error_a_default_branch_is_refused(cli, sandbox, repos):
    wt, _ = setup_job(sandbox, repos)
    sandbox.write_config(CONFIG.split("repos:")[0] + "repos:\n  - {name: app, forge: gitlab, default_branch: factory/T-1}\n")
    r = cli.python("submit", "T-1", "app", "t")
    assert r.rc == 1 and "'factory/T-1' is a default branch" in r.err and not sandbox.tools.calls("glab")


def test_error_a_branch_that_is_not_ours_is_refused(cli, sandbox, repos):
    wt, _ = setup_job(sandbox, repos)
    git("checkout", "-q", "-b", "somebody-elses", cwd=wt)
    r = cli.python("submit", "T-1", "app", "t")
    assert r.rc == 1 and "is not a factory branch of T-1" in r.err


def test_error_an_unknown_forge(cli, sandbox, repos):
    wt, fork = setup_job(sandbox, repos)
    sandbox.write_config(CONFIG)
    r = cli.python("submit", "T-1", "app", "t")
    assert r.rc == 1 and "unknown forge for origin" in r.err


def test_error_a_failing_glab_reports_its_output_and_records_nothing(cli, sandbox, repos):
    setup_job(sandbox, repos)
    sandbox.tools.reply("glab", "mr create", stderr="boom: no permission\n", rc=1)
    r = cli.python("submit", "T-1", "app", "t")
    assert r.rc == 1 and "boom: no permission" in r.err and "glab mr create failed" in r.err
    assert "mr" not in sandbox.state("T-1")["repos"][0]


def test_error_a_failed_push_stops_before_opening(cli, sandbox, repos):
    wt, _ = setup_job(sandbox, repos)
    git("remote", "set-url", "origin", "/nonexistent.git", cwd=wt)
    r = cli.python("submit", "T-1", "app", "t")
    assert r.rc == 1 and not sandbox.tools.calls("glab")


def test_parity_with_the_script(cli, sandbox, repos, tmp_path):
    for t in ("A-1", "B-1"):
        setup_job(sandbox, repos, ticket=t, name="app" if t == "A-1" else "app2")
    sandbox.write_config(CONFIG.split("repos:")[0] + "repos:\n  - {name: app, forge: gitlab}\n  - {name: app2, forge: gitlab}\n")
    sandbox.tools.reply("glab", "mr create", stdout=MR + "\n")
    a = cli.legacy("submit", "A-1", "app", "t", "--depends-on", "https://x/d/1")
    b = cli.python("submit", "B-1", "app2", "t", "--depends-on", "https://x/d/1")
    assert a.rc == b.rc == 0 and MR in a.out and MR in b.out
    ca, cb = sandbox.tools.calls("glab")[:2]
    assert ca[:2] == cb[:2] == ["mr", "create"] and ca[ca.index("--description") + 1] == cb[cb.index("--description") + 1]


def test_happy_github_opens_the_pull_request_inside_your_own_repository(cli, sandbox, repos):
    """No fork: no upstream remote, the pull request goes to the repository itself."""
    wt, fork = setup_job(sandbox, repos, forge="github")
    git("remote", "remove", "upstream", cwd=wt)
    git("remote", "set-url", "origin", "git@github.com:me/app.git", cwd=wt)
    git("remote", "set-url", "--push", "origin", str(fork), cwd=wt)
    sandbox.tools.reply("gh", "pr create", stdout=PR + "\n")
    assert cli.python("submit", "T-1", "app", "t", "").rc == 0
    assert sandbox.tools.calls("gh")[0] == ["pr", "create", "--repo", "me/app", "--head", "me:factory/T-1",
                                            "--base", "main", "--title", "t"]
