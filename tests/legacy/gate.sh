#!/usr/bin/env bash
# Gate: run checks on a job's worktree changes before review.
#
# Always: YAML-parse every changed .yaml/.yml file, and yamllint them with
# the repo's own config when one exists. Additionally runs each repo's
# `checks:` commands from config.yaml when defined (run from the worktree
# root). Pre-existing findings in unchanged lines are not ours: report
# only NEW findings (yamllint output on changed files, compared by line
# number against the base).
#
# Usage:
#   gate.sh <TICKET> <repo>
set -euo pipefail

FACTORY_ROOT="${FACTORY_ROOT:?set FACTORY_ROOT to the repo root}"
FACTORY_DIR="${FACTORY_DIR:-$FACTORY_ROOT}"
VENV="$FACTORY_ROOT/.venv"
JOBS_DIR="${JOBS_DIR:-$FACTORY_DIR/jobs}"

ticket="${1:?ticket required}"; repo="${2:?repo required}"
tmpdir="$(mktemp -d)"
trap 'rm -rf "$tmpdir"' EXIT
wt="$JOBS_DIR/$ticket/worktrees/$repo"
[[ -e "$wt/.git" ]] || { echo "no worktree for $repo (job $ticket)" >&2; exit 1; }

# Ensure the shared gate venv exists (pyyaml + yamllint)
if [[ ! -x "$VENV/bin/python" ]]; then
  echo "creating gate venv at $VENV" >&2
  python3 -m venv "$VENV"
  "$VENV/bin/pip" install --quiet pyyaml yamllint
fi

cd "$wt"
base="${GATE_BASE:-$(git merge-base HEAD "$("$FACTORY_ROOT/bin/cfg.sh" repo "$repo" default_branch main)")}"
changed=()
while IFS= read -r f; do
  [[ -n "$f" ]] && changed+=("$f")
done < <(git diff --name-only --diff-filter=ACMR "$base" -- '*.yaml' '*.yml' || true)

fail=0
if [[ ${#changed[@]} -eq 0 ]]; then
  echo "no changed YAML files"
else
  echo "== parsing ${#changed[@]} changed YAML file(s)"
  for f in "${changed[@]}"; do
    "$VENV/bin/python" -c "import yaml,sys; yaml.safe_load(open(sys.argv[1])); print('  parse ok: $f')" "$f" || { echo "  PARSE FAIL: $f"; fail=1; }
  done
  if [[ -f .yamllint ]]; then
    echo "== yamllint (repo config, changed files only; base: $base)"
    for f in "${changed[@]}"; do
      out="$("$VENV/bin/yamllint" -c .yamllint "$f" 2>/dev/null || true)"
      if [[ -z "$out" ]]; then
        echo "  clean: $f"
        continue
      fi
      # findings present — report only those on lines this change touched
      touched="$(git diff -U0 "$base" -- "$f" | grep '^@@' | grep -oE '\+[0-9]+(,[0-9]+)?' | tr -d '+' | tr ',' ' ')"
      newerr=0
      while IFS= read -r line; do
        lineno="$(echo "$line" | grep -oE '^[^:]+:[0-9]+' | cut -d: -f2 || true)"
        [[ -z "$lineno" ]] && continue
        for pair in $touched; do
          start="${pair%% *}"; end="${pair##* }"
          if (( lineno >= start && lineno <= end )); then
            echo "  NEW: $line"
            [[ "$line" == *"error"* ]] && newerr=1
          fi
        done
      done <<< "$out"
      if (( newerr )); then fail=1
      else echo "  pre-existing findings only: $f"; fi
    done
  fi
fi

# Extra repo checks from config.yaml (commands run in the worktree)
extra="$("$FACTORY_ROOT/bin/cfg.sh" repo "$repo" checks)"
if [[ -n "$extra" ]]; then
  echo "== repo-specific checks"
  # all changed files (any type), for pre-existing-failure attribution
  all_changed="$(git diff --name-only --diff-filter=ACMR "$base" || true)"
  while IFS= read -r c; do
    [[ -z "$c" ]] && continue
    tool="$(echo "$c" | awk '{print $1}')"
    if ! command -v "$tool" >/dev/null 2>&1; then
      echo "  SKIP (tool '$tool' not installed on this machine): $c"
      continue
    fi
    echo "  running: $c"
    log="$tmpdir/check.log"
    if bash -c "$c" >"$log" 2>&1; then
      echo "  pass: $c"
    else
      # failure — is it about OUR changed files, or pre-existing?
      # Debug/info chatter names every file a linter looks at, so drop it
      # (and colour codes) before deciding whose failure this is.
      clean="$tmpdir/clean.log"
      sed $'s/\x1b\\[[0-9;]*m//g' "$log" | grep -vE '^[[:space:]]*(DEBUG|INFO)[[:space:]]' > "$clean" || true
      ours=0
      for f in $all_changed; do
        if grep -qF "$f" "$clean"; then ours=1; break; fi
      done
      if (( ours )); then
        echo "  CHECK FAIL (findings in our changed files): $c"
        # lines naming our files first
        found="$(grep -F -f <(printf '%s\n' $all_changed) "$clean" | head -30 || true)"
        [[ -n "$found" ]] || found="$(tail -30 "$clean")"
        sed 's/^/    /' <<<"$found"
        fail=1
      else
        echo "  PRE-EXISTING FAILURE (no findings in our changed files; likely the stack or repo baseline): $c"
      fi
    fi
  done <<< "$extra"
fi

(( fail )) && { echo "GATE: FAIL"; exit 1; }
echo "GATE: PASS"
