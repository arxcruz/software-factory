#!/usr/bin/env python3
"""Write config.yaml and project.md: interview, or import an older config.

Usage (through bin/setup.sh):
  setup_wizard.py configure   # interview; current values are the defaults
  setup_wizard.py import      # convert an older config.yaml, keeping a backup
"""
import sys
from pathlib import Path

import yaml

from factory import config
from factory.core.project_config import (HEADER, IMPORTED_POLICY, POLICY, PROJECT_MD,  # noqa: F401
                                         InvalidAnswers, build_config, ordered, write)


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


def required(prompt, default=""):
    """Ask until there is an answer."""
    while True:
        value = ask(prompt, default)
        if value:
            return value
        print("  an answer is needed")


def interview(path, name=None, port=None):
    """Ask the owner about the project. Returns the answers for build_config;
    what is already in the config at `path` is each question's default."""
    cfg = config.load(path)
    raw = yaml.safe_load(path.read_text()) if path.is_file() else {}
    answers = {}
    print("Press enter to keep the value in brackets; '-' for empty.\n")

    p = cfg["project"]
    folder = path.parent.resolve()
    folder = folder.parent if folder.name == "factory" else folder
    p["name"] = ask("Project name", p.get("name") or name or folder.name)
    p["owner"] = ask("Your username on the tracker/forge", p.get("owner", ""))
    p["dashboard_port"] = number("Dashboard port", p.get("dashboard_port") or port or 8765)
    answers["project"] = p

    px = cfg["prefixes"]
    px["label"] = ask("Label prefix", px["label"])
    px["branch"] = ask("Branch prefix", px["branch"])
    answers["prefixes"] = px

    t = cfg.get("tracker") or {}
    t["type"] = choose("Tracker", ["local", "github", "gitlab", "jira"],
                       t.get("type", "local"))
    if t["type"] == "jira":
        t["project"] = required("Jira project key", t.get("project") or "")
        t["credentials"] = ask("Jira credentials file",
                               t.get("credentials", "~/.config/software-factory/jira.env"))
    elif t["type"] == "local":
        t["dir"] = ask("Folder with one <name>.md file per task", t.get("dir", "tasks"))
    else:
        t["repo"] = required("Repository with the issues (owner/name)", t.get("repo") or "")
        t["host"] = ask("Its host", t.get("host", f"{t['type']}.com"))
    answers["tracker"] = t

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
    answers["ci"] = ci

    policy = dict(POLICY, new_task="show")
    policy.update((raw or {}).get("policy") or {})
    print("\nSafety policy:")
    for key in POLICY:
        if key in ("spec_review", "spec_review_rounds", "fix_rounds", "review_parts"):      # opt-in, with its own choices (ask | auto): switched on in the settings, not asked here
            continue
        policy[key] = choose(f"  {key}", ["auto", "ask", "never"], policy[key])
    policy["log_download"] = choose("  log_download", ["auto", "never"],
                                    policy.get("log_download", "auto"))
    policy["new_task"] = choose("  new_task", ["show", "start"], policy["new_task"])
    answers["policy"] = policy

    pr = cfg.get("profiles") or {}
    from factory import agents
    from factory.core import agent_profiles
    have = agent_profiles.names()
    print("\nAgent: a profile says which agent (claude, opencode, codex, agy) works on the tasks and with")
    print("which model. One is needed before any task can start. On this machine: " + (", ".join(have) or "none"))
    default = ask("  profile to use (a name above, a new name to make one, empty = the old agent.env)",
                  pr.get("default", ""))
    if default and default not in have:
        agent = choose("  agent for the new profile", list(agents.ADAPTERS), "claude")
        model = ask("  model (empty = the agent's default; opencode needs provider/model)", "")
        agent_profiles.create(default, agent, "", model)
        print(f"  made profile {default}")
    answers["profiles"] = {"default": default}
    if default:
        answers["profiles"]["allowed"] = ask(
            "  allowed profiles, comma separated", ",".join(pr.get("allowed") or [default]))

    sch = cfg.get("scheduler") or {}
    print("\nScheduler (the dashboard checks tickets on a timer):")
    on = choose("  enabled", ["yes", "no"], "yes" if sch.get("enabled") else "no")
    answers["scheduler"] = {"enabled": on == "yes",
                            "interval_minutes": number("  every how many minutes",
                                                       sch.get("interval_minutes", 15))}

    print("\nYour project's repositories, the code the factory works on "
          "(empty name to finish):")
    repos = list(cfg["repos"])
    for r in repos:
        print(f"  already configured: {r['name']}")
    while True:
        name = ask("Repo name", "")
        if not name:
            break
        kind = choose("  is it your own repository, or a fork of someone else's", ["own", "fork"], "own")
        origin = ask("  clone URL" + (" (your fork)" if kind == "fork" else ""), "")
        upstream = required("  upstream URL (the original repository, where pull requests go)") \
            if kind == "fork" else ""
        branch = ask("  default branch", "main")
        checks = ask("  check commands, comma separated", "")
        flags = ask("  flags: context-only, never-merge (comma separated)", "")
        repo = {"name": name, "origin": origin, "upstream": upstream, "fork": kind == "fork",
                "default_branch": branch, "checks": checks, "flags": flags}
        repos = [r for r in repos if r["name"] != name] + [repo]
    answers["repos"] = repos
    for kept in ("agent", "runner", "factory_issues"):
        answers[kept] = cfg.get(kept)
    return answers


def do_configure(path, name=None, port=None):
    answers = interview(path, name, port)
    try:
        data = build_config(answers)
    except InvalidAnswers as e:
        sys.exit(str(e))
    write(path, data)
    if not data["repos"]:
        print("warning: no repositories configured, so the factory has no code to work on.\n"
              "Add them with: bin/setup.sh --configure")


if __name__ == "__main__":
    actions = {"configure": do_configure, "import": do_import}
    if len(sys.argv) != 2 or sys.argv[1] not in actions:
        sys.exit(__doc__)
    actions[sys.argv[1]](config.config_path())
