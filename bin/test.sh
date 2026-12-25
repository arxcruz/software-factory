#!/usr/bin/env bash
# Run the factory test suites. No network; CLI tools are stubbed.
#   bin/test.sh          # the bash suite, then pytest
#   bin/test.sh bash     # only the bash suite
#   bin/test.sh py [args]  # only pytest (extra args go to pytest)
#   bin/test.sh fast     # every test of both suites, at the same time, without the coverage report
set -euo pipefail
FACTORY_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
PY="$FACTORY_DIR/.venv/bin/python"
[[ -x "$PY" ]] || PY=python3
what="${1:-all}"; [[ $# -gt 0 ]] && shift
case "$what" in all|bash|py|fast) ;;
  *) echo "test.sh: unknown suite '$what' (all, bash, py or fast)" >&2; exit 2 ;;   # never a pass that tested nothing
esac
# Most of the runner, the tracker and the lessons are exercised by the bash suite, so the
# coverage floor (90%) only means something when both suites are measured together: the
# bash suite runs its Python processes under coverage (COVERAGE_PROCESS_START) and pytest
# then adds its own data and checks the total. `py` alone cannot reach the floor.
rc=0
# pytest on several processes when pytest-xdist is installed. Eight is enough: the longest single test sets the
# time from there on. Not for a run with arguments of its own (one test does not need workers, and pdb cannot
# use them).
workers=()
if [[ $# -eq 0 ]]; then
  if "$PY" -c "import xdist" 2>/dev/null; then
    n="$("$PY" -c "import os; print(min(8, os.cpu_count() or 1))")"
    workers=(-n "$n")
  else echo "pytest-xdist is not installed (pip install -e '.[dev]'): pytest runs one test at a time" >&2; fi
fi

# Both suites at once. The bash suite prints as it goes; pytest's output is kept and printed after it, so the
# lines of a failure stay together. The bash suite itself stays in one piece: its sections share a folder and
# fixed ports.
if [[ "$what" == fast ]]; then
  out="$(mktemp)"
  (cd "$FACTORY_DIR" && exec "$PY" -m pytest ${workers[@]+"${workers[@]}"} "$@") > "$out" 2>&1 &
  pid=$!
  trap 'kill "$pid" 2>/dev/null || true; rm -f "$out"' EXIT
  trap 'exit 130' INT TERM
  bash "$FACTORY_DIR/tests/run.sh" || rc=1
  wait "$pid" || rc=1
  printf '%s\n' "$(< "$out")"   # not cat: in a macOS sandbox it may not copy to a file it did not open
  exit $rc
fi
floor=0
append=()   # pytest adds to the bash suite's data only after it, and never to old data
measure=()
if "$PY" -c "import coverage" 2>/dev/null; then measure=(--cov)   # (bash 3.2 and set -u: empty arrays are expanded with ${a[@]+...})
else echo "coverage is not installed (pip install -e '.[dev]'): no coverage report" >&2; fi
if [[ "$what" == all || "$what" == bash ]]; then
  if [[ ${#measure[@]} -gt 0 && "$what" == all ]]; then
    (cd "$FACTORY_DIR" && "$PY" -m coverage erase)
    COVERAGE_PROCESS_START="$FACTORY_DIR/pyproject.toml" bash "$FACTORY_DIR/tests/run.sh" || rc=1
    floor=90; append=(--cov-append)
  else
    bash "$FACTORY_DIR/tests/run.sh" || rc=1
  fi
fi
if [[ "$what" == all || "$what" == py ]]; then
  (cd "$FACTORY_DIR" && "$PY" -m pytest ${measure[@]+"${measure[@]}"} ${append[@]+"${append[@]}"} --cov-fail-under="$floor" ${workers[@]+"${workers[@]}"} "$@") || rc=1
fi
exit $rc
