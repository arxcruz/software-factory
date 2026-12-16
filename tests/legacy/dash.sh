#!/usr/bin/env bash
# Board notes and approval requests. File-based: the dashboard
# server always renders fresh from disk, so notes/messages are just
# JSONL appends it picks up on the next poll (15s).
#
# Usage:
#   dash.sh note <TICKET> <text>     # per-job activity feed on the card
#   dash.sh message [--job TICKET] <text>
#                                    # global message feed above the board
#   dash.sh request <TICKET> <action> <description>
#                                    # raise a pending decision for the
#                                    # owner (agent only)
#   dash.sh decide <ID> <approved|declined> [note]
#                                    # owner's page action ONLY — the
#                                    # agent never runs this; the optional
#                                    # note carries feedback
#   dash.sh decisions [--pending]    # print decisions (reconnect view)
set -euo pipefail

FACTORY_DIR="${FACTORY_ROOT:?set FACTORY_ROOT to the repo root}"
JOBS_DIR="${JOBS_DIR:-$FACTORY_DIR/jobs}"
DECISIONS="$JOBS_DIR/.decisions.json"

usage() { grep '^#' "$0" | sed 's/^# \{0,1\}//' | tail -n +2; exit 1; }

now() { date -u +%Y-%m-%dT%H:%M:%SZ; }

append() { # append <file> <json-record>
  mkdir -p "$(dirname "$1")"
  printf '%s\n' "$2" >> "$1"
}

with_lock() { # with_lock <cmd...> — serialize id assignment + write
  local lock="$JOBS_DIR/.decisions-lock"
  local i rc
  for i in $(seq 1 50); do
    if mkdir "$lock" 2>/dev/null; then
      rc=0
      "$@" || rc=$?
      rm -rf "$lock"
      return $rc
    fi
    sleep 0.1
  done
  echo "decisions lock busy" >&2
  return 1
}

cmd="${1:-}"; shift || true
case "$cmd" in
  note)
    ticket="${1:?ticket required}"; text="${2:?text required}"
    [[ "$ticket" != -* && "$text" != "" ]] || usage
    # A note for a ticket with no state.json would never render on the
    # board (load_jobs skips it) — refuse instead of silently vanishing.
    [[ -f "$JOBS_DIR/$ticket/state.json" ]] \
      || { echo "no such job: $ticket" >&2; exit 1; }
    append "$JOBS_DIR/$ticket/events.jsonl" \
      "$(jq -nc --arg ts "$(now)" --arg t "$text" '{ts: $ts, text: $t}')"
    echo "noted on $ticket"
    ;;
  message)
    job=""
    if [[ "${1:-}" == "--job" ]]; then job="${2:?--job needs a ticket}"; shift 2; fi
    text="${1:?text required}"
    append "$JOBS_DIR/.messages.jsonl" \
      "$(jq -nc --arg ts "$(now)" --arg j "$job" --arg t "$text" \
        '{ts: $ts, job: $j, text: $t}')"
    echo "message posted"
    ;;
  request)
    ticket="${1:?ticket required}"; action="${2:?action required}"; desc="${3:?description required}"
    [[ -f "$JOBS_DIR/$ticket/state.json" ]] \
      || { echo "no such job: $ticket" >&2; exit 1; }
    do_request() {
      local id ts rec
      id="$(jq -Rs 'split("\n")[:-1]
                    | map(try (fromjson | .id) catch null)
                    | map(select(. != null)) | last // 0' "$DECISIONS" 2>/dev/null \
            || echo 0)"
      [[ "$id" =~ ^[0-9]+$ ]] || id=0
      id=$(( id + 1 )); ts="$(now)"
      rec="$(jq -nc --argjson i "$id" --arg k "$ticket" --arg a "$action" \
               --arg d "$desc" --arg ts "$ts" \
               '{id: $i, ticket: $k, action: $a, description: $d,
                 status: "pending", raised_at: $ts, decided_at: null}')"
      if [[ -s "$DECISIONS" ]]; then
        printf '%s\n' "$rec" >> "$DECISIONS"
      else
        mkdir -p "$JOBS_DIR"; printf '%s\n' "$rec" > "$DECISIONS"
      fi
      echo "$id"
    }
    with_lock do_request
    ;;
  decide)
    id="${1:?id required}"; verdict="${2:?approved|declined required}"
    note="${3:-}"
    [[ "$id" =~ ^[0-9]+$ ]] || { echo "id must be a number" >&2; exit 1; }
    [[ "$verdict" == "approved" || "$verdict" == "declined" ]] \
      || { echo "verdict must be approved or declined" >&2; exit 1; }
    do_decide() {
      local ts rec
      ts="$(now)"
      # NOTE: set -e is suppressed inside this function (called via `||`
      # in with_lock), so every failure is handled explicitly.
      # The optional note carries request-changes feedback.
      if [[ -n "$note" ]]; then
        jq -s --argjson i "$id" --arg v "$verdict" --arg ts "$ts" --arg n "$note" '
          (map(select(.id == $i))) as $m
          | if ($m | length) == 0 then error("no such decision: \($i)")
            elif $m[0].status != "pending" then error("decision \($i) is not pending")
            else map(if .id == $i
                     then .status = $v | .decided_at = $ts | .note = $n
                     else . end) end
        ' "$DECISIONS" | jq -c '.[]' > "$DECISIONS.tmp" \
          || { rm -f "$DECISIONS.tmp"; return 1; }
      else
        jq -s --argjson i "$id" --arg v "$verdict" --arg ts "$ts" '
          (map(select(.id == $i))) as $m
          | if ($m | length) == 0 then error("no such decision: \($i)")
            elif $m[0].status != "pending" then error("decision \($i) is not pending")
            else map(if .id == $i
                     then .status = $v | .decided_at = $ts
                     else . end) end
        ' "$DECISIONS" | jq -c '.[]' > "$DECISIONS.tmp" \
          || { rm -f "$DECISIONS.tmp"; return 1; }
      fi
      mv "$DECISIONS.tmp" "$DECISIONS"
    }
    with_lock do_decide
    if [[ "$verdict" == "declined" ]]; then  # a lesson for later; never blocks the decision
      JOBS_DIR="$JOBS_DIR" FACTORY_DIR="$FACTORY_DIR" \
        python3 "$FACTORY_DIR/bin/lib/incidents.py" from-decision "$id" >/dev/null 2>&1 || true
    fi
    ;;
  decisions)
    if [[ ! -s "$DECISIONS" ]]; then echo "[]"; exit 0; fi
    if [[ "${1:-}" == "--pending" ]]; then
      jq -s -c '[.[] | select(.status == "pending")]' "$DECISIONS"
    else
      jq -s -c . "$DECISIONS"
    fi
    ;;
  *)
    usage
    ;;
esac
