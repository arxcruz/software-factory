#!/usr/bin/env bash
# The old headless-runner entry point: the runner's own command line, without the factory CLI in front.
PY="${FACTORY_ROOT:?}/.venv/bin/python"; [[ -x "$PY" ]] || PY=python3
PYTHONPATH="$FACTORY_ROOT/src${PYTHONPATH:+:$PYTHONPATH}" exec "$PY" -m factory.runner "$@"
