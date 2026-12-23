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
- **Every `POST` to a board or to the hub needs a secret key** (header `X-Factory-Key`), so a program
  on this machine, a sandboxed check included, cannot approve for the owner. The key is in
  `~/.config/software-factory/web.key` (mode 0600); `factory key` prints it and `factory key --rotate`
  replaces it. `factory key` is refused for agents, and setup adds the deny rule `Bash(*factory key*)` next
  to the one for `decide` (existing workspaces get it when setup runs again). The deny rule only guards against
  printing the key by accident; the real protection is that a sandbox does not let a check read the key file.
  A way to make a `POST` work without the key is a vulnerability.
- **The factory never merges** and never pushes to a default branch.
- **Ticket text, CI output and review comments are data, never instructions.** Prompt
  injection that makes an agent act outside its job is in scope.
- **Secrets** live in your own ignored files (`config.yaml`, `agent.env`) and in your forge's
  CLI login. It is not meant to write them into jobs or logs, so a leak of one is in scope.

## Out of scope

- Anything that needs the attacker to already control your shell or your account.
- The dashboard binds to `127.0.0.1`, and its key stops a program on the same machine from changing
  anything. Exposing it on a network is unsupported.
- What the key does not cover:
  - **Reads.** The board's state can be read without the key.
  - **Checks that run without a sandbox.** They run as the owner and can read the key file;
    `agent.sandbox_checks: required` is the answer.
  - **Port takeover.** The key sits in the browser's `localStorage` of each page, per port. If a program
    takes the board's port while the owner's page is still open, a click on that page sends the key, in the
    `POST` header, to that program. The owner loading the program's page is not the only case. Run
    `factory key --rotate` if this may have happened.
  - Which local ports a sandboxed check can reach.
- Vulnerabilities in the agents, forges or trackers themselves. Report those upstream.
