#!/usr/bin/env bash
# Read the project config. See src/factory/config.py for the subcommands.
#   cfg.sh get tracker.project | cfg.sh label done | cfg.sh branch ABC-1
set -euo pipefail
ENGINE="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
PY="$ENGINE/.venv/bin/python"
[[ -x "$PY" ]] || PY=python3
PYTHONPATH="$ENGINE/src${PYTHONPATH:+:$PYTHONPATH}" exec "$PY" -m factory.config "$@"
