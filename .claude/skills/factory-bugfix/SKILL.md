---
name: factory-bugfix
description: Work a factory-internal bug from its issue (GitHub or GitLab) on the factory's issue repository — understand, spec, fix, review, and (after owner approval) land it. Use when the user runs /factory-bugfix <issue-number>.
---

# bugfix — fixing the factory itself

> `factory/bin/factory` below is the engine's `bin/factory`. In a project made with
> `factory create project` there is no `factory/` folder next to this skill: use the full path of
> the engine clone's `bin/factory` instead. It works on the project whose directory you are in, or
> the one named with `--project <name>`.

Usage: `/factory-bugfix <N>` where N is an issue on the factory's issue
repository (`factory/bin/factory get factory_issues.repo`, with `.type` and
`.host`; engine-level, set once per machine) labeled `factory-bug` or
`factory-improvement`.

This skill works in the **factory engine repository** (the `factory/` clone),
never inside a project's checkout or a job's worktree. Say which directory you
are working in before you change anything.

Commands below use `gh` when `factory_issues.type` is `github` and `glab` when
it is `gitlab` (with `GH_HOST` / `GITLAB_HOST` set from `factory_issues.host`
when it is not the default host).

Factory bugs are fixed as their own changes, from a spec, with review —
never silently patched inside a ticket job. This skill is that process.

## Flow

### 1. understand

- `gh issue view <N> --repo <repo>` (or `glab issue view <N> --repo <repo>`) — read the
  failure, reproduction, workaround, and suspected cause.
- Create the work dir: `bugs/<N>/` (gitignored). Save the issue text
  there as `issue.md`.
- Reproduce the bug if it's cheap and safe to do so. If a workaround
  was used, read the affected code and confirm the root cause — do not
  trust the issue's suspicion blindly.

### 2. spec

Write `bugs/<N>/spec.md`:
- Root cause (what the code actually does wrong, verified)
- The fix (minimal, with the reasoning)
- What is explicitly NOT fixed here (follow-ups get their own issues)
- How to verify the fix

### 3. fix

Implement in the factory repo working tree. Keep it minimal. Bugs in
the same file as earlier bugs are a smell: prefer
removing the bug class (shared helper/convention) over a third local
patch, but stay scoped to this issue's spec.

### 4. review

Spawn a `factory-reviewer` sub-agent with the diff and the spec.
BLOCKING findings loop back to the fix.

### 5. propose

Present the diff and the spec summary to the owner. **Do not commit,
push, or close the issue yet.**

### 6. land (only after the owner's express authorization)

- Run `factory/bin/factory test` — must pass (add or extend tests for the
  fixed behavior if missing).
- Commit with a message referencing the issue
  (`Closes: #<N>` in the body so the forge closes it), push to main.
- `gh issue close <N> --repo <repo>` (or `glab issue close ...`; or let the
  Closes reference do it).
- Note any follow-up issues discovered along the way via `factory report`.

## Rules

- Never widen scope beyond the issue's spec.
- If the fix changes Jira-guard allowlist or hard rules, call it out
  explicitly in the proposal — those are policy, not code.
- Reproduction that would write to real Jira or real MRs is not
  "cheap and safe": reason from code instead.
