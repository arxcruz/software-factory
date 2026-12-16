"""How each new verb maps onto the shell script it replaces.

`translate(root, args)` returns the argv that runs the old behavior for a
verb in the new vocabulary, or None if the verb has no legacy form. An
entry is deleted when its script is removed (step 8).
"""
from pathlib import Path


def _script(root, name, *prefix):
    """The frozen copy of a ported script (tests/legacy/), else the live one."""
    frozen = Path(root) / "tests" / "legacy" / name
    path = frozen if frozen.is_file() else Path(root) / "bin" / name
    return [str(path), *prefix]


# (verb,) or (verb, object) -> (script, leading arguments). Extra arguments
# of the call are appended in the order given.
MAP = {
    ("check",): ("run.sh", ["check"]),
    ("start",): ("run.sh", ["start"]),
    ("research",): ("run.sh", ["research"]),
    ("chat",): ("run.sh", ["chat"]),
    ("apply",): ("run.sh", ["execute"]),
    ("preflight",): ("run.sh", ["preflight"]),
    ("retry",): ("run.sh", ["retry"]),
    ("curate",): ("run.sh", ["curate", ".project"]),
    ("list", "jobs"): ("run.sh", ["jobs"]),
    ("list", "tasks"): ("jira-todos.sh", []),
    ("summarize",): ("run.sh", ["standup"]),
    ("create", "job"): ("job.sh", ["init"]),
    ("advance",): ("job.sh", ["phase"]),
    ("show", "job"): ("job.sh", ["show"]),
    ("note",): ("dash.sh", ["note"]),
    ("request",): ("dash.sh", ["request"]),
    ("decide",): ("dash.sh", ["decide"]),
    ("list", "decisions"): ("dash.sh", ["decisions"]),
    ("checkout",): ("worktree.sh", ["create"]),
    ("release",): ("worktree.sh", ["remove"]),
    ("list", "worktrees"): ("worktree.sh", ["list"]),
    ("sync",): ("update.sh", []),
    ("clone",): ("bootstrap.sh", []),
    ("stop",): ("serve.sh", ["stop"]),
    ("recheck",): ("recheck.sh", []),
    ("submit",): ("submit.sh", []),
    ("verify",): ("gate.sh", []),
    ("refresh",): ("check.sh", []),
    ("download",): ("log-download.sh", []),
    ("clean",): ("log-download.sh", ["--clean"]),
    ("report",): ("bug.sh", []),
    ("bug",): ("bug.sh", []),
    ("ask",): ("refine.sh", ["questions"]),
    ("resume",): ("refine.sh", ["answers"]),
    ("answer",): ("refine.sh", ["answer"]),
}


def _scope(root, rest):
    """factory scope T repo [branch] [--remove [--force]] -> job.sh repo [--remove [--force]] T repo [branch]"""
    flags = [a for a in rest if a in ("--remove", "--force")]
    plain = [a for a in rest if a not in ("--remove", "--force")]
    return _script(root, "job.sh", "repo", *flags, *plain)


def _announce(root, rest):
    """factory announce TEXT [--job T] -> dash.sh message [--job T] TEXT"""
    if "--job" in rest:
        i = rest.index("--job")
        job, rest = rest[i:i + 2], rest[:i] + rest[i + 2:]
    else:
        job = []
    return _script(root, "dash.sh", "message", *job, *rest)


def translate(root, args):
    args = list(args)
    verb, rest = args[0], args[1:]
    if verb == "scope":
        return _scope(root, rest)
    if verb == "announce":
        return _announce(root, rest)
    if rest and (verb, rest[0]) in MAP:
        script, prefix = MAP[(verb, rest[0])]
        return _script(root, script, *prefix, *rest[1:])
    if (verb,) in MAP:
        script, prefix = MAP[(verb,)]
        if verb == "rca":
            return _script(root, script, *prefix, *rest)
        return _script(root, script, *prefix, *rest)
    if verb == "rca":
        return _script(root, "run.sh", "rca", *rest)
    if verb == "run" and rest[:1] == ["agent"]:
        name, ticket, extra = rest[1], rest[2], rest[3:]
        return _script(root, "run.sh", "agent", ticket, "--agent", name, *extra)
    return None
