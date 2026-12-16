# Which tests cover which command

`tests/run.sh` (bash) is the safety net until each of its sections has a
pytest equivalent under `tests/py/`. A section is retired only when the
command it covers is ported and its pytest module passes. Line numbers
refer to `tests/run.sh` at the start of the port.

| Section of tests/run.sh (lines) | Command(s) | pytest module | Step |
|---|---|---|---|
| job.sh lifecycle (77) | create, advance, show | test_cmd_create / advance / show | 3 |
| repo --remove guards submitted MRs (113) | scope | test_cmd_scope | 3 |
| refine.sh flow (142) | ask, resume, answer | test_cmd_ask / resume / answer | 3 |
| bug.sh body resolution (186) | report | test_cmd_report | 4 |
| gate.sh yaml + attribution (216) | verify | test_cmd_verify | 4 |
| dashboard server API (254) | (dashboard, in process) | test_dashboard_api | 7 |
| submit.sh x3 (305, 366, 383) | submit | test_cmd_submit | 4 |
| recheck.sh (408) | recheck | test_cmd_recheck | 4 |
| check.sh non-voting validation (470) | refresh | test_cmd_refresh | 5 |
| config.yaml: setup, import, prefixes (538) | setup, get | test_cmd_setup, test_cmd_get | 6 |
| research skill + jira-refine routing (625), agent conduct rules (629) | (skills and prompts; stay as file checks) | test_skills_and_prompts | 7 |
| update.sh repo/worktree refresh (673) | sync, checkout, release | test_cmd_sync / checkout / release | 4 |
| agent to dashboard notes + auto-start (792) | note, announce | test_cmd_note / announce | 3 |
| /factory stop + browser auto-open (825) | serve, stop | test_cmd_serve / stop | 6 |
| approval/decision cards (860), decision history (906) | request, decide, list decisions | test_cmd_request / decide / list | 3 |
| pack and the incident ledger (937) | sync pack, init pack, curate | test_cmd_sync / init / curate | 6 |
| spec viewing + approval on the board (1416) | (dashboard, in process) | test_dashboard_api | 7 |
| Jira todo tickets on the board (1531) | list tasks | test_cmd_list | 5 |
| RCA flow (1672) | rca, download, clean | test_cmd_rca / download / clean | 1, 5 |
| headless runner: profiles + check triage (1905) | check | test_cmd_check | 1 |
| runner actions, fix and push, review replies, chat (1970 to 2298) | apply, check, chat | test_cmd_apply / check / chat | 1 |
| headless start, build, review, submit (2299 to 2563) | start | test_cmd_start | 1 |
| trackers, CI adapters, opencode adapter (2564 to 2741) | (library modules) | test_lib_* | 2 |
| retry, default profile, jira extras, research, project chat (2742) | retry, research, chat, create profile | test_cmd_* | 1 |
| the session wrapper (2921) | (skill and shim) | test_shims | 8 |

## How a section is retired

1. The pytest module exists and passes against the **legacy** script
   (`cli.legacy(...)`), so it pins the old behavior.
2. The command is ported and the same module passes against the Python
   implementation, with a parity test comparing both on the same fixture.
3. The bash section is deleted in the commit that removes its script.

## Status

Every command of steps 1 to 6 has a `tests/py/test_cmd_<verb>.py` with usage,
happy-path and error tests, and a parity test against the frozen script where
there was one. The bash sections above stay until step 8 as a second opinion:
they exercise the same behavior through the old script names, which now run
the Python commands.
