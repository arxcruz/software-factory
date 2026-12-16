#!/usr/bin/env python3
"""Single reader for the project's config.yaml.

Understands the current layout and the older generated one, so a clone
keeps working before it is imported with `bin/setup.sh --import`.

Usage (normally through bin/cfg.sh):
  config.py get <dotted.key> [default]   # lists print one item per line
  config.py label <name>                 # label with the project prefix
  config.py branch <ticket>              # branch name for a job
  config.py repos [--flag FLAG]          # repo names
  config.py repo <name> <field> [default]
"""
import os
import re
import sys
from pathlib import Path

ENGINE = Path(__file__).resolve().parents[2]
DEFAULT_PREFIX = "factory"


def config_path():
    if os.environ.get("FACTORY_CONFIG"):
        return Path(os.environ["FACTORY_CONFIG"])
    from factory.core import paths
    return paths.factory_dir() / "config.yaml"


def host_of(url):
    m = re.match(r"(?:\w+://)?(?:[^@/]+@)?([^:/]+)", url or "")
    return m.group(1) if m else ""


def forge_of(url):
    return "github" if "github" in host_of(url) else "gitlab"


def normalize(raw):
    """Return the current layout, translating the old generated one."""
    cfg = dict(raw or {})
    legacy = "label_prefix" in cfg or "submission" in cfg
    sub = cfg.get("submission") or {}

    project = dict(cfg.get("project") or {})
    if cfg.get("owner_user"):
        project.setdefault("owner", cfg["owner_user"])
    cfg["project"] = project

    prefixes = dict(cfg.get("prefixes") or {})
    if "label_prefix" in cfg:
        prefixes.setdefault("label", cfg["label_prefix"])
    if "branch_prefix" in sub:
        prefixes.setdefault("branch", sub["branch_prefix"])
    # A missing key gets the default; an empty value means "no prefix".
    prefixes.setdefault("label", DEFAULT_PREFIX)
    prefixes.setdefault("branch", DEFAULT_PREFIX + "/")
    prefixes = {k: v or "" for k, v in prefixes.items()}
    cfg["prefixes"] = prefixes

    if legacy:
        if "jira" in cfg:
            cfg.setdefault("tracker", {"type": "jira",
                                       "project": cfg["jira"].get("project")})
        if "zuul" in cfg:
            cfg.setdefault("ci", {"type": "zuul"})

    never_merge = sub.get("never_merge_repos") or []
    repos = []
    for r in cfg.get("repos") or []:
        r = dict(r)
        url = r.get("upstream") or r.get("origin") or ""
        r.setdefault("path", "repos/" + r["name"])
        r.setdefault("forge", r.get("vcs") or forge_of(url))
        r.setdefault("host", host_of(url))
        r.setdefault("default_branch", "main")
        r.setdefault("checks", [])
        flags = list(r.get("flags") or [])
        if r["name"] in never_merge and "never-merge" not in flags:
            flags.append("never-merge")
        r["flags"] = flags
        repos.append(r)
    cfg["repos"] = repos
    return cfg


def base_name(key):
    """The repository of a job entry: "app~fix" is a second one on "app"."""
    return key.split("~", 1)[0]


def load(path=None):
    path = Path(path or config_path())
    if not path.is_file():
        return normalize({})
    try:
        import yaml
    except ImportError:
        sys.exit(f"config: PyYAML missing — run {ENGINE}/bin/setup.sh")
    return normalize(yaml.safe_load(path.read_text()))


def show(value):
    if isinstance(value, list):
        for item in value:
            print(item)
    elif isinstance(value, bool):
        print("true" if value else "false")
    else:
        print("" if value is None else value)


def main(argv):
    if not argv:
        sys.exit(__doc__)
    cmd, args = argv[0], argv[1:]
    cfg = load()
    if cmd == "get":
        node = cfg
        for part in args[0].split("."):
            node = node.get(part) if isinstance(node, dict) else None
        show(node if node is not None else (args[1] if len(args) > 1 else ""))
    elif cmd == "label":
        prefix = cfg["prefixes"]["label"]
        print(f"{prefix}:{args[0]}" if prefix else args[0])
    elif cmd == "branch":
        print(cfg["prefixes"]["branch"] + args[0])
    elif cmd == "repos":
        flag = args[1] if args[:1] == ["--flag"] else None
        show([r["name"] for r in cfg["repos"] if not flag or flag in r["flags"]])
    elif cmd == "repo":
        repo = next((r for r in cfg["repos"] if r["name"] == base_name(args[0])), {})
        value = repo.get(args[1])
        show(value if value is not None else (args[2] if len(args) > 2 else ""))
    else:
        sys.exit(__doc__)


if __name__ == "__main__":
    main(sys.argv[1:])
