"""Turn answers about a project into its config.yaml.

The interview in `factory.setup_wizard` and, later, the board's form both end
here: `build_config(answers)` checks the answers and returns the config as the
ordered dict that `render` writes, so the same answers always make the same
file. Nothing in this module reads a terminal or the project's files.

Answers (every key optional; what is missing gets the wizard's default):

    project    {name, owner, dashboard_port}
    prefixes   {label, branch}
    tracker    {type: local|github|gitlab|jira, ...fields of that type}
    ci         {type: zuul|github-actions|gitlab-ci|none, ...}
    policy     {<action>: auto|ask|never, spec_review: ask|auto, spec_review_rounds: 1-5, fix_rounds: 1-10, review_parts: 1-50, log_download: auto|never, new_task: show|start}
    profiles   {default: <name or "">, allowed: [names], spec: <name in allowed, or "" for the
               job's own profile>, spec_review: <same>, review: <same>}: the profiles of the spec
               writer, of the spec reviewer and of the AI review of changes. In an edit only the keys given change;
               {} switches the section off
    scheduler  {enabled: bool, interval_minutes: int}
    repos      [{name, origin, upstream, fork, default_branch, checks: [..], flags: [..]}]
               fork: yes = a fork (upstream, the original repository, is then required and the
               pull requests go there); no = your own repository (no upstream, the pull requests
               stay in it). Left out: a fork if an upstream is given.
    agent      {launcher, checks_launcher, sandbox_checks: required}: the sandboxes (docs/sandbox.md);
               not asked for a new project, editable in its settings
    runner, factory_issues   kept as they are (not asked)
"""
import os
import re
import shutil
import time
from pathlib import Path

from factory import config, trackers
from factory.errors import FactoryError

POLICY = {
    "spec_review": "ask",
    "spec_review_rounds": 2,
    "after_spec_approval": "auto",
    "auto_fix": "ask",
    "fix_rounds": 3,
    "review_parts": 10,
    "push": "ask",
    "open_mr": "ask",
    "recheck_comment": "auto",
    "review_replies": "ask",
    "tracker_comment": "ask",
    "push_comment": "never",
    "tracker_label": "ask",
    "tracker_refine_label": "ask",
    "tracker_assign": "ask",
    "tracker_transition": "ask",
    "tracker_close": "ask",
    "tracker_story_points": "ask",
    "sync_fork": "auto",
}
# What the factory did before the policy existed; used by `import`.
IMPORTED_POLICY = dict(POLICY, review_replies="auto", tracker_comment="auto", tracker_assign="never",
                       tracker_label="auto", tracker_transition="auto",
                       tracker_story_points="auto")

SPEC_REVIEW_ROUNDS_MAX = 5
FIX_ROUNDS_MAX = 10
REVIEW_PARTS_MAX = 50
CIS = ("zuul", "github-actions", "gitlab-ci", "none")
FLAGS = ("context-only", "never-merge")
REPO_NAME = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]*$")
SECTIONS = ("project", "prefixes", "tracker", "ci", "trust", "factory_issues", "profiles", "agent", "runner", "scheduler")

HEADER = """\
# software-factory project config. Yours to edit; ignored by git.
# Shape documented in config.yaml.example.
# Policy values: auto | ask | never. Merging, and pushing to an upstream
# default branch, are always "never" and cannot be configured.
"""

PROJECT_MD = """\
# Project rules

Instructions specific to this project, read by the factory's agents.
Ignored by git.
"""


class InvalidAnswers(FactoryError):
    """The answers do not make a config; `problems` says what is wrong with each."""

    def __init__(self, problems):
        self.problems = list(problems)
        super().__init__("invalid answers:\n" + "\n".join(f"  - {p}" for p in self.problems))


def _text(value):
    return "" if value is None else str(value).strip()


def _words(value):
    """A list of strings, from a list or from 'a, b, c'."""
    if isinstance(value, str):
        value = value.split(",")
    return [str(v).strip() for v in (value or []) if str(v).strip()]


def _one_of(problems, label, value, options):
    if value not in options:
        problems.append(f"{label}: {value!r} is not one of {', '.join(options)}")
    return value


def _whole(problems, label, value, default):
    value = default if value in (None, "") else value
    if isinstance(value, bool) or not str(value).isdigit() or int(value) < 1:
        problems.append(f"{label}: {value!r} is not a positive number")
        return default
    return int(value)


def _project(problems, answers):
    a = dict(answers.get("project") or {})
    a["name"] = _text(a.get("name"))
    if not a["name"]:
        problems.append("project.name: required")
    a["owner"] = _text(a.get("owner"))
    a["dashboard_port"] = _whole(problems, "project.dashboard_port", a.get("dashboard_port"), 8765)
    if a["dashboard_port"] > 65535:
        problems.append(f"project.dashboard_port: {a['dashboard_port']} is not a port")
    return a


def _prefixes(answers):
    a = dict(answers.get("prefixes") or {})
    default = config.DEFAULT_PREFIX
    label = a.get("label", default)
    branch = a.get("branch", default + "/")
    return {"label": "" if label is None else str(label), "branch": "" if branch is None else str(branch)}


def _edited_prefixes(problems, answers):
    """The prefixes of an edit: a label prefix is a word (`factory`, `my-team`), a branch prefix may end in /."""
    a = _prefixes(answers)
    if a["label"] and not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.-]*", a["label"]):
        problems.append("prefixes.label: letters, digits, '-', '_' and '.' only (it is followed by ':todo' and so on)")
    if a["branch"] and not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_./-]*", a["branch"]):
        problems.append("prefixes.branch: letters, digits, '-', '_', '.' and '/' only")
    return a


def _tracker(problems, answers):
    t = dict(answers.get("tracker") or {})
    t["type"] = _one_of(problems, "tracker.type", t.get("type", "local"), trackers.types())
    if t["type"] in trackers.REGISTRY:
        trackers.REGISTRY[t["type"]].validate(problems, t)
        trackers.REGISTRY[t["type"]].validate_todo(problems, t)
        trackers.REGISTRY[t["type"]].validate_backlog(problems, t)
    return t


def _ci(problems, answers):
    """ci.bot is the exact account name of the CI's comments (a Zuul app on GitHub is `name[bot]`)."""
    ci = dict(answers.get("ci") or {})
    ci["type"] = _one_of(problems, "ci.type", ci.get("type", "none"), CIS)
    if ci["type"] in ("github-actions", "gitlab-ci"):
        return {"type": ci["type"]}
    return ci


def _trust(problems, answers):
    """Who may reach the agents besides the owner: `users` (logins, any case) and whether the forge's
    write permission counts (`by_permission`, on by default). None when the project sets nothing."""
    t = answers.get("trust")
    if t is None:
        return None
    if not isinstance(t, dict):
        problems.append("trust: expected users and by_permission")
        return None
    for key in t:
        if key not in ("users", "by_permission"):
            problems.append(f"trust.{key}: not one of users, by_permission")
    users = _words(t.get("users"))
    for name in users:
        if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.\[\]@-]*", name):
            problems.append(f"trust.users: {name!r} is not a login")
    return {"users": users, "by_permission": _flag(problems, "trust.by_permission", t.get("by_permission"), True)}


def _policy(problems, answers):
    policy = dict(POLICY, new_task="show")
    policy.update(answers.get("policy") or {})
    for key, value in policy.items():
        if key == "log_download":
            _one_of(problems, f"policy.{key}", value, ("auto", "never"))
        elif key == "spec_review":
            _one_of(problems, f"policy.{key}", value, ("ask", "auto"))
        elif key in ("spec_review_rounds", "fix_rounds", "review_parts"):   # reviewer sends back / CI fixes pushed by themselves / parts of an AI review
            top = {"spec_review_rounds": SPEC_REVIEW_ROUNDS_MAX, "fix_rounds": FIX_ROUNDS_MAX}.get(key, REVIEW_PARTS_MAX)
            try:
                policy[key] = int(value)
                if isinstance(value, bool) or (isinstance(value, float) and not value.is_integer()) or not 1 <= policy[key] <= top:
                    raise ValueError
            except (TypeError, ValueError):
                problems.append(f"policy.{key}: a whole number from 1 to {top}")
        elif key == "new_task":
            _one_of(problems, f"policy.{key}", value, ("show", "start"))
        else:
            _one_of(problems, f"policy.{key}", value, ("auto", "ask", "never"))
    if policy.get("log_download") is None:
        policy["log_download"] = "auto"
    return policy


def _profiles(problems, answers):
    pr = answers.get("profiles") or {}
    default = _text(pr.get("default"))
    if not default:
        return None
    names = _words(pr.get("allowed") or [default])
    out = {"default": default, "allowed": names if default in names else [default, *names]}
    for step in ("spec", "spec_review", "review"):    # steps that may have a profile of their own
        reviewer = pr.get(step)
        if reviewer is not None and not isinstance(reviewer, str):
            problems.append(f"profiles.{step}: {reviewer!r} is not a profile name (or empty for the job's profile)")
        elif _text(reviewer):
            reviewer = _text(reviewer)
            if reviewer not in out["allowed"]:
                problems.append(f"profiles.{step}: {reviewer!r} is not in profiles.allowed "
                                f"({', '.join(out['allowed'])}); allow it first")
            out[step] = reviewer
    return out


def _flag(problems, label, value, default):
    """A yes/no: a real boolean or a word such as yes, no, true, false. "false" must not mean on."""
    if value is None or value == "":
        return default
    if isinstance(value, bool):
        return value
    word = str(value).strip().lower()
    if word in ("yes", "true", "on", "1"):
        return True
    if word in ("no", "false", "off", "0"):
        return False
    problems.append(f"{label}: {value!r} is not yes or no")
    return default


AGENT_KEYS = ("launcher", "checks_launcher", "sandbox_checks")
ENGINE = Path(__file__).resolve().parents[3]


def _command_line(problems, label, text):
    """A launcher as typed: a valid command line whose program, when it is one of the factory's
    own (a relative path such as bin/sandbox-arapuca), exists."""
    import shlex
    try:
        words = shlex.split(text)
    except ValueError as e:
        problems.append(f"{label}: not a valid command line: {e}")
        return
    if words and "/" in words[0] and not words[0].startswith("/") and not (ENGINE / words[0]).is_file():
        problems.append(f"{label}: the factory has no {words[0]}")


def _agent(problems, answers):
    """The sandbox settings. An empty value removes its key; keys the form does not know stay."""
    a = answers.get("agent") or {}
    out = {}
    for key in ("launcher", "checks_launcher"):
        text = _text(a.get(key))
        if text:
            _command_line(problems, f"agent.{key}", text)
            out[key] = text
    required = _text(a.get("sandbox_checks"))
    if required:
        if required != "required":
            problems.append(f"agent.sandbox_checks: {required!r} is not \"required\" (or empty)")
        out["sandbox_checks"] = required
    out.update({k: v for k, v in a.items() if k not in AGENT_KEYS})
    return out or None


def sandbox_tools():
    """What this machine has for running checks in a sandbox: Arapuca's path ("" when it is not
    installed: the factory does not ship it) and whether macOS's sandbox-exec is there."""
    import sys
    arapuca = os.environ.get("ARAPUCA_BIN") or shutil.which("arapuca") or ""
    if arapuca and not os.access(arapuca, os.X_OK):
        arapuca = ""
    return {"arapuca": arapuca, "sandbox_exec": sys.platform == "darwin" and bool(shutil.which("sandbox-exec"))}


def _scheduler(problems, answers):
    sch = answers.get("scheduler") or {}
    # unattended work is opt-in, as in the interview
    return {"enabled": _flag(problems, "scheduler.enabled", sch.get("enabled"), False),
            "interval_minutes": _whole(problems, "scheduler.interval_minutes", sch.get("interval_minutes"), 15)}


def _fork_answer(problems, where, value, upstream):
    """True for a fork, False for your own repository. Not answered: a fork when an upstream is given."""
    if value is None or value == "":
        return bool(upstream)
    word = str(value).strip().lower()
    if word in ("true", "yes", "fork"):
        return True
    if word in ("false", "no", "own"):
        if upstream:
            problems.append(f"{where}: marked as your own repository but an upstream address is given "
                            "(remove it, or mark the repository as a fork)")
        return False
    problems.append(f"{where}: fork must be yes or no")
    return bool(upstream)


def _repos(problems, answers):
    repos, seen = [], set()
    for i, r in enumerate(answers.get("repos") or []):
        name = _text(r.get("name"))
        where = f"repos[{i}]" + (f" ({name})" if name else "")
        if not REPO_NAME.match(name):
            problems.append(f"{where}: name must be letters, digits, '.', '_' or '-'")
        elif name in seen:
            problems.append(f"{where}: name is used twice")
        seen.add(name)
        flags = _words(r.get("flags"))
        for flag in flags:
            if flag not in FLAGS:
                problems.append(f"{where}: flag {flag!r} is not one of {', '.join(FLAGS)}")
        entry = {k: r[k] for k in ("path", "forge", "host", "vcs") if r.get(k)}
        upstream = _text(r.get("upstream"))
        fork = _fork_answer(problems, where, r.get("fork"), upstream)
        if fork and not upstream:
            problems.append(f"{where}: a fork needs the upstream address (the original repository, "
                            "where the pull requests go)")
        entry.update(name=name, origin=_text(r.get("origin")), upstream=upstream if fork else "",
                     default_branch=_text(r.get("default_branch")) or "main",
                     checks=_words(r.get("checks")), flags=flags)
        repos.append(entry)
    return config.normalize({"repos": repos})["repos"]


def ordered(cfg, policy):
    """The sections in the order a config.yaml reads best."""
    out = {k: cfg[k] for k in SECTIONS if cfg.get(k)}
    out["policy"] = policy
    out["repos"] = [_repo_entry(r) for r in cfg["repos"]]
    return out


def _repo_entry(r):
    """A normalized repository as config.yaml writes it."""
    entry = {k: r[k] for k in ("name", "forge", "host", "origin", "upstream",
                               "default_branch") if r.get(k)}
    if r.get("path") != "repos/" + r["name"]:
        entry["path"] = r["path"]
    entry["checks"] = r.get("checks") or []
    if r.get("flags"):
        entry["flags"] = r["flags"]
    return entry


def build_config(answers):
    """Check the answers and return the config as an ordered dict.
    Raises InvalidAnswers listing every problem found."""
    problems = []
    cfg = {
        "project": _project(problems, answers),
        "prefixes": _prefixes(answers),
        "tracker": _tracker(problems, answers),
        "ci": _ci(problems, answers),
        "trust": _trust(problems, answers),
        "profiles": _profiles(problems, answers),
        "scheduler": _scheduler(problems, answers),
        "repos": _repos(problems, answers),
    }
    for kept in ("agent", "runner", "factory_issues"):   # the sandbox launcher must survive a rewrite
        cfg[kept] = answers.get(kept)
    policy = _policy(problems, answers)
    if problems:
        raise InvalidAnswers(problems)
    return ordered(cfg, policy)


def render(data):
    import yaml
    return HEADER + "\n" + yaml.safe_dump(data, sort_keys=False, width=100)


def write(path, data, say=print):
    """Write config.yaml (keeping a backup of an older one) and a project.md
    beside it when there is none."""
    path = Path(path)
    if path.is_file():
        backup = path.with_name(f"{path.name}.bak-{int(time.time())}")
        shutil.copy2(path, backup)
        say(f"backup: {backup}")
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(render(data))
    say(f"wrote {path}")
    rules = path.with_name("project.md")
    if not rules.exists():
        rules.write_text(PROJECT_MD)
        say(f"wrote {rules}")


# ---- changing a config.yaml that already exists ---------------------------------------
# The file is the owner's: comments, key order and sections the form does not know stay as they
# are. Only the text of the sections being changed is replaced, then the result is read back and
# checked before anything is written.

EDITABLE = ("scheduler", "policy", "profiles", "tracker", "ci", "prefixes", "repos", "agent", "trust", "pack")


class PackNeeded(FactoryError):
    """The pack folder is missing or empty: nothing is written until the caller says to make a pack there."""

    def __init__(self, path):
        self.path = str(path)
        super().__init__(f"there is no pack at {path}")


def _pack_folder(text, config_dir):
    """Where a typed pack folder is: `~` is the home folder, a relative path starts at the project's folder
    (the way pack.root_of reads it)."""
    p = Path(text).expanduser()
    return p if p.is_absolute() else config_dir / p


def _check_pack(problems, text, config_dir):
    """The pack folder as the owner typed it, checked. Returns (folder, state): state is "pack" (use it
    as it is), "empty" (a pack can be made there) or None (a problem was added)."""
    from factory import pack
    folder = _pack_folder(text, config_dir)
    try:
        state = pack.check_local(folder)
    except FactoryError as e:
        problems.append(f"pack: {e}")
        return folder, None
    if state == "empty":
        resolved = folder.resolve()
        if resolved == pack.ENGINE or pack.ENGINE in resolved.parents:
            problems.append(f"pack: {resolved} is inside the factory's own checkout; choose another folder")
            return folder, None
    return folder, state


def _unmake_pack(folder, existed, top=None):
    """Take away what pack.create made in a folder that was missing or empty. `top` is the topmost
    folder that was missing before: the folders from `folder` up to it go too, when they are empty."""
    def drop(p):
        try:
            if p.is_dir() and not p.is_symlink():
                shutil.rmtree(p, ignore_errors=True)
            elif p.exists() or p.is_symlink():
                p.unlink()
        except OSError:
            pass
    # only what pack.create makes: any other file is somebody else's and stays
    for name in ("agents", "lessons", "pack.yaml", ".git"):
        drop(folder / name)
    if existed or top is None:
        return
    here = folder
    while True:
        try:
            here.rmdir()
        except OSError:                     # missing already, or something else is in it: leave it
            if here.exists():
                break
        if here == top or here.parent == here:
            break
        here = here.parent


def _load(path):
    import yaml
    try:
        data = yaml.safe_load(Path(path).read_text()) or {}
    except (OSError, yaml.YAMLError) as e:
        raise FactoryError(f"{path}: {e}")
    if not isinstance(data, dict):
        raise FactoryError(f"{path}: expected a mapping")
    return data


def current(path):
    """The editable sections as they are now (policy with the defaults filled in)."""
    data = _load(path)
    scheduler = {"enabled": False, "interval_minutes": 15}
    scheduler.update(data.get("scheduler") or {})
    policy = dict(POLICY, new_task="show")
    policy.update(data.get("policy") or {})
    prefixes = config.normalize(data)["prefixes"]
    trust = data.get("trust") if isinstance(data.get("trust"), dict) else {}
    users = trust.get("users") or []
    users = [users] if isinstance(users, str) else users
    pack = data.get("pack")
    pack = ({"path": pack, "editable": True} if isinstance(pack, str)
            else {"path": "", "editable": True} if pack is None else {"raw": pack, "editable": False})
    return {"pack": pack, "scheduler": scheduler, "policy": policy, "profiles": data.get("profiles") or {},
            "trust": {"users": [str(u) for u in users] if isinstance(users, list) else [],
                      "by_permission": trust.get("by_permission", True) is not False},
            "prefixes": {"label": prefixes["label"], "branch": prefixes["branch"]},
            "tracker": data.get("tracker") or {"type": "local"}, "ci": data.get("ci") or {"type": "none"},
            "agent": data.get("agent") if isinstance(data.get("agent"), dict) else {},
            "repos": [dict(r, fork=bool(r.get("upstream"))) for r in data.get("repos") or [] if isinstance(r, dict)]}


def _is_key_line(line):
    return bool(line) and not line[0].isspace() and line[0] not in "#-"


def _splice(text, key, value):
    """`text` with the top-level section `key` replaced by `value` (removed when None)."""
    import yaml
    lines = text.splitlines()
    start = next((i for i, l in enumerate(lines) if re.match(rf"^{re.escape(key)}\s*:", l)), None)
    new = [] if value is None else yaml.safe_dump({key: value}, sort_keys=False, width=100).splitlines()
    if start is None:
        if value is None:
            return text
        while lines and not lines[-1].strip():
            lines.pop()
        return "\n".join(lines + ([""] if lines else []) + new) + "\n"
    end = start + 1
    last = start
    while end < len(lines) and not _is_key_line(lines[end]):
        if lines[end].strip() and not lines[end].lstrip().startswith("#") or lines[end].startswith("-"):
            last = end
        end += 1
    head, tail = lines[:start], lines[last + 1:]
    if value is None and not any(l.strip() for l in tail):      # the last section goes: so does the blank line before it
        while head and not head[-1].strip():
            head.pop()
        tail = []
    return "\n".join(head + new + tail) + "\n"


def edit(path, changes, say=print, create_pack=False):
    """Apply `changes` ({section: {key: value}}, sections from EDITABLE) to the config.yaml at
    `path`. Values are checked by the same code as a new project's answers and every problem is
    reported at once. Raises InvalidAnswers; writes a backup first.
    `pack` is a string (the folder of a local pack, "" or None removes the setting). A missing or empty
    folder raises PackNeeded unless `create_pack`: then a pack is made there, once everything else has been
    checked and just before the file is written."""
    path = Path(path)
    before = _load(path)
    problems = []
    unknown = [k for k in changes if k not in EDITABLE]
    if unknown:
        raise InvalidAnswers([f"{k}: cannot be edited here (editable: {', '.join(EDITABLE)})" for k in unknown])
    for key, change in changes.items():
        if key == "repos":
            if not isinstance(change, list) or not all(isinstance(r, dict) for r in change):
                problems.append("repos: expected a list of repositories")
        elif key == "pack":
            if change is not None and not isinstance(change, str):
                problems.append("pack: expected the folder of a pack as text (empty for none)")
        elif not isinstance(change, dict):
            problems.append(f"{key}: expected an object")
    if problems:
        raise InvalidAnswers(problems)
    merged = current(path)
    wanted = {}
    to_make = None                          # a pack folder to make once everything else is valid
    for key, change in changes.items():
        if key == "repos":                  # the list is set as a whole: what is not in it is removed
            wanted[key] = [_repo_entry(r) for r in _repos(problems, {"repos": change})]
            continue
        if key == "pack":                   # kept as typed; "" removes it
            text = (change or "").strip()
            wanted[key] = text or None
            if text:
                folder, state = _check_pack(problems, text, path.parent)
                if state == "empty":
                    to_make = folder
            continue
        answers = dict(merged[key])
        answers.update(change)
        if key == "ci" and "type" in change and change["type"] != merged["ci"].get("type"):
            answers = dict(change)          # another kind of CI: the old one's keys do not carry over
        if key == "tracker" and "type" in change and change["type"] != merged["tracker"].get("type"):
            answers = dict(change)
        if key == "profiles" and not change:    # {} switches the section off; any other change keeps the other keys
            answers = {}
        builders = {"scheduler": _scheduler, "policy": _policy, "profiles": _profiles,
                    "tracker": _tracker, "ci": _ci, "prefixes": _edited_prefixes, "agent": _agent,
                    "trust": _trust}
        wanted[key] = builders[key](problems, {key: answers})
    if problems:
        raise InvalidAnswers(problems)
    if to_make is not None and not create_pack:
        raise PackNeeded(to_make.resolve())
    import yaml
    text = path.read_text()
    for key, value in wanted.items():
        text = _splice(text, key, value)
    # the result must say exactly what was asked, and leave every other section as it was
    after = yaml.safe_load(text) or {}
    expected = dict(before)
    for key, value in wanted.items():
        if value is None:
            expected.pop(key, None)
        else:
            expected[key] = value
    if after != expected:
        raise FactoryError(f"{path}: the edit would change something else; nothing was written")
    made = None
    if to_make is not None:                 # create_pack is set: make the pack, and take it away if anything fails
        from factory import pack
        made = to_make.resolve()            # where pack.create makes it
        existed = made.exists()
        top = None                          # the topmost folder that is missing now: the ones this call makes
        if not existed:
            top = made
            while not top.parent.exists() and top.parent != top:
                top = top.parent
        notes = []
        try:
            pack.create(made, notes)
        except pack.PackError as e:         # the folder stopped being empty: it is not ours, touch nothing
            raise InvalidAnswers([f"pack: {e}"])
        except BaseException:
            _unmake_pack(made, existed, top)
            raise
        say(f"created the pack {made}" + (f" ({notes[0]})" if notes else ""))
    try:
        if text == path.read_text():
            say("nothing to change")
            return False
        backup = path.with_name(f"{path.name}.bak-{int(time.time())}")
        shutil.copy2(path, backup)
        tmp = path.with_name(path.name + ".tmp")
        tmp.write_text(text)
        tmp.replace(path)
    except Exception:
        if made is not None:
            _unmake_pack(made, existed, top)
        raise
    say(f"backup: {backup}\nwrote {path}")
    return True
