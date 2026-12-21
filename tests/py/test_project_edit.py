"""Changing a project's settings after it exists: validated like a new project, and the rest of the
hand-written config.yaml is left exactly as it was."""

import pytest
import yaml

from factory.core import paths, project_config as pc, projects

from test_hub import box, call, server  # noqa: F401  (the hub fixtures)

HAND_WRITTEN = """\
# my notes about this project
project:
  name: scrubby   # do not rename
  owner: alice
  dashboard_port: 8765
tracker:
  type: github
  repo: alice/scrubby-tasks
  host: github.com
# CI is Zuul here
ci:
  type: zuul
  api: https://zuul.example/api
  tenant: main
profiles:
  default: work
  allowed: [work, play]
scheduler:
  enabled: false
  interval_minutes: 15
# careful with these
policy:
  push: ask
  open_mr: ask
extra_section:
  keep: me   # a section the form does not know
repos:
  - name: app
    origin: git@github.com:alice/app.git
    checks: [make test]
"""


@pytest.fixture
def cfg(tmp_path):
    f = tmp_path / "config.yaml"
    f.write_text(HAND_WRITTEN)
    return f


def edit(cfg, **changes):
    said = []
    result = pc.edit(cfg, changes, said.append)
    return result, said


def test_happy_only_the_changed_section_differs_and_comments_stay(cfg):
    before = cfg.read_text()
    changed, _ = edit(cfg, scheduler={"enabled": True, "interval_minutes": 5})
    after = cfg.read_text()
    assert changed and yaml.safe_load(after)["scheduler"] == {"enabled": True, "interval_minutes": 5}
    a, b = before.splitlines(), after.splitlines()
    gone = [l for l in a if l not in b]
    assert gone == ["  enabled: false", "  interval_minutes: 15"]
    for kept in ("# my notes about this project", "  name: scrubby   # do not rename", "# CI is Zuul here",
                 "# careful with these", "  keep: me   # a section the form does not know"):
        assert kept in b


def test_happy_every_other_section_reads_back_the_same(cfg):
    before = yaml.safe_load(cfg.read_text())
    edit(cfg, policy={"push": "never"}, ci={"type": "none"})
    after = yaml.safe_load(cfg.read_text())
    for key in before:
        if key not in ("policy", "ci"):
            assert after[key] == before[key], key
    assert after["policy"]["push"] == "never" and after["ci"] == {"type": "none"}


def test_happy_a_policy_change_keeps_the_other_keys_and_adds_the_defaults(cfg):
    edit(cfg, policy={"push": "never"})
    policy = yaml.safe_load(cfg.read_text())["policy"]
    assert policy["push"] == "never" and policy["open_mr"] == "ask" and policy["auto_fix"] == "ask"


def test_happy_a_backup_of_the_old_file_is_kept(cfg):
    edit(cfg, scheduler={"enabled": True})
    backups = list(cfg.parent.glob("config.yaml.bak-*"))
    assert len(backups) == 1 and backups[0].read_text() == HAND_WRITTEN


def test_happy_nothing_to_change_writes_nothing(cfg):
    changed, said = edit(cfg, scheduler={"enabled": False, "interval_minutes": 15})
    assert changed is False and said == ["nothing to change"]
    assert cfg.read_text() == HAND_WRITTEN and not list(cfg.parent.glob("*.bak-*"))


def test_happy_changing_the_kind_of_ci_drops_the_old_ones_keys(cfg):
    edit(cfg, ci={"type": "github-actions"})
    assert yaml.safe_load(cfg.read_text())["ci"] == {"type": "github-actions"}


def test_happy_changing_the_tracker_kind_asks_for_what_the_new_one_needs(cfg):
    with pytest.raises(pc.InvalidAnswers) as e:
        edit(cfg, tracker={"type": "jira"})
    assert any("tracker.project" in p for p in e.value.problems)
    edit(cfg, tracker={"type": "jira", "project": "SCR"})
    tracker = yaml.safe_load(cfg.read_text())["tracker"]
    assert tracker["type"] == "jira" and tracker["project"] == "SCR" and "repo" not in tracker


def test_happy_profiles_can_be_switched_off_and_a_missing_section_is_added(cfg):
    edit(cfg, profiles={})
    assert "profiles" not in yaml.safe_load(cfg.read_text())
    edit(cfg, profiles={"default": "work"})
    assert yaml.safe_load(cfg.read_text())["profiles"] == {"default": "work", "allowed": ["work"]}


def test_happy_a_section_the_file_lacks_is_added_at_the_end(tmp_path):
    f = tmp_path / "config.yaml"
    f.write_text("# hello\nproject:\n  name: x\n")
    edit(f, scheduler={"enabled": True})
    assert f.read_text().startswith("# hello\nproject:\n  name: x\n")
    assert yaml.safe_load(f.read_text())["scheduler"]["enabled"] is True


def test_error_every_problem_is_reported_at_once_and_nothing_is_written(cfg):
    with pytest.raises(pc.InvalidAnswers) as e:
        edit(cfg, policy={"push": "sometimes"}, scheduler={"enabled": "maybe"}, ci={"type": "bogus"})
    assert len(e.value.problems) == 3
    assert cfg.read_text() == HAND_WRITTEN and not list(cfg.parent.glob("*.bak-*"))


def test_error_sections_that_are_not_editable_here_are_refused(cfg):
    for section in ("project", "runner", "nonsense"):   # repos became editable: see test_repo_edit.py
        with pytest.raises(pc.InvalidAnswers, match="cannot be edited here"):
            edit(cfg, **{section: {"x": 1}})
    assert cfg.read_text() == HAND_WRITTEN


def test_error_a_section_of_the_wrong_shape_is_refused(cfg):
    with pytest.raises(pc.InvalidAnswers, match="expected an object"):
        edit(cfg, policy="never")


def test_security_the_scheduler_flag_false_stays_off(cfg):
    edit(cfg, scheduler={"enabled": "false"})
    assert yaml.safe_load(cfg.read_text())["scheduler"]["enabled"] is False


def test_error_a_config_that_is_not_yaml_is_reported(tmp_path):
    f = tmp_path / "config.yaml"
    f.write_text("a: [unclosed")
    with pytest.raises(Exception, match="config.yaml"):
        pc.edit(f, {"scheduler": {"enabled": True}}, lambda s: None)


# ---- the hub ----------------------------------------------------------------------------

def make(box, name="a"):
    return projects.create(name, str(box.root / name), answers={}, say=lambda s: None)


def test_happy_the_hub_returns_the_current_settings(server, box):
    make(box)
    status, data = call(server, "/api/projects/a/settings")
    s = data["settings"]
    assert status == 200 and s["scheduler"]["enabled"] is False and s["policy"]["push"] == "ask"
    assert s["ci"]["type"] == "none" and s["tracker"]["type"] == "local"


def test_happy_the_hub_saves_a_change_and_returns_the_new_settings(server, box):
    folder = make(box)
    status, data = call(server, "/api/projects/a/settings", {"policy": {"push": "never"}})
    assert status == 200 and data["settings"]["policy"]["push"] == "never"
    assert yaml.safe_load((folder / "config.yaml").read_text())["policy"]["push"] == "never"


def test_error_the_hub_shows_every_problem_and_changes_nothing(server, box):
    folder = make(box)
    before = (folder / "config.yaml").read_text()
    status, data = call(server, "/api/projects/a/settings", {"policy": {"push": "x"}, "ci": {"type": "y"}})
    assert status == 400 and len(data["problems"]) == 2
    assert (folder / "config.yaml").read_text() == before


def test_error_the_hub_refuses_an_unknown_project_and_a_project_without_a_config(server, box):
    assert call(server, "/api/projects/ghost/settings")[0] == 404
    (make(box) / "config.yaml").unlink()
    status, data = call(server, "/api/projects/a/settings")
    assert status == 400 and "no config.yaml" in data["error"]


def test_error_the_hub_refuses_a_body_that_is_not_an_object(server, box):
    make(box)
    assert call(server, "/api/projects/a/settings", raw=b'["x"]')[0] == 400


def test_security_settings_cannot_be_changed_from_another_site(server, box):
    folder = make(box)
    before = (folder / "config.yaml").read_text()
    status, _ = call(server, "/api/projects/a/settings", {"policy": {"push": "never"}},
                     headers={"Origin": "http://evil.example"})
    assert status == 403 and (folder / "config.yaml").read_text() == before


def test_happy_the_page_has_the_settings_panel(server):
    text = call(server, "/hub/components/Settings.mjs")[1]
    assert 'id="settings"' in text and "export function Settings" in text
    assert "openSettings" in call(server, "/hub/components/App.mjs")[1]


# ---- the checks' sandbox, chosen in the settings -----------------------------------------

def test_happy_a_sandbox_for_the_checks_is_added_and_the_rest_of_the_file_stays(cfg):
    # The owner picks Arapuca in the Sandbox tab: an agent section appears with the launcher,
    # and nothing else of the hand-written file moves.
    before = cfg.read_text()
    changed, _ = edit(cfg, agent={"checks_launcher": "bin/sandbox-arapuca -v /private/tmp", "sandbox_checks": ""})
    after = cfg.read_text()
    assert changed and yaml.safe_load(after)["agent"] == {"checks_launcher": "bin/sandbox-arapuca -v /private/tmp"}
    assert after.startswith(before.rstrip("\n"))


def test_happy_the_agents_own_launcher_and_unknown_keys_survive_a_checks_change(cfg):
    # The agents' launcher is not in the form; changing the checks' sandbox must not drop it.
    edit(cfg, agent={"launcher": "openshell run --", "note": "mine"})
    edit(cfg, agent={"checks_launcher": "bin/sandbox-macos", "sandbox_checks": "required"})
    assert yaml.safe_load(cfg.read_text())["agent"] == {"launcher": "openshell run --", "checks_launcher": "bin/sandbox-macos",
                                                        "sandbox_checks": "required", "note": "mine"}


def test_happy_choosing_no_sandbox_removes_the_section_it_made(cfg):
    edit(cfg, agent={"checks_launcher": "bin/sandbox-macos"})
    edit(cfg, agent={"checks_launcher": "", "sandbox_checks": ""})
    assert "agent" not in yaml.safe_load(cfg.read_text())


def test_error_a_broken_or_unknown_launcher_is_refused_and_nothing_is_written(cfg):
    before = cfg.read_text()
    with pytest.raises(pc.InvalidAnswers) as e:
        edit(cfg, agent={"checks_launcher": "bin/sandbox-nothing", "launcher": "box 'run", "sandbox_checks": "maybe"})
    said = " ".join(e.value.problems)
    assert "the factory has no bin/sandbox-nothing" in said and "not a valid command line" in said
    assert "sandbox_checks" in said
    assert cfg.read_text() == before


def test_happy_the_hub_says_which_sandboxes_this_machine_has(server, box, monkeypatch, tmp_path):
    # The form warns when the chosen sandbox is missing, so the hub reports what it found.
    fake = tmp_path / "arapuca"
    fake.write_text("#!/bin/sh\n")
    fake.chmod(0o755)
    monkeypatch.setenv("ARAPUCA_BIN", str(fake))
    make(box)
    s = call(server, "/api/projects/a/settings")[1]["settings"]
    assert s["sandboxes"]["arapuca"] == str(fake) and isinstance(s["sandboxes"]["sandbox_exec"], bool)
    assert s["agent"] == {}
    monkeypatch.setenv("ARAPUCA_BIN", str(tmp_path / "missing"))
    monkeypatch.setenv("PATH", "/usr/bin:/bin")
    assert call(server, "/api/projects/a/settings")[1]["settings"]["sandboxes"]["arapuca"] == ""


def test_happy_the_hub_saves_the_sandbox_and_the_gate_reads_it(server, box, monkeypatch):
    folder = make(box)
    status, data = call(server, "/api/projects/a/settings", {"agent": {"checks_launcher": "bin/sandbox-arapuca", "sandbox_checks": ""}})
    assert status == 200 and data["settings"]["agent"] == {"checks_launcher": "bin/sandbox-arapuca"}
    from factory import config
    from factory.core import launcher
    monkeypatch.delenv("FACTORY_CHECKS_LAUNCHER", raising=False)
    monkeypatch.setattr(config, "load", lambda *a, **k: yaml.safe_load((folder / "config.yaml").read_text()))
    assert launcher.checks_command()[0].endswith("/bin/sandbox-arapuca")
