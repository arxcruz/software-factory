#!/usr/bin/env bash
# Job state helper — single source of truth for state.json transitions.
# The agent must use this instead of editing state.json by hand.
#
# Usage:
#   job.sh init <TICKET>                  # create jobs/<TICKET>/ + initial state
#   job.sh phase <TICKET> <phase> [note]  # transition phase (appends history)
#   job.sh repo <TICKET> <repo> <branch>  # mark a repo in scope
#   job.sh repo --remove <TICKET> <repo>  # remove a repo from scope
#       (refuses while an MR is tracked: status submitted /
#        never-merge-submitted; override with --force)
#   job.sh show <TICKET>                  # print current state
set -euo pipefail

FACTORY_DIR="${FACTORY_ROOT:?set FACTORY_ROOT to the repo root}"
JOBS_DIR="${JOBS_DIR:-$FACTORY_DIR/jobs}"

usage() { grep '^#' "$0" | sed 's/^# \{0,1\}//' | tail -n +2; exit 1; }

state_file() { echo "$JOBS_DIR/$1/state.json"; }

now() { date -u +%Y-%m-%dT%H:%M:%SZ; }

cmd="${1:-}"; shift || true
case "$cmd" in
  init)
    ticket="${1:?ticket required}"; phase="${2:-fetch}"
    dir="$JOBS_DIR/$ticket"; mkdir -p "$dir"
    sf="$dir/state.json"
    [[ -f "$sf" ]] && { echo "job $ticket already exists" >&2; exit 1; }
    ts="$(now)"
    jq -n --arg t "$ticket" --arg p "$phase" --arg ts "$ts" '{
      ticket: $t, phase: $p, created: $ts, updated: $ts,
      jira: {labels_applied: [], comment_ids: []},
      repos: [],
      history: [{ts: $ts, from: "", to: $p, note: "job created"}]
    }' > "$sf"
    echo "$sf"
    ;;
  phase)
    ticket="${1:?ticket required}"; to="${2:?phase required}"; note="${3:-}"
    sf="$(state_file "$ticket")"
    [[ -f "$sf" ]] || { echo "no such job: $ticket" >&2; exit 1; }
    ts="$(now)"
    tmp="$(mktemp)"
    jq --arg to "$to" --arg note "$note" --arg ts "$ts" '
      .phase as $from
      | .phase = $to | .updated = $ts
      | .history += [{ts: $ts, from: $from, to: $to, note: $note}]
    ' "$sf" > "$tmp" && mv "$tmp" "$sf"
    ;;
  repo)
    if [[ "${1:-}" == "--remove" ]]; then
      shift
      force=""
      if [[ "${1:-}" == "--force" ]]; then force="1"; shift; fi
      ticket="${1:?ticket required}"; repo="${2:?repo required}"
      sf="$(state_file "$ticket")"
      [[ -f "$sf" ]] || { echo "no such job: $ticket" >&2; exit 1; }
      # Guard: never silently untrack a repo with an open MR.
      if [[ -z "$force" ]]; then
        status="$(jq -r --arg n "$repo" \
          '(.repos // [])[] | select(.name == $n) | .status' "$sf")"
        if [[ "$status" == "submitted" || "$status" == "never-merge-submitted" ]]; then
          mr_url="$(jq -r --arg n "$repo" \
            '(.repos // [])[] | select(.name == $n) | .mr.url // empty' "$sf")"
          echo "refusing to remove $repo from $ticket: status is '$status'" \
            "and its MR would be untracked" >&2
          if [[ -n "$mr_url" ]]; then echo "  tracked MR: $mr_url" >&2; fi
          echo "  re-add it with 'job.sh repo' or override with --force" >&2
          exit 1
        fi
      fi
      ts="$(now)"
      tmp="$(mktemp)"
      jq --arg name "$repo" --arg ts "$ts" '
        .updated = $ts
        | .repos = ((.repos // []) | map(select(.name != $name)))
      ' "$sf" > "$tmp" && mv "$tmp" "$sf"
      exit 0
    fi
    ticket="${1:?ticket required}"; repo="${2:?repo required}"; branch="${3:-$("$FACTORY_DIR/bin/cfg.sh" branch "$ticket")}"
    sf="$(state_file "$ticket")"
    ts="$(now)"
    tmp="$(mktemp)"
    jq --arg name "$repo" --arg branch "$branch" --arg ts "$ts" '
      .updated = $ts
      | .repos = ((.repos // [])
          | map(select(.name != $name))
          + [{name: $name, branch: $branch, status: "scoped"}])
    ' "$sf" > "$tmp" && mv "$tmp" "$sf"
    ;;
  show)
    ticket="${1:?ticket required}"
    cat "$(state_file "$ticket")"
    ;;
  *)
    usage
    ;;
esac
