"""Choosing the agent: the hub's agent list, profile making, and a project made with an agent (issue #45)."""
import pytest
import yaml

from factory.core import agent_profiles, hub, paths
from factory.errors import FactoryError

from test_hub import box, call, form, server  # noqa: F401  (the hub fixtures)


def profile_text(box, name):
    return (agent_profiles.folder() / f"{name}.env").read_text()


def test_happy_the_agent_list_has_the_four_agents_and_says_which_can_be_used(server):
    status, data = call(server, "/api/agents")
    assert status == 200
    assert [(a["name"], a["usable"]) for a in data["agents"]] == [
        ("claude", True), ("opencode", True), ("codex", True), ("agy", False)]
    assert data["profiles"] == []


def test_happy_a_profile_is_made_named_after_its_agent(server, box):
    status, data = call(server, "/api/profiles", {"agent": "codex", "model": "gpt-x"})
    assert status == 200 and data["made"] == "codex" and data["profiles"] == ["codex"]
    text = profile_text(box, "codex")
    assert "FACTORY_AGENT_TYPE=codex" in text and "FACTORY_MODEL=gpt-x" in text


def test_happy_a_profile_can_have_its_own_name(server, box):
    assert call(server, "/api/profiles", {"agent": "claude", "name": "work"})[1]["made"] == "work"
    assert "FACTORY_AGENT_TYPE=claude" in profile_text(box, "work")


@pytest.mark.parametrize("body,message", [
    ({"agent": "gemini"}, "unknown agent"),
    ({"agent": "opencode"}, "needs a model"),
    ({"agent": "claude", "name": "bad name"}, "profile names"),
    ({}, "unknown agent"),
    ([], "expected an object")])
def test_error_a_bad_profile_is_refused_with_the_reason(server, body, message):
    status, data = call(server, "/api/profiles", body)
    assert status == 400 and message in data["error"]


def test_error_a_profile_that_exists_is_not_overwritten(server, box):
    call(server, "/api/profiles", {"agent": "claude"})
    status, data = call(server, "/api/profiles", {"agent": "claude"})
    assert status == 400 and "exists" in data["error"]


def test_happy_a_project_made_with_an_agent_gets_its_profile_and_can_start(server, box):
    status, data = call(server, "/api/projects", form(agent="claude"))
    assert status == 200
    cfg = yaml.safe_load((paths.registered_projects()["scrubby"] / "config.yaml").read_text())
    assert cfg["profiles"] == {"default": "claude", "allowed": ["claude"]}
    assert "FACTORY_AGENT_TYPE=claude" in profile_text(box, "claude")


def test_happy_an_existing_profile_of_that_name_is_reused_untouched(server, box):
    call(server, "/api/profiles", {"agent": "claude", "model": "mine"})
    before = profile_text(box, "claude")
    assert call(server, "/api/projects", form(agent="claude", model="other"))[0] == 200
    assert profile_text(box, "claude") == before


def test_happy_no_agent_chosen_makes_no_profile(server, box):
    assert call(server, "/api/projects", form(agent=""))[0] == 200
    assert agent_profiles.names() == []
    assert "profiles" not in yaml.safe_load((paths.registered_projects()["scrubby"] / "config.yaml").read_text())


def test_error_a_failed_project_takes_back_the_profile_it_made(server, box):
    status, data = call(server, "/api/projects", form(agent="codex", tracker={"type": "github", "repo": "bad"}))
    assert status == 400
    assert agent_profiles.names() == []


def test_error_an_unknown_agent_makes_nothing(server, box):
    status, data = call(server, "/api/projects", form(agent="gemini"))
    assert status == 400 and "unknown agent" in data["error"] and "scrubby" not in paths.registered_projects()


def test_happy_the_page_offers_the_agents_and_the_profile_maker():
    root = hub.PAGE_DIR / "components"
    assert 'id="f-agent"' in (root / "NewProject.mjs").read_text() and "make profile" in (root / "Settings.mjs").read_text()
    assert "/api/agents" in (root / "App.mjs").read_text()


def test_error_the_cli_and_the_page_use_the_same_agent_list():
    with pytest.raises(FactoryError, match="unknown agent"):
        agent_profiles.create("x", "gemini")


# ---- a profile's model, changed from Settings (it was only set when the profile was made) ----

def test_happy_the_agent_list_says_each_profiles_agent_and_model(server, box):
    call(server, "/api/profiles", {"agent": "claude", "name": "work", "model": "opus"})
    call(server, "/api/profiles", {"agent": "claude", "name": "plain"})
    details = call(server, "/api/agents")[1]["details"]
    assert details == {"plain": {"agent": "claude", "model": ""}, "work": {"agent": "claude", "model": "opus"}}


def test_happy_a_profiles_model_is_changed_and_only_that_line(server, box):
    call(server, "/api/profiles", {"agent": "claude", "name": "work", "model": "opus"})
    path = agent_profiles.folder() / "work.env"
    path.write_text(path.read_text() + "export CLAUDE_CONFIG_DIR=/somewhere\nexport FACTORY_MODEL=old\n")
    status, data = call(server, "/api/profiles/work/model", {"model": "claude-sonnet-5-5"})
    assert status == 200 and data["details"]["work"]["model"] == "claude-sonnet-5-5"
    text = profile_text(box, "work")
    assert text.count("FACTORY_MODEL") == 1 and "FACTORY_MODEL=claude-sonnet-5-5" in text
    assert "export CLAUDE_CONFIG_DIR=/somewhere" in text and "FACTORY_AGENT_TYPE=claude" in text
    assert oct(path.stat().st_mode & 0o777) == "0o600", "a profile can hold credentials: it stays private"


def test_happy_an_empty_model_goes_back_to_the_agents_default(server, box):
    call(server, "/api/profiles", {"agent": "claude", "name": "work", "model": "opus"})
    assert call(server, "/api/profiles/work/model", {"model": ""})[0] == 200
    assert "FACTORY_MODEL" not in profile_text(box, "work")
    assert agent_profiles.details("work") == {"agent": "claude", "model": ""}


@pytest.mark.parametrize("name,body,status,message", [
    ("nobody", {"model": "x"}, 404, "no profile named 'nobody'"),
    ("oc", {"model": "just-a-model"}, 400, "needs a model, provider/model"),
    ("oc", {"model": "a\nFACTORY_AGENT_TYPE=codex"}, 400, "one line"),
    ("oc", {"model": 5}, 400, "expected {model}")])
def test_error_a_model_change_that_cannot_be_is_refused(server, box, name, body, status, message):
    call(server, "/api/profiles", {"agent": "opencode", "name": "oc", "model": "anthropic/claude-opus"})
    got, data = call(server, f"/api/profiles/{name}/model", body)
    assert got == status and message in data["error"]
    assert "FACTORY_MODEL=anthropic/claude-opus" in profile_text(box, "oc"), "a refused change leaves the file as it was"


def test_error_making_a_profile_whose_name_is_taken_says_what_to_do_instead(server, box):
    call(server, "/api/profiles", {"agent": "claude"})
    status, data = call(server, "/api/profiles", {"agent": "claude", "model": "claude-sonnet-5-5"})
    assert status == 400 and "another name" in data["error"] and "change the model" in data["error"]
