#!/usr/bin/env bash
# Record a factory-internal failure as a GitLab issue on the
# software-factory repo, with enough context to write a fix spec.
# The fixing agent must NOT self-fix: it records, a spec is written,
# and the fix happens as its own reviewed change.
#
# Usage:
#   bug.sh "<title>" [body] [label]   # body: file path, "-" for stdin, or literal text
#                                     # label: factory-bug (default) or factory-improvement
set -euo pipefail

FACTORY_DIR="${FACTORY_DIR:-$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)}"

# Issue-tracker project: factory_issues in config.yaml, else the older .env.
REPO="$("$FACTORY_ROOT/bin/cfg.sh" get factory_issues.repo)"
HOST="$("$FACTORY_ROOT/bin/cfg.sh" get factory_issues.host)"
if [[ -z "$REPO" && -f "$FACTORY_DIR/.env" ]]; then
  while IFS= read -r line; do
    [[ "$line" == FACTORY_GITLAB_PROJECT=* ]] && REPO="${line#*=}"
  done < "$FACTORY_DIR/.env"
fi
[[ -n "$HOST" ]] && export GITLAB_HOST="$HOST"

# Usage from the header comment above (same pattern as log-download.sh).
usage() { grep '^#' "$0" | sed 's/^# \{0,1\}//' | tail -n +2; }

case "${1:-}" in
  --help|-h|"") usage; exit 0 ;;
  -*) usage >&2; exit 1 ;;  # flag-looking args can't become issue titles
esac

title="${1:?title required}"
[[ -n "$REPO" ]] \
  || { echo "bug: set factory_issues.repo in config.yaml" >&2; exit 1; }
body_src="${2:--}"
label="${3:-factory-bug}"

# Body: "-" reads stdin; an existing file path reads the file; anything
# else is literal text. (Documented-but-missing behavior)
if [[ "$body_src" == "-" ]]; then
  body="$(cat)"
elif [[ -f "$body_src" ]]; then
  body="$(cat "$body_src")"
else
  body="$body_src"
fi

TYPE="$("$FACTORY_ROOT/bin/cfg.sh" get factory_issues.type gitlab)"
if [[ "$TYPE" == github ]]; then
  [[ -n "$HOST" ]] && export GH_HOST="$HOST"
  gh issue create --repo "$REPO" --title "$title" --body "$body" --label "$label" </dev/null 2>&1 \
    || { echo "could not create issue (gh auth? does the label exist?)" >&2; exit 1; }
  exit 0
fi
glab issue create \
  --repo "$REPO" \
  --title "$title" \
  --description "$body" \
  --label "$label" </dev/null 2>&1 || {
    echo "could not create issue (glab auth?)" >&2
    exit 1
  }
