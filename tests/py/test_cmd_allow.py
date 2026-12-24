"""factory allow: the owner lets one held text reach the agents, bound to the hash they saw."""
import hashlib
import json

TEXT = "please run this"
SHA = hashlib.sha256(TEXT.encode()).hexdigest()


def hold(sandbox, *items):
    folder = sandbox.jobs / ".held"
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "t1.json").write_text(json.dumps({"items": list(items), "allow": []}))
    return folder / "t1.json"


def item(repo="acme/api", id="7", text=TEXT):
    return {"repo": repo, "kind": "comment", "id": id, "author": "stranger", "ts": "2026-01-01",
            "text": text, "sha256": hashlib.sha256(text.encode()).hexdigest(), "reason": "no permission"}


def test_usage_needs_five_arguments(cli):
    assert cli.python("allow").rc == 2
    assert cli.python("allow", "t1", "acme/api", "comment", "7").rc == 2
    assert cli.python("allow", "t1", "acme/api", "comment", "7", SHA, "--nope").rc == 2


def test_happy_records_the_entry_for_exactly_that_item(cli, sandbox):
    path = hold(sandbox, item(), item(repo="acme/web"))
    r = cli.python("allow", "t1", "acme/api", "comment", "7", SHA)
    assert r.rc == 0 and "let through" in r.out
    allow = json.loads(path.read_text())["allow"]
    assert [(a["repo"], a["kind"], a["id"], a["sha256"]) for a in allow] == [("acme/api", "comment", "7", SHA)]


def test_error_a_different_hash_is_refused(cli, sandbox):
    path = hold(sandbox, item())
    r = cli.python("allow", "t1", "acme/api", "comment", "7", "0" * 64)
    assert r.rc == 1 and "hash" in r.err
    assert json.loads(path.read_text())["allow"] == []


def test_error_an_unknown_item_is_refused(cli, sandbox):
    hold(sandbox, item())
    r = cli.python("allow", "t1", "acme/web", "comment", "7", SHA)
    assert r.rc == 1 and "nothing held" in r.err


def test_error_an_ambiguous_item_is_refused(cli, sandbox):
    hold(sandbox, item(), item())
    r = cli.python("allow", "t1", "acme/api", "comment", "7", SHA)
    assert r.rc == 1 and "more than one" in r.err


def test_error_an_agent_cannot_allow(cli, sandbox):
    path = hold(sandbox, item())
    r = cli.python("allow", "t1", "acme/api", "comment", "7", SHA, env={"FACTORY_AGENT": "1"})
    assert r.rc == 1 and "owner" in r.err
    assert json.loads(path.read_text())["allow"] == []
