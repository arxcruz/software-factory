"""The old script names, kept working. `bin/job.sh phase T x` and friends
call `factory shim job phase T x`, which rewrites the arguments into the new
verbs. Nothing inside the factory uses these: they are for settings, skills
and muscle memory outside it, and go away when those are updated."""
from factory.errors import UsageError


def _job(a):
    if not a:
        return None
    cmd, rest = a[0], a[1:]
    if cmd == "init" and rest:
        return ["create", "job", rest[0]] + (["--phase", rest[1]] if len(rest) > 1 else [])
    if cmd == "phase" and len(rest) >= 2:
        return ["advance", *rest]
    if cmd == "repo":
        flags = []
        while rest and rest[0] in ("--remove", "--force"):
            flags.append(rest[0])
            rest = rest[1:]
        if len(rest) >= 2:
            return ["scope", *rest, *flags]
    if cmd == "show" and rest:
        return ["show", "job", rest[0]]
    return None


def _dash(a):
    if not a:
        return None
    cmd, rest = a[0], a[1:]
    if cmd == "note" and len(rest) >= 2:
        return ["note", *rest[:2]]
    if cmd == "message":
        job = []
        if rest[:1] == ["--job"] and len(rest) >= 3:
            job, rest = ["--job", rest[1]], rest[2:]
        if rest:
            return ["announce", rest[0], *job]
    if cmd == "request" and len(rest) >= 3:
        return ["request", *rest[:3]]
    if cmd == "decide" and len(rest) >= 2:
        return ["decide", *rest[:3]]
    if cmd == "decisions":
        return ["list", "decisions", *rest[:1]]
    return None


def _refine(a):
    if len(a) >= 2 and a[0] == "questions":
        return ["ask", a[1]]
    if len(a) >= 2 and a[0] == "answers":
        return ["resume", a[1]]
    if len(a) >= 3 and a[0] == "answer":
        return ["answer", a[1], a[2]]
    return None


def _worktree(a):
    if len(a) >= 3 and a[0] == "create":
        return ["checkout", a[1], a[2]]
    if len(a) >= 2 and a[0] == "list":
        return ["list", "worktrees", a[1]]
    if len(a) >= 3 and a[0] == "remove":
        return ["release", a[1], a[2]]
    return None


def _update(a):
    return ["sync", *a]


def _bootstrap(a):
    return ["clone", *a[:1]]


def _bug(a):
    if not a or a[0] in ("-h", "--help"):
        return ["report", "--help"]
    return ["report", *a[:3]]  # a flag-looking title is refused by the parser


def _gate(a):
    return ["verify", *a[:2]] if len(a) >= 2 else None


def _recheck(a):
    return ["recheck", *a] if a else None


def _submit(a):
    return ["submit", *a] if len(a) >= 3 else None


def _check(a):
    return ["refresh", a[0]] if a else None


RUN_OPTIONS = ("--profile", "--job", "--key", "--url", "--agent", "--hook", "--event")


def _run(a):
    """bin/run.sh <stage> [ticket] [--profile P] [--job J] [--key K] [--url U] [--agent A] ..."""
    if not a:
        return None
    stage, rest = a[0], list(a[1:])
    simple = {"jobs": ["list", "jobs"], "tasks": ["list", "tasks"], "standup": ["summarize"]}
    if stage in simple:
        return simple[stage]
    ticket, options, i = None, [], 0
    while i < len(rest):
        token = rest[i]
        name = token.split("=", 1)[0]
        if name in RUN_OPTIONS:
            options.append((name, token.split("=", 1)[1] if "=" in token else (rest[i + 1] if i + 1 < len(rest) else "")))
            i += 1 if "=" in token else 2
        elif token.startswith("-"):
            return None
        else:
            ticket = ticket or token
            i += 1
    flags = [x for name, value in options if name != "--agent" for x in (name, value)]
    values = dict(options)
    if stage == "agent":
        if "--agent" not in values or not ticket:
            return None
        return ["run", "agent", values["--agent"], ticket, *flags]
    if stage == "execute":
        return ["apply", ticket, *flags] if ticket else None
    if stage == "curate":
        return ["curate", *flags]
    if stage == "rca" and "--url" in values:  # a build link needs no ticket
        return ["rca", *flags]
    if stage in ("check", "start", "research", "chat", "preflight", "retry", "rca") and ticket:
        return [stage, ticket, *flags]
    return None


def _jira_todos(a):
    if a == []:
        return ["list", "tasks", "--json"]
    if len(a) == 2 and a[0] == "--out":
        return ["list", "tasks", "--out", a[1], "--json"]
    return None


def _log_download(a):
    if len(a) == 2 and a[0] == "--clean":
        return ["clean", a[1]]
    if len(a) == 2 and not a[0].startswith("-"):
        return ["download", a[0], a[1]]
    return None


def _serve(a):
    if a == []:
        return ["serve"]
    if a == ["ensure"]:
        return ["serve", "--background"]
    if a == ["stop"]:
        return ["stop"]
    return ["serve", *a]  # the board's own flags, e.g. --no-open


def _setup(a):
    if a == []:
        return ["setup"]
    if a in (["--import"], ["--configure"]):
        return ["setup", *a]
    raise UsageError(f"unknown option: {a[0]}")


def _profile(a):
    if a == ["list"]:
        return ["list", "profiles"]
    if a and a[0] == "new" and len(a) >= 2:
        return ["create", "profile", *a[1:]]
    if a and a[0] == "import" and len(a) >= 2:
        return ["import", "profile", a[1]]
    return None


def _pack(a):
    table = {"status": ["show", "pack"], "agents": ["list", "agents"]}
    if len(a) == 1 and a[0] in table:
        return table[a[0]]
    if a[:1] == ["init"] and len(a) == 2:
        return ["init", "pack", a[1]]
    if a[:1] == ["sync"]:
        return ["pull", "pack", *a[1:]]
    if a[:1] == ["prompt"] and len(a) == 2:
        return ["show", "prompt", a[1]]
    return None


def _cfg(a):
    if a[:1] == ["get"] and len(a) >= 2:
        return ["get", *a[1:3]]
    return None


TRANSLATORS = {"run": _run, "serve": _serve, "setup": _setup, "profile": _profile, "pack": _pack, "cfg": _cfg,
               "jira-todos": _jira_todos, "log-download": _log_download, "check": _check, "bug": _bug, "gate": _gate, "recheck": _recheck, "submit": _submit, "job": _job, "dash": _dash, "refine": _refine, "worktree": _worktree,
               "update": _update, "bootstrap": _bootstrap}


def translate(script, args):
    """The factory argv for an old script's arguments."""
    try:
        translator = TRANSLATORS[script]
    except KeyError:
        raise UsageError(f"unknown script: {script}")
    argv = translator(list(args))
    if argv is None:
        raise UsageError(f"Usage: {script}.sh: unrecognized arguments: {' '.join(args)} "
                         "(the script is now `factory`, see factory --help)")
    return argv
