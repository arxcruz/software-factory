# Approvals and policy

The factory does nothing outward on its own unless you tell it to. This page says what it asks, how to change
that, and what is always asked or never done.

## Never, whatever you set

- **It never merges** a pull or merge request.
- **It never pushes to an upstream default branch.**
- **Agents cannot push or post.** They read, or edit files in a job's worktree, and *propose*. The factory carries
  out a proposal according to the policy below.
- `factory decide` is yours: it refuses to run for an agent.

## The three answers

For each kind of action the project has a policy value:

| Value | What happens |
|---|---|
| `auto` | The factory does it. |
| `ask` | A **decision** is raised on the board (the card shows `N approvals?`). The job waits. Approve and it is done; decline and it is skipped. |
| `never` | It is not done and not asked. |

## The settings

In the hub, **settings → Approvals**, or `factory edit project <name> --set policy.<key>=<value>`. The defaults
of a new project:

| Key | What it covers | Default |
|---|---|---|
| `spec_review` | who approves a spec: you (`ask`), or a reviewer agent that reads it first (`auto`, see below) | `ask` |
| `spec_review_rounds` | with `spec_review: auto`, how many times the reviewer may look at a spec (1 to 5) before it asks you | `2` |
| `after_spec_approval` | start building as soon as you approve a spec | `auto` |
| `auto_fix` | let the builder edit and check code locally | `ask` |
| `fix_rounds` | with `auto_fix: auto`, how many fixes for failing CI are pushed by themselves per repository (1 to 10) before the next one waits for you | `3` |
| `review_parts` | how many parts the [AI review](agents.md#the-ai-review) may split a large change into (1 to 50); a change that needs more is not reviewed and the review cannot approve | `10` |
| `push` | push a branch to your fork | `ask` |
| `open_mr` | open the merge or pull request (it also pushes, so the stricter of this and `push` applies) | `ask` |
| `recheck_comment` | comment `recheck` on test-only merge requests (Zuul) | `auto` |
| `review_replies` | reply to review comments | `ask` |
| `tracker_comment` | comment on the task | `ask` |
| `push_comment` | comment on the task after each push | `never` |
| `tracker_label` | add labels to the task. Adding a stage label (`in-progress`, `in-review`, `done`) also removes the other stage labels with the project's prefix; the card names the removal, and a stage label approved after a later stage has finished is not applied (see [Stage labels](#stage-labels)) | `ask` |
| `tracker_refine_label` | label a task that needs refining | `ask` |
| `tracker_assign` | assign a task to you when it is not yours yet | `ask` |
| `tracker_transition` | move the task to In Progress | `ask` |
| `tracker_close` | close the task once every merge request is merged (GitHub, GitLab and Jira; local task files cannot be closed, so set `never` there) | `ask` |
| `tracker_story_points` | set story points on the task | `ask` |
| `sync_fork` | keep your forks up to date (`never` updates without pushing) | `auto` |

## Stage labels

A task has one stage label at a time. When the factory adds `<prefix>:in-progress`, `:in-review` or `:done`, it
also removes the other two if they are on the task, as part of the same action: one card
("add label: factory:in-review (and remove factory:in-progress, factory:done if present)"), one approval, the
same `tracker_label` policy. With `never` nothing is written; with `auto` both happen.

- Only the project's own prefixed stage labels are removed. `team:in-progress`, a bare `in-progress` (when a prefix
  is set), `bug`, and the factory's `:todo`, `:ci-failed` and `:needs-refinement` are kept. With an empty prefix the
  bare names are the stage labels.
- A stage label approved after a later stage is already done (for example `in-progress` approved after `done`) is
  not applied. The action ends `skipped` and the activity says why.
- If the labels cannot be read or one cannot be removed, the new label stays, the action is still `done`, the error
  is kept in its `unlabel_error` and the activity names the label. It is not retried. A label that is already gone
  is not an error.
- A card raised before this change only adds its label, as its text said. The local tracker has no label list, so
  nothing is removed there.

## Fix rounds

With `auto_fix: auto` and `push: auto`, a fix for failing CI that is pushed counts as one round for its
repository (a fix that failed to push does not). After `fix_rounds` rounds (3 unless you change it) and with CI
still failing, the factory still triages and proposes the next fix, but it waits for **you**: the card and the
activity say "N fix rounds and CI still fails". Fixes for review comments are not counted or limited.

The count goes back to 0 when CI passes, when you ask for a fix yourself (the RCA, the chat, an agent you run by
hand), and when you approve a fix card by hand (that push is not counted). It is kept in `fix_rounds.json` in
the job's folder.

## A reviewer that approves specs for you

By default you read every spec and approve it. With `spec_review: auto` (off until you switch it on), the
`spec-review` agent reads each new spec first: against the task, your answers and research notes, the project
rules and the cloned repositories (it can only read). It also gets what you or it asked to change in earlier versions
of the spec. It looks for what would make the result wrong: two jobs at once, a step that stops halfway, a retry, a
service that does not answer, older files, another way to the same action. Wording and style are no reason to send
a spec back. Rules of your own go in the project's `project.md`, which every agent reads. Then:

- **It approves**: the approval is recorded as *approved by spec-review*, with its one-line summary, on the card and
  in the job's decision history, and the build starts as it does after your own approval
  (`after_spec_approval` still applies).
- **It is not satisfied**: its findings go back to the spec agent as the requested changes (the decision is recorded
  as declined by `spec-review`, which is not counted as one of your corrections when the factory learns from
  declines). This happens up to `spec_review_rounds` times (2 unless you change it; 1 means it never sends a spec back: it approves, or asks you). If the spec is still not good, it stays waiting for **you**, with the
  reviewer's findings shown on the spec and on the approval card.
- **It cannot decide** (the agent failed, timed out or gave no verdict): nothing is approved; the spec waits for you
  with the reason.

It uses the job's agent profile like the other steps, so it costs a run, unless `profiles.spec_review` names a
profile for it (see [config.md](config.md#profiles)): that profile is used for the review only, and if it cannot
be used the reviewer does not decide and does not fall back to the job's profile. The activity, the approval
note and the findings say which profile and model reviewed. A stronger model is worth the cost here: in the
issue's figures a mid-size model named a known problem in 8 of 11 faulty specs and approved two with security
problems, a stronger one named one in all 6, at about 8 times the cost per review. Approving is a decision the factory
otherwise reserves for you: this is the one place an agent's verdict becomes the decision, and only because you
switched it on for the project.

## Fixes the AI review did not approve

A fix is reviewed before it is committed (see [agents.md](agents.md#the-ai-review)). When the review does not approve
after its rounds, or fails, or cannot finish, the fix is still committed (nothing is lost) but its push is proposed
**always asking you**, also with `push: auto`, with the findings or the reason on the card. The factory keeps one
**record per repository** for this: "this branch may hold a fix that was not approved". It holds no commit id (a rebase
by `factory sync` would make one stale), so:

- it is written, or added to, **before** the amend, and it keeps the findings of every such fix since it was cleared;
- while it exists, **every message-only fix** on that repository (a reworded commit message, which is not reviewed) also
  always asks you, with the kept findings on the card, whatever the commit is and also after a rebase;
- it is cleared only after a fix whose review **approved** has been amended, or after a push **you approved by hand**
  succeeded. A push that policy approved by itself never clears it; a failed or interrupted fix, a message-only fix, a
  reword and a rebase never clear it;
- it is per repository: a record on one repository does not make a message-only fix on another ask.

**An interrupted fix.** While a fix edits, a small *editing mark* says the factory is editing there. It is removed when
the fix ends, however it ends. If the process is killed, nothing was committed (the commit comes after the last review),
and the next fix of any kind that finds the mark resets the leftover (`git reset --hard`, `git clean`) and runs normally.
Without the mark, uncommitted changes are refused and left untouched: they may be yours. Retry runs the whole fix again.
A fix whose edit fails in any round (checks fail, nothing changed, a risky edit, a rebase conflict, any other error)
leaves the branch as it was before the fix, stops with the real error and the last findings, and does not touch the
record.

The mark and the record are each in a file of their own in the job's `fixes/` folder (`.editing.json`,
`.unapproved.json`), never in `runner.json`: `check()` loads `runner.json` once and writes that copy back, which would
lose a record or bring a cleared mark back. They are read fresh and written under the job's lock.

## The description of the merge request after a fix

The factory writes the description of a pull or merge request once, when it opens it. A later fix can make it wrong
(it says "No tests were changed" and the fix changed tests), so the fix agent says whether it is still true (see
[agents.md](agents.md#the-fix-agent-and-the-merge-requests-description)).

- When the description changes, the **push card** says "and update the description", and the report (the "read the diff"
  button) shows **Description: before / after** next to the diff. "Before" is what the factory last wrote to the forge.
  Approving the push approves exactly that text. With push policy `auto` the update goes out with the push, without a card.
- After the force-push succeeds, the factory reads the description on the forge once more. If it is still what the
  factory wrote, it is replaced by the approved text. If **you edited it** there (or the factory cannot tell, for
  example it has no record of what it wrote), it is **not overwritten**: the card says so before, and the activity says
  so after ("pushed; did not update the description of !12: edited on the forge"). The title is never changed.
- A failed update never makes the push fail. The push is `done`, the activity and the action (`description_error`)
  say why.
- **Not lost before it reaches the forge.** A new description that has not been written yet is kept (per repository,
  in `fixes/pending-description-<repo>.md`) and goes on every later push of that repository: after another fix that
  says "still true", after a fix with a message of your own, after a reword, and after a push whose update failed (the
  next push retries it). It is removed when it was written, when your edit refused it, or when someone else moved the
  pushed branch. No retry happens without a push.

## Asked even when the policy says `auto`

- **Taking a task someone else holds**: "*issue-7 is assigned to Ana, not to you. Take it? This assigns it to you
  directly.*" Decline and nothing changes. With `tracker_assign: never` nothing is asked and nothing is assigned:
  the job stops and says so.
- **A root-cause analysis** before it is posted on the task.
- **The "not enough information" comment** with a task's open questions, on a task that is not local.
- **A factory issue** an agent proposes to file.
- **An agent's comment** when that agent is set to need approval.

## Deciding

A decision is a card with **approve** and **decline**, in the job's window under *Decisions*. Approving makes the
factory carry the action out; when the job was waiting for it, the job goes on by itself. For example, approve the
assignment of a task and the job continues: you do not press **start** again. Declining skips the action.

The spec is a decision too: read it in the job's window and approve it (**Approve spec**), or ask for changes (**Request changes**). Declining a spec needs a text saying what
should change (also with `factory decide <id> declined "<text>"`); without one the decision is refused and stays
pending. Chat messages never reach the spec: use **View spec, Request changes**.

## A safe first setup

Leave everything on `ask` and the scheduler off: you approve every push and every comment, and nothing starts by
itself. Loosen one key at a time (for example `tracker_label` to `auto`) when its cards have become noise. Switch
on *Work on waiting tasks by itself* only when you trust the values you set, because it spends agent usage and
applies your `auto` values while you are away.
