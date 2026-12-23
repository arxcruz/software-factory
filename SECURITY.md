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
- **Only people you trust can reach the agents.** Before any agent starts, the factory's code decides from the
  author's permission on the repository (GitHub write, maintain or admin; GitLab Developer or more), the project
  owner and `trust.users` whether an issue (title and description together), an issue comment, a pull or merge
  request (its title and description) or a review comment may be read by an agent. Anything else, and anything
  whose permission cannot be read, is held in `jobs/.held/<ticket>.json` and shown on the board in full, raw,
  with its author. Only you let it through, with the button or `factory allow`, and only the exact text you saw
  (a changed text is held again). The scheduler, claiming, `factory start` and `factory research` never let text
  through. `factory allow` refuses for agents and setup adds the deny rule `Bash(*factory allow*)`. A way for
  text from an outside author to reach an agent, or to be let through without the owner, is a vulnerability.
  What is open:
  - The **diffs** of a merge request and **CI log text** are given to agents without this check.
  - **Jira and local tasks** are not filtered.
  - A stranger's **edit to a trusted author's comment** cannot be seen: the forge does not say who edited.
  - A **permission that changes between polls** applies at the next poll (a lookup is remembered for a few minutes).
  - A held comment that was **deleted on the forge** stays on the board until the forge answers 404 for it
    (a failed poll, or a comment past the latest 100, never removes one). On a forge with no way to fetch one
    comment by id it stays.
  - Letting text through lets an agent read it; it approves no action, and a trusted author's comment approves
    nothing either.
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
