#!/usr/bin/env python3
"""Agent definitions: what an agent is, in one small folder.

  agents/<name>/agent.yaml   who it is and what it may do
  agents/<name>/prompt.md    what it is told

The engine ships its own agents this way (agents/ at the engine root), and a
pack (see pack.py) uses the same layout, so a user's agent is first-class.

agent.yaml:
  name: fix                   # the folder name
  description: "one line"
  trigger: {hook: engine}     # engine | after-spec | before-push | on-ci-failure | on-label | manual
  inputs: [spec, worktree]    # what the agent may be given (see INPUTS)
  permissions: read_only      # read_only | edit_files: never more than these
  output: report              # report | diff | comment | proposal
  approval: ask               # ask | auto, for outward actions it proposes (policy still wins)
  profile: work               # optional: which agent profile runs it

Only the prompt of a built-in agent can be replaced by a pack: its other
fields are code the engine already follows, so a pack's agent.yaml for a
built-in name is checked but its settings are not used. An agent a pack adds
under a new name is defined entirely by its agent.yaml. (Running those on
their triggers is the next step; this module only defines and checks them.)

Usage (bin/pack.sh):
  pack.sh agents             # every agent, where it comes from, what is wrong
"""
import re
import sys
from pathlib import Path

from factory import config
from factory import pack

ENGINE = Path(__file__).resolve().parents[2]
BUILTIN_DIR = ENGINE / "agents"
HOOKS = ("after-spec", "before-push", "on-ci-failure", "on-label", "manual")
TRIGGERS = ("engine",) + HOOKS            # `engine` is for built-ins: the runner calls them itself
INPUTS = ("ticket", "spec", "diff", "worktree", "ci-log", "reviews", "research", "chat", "incidents")
PERMISSIONS = ("read_only", "edit_files")
OUTPUTS = ("report", "diff", "comment", "proposal")
APPROVALS = ("ask", "auto")
HOOKS_RUN = ("manual", "after-spec", "on-ci-failure")   # the hooks that fire today (see useragents.py)
NAME = re.compile(r"[a-z][a-z0-9-]{0,30}")


class DefError(Exception):
    pass


def validate(raw, folder_name, builtin):
    """A checked agent definition (dict with every field), or DefError."""
    if not isinstance(raw, dict):
        raise DefError("agent.yaml must be a mapping")
    if raw.get("name") != folder_name:
        raise DefError(f"name must be '{folder_name}' (the folder name)")
    if not NAME.fullmatch(folder_name):
        raise DefError("name must be lowercase letters, digits and dashes")
    desc = raw.get("description")
    if not isinstance(desc, str) or not desc.strip() or len(desc) > 200:
        raise DefError("description is required (one line, up to 200 characters)")
    trig = raw.get("trigger") or ({"hook": "engine"} if builtin else {"hook": "manual"})
    if not isinstance(trig, dict) or trig.get("hook") not in TRIGGERS:
        raise DefError(f"trigger.hook must be one of {', '.join(TRIGGERS)}")
    if trig["hook"] == "engine" and not builtin:
        raise DefError("trigger.hook: engine is only for the engine's own agents")
    if trig["hook"] == "on-label" and not str(trig.get("label", "")).strip():
        raise DefError("an on-label trigger needs a label")
    inputs = raw.get("inputs") or []
    if not isinstance(inputs, list) or any(i not in INPUTS for i in inputs):
        raise DefError(f"inputs must be a list of: {', '.join(INPUTS)}")
    out = {"name": folder_name, "description": desc.strip(), "trigger": dict(trig), "inputs": list(inputs)}
    for key, allowed, default in (("permissions", PERMISSIONS, "read_only"), ("output", OUTPUTS, "report"),
                                  ("approval", APPROVALS, "ask")):
        value = raw.get(key, default)
        if value not in allowed:
            raise DefError(f"{key} must be one of {', '.join(allowed)}")
        out[key] = value
    profile = raw.get("profile")
    if profile is not None and not (isinstance(profile, str) and re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_-]*", profile)):
        raise DefError("profile must be a profile name")
    out["profile"] = profile
    return out


def _load_yaml(path):
    import yaml
    return yaml.safe_load(path.read_text())


def _read_dir(folder, builtin, known=()):
    """{name: definition} for the agent folders under `folder`; a bad one is
    skipped with a message (built-ins are the engine's own: a bad one is a bug)."""
    found, errors = {}, {}
    for d in sorted(p for p in folder.glob("*") if p.is_dir()):
        try:
            if not (d / "agent.yaml").is_file():
                if builtin:
                    raise DefError("agent.yaml is missing")
                continue  # a prompt-only override folder: pack.prompt() handles it
            raw = _load_yaml(d / "agent.yaml")
            definition = validate(raw, d.name, builtin or d.name in known)
            if not (d / "prompt.md").is_file() or not (d / "prompt.md").read_text().strip():
                raise DefError("prompt.md is missing or empty")
            found[d.name] = definition
        except DefError as e:
            errors[d.name] = str(e)
        except Exception as e:  # unreadable or malformed YAML
            errors[d.name] = f"cannot read agent.yaml ({type(e).__name__})"
    return found, errors


def load(cfg=None):
    """(agents, problems): every usable agent by name, each with `source`
    (built-in | pack) and `prompt` (where its base prompt is), and what was
    skipped and why."""
    cfg = cfg if cfg is not None else config.load()
    agents, problems = {}, {}
    builtin, bad = _read_dir(BUILTIN_DIR, True)
    for name, d in builtin.items():
        agents[name] = dict(d, source="built-in", prompt=str(BUILTIN_DIR / name / "prompt.md"))
    problems.update({f"{n} (built-in)": m for n, m in bad.items()})
    found = pack.active(cfg)
    if found:
        root = found[0]
        extra, bad = _read_dir(root / "agents", False, set(builtin))
        for name, d in extra.items():
            if name in agents:  # only the prompt of a built-in can be replaced
                if {k: d[k] for k in d if k != "description"} != {k: agents[name][k] for k in d if k != "description"}:
                    problems[f"{name} (pack)"] = "its settings differ from the built-in agent; only its prompt is used"
                agents[name].update(source="built-in", prompt=str(root / "agents" / name / "prompt.md"),
                                    replaced_by="pack")
            else:
                agents[name] = dict(d, source="pack", prompt=str(root / "agents" / name / "prompt.md"))
        problems.update({f"{n} (pack)": m for n, m in bad.items()})
        for name in builtin:  # a prompt-only override has no agent.yaml
            path = root / "agents" / name / "prompt.md"
            if not agents[name].get("replaced_by") and path.is_file() and path.read_text().strip():
                agents[name].update(prompt=str(path), replaced_by="pack")
    return agents, problems


def names(cfg=None):
    return sorted(load(cfg)[0])


def main(argv):
    if argv != ["agents"]:
        sys.exit(__doc__)
    cfg = config.load()
    agents, problems = load(cfg)
    for name in sorted(agents):
        a = agents[name]
        tag = a["source"] + (" (prompt from the pack)" if a.get("replaced_by") else "")
        hook = a["trigger"]["hook"]
        note = "" if hook in ("engine", "manual") or hook in HOOKS_RUN else "  (this hook does not run yet)"
        print(f"{name:10} {tag:32} {a['permissions']:10} {a['output']:9} {hook}{note}")
    for what, why in sorted(problems.items()):
        print(f"problem: {what}: {why}")


if __name__ == "__main__":
    main(sys.argv[1:])
