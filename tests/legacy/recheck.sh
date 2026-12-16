#!/usr/bin/env bash
# Post a `recheck` comment on the job's test-only MR(s).
#
# After a new patchset is pushed for any repo in a job, the job's
# test-only MR (never-merge repos from config.yaml) must be re-run
# against it, or its Zuul results go stale. This helper posts ONE
# `recheck` comment per recorded test-only MR, labeled bot-generated.
#
# policy.recheck_comment decides: auto posts, never posts nothing, and
# ask (also when unset) posts only with --approved, which the runner passes
# after you approve the card. Only the job's own test-only MRs; never
# creates MRs.
#
# Usage:
#   recheck.sh <TICKET> [--approved]
#
# A dedup window (default 300 s, RECHECK_DEDUP_WINDOW override) keeps a
# multi-repo submit batch to a single recheck: the first call posts and
# stamps, later calls within the window post nothing.
set -euo pipefail

FACTORY_ROOT="${FACTORY_ROOT:?set FACTORY_ROOT to the repo root}"
FACTORY_DIR="${FACTORY_DIR:-$FACTORY_ROOT}"
JOBS_DIR="${JOBS_DIR:-$FACTORY_DIR/jobs}"

usage() { grep '^#' "$0" | sed 's/^# \{0,1\}//' | tail -n +2; exit 1; }

approved=""
if (( $# == 2 )) && [[ "$2" == --approved ]]; then approved=1; else (( $# == 1 )) || usage; fi
ticket="$1"
[[ "$ticket" != -* ]] || usage
# The stamp (like job dirs) is rm'd/rewritten — never accept an escape.
[[ "$ticket" != *"/"* && "$ticket" != *".."* ]] \
  || { echo "recheck: invalid ticket: $ticket" >&2; exit 1; }

sf="$JOBS_DIR/$ticket/state.json"
[[ -f "$sf" ]] || { echo "recheck: no job $ticket" >&2; exit 1; }

mode="$("$FACTORY_ROOT/bin/cfg.sh" get policy.recheck_comment ask)"
if [[ "$mode" == never ]]; then
  echo "recheck: policy is never — not posting"
  exit 0
fi
if [[ "$mode" != auto && -z "$approved" ]]; then
  echo "recheck: waiting for your approval (policy is ask)"
  exit 0
fi

# Dedup window: skip when a recheck was posted for this ticket recently.
window="${RECHECK_DEDUP_WINDOW:-300}"
stamp="$JOBS_DIR/$ticket/.recheck-stamp"
now="$(date +%s)"
if [[ -f "$stamp" ]] \
   && (( now - "$(cat "$stamp")" < window )); then
  echo "recheck: posted within the last ${window}s — skipping (batch dedup)"
  exit 0
fi

# `recheck` is a Zuul command: nothing to do on other CI systems.
[[ "$("$FACTORY_ROOT/bin/cfg.sh" get ci.type zuul)" == "zuul" ]] \
  || { echo "recheck: CI is not zuul — nothing to do"; exit 0; }

# never-merge (test-only) repos from config.yaml.
never_merge="$("$FACTORY_ROOT/bin/cfg.sh" repos --flag never-merge)"

# Recorded test-only MRs for this job: (project mr_number) pairs.
mrs=()
while IFS=$'\t' read -r repo url; do
  [[ "$url" == *"/-/merge_requests/"* ]] || continue
  num="${url##*/}"
  proj="${url%/-/merge_requests/*}"
  proj="${proj#*://*/}"
  mrs+=("$proj $num")
done < <(jq -r --arg repos "$never_merge" '
  .repos[]
  | select((.name | split("~")[0]) as $n | ($repos | split("\n") | index($n)) != null)
  | select(.mr.web_url != null)
  | [.name, .mr.web_url] | @tsv
' "$sf")

if (( ${#mrs[@]} == 0 )); then
  echo "recheck: no test-only MR recorded for $ticket — nothing to do"
  exit 0
fi

posted=0
for mr in "${mrs[@]}"; do
  read -r proj num <<<"$mr"
  if glab mr note "$num" --repo "$proj" \
      --message "recheck

(bot-generated, posted by the software-factory agent on behalf of the owner — re-running against a new patchset of a dependency MR, per the factory's recheck pre-authorization.)"; then
    echo "recheck: posted on $proj !$num"
    posted=$((posted + 1))
  else
    echo "recheck: glab mr note failed for $proj !$num (continuing)" >&2
  fi
done

# Stamp only when something was posted, so a failed attempt retries.
if (( posted > 0 )); then
  printf '%s\n' "$now" > "$stamp"
fi

# An approved comment that could not be posted must show as failed.
if [[ -n "$approved" ]] && (( posted < ${#mrs[@]} )); then
  echo "recheck: posted $posted of ${#mrs[@]}" >&2
  exit 1
fi
