#!/usr/bin/env python3
"""The pack: an optional directory (or git checkout) of agents and lessons.

With no `pack:` in config.yaml nothing changes: every prompt is the one in
the engine's agents/ folder. With a pack, a prompt is layered:

  1. the engine's built-in prompt              agents/<name>/prompt.md (in the engine)
  2. the pack's agent replaces it              agents/<name>/prompt.md (in the pack)
  3. a project override replaces that          projects/<project>/agents/<name>/prompt.md
  4. lessons are appended last                 lessons/_shared/<name>.md, lessons/<project>/<name>.md

A pack that is missing, unreadable, newer than this engine or not at its
pinned ref is ignored with one message on stderr; the built-in prompt is
used. A remote pack is only ever updated by `pack.sh sync`, never silently:
its prompts are instructions the agents follow.

config.yaml:
  pack: ~/packs/mine                       # a local directory (git optional)
  pack: {url: <git url>, ref: <tag|sha>, commit: ask}   # any git host, pinned

Usage (bin/pack.sh):
  pack.sh status             # what is active and why
  pack.sh init <dir>         # a private local pack: git init, no remote
  pack.sh sync [--yes]       # clone/fetch a remote pack and check out its ref;
                             # shows what changes and asks for --yes to move
  pack.sh prompt <name>      # print the layered prompt
  pack.sh agents             # every agent, where it comes from, what is wrong (see agentdefs.py)
"""
import hashlib
import json
import os
import subprocess
import sys
from pathlib import Path

from factory import config
from factory.errors import FactoryError

ENGINE = Path(__file__).resolve().parents[2]
FORMAT = 1
COMMIT_MODES = ("auto", "ask", "never")
_warned = set()


def warn(message):
    if message not in _warned:
        _warned.add(message)
        print(f"pack: {message}", file=sys.stderr)


def settings(cfg):
    """The `pack:` setting as a dict, or None when there is none."""
    raw = cfg.get("pack")
    if not raw:
        return None
    s = {"path": raw} if isinstance(raw, str) else dict(raw) if isinstance(raw, dict) else None
    if s is None or not (s.get("path") or s.get("url")):
        warn("the `pack:` setting needs a path or a url; ignoring it")
        return None
    if s.get("commit", "ask") not in COMMIT_MODES:
        warn(f"commit must be one of {', '.join(COMMIT_MODES)}; using ask")
        s["commit"] = "ask"
    s.setdefault("commit", "ask")
    return s


def cache_dir(url):
    base = os.environ.get("FACTORY_PACKS_DIR") or str(Path.home() / ".config/software-factory/packs")
    return Path(base) / hashlib.sha1(url.encode()).hexdigest()[:12]


def _git(root, *args):
    r = subprocess.run(["git", "-C", str(root), *args], capture_output=True, text=True)
    return r.returncode, (r.stdout + r.stderr).strip()


def _rev(root, ref):
    for cand in (f"origin/{ref}", ref):  # a branch means what the remote has now
        code, out = _git(root, "rev-parse", "--verify", "--quiet", f"{cand}^{{commit}}")
        if code == 0:
            return out
    return None


def root_of(s, cfg_dir):
    """Where the pack's files are, or None (with a message) when unusable."""
    if s.get("path"):
        p = Path(str(s["path"])).expanduser()
        return p if p.is_absolute() else cfg_dir / p
    root = cache_dir(s["url"])
    if not s.get("ref"):
        warn("a remote pack must pin a ref (a tag or a commit); ignoring it")
        return None
    if not (root / ".git").exists():
        warn("the remote pack is not cloned yet: sync it with `factory pull pack`")
        return None
    want, have = _rev(root, str(s["ref"])), _git(root, "rev-parse", "HEAD")[1]
    if not want or want != have:
        warn(f"the checkout is not at the pinned ref {s['ref']}: sync it with `factory pull pack`")
        return None
    return root


def _read_manifest(root):
    """(pack.yaml as a dict, None), or (None, why it is unusable)."""
    try:
        import yaml
        data = yaml.safe_load((root / "pack.yaml").read_text()) or {}
    except Exception as e:
        return None, f"cannot read {root}/pack.yaml ({type(e).__name__})"
    fmt = data.get("format") if isinstance(data, dict) else None
    if type(fmt) is not int or fmt < 1:
        return None, f"{root}/pack.yaml has no positive integer `format`"
    if fmt > FORMAT:
        return None, f"{root} is pack format {fmt}, this engine reads up to {FORMAT}"
    return data, None


def manifest(root):
    """The pack's pack.yaml as a dict, or None (with a message)."""
    data, why = _read_manifest(root)
    if why:
        warn(f"{why}; using the built-in agents")
    return data


class PackError(FactoryError):
    """A folder cannot be a pack, or a pack cannot be made there."""


def check_local(path):
    """What a local pack folder is: "pack" (a usable pack.yaml), or "empty" (missing or empty: a pack
    can be made there). Raises PackError for a file, a folder with other files and no pack.yaml, or a
    pack.yaml this engine cannot use. Writes nothing."""
    path = Path(path)
    if not path.exists():
        return "empty"
    if not path.is_dir():
        raise PackError(f"{path} is a file, not a folder")
    if (path / "pack.yaml").exists():
        _, why = _read_manifest(path)
        if why:
            raise PackError(f"{why}: fix it, or choose another folder")
        return "pack"
    if any(path.iterdir()):
        raise PackError(f"{path} has files in it and no pack.yaml, so it is not a pack: "
                        "choose an empty or missing folder to make a new one")
    return "empty"


def active(cfg=None):
    """(root, settings) of the usable pack, or None."""
    cfg = cfg if cfg is not None else config.load()
    s = settings(cfg)
    if not s:
        return None
    root = root_of(s, config.config_path().parent)
    if root is None:
        return None
    if not root.is_dir():
        warn(f"{root} is not a directory; using the built-in agents")
        return None
    return (root, s) if manifest(root) is not None else None


def project_of(cfg):
    return str((cfg.get("project") or {}).get("name") or config.config_path().parent.name)


def _read(path):
    """The file's text, or None when absent or unreadable (the latter warns)."""
    try:
        text = path.read_text() if path.is_file() else None
    except (OSError, UnicodeDecodeError) as e:
        warn(f"cannot read {path} ({type(e).__name__}); skipping it")
        return None
    if text is not None and not text.strip():
        warn(f"{path} is empty; skipping it")
        return None
    return text


def prompt(name, cfg=None):  # pass the caller's cfg: the pack and project then match its config
    """The prompt for an agent, layered. Raises like a plain read when the
    engine has no such prompt and the pack does not define one."""
    cfg = cfg if cfg is not None else config.load()
    builtin = ENGINE / "agents" / name / "prompt.md"
    found = active(cfg)
    if not found:
        return builtin.read_text()
    root, _ = found
    project = project_of(cfg)
    text = None
    for path in (root / "projects" / project / "agents" / name / "prompt.md",
                 root / "agents" / name / "prompt.md"):
        text = _read(path)
        if text is not None:
            break
    if text is None:
        text = builtin.read_text()
    lessons = [t.strip() for t in (_read(root / "lessons" / "_shared" / f"{name}.md"),
                                    _read(root / "lessons" / project / f"{name}.md")) if t and t.strip()]
    if lessons:
        text = text.rstrip() + "\n\n## Lessons learned\n\n" + "\n\n".join(lessons) + "\n"
    return text


def create(target, notes=None):
    """Make a private local pack in a missing or empty folder and return its path. Raises PackError
    when the folder is not empty. A failed `git init` is not a failure: it is added to `notes`."""
    target = Path(target).expanduser().resolve()
    if target.exists() and (not target.is_dir() or any(target.iterdir())):
        raise PackError(f"{target} is not an empty directory")
    (target / "agents").mkdir(parents=True, exist_ok=True)
    (target / "lessons" / "_shared").mkdir(parents=True, exist_ok=True)
    for keep in (target / "agents", target / "lessons" / "_shared"):
        (keep / ".gitkeep").write_text("")
    (target / "pack.yaml").write_text(f"name: {json.dumps(target.name)}\nformat: {FORMAT}\n")
    code, out = _git(target, "init", "-q")
    if code != 0 and notes is not None:
        notes.append(f"git init failed: {out}")
    return target


def init(target):
    notes = []
    try:
        target = create(target, notes)
    except PackError as e:
        sys.exit(f"pack: {e}")
    print(f"created {target}" + (f" ({notes[0]})" if notes else ""))
    print(f"no remote is configured: this pack stays on this machine.\nuse it with:\n  pack: {target}")


def sync(yes=False):
    cfg = config.load()
    s = settings(cfg)
    if not s or not s.get("url"):
        sys.exit("pack: sync is for a remote pack ({url, ref}); a local path needs none")
    if not s.get("ref"):
        sys.exit("pack: pin a ref (a tag or a commit) in config.yaml before syncing")
    if str(s["url"]).startswith("-") or str(s["url"]).startswith("ext::"):
        sys.exit("pack: that url is not a git remote")
    root = cache_dir(s["url"])
    if (root / ".git").exists():
        code, out = _git(root, "fetch", "--tags", "--force", "--prune", "origin")
    else:
        root.parent.mkdir(parents=True, exist_ok=True)
        r = subprocess.run(["git", "clone", "-q", "--", s["url"], str(root)], capture_output=True, text=True)
        code, out = r.returncode, (r.stdout + r.stderr).strip()
    if code != 0:
        sys.exit(f"pack: could not fetch {s['url']}: {out[-300:]}")
    want = _rev(root, str(s["ref"]))
    if not want:
        sys.exit(f"pack: {s['ref']} is not in {s['url']}")
    have = _git(root, "rev-parse", "HEAD")[1] if _git(root, "rev-parse", "--verify", "--quiet", "HEAD")[0] == 0 else None
    if have and have != want:
        print(_git(root, "diff", "--stat", have, want)[1] or "(no file changes)")
        if not yes:
            sys.exit(f"pack: {s['ref']} moves {have[:10]} -> {want[:10]}; these prompts are "
                     "instructions your agents follow. Read the change, then re-run with --yes")
    code, out = _git(root, "checkout", "-q", "--detach", want)
    if code != 0:
        sys.exit(f"pack: checkout failed: {out[-300:]}")
    print(f"pack at {s['ref']} ({want[:10]}): {root}")


def status():
    cfg = config.load()
    s = settings(cfg)
    if not s:
        print("no pack configured: built-in agents only")
        return
    found = active(cfg)
    if not found:
        print("a pack is configured but not usable (see the message above): built-in agents only")
        return
    root, s = found
    agents = sorted(p.parent.name for p in (root / "agents").glob("*/prompt.md"))
    print(f"pack {root}\ncommit: {s['commit']}\nagents: {', '.join(agents) or '(none)'}")


def main(argv):
    cmd, args = (argv[0], argv[1:]) if argv else ("", [])
    if cmd == "status":
        status()
    elif cmd == "init" and len(args) == 1:
        init(args[0])
    elif cmd == "sync":
        sync("--yes" in args)
    elif cmd == "agents":
        from factory import agentdefs
        agentdefs.main(["agents"])
    elif cmd == "prompt" and len(args) == 1:
        sys.stdout.write(prompt(args[0]))
    else:
        sys.exit(__doc__)


if __name__ == "__main__":
    main(sys.argv[1:])
