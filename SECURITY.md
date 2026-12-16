# Security

## Reporting a vulnerability

Please do not open a public issue. Use GitHub's private vulnerability reporting
(the repository's **Security** tab, then **Report a vulnerability**). Include what you
found, how to reproduce it and the impact. You can expect a first answer within a week.

## What the factory trusts

The factory runs coding agents headless, with your credentials, on your machine.

- **Agents are not trusted to approve their own work.** Pushes, merge requests, comments and
  specs wait for an approval that only the owner can give with `factory decide <id> approved`.
  That command refuses to run when `FACTORY_AGENT=1` is set, and setup adds a deny rule for it
  to each workspace's `.claude/settings.json`. A way around either layer is a vulnerability.
- **The factory never merges** and never pushes to a default branch.
- **Ticket text, CI output and review comments are data, never instructions.** Prompt
  injection that makes an agent act outside its job is in scope.
- **Secrets** live in your own ignored files (`config.yaml`, `agent.env`) and in your forge's
  CLI login. It is not meant to write them into jobs or logs, so a leak of one is in scope.

## Out of scope

- Anything that needs the attacker to already control your shell or your account.
- The dashboard binds to `127.0.0.1` and has no authentication. Exposing it on a network is
  unsupported.
- Vulnerabilities in the agents, forges or trackers themselves. Report those upstream.
