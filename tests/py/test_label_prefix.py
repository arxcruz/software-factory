"""#49: the label prefix can be set, and changing it asks before renaming the labels on existing tasks."""
import json
import subprocess

import pytest
import yaml

from factory import tracker, trackers
from factory.core import project_config as pc, relabel

from test_hub import box, call, server  # noqa: F401  (the hub fixtures)
from test_cmd_edit import made


FILE = """\
project:
  name: p
tracker:
  type: github
  repo: o/r
  host: github.example
prefixes:
  label: factory
  branch: factory/
"""


@pytest.fixture
def cfg(tmp_path):
    f = tmp_path / "config.yaml"
    f.write_text(FILE)
    (tmp_path / "jobs" / "issue-1").mkdir(parents=True)
    (tmp_path / "jobs" / "issue-2").mkdir()
    (tmp_path / "jobs" / ".hidden").mkdir()
    return f


# ---------- editing the prefixes ----------

def test_happy_current_shows_the_real_prefixes_even_when_the_file_has_none(tmp_path):
    f = tmp_path / "config.yaml"
    f.write_text("project:\n  name: p\n")
    assert pc.current(f)["prefixes"] == {"label": "factory", "branch": "factory/"}


def test_happy_the_prefixes_are_edited_and_the_rest_stays(cfg):
    pc.edit(cfg, {"prefixes": {"label": "team"}}, lambda s: None)
    got = yaml.safe_load(cfg.read_text())
    assert got["prefixes"] == {"label": "team", "branch": "factory/"} and got["tracker"]["repo"] == "o/r"


@pytest.mark.parametrize("change,message", [({"label": "has space"}, "prefixes.label"),
                                            ({"label": "a:b"}, "prefixes.label"),
                                            ({"branch": "../x"}, "prefixes.branch")])
def test_error_a_bad_prefix_is_refused_and_nothing_is_written(cfg, change, message):
    before = cfg.read_text()
    with pytest.raises(pc.InvalidAnswers, match=message):
        pc.edit(cfg, {"prefixes": change}, lambda s: None)
    assert cfg.read_text() == before


def test_happy_an_empty_label_prefix_means_no_prefix(cfg):
    pc.edit(cfg, {"prefixes": {"label": ""}}, lambda s: None)
    assert yaml.safe_load(cfg.read_text())["prefixes"]["label"] == ""


# ---------- the backends list labels ----------

@pytest.fixture
def calls(monkeypatch):
    class Seen(list):
        answers = {}
    seen = Seen()
    seen.answers = {}

    def run(cmd, capture_output, text, timeout):
        seen.append(cmd)
        body = next((v for k, v in seen.answers.items() if cmd[4].startswith(k)), None)
        return subprocess.CompletedProcess(cmd, 0, json.dumps(body), "")
    monkeypatch.setattr("factory.trackers.forge.subprocess.run", run)
    return seen


def forge(kind):
    return {"tracker": {"type": kind, "repo": "o/r", "host": f"{kind}.example"}, "prefixes": {"label": "factory"}}


def test_happy_github_and_gitlab_list_the_labels_of_a_task(calls):
    calls.answers["repos/o/r/issues/7"] = {"labels": [{"name": "factory:todo"}, {"name": "bug"}]}
    assert tracker.labels(forge("github"), "issue-7") == ["factory:todo", "bug"]
    calls.answers["projects/o%2Fr/issues/7"] = {"labels": ["factory:todo", "bug"]}
    assert tracker.labels(forge("gitlab"), "issue-7") == ["factory:todo", "bug"]


def test_happy_jira_lists_the_labels_and_local_has_none(monkeypatch, tmp_path):
    from factory.trackers import jira
    monkeypatch.setattr(jira, "_get", lambda cfg, path: {"fields": {"labels": ["factory:todo"]}} if "fields=labels" in path else {})
    assert tracker.labels({"tracker": {"type": "jira"}}, "A-1") == ["factory:todo"]
    assert tracker.labels({"tracker": {"type": "local", "dir": str(tmp_path)}}, "x") == []


# ---------- renaming, per backend ----------

def test_happy_github_renames_every_factory_label_and_leaves_the_others(calls):
    calls.answers["repos/o/r/issues/7"] = {"labels": [{"name": "factory:todo"}, {"name": "factory:done"}, {"name": "bug"},
                                                      {"name": "factory:mine"}]}
    said = []
    done = relabel.rename(forge("github"), ["issue-7"], "factory", "team", said.append)
    assert done == {"tasks": 1, "labels": 2, "errors": []} and said == ["issue-7: 2 label(s) renamed"]
    writes = [(c[4], c[5:7], c[-1]) for c in calls if "-X" in c]
    assert ("repos/o/r/issues/7/labels", ["-X", "POST"], "labels[]=team:todo") in writes
    assert ("repos/o/r/issues/7/labels/factory%3Atodo", ["-X", "DELETE"], "DELETE") in writes
    assert not any("bug" in w[0] or "factory%3Amine" in w[0] for w in writes)


def test_happy_gitlab_renames_with_its_own_calls(calls):
    calls.answers["projects/o%2Fr/issues/7"] = {"labels": ["factory:in-progress"]}
    relabel.rename(forge("gitlab"), ["issue-7"], "factory", "team", lambda s: None)
    writes = [c[-1] for c in calls if "-X" in c]
    assert writes == ["add_labels=team:in-progress", "remove_labels=factory:in-progress"]


def test_happy_jira_renames_through_its_label_calls(monkeypatch):
    from factory.trackers import jira
    sent = []
    monkeypatch.setattr(jira, "_get", lambda cfg, path: {"fields": {"labels": ["factory:todo", "x"]}})
    monkeypatch.setattr(jira, "_jira_label", lambda cfg, t, l: sent.append(("add", t, l)))
    monkeypatch.setattr(jira, "_call", lambda cfg, m, p, body: sent.append((m, p, body)))
    done = relabel.rename({"tracker": {"type": "jira"}, "prefixes": {"label": "team"}}, ["A-1"], "factory", "team", lambda s: None)
    assert done["labels"] == 1
    assert sent == [("add", "A-1", "team:todo"),
                    ("PUT", "/rest/api/2/issue/A-1", {"update": {"labels": [{"remove": "factory:todo"}]}})]


def test_happy_an_empty_prefix_renames_to_and_from_bare_names(monkeypatch):
    got = []
    monkeypatch.setattr(tracker, "labels", lambda cfg, t: ["todo", "done"])
    monkeypatch.setattr(tracker, "add_label", lambda cfg, t, l: got.append(("add", l)))
    monkeypatch.setattr(tracker, "remove_label", lambda cfg, t, l: got.append(("rm", l)))
    relabel.rename({}, ["x"], "", "team", lambda s: None)
    assert got == [("add", "team:todo"), ("rm", "todo"), ("add", "team:done"), ("rm", "done")]


def test_error_one_task_failing_is_reported_and_the_rest_go_on(monkeypatch):
    def labels(cfg, t):
        if t == "bad":
            raise trackers.TrackerError("403 forbidden")
        return ["factory:todo"]
    monkeypatch.setattr(tracker, "labels", labels)
    monkeypatch.setattr(tracker, "add_label", lambda *a: None)
    monkeypatch.setattr(tracker, "remove_label", lambda *a: None)
    done = relabel.rename({}, ["bad", "good"], "factory", "team", lambda s: None)
    assert done["tasks"] == 1 and done["errors"] == ["bad: 403 forbidden"]


# ---------- the edit that asks ----------

@pytest.fixture
def board(monkeypatch):
    log = []
    monkeypatch.setattr(tracker, "todos", lambda cfg: [{"ticket": "issue-3"}, {"ticket": "issue-1"}])
    monkeypatch.setattr(tracker, "labels", lambda cfg, t: ["factory:todo", "team:todo"])
    monkeypatch.setattr(tracker, "add_label", lambda cfg, t, l: log.append(("add", t, l)))
    monkeypatch.setattr(tracker, "remove_label", lambda cfg, t, l: log.append(("rm", t, l)))
    return log


def test_happy_a_yes_renames_on_the_jobs_and_the_waiting_tasks_once_each(cfg, board):
    said = []
    result = relabel.edit(cfg, {"prefixes": {"label": "team"}}, True, said.append)
    assert yaml.safe_load(cfg.read_text())["prefixes"]["label"] == "team"
    assert result["from"] == "factory" and result["to"] == "team" and result["relabeled"]["tasks"] == 3
    assert sorted({t for _, t, _ in board}) == ["issue-1", "issue-2", "issue-3"]      # hidden folders are not tasks
    assert ("add", "issue-1", "team:todo") in board and ("rm", "issue-1", "factory:todo") in board


def test_happy_a_no_changes_the_prefix_and_touches_no_task(cfg, board):
    result = relabel.edit(cfg, {"prefixes": {"label": "team"}}, False, lambda s: None)
    assert board == [] and result["relabeled"] is None and result["to"] == "team"


def test_happy_other_edits_never_rename_anything(cfg, board):
    relabel.edit(cfg, {"prefixes": {"branch": "x/"}}, True, lambda s: None)
    relabel.edit(cfg, {"scheduler": {"enabled": True}}, True, lambda s: None)
    relabel.edit(cfg, {"prefixes": {"label": "factory"}}, True, lambda s: None)       # the same prefix again
    assert board == []


def test_happy_the_never_label_policy_means_the_labels_are_not_written(cfg, board):
    pc.edit(cfg, {"policy": {"tracker_label": "never"}}, lambda s: None)
    said = []
    result = relabel.edit(cfg, {"prefixes": {"label": "team"}}, True, said.append)
    assert board == [] and result["relabeled"] is None
    assert any("tracker_label is never" in s for s in said)


def test_happy_a_tracker_that_cannot_list_waiting_tasks_still_renames_the_jobs(cfg, board, monkeypatch):
    def broken(cfg):
        raise trackers.TrackerError("offline")
    monkeypatch.setattr(tracker, "todos", broken)
    result = relabel.edit(cfg, {"prefixes": {"label": "team"}}, True, lambda s: None)
    assert result["relabeled"]["tasks"] == 2


def test_error_a_bad_prefix_renames_nothing(cfg, board):
    with pytest.raises(pc.InvalidAnswers):
        relabel.edit(cfg, {"prefixes": {"label": "a b"}}, True, lambda s: None)
    assert board == [] and "label: factory" in cfg.read_text()


# ---------- the command ----------

@pytest.fixture
def project(cli, sandbox, monkeypatch, board):
    folder = made(sandbox, monkeypatch)
    (folder / "jobs" / "issue-9").mkdir(parents=True, exist_ok=True)
    return folder


def test_happy_the_command_warns_and_without_a_terminal_leaves_the_labels(cli, project, board):
    r = cli.python("edit", "project", "a", "--set", "prefixes.label=team")
    assert r.rc == 0 and "Labels already on tasks keep 'factory'" in r.out and "not renaming them" in r.out
    assert yaml.safe_load((project / "config.yaml").read_text())["prefixes"]["label"] == "team" and board == []


def test_happy_the_flag_answers_for_scripts(cli, project, board):
    r = cli.python("edit", "project", "a", "--set", "prefixes.label=team", "--relabel", "yes")
    assert r.rc == 0 and ("add", "issue-9", "team:todo") in board
    board.clear()
    r = cli.python("edit", "project", "a", "--set", "prefixes.label=other", "--relabel", "no")
    assert r.rc == 0 and board == [] and "not renaming" not in r.out


def test_usage_relabel_takes_yes_or_no(cli, project):
    assert cli.python("edit", "project", "a", "--set", "prefixes.label=x", "--relabel", "maybe").rc == 2


def test_happy_on_a_terminal_the_command_asks(project, board, monkeypatch, capsys):
    import sys
    from factory.commands import admin_cmds
    from types import SimpleNamespace
    monkeypatch.setattr(sys.stdin, "isatty", lambda: True)
    answers = iter(["y"])
    monkeypatch.setattr("builtins.input", lambda prompt: next(answers))
    admin_cmds.edit_project(SimpleNamespace(name="a", sets=["prefixes.label=team"], relabel=None))
    assert ("add", "issue-9", "team:todo") in board
    board.clear()
    monkeypatch.setattr("builtins.input", lambda prompt: "")          # enter alone is no
    admin_cmds.edit_project(SimpleNamespace(name="a", sets=["prefixes.label=other"], relabel=None))
    assert board == []
    assert "Rename the existing" not in capsys.readouterr().err


# ---------- the hub ----------

def test_happy_the_hub_returns_prefixes_and_renames_only_when_told(server, box, board):
    from factory.core import projects
    folder = projects.create("a", str(box.root / "a"), answers={}, say=lambda s: None)
    (folder / "jobs" / "issue-9").mkdir(parents=True, exist_ok=True)
    status, data = call(server, "/api/projects/a/settings")
    assert data["settings"]["prefixes"] == {"label": "factory", "branch": "factory/"}
    status, data = call(server, "/api/projects/a/settings", {"prefixes": {"label": "team"}, "relabel": False})
    assert status == 200 and data["settings"]["prefixes"]["label"] == "team" and data["relabeled"] is None and board == []
    status, data = call(server, "/api/projects/a/settings", {"prefixes": {"label": "third"}, "relabel": True})
    assert status == 200 and data["relabeled"]["tasks"] >= 1 and ("add", "issue-9", "third:todo") in board
    assert call(server, "/api/projects/a/settings", {"prefixes": {"label": "third"}, "relabel": "yes"})[0] == 200   # only true counts
