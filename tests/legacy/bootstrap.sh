#!/usr/bin/env bash
# Bootstrap: clone every repo listed in config.yaml into repos/, wiring
# forks with both `origin` (your fork, push target) and `upstream` (the
# original repo, where MRs are reviewed).
#
# Idempotent — safe to re-run:
#   - missing repos are cloned
#   - forks are updated: fetch, rebase the default branch on upstream, push
#     (no push when policy.sync_fork is never)
#   - plain repos are updated: git pull --ff-only
#
# Configure the repo list with bin/setup.sh (or edit config.yaml).
#
# Usage:
#   ./bootstrap.sh              # clone/update everything
#   ./bootstrap.sh <repo>       # single repo
set -euo pipefail

ENGINE="${FACTORY_ROOT:?set FACTORY_ROOT to the repo root}"
FACTORY_DIR="${FACTORY_DIR:-$ENGINE}"
export FACTORY_DIR
CFG="$ENGINE/bin/cfg.sh"
filter="${1:-}"

[[ -f "${FACTORY_CONFIG:-$FACTORY_DIR/config.yaml}" ]] \
  || { echo "no config.yaml — run bin/setup.sh first" >&2; exit 1; }
names="$("$CFG" repos)"

offer_fork() { # $1 = name, $2 = upstream url, $3 = forge, $4 = host
  [[ -t 0 ]] || return 1
  local answer path="$2"
  read -r -p ">> $1: clone failed. Create the fork of $path now? [y/N]: " answer
  [[ "$answer" == [yY] ]] || return 1
  path="${path%.git}"; path="${path#*://}"; path="${path#*"$4"}"; path="${path#[:/]}"
  if [[ "$3" == github ]]; then
    gh repo fork "$path" --clone=false
  else
    GITLAB_HOST="$4" glab repo fork "$path" --clone=false
  fi
}

while IFS= read -r name <&3; do
  [[ -n "$name" ]] || continue
  [[ -z "$filter" || "$name" == "$filter" ]] || continue
  origin="$("$CFG" repo "$name" origin)"
  upstream="$("$CFG" repo "$name" upstream)"
  base="$("$CFG" repo "$name" default_branch main)"
  dest="$FACTORY_DIR/$("$CFG" repo "$name" path)"
  mkdir -p "$(dirname "$dest")"
  if [[ ! -d "$dest/.git" ]]; then
    echo ">> $name: cloning"
    if ! git clone "$origin" "$dest"; then
      [[ -n "$upstream" ]] \
        && offer_fork "$name" "$upstream" "$("$CFG" repo "$name" forge)" "$("$CFG" repo "$name" host)" \
        && git clone "$origin" "$dest" \
        || { echo ">> $name: skipped (could not clone $origin)" >&2; continue; }
    fi
    [[ -n "$upstream" ]] && git -C "$dest" remote add upstream "$upstream"
  fi
  if [[ -n "$upstream" ]]; then
    echo ">> $name: updating fork (fetch, rebase upstream/$base, push)"
    git -C "$dest" fetch --all --prune
    git -C "$dest" checkout "$base"
    git -C "$dest" rebase "upstream/$base" "$base"
    if [[ "$("$CFG" get policy.sync_fork)" == never ]]; then
      echo ">> $name: not pushed (sync_fork is never)"
    else
      git -C "$dest" push
    fi
  else
    echo ">> $name: updating (pull)"
    git -C "$dest" pull --ff-only
  fi
done 3<<< "$names"

echo "Done."
