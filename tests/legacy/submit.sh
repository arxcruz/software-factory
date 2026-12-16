#!/usr/bin/env bash
# Submit a factory branch as an MR/PR against the UPSTREAM repo
# (source = the job's factory branch on the fork).
# NEVER merges. never-merge repos: MR is left open on purpose.
#
# Usage:
#   submit.sh <TICKET> <repo> <title> [description-file]
#     [--depends-on <change-url>]...
#
# Requires glab (GitLab) / gh (GitHub) authenticated.
set -euo pipefail

FACTORY_ROOT="${FACTORY_ROOT:?set FACTORY_ROOT to the repo root}"
FACTORY_DIR="${FACTORY_DIR:-$FACTORY_ROOT}"
JOBS_DIR="${JOBS_DIR:-$FACTORY_DIR/jobs}"

usage() { grep '^#' "$0" | sed 's/^# \{0,1\}//' | tail -n +2; exit 1; }

ticket="${1:?ticket required}"; repo="${2:?repo required}"; title="${3:?title required}"
shift 3
desc_file=""
if [[ $# -gt 0 && "$1" != -* ]]; then
  desc_file="$1"; shift
fi

depends_on=()
while [[ $# -gt 0 ]]; do
  case "$1" in
    --depends-on) [[ -n "${2:-}" ]] || usage; depends_on+=("$2"); shift 2 ;;
    *) usage ;;
  esac
done

wt="$JOBS_DIR/$ticket/worktrees/$repo"
[[ -d "$wt/.git" || -f "$wt/.git" ]] || { echo "no worktree for $repo (job $ticket)" >&2; exit 1; }
branch="$(git -C "$wt" branch --show-current)"
prefix="$("$FACTORY_ROOT/bin/cfg.sh" get prefixes.branch)"
base="$("$FACTORY_ROOT/bin/cfg.sh" repo "$repo" default_branch main)"
recorded="$(jq -r --arg n "$repo" '(.repos // [])[] | select(.name == $n) | .branch' \
  "$JOBS_DIR/$ticket/state.json" 2>/dev/null || true)"
[[ -n "$branch" && "$branch" != "$base" && "$branch" != main && "$branch" != master ]] \
  || { echo "refusing: '$branch' is a default branch" >&2; exit 1; }
[[ "$branch" == "$recorded" || ( -n "$prefix" && "$branch" == "$prefix"* ) ]] \
  || { echo "refusing: branch '$branch' is not a factory branch of $ticket" >&2; exit 1; }

# Append Depends-On trailers to the description.
# The final description (with trailers) is written back to the description
# file, so the on-disk copy is the source of truth and later
# `glab mr update --description "$(cat file)"` cannot drop the trailers
#. Trailers already present are not duplicated, so re-running
# submit.sh is idempotent.
desc=""
if [[ -n "$desc_file" ]]; then
  desc="$(cat "$desc_file")"
fi
appended=0
for dep in "${depends_on[@]:-}"; do
  [[ -n "$dep" ]] || continue
  # Line-anchored check: a URL that is a prefix of another trailer
  # (e.g. .../dep/1 vs .../dep/12) must not count as already present.
  if ! grep -qxF "Depends-On: $dep" <<<"${desc:-}"; then
    desc+="${desc:+$'\n\n'}Depends-On: $dep"
    appended=$((appended+1))
  fi
done
out_file="$desc_file"
if [[ -z "$out_file" && $appended -gt 0 ]]; then
  # No description file given but trailers were: give them an on-disk home.
  out_file="$JOBS_DIR/$ticket/mr-$repo-description.md"
fi
# Write back only when a trailer was appended: re-runs with nothing new
# leave the file untouched (no trailing-newline churn).
if [[ -n "$out_file" && $appended -gt 0 ]]; then
  printf '%s\n' "$desc" > "$out_file"
  echo "description (with Depends-On trailers) written to $out_file"
fi

# Detect host from the origin remote
origin_url="$(git -C "$wt" remote get-url origin)"

git_push() {
  git -C "$wt" push -u origin "$branch"
}

never_merge="$("$FACTORY_ROOT/bin/cfg.sh" repos --flag never-merge | tr '\n' ' ')"

forge="$("$FACTORY_ROOT/bin/cfg.sh" repo "$repo" forge)"
if [[ -z "$forge" ]]; then # repo not in config: go by the origin URL
  case "$origin_url" in
    *github.com*) forge=github ;;
    *gitlab*) forge=gitlab ;;
  esac
fi

# Record the created MR back into state.json
record_mr() { # $1 = mr web url, $2 = mr number
  local sf="$JOBS_DIR/$ticket/state.json"
  [[ -f "$sf" ]] || return 0
  # never-merge repos (from config.yaml) get a distinct status
  local status="submitted"
  if [[ " $never_merge " == *" ${repo%%~*} "* ]]; then
    status="never-merge-submitted"
  fi
  local tmp; tmp="$(mktemp)"
  jq --arg url "$1" --argjson num "$2" --arg ts "$(date -u +%Y-%m-%dT%H:%M:%SZ)" \
     --arg repo "$repo" --arg status "$status" '
    .updated = $ts
    | .repos = (.repos | map(if .name == $repo
        then .mr = {url: $url, number: $num, state: "opened", web_url: $url}
             | .status = $status
        else . end))
  ' "$sf" > "$tmp" && mv "$tmp" "$sf"
}

case "$forge" in
  gitlab)
    git_push
    # Run from inside the worktree: glab resolves the target project from
    # the git remotes. (--repo is NOT reliable here)
    args=(glab mr create \
      --source-branch "$branch" \
      --target-branch "$base" \
      --title "$title")
    [[ -n "$desc" ]] && args+=(--description "$desc")
    args+=(--yes)
    out="$(cd "$wt" && "${args[@]}" 2>&1)" || { echo "$out" >&2; echo "glab mr create failed" >&2; exit 1; }
    echo "$out"
    mr_url="$(echo "$out" | grep -o 'https://[^ ]*/merge_requests/[0-9]*' | tail -1)"
    mr_num="${mr_url##*/}"
    if [[ -n "$mr_url" ]]; then record_mr "$mr_url" "$mr_num"; fi
    ;;
  github)
    upstream_url="$(git -C "$wt" remote get-url upstream)"
    upstream_path="${upstream_url#*:}"; upstream_path="${upstream_path%.git}"
    fork_path="${origin_url#*:}"; fork_path="${fork_path%.git}"
    git_push
    args=(gh pr create \
      --repo "$upstream_path" \
      --head "${fork_path%/*}:${branch}" \
      --base "$base" \
      --title "$title")
    [[ -n "$desc" ]] && args+=(--body "$desc")
    out="$("${args[@]}" 2>&1)" || { echo "$out" >&2; echo "gh pr create failed" >&2; exit 1; }
    echo "$out"
    mr_url="$(echo "$out" | grep -o 'https://[^ ]*/pull/[0-9]*' | tail -1)"
    mr_num="${mr_url##*/}"
    if [[ -n "$mr_url" ]]; then record_mr "$mr_url" "$mr_num"; fi
    ;;
  *)
    echo "unknown forge for origin: $origin_url" >&2; exit 1
    ;;
esac

# re-run the job's test-only MR against this new patchset
# (pre-authorized carve-out — see bin/recheck.sh). Best-effort: a
# recheck failure must never fail the submit itself.
if ! "$FACTORY_ROOT/bin/recheck.sh" "$ticket"; then
  echo "recheck: helper failed (non-fatal)" >&2
fi
