#!/usr/bin/env bash
# Refinement machinery: validate questions, consume answers, advance phase.
#
# questions.json format (written by the agent at the readiness gate):
#   [ {"id": "scope", "question": "...", "why": "...", "options": ["a","b"]}, ... ]
# answers.json format (written by the owner, via the dashboard copy button):
#   { "ticket": "<TICKET>", "answers": {"scope": "...", ...} }
#
# Usage:
#   refine.sh questions <TICKET>   # validate questions.json, park job
#   refine.sh answers <TICKET>     # validate answers completeness, resume job
#   refine.sh answer <TICKET> <json>  # owner entry point (dashboard/TUI):
#                                  # write answers.json from the JSON, run the
#                                  # answers flow — one path for all frontends
set -euo pipefail

FACTORY_DIR="${FACTORY_ROOT:?set FACTORY_ROOT to the repo root}"
JOBS_DIR="${JOBS_DIR:-$FACTORY_DIR/jobs}"

usage() { grep '^#' "$0" | sed 's/^# \{0,1\}//' | tail -n +2; exit 1; }

ticket="${2:?ticket required}"
dir="$JOBS_DIR/$ticket"
sf="$dir/state.json"
[[ -f "$sf" ]] || { echo "no such job: $ticket" >&2; exit 1; }

resume_with_answers() {
  # Validate answers.json completeness, mark answered, resume the job.
  python3 - "$qf" "$af" <<'PYEOF'
import json, sys
qs = json.load(open(sys.argv[1]))
ans = json.load(open(sys.argv[2]))
answers = ans.get("answers", {})
missing = [q["id"] for q in qs if not str(answers.get(q["id"], "")).strip()]
if missing:
    print("UNANSWERED questions: " + ", ".join(missing), file=sys.stderr)
    sys.exit(1)
print(f"answers complete ({len(qs)}/{len(qs)})")
PYEOF
  tmp="$(mktemp)"; t="$(date -u +%Y-%m-%dT%H:%M:%SZ)"
  jq --arg ts "$t" '.updated = $ts | .refinement.answered = true' "$sf" > "$tmp" && mv "$tmp" "$sf"
  "$FACTORY_LEGACY/job.sh" phase "$ticket" scoping "refinement answers received — regenerate spec and continue"
}

cmd="${1:-}"
case "$cmd" in
  questions)
    qf="$dir/questions.json"
    [[ -f "$qf" ]] || { echo "missing $qf — agent must write it first" >&2; exit 1; }
    python3 - "$qf" <<'PYEOF'
import json, sys
qs = json.load(open(sys.argv[1]))
assert isinstance(qs, list) and qs, "questions.json must be a non-empty array"
for i, q in enumerate(qs):
    for k in ("id", "question"):
        assert isinstance(q.get(k), str) and q[k].strip(), f"question {i}: missing '{k}'"
    assert len(set(x["id"] for x in qs)) == len(qs), "duplicate question ids"
print(f"questions.json OK ({len(qs)} questions)")
PYEOF
    "$FACTORY_LEGACY/job.sh" phase "$ticket" needs-refinement \
      "parked for refinement — answer in dashboard (factory/bin/dashboard.sh)" || true
    tmp="$(mktemp)"; t="$(date -u +%Y-%m-%dT%H:%M:%SZ)"
    jq --arg qf questions.json --arg ts "$t" '
      .updated = $ts | .refinement = {required: true, questions_file: $qf, answered: false}
    ' "$sf" > "$tmp" && mv "$tmp" "$sf"
    echo "job $ticket parked as needs-refinement"
    ;;
  answers)
    qf="$dir/questions.json"; af="$dir/answers.json"
    [[ -f "$qf" ]] || { echo "missing $qf" >&2; exit 1; }
    [[ -f "$af" ]] || { echo "no answers.json yet — answer in the dashboard first" >&2; exit 1; }
    resume_with_answers
    ;;
  answer)
    # Owner entry point shared by the dashboard and the TUI:
    # write answers.json and resume. The
    # frontends never write answers.json themselves.
    answers="${3:?answers json required}"
    jq -e 'type == "object"' >/dev/null 2>&1 <<<"$answers" \
      || { echo "not a JSON object: $answers" >&2; exit 1; }
    qf="$dir/questions.json"
    [[ -f "$qf" ]] || { echo "missing $qf — agent must write it first" >&2; exit 1; }
    # completeness is checked BEFORE writing: a rejected submission must
    # not clobber a previously saved answers.json
    python3 - "$qf" "$answers" <<'PYEOF'
import json, sys
qs = json.load(open(sys.argv[1]))
answers = json.loads(sys.argv[2])
missing = [q["id"] for q in qs if not str(answers.get(q["id"], "")).strip()]
if missing:
    print("UNANSWERED questions: " + ", ".join(missing), file=sys.stderr)
    sys.exit(1)
PYEOF
    af="$dir/answers.json"
    jq -n --arg k "$ticket" --argjson a "$answers" \
      '{ticket: $k, answers: $a}' > "$af"
    resume_with_answers
    ;;
  *)
    usage
    ;;
esac
