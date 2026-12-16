#!/usr/bin/env bash
# Refresh repo main branches and job worktrees from their remotes.
#
# Per repo (fork = has an `upstream` remote):
#   fork:     git fetch --all; git rebase upstream/main main; git push origin main
#             (no push when policy.sync_fork is never)
#   non-fork: git fetch origin;  git rebase origin/main main
# (`main` stands for each repo's default_branch.)
# Then every job worktree on a factory branch of that repo is rebased
# onto the same ref. A conflicted worktree rebase is LEFT IN PROGRESS and
# reported — the AI agent (or owner) resolves it and runs `git rebase --continue`.
# The helper never pushes job branches (push authorization stays with the owner).
#
# Usage:
#   update.sh [repo-path ...]   # default: factory repo + all repos/ from config.yaml
set -euo pipefail

FACTORY_ROOT="${FACTORY_ROOT:?set FACTORY_ROOT to the repo root}"
FACTORY_DIR="${FACTORY_DIR:-$FACTORY_ROOT}"
JOBS_DIR="${JOBS_DIR:-$FACTORY_DIR/jobs}"
CONFIG="${CONFIG:-${FACTORY_CONFIG:-$FACTORY_DIR/config.yaml}}"

usage() { grep '^#' "$0" | sed 's/^# \{0,1\}//' | tail -n +2; exit 1; }

[[ "${1:-}" == "-h" || "${1:-}" == "--help" ]] && usage

# Target repo paths: given args, else the factory repo + repos/ from config.
paths=()
if [[ $# -gt 0 ]]; then
  paths=("$@")
else
  paths=("$FACTORY_DIR")
  if [[ -f "$CONFIG" ]]; then
    names="$(FACTORY_CONFIG="$CONFIG" "$FACTORY_ROOT/bin/cfg.sh" repos)"
    while IFS= read -r n; do
      [[ -n "$n" ]] || continue
      paths+=("$FACTORY_DIR/$(FACTORY_CONFIG="$CONFIG" "$FACTORY_ROOT/bin/cfg.sh" repo "$n" path)")
    done <<< "$names"
  fi
fi

fail=0

update_worktrees() { # $1 = repo path, $2 = ref (upstream/main or origin/main)
  local repo="$1" ref="$2" name; name="$(basename "$repo")"
  local wt branch prefix recorded
  prefix="$(FACTORY_CONFIG="$CONFIG" "$FACTORY_ROOT/bin/cfg.sh" get prefixes.branch)"
  for wt in "$JOBS_DIR"/*/worktrees/"$name" "$JOBS_DIR"/*/worktrees/"$name"~*; do
    [[ -d "$wt" ]] || continue
    branch="$(git -C "$wt" branch --show-current 2>/dev/null || true)"
    # Ours: recorded in the job's state, or carrying the branch prefix.
    recorded="$(jq -r --arg n "$(basename "$wt")" '(.repos // [])[] | select(.name == $n) | .branch' \
      "${wt%/worktrees/*}/state.json" 2>/dev/null || true)"
    [[ -n "$branch" ]] || continue
    [[ "$branch" == "$recorded" || ( -n "$prefix" && "$branch" == "$prefix"* ) ]] || continue
    if git -C "$wt" rebase "$ref" >/dev/null 2>&1; then
      echo "OK       worktree $wt: $branch rebased on $ref"
    elif [[ -d "$(git -C "$wt" rev-parse --git-path rebase-merge)" ]]; then
      echo "CONFLICT worktree $wt: rebase onto $ref left in progress — resolve, then git rebase --continue" >&2
      fail=1
    else
      echo "FAIL     worktree $wt: rebase onto $ref failed (dirty tree or other error — not in progress)" >&2
      fail=1
    fi
  done
}

update_repo() { # $1 = repo path
  local repo="$1" ref base
  base="$(FACTORY_CONFIG="$CONFIG" "$FACTORY_ROOT/bin/cfg.sh" repo "$(basename "$repo")" default_branch main)"
  if [[ ! -d "$repo/.git" && ! -f "$repo/.git" ]]; then
    echo "SKIP     $repo: not a git checkout" >&2
    return
  fi
  if git -C "$repo" remote get-url upstream >/dev/null 2>&1; then
    ref="upstream/$base"
    if ! git -C "$repo" fetch --all --quiet >/dev/null 2>&1; then
      echo "FAIL     $repo: fetch failed" >&2; fail=1; return
    fi
    if ! git -C "$repo" rebase "$ref" "$base" >/dev/null 2>&1; then
      echo "FAIL     $repo: rebase $base onto $ref failed (conflict?)" >&2; fail=1; return
    fi
    if [[ "$(FACTORY_CONFIG="$CONFIG" "$FACTORY_ROOT/bin/cfg.sh" get policy.sync_fork)" == never ]]; then
      echo "OK       $repo: $base rebased on $ref, not pushed (sync_fork is never)"
    elif ! git -C "$repo" push --quiet origin "$base" >/dev/null 2>&1; then
      echo "FAIL     $repo: push origin $base failed" >&2; fail=1; return
    else
      echo "OK       $repo: $base rebased on $ref, pushed to origin"
    fi
  else
    ref="origin/$base"
    if ! git -C "$repo" fetch origin --quiet >/dev/null 2>&1; then
      echo "FAIL     $repo: fetch failed" >&2; fail=1; return
    fi
    if ! git -C "$repo" rebase "$ref" "$base" >/dev/null 2>&1; then
      echo "FAIL     $repo: rebase $base onto $ref failed (conflict?)" >&2; fail=1; return
    fi
    echo "OK       $repo: $base rebased on $ref"
  fi
  update_worktrees "$repo" "$ref"
}

for repo in "${paths[@]}"; do
  update_repo "$repo"
done

exit "$fail"
