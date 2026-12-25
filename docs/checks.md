# Writing checks

A repository's **checks** are the commands that must pass before the factory pushes anything. This page
says how to write them. Where they run and what a failure does is in [config.md](config.md).

## What a check is

A check is a shell command, run as `bash -c <command>` in the job's **worktree** of the repository (a fresh
checkout of the job's branch), after the builder has finished and before anything is pushed. Exit code
`0` means it passed; anything else blocks the push. The one exception is a failure that is also there
without the job's change (`PRE-EXISTING FAILURE`); see [config.md](config.md).

Without a sandbox, checks run on this machine as you. With one, each check goes behind the launcher
(`agent.checks_launcher`); see [sandbox.md](sandbox.md).

## Commas

The new project form and the Settings *Repositories* tab take the checks as one line of text, and split it
**at every comma**. `make lint, make test` is two checks.

A command that contains a comma must be written in `config.yaml` as a list item of its own:

```yaml
repos:
  - name: app
    checks:
      - "make lint"
      - "pytest -k 'a or b' --maxfail=1 -o addopts='-p no:cacheprovider,-q'"
```

Settings shows the checks of a repository joined by `, `. When you change **anything in the Repositories
tab** (edit, add or remove a row), the whole list of repositories is sent back as text and split again,
so a check with a comma that you wrote by hand is cut, **in every repository of the project**. Saving the
other tabs leaves the checks alone. Edit such checks in `config.yaml` and do not touch the Repositories
tab afterwards, or check the file after saving.

## Files git ignores are not in the worktree

The worktree is fresh, so anything git ignores (`.venv`, `node_modules`, `.env`) is missing. A check must
link or install what it needs first.

### Python: link the virtualenv

```yaml
repos:
  - name: app
    checks:
      - "ln -sfn /path/to/app/.venv .venv && .venv/bin/python -m pytest"
```

This is the pattern of the factory's own checks, which were tried: `ln -sfn /path/to/.venv .venv && bash bin/test.sh fast`
(see [sandbox.md](sandbox.md#a-python-project-the-factory-on-itself)). The `.venv/bin/python -m pytest` form
above is *not tried*. Under a sandbox, the linked path also needs a read-only flag, for example
`agent.checks_launcher: bin/sandbox-arapuca -v /path/to/app/.venv:ro`, which in `config.yaml` is:

```yaml
agent:
  checks_launcher: bin/sandbox-arapuca -v /path/to/app/.venv:ro
```

### Warning: a link can end up in the merge request

Anything a check creates stays in the worktree, and the factory commits **everything in the worktree that
git does not ignore**. A link to your own path that is not ignored is committed and pushed in the merge
request.

Git matches a pattern with a trailing slash (`.venv/`, `node_modules/`) only against a real folder, **not
against a link** with that name. So the name you link must be ignored by a line **without a trailing
slash**: `.venv`, not `.venv/`.

Check it in a fresh scratch clone of your repository, where the linked name does not exist yet. Do not do it
in your own clone: if the name already exists there as a real folder, `ln -sfn` puts the link *inside* that
folder, and `git check-ignore` then gives a false pass.

```bash
git clone <url> /tmp/scratch && cd /tmp/scratch
ln -sfn /tmp .venv && git check-ignore -v .venv
```

This check is *not tried* here. It must print the rule that matches. If it prints nothing, the link would be committed: fix the ignore
line first. Do not link `node_modules`; install it (below).

## Node: install, do not link

```yaml
repos:
  - name: web
    checks:
      - "npm ci && npm test"
```

*Not tried.* It downloads the packages on every run, which is slower but leaves nothing to commit as long
as `node_modules` is ignored. Under a sandbox it also needs network access.

## Which examples were tried

- `ln -sfn /path/to/.venv .venv && bash bin/test.sh fast`: tried, in [sandbox.md](sandbox.md).
- Every other command on this page: *not tried*. Adapt it and run it once by hand in a throwaway worktree.
