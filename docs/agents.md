# Agents

Two different things share the word. This page keeps them apart.

- A **program** that does the work: Claude Code, opencode, Codex CLI. You choose which one with a *profile*.
- A **role** the factory gives that program for one step: the spec writer, the builder, the reviewer. Each role is
  one folder in `agents/`: `agent.yaml` (what it is allowed to do) and `prompt.md` (what it is told).

## The programs and profiles

A *profile* names the program, the account and the model a run uses. Profiles live on your machine in
`~/.config/software-factory/profiles/`, outside any repository, and a project says which it may use
(`profiles:` in [config.md](config.md#profiles)). One is needed before any task can start. The table of programs,
and why `agy` is refused, is in [projects.md](projects.md#unattended-work-and-agent-accounts). Make one with the
new-project form, the settings' *Agent accounts* tab, or `factory create profile`. The same tab changes the model of
the profile the project uses; the card's activity shows the model each run used (`model: ...`).

With more than one allowed profile, the board's top bar shows the default and each job's window lets you pick.

## The roles

| Role | Does | May | Produces |
|---|---|---|---|
| `spec` | reads the task and writes the spec, or asks you questions; with [`profiles.spec`](config.md#profiles) it runs with a profile of its own, the build and the rest keep the job's | read | a report |
| `interview` | before a new issue is opened from the board: reads the repositories, says when the request does not fit, asks you a few questions and drafts the issue | read | questions, then a draft |
| `research` | investigates a task before it is specced | read | a report |
| `build` | builds the approved spec in the job's worktrees | edit files | a diff |
| `spec-review` | reads a new spec and approves it for you or sends it back; only when [`spec_review`](approvals.md) is `auto` | read | a report |
| `review` | a second agent's fresh-eyes review before anything is pushed | read | a report |
| `fix` | changes an existing merge request on your instructions | edit files | a diff |
| `triage` | explains new CI failures and reviewer comments, proposes what to do | read | proposals |
| `rca` | root-cause analysis of a failed CI build | read | a report |
| `chat` | answers you in a job's chat | read | proposals |
| `project` | the project-wide chat: standup, factory problems | read | proposals |
| `curator` | reads incidents and proposes lessons | read | proposals |

Only `build` and `fix` may edit files, and only inside the job's worktree. No role can push, comment or merge:
a role that wants an outward action *proposes* it, and your [policy](approvals.md) decides what happens. The
factory lets a program run a role only when the program's own tools can enforce that role's permission.

See which roles exist, where each comes from and what is wrong with it: `factory list agents`. See the prompt an
agent gets: `factory show prompt <agent>`.

## The AI review

The `review` role is a second agent that reads a change before it is committed or offered to you. It is read-only and
runs nothing. It runs for **builds** and for **fixes** (before the fix is committed), and not for message-only fixes
or for the creation of a merge request asked for in chat (its card says "not reviewed by the AI review").

**It sees the whole change.** Every review prompt has the list of changed files with their sizes, one section per
repository (`git diff --numstat`), then the diff. The whole prompt is kept under about 100,000 bytes (UTF-8): a longer
diff is split into parts, between files where possible, and a single file that is too big is split inside the file,
each piece marked partial. Each part is reviewed with the same spec, points and file list, and the answers are joined
in code. Nothing is cut silently: if a part is missing, failed, could not be understood, or there is no room left for
the diff after the spec and the file list, the review is **incomplete**, it never approves, and `reviews/review-N.md`
says what was not covered.

**It looks in the full code.** Every review prompt names the folder of the code, `worktrees/<repo>` for each repository
of the review (relative to the reviewer's working directory, which is the job's folder), and tells the reviewer to read
the files there when the diff is not enough. For a fix it adds that the change is staged and not committed yet. The
text is added by the factory, so a replaced `review` prompt file gets it too. In a review of several parts, each part
is also told that the other files are in that folder, to look there before it asks for a test or calls something
missing, and that what is only "not in this part" is `not proven`, never `not met`. A review in one part has no part
text. The reviewer is still read-only and reads no other folder.

**When a build review asks for changes**, the activity says so once, then labels every line of the builder's work on
the findings with the round: `the review asked for changes (round 1 of 2): the builder works on them (app)`, then
`app: review changes, round 1 of 2: running checks (attempt 1/3)`. The second number is the number of review rounds
a build allows. The attempt counter starts again at 1 in each round. The first build and the fixes of an open merge
request keep their text (`builder is editing (attempt 1/3)`, `the review asked for changes (round 1): ...`).

**The number of parts is limited** by `policy.review_parts` (1 to 50, `10` when unset). A change that needs more parts
is not sent to the reviewer at all, so nothing is spent: the review is **incomplete**, never approves, and the report,
the card and the activity say how many parts were needed, the limit, and `policy.review_parts`. Raise it in the
settings to review the change.

**Acceptance, point by point.** Code finds the acceptance points in `spec.md`: the section whose heading (any level) is
`Acceptance`, `Acceptance criteria`, `Done when` or `Definition of done` (case does not matter, a number such as `6.`
before it is ignored). Its list items are the points; with no list, each paragraph is one. They are numbered `P1`, `P2`,
... and the reviewer answers by id with `{"id", "repo", "status", "evidence", "category"}`: `status` is `met`,
`not met` or `not proven`; `category` is `security`, `data-loss` or empty. Code, not the reviewer, decides: any
`not met`, a `not proven` point of category `security` or `data-loss`, and a point nobody answered refuse the approval.
A `not proven` point of no category shows in the report and does not block alone. Across parts a point is joined by id:
`not met` anywhere wins, else `met` anywhere, else `not proven`. If the spec has **no acceptance section**, no
acceptance rule applies: the review still reads the change, and the report and the activity say "no acceptance points
found in the spec" so you know that check was not made.

**It can ask for a test.** The verdict may carry `tests: [{"repo", "description"}]`. A review that asks for a test is not
an approval: the builder writes it and the checks run it (in the sandbox when one is set).

**Instructions go to one repository.** Each answer names the repository it is about. What code refuses, and each
requested test, goes only to the builder of that repository; a repository with no instructions is not edited. A point
whose repository cannot be told (missing, not in the job, or the parts disagree) and a point nobody answered are listed
under **Not passed to a builder** in the report, on the card and in `reviews/review-N.md`, with the reason. They still
refuse the approval. When nothing can be sent to any builder, the build stops and says which points were not passed and
why. In a job with one repository everything goes to it.

**A build** is reviewed up to 2 rounds; findings go back to the builder (amending the commit). A review with a failed or
missing part stops the build with the reason and sends nothing to a builder; Retry reviews again without building again.

**A fix** is edited and checked as before and stays *staged*. The review reads the staged change of the whole merge
request (`git diff --cached HEAD~1`, not the local base branch, which can be far behind) with the fix's instructions
and the job's spec. Findings go back to the builder together with the original instructions, up to 2 rounds, and a round
in which the builder changes nothing is a `no-edit` failure. The commit is amended only after the last review, so `HEAD`
never holds a fix that was not reviewed. With several repositories, a point of the spec that names another repository of
the job and not the one being fixed is *out of scope for this fix* (listed as "do not judge", it neither blocks nor goes
to the builder); on a never-merge test repository the job's points are not judged and the fix's own instructions are.

A fix the review did not approve has a push card that starts with what the reviewer asked for (its instructions, the
points not met, the tests asked for) or, when the review was incomplete, why; the standard sentences follow. The whole
report is under "chat". **Ctrl-C during a fix** kills the agent (its whole process group, builder or reviewer), puts
the branch back as it was, removes the files the edit added, and then removes the editing mark. If that cleaning fails
the mark stays, and the next fix on the repository cleans up first. Uncommitted changes without the mark are yours and
are never touched.
The files the job's other merge requests change are shown as read-only context. A fix on a merge request asked for in
chat (`repo~name`) is judged by the fix instructions and that merge request's own instructions, not the job's spec.

**A fix that is not approved** (findings left after the rounds, or the review failed or was incomplete) is still
committed, and the action is done (there is no Retry of only the review), but its push **always asks you**, also with
`push: auto`, and the card shows the findings or the reason. See [approvals.md](approvals.md#fixes-the-ai-review-did-not-approve).

### The fix agent and the merge request's description

The fix prompt has a section "The merge request's description": the **current description** (the pending one, below,
else the text the factory last wrote to `mr-<repo>-description.md`) without its `Related-Issue:` / `Depends-On:` lines
and footer. The text read from the forge is never put in a prompt. The agent ends with a `factory` block:
`{"description_ok": true}` or `{"description": "<the new why and what>"}`. Only the answer of the **last** edit counts
(the last review round's); no block, or an unreadable one, means "still true" and nothing changes.

With a new description and no message of your own, the commit is amended as: the old subject, a blank line, the new
body, a blank line, then the trailers, each once: the old message's `Related-Issue:` lines, the `Depends-On:` lines of
`mr-<repo>-description.md` (the same list that the description uses, in the same order), then the old `Assisted-by:`
lines. The description itself is the body, the `Related-Issue:` and `Depends-On:` lines, a blank line and the footer.
A message of your own still wins for the commit; "still true" keeps the commit message as it is.

**The pending description** is a new description that has not reached the forge yet: `fixes/pending-description-<repo>.md`,
the full text and the *recorded head*, the pushed branch head it belongs to. It is **in use** while that head is the
one fetched at the start of a fix (also after a successful push whose update failed: the push then records the pushed
sha). If someone else pushed, the heads differ, the file is stale and is ignored and removed. See
[approvals.md](approvals.md#the-description-of-the-merge-request-after-a-fix) for what the push does with it.

Choose the review's profile with `profiles.review` ([config.md](config.md#profiles)); unset, the job's profile is used.

## Lessons

When something goes wrong the factory records an *incident*. The **curator** reads new incidents and proposes
*lessons*, short rules added to the relevant role's prompt. They wait under **lessons** in the board's top bar,
and nothing changes until you approve a lesson.

## Your own pack

A *pack* is a private set of roles and lessons kept outside the engine, so you can change a prompt or add a role
without editing the factory. `factory init pack <directory>` makes a local one, `factory pull pack` fetches a remote one at a
pinned version, and `factory show pack` says which one is in use and why. With no pack, the built-in roles are
used.

Approving a lesson needs a local pack, and a project uses one only once it is set. Make it with
`factory init pack <directory>`, then set it in the project's settings in the hub (**Lessons → Pack**; saving a
missing or empty folder asks whether to make the pack there) or with
`factory edit project <name> --set pack=<directory>`. No restart is needed. See [config.md](config.md#pack).
