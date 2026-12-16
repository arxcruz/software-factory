#!/usr/bin/env bash
# Serve the kanban dashboard at http://127.0.0.1:8765/ with live state
# and write-back (drag-and-drop phase moves, refinement answers).
#
# Usage:
#   serve.sh              # run in the foreground (opens the browser)
#   serve.sh ensure       # start in the background if not already up
#                         # (idempotent). On a fresh
#                         # start the browser is opened automatically
#                         # unless FACTORY_DASH_NO_OPEN=1.
#   serve.sh stop         # stop the background dashboard.
#                         # Warns about in-flight jobs but never touches
#                         # them — jobs keep running without the board.
set -euo pipefail
FACTORY_ROOT="${FACTORY_ROOT:?set FACTORY_ROOT to the repo root}"
FACTORY_DIR="${FACTORY_DIR:-$FACTORY_ROOT}"
PORT="${FACTORY_PORT:-$("$FACTORY_ROOT/bin/cfg.sh" get project.dashboard_port 8765)}"
export FACTORY_PORT="$PORT"
JOBS_DIR="${JOBS_DIR:-$FACTORY_DIR/jobs}"
# Per-port, so `ensure` on a scratch port never clobbers another instance's
# log or pid file.
LOG="$FACTORY_DIR/dashboard/server-$PORT.log"
PIDFILE="$FACTORY_DIR/dashboard/server-$PORT.pid"

port_up() {
  python3 - "$PORT" <<'PY'
import socket, sys
s = socket.socket()
s.settimeout(1)
try:
    s.connect(("127.0.0.1", int(sys.argv[1])))
except OSError:
    sys.exit(1)
finally:
    s.close()
PY
}

open_browser() { # open the dashboard URL, cross-platform.
  # FACTORY_DASH_OPEN_CMD overrides the opener (tests use it to observe
  # the open without launching a real browser); it is eval'd with the
  # dashboard URL in $url.
  local url="http://127.0.0.1:$PORT/"
  if [[ -n "${FACTORY_DASH_OPEN_CMD:-}" ]]; then
    eval "${FACTORY_DASH_OPEN_CMD} \"\$url\""
  else
    python3 - "$url" <<'PY'
import sys, webbrowser
webbrowser.open(sys.argv[1])
PY
  fi
}

if [[ "${1:-}" == "ensure" ]]; then
  if port_up; then
    echo "dashboard already running at http://127.0.0.1:$PORT/"
    exit 0
  fi
  : > "$LOG"
  nohup python3 "$FACTORY_ROOT/dashboard/server.py" --no-open \
    >> "$LOG" 2>&1 &
  echo $! > "$PIDFILE"
  for _ in $(seq 1 20); do
    port_up && {
      echo "dashboard started at http://127.0.0.1:$PORT/ (pid $(cat "$PIDFILE"), log $LOG)"
      if [[ "${FACTORY_DASH_NO_OPEN:-}" != "1" ]]; then
        open_browser || echo "(could not open the browser — $PORT is up though)" >&2
      fi
      exit 0
    }
    sleep 0.5
  done
  echo "dashboard failed to start — see $LOG" >&2
  exit 1
fi

if [[ "${1:-}" == "stop" ]]; then
  if ! port_up; then
    rm -f "$PIDFILE"
    echo "dashboard not running"
    exit 0
  fi
  # Informational only (owner decision): warn about in-flight
  # jobs, then stop the board anyway. Jobs themselves are untouched.
  inflight="$(jq -r 'select(.phase != "done" and .phase != "merged" and .ticket != null) | .ticket' \
    "$JOBS_DIR"/*/state.json 2>/dev/null | sort -u || true)"
  if [[ -n "$inflight" ]]; then
    echo "warning: jobs still in flight (they keep running without the board):" >&2
    while IFS= read -r tk; do
      [[ -n "$tk" ]] && echo "  - $tk" >&2
    done <<< "$inflight"
  fi
  pid=""
  if [[ -f "$PIDFILE" ]]; then
    cand="$(cat "$PIDFILE")"
    # Guard against a recycled pid: only trust the pidfile when the
    # process behind it is actually our dashboard server.
    if [[ -n "$cand" ]] && kill -0 "$cand" 2>/dev/null \
      && ps -p "$cand" -o command= 2>/dev/null | grep -q "server\.py"; then
      pid="$cand"
    fi
  fi
  if [[ -z "$pid" ]] && command -v lsof >/dev/null 2>&1; then
    pid="$(lsof -ti "tcp:$PORT" -sTCP:LISTEN 2>/dev/null | grep -v '^$' || true)"
  fi
  if [[ -z "$pid" ]]; then
    echo "dashboard port $PORT is up but no pid found — not stopping" >&2
    exit 1
  fi
  # lsof may name several listeners; signal them all.
  echo "$pid" | while IFS= read -r p; do kill "$p" 2>/dev/null || true; done
  pid="$(echo "$pid" | head -1)"
  for _ in $(seq 1 20); do
    port_up || { rm -f "$PIDFILE"; echo "dashboard stopped (pid $pid)"; exit 0; }
    sleep 0.5
  done
  kill -9 "$pid" 2>/dev/null || true
  rm -f "$PIDFILE"
  echo "dashboard stopped (pid $pid, forced)"
  exit 0
fi

exec python3 "$FACTORY_ROOT/dashboard/server.py" "$@"
