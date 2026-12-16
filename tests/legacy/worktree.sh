#!/usr/bin/env bash
# Worktree management for factory jobs.
# Worktrees live at factory/jobs/<TICKET>/worktrees/<repo> on branch
# <branch prefix><TICKET>. The source repo is cloned/updated into repos/ first
# (same rules as bootstrap.sh: forks rebased onto upstream/main, plain repos
# pulled).
#
# Usage:
#   worktree.sh create <TICKET> <repo>   # ensure repo + worktree exist
#   worktree.sh list <TICKET>            # list worktrees with branch status
#   worktree.sh remove <TICKET> <repo>   # drop the worktree (branch stays)
set -euo pipefail

FACTORY_ROOT="${FACTORY_ROOT:?set FACTORY_ROOT to the repo root}"
FACTORY_DIR="${FACTORY_DIR:-$FACTORY_ROOT}"
REPOS_DIR="$FACTORY_DIR/repos"
JOBS_DIR="${JOBS_DIR:-$FACTORY_DIR/jobs}"

usage() { grep '^#' "$0" | sed 's/^# \{0,1\}//' | tail -n +2; exit 1; }

# Update a repo clone: forks rebase onto upstream/main and push; plain pull.
update_repo() {
  local dest="$1" base="$2"
  if git -C "$dest" remote get-url upstream >/dev/null 2>&1; then
    git -C "$dest" fetch --all --prune
    git -C "$dest" checkout "$base"
    git -C "$dest" rebase "upstream/$base" "$base"
    git -C "$dest" push
  else
    git -C "$dest" pull --ff-only
  fi
}

cmd="${1:-}"; shift || true
case "$cmd" in
  create)
    ticket="${1:?ticket required}"; repo="${2:?repo required}"
    src="$REPOS_DIR/$repo"
    branch="$("$FACTORY_ROOT/bin/cfg.sh" branch "$ticket")"
    base="$("$FACTORY_ROOT/bin/cfg.sh" repo "$repo" default_branch main)"
    wt="$JOBS_DIR/$ticket/worktrees/$repo"

    if [[ ! -d "$src/.git" ]]; then
      echo "repo $repo not found in $REPOS_DIR — run factory/bootstrap.sh $repo first" >&2
      exit 1
    fi
    if [[ -d "$wt" ]]; then
      echo "worktree exists: $wt"
      exit 0
    fi
    update_repo "$src" "$base"
    mkdir -p "$(dirname "$wt")"
    if git -C "$src" show-ref --verify --quiet "refs/heads/$branch"; then
      git -C "$src" worktree add "$wt" "$branch"
    else
      git -C "$src" worktree add -b "$branch" "$wt" "$base"
    fi
    echo "$wt"
    ;;
  list)
    ticket="${1:?ticket required}"
    for wt in "$JOBS_DIR/$ticket"/worktrees/*/; do
      [[ -d "$wt" ]] || continue
      name="$(basename "$wt")"
      branch="$(git -C "$wt" branch --show-current)"
      dirty="$(git -C "$wt" status --porcelain | wc -l | tr -d ' ')"
      echo "$name  branch=$branch  dirty-files=$dirty"
    done
    ;;
  remove)
    ticket="${1:?ticket required}"; repo="${2:?repo required}"
    src="$REPOS_DIR/$repo"
    wt="$JOBS_DIR/$ticket/worktrees/$repo"
    [[ -d "$wt" ]] || { echo "no such worktree" >&2; exit 1; }
    git -C "$src" worktree remove --force "$wt"
    echo "removed $wt (branch $("$FACTORY_ROOT/bin/cfg.sh" branch "$ticket") remains)"
    ;;
  *)
    usage
    ;;
esac
