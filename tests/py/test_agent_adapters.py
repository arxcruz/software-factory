"""The Codex and Agy adapters (issue #46, #47). Their output samples come from real runs."""
import json

import pytest

from factory import agents


def lines(*events):
    return [json.dumps(e) for e in events]


OK = lines(
    {"type": "thread.started", "thread_id": "t-1"},
    {"type": "turn.started"},
    {"type": "item.completed", "item": {"id": "i0", "type": "agent_message", "text": "looking"}},
    {"type": "item.completed", "item": {"id": "i1", "type": "command_execution", "command": "ls -l", "exit_code": 0}},
    {"type": "item.completed", "item": {"id": "i2", "type": "file_change", "changes": [{"path": "a.py"}, {"path": "b.py"}]}},
    {"type": "item.completed", "item": {"id": "i3", "type": "agent_message", "text": "the answer", "phase": "final_answer"}},
    {"type": "turn.completed", "usage": {"input_tokens": 18125, "cached_input_tokens": 12928, "output_tokens": 5}})


def test_happy_registered_agents_in_the_offered_order():
    assert tuple(agents.ADAPTERS) == ("claude", "opencode", "codex", "agy")


def test_happy_codex_read_only_uses_the_read_only_sandbox_and_ignores_user_config():
    cmd = agents.get("codex").command({"FACTORY_MODEL": "gpt-x"}, "do it", permissions="read_only")
    assert cmd[:2] == ["codex", "exec"] and cmd[cmd.index("--sandbox") + 1] == "read-only"
    assert "--ignore-user-config" in cmd and "--ignore-rules" in cmd and "--ephemeral" in cmd
    assert cmd[cmd.index("--model") + 1] == "gpt-x"
    assert cmd[-2:] == ["--", "do it"]                       # the prompt can never be read as an option
    assert "danger-full-access" not in cmd and "--dangerously-bypass-approvals-and-sandbox" not in cmd
    assert not any("exclude_slash_tmp" in c for c in cmd)    # only the writing sandbox needs it


def test_happy_codex_edit_files_is_workspace_write_without_tmp():
    cmd = agents.get("codex").command({}, "p", permissions="edit_files")
    assert cmd[cmd.index("--sandbox") + 1] == "workspace-write"
    assert "sandbox_workspace_write.exclude_slash_tmp=true" in cmd
    assert "sandbox_workspace_write.exclude_tmpdir_env_var=true" in cmd
    assert "--model" not in cmd


def test_happy_codex_binary_can_be_named_by_the_profile():
    assert agents.get("codex").command({"CODEX_BIN": "/x/codex"}, "p", permissions="read_only")[0] == "/x/codex"


def test_error_codex_refuses_what_it_cannot_map():
    with pytest.raises(ValueError, match="no mapping"):
        agents.get("codex").command({}, "p", permissions="shell")
    with pytest.raises(ValueError, match="only for read-only"):
        agents.get("codex").command({}, "p", permissions="edit_files", read_dirs=["/x"])


def test_happy_codex_does_not_claim_resume():
    assert "resume" not in agents.get("codex").capabilities
    assert {"read_only", "edit_files"} <= agents.get("codex").capabilities


def test_happy_codex_parses_a_finished_turn():
    got = agents.get("codex").parse(OK)
    assert got == {"ok": True, "text": "the answer", "session": "t-1", "error": ""}


def test_error_codex_without_a_finished_turn_or_with_an_error_is_not_ok():
    unfinished = OK[:-1]
    assert agents.get("codex").parse(unfinished)["ok"] is False
    failed = lines({"type": "thread.started", "thread_id": "t"}, {"type": "turn.failed", "error": {"message": "no auth"}})
    got = agents.get("codex").parse(failed)
    assert got["ok"] is False and "no auth" in got["error"]
    assert agents.get("codex").parse(["not json", ""])["error"] == "the agent did not finish with an answer"


def test_happy_codex_activity_and_context_size():
    adapter = agents.get("codex")
    assert adapter.activity(OK) == ["looking", "run ls -l", "edit a.py, b.py", "the answer"]
    assert adapter.context_size(OK) == 18125
    assert adapter.context_size(["junk"]) == 0


def test_happy_the_activity_of_any_agents_log_is_found():
    assert agents.activity(OK)[0] == "looking"


def test_error_agy_is_named_by_a_profile_but_refused_for_every_stage():
    adapter = agents.get("agy")
    assert adapter.capabilities == frozenset()
    with pytest.raises(ValueError, match="cannot be limited"):
        adapter.command({}, "p", permissions="read_only")
    assert adapter.parse(["x"])["ok"] is False
