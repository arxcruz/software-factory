# Troubleshooting

What you see, why, and what to do. The messages are quoted as the factory prints them.

## A task I expected is not on the board

A task waits for you only when it is **assigned to you** or carries the **`factory:todo` label** (your label
prefix instead of `factory`; `tracker.todo` in [config.md](config.md#tracker) changes the rule). An open task
nobody holds and without the label does not show. Assign it to yourself or label it, then press **refresh
status**. To see such tasks anyway, turn on the Backlog in the settings (Tasks tab):
[trackers.md](trackers.md#which-issues-show-in-the-backlog). Local tasks are Markdown files in the project's
`tasks/` folder; the first line is the title.

Also check that *Your username on the tracker* (`project.owner`) is your real login, and that `gh` (or `glab`) is
logged in to the right host.

## "no profile configured"

No agent is chosen for the project, so no task can start. Choose one in the project's settings (*Agent accounts*),
or `factory create profile <name>` then
`factory edit project <project> --set 'profiles={default: <name>, allowed: [<name>]}'`.

## "job created, but not started: …"

Dragging a Backlog task to To do, or pressing start, creates the job first and then starts it. The text after the
colon is why the start failed (most often the line above). The job stays in To do (a refused or waiting start
never records `started`); fix the cause and press **start**.

## A job asks "Take it? This assigns it to you directly."

The task is held by someone else. This question is asked even when your policy says `auto`. Approve to take it, or
decline to leave it where it is. See [approvals.md](approvals.md#asked-even-when-the-policy-says-auto).

## "the tracker_assign policy is never"

The task is not assigned to you and the project's `tracker_assign` is `never`, so the factory will not assign it.
Assign it yourself on the tracker, or set the policy to `ask`.

## A job is stuck and does nothing

- Look at the card for `N approvals?`: the job is waiting for you. Open its window and decide.
- A job in **To do** with questions needs your answers.
- A card in **In progress** with `spec approval?` waits for your decision on the spec. Dropping it on To do is
  refused until you approve or decline the spec.
- A job that was running when the board stopped does not resume by itself: press **start** or **check** again.
- The card's window shows the output and the last note; the reason is usually in the last lines.

## The project's board does not start ("busy" in the hub)

Its dashboard port is used by something else, often another project set to the same port. Give one of them another
`project.dashboard_port` in `config.yaml`, or stop the other program.

## Creating a project failed on a clone

A repository that cannot be cloned (wrong address, no access, does not exist) stops the whole creation with git's
message, and nothing is left behind. Check that you can `git clone` the address yourself, then try again.

## The page looks old or a button does nothing after an update

Restart the board (and the hub), then reload without the cache: Cmd or Ctrl + Shift + R.

## Installing or running the tests fails

The factory needs Python 3.9 or newer, `git` and `jq`. On a Mac the system Python is old: install a newer one and
make the project's environment with it (see [CONTRIBUTING.md](../CONTRIBUTING.md)). `factory setup` warns about
each missing tool.

## Still stuck

Ask the project chat (top bar) or a job's chat what happened. If it is a fault in the factory itself, report it:
`factory report`, or an issue on the factory's repository ([INSTALL.md](../INSTALL.md#bugs-in-the-factory-itself)).
