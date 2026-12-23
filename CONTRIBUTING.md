# Contributing

Thanks for helping. This is an alpha project, so small, focused changes are the easiest to review.

## Set up

```
git clone <your fork> software-factory && cd software-factory
python3 -m venv .venv && .venv/bin/pip install -U pip && .venv/bin/pip install -e '.[dev]'
bin/factory --help
```

Python 3.9 or newer. The system Python of macOS is 3.9 with an old pip that cannot do
an editable install, hence the `pip install -U pip`.

## Run the tests

```
bin/factory test        # the bash suite, then pytest, with the coverage floor (90%)
bin/factory test py     # pytest only (a coverage report, no floor)
.venv/bin/pytest        # pytest only, no coverage
```

Both suites must pass. The coverage floor only means something with both: much of the runner and
the tracker is exercised by the bash suite, so `factory test` runs that suite's Python processes
under coverage and adds pytest's data to it (needs `coverage >= 7.10`, installed by `'.[dev]'`).
Pytest alone reaches about half of the floor. They use fake `glab`, `gh` and `curl` on `PATH`, so no network,
real agent or real `config.yaml` is needed or touched.

## Adding or changing a command

- A command is a module in `src/factory/commands/`, registered with `@command` (or
  `add_object` for `factory <verb> <object>`). Discovery is automatic.
- Every command needs `tests/py/test_cmd_<verb>.py` with usage, happy-path and error tests.
  `tests/py/test_meta.py` fails otherwise.
- Every command is listed in `docs/cli.md`. `tests/py/test_docs.py` checks it.
- Names are verbs. A verb that acts on several kinds of thing takes an object
  (`factory list jobs`).
- Error messages are printed as they are, with exit code 1 (runtime), 2 (usage) or 3 (not approved).

## Changing what a project's `config.yaml` can hold

The file is made in one place: `build_config(answers)` in `src/factory/core/project_config.py`
checks the answers and returns the config; `render` and `write` put it on disk. The terminal
interview (`factory.setup_wizard`) only collects answers, and anything else that sets a project
up (the board's form) must do the same, so the same answers always make the same file. A new
setting goes into `build_config`, its test in `tests/py/test_project_config.py`, and
`config.yaml.example`.

## Ground rules

- Keep behavior changes separate from refactors.
- The approval guard is a security control: `factory decide` must stay refused for agents
  (`FACTORY_AGENT=1`, plus the deny rule in `.claude/settings.json`). Changes there need tests
  for both layers. So is the key: every `POST` of a board and of the hub needs `X-Factory-Key`,
  checked once at the top of `do_POST`, and `factory key` is refused for agents too (with its own
  deny rule). Tests use `FACTORY_KEY_FILE` on a temp file (the `web_key` fixture), never the real key.
- Use made-up names in tests and examples (`example.com`, `alice`, `PROJ-1`). Never commit
  real hosts, tickets, tokens or logs.

## Reporting and fixing factory bugs

File bugs and improvements about the factory with `factory report "<title>" <spec-file>`
or `/factory-bug`; fix them with `/factory-bugfix <issue>`. Both use the engine-level
`factory_issues` setting (see INSTALL.md), not the project's `tracker:`. Fixes are made
in a clone of this repository, never in a project's checkout.

## Pull requests

Describe what changed and why, and say how you tested it. One topic per pull request.
