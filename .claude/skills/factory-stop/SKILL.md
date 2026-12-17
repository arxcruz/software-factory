---
name: factory-stop
description: Stop the factory dashboard (background HTTP server). Use when the user runs /factory stop.
---

# factory-stop — stop the dashboard

> `factory/bin/factory` below is the engine's `bin/factory`. In a project made with
> `factory create project` there is no `factory/` folder next to this skill: use the full path of
> the engine clone's `bin/factory` instead. It works on the project whose directory you are in, or
> the one named with `--project <name>`.

Usage: `/factory stop` — stop the background dashboard server.

## What to do

1. Run `factory/bin/factory stop` and relay its output to the owner
   verbatim (it prints the stopped pid, or "dashboard not running").
2. If it printed an in-flight warning (jobs still running), tell the owner
   plainly: those jobs keep running — only the board was stopped. Offer
   `/factory-jobs` if they want to see where the runs stand.
3. If it failed because the port is up but no pid was found, say so and
   suggest checking `factory/dashboard/server-<PORT>.log`.

## Rules

- Read-only beyond the stop itself: never abort jobs, never touch
  worktrees, never transition Jira or GitLab state.
- Do not restart the dashboard afterwards — starting it is `/factory run`'s
  job (or `factory/bin/factory serve --background` by hand).
