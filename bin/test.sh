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
rc=0
if [[ "$what" == all || "$what" == bash ]]; then
  bash "$FACTORY_DIR/tests/run.sh" || rc=1
fi
if [[ "$what" == all || "$what" == py ]]; then
  (cd "$FACTORY_DIR" && "$PY" -m pytest --cov --cov-fail-under=90 "$@") || rc=1
fi
exit $rc
