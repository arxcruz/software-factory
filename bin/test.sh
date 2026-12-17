#!/usr/bin/env bash
# Run the factory test suites. No network; CLI tools are stubbed.
#   bin/test.sh          # the bash suite, then pytest
#   bin/test.sh bash     # only the bash suite
#   bin/test.sh py [args]  # only pytest (extra args go to pytest)
set -euo pipefail
FACTORY_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
PY="$FACTORY_DIR/.venv/bin/python"
[[ -x "$PY" ]] || PY=python3
what="${1:-all}"; [[ $# -gt 0 ]] && shift
# Most of the runner, the tracker and the lessons are exercised by the bash suite, so the
# coverage floor (90%) only means something when both suites are measured together: the
# bash suite runs its Python processes under coverage (COVERAGE_PROCESS_START) and pytest
# then adds its own data and checks the total. `py` alone cannot reach the floor.
rc=0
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
  (cd "$FACTORY_DIR" && "$PY" -m pytest ${measure[@]+"${measure[@]}"} ${append[@]+"${append[@]}"} --cov-fail-under="$floor" "$@") || rc=1
fi
exit $rc
