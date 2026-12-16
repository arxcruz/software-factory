#!/usr/bin/env bash
# --check mode: poll MR/PR status, Zuul CI results, and reviewer feedback
# for a factory job's submitted changes. Updates state.json and prints a
# report. Does NOT build anything — the agent decides what to do with the
# results (labels, comments, rebuild loops).
#
# Usage:
#   check.sh <TICKET>
#
# For each scoped repo with a recorded MR, collects:
#   - MR state (opened/merged/closed) and web URL
#   - latest Zuul result per pipeline (from the Zuul bot's comments, ci.bot:
#     "Build **succeeded|failed** (**pipeline** / **tenant**)" + buildset URL)
#   - per-job results with build URLs (failed jobs listed)
#   - human (non-bot) comments newer than the last check
set -euo pipefail

FACTORY_ROOT="${FACTORY_ROOT:?set FACTORY_ROOT to the repo root}"
FACTORY_DIR="${FACTORY_DIR:-$FACTORY_ROOT}"
JOBS_DIR="${JOBS_DIR:-$FACTORY_DIR/jobs}"
ZUUL_BOT="$("$FACTORY_ROOT/bin/cfg.sh" get ci.bot zuul)"
export ZUUL_BOT

usage() { grep '^#' "$0" | sed 's/^# \{0,1\}//' | tail -n +2; exit 1; }

ticket="${1:?ticket required}"
sf="$JOBS_DIR/$ticket/state.json"
[[ -f "$sf" ]] || { echo "no such job: $ticket" >&2; exit 1; }

now() { date -u +%Y-%m-%dT%H:%M:%SZ; }

# GitLab: fetch MR json + notes via glab api
glab_mr() { # $1=urlencoded project path, $2=iid
  glab api "projects/$1/merge_requests/$2" 2>/dev/null
}
glab_notes() { # $1=urlencoded project path, $2=iid
  glab api "projects/$1/merge_requests/$2/notes?per_page=100&sort=desc&order_by=created_at" 2>/dev/null
}
# GitHub: fetch PR json + comments via gh api
gh_pr() { # $1=owner/repo, $2=number
  gh api "repos/$1/pulls/$2" 2>/dev/null
}
gh_notes() { # $1=owner/repo, $2=number
  # conversation comments, inline review comments and review summaries
  local issue inline reviews
  issue="$(gh api "repos/$1/issues/$2/comments?per_page=100&sort=created&direction=desc" 2>/dev/null)" || return 1
  inline="$(gh api "repos/$1/pulls/$2/comments?per_page=100" 2>/dev/null || echo '[]')"
  reviews="$(gh api "repos/$1/pulls/$2/reviews?per_page=100" 2>/dev/null || echo '[]')"
  jq -n --argjson a "${issue:-[]}" --argjson b "${inline:-[]}" --argjson c "${reviews:-[]}" '
    def list: if type == "array" then . else [] end;
    ($a | list) + ($b | list)
    + [$c | list[] | select((.body // "") != "") | .created_at = .submitted_at]
    | sort_by(.created_at) | reverse'
}

enc_path() { # git remote url -> urlencoded project path
  local p="$1"
  p="${p%.git}"
  case "$p" in
    *://*) p="${p#*://}"; p="${p#*/}" ;;  # https://host/group/project -> group/project
    *:*)   p="${p##*:}" ;;                # git@host:group/project -> group/project
  esac
  echo "$p" | sed 's/\//%2F/g'
}
plain_path() { # git remote url -> owner/repo (no encoding)
  local p="$1"
  p="${p%.git}"
  case "$p" in
    *://*) p="${p#*://}"; p="${p#*/}" ;;
    *:*)   p="${p##*:}" ;;
  esac
  echo "$p"
}

tmpdir="$(mktemp -d)"
trap 'rm -rf "$tmpdir"' EXIT
report="$tmpdir/report.md"
echo "# check report — $ticket ($(now))" > "$report"

# Process one repo: gather status into $tmpdir/<repo>.json, echo human-readable summary
check_repo() {
  local repo="$1" mr_url="$2" mr_iid="$3" last_checked="$4"
  local wt="$JOBS_DIR/$ticket/worktrees/$repo"
  local upstream_url host path enc
  upstream_url="$(git -C "$wt" remote get-url upstream)"

  local mr notes
  case "$upstream_url" in
    *github.com*)
      host="github"
      path="$(plain_path "$upstream_url")"
      mr="$(gh_pr "$path" "$mr_iid")"
      notes="$(gh_notes "$path" "$mr_iid")"
      ;;
    *)
      host="gitlab"
      enc="$(enc_path "$upstream_url")"
      mr="$(glab_mr "$enc" "$mr_iid")"
      notes="$(glab_notes "$enc" "$mr_iid")"
      ;;
  esac

  CI_TYPE="$("$FACTORY_ROOT/bin/cfg.sh" get ci.type zuul)" \
  CI_HOST="$(sed -E 's#^[a-z+]+://##; s#^[^@/]+@##; s#[:/].*##' <<<"$upstream_url")" \
  CI_PROJECT="$(plain_path "$upstream_url")" LIB="$FACTORY_ROOT/bin/lib" \
  python3 - "$repo" "$mr_url" "$mr_iid" "$last_checked" "$mr" "$notes" "$host" "$tmpdir/${repo}.json" <<'PYEOF'
import json, re, sys, os

repo, mr_url, mr_iid, last_checked, mr_s, notes_s, host, out_path = sys.argv[1:9]
mr = json.loads(mr_s) if mr_s.strip() else {}
notes = json.loads(notes_s) if notes_s.strip() else []   # newest first

state = mr.get("state", "unknown")
if mr.get("merged"):  # GitHub reports a merged PR as "closed"
    state = "merged"
if state == "open":
    state = "opened"
out = {"name": repo, "mr": {"url": mr_url, "number": int(mr_iid),
                            "state": state,
                            "web_url": mr.get("web_url") or mr.get("html_url") or mr_url},
       "zuul": {}, "new_comments": []}

# Latest Zuul result per pipeline (bot comments, newest first)
zuul_re = re.compile(r"Build \*\*(succeeded|failed)\*\* \(\*\*(\w+)\*\* pipeline / \*\*(\S+)\*\* tenant\)")
buildset_re = re.compile(r"(https://\S+/buildset/[0-9a-f]+)")
job_re = re.compile(r"- (\S+) (https://\S+/build/\S+) : (\w+)")
zuul_results = {}  # pipeline -> dict

def note_author(n):
    if host == "github":
        return (n.get("user") or {}).get("login")
    return (n.get("author") or {}).get("username")

def is_zuul_bot(n):
    a = note_author(n) or ""
    return a == os.environ.get("ZUUL_BOT") or "zuul" in a.lower()

for n in notes:
    if not is_zuul_bot(n):
        continue
    body = n.get("body", "")
    m = zuul_re.search(body)
    if not m:
        continue
    result, pipeline, tenant = m.groups()
    if pipeline in zuul_results:
        continue  # keep newest per pipeline
    bs = buildset_re.search(body)
    failed_jobs = []
    incomplete_jobs = []
    for jname, jurl, jres in job_re.findall(body):
        if jres not in ("SUCCESS", "SKIPPED", "NOT_BUILT"):
            failed_jobs.append({"job": jname, "url": jurl, "result": jres})
        if jres != "SUCCESS":
            # SKIPPED/NOT_BUILT siblings mean validation
            # didn't run, even when the (non-voting) buildset is green.
            incomplete_jobs.append({"job": jname, "url": jurl, "result": jres})
    zuul_results[pipeline] = {"pipeline": pipeline, "tenant": tenant,
                              "result": "success" if result == "succeeded" else "failure",
                              "buildset_url": bs.group(1) if bs else None,
                              "failed_jobs": failed_jobs,
                              "incomplete_jobs": incomplete_jobs,
                              "comment_ts": n.get("created_at")}
# CI built into the forge is asked directly; results take the same shape
# (the "zuul" field name is historical: it means CI results).
ci_type = os.environ.get("CI_TYPE")
if ci_type in ("github-actions", "gitlab-ci") and mr:
    sys.path.insert(0, os.environ["LIB"])
    import forge
    found = (forge.github_checks(os.environ["CI_HOST"], os.environ["CI_PROJECT"], mr)
             if host == "github" else forge.gitlab_pipeline(os.environ["CI_HOST"], mr))
    zuul_results.update({e["pipeline"]: e for e in found})
out["zuul"] = list(zuul_results.values())

# a SUCCESS buildset with non-voting failures/skips is NOT
# green validation. Flag the repo so the report and the dashboard can
# say so (FAILURE buildsets are already red — no flag needed).
incomplete = sorted({j["job"] for z in zuul_results.values()
                     if z["result"] == "success" for j in z["incomplete_jobs"]})
out["validation_incomplete"] = bool(incomplete)
out["validation_incomplete_jobs"] = incomplete

# Human comments newer than last check
for n in reversed(notes):  # oldest first for readable order
    if is_zuul_bot(n) or n.get("system"):
        continue
    # GitHub: exclude app/bot accounts from human feedback
    if host == "github" and (n.get("user") or {}).get("type") in ("Bot", "Organization"):
        continue
    if last_checked and (n.get("created_at") or "") <= last_checked:
        continue
    comment = {"id": n.get("id"), "author": note_author(n), "ts": n.get("created_at"),
               "body": n.get("body", "")[:4000]}
    position = n.get("position") or {}  # inline comments: where it points
    if n.get("path"):  # github review comment
        position = {"new_path": n["path"], "new_line": n.get("line") or n.get("original_line")}
    if position.get("new_path") or position.get("old_path"):
        comment["file"] = position.get("new_path") or position.get("old_path")
        comment["line"] = position.get("new_line") or position.get("old_line")
    if n.get("resolved"):
        comment["resolved"] = True
    out["new_comments"].append(comment)

json.dump(out, open(out_path, "w"), indent=2)
PYEOF
}

never_merge="$("$FACTORY_ROOT/bin/cfg.sh" repos --flag never-merge | tr '\n' ' ')"

# Iterate repos with MRs recorded
rows="$(jq -c '.repos[] | select(.mr.number != null and .mr.number != 0) | [.name, (.mr.url // .mr.web_url // ""), (.mr.number|tostring)]' "$sf")"
# CHECK_SINCE overrides the window (the runner keeps its own position).
last_checked="${CHECK_SINCE:-$(jq -r '.last_checked_at // empty' "$sf")}"
if [[ -z "$rows" ]]; then
  echo "No submitted MRs recorded for $ticket — nothing to check." >> "$report"
fi

while IFS=$'\t' read -r name mr_url mr_iid; do
  [[ -z "$name" ]] && continue
  echo "checking $name MR !$mr_iid ..." >&2
  json_out="$(check_repo "$name" "$mr_url" "$mr_iid" "$last_checked" "$tmpdir/${name}.json")" || true
  if [[ ! -s "$tmpdir/${name}.json" ]]; then
    echo "## $name — FAILED to fetch MR !$mr_iid" >> "$report"
    continue
  fi
  python3 - "$name" "$tmpdir/${name}.json" >> "$report" <<'PYEOF'
import json, sys
name, path = sys.argv[1:3]
d = json.load(open(path))
mr = d["mr"]
print(f"## {name} — MR !{mr['number']} ({mr['state']})")
print(f"   {mr['web_url']}")
for z in d["zuul"]:
    line = f"   {'Zuul' if z.get('tenant') else 'CI'} {z['pipeline']}: {z['result'].upper()}"
    # distinguish a green gate from validation that ran.
    if z["result"] == "success" and z.get("incomplete_jobs"):
        line += f"  (validation INCOMPLETE: {len(z['incomplete_jobs'])} non-voting jobs failed/skipped)"
    print(f"{line}  ({z['buildset_url']})")
    for f in z["failed_jobs"]:
        print(f"     FAILED: {f['job']} — {f['url']}")
if d["new_comments"]:
    print(f"   New human comments: {len(d['new_comments'])}")
    for c in d["new_comments"]:
        print(f"     - {c['author']} ({c['ts']}): {c['body'][:200]}")
else:
    print("   No new human comments.")
PYEOF
  # merge back into state.json
  tmp="$(mktemp)"
  # The repo status follows the latest results: it must also stop being
  # "ci-failed" once CI passes again (that status drives the Failed column).
  submitted=submitted
  [[ " $never_merge " == *" ${name%%~*} "* ]] && submitted=never-merge-submitted
  jq --slurpfile r "$tmpdir/${name}.json" --arg ts "$(now)" --arg submitted "$submitted" '
    def settle:
      if .mr.state == "merged" then .status = "merged"
      elif any(.zuul[]?; .result == "failure") then .status = "ci-failed"
      elif .status == "ci-failed" and ((.zuul // []) | length) > 0 then .status = $submitted
      else . end;
    .updated = $ts
    | .repos = (.repos | map(if .name == $r[0].name then (. * $r[0] | settle) else . end))
  ' "$sf" > "$tmp" && mv "$tmp" "$sf"
done < <(echo "$rows" | jq -r '. | @tsv' 2>/dev/null)

jq --arg ts "$(now)" '.last_checked_at = $ts' "$sf" > "$tmpdir/st" && mv "$tmpdir/st" "$sf"

cat "$report"
