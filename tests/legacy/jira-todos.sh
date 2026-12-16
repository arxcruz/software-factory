#!/usr/bin/env bash
# Jira todo tickets for the board. Read-only REST search.
#
# Prints one JSON array on stdout:
#   [{ticket, summary, project, status, matched: "assigned"|"labeled"}, ...]
#
# Queries (maxResults=50 each, basic auth):
#   assigned : assignee = currentUser() AND statusCategory = "To Do"
#   labeled  : labels = "<label prefix>:todo"                  (anyone)
# An "assigned" match wins when both apply; results are deduped by key.
#
# Credentials come from $JIRA_ENV_FILE (default ~/.config/software-factory/jira.env),
# which must export JIRA_URL, JIRA_USERNAME and JIRA_PASSWORD (API token).
# Without them: exit 1 with a clear message (feature absent, never a crash).
#
# Usage: jira-todos.sh [--out FILE]   # --out writes the cache file atomically
set -euo pipefail

FACTORY_ROOT="${FACTORY_ROOT:?set FACTORY_ROOT to the repo root}"
FACTORY_DIR="${FACTORY_DIR:-$FACTORY_ROOT}"
out_file=""
if [[ "${1:-}" == "--out" ]]; then out_file="${2:?--out needs a file}"; shift 2; fi
if (( $# > 0 )); then
  echo "jira-todos: unexpected argument(s): $*" >&2
  exit 1
fi

tracker="$("$FACTORY_ROOT/bin/cfg.sh" get tracker.type jira)"
if [[ "$tracker" != jira ]]; then
  # other trackers: same output, same --out behaviour (stale cache kept on failure)
  py="$FACTORY_ROOT/.venv/bin/python"; [[ -x "$py" ]] || py=python3
  result="$("$py" "$FACTORY_ROOT/bin/lib/tracker.py" todos)" || exit 1
  if [[ -n "$out_file" ]]; then
    mkdir -p "$(dirname "$out_file")"  # a fresh clone has no jobs/ yet
    tmp="$(mktemp)"; printf '%s\n' "$result" > "$tmp"; mv "$tmp" "$out_file"
  else
    printf '%s\n' "$result"
  fi
  exit 0
fi
creds="$("$FACTORY_ROOT/bin/cfg.sh" get tracker.credentials "$HOME/.config/software-factory/jira.env")"
JIRA_ENV_FILE="${JIRA_ENV_FILE:-${creds/#\~/$HOME}}"
todo_label="$("$FACTORY_ROOT/bin/cfg.sh" label todo)"


if [[ ! -f "$JIRA_ENV_FILE" ]]; then
  echo "jira-todos: no credentials file at $JIRA_ENV_FILE" >&2
  exit 1
fi
# shellcheck disable=SC1090
source "$JIRA_ENV_FILE"
: "${JIRA_URL:?JIRA_URL not set in $JIRA_ENV_FILE}"
: "${JIRA_USERNAME:?JIRA_USERNAME not set in $JIRA_ENV_FILE}"
: "${JIRA_PASSWORD:?JIRA_PASSWORD not set in $JIRA_ENV_FILE}"

# Auth probe: /search/jql answers 200 with empty results to
# anonymous callers, so bad credentials would silently look like "no
# tickets". /myself requires auth — a non-200 there is a loud failure.
http="$(curl -s -o /dev/null -w '%{http_code}' --max-time 30 \
  -u "$JIRA_USERNAME:$JIRA_PASSWORD" "$JIRA_URL/rest/api/3/myself")" \
  || { echo "jira-todos: could not reach $JIRA_URL (check JIRA_URL in $JIRA_ENV_FILE)" >&2; exit 1; }
if [[ "$http" != "200" ]]; then
  echo "jira-todos: Jira authentication failed (HTTP $http) — check JIRA_USERNAME/JIRA_PASSWORD in $JIRA_ENV_FILE" >&2
  exit 1
fi

search() { # search <jql> <matched> — one REST query, normalized records
  local jql="$1" matched="$2" body raw
  body="$(jq -nc --arg j "$jql" \
    '{jql: $j, maxResults: 50, fields: ["summary", "status", "project", "labels"]}')"
  raw="$(curl -sf --max-time 30 -u "$JIRA_USERNAME:$JIRA_PASSWORD" \
    -X POST -H 'Content-Type: application/json' -d "$body" \
    "$JIRA_URL/rest/api/3/search/jql")" || {
      echo "jira-todos: Jira query failed: $jql" >&2; return 1; }
  jq -c --arg m "$matched" '[.issues[] | {
      ticket: .key,
      summary: .fields.summary,
      project: (.fields.project.key // ""),
      status: (.fields.status.name // ""),
      matched: $m
    }]' <<<"$raw"
}

assigned="$(search 'assignee = currentUser() AND statusCategory = "To Do"' assigned)" || exit 1
labeled="$(search "labels = \"$todo_label\"" labeled)" || exit 1

result="$(jq -sc '
  # assigned first: reduce keeps its record when a key appears in both.
  (.[0] + .[1]) | reduce .[] as $r ([];
    (map(.ticket) | index($r.ticket)) as $i
    | if $i == null then . + [$r] else . end)
' <<<"$assigned
$labeled")"

if [[ -n "$out_file" ]]; then
  tmp="$(mktemp)"
  printf '%s\n' "$result" > "$tmp"
  mkdir -p "$(dirname "$out_file")"
  mv "$tmp" "$out_file"
else
  printf '%s\n' "$result"
fi
