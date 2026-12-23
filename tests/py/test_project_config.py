"""answers in, config.yaml out: the core the interview and the board share."""
import pytest
import yaml

from factory import setup_wizard
from factory.core import project_config as pc

FULL = {
    "project": {"name": "Demo", "owner": "alice", "dashboard_port": 9000},
    "prefixes": {"label": "lbl", "branch": "br/"},
    "tracker": {"type": "jira", "project": "ABC", "credentials": "~/creds.env"},
    "ci": {"type": "zuul", "bot": "zuul-bot", "api": "https://zuul.example/api", "tenant": "t1",
           "log_downloader": "local/dl"},
    "policy": {"push": "never"},
    "profiles": {"default": "work", "allowed": "work, oc"},
    "scheduler": {"enabled": True, "interval_minutes": 10},
    "repos": [
        {"name": "app", "origin": "git@gitlab.example.com:alice/app.git",
         "upstream": "git@gitlab.example.com:team/app.git", "default_branch": "develop",
         "checks": "tox -e linters, tox -e docs", "flags": "never-merge"},
        {"name": "docs", "origin": "https://github.com/team/docs.git", "flags": ["context-only"]},
    ],
}


def test_happy_full_answers_make_the_config():
    data = pc.build_config(FULL)
    assert list(data) == ["project", "prefixes", "tracker", "ci", "profiles", "scheduler", "policy", "repos"]
    assert data["project"] == {"name": "Demo", "owner": "alice", "dashboard_port": 9000}
    assert data["profiles"] == {"default": "work", "allowed": ["work", "oc"]}
    assert data["policy"]["push"] == "never" and data["policy"]["open_mr"] == "ask"
    app, docs = data["repos"]
    assert app["forge"] == "gitlab" and app["host"] == "gitlab.example.com"
    assert app["checks"] == ["tox -e linters", "tox -e docs"] and app["flags"] == ["never-merge"]
    assert docs["forge"] == "github" and docs["default_branch"] == "main" and "path" not in docs


def test_happy_the_same_answers_make_the_same_file():
    assert pc.render(pc.build_config(FULL)) == pc.render(pc.build_config(dict(FULL)))


def test_happy_the_file_reads_back_into_the_same_settings(tmp_path):
    path = tmp_path / "config.yaml"
    pc.write(path, pc.build_config(FULL), say=lambda s: None)
    from factory import config
    cfg = config.load(path)
    assert cfg["tracker"]["project"] == "ABC" and cfg["repos"][0]["name"] == "app"
    assert cfg["policy"]["push"] == "never"
    assert (tmp_path / "project.md").read_text() == pc.PROJECT_MD


def test_happy_the_smallest_answers_work():
    data = pc.build_config({"project": {"name": "x"}})
    assert data["tracker"] == {"type": "local", "dir": "tasks"} and data["ci"] == {"type": "none"}
    assert data["repos"] == [] and "profiles" not in data
    assert data["policy"]["new_task"] == "show" and data["policy"]["log_download"] == "auto"


def test_happy_the_scheduler_is_off_unless_asked_for():
    """Unattended work spends agent usage and applies the auto policy while the owner is away."""
    assert pc.build_config({"project": {"name": "x"}})["scheduler"] == {"enabled": False, "interval_minutes": 15}
    on = pc.build_config({"project": {"name": "x"}, "scheduler": {"enabled": True, "interval_minutes": 5}})
    assert on["scheduler"] == {"enabled": True, "interval_minutes": 5}


def test_happy_empty_prefixes_stay_empty():
    data = pc.build_config({"project": {"name": "x"}, "prefixes": {"label": "", "branch": ""}})
    assert data["prefixes"] == {"label": "", "branch": ""}


def test_happy_ci_for_the_forges_is_just_its_type():
    data = pc.build_config({"project": {"name": "x"}, "ci": {"type": "github-actions", "bot": "left over"}})
    assert data["ci"] == {"type": "github-actions"}


def test_happy_runner_and_old_factory_issues_are_kept():
    data = pc.build_config({"project": {"name": "x"}, "runner": {"timeout": 60},
                            "factory_issues": {"repo": "a/b"}})
    assert data["runner"] == {"timeout": 60} and data["factory_issues"] == {"repo": "a/b"}


def test_happy_the_sandbox_settings_survive_a_rewrite():
    # `bin/setup.sh --configure` and `--import` write the whole file again: losing `agent:` would
    # quietly run agents and checks outside the sandbox
    agent = {"launcher": "box run --", "sandbox_checks": "required"}
    assert pc.build_config({"project": {"name": "x"}, "agent": agent})["agent"] == agent
    cfg = __import__("factory.config", fromlist=["normalize"]).normalize({"project": {"name": "x"}, "agent": agent})
    assert pc.ordered(cfg, {})["agent"] == agent


def test_happy_a_repo_with_its_own_path_keeps_it():
    data = pc.build_config({"project": {"name": "x"}, "repos": [{"name": "app", "path": "/abs/app"}]})
    assert data["repos"][0]["path"] == "/abs/app"


@pytest.mark.parametrize("answers,fragment", [
    ({}, "project.name: required"),
    ({"project": {"name": "x", "dashboard_port": "abc"}}, "dashboard_port"),
    ({"project": {"name": "x", "dashboard_port": 70000}}, "is not a port"),
    ({"project": {"name": "x"}, "tracker": {"type": "trello"}}, "tracker.type"),
    ({"project": {"name": "x"}, "tracker": {"type": "jira"}}, "tracker.project: required"),
    ({"project": {"name": "x"}, "tracker": {"type": "github"}}, "tracker.repo"),
    ({"project": {"name": "x"}, "ci": {"type": "jenkins"}}, "ci.type"),
    ({"project": {"name": "x"}, "policy": {"push": "sometimes"}}, "policy.push"),
    ({"project": {"name": "x"}, "policy": {"log_download": "ask"}}, "policy.log_download"),
    ({"project": {"name": "x"}, "policy": {"new_task": "later"}}, "policy.new_task"),
    ({"project": {"name": "x"}, "scheduler": {"interval_minutes": 0}}, "interval_minutes"),
    ({"project": {"name": "x"}, "repos": [{"name": "bad name"}]}, "repos[0] (bad name): name must be"),
    ({"project": {"name": "x"}, "repos": [{"name": "a"}, {"name": "a"}]}, "name is used twice"),
    ({"project": {"name": "x"}, "repos": [{"name": "a", "flags": "sometimes"}]}, "flag 'sometimes'"),
])
def test_error_bad_answers_are_refused_with_the_reason(answers, fragment):
    with pytest.raises(pc.InvalidAnswers) as e:
        pc.build_config(answers)
    assert any(fragment in p for p in e.value.problems) and fragment in str(e.value)


def test_error_every_problem_is_listed_at_once():
    with pytest.raises(pc.InvalidAnswers) as e:
        pc.build_config({"tracker": {"type": "trello"}, "ci": {"type": "jenkins"}})
    assert len(e.value.problems) == 3 and e.value.code == 1


def test_write_keeps_a_backup_of_an_older_file(tmp_path):
    path = tmp_path / "config.yaml"
    path.write_text("old: true\n")
    said = []
    pc.write(path, pc.build_config({"project": {"name": "x"}}), say=said.append)
    assert list(tmp_path.glob("config.yaml.bak-*"))[0].read_text() == "old: true\n"
    assert said[0].startswith("backup: ") and yaml.safe_load(path.read_text())["project"]["name"] == "x"


# ---- the interview: the same file as the answers it collects ---------------

def scripted(monkeypatch, lines):
    it = iter(lines)
    monkeypatch.setattr("builtins.input", lambda prompt="": next(it, ""))


def test_happy_the_interview_makes_what_its_answers_make(monkeypatch, tmp_path, capsys):
    monkeypatch.setattr("factory.core.agent_profiles.names", lambda: ["work", "oc"])  # profiles that exist
    scripted(monkeypatch, [
        "Demo", "alice", "9000", "lbl", "br/", "jira", "ABC", "~/creds.env", "zuul", "zuul-bot",
        "https://zuul.example/api", "t1", "local/dl",
        "auto", "ask", "never", "ask", "auto", "ask", "ask", "never", "ask", "ask", "ask", "ask", "ask", "ask", "auto",
        "auto", "show", "work", "work,oc", "yes", "10",
        "app", "fork", "git@gitlab.example.com:alice/app.git", "git@gitlab.example.com:team/app.git", "develop",
        "tox -e linters, tox -e docs", "never-merge",
        "docs", "own", "https://github.com/team/docs.git", "", "", "context-only", ""])
    path = tmp_path / "config.yaml"
    setup_wizard.do_configure(path)
    expected = pc.build_config(FULL)
    assert path.read_text() == pc.render(expected)
    assert "wrote" in capsys.readouterr().out


def test_happy_running_the_interview_again_with_enter_changes_nothing(monkeypatch, tmp_path):
    path = tmp_path / "config.yaml"
    pc.write(path, pc.build_config(FULL), say=lambda s: None)
    before = path.read_text()
    scripted(monkeypatch, [])
    setup_wizard.do_configure(path)
    assert path.read_text() == before


def test_happy_the_interview_asks_again_for_a_missing_required_answer(monkeypatch, tmp_path, capsys):
    scripted(monkeypatch, ["x", "", "", "", "", "github", "", "acme/issues"])
    answers = None

    def stop(path):
        nonlocal answers
        answers = setup_wizard.interview(path)
    stop(tmp_path / "config.yaml")
    assert answers["tracker"]["repo"] == "acme/issues"
    assert "an answer is needed" in capsys.readouterr().out


def test_happy_a_blank_interview_writes_a_usable_config(monkeypatch, tmp_path):
    scripted(monkeypatch, [])
    path = tmp_path / "proj" / "config.yaml"
    path.parent.mkdir()
    setup_wizard.do_configure(path)
    data = yaml.safe_load(path.read_text())
    assert data["project"]["name"] == "proj" and data["tracker"]["type"] == "local"
    assert data["policy"]["push"] == "ask"


def test_error_an_interview_that_ends_with_bad_answers_stops(monkeypatch, tmp_path):
    monkeypatch.setattr(setup_wizard, "interview", lambda path, name=None, port=None: {"tracker": {"type": "trello"}})
    with pytest.raises(SystemExit) as e:
        setup_wizard.do_configure(tmp_path / "config.yaml")
    assert "invalid answers" in str(e.value) and not (tmp_path / "config.yaml").exists()


def test_happy_the_interview_makes_a_profile_for_a_new_name(monkeypatch, tmp_path, capsys):
    made = []
    monkeypatch.setattr("factory.core.agent_profiles.names", lambda: [])
    monkeypatch.setattr("factory.core.agent_profiles.create", lambda *a: made.append(a) or "x")
    answers = {}
    scripted(monkeypatch, ["Demo"] + [""] * 40)
    # find the profile question by feeding an answer where it is asked: the default profile prompt
    asked = []
    real = setup_wizard.ask
    def spy(prompt, default=""):
        asked.append(prompt)
        if prompt.startswith("  profile to use"):
            return "mine"
        if prompt.startswith("  model"):
            return "gpt-x"
        return real(prompt, default)
    monkeypatch.setattr(setup_wizard, "ask", spy)
    monkeypatch.setattr(setup_wizard, "choose", lambda prompt, options, default: "codex" if "agent for the new profile" in prompt else default)
    setup_wizard.do_configure(tmp_path / "config.yaml")
    assert made == [("mine", "codex", "", "gpt-x")]
    assert "made profile mine" in capsys.readouterr().out
    assert yaml.safe_load((tmp_path / "config.yaml").read_text())["profiles"]["default"] == "mine"


# --- own repository or fork ---------------------------------------------------------------

def repo_answers(**repo):
    return {"project": {"name": "p"}, "repos": [{"name": "app", "origin": "git@github.com:me/app.git", **repo}]}


def test_happy_a_fork_keeps_its_upstream_and_an_own_repo_has_none():
    fork = pc.build_config(repo_answers(fork=True, upstream="git@github.com:them/app.git"))["repos"][0]
    assert fork["upstream"] == "git@github.com:them/app.git"
    own = pc.build_config(repo_answers(fork="no"))["repos"][0]
    assert not own.get("upstream")


def test_happy_not_answering_fork_goes_by_the_upstream():
    assert pc.build_config(repo_answers(upstream="git@github.com:them/app.git"))["repos"][0]["upstream"]
    assert not pc.build_config(repo_answers())["repos"][0].get("upstream")


def test_error_a_fork_without_an_upstream_is_refused():
    with pytest.raises(pc.InvalidAnswers, match="a fork needs the upstream address"):
        pc.build_config(repo_answers(fork=True))


def test_error_an_own_repo_with_an_upstream_is_refused():
    with pytest.raises(pc.InvalidAnswers, match="marked as your own repository"):
        pc.build_config(repo_answers(fork=False, upstream="git@github.com:them/app.git"))


def test_error_fork_must_be_yes_or_no():
    with pytest.raises(pc.InvalidAnswers, match="fork must be yes or no"):
        pc.build_config(repo_answers(fork="maybe"))


def test_happy_the_interview_asks_again_until_a_fork_has_its_upstream(monkeypatch, tmp_path, capsys):
    monkeypatch.setattr("factory.core.agent_profiles.names", lambda: ["work"])
    scripted(monkeypatch, [
        "Demo", "alice", "9000", "lbl", "br/", "jira", "ABC", "~/creds.env", "zuul", "zuul-bot",
        "https://zuul.example/api", "t1", "local/dl",
        "auto", "ask", "never", "ask", "auto", "ask", "ask", "never", "ask", "ask", "ask", "ask", "ask", "ask", "auto",
        "auto", "show", "work", "work", "yes", "10",
        "app", "fork", "git@github.com:me/app.git", "", "git@github.com:them/app.git", "", "", "", ""])
    path = tmp_path / "config.yaml"
    setup_wizard.do_configure(path)
    assert "an answer is needed" in capsys.readouterr().out
    repo = pc.load(path)["repos"][0] if hasattr(pc, "load") else yaml.safe_load(path.read_text())["repos"][0]
    assert repo["upstream"] == "git@github.com:them/app.git"


# ---- editing the trust section -------------------------------------------------------------------

TRUSTED = """\
# my notes
project:
  name: scrubby   # do not rename
  owner: alice
scheduler:
  enabled: false   # off for now
  interval_minutes: 15
extra_section:
  keep: me
repos:
  - name: app
    origin: git@github.com:alice/app.git
    checks: [make test]
"""


def test_happy_editing_trust_changes_only_that_section_and_keeps_a_backup(tmp_path):
    f = tmp_path / "config.yaml"
    f.write_text(TRUSTED)
    assert pc.current(f)["trust"] == {"users": [], "by_permission": True}      # none in the file: the defaults
    assert pc.edit(f, {"trust": {"users": "Bob, carol", "by_permission": "no"}}, lambda s: None) is True
    after = f.read_text()
    assert yaml.safe_load(after)["trust"] == {"users": ["Bob", "carol"], "by_permission": False}
    assert pc.current(f)["trust"] == {"users": ["Bob", "carol"], "by_permission": False}
    for kept in ("# my notes", "  name: scrubby   # do not rename", "  enabled: false   # off for now", "  keep: me"):
        assert kept in after.splitlines()
    assert list(tmp_path.glob("config.yaml.bak-*"))
    pc.edit(f, {"trust": {"users": ["Bob"]}}, lambda s: None)                  # by_permission stays as it was
    assert pc.current(f)["trust"] == {"users": ["Bob"], "by_permission": False}


def test_happy_an_unchanged_trust_leaves_the_file_as_it_is(tmp_path):
    f = tmp_path / "config.yaml"
    f.write_text(TRUSTED)
    pc.edit(f, {"trust": {"users": ["bob"], "by_permission": True}}, lambda s: None)
    written = f.read_text()
    for backup in tmp_path.glob("config.yaml.bak-*"):
        backup.unlink()
    assert pc.edit(f, {"trust": {"users": ["bob"], "by_permission": True}}, lambda s: None) is False
    assert f.read_text() == written and not list(tmp_path.glob("config.yaml.bak-*"))


def test_error_a_bad_login_is_refused_with_the_text_a_new_project_gets(tmp_path):
    f = tmp_path / "config.yaml"
    f.write_text(TRUSTED)
    with pytest.raises(pc.InvalidAnswers) as new:
        pc.build_config({"project": {"name": "x"}, "trust": {"users": ["a b"]}})
    with pytest.raises(pc.InvalidAnswers) as edited:
        pc.edit(f, {"trust": {"users": ["a b"]}}, lambda s: None)
    assert [p for p in new.value.problems if p.startswith("trust.")] == edited.value.problems
    with pytest.raises(pc.InvalidAnswers, match="trust.by_permission"):
        pc.edit(f, {"trust": {"users": [], "by_permission": "maybe"}}, lambda s: None)
    with pytest.raises(pc.InvalidAnswers, match="trust.who"):
        pc.edit(f, {"trust": {"who": 1}}, lambda s: None)
    assert f.read_text() == TRUSTED and not list(tmp_path.glob("config.yaml.bak-*"))
