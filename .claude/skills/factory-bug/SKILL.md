---
name: factory-bug
description: Report a factory problem or improvement — interview the owner, write a spec, file it as an issue (GitHub or GitLab) on the factory's own issue repository (`factory_issues`, set once per machine). Use when the user runs /factory-bug and describes something wrong with or missing in the factory itself.
---

# bug — report a factory problem or improvement

> `factory/bin/factory` below is the engine's `bin/factory`. In a project made with
> `factory create project` there is no `factory/` folder next to this skill: use the full path of
> the engine clone's `bin/factory` instead. It works on the project whose directory you are in, or
> the one named with `--project <name>`.

Usage: `/factory-bug <description>` — the user describes something wrong with,
or missing from, the factory itself (scripts, dashboard, skill, agents,
workflow). This skill turns that report into a speced issue that
`/factory-bugfix <N>` can then execute.

## Flow

### 1. classify

Bug (something broken) or improvement (something missing/slow/painful)?
Use label `factory-bug` or `factory-improvement` accordingly. When in
doubt, ask the owner.

### 2. interview

Ask the owner questions until you can write a complete spec — but ask
only what matters, typically:
- What exactly happens vs. what should happen (for bugs: reproduction)
- Scope boundaries — what is explicitly NOT part of this change
- Constraints (performance, security, existing rules like no /loop,
  never-merge, Jira guard)
- Acceptance: how do we know it works

Batch related questions; don't interrogate one at a time if a group
would do. If the owner's description already answers something, don't
ask it again.

### 3. spec

Write the spec (confirm with the owner before filing):
- Problem / motivation
- Proposed approach (from the interview)
- Out of scope
- Acceptance criteria
- Any risks (e.g. touches hard rules, Jira allowlist, security)

### 4. file (after the owner approves filing)

Factory issues are about the factory, not about the project you are in. If
the report came up while working on a project, add a line
`Reported from project: <name>` (`factory/bin/factory get project.name`) to the
spec body as context; it does not change where the issue goes.

Confirm with the owner, then run
`factory/bin/factory report "<title>" <spec-file> [factory-bug|factory-improvement]`.
Save the spec locally under `bugs/<N>/spec.md` once the issue number is
known (move/annotate the draft).

### 5. hand off

Tell the owner the issue number and suggest `/factory-bugfix <N>` when they're
ready to have it implemented.

## Rules

- Never implement anything during /factory-bug — this skill only reports and
  specs. Implementation belongs to /factory-bugfix.
- If the report turns out to be an active production failure (factory
  broken right now), still file it, and note any safe workaround.
- Specs referencing hard rules or the Jira allowlist must say so
  explicitly — those are policy changes, not just code.
