"""Deleting an agent profile (issue #147): agent_profiles.remove/users, POST /api/profiles/<n>/delete,
`factory remove profile`. Only <name>.env goes; a symlink loses only the link; a used profile stays."""
import argparse
import json
import sys

import pytest
import yaml

from factory.core import agent_profiles, hub, paths
from factory.errors import FactoryError

from test_hub import box, call, server  # noqa: F401  (the hub fixtures)

SECRET = "ANTHROPIC_API_KEY=sk-secret-123"


@pytest.fixture
def world(tmp_path, monkeypatch):
    profiles = tmp_path / "profiles"
    profiles.mkdir()
    monkeypatch.setenv("FACTORY_PROFILES_DIR", str(profiles))
    monkeypatch.setenv("FACTORY_PROJECTS_FILE", str(tmp_path / "projects.yaml"))
    monkeypatch.delenv("FACTORY_AGENT", raising=False)
    config_dir = tmp_path / "acct"
    config_dir.mkdir()
    (profiles / "spare.env").write_text(f"FACTORY_AGENT_TYPE=claude\nexport CLAUDE_CONFIG_DIR={config_dir}\n{SECRET}\n")
    (profiles / "work.env").write_text("FACTORY_AGENT_TYPE=claude\nFACTORY_MODEL=opus\n")

    def project(name, section):
        folder = tmp_path / name
        folder.mkdir(exist_ok=True)
        (folder / "config.yaml").write_text(yaml.safe_dump({"profiles": section}))
        known = {}
        if (tmp_path / "projects.yaml").exists():
            known = yaml.safe_load((tmp_path / "projects.yaml").read_text())["projects"]
        known[name] = str(folder)
        (tmp_path / "projects.yaml").write_text(yaml.safe_dump({"projects": known}))
    return profiles, config_dir, project


def test_happy_unused_profile_goes_and_its_config_folder_stays(world):
    profiles, config_dir, project = world
    project("p1", {"default": "work", "allowed": ["work"]})
    path = agent_profiles.remove("spare")
    assert path == profiles / "spare.env" and not path.exists()
    assert (profiles / "work.env").exists() and config_dir.is_dir()


@pytest.mark.parametrize("role", ["default", "spec", "spec_review", "review"])
def test_error_a_step_or_default_use_refuses_and_names_the_project(world, role):
    profiles, _, project = world
    project("proj-a", {"default": "work", "allowed": ["work", "spare"], role: "spare"})
    with pytest.raises(FactoryError) as e:
        agent_profiles.remove("spare")
    assert "proj-a" in str(e.value) and role in str(e.value) and "sk-secret" not in str(e.value)
    assert (profiles / "spare.env").exists()


def test_error_allowed_use_refuses(world):
    profiles, _, project = world
    project("proj-b", {"default": "work", "allowed": ["work", "spare"]})
    with pytest.raises(FactoryError, match="proj-b"):
        agent_profiles.remove("spare")
    assert (profiles / "spare.env").exists()


def test_error_an_unreadable_config_blocks_and_is_named(world, tmp_path):
    profiles, _, project = world
    project("broken", {"default": "work"})
    (tmp_path / "broken" / "config.yaml").write_text("profiles: [: oops\n")
    with pytest.raises(FactoryError, match="broken .could not be read"):
        agent_profiles.remove("spare")
    assert (profiles / "spare.env").exists()


def test_happy_an_old_project_without_profiles_does_not_count(world, tmp_path):
    project = world[2]
    project("old", {})
    (tmp_path / "old" / "config.yaml").write_text("repos: []\n")
    assert agent_profiles.users("spare") == []


@pytest.mark.parametrize("bad", ["../x", "a/b", ".hidden", ""])
def test_error_bad_names_are_refused(world, bad, tmp_path):
    (tmp_path / "x.env").write_text("keep")
    with pytest.raises(FactoryError, match="profile names are"):
        agent_profiles.remove(bad)
    assert (tmp_path / "x.env").exists()


def test_error_missing_is_404_and_a_directory_is_refused(world):
    profiles = world[0]
    with pytest.raises(FactoryError) as e:
        agent_profiles.remove("nope")
    assert e.value.code == 404
    (profiles / "dir.env").mkdir()
    with pytest.raises(FactoryError):
        agent_profiles.remove("dir")
    assert (profiles / "dir.env").is_dir()


def test_happy_a_symlinked_profile_loses_only_the_link(world, tmp_path):
    profiles = world[0]
    target = tmp_path / "dotfiles.env"
    target.write_text("FACTORY_AGENT_TYPE=claude\n")
    (profiles / "linked.env").symlink_to(target)
    agent_profiles.remove("linked")
    link = profiles / "linked.env"
    assert not link.is_symlink() and not link.exists()
    assert target.read_text() == "FACTORY_AGENT_TYPE=claude\n"


def test_happy_a_dangling_link_can_be_removed(world, tmp_path):
    profiles = world[0]
    (profiles / "gone.env").symlink_to(tmp_path / "missing")
    agent_profiles.remove("gone")
    assert not (profiles / "gone.env").is_symlink()


def test_happy_a_symlinked_profiles_folder_works(world, tmp_path, monkeypatch):
    profiles = world[0]
    link = tmp_path / "link"
    link.symlink_to(profiles)
    monkeypatch.setenv("FACTORY_PROFILES_DIR", str(link))
    agent_profiles.remove("spare")
    assert not (profiles / "spare.env").exists()


def test_happy_the_model_of_an_unused_profile_changes_and_other_lines_stay(world):
    profiles = world[0]
    hub.set_profile_model("spare", {"model": "opus"})
    lines = (profiles / "spare.env").read_text().splitlines()
    assert "FACTORY_MODEL=opus" in lines and SECRET in lines and lines[0] == "FACTORY_AGENT_TYPE=claude"


def test_happy_agent_info_has_no_secret_and_skips_odd_names(world):
    profiles = world[0]
    (profiles / "bad name.env").write_text("x")
    info = hub.agent_info()
    assert info["profiles"] == ["spare", "work"]
    assert "sk-secret" not in repr(info) and set(info["details"]["spare"]) == {"agent", "model"}


def test_hub_route_pattern_matches_only_plain_names():
    assert hub.PROFILE_DELETE_PATH.match("/api/profiles/spare/delete")
    assert not hub.PROFILE_DELETE_PATH.match("/api/profiles/../x/delete")


# ---- the route itself, over real HTTP ----

@pytest.fixture
def hubworld(server, box, tmp_path, monkeypatch):
    profiles = tmp_path / "hub-profiles"
    profiles.mkdir()
    monkeypatch.setenv("FACTORY_PROFILES_DIR", str(profiles))
    config_dir = tmp_path / "hub-acct"
    config_dir.mkdir()
    (profiles / "spare.env").write_text(f"FACTORY_AGENT_TYPE=claude\nexport CLAUDE_CONFIG_DIR={config_dir}\n{SECRET}\n")
    (profiles / "work.env").write_text("FACTORY_AGENT_TYPE=claude\nFACTORY_MODEL=opus\n")

    def project(name, section):
        folder = tmp_path / name
        folder.mkdir(exist_ok=True)
        (folder / "config.yaml").write_text(yaml.safe_dump({"profiles": section}))
        registry = paths.projects_file()
        known = yaml.safe_load(registry.read_text())["projects"] if registry.is_file() else {}
        known[name] = str(folder)
        registry.write_text(yaml.safe_dump({"projects": known}))
    return server, profiles, config_dir, project


def test_hub_route_deletes_only_the_file_and_hides_secrets(hubworld):
    server, profiles, config_dir, _ = hubworld
    status, data = call(server, "/api/profiles/spare/delete", {})
    assert status == 200 and data["ok"] is True and "spare" not in data["profiles"]
    assert not (profiles / "spare.env").exists() and (profiles / "work.env").exists()
    assert config_dir.is_dir() and "sk-secret" not in json.dumps(data)


def test_hub_route_refuses_a_used_profile_naming_the_project(hubworld):
    server, profiles, _, project = hubworld
    project("proj-c", {"default": "work", "allowed": ["work", "spare"]})
    status, data = call(server, "/api/profiles/spare/delete", {})
    assert status == 400 and "proj-c" in data["error"] and "sk-secret" not in json.dumps(data)
    assert (profiles / "spare.env").exists()


def test_hub_route_without_the_key_is_refused(hubworld):
    server, profiles, _, _ = hubworld
    status, _ = call(server, "/api/profiles/spare/delete", {}, headers={"X-Factory-Key": "wrong"})
    assert status == 403 and (profiles / "spare.env").exists()


@pytest.mark.parametrize("path", ["/api/profiles/../x/delete", "/api/profiles/a%2Fb/delete",
                                  "/api/profiles//delete", "/api/profiles/%2E%2E%2Fx/delete"])
def test_hub_route_bad_names_touch_nothing(hubworld, path):
    server, profiles, _, _ = hubworld
    outside = profiles.parent / "x.env"
    outside.write_text("keep")
    status, _ = call(server, path, {})
    assert status in (400, 404) and outside.read_text() == "keep"
    assert (profiles / "spare.env").exists() and (profiles / "work.env").exists()


def test_hub_route_a_symlinked_profile_loses_only_the_link(hubworld, tmp_path):
    server, profiles, _, _ = hubworld
    target = tmp_path / "dotfiles-spare.env"
    target.write_text("FACTORY_AGENT_TYPE=claude\n")
    (profiles / "spare.env").unlink()
    (profiles / "spare.env").symlink_to(target)
    status, _ = call(server, "/api/profiles/spare/delete", {})
    link = profiles / "spare.env"
    assert status == 200 and not link.is_symlink() and not link.exists()
    assert target.read_text() == "FACTORY_AGENT_TYPE=claude\n"


def test_hub_route_works_with_a_symlinked_profiles_folder(hubworld, tmp_path, monkeypatch):
    server, profiles, _, _ = hubworld
    link = tmp_path / "profiles-link"
    link.symlink_to(profiles)
    monkeypatch.setenv("FACTORY_PROFILES_DIR", str(link))
    status, _ = call(server, "/api/profiles/spare/delete", {})
    assert status == 200 and not (profiles / "spare.env").exists()


def test_hub_route_changes_the_model_of_a_profile_the_project_does_not_use(hubworld):
    server, profiles, _, project = hubworld
    project("proj-d", {"default": "work", "allowed": ["work"]})
    status, data = call(server, "/api/profiles/spare/model", {"model": "opus"})
    lines = (profiles / "spare.env").read_text().splitlines()
    assert status == 200 and "FACTORY_MODEL=opus" in lines and SECRET in lines
    assert "sk-secret" not in json.dumps(data)


def test_cli_removes_with_yes_and_refuses_agents_and_no_terminal(world, monkeypatch, capsys):
    from factory.commands import admin_cmds
    profiles = world[0]
    args = argparse.Namespace(name="spare", yes=False)
    with pytest.raises(FactoryError, match="no terminal"):
        admin_cmds.remove_profile(args)
    assert (profiles / "spare.env").exists()
    monkeypatch.setenv("FACTORY_AGENT", "1")
    with pytest.raises(FactoryError, match="owner's action"):
        admin_cmds.remove_profile(argparse.Namespace(name="spare", yes=True))
    assert (profiles / "spare.env").exists()
    monkeypatch.delenv("FACTORY_AGENT")
    admin_cmds.remove_profile(argparse.Namespace(name="spare", yes=True))
    assert capsys.readouterr().out.strip() == f"removed {profiles / 'spare.env'}"


@pytest.mark.parametrize("bad", ["../x", "a/b", ""])
def test_cli_refuses_bad_names(world, tmp_path, bad):
    from factory.commands import admin_cmds
    (tmp_path / "x.env").write_text("keep")
    with pytest.raises(FactoryError):
        admin_cmds.remove_profile(argparse.Namespace(name=bad, yes=True))
    assert (tmp_path / "x.env").read_text() == "keep" and (world[0] / "spare.env").exists()


def test_cli_answering_no_keeps_the_file(world, monkeypatch, capsys):
    from factory.commands import admin_cmds
    monkeypatch.setattr(sys.stdin, "isatty", lambda: True)
    monkeypatch.setattr("builtins.input", lambda prompt="": "n")
    admin_cmds.remove_profile(argparse.Namespace(name="spare", yes=False))
    assert "nothing was changed" in capsys.readouterr().out
    assert (world[0] / "spare.env").exists()
