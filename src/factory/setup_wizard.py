#!/usr/bin/env python3
"""Write config.yaml and project.md: interview, or import an older config.

Usage (through bin/setup.sh):
  setup_wizard.py configure   # interview; current values are the defaults
  setup_wizard.py import      # convert an older config.yaml, keeping a backup
"""
import shutil
import sys
import time
from pathlib import Path

import yaml

from factory import config

POLICY = {
    "after_spec_approval": "auto",
    "auto_fix": "ask",
    "push": "ask",
    "open_mr": "ask",
    "recheck_comment": "auto",
    "review_replies": "ask",
    "tracker_comment": "ask",
    "push_comment": "never",
    "tracker_label": "ask",
    "tracker_refine_label": "ask",
    "tracker_transition": "ask",
    "tracker_close": "ask",
    "tracker_story_points": "ask",
    "sync_fork": "auto",
}
# What the factory did before the policy existed; used by `import`.
IMPORTED_POLICY = dict(POLICY, review_replies="auto", tracker_comment="auto",
                       tracker_label="auto", tracker_transition="auto",
                       tracker_story_points="auto")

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


DOWNLOADER_HELP = """
  The factory does not include a Zuul log downloader. Without one, agents
  cannot read the logs of failed jobs. To use your own script, keep it in
  local/ (ignored by git) and give its path, e.g. local/download-logs.
  It is called as:
    <script> --api URL --tenant NAME --build-id ID --download-dir DIR
  and writes into DIR/NAME/ID/. Details: bin/log-download.sh
"""


def ask(prompt, default=""):
    answer = input(f"{prompt} [{default}]: ").strip()
    if answer == "-":  # explicit "empty"
        return ""
    return answer or default


def number(prompt, default):
    while True:
        value = ask(prompt, default)
        if str(value).isdigit() and int(value) > 0:
            return int(value)
        print("  type a number")


def choose(prompt, options, default):
    while True:
        value = ask(f"{prompt} ({'/'.join(options)})", default)
        if value in options:
            return value
        print(f"  pick one of: {', '.join(options)}")


def ordered(cfg, policy):
    out = {k: cfg[k] for k in
           ("project", "prefixes", "tracker", "ci", "factory_issues",
            "profiles", "runner", "scheduler")
           if cfg.get(k)}
    out["policy"] = policy
    out["repos"] = []
    for r in cfg["repos"]:
        entry = {k: r[k] for k in ("name", "forge", "host", "origin", "upstream",
                                   "default_branch") if r.get(k)}
        if r.get("path") != "repos/" + r["name"]:
            entry["path"] = r["path"]
        entry["checks"] = r.get("checks") or []
        if r.get("flags"):
            entry["flags"] = r["flags"]
        out["repos"].append(entry)
    return out


def write(path, data):
    if path.is_file():
        backup = path.with_name(f"{path.name}.bak-{int(time.time())}")
        shutil.copy2(path, backup)
        print(f"backup: {backup}")
    path.write_text(HEADER + "\n" + yaml.safe_dump(data, sort_keys=False, width=100))
    print(f"wrote {path}")
    rules = path.with_name("project.md")
    if not rules.exists():
        rules.write_text(PROJECT_MD)
        print(f"wrote {rules}")


def dotenv(path):
    if not path.is_file():
        return {}
    lines = (l.strip() for l in path.read_text().splitlines())
    return dict(l.split("=", 1) for l in lines if "=" in l and not l.startswith("#"))


def do_import(path):
    raw = yaml.safe_load(path.read_text()) if path.is_file() else None
    if not raw:
        sys.exit(f"import: no config at {path}")
    if "policy" in raw:
        print("config is already in the current format — nothing to do")
        return
    cfg = config.normalize(raw)
    cfg["project"].setdefault("name", path.parent.name)
    cfg["project"].setdefault("dashboard_port", 8765)
    issues = dotenv(path.with_name(".env")).get("FACTORY_GITLAB_PROJECT")
    if issues:
        cfg.setdefault("factory_issues", {"type": "gitlab", "repo": issues})
    write(path, ordered(cfg, dict(IMPORTED_POLICY, new_task="show")))


def do_configure(path):
    cfg = config.load(path)
    exists = path.is_file()
    raw = yaml.safe_load(path.read_text()) if exists else {}
    print("Press enter to keep the value in brackets; '-' for empty.\n")

    p = cfg["project"]
    folder = path.parent.resolve()
    folder = folder.parent if folder.name == "factory" else folder
    p["name"] = ask("Project name", p.get("name") or folder.name)
    p["owner"] = ask("Your username on the tracker/forge", p.get("owner", ""))
    p["dashboard_port"] = number("Dashboard port", p.get("dashboard_port", 8765))

    px = cfg["prefixes"]
    px["label"] = ask("Label prefix", px["label"])
    px["branch"] = ask("Branch prefix", px["branch"])

    t = cfg.get("tracker") or {}
    t["type"] = choose("Tracker", ["local", "github", "gitlab", "jira"],
                       t.get("type", "local"))
    if t["type"] == "jira":
        t["project"] = ask("Jira project key", t.get("project") or "")
        t["credentials"] = ask("Jira credentials file",
                               t.get("credentials", "~/.config/software-factory/jira.env"))
    elif t["type"] == "local":
        t["dir"] = ask("Folder with one <name>.md file per task", t.get("dir", "tasks"))
    else:
        t["repo"] = ask("Repository with the issues (owner/name)", t.get("repo") or "")
        t["host"] = ask("Its host", t.get("host", f"{t['type']}.com"))
    cfg["tracker"] = t

    ci = cfg.get("ci") or {}
    ci["type"] = choose("CI", ["zuul", "github-actions", "gitlab-ci", "none"],
                        ci.get("type", "none"))
    if ci["type"] == "zuul":
        ci["bot"] = ask("Zuul bot username", ci.get("bot", "zuul"))
        ci["api"] = ask("Zuul API URL (for log downloads)", ci.get("api", ""))
        ci["tenant"] = ask("Zuul tenant", ci.get("tenant", ""))
        print(DOWNLOADER_HELP)
        ci["log_downloader"] = ask("Log downloader script (empty = no log downloads)",
                                   ci.get("log_downloader", ""))
        script = Path(ci["log_downloader"]).expanduser() if ci["log_downloader"] else None
        if script and not (path.parent / script).is_file():
            print(f"  note: {path.parent / script} does not exist yet; "
                  "put your script there before using RCA")
    if ci["type"] in ("github-actions", "gitlab-ci"):
        ci = {"type": ci["type"]}
    cfg["ci"] = ci

    fi = cfg.get("factory_issues") or {}
    print("\nOptional: where to report bugs in the factory itself. This is NOT your\n"
          "project's code; your repositories are asked at the end.")
    fi["repo"] = ask("Factory bug reports go to (owner/name, empty = none)",
                     fi.get("repo", ""))
    if fi["repo"]:
        fi["type"] = choose("  hosted on", ["github", "gitlab"], fi.get("type", "gitlab"))
        fi["host"] = ask("Its host", fi.get("host", f"{fi['type']}.com"))
    cfg["factory_issues"] = fi if fi["repo"] else None

    policy = dict(POLICY, new_task="show")
    policy.update((raw or {}).get("policy") or {})
    print("\nSafety policy:")
    for key in POLICY:
        policy[key] = choose(f"  {key}", ["auto", "ask", "never"], policy[key])
    policy["log_download"] = choose("  log_download", ["auto", "never"],
                                    policy.get("log_download", "auto"))
    policy["new_task"] = choose("  new_task", ["show", "start"], policy["new_task"])

    pr = cfg.get("profiles") or {}
    print("\nAgent profiles (create them with bin/profile.sh):")
    default = ask("  default profile (empty = use agent.env)", pr.get("default", ""))
    if default:
        allowed = ask("  allowed profiles, comma separated",
                      ",".join(pr.get("allowed") or [default]))
        names = [n.strip() for n in allowed.split(",") if n.strip()]
        cfg["profiles"] = {"default": default,
                           "allowed": names if default in names else [default, *names]}
    else:
        cfg["profiles"] = None

    sch = cfg.get("scheduler") or {}
    print("\nScheduler (the dashboard checks tickets on a timer):")
    on = choose("  enabled", ["yes", "no"], "yes" if sch.get("enabled") else "no")
    cfg["scheduler"] = {"enabled": on == "yes",
                        "interval_minutes": number("  every how many minutes",
                                                    sch.get("interval_minutes", 15))}

    print("\nYour project's repositories, the code the factory works on "
          "(empty name to finish):")
    for r in cfg["repos"]:
        print(f"  already configured: {r['name']}")
    while True:
        name = ask("Repo name", "")
        if not name:
            break
        origin = ask("  clone URL (your fork, if you use one)", "")
        upstream = ask("  upstream URL (empty if not a fork)", "")
        branch = ask("  default branch", "main")
        checks = ask("  check commands, comma separated", "")
        flags = ask("  flags: context-only, never-merge (comma separated)", "")
        repo = {"name": name, "origin": origin, "upstream": upstream,
                "default_branch": branch,
                "checks": [c.strip() for c in checks.split(",") if c.strip()],
                "flags": [f.strip() for f in flags.split(",") if f.strip()]}
        cfg["repos"] = [r for r in cfg["repos"] if r["name"] != name]
        cfg["repos"] += config.normalize({"repos": [repo]})["repos"]

    write(path, ordered(cfg, policy))
    if not cfg["repos"]:
        print("warning: no repositories configured, so the factory has no code to work on.\n"
              "Add them with: bin/setup.sh --configure")


if __name__ == "__main__":
    actions = {"configure": do_configure, "import": do_import}
    if len(sys.argv) != 2 or sys.argv[1] not in actions:
        sys.exit(__doc__)
    actions[sys.argv[1]](config.config_path())
