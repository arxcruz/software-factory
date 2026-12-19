#!/usr/bin/env bash
# Factory test suite. Run: tests/run.sh  (or bin/test.sh)
#
# Principles:
#   - No network, no real glab/gh/git-remotes: CLI tools are stubbed via PATH.
#   - All job/repo state lives in a temp FACTORY_DIR-like sandbox.
#   - A failing assertion fails the suite; everything is cleaned up.
set -uo pipefail

FACTORY_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
FAILURES=0; TESTS=0

# the board's page as one document: the index with its style and script (served as separate files) put back in,
# which is what the page checks below grep and run.  usage: page_of PORT
page_of() {
  python3 - "http://127.0.0.1:$1" <<'PY'
import sys, urllib.request
base = sys.argv[1]
get = lambda path: urllib.request.urlopen(base + path, timeout=10).read().decode()
html = get("/")
html = html.replace('<link rel="stylesheet" href="/board/style.css">', "<style>\n" + get("/board/style.css") + "</style>")
html = html.replace('<script defer src="/board/legacy.js"></script>', "<script>\n" + get("/board/legacy.js") + "</script>")
# the cards and columns are components now: their source follows as plain text, so "the board has this code" still reads
for name in ("cards.mjs", "components/Card.mjs", "components/Board.mjs"):
    html += '<script type="text/plain" data-file="%s">\n%s</script>\n' % (name, get("/board/" + name))
print(html)
PY
}

t() { # t <name> — announce a test
  TESTS=$((TESTS+1)); printf '  %s' "$1"
}
ok()   { echo " ok"; }
fail() { echo " FAIL"; echo "    $*" >&2; FAILURES=$((FAILURES+1)); }

assert_eq() { # assert_eq <want> <got> [label]
  if [[ "$1" == "$2" ]]; then return 0; fi
  fail "assert_eq $3: wanted [$1] got [$2]"; return 1
}
assert_file() { [[ -f "$1" ]] && return 0; fail "assert_file: $1 missing"; return 1; }
assert_no_file() { [[ ! -f "$1" ]] && return 0; fail "assert_no_file: $1 exists"; return 1; }

SBX="$(mktemp -d)"
trap 'rm -rf "$SBX"' EXIT
STUBS="$SBX/bin"; mkdir -p "$STUBS"
export JOBS_DIR="$SBX/jobs"; mkdir -p "$JOBS_DIR"
# ...or their agent profiles: the suite must never start a real agent.
export FACTORY_PROFILES_DIR="$SBX/profiles"
export FACTORY_AGENT_ENV="$SBX/no-agent.env"
export FACTORY_ENGINE_CONFIG="$SBX/no-engine-config.yaml"
# Never read the developer's real config.yaml: the suite has its own.
export FACTORY_CONFIG="$SBX/config.yaml"
cat > "$FACTORY_CONFIG" <<'EOF'
project: {owner: tester}
prefixes: {label: factory, branch: factory/}
tracker: {type: jira, project: PROJ}
ci: {type: zuul, bot: zuul-bot, api: "https://zuul.example/api", tenant: t1}
factory_issues: {repo: acme/factory}
policy: {recheck_comment: auto}
repos:
  - {name: testrepo, flags: [never-merge]}
EOF

# ---- stubs -----------------------------------------------------------------
cat > "$STUBS/glab" <<'EOF'
#!/usr/bin/env bash
echo "glab $*" >> "${GLAB_LOG:-/dev/null}"
# Arg-preserving log: each argument wrapped in <>, so word-splitting or
# stray literal quotes in the caller are visible.
for a in "$@"; do printf '<%s>' "$a"; done >> "${GLAB_ARGS_LOG:-/dev/null}"
printf '\n' >> "${GLAB_ARGS_LOG:-/dev/null}"
if [[ "$1 $2" == "issue create" ]]; then
  echo "https://gitlab.example.com/alice/software-factory/-/work_items/99"
fi
if [[ "$1 $2" == "mr create" ]]; then
  echo "https://gitlab.example.com/alice/fx2repo/-/merge_requests/42"
fi
exit 0
EOF
cat > "$STUBS/gh" <<'EOF'
#!/usr/bin/env bash
echo "gh $*" >> "${GH_LOG:-/dev/null}"
for a in "$@"; do printf '<%s>' "$a"; done >> "${GH_ARGS_LOG:-/dev/null}"
printf '\n' >> "${GH_ARGS_LOG:-/dev/null}"
exit 0
EOF
chmod +x "$STUBS/glab" "$STUBS/gh"
export PATH="$STUBS:$PATH"
export GLAB_LOG="$SBX/glab.log"; : > "$GLAB_LOG"

J="$FACTORY_DIR/bin/job.sh"
R="$FACTORY_DIR/bin/refine.sh"
B="$FACTORY_DIR/bin/bug.sh"

echo "== job.sh lifecycle"
t "init creates state.json"
  $J init TEST-1 >/dev/null 2>&1 && assert_file "$JOBS_DIR/TEST-1/state.json" && ok || :
t "init is idempotent-guarded (second init fails)"
  $J init TEST-1 >/dev/null 2>&1 && fail "second init succeeded" || ok
t "phase transitions append history with correct from"
  $J phase TEST-1 spec "note" >/dev/null 2>&1
  from=$(jq -r '.history[-1].from' "$JOBS_DIR/TEST-1/state.json")
  assert_eq "fetch" "$from" "history from" && ok || :
t "repo scoping sets branch default"
  $J repo TEST-1 app-jobs >/dev/null 2>&1
  br=$(jq -r '.repos[0].branch' "$JOBS_DIR/TEST-1/state.json")
  assert_eq "factory/TEST-1" "$br" "branch" && ok || :
t "repo scoping is idempotent (no dupes)"
  $J repo TEST-1 app-jobs >/dev/null 2>&1
  n=$(jq '.repos | length' "$JOBS_DIR/TEST-1/state.json")
  assert_eq "1" "$n" "repo count" && ok || :
t "phase on missing job fails"
  $J phase NOPE-1 done >/dev/null 2>&1 && fail "should fail" || ok
t "repo --remove drops only the named repo"
  $J repo TEST-1 another-repo >/dev/null 2>&1
  $J repo --remove TEST-1 app-jobs >/dev/null 2>&1
  names=$(jq -r '.repos[].name' "$JOBS_DIR/TEST-1/state.json")
  assert_eq "another-repo" "$names" "repos left" && ok || fail "repos: $names"
t "repo --remove on absent repo is a safe no-op"
  $J repo --remove TEST-1 not-scoped >/dev/null 2>&1
  n=$(jq '.repos | length' "$JOBS_DIR/TEST-1/state.json")
  phase=$(jq -r '.phase' "$JOBS_DIR/TEST-1/state.json")
  assert_eq "1" "$n" "repo count" && assert_eq "spec" "$phase" "phase intact" \
    && ok || fail "count: $n phase: $phase"
t "repo --remove on missing job fails"
  $J repo --remove NOPE-1 whatever >/dev/null 2>&1 && fail "should fail" || ok
t "repo add still works after --remove form exists"
  $J repo TEST-1 app-jobs >/dev/null 2>&1
  n=$(jq '[.repos[].name] | index("app-jobs") != null' "$JOBS_DIR/TEST-1/state.json")
  assert_eq "true" "$n" "repo re-added" && ok || :
echo "== repo --remove guards submitted MRs"
t "submitted repo: --remove refused, state intact, MR URL named"
  jq '(.repos[] | select(.name == "another-repo"))
      |= . + {status: "submitted",
              mr: {url: "https://gitlab.example/g/p/-/merge_requests/7",
                   number: 7, state: "opened", web_url: "https://gitlab.example/g/p/-/merge_requests/7"}}' \
    "$JOBS_DIR/TEST-1/state.json" > "$SBX/s13.json" && mv "$SBX/s13.json" "$JOBS_DIR/TEST-1/state.json"
  err=$($J repo --remove TEST-1 another-repo 2>&1) && fail "remove of submitted repo succeeded" || true
  [[ "$err" == *"merge_requests/7"* ]] && [[ "$err" == *"--force"* ]] \
    && ok || fail "refusal message incomplete: $err"
t "refusal leaves state.json untouched"
  st=$(jq -r '.repos[] | select(.name == "another-repo") | .status' "$JOBS_DIR/TEST-1/state.json")
  n=$(jq '.repos | length' "$JOBS_DIR/TEST-1/state.json")
  assert_eq "submitted" "$st" "status kept" && assert_eq "2" "$n" "repo count" && ok || :
t "submitted repo: --force overrides the guard"
  $J repo --remove --force TEST-1 another-repo >/dev/null 2>&1 \
    && names=$(jq -r '.repos[].name' "$JOBS_DIR/TEST-1/state.json") \
    && [[ "$names" != *another-repo* ]] && ok || fail "force remove failed"
t "never-merge-submitted repo is also guarded"
  jq '(.repos[] | select(.name == "app-jobs")) |= . + {status: "never-merge-submitted"}' \
    "$JOBS_DIR/TEST-1/state.json" > "$SBX/s13b.json" && mv "$SBX/s13b.json" "$JOBS_DIR/TEST-1/state.json"
  $J repo --remove TEST-1 app-jobs >/dev/null 2>&1 \
    && fail "never-merge removal succeeded" || ok
t "scoped repo still removed without the flag"
  $J repo TEST-1 plain-repo >/dev/null 2>&1
  $J repo --remove TEST-1 plain-repo >/dev/null 2>&1 \
    && n=$(jq '[.repos[].name] | index("plain-repo") == null' "$JOBS_DIR/TEST-1/state.json") \
    && assert_eq "true" "$n" "gone" && ok || fail "scoped remove failed"

echo "== refine.sh flow"
t "questions: missing file rejected"
  $R questions TEST-2 >/dev/null 2>&1 && fail "should fail" || ok
t "questions: valid file parks job"
  $J init TEST-2 >/dev/null 2>&1
  cat > "$JOBS_DIR/TEST-2/questions.json" <<'EOF'
[{"id": "scope", "question": "What scope?", "why": "needed"},
 {"id": "acc", "question": "Acceptance?"}]
EOF
  $R questions TEST-2 >/dev/null 2>&1
  ph=$(jq -r '.phase' "$JOBS_DIR/TEST-2/state.json")
  assert_eq "needs-refinement" "$ph" "phase" && ok || :
t "answers: incomplete rejected with missing ids"
  echo '{"ticket":"TEST-2","answers":{"scope":"all"}}' > "$JOBS_DIR/TEST-2/answers.json"
  err=$($R answers TEST-2 2>&1) && fail "should fail" || true
  [[ "$err" == *"acc"* ]] && ok || fail "missing id not listed: $err"
t "answers: complete resumes to scoping"
  echo '{"ticket":"TEST-2","answers":{"scope":"all","acc":"passes"}}' > "$JOBS_DIR/TEST-2/answers.json"
  $R answers TEST-2 >/dev/null 2>&1
  ph=$(jq -r '.phase' "$JOBS_DIR/TEST-2/state.json"); an=$(jq -r '.refinement.answered' "$JOBS_DIR/TEST-2/state.json")
  assert_eq "scoping" "$ph" "phase" && assert_eq "true" "$an" "answered" && ok || :
t "answer: non-object JSON rejected"
  jq '.phase = "needs-refinement"' "$JOBS_DIR/TEST-2/state.json" > "$SBX/a1.json" && mv "$SBX/a1.json" "$JOBS_DIR/TEST-2/state.json"
  err=$($R answer TEST-2 '"a string"' 2>&1) && fail "should fail" || true
  [[ "$err" == *"JSON object"* ]] && ok || fail "err: $err"
t "answer: writes answers.json and resumes"
  $J init TEST-2 >/dev/null 2>&1 || true
  jq '.phase = "needs-refinement"' "$JOBS_DIR/TEST-2/state.json" > "$SBX/a2.json" && mv "$SBX/a2.json" "$JOBS_DIR/TEST-2/state.json"
  rm -f "$JOBS_DIR/TEST-2/answers.json"
  $R answer TEST-2 '{"scope":"all","acc":"passes"}' >/dev/null 2>&1
  an=$(jq -r '.answers.scope' "$JOBS_DIR/TEST-2/answers.json" 2>/dev/null)
  ph=$(jq -r '.phase' "$JOBS_DIR/TEST-2/state.json")
  assert_eq "all" "$an" "answers.json" && assert_eq "scoping" "$ph" "phase" && ok || :
t "answer: incomplete answers rejected with missing ids"
  jq '.phase = "needs-refinement"' "$JOBS_DIR/TEST-2/state.json" > "$SBX/a3.json" && mv "$SBX/a3.json" "$JOBS_DIR/TEST-2/state.json"
  rm -f "$JOBS_DIR/TEST-2/answers.json"
  err=$($R answer TEST-2 '{"scope":"all"}' 2>&1) && fail "should fail" || true
  [[ "$err" == *"acc"* ]] && ok || fail "missing id not listed: $err"
t "answer: rejected submit does not clobber saved answers"
  echo '{"ticket":"TEST-2","answers":{"scope":"all","acc":"passes"}}' > "$JOBS_DIR/TEST-2/answers.json"
  err=$($R answer TEST-2 '{"scope":"changed"}' 2>&1) && fail "should fail" || true
  kept=$(jq -r '.answers.scope' "$JOBS_DIR/TEST-2/answers.json")
  assert_eq "all" "$kept" "saved answers kept" && ok || :

echo "== bug.sh body resolution (stubbed glab)"
t "file body is read, not the path"
  printf 'BODY-FROM-FILE' > "$SBX/body.md"
  out=$($B "title" "$SBX/body.md" 2>&1)
  grep -q -- '--description BODY-FROM-FILE' "$GLAB_LOG" && ok || fail "glab got: $(grep description "$GLAB_LOG")"
t "literal body passes through"
  : > "$GLAB_LOG"
  $B "t2" "literal words" >/dev/null 2>&1
  grep -q -- '--description literal words' "$GLAB_LOG" && ok || fail "glab got: $(grep description "$GLAB_LOG")"
t "stdin body via - is read"
  : > "$GLAB_LOG"
  echo "FROM-STDIN" | $B "t3" - >/dev/null 2>&1
  grep -q -- '--description FROM-STDIN' "$GLAB_LOG" && ok || fail "glab got: $(grep description "$GLAB_LOG")"
t "label defaults to factory-bug; custom label honored"
  : > "$GLAB_LOG"
  $B "t4" "x" factory-improvement >/dev/null 2>&1
  grep -q -- '--label factory-improvement' "$GLAB_LOG" && ok || fail "label: $(grep label "$GLAB_LOG")"
t "bug.sh --help prints usage, exits 0, files nothing"
  : > "$GLAB_LOG"
  out=$($B --help 2>&1); rc=$?
  [[ "$rc" == 0 ]] && grep -qi 'usage:' <<<"$out" && [[ ! -s "$GLAB_LOG" ]] \
    && ok || fail "rc=$rc out=$out glab=$(cat "$GLAB_LOG")"
t "bug.sh -h behaves like --help"
  : > "$GLAB_LOG"
  $B -h >/dev/null 2>&1 && [[ ! -s "$GLAB_LOG" ]] && ok || fail "glab invoked: $(cat "$GLAB_LOG")"
t "bug.sh rejects flag-looking titles without filing"
  : > "$GLAB_LOG"
  err=$($B --bogus 2>&1) && fail "--bogus exited 0" || true
  grep -qi 'usage:' <<<"$err" && [[ ! -s "$GLAB_LOG" ]] && ok || fail "err=$err glab=$(cat "$GLAB_LOG")"

echo "== gate.sh yaml + attribution (fixture repo)"
FX="$SBX/fxrepo"; mkdir -p "$FX/zuul.d"
git -C "$FX" init -q -b main
git -C "$FX" -c user.email=t@t -c user.name=t commit -q --allow-empty -m base
printf 'a: 1\nb:\n  - x\n' > "$FX/zuul.d/base.yaml"
git -C "$FX" add -A; git -C "$FX" -c user.email=t@t -c user.name=t commit -qm base-files
# job + worktree fixture
$J init TEST-3 >/dev/null 2>&1
git -C "$FX" worktree add -q -b factory/TEST-3 "$JOBS_DIR/TEST-3/worktrees/fxrepo" main
WT="$JOBS_DIR/TEST-3/worktrees/fxrepo"
t "gate: clean change passes"
  printf 'a: 2\nb:\n  - x\n  - y\n' > "$WT/zuul.d/base.yaml"
  git -C "$WT" add -A; git -C "$WT" -c user.email=t@t -c user.name=t commit -qm change
  out=$(JOBS_DIR="$JOBS_DIR" "$FACTORY_DIR/bin/gate.sh" TEST-3 fxrepo 2>&1)
  [[ "$out" == *"GATE: PASS"* ]] && ok || fail "gate said: $out"
t "gate: broken yaml on our line fails"
  printf 'a: {unclosed\n' > "$WT/zuul.d/base.yaml"
  git -C "$WT" add -A; git -C "$WT" -c user.email=t@t -c user.name=t commit -qm bad
  out=$(JOBS_DIR="$JOBS_DIR" "$FACTORY_DIR/bin/gate.sh" TEST-3 fxrepo 2>&1)
  [[ "$out" == *"GATE: FAIL"* ]] && ok || fail "gate said: $out"
t "gate: pre-existing failure only is a pass"
  git -C "$WT" reset -q --hard HEAD~1
  printf '# just a comment\n' > "$WT/zuul.d/notes.yaml"
  git -C "$WT" add -A; git -C "$WT" -c user.email=t@t -c user.name=t commit -qm clean2
  out=$(JOBS_DIR="$JOBS_DIR" "$FACTORY_DIR/bin/gate.sh" TEST-3 fxrepo 2>&1)
  [[ "$out" == *"GATE: PASS"* ]] && ok || fail "gate said: $out"

t "gate: a file named only in debug output does not make the failure ours"
  printf '#!/usr/bin/env bash\nprintf "\\033[0;34mINFO    \\033[0m checking zuul.d/notes.yaml\\nDEBUG    Examining zuul.d/notes.yaml\\nother.yaml:1 broken\\n"; exit 1\n' > "$SBX/noisy"
  chmod +x "$SBX/noisy"
  printf 'repos:\n  - {name: fxrepo, checks: ["%s"]}\n' "$SBX/noisy" > "$SBX/noisy.yaml"
  out=$(FACTORY_CONFIG="$SBX/noisy.yaml" "$FACTORY_DIR/bin/gate.sh" TEST-3 fxrepo 2>&1)
  [[ "$out" == *"PRE-EXISTING FAILURE"* && "$out" == *"GATE: PASS"* ]] && ok || fail "gate said: $out"
t "gate: runs without JOBS_DIR in the environment"
  # A ticket that cannot exist, so the real jobs/ dir is never touched.
  out=$(env -u JOBS_DIR "$FACTORY_DIR/bin/gate.sh" NOSUCH-0 fxrepo 2>&1) || true
  [[ "$out" == *"no worktree for fxrepo"* ]] && ok || fail "gate said: $out"

echo "== dashboard server API (fixture jobs)"
t "GET /api/jobs serves jobs with summaries"
  PORT=8799
  FACTORY_DIR="$FACTORY_DIR" FACTORY_PORT=$PORT JOBS_DIR="$JOBS_DIR" \
    python3 "$FACTORY_DIR/dashboard/server.py" --no-open >/dev/null 2>&1 &
  SPID=$!
  for i in 1 2 3 4 5 6 7 8 9 10; do curl -s -o /dev/null "http://127.0.0.1:$PORT/api/jobs" && break; sleep 0.3; done
  jobs=$(curl -s "http://127.0.0.1:$PORT/api/jobs" | jq -r '.jobs[].ticket' | tr '\n' ' ')
  assert_eq "TEST-1 TEST-2 TEST-3 " "$jobs" "job list" && ok || fail "got: $jobs"
t "POST /api/answers rejects incomplete with missing ids"
  $J init TEST-4 >/dev/null 2>&1
  cat > "$JOBS_DIR/TEST-4/questions.json" <<'EOF'
[{"id":"one","question":"q1"},{"id":"two","question":"q2"}]
EOF
  code=$(curl -s -o "$SBX/ans.out" -w "%{http_code}" -X POST "http://127.0.0.1:$PORT/api/answers/TEST-4" \
    -d '{"answers":{"one":"x"}}')
  assert_eq "400" "$code" "http" && grep -q "two" "$SBX/ans.out" && ok || fail "body: $(cat "$SBX/ans.out")"
t "POST /api/answers complete resumes job"
  code=$(curl -s -o /dev/null -w "%{http_code}" -X POST "http://127.0.0.1:$PORT/api/answers/TEST-4" \
    -d '{"answers":{"one":"x","two":"y"}}')
  ph=$(jq -r '.phase' "$JOBS_DIR/TEST-4/state.json")
  assert_eq "200" "$code" "http" && assert_eq "scoping" "$ph" "phase" && ok || fail "phase: $ph"
t "POST /api/refresh checks only jobs with recorded MRs"
  # A poll leaves `last_checked_at` on the job: that shows which jobs it polled.
  FAKEFX="$SBX/fake-factory"; mkdir -p "$FAKEFX"
  # TEST-A: submitted with an MR -> in scope. TEST-B: build, no MR -> out.
  # TEST-C: done with an MR -> out.
  for tk in TEST-A TEST-B TEST-C; do $J init "$tk" >/dev/null 2>&1; done
  set_phase() { local t; t="$(mktemp)"; jq --arg p "$2" '.phase = $p' "$JOBS_DIR/$1/state.json" > "$t" && mv "$t" "$JOBS_DIR/$1/state.json"; }
  add_mr() { local t; t="$(mktemp)"; jq '.repos = [{"name":"r1","status":"submitted","mr":{"number":7,"url":"https://x/mr/7"}}]' "$JOBS_DIR/$1/state.json" > "$t" && mv "$t" "$JOBS_DIR/$1/state.json"; }
  set_phase TEST-A submitted; add_mr TEST-A
  set_phase TEST-B build
  set_phase TEST-C done; add_mr TEST-C
  CHECK_LOG="$SBX/check.log"; : > "$CHECK_LOG"
  PORT=8798
  FACTORY_DIR="$FAKEFX" FACTORY_PORT=$PORT JOBS_DIR="$JOBS_DIR" CHECK_LOG="$CHECK_LOG" \
    DASHBOARD_CHECK_INTERVAL=3600 \
    python3 "$FACTORY_DIR/dashboard/server.py" --no-open >/dev/null 2>&1 &
  SPID2=$!
  for i in 1 2 3 4 5 6 7 8 9 10; do curl -s -o /dev/null "http://127.0.0.1:$PORT/api/jobs" && break; sleep 0.3; done
  code=$(curl -s -o "$SBX/refresh.out" -w "%{http_code}" -X POST "http://127.0.0.1:$PORT/api/refresh")
  got=""; for tk in TEST-A TEST-B TEST-C; do
    [[ -n "$(jq -r '.last_checked_at // empty' "$JOBS_DIR/$tk/state.json")" ]] && got+="$tk "; done
  shape=$(jq -c '[has("checked"), has("waiting"), has("errors"), (.checked == 1)]' "$SBX/refresh.out" 2>&1)
  rule=$(curl -s "http://127.0.0.1:$PORT/api/jobs" | jq -r '.todo_rule // empty')
  assert_eq "200" "$code" "http" && assert_eq "TEST-A " "$got" "checked" \
    && assert_eq "[true,true,true,true]" "$shape" "refresh says what it did" \
    && [[ "$rule" == *"assigned to you or labeled"* ]] && ok || fail "http=$code checked: $got shape=$shape rule=$rule"
  { kill $SPID2 && wait $SPID2; } 2>/dev/null
  { kill $SPID && wait $SPID; } 2>/dev/null

echo "== submit.sh description write-back"
# Stub git to intercept pushes (offline), delegating everything else.
REAL_GIT="$(command -v git)"
cat > "$STUBS/git" <<EOF
#!/usr/bin/env bash
# Intercept any push (submit.sh calls "git -C <wt> push -u origin <br>").
case " \$* " in
  *" push "*) echo "git push (stubbed)"; exit 0 ;;
esac
exec "$REAL_GIT" "\$@"
EOF
chmod +x "$STUBS/git"
# Fixture repo whose origin points at GitLab; worktree on a factory branch.
FX2="$SBX/fx2repo"
git -C "$FX2" init -q -b main 2>/dev/null || { mkdir -p "$FX2"; git -C "$FX2" init -q -b main; }
git -C "$FX2" -c user.email=t@t -c user.name=t commit -q --allow-empty -m base
git -C "$FX2" remote add origin git@gitlab.example.com:alice/fx2repo.git
$J init TEST-5 >/dev/null 2>&1
git -C "$FX2" worktree add -q -b factory/TEST-5 "$JOBS_DIR/TEST-5/worktrees/fx2repo" main
S="$FACTORY_DIR/bin/submit.sh"
DESC="$JOBS_DIR/TEST-5/mr-description.md"
t "submit writes Depends-On trailers back to desc file"
  printf 'My change body.' > "$DESC"
  : > "$GLAB_LOG"
  $S TEST-5 fx2repo "title" "$DESC" --depends-on https://example/dep/1 >/dev/null 2>&1
  rc=$?
  grep -q "Depends-On: https://example/dep/1" "$DESC" && grep -q "My change body." "$DESC" \
    && [[ $rc -eq 0 ]] && ok || fail "rc=$rc file: $(cat "$DESC")"
t "glab receives the full description with trailers"
  grep -q -- "--description My change body." "$GLAB_LOG" \
    && grep -q -- "Depends-On: https://example/dep/1" "$GLAB_LOG" \
    && ok || fail "glab got: $(grep -A2 description "$GLAB_LOG")"
t "re-running submit does not duplicate trailers or rewrite the file"
  before_mtime=$(stat -f %m "$DESC")
  sleep 1
  : > "$GLAB_LOG"
  $S TEST-5 fx2repo "title" "$DESC" --depends-on https://example/dep/1 >/dev/null 2>&1
  n=$(grep -c "Depends-On: https://example/dep/1" "$DESC")
  after_mtime=$(stat -f %m "$DESC")
  assert_eq "1" "$n" "trailer count" && assert_eq "$before_mtime" "$after_mtime" "file untouched" \
    && ok || fail "count: $n mtime: $before_mtime -> $after_mtime"
t "prefix-similar trailer URL is not treated as present"
  $S TEST-5 fx2repo "title" "$DESC" --depends-on https://example/dep/12 >/dev/null 2>&1
  n1=$(grep -cx "Depends-On: https://example/dep/1" "$DESC")
  n12=$(grep -cx "Depends-On: https://example/dep/12" "$DESC")
  assert_eq "1" "$n1" "dep/1 count" && assert_eq "1" "$n12" "dep/12 count" && ok || fail "1:$n1 12:$n12"
t "no trailers: desc file untouched, no sibling file"
  printf 'Plain body only.' > "$DESC"
  rm -f "$JOBS_DIR/TEST-5/mr-fx2repo-description.md"
  $S TEST-5 fx2repo "title" "$DESC" >/dev/null 2>&1
  assert_eq "Plain body only." "$(cat "$DESC")" "file content" \
    && assert_no_file "$JOBS_DIR/TEST-5/mr-fx2repo-description.md" && ok || :
t "trailers without desc file land in sibling file"
  rm -f "$JOBS_DIR/TEST-5/mr-fx2repo-description.md"
  : > "$GLAB_LOG"
  $S TEST-5 fx2repo "title" --depends-on https://example/dep/2 >/dev/null 2>&1
  rc=$?
  grep -q "Depends-On: https://example/dep/2" "$JOBS_DIR/TEST-5/mr-fx2repo-description.md" \
    && [[ $rc -eq 0 ]] && ok || fail "rc=$rc sibling: $(ls "$JOBS_DIR/TEST-5")"
t "--depends-on without a value is rejected"
  $S TEST-5 fx2repo "title" "$DESC" --depends-on >/dev/null 2>&1 && fail "should fail" || ok
echo "== submit.sh multi-word description"
export GLAB_ARGS_LOG="$SBX/glab-args.log"
t "multi-word description reaches glab as ONE intact argument"
  printf 'Fix the bug. It splits words — badly!\n\nSecond paragraph.' > "$DESC"
  : > "$GLAB_ARGS_LOG"
  $S TEST-5 fx2repo "a title" "$DESC" >/dev/null 2>&1
  want='<--description><Fix the bug. It splits words — badly!

Second paragraph.>'
  grep -qF "$want" "$GLAB_ARGS_LOG" \
    && ok || fail "glab args: $(cat "$GLAB_ARGS_LOG")"
t "no literal quote fragments leak into glab args"
  printf 'Another multi word body.' > "$DESC"
  : > "$GLAB_ARGS_LOG"
  $S TEST-5 fx2repo "a title" "$DESC" >/dev/null 2>&1
  [[ -s "$GLAB_ARGS_LOG" ]] || fail "glab was not invoked (empty log)"
  grep -q '"' "$GLAB_ARGS_LOG" && fail "quotes in args: $(cat "$GLAB_ARGS_LOG")" || ok
echo "== submit.sh GitHub branch (gh path)"
export GH_ARGS_LOG="$SBX/gh-args.log"
FX3="$SBX/fx3repo"
git -C "$FX3" init -q -b main 2>/dev/null || { mkdir -p "$FX3"; git -C "$FX3" init -q -b main; }
git -C "$FX3" -c user.email=t@t -c user.name=t commit -q --allow-empty -m base
git -C "$FX3" remote add origin git@github.com:alice-gh/fx3repo.git
git -C "$FX3" remote add upstream git@github.com:upstream/fx3repo.git
$J init TEST-6 >/dev/null 2>&1
git -C "$FX3" worktree add -q -b factory/TEST-6 "$JOBS_DIR/TEST-6/worktrees/fx3repo" main
t "multi-word body reaches gh as ONE intact argument"
  printf 'GH body with words.\n\nMore here.' > "$JOBS_DIR/TEST-6/mr-description.md"
  : > "$GH_ARGS_LOG"
  $S TEST-6 fx3repo "a title" "$JOBS_DIR/TEST-6/mr-description.md" >/dev/null 2>&1
  want='<--body><GH body with words.

More here.>'
  grep -qF "$want" "$GH_ARGS_LOG" \
    && ok || fail "gh args: $(cat "$GH_ARGS_LOG")"
t "gh --head keeps the full factory/ branch name"
  : > "$GH_ARGS_LOG"
  $S TEST-6 fx3repo "a title" "$JOBS_DIR/TEST-6/mr-description.md" >/dev/null 2>&1
  grep -qF -- "<--head><alice-gh:factory/TEST-6>" "$GH_ARGS_LOG" \
    && ok || fail "gh args: $(cat "$GH_ARGS_LOG")"
rm -f "$STUBS/git"

echo "== recheck.sh auto-recheck test-only MR"
R="$FACTORY_DIR/bin/recheck.sh"
$J init TEST-7 >/dev/null 2>&1
# Fixture: a job with a recorded test-only (never-merge) MR.
jq '.repos = [{"name":"testrepo","status":"never-merge-submitted",
               "mr":{"number":82,"state":"opened",
                     "web_url":"https://gitlab.example.com/zuul/testrepo/-/merge_requests/82"}}]
     | .repos += [{"name":"app-jobs","status":"submitted"}]' \
  "$JOBS_DIR/TEST-7/state.json" > "$SBX/s7.json" && mv "$SBX/s7.json" "$JOBS_DIR/TEST-7/state.json"
t "recheck posts one comment on the recorded test-only MR"
  rm -f "$JOBS_DIR/TEST-7/.recheck-stamp"; : > "$GLAB_LOG"
  $R TEST-7 >/dev/null 2>&1
  grep -q -- "mr note 82 --repo zuul/testrepo" "$GLAB_LOG" \
    && [[ -f "$JOBS_DIR/TEST-7/.recheck-stamp" ]] \
    && ok || fail "glab got: $(cat "$GLAB_LOG")"
t "recheck comment is the bare word plus bot attribution"
  grep -q -- '--message recheck' "$GLAB_LOG" \
    && grep -q 'bot-generated' "$GLAB_LOG" \
    && ok || fail "glab got: $(cat "$GLAB_LOG")"
t "second call within the window posts nothing (batch dedup)"
  before=$(grep -c "mr note" "$GLAB_LOG")
  $R TEST-7 >/dev/null 2>&1
  after=$(grep -c "mr note" "$GLAB_LOG")
  assert_eq "$before" "$after" "note count" && ok || fail "$before -> $after"
t "expired window rechecks again"
  printf '0\n' > "$JOBS_DIR/TEST-7/.recheck-stamp"
  $R TEST-7 >/dev/null 2>&1
  (( $(grep -c "mr note" "$GLAB_LOG") > after )) && ok || fail "no new note after expiry"
t "no test-only MR recorded: silent success, no comment"
  rm -f "$JOBS_DIR/TEST-5/.recheck-stamp"; : > "$GLAB_LOG"
  $R TEST-5 >/dev/null 2>&1 && grep -qc "mr note" "$GLAB_LOG" \
    && fail "unexpected note" || ok
t "recheck follows the policy: ask needs --approved, never posts nothing"
  : > "$GLAB_LOG"; rm -f "$JOBS_DIR/TEST-7/.recheck-stamp"
  sed 's/recheck_comment: auto/recheck_comment: ask/' "$FACTORY_CONFIG" > "$SBX/rc-ask.yaml"
  sed 's/recheck_comment: auto/recheck_comment: never/' "$FACTORY_CONFIG" > "$SBX/rc-never.yaml"
  FACTORY_CONFIG="$SBX/rc-ask.yaml" $R TEST-7 >/dev/null 2>&1
  FACTORY_CONFIG="$SBX/rc-never.yaml" $R TEST-7 --approved >/dev/null 2>&1
  quiet=$(grep -c "mr note" "$GLAB_LOG")
  FACTORY_CONFIG="$SBX/rc-ask.yaml" $R TEST-7 --approved >/dev/null 2>&1
  assert_eq "0|1" "$quiet|$(grep -c "mr note" "$GLAB_LOG")" "notes" && ok || :
t "submit.sh triggers the recheck helper"
  # git stub again (removed above) + a worktree for TEST-7's repo.
  cat > "$STUBS/git" <<EOF
#!/usr/bin/env bash
case " \$* " in
  *" push "*) echo "git push (stubbed)"; exit 0 ;;
esac
exec "$REAL_GIT" "\$@"
EOF
  chmod +x "$STUBS/git"
  FX4="$SBX/fx4repo"
  git -C "$FX4" init -q -b main 2>/dev/null || { mkdir -p "$FX4"; git -C "$FX4" init -q -b main; }
  git -C "$FX4" -c user.email=t@t -c user.name=t commit -q --allow-empty -m base
  git -C "$FX4" remote add origin git@gitlab.example.com:alice/fx4repo.git
  git -C "$FX4" worktree add -q -b factory/TEST-7 "$JOBS_DIR/TEST-7/worktrees/fx4repo" main
  rm -f "$JOBS_DIR/TEST-7/.recheck-stamp"; : > "$GLAB_LOG"
  RECHECK_DEDUP_WINDOW=0 "$FACTORY_DIR/bin/submit.sh" TEST-7 fx4repo "a title" >/dev/null 2>&1
  grep -q -- "mr note 82 --repo zuul/testrepo" "$GLAB_LOG" \
    && ok || fail "glab got: $(cat "$GLAB_LOG")"
  rm -f "$STUBS/git"

echo "== check.sh non-voting validation status"
# glab wrapper: answers check.sh's api calls from fixtures, delegates the rest.
STUBS2="$SBX/bin2"; mkdir -p "$STUBS2"
cat > "$STUBS2/glab" <<'EOF'
#!/usr/bin/env bash
if [[ "$1" == "api" ]]; then
  case "$2" in
    *merge_requests/7/notes*) cat "${GLAB_NOTES_JSON:?}"; exit 0 ;;
    *merge_requests/7) cat "${GLAB_MR_JSON:?}"; exit 0 ;;
  esac
fi
exec "${STUBS:?}/glab" "$@"
EOF
chmod +x "$STUBS2/glab"
FX5="$SBX/fx5repo"
git -C "$FX5" init -q -b main 2>/dev/null || { mkdir -p "$FX5"; git -C "$FX5" init -q -b main; }
git -C "$FX5" -c user.email=t@t -c user.name=t commit -q --allow-empty -m base
git -C "$FX5" remote add origin git@gitlab.example.com:alice/fx5repo.git
git -C "$FX5" remote add upstream git@gitlab.example.com:app/fx5repo.git
$J init TEST-8 >/dev/null 2>&1
git -C "$FX5" worktree add -q -b factory/TEST-8 "$JOBS_DIR/TEST-8/worktrees/fx5repo" main
jq '.repos = [{"name":"fx5repo","status":"submitted",
               "mr":{"number":7,"state":"opened",
                     "url":"https://gitlab.example.com/app/fx5repo/-/merge_requests/7"}}]' \
  "$JOBS_DIR/TEST-8/state.json" > "$SBX/s8.json" && mv "$SBX/s8.json" "$JOBS_DIR/TEST-8/state.json"
export GLAB_MR_JSON="$SBX/mr7.json" GLAB_NOTES_JSON="$SBX/notes7.json"
printf '{"state":"open","web_url":"https://gitlab.example.com/app/fx5repo/-/merge_requests/7"}' > "$GLAB_MR_JSON"
mknotes() { # $1..: "name:result" pairs -> zuul bot note (buildset succeeded)
  # Single quotes keep \n literal so the emitted JSON stays valid.
  local body='Build **succeeded** (**check** pipeline / **my-tenant** tenant).\n\nhttps://zuul/host/buildset/abc123'
  local spec name res
  for spec in "$@"; do
    name="${spec%%:*}"; res="${spec##*:}"
    body+='\n- '"$name"' https://zuul/host/build/'"$name"'-build : '"$res"
  done
  printf '[{"author":{"username":"zuul-bot"},"created_at":"2026-12-01T10:00:00Z","body":"%s"}]' "$body"
}
t "SUCCESS buildset with non-voting failures is reported INCOMPLETE"
  mknotes "job-a:FAILURE" "job-b:SKIPPED" "job-c:SUCCESS" > "$GLAB_NOTES_JSON"
  out="$(PATH="$STUBS2:$PATH" "$FACTORY_DIR/bin/check.sh" TEST-8 2>/dev/null)"
  echo "$out" | grep -q "Zuul check: SUCCESS  (validation INCOMPLETE: 2 non-voting jobs failed/skipped)" \
    && ok || fail "report: $(echo "$out" | grep Zuul)"
t "state records the flag and the job names; failed_jobs stays failures-only"
  jq -e '.repos[0].validation_incomplete == true
         and (.repos[0].validation_incomplete_jobs | sort) == ["job-a","job-b"]
         and (.repos[0].zuul[0].failed_jobs | length) == 1' "$JOBS_DIR/TEST-8/state.json" >/dev/null \
    && ok || fail "state: $(jq -c '.repos[0] | {validation_incomplete, validation_incomplete_jobs}' "$JOBS_DIR/TEST-8/state.json")"
t "clean run sets no flag"
  mknotes "job-c:SUCCESS" "job-d:SUCCESS" > "$GLAB_NOTES_JSON"
  PATH="$STUBS2:$PATH" "$FACTORY_DIR/bin/check.sh" TEST-8 >/dev/null 2>&1
  jq -e '.repos[0].validation_incomplete == false
         and (.repos[0].validation_incomplete_jobs | length) == 0' "$JOBS_DIR/TEST-8/state.json" >/dev/null \
    && ok || fail "state: $(jq -c '.repos[0].validation_incomplete' "$JOBS_DIR/TEST-8/state.json")"
t "dashboard serves the validation-incomplete flag and badge"
  # Re-flag TEST-8 (the clean-run test above cleared it), then assert the
  # flag reaches the served JSON — not just the badge code in the page JS.
  mknotes "job-a:FAILURE" "job-b:SKIPPED" > "$GLAB_NOTES_JSON"
  PATH="$STUBS2:$PATH" "$FACTORY_DIR/bin/check.sh" TEST-8 >/dev/null 2>&1
  PORT9=8796
  # (the board refreshes at start, so it sees the same stubbed notes the job was checked with)
  PATH="$STUBS2:$PATH" FACTORY_DIR="$FACTORY_DIR" FACTORY_PORT=$PORT9 JOBS_DIR="$JOBS_DIR" \
    python3 "$FACTORY_DIR/dashboard/server.py" --no-open >/dev/null 2>&1 &
  SRV9=$!
  for i in 1 2 3 4 5 6 7 8 9 10; do curl -s -o /dev/null "http://127.0.0.1:$PORT9/api/jobs" && break; sleep 0.3; done
  sleep 2   # let the first refresh finish before reading
  curl -s "http://127.0.0.1:$PORT9/api/jobs" \
    | jq -e '.jobs[] | select(.ticket == "TEST-8") | .state.repos[] | select(.validation_incomplete == true)' >/dev/null \
    && page_of $PORT9 | grep -q 'validation incomplete' \
    && ok || fail "flag missing from served JSON or page"
  { kill $SRV9 && wait $SRV9; } 2>/dev/null
echo "== config.yaml: setup, import, prefixes"
PY="$FACTORY_DIR/.venv/bin/python"; [[ -x "$PY" ]] || PY=python3
C="$FACTORY_DIR/bin/cfg.sh"
WIZ="$FACTORY_DIR/bin/lib/setup_wizard.py"
FBX="$SBX/factory-env"; mkdir -p "$FBX"
cat > "$FBX/config.yaml" <<'EOF'
label_prefix: "old-factory"
owner_user: alice
jira:
  project: ABC
submission:
  branch_prefix: "old-factory/"
  never_merge_repos: [testrepo]
zuul:
repos:
  - name: app
    path: repos/app
    vcs: gitlab
    origin: "git@gitlab.example.com:alice/app.git"
    upstream: "git@gitlab.example.com:team/app.git"
    fork: true
    flags: []
    checks: [tox -e linters, tox -e docs]
  - name: testrepo
    path: repos/testrepo
    vcs: gitlab
    origin: "git@gitlab.example.com:alice/testrepo.git"
    flags: []
    checks: []
EOF
printf 'FACTORY_GITLAB_PROJECT=alice/imp\n' > "$FBX/.env"
cfg_of() { local f="$1"; shift; FACTORY_CONFIG="$f" "$C" "$@"; }
cfg_values() { # the values every script depends on
  local f="$FBX/config.yaml"
  echo "$(cfg_of $f label done)|$(cfg_of $f branch T-1)|$(cfg_of $f get project.owner)|$(cfg_of $f get tracker.project)|$(cfg_of $f get ci.type)|$(cfg_of $f repos --flag never-merge)|$(cfg_of $f repo app checks | tr '\n' ';')|$(cfg_of $f repo app host)"
}
WANT='old-factory:done|old-factory/T-1|alice|ABC|zuul|testrepo|tox -e linters;tox -e docs;|gitlab.example.com'
t "an older generated config is understood as is"
  assert_eq "$WANT" "$(cfg_values)" "values" && ok || :
t "import converts it, keeps every value and leaves a backup"
  FACTORY_CONFIG="$FBX/config.yaml" "$PY" "$WIZ" import >/dev/null 2>&1
  assert_eq "$WANT" "$(cfg_values)" "values" \
    && assert_eq "alice/imp" "$(cfg_of "$FBX/config.yaml" get factory_issues.repo)" "issues repo" \
    && assert_eq "ask" "$(cfg_of "$FBX/config.yaml" get policy.push)" "push policy" \
    && ls "$FBX"/config.yaml.bak-* >/dev/null && assert_file "$FBX/project.md" && ok || :
t "importing twice changes nothing"
  before=$(cksum < "$FBX/config.yaml")
  FACTORY_CONFIG="$FBX/config.yaml" "$PY" "$WIZ" import >/dev/null 2>&1
  assert_eq "$before" "$(cksum < "$FBX/config.yaml")" "checksum" && ok || :
t "interview with all defaults writes a usable config"
  mkdir -p "$SBX/fresh"; f="$SBX/fresh/config.yaml"
  printf '\n%.0s' $(seq 1 60) | FACTORY_CONFIG="$f" "$PY" "$WIZ" configure >/dev/null 2>&1
  assert_eq "factory:done|factory/T-1|local|ask" \
    "$(cfg_of $f label done)|$(cfg_of $f branch T-1)|$(cfg_of $f get tracker.type)|$(cfg_of $f get policy.push)" "defaults" && ok || :
NOPFX="$SBX/noprefix.yaml"
printf 'prefixes: {label: "", branch: ""}\n' > "$NOPFX"
t "empty prefixes mean no prefix, not the default"
  assert_eq "done|T-1" "$(cfg_of $NOPFX label done)|$(cfg_of $NOPFX branch T-1)" "values" && ok || :
t "without a branch prefix, submit only takes branches the job recorded"
  mkdir -p "$SBX/np"; git -C "$SBX/np" init -q -b main
  git -C "$SBX/np" -c user.email=t@t -c user.name=t commit -q --allow-empty -m base
  git -C "$SBX/np" remote add origin git@gitlab.example.com:a/np.git
  $J init NP-1 >/dev/null 2>&1
  git -C "$SBX/np" worktree add -q -b someones-branch "$JOBS_DIR/NP-1/worktrees/np" main
  : > "$GLAB_LOG"
  out=$(FACTORY_CONFIG="$NOPFX" "$FACTORY_DIR/bin/submit.sh" NP-1 np title 2>&1) \
    && fail "submitted an unrecorded branch" \
    || { [[ "$out" == *"not a factory branch"* && ! -s "$GLAB_LOG" ]] && ok || fail "out: $out"; }
  rm -rf "$JOBS_DIR/NP-1"
t "bootstrap without config.yaml says to run setup"
  mkdir -p "$SBX/nocfg"
  out=$(env -u FACTORY_CONFIG FACTORY_DIR="$SBX/nocfg" "$FACTORY_DIR/bootstrap.sh" 2>&1) \
    && fail "should refuse" \
    || { [[ "$out" == *"run bin/setup.sh"* ]] && ok || fail "out: $out"; }
t "bug.sh files on factory_issues.repo"
  : > "$GLAB_LOG"
  FACTORY_CONFIG="$FBX/config.yaml" $B "t-cfg" "x" >/dev/null 2>&1
  grep -q -- '--repo alice/imp' "$GLAB_LOG" && ok || fail "glab got: $(grep repo "$GLAB_LOG")"
t "bug.sh with factory issues switched off fails without calling glab"
  : > "$GLAB_LOG"; printf "factory_issues: {repo: ''}\n" > "$SBX/engine-off.yaml"
  env -u FACTORY_CONFIG FACTORY_DIR="$SBX/nocfg" FACTORY_ENGINE_CONFIG="$SBX/engine-off.yaml" $B "t-none" "x" >/dev/null 2>&1 \
    && fail "should fail" || { [[ ! -s "$GLAB_LOG" ]] && ok || fail "glab called"; }

t "example config documents tracker.project and is valid"
  assert_eq "PROJ" "$(cfg_of "$FACTORY_DIR/config.yaml.example" get tracker.project)" "key" \
    && assert_eq "docs" "$(cfg_of "$FACTORY_DIR/config.yaml.example" repos --flag context-only)" "flags" && ok || :

echo "== research skill + jira-refine routing"
t "research/ is gitignored"
  ( cd "$FACTORY_DIR" && git check-ignore research/PROJ-9/research.md ) >/dev/null 2>&1 \
    && ok || fail "research/ not ignored"
echo "== agent conduct rules"
FS="$FACTORY_DIR/.claude/skills/factory/SKILL.md"
FB="$FACTORY_DIR/.claude/agents/factory-builder.md"
t "config: project owner documented in the example"
  grep -q '^  owner: ' "$FACTORY_DIR/config.yaml.example" && ok || fail "owner missing from example"

t "dashboard: needs-human in In progress, waiting-for-answers in To do, no Needs me, Failed or Research / Refinement column"
  PORT2=8797
  FACTORY_DIR="$FACTORY_DIR" FACTORY_PORT=$PORT2 JOBS_DIR="$JOBS_DIR" \
    RESEARCH_DIR="$SBX/research" \
    python3 "$FACTORY_DIR/dashboard/server.py" --no-open >/dev/null 2>&1 &
  SPID3=$!
  for i in 1 2 3 4 5 6 7 8 9 10; do curl -s -o /dev/null "http://127.0.0.1:$PORT2/api/jobs" && break; sleep 0.3; done
  page=$(page_of $PORT2)
  grep -q '"progress", *"In progress", *\[.*"needs-human"' <<<"$page" \
    && grep -q '"todo", *"To do", *\[.*"needs-refinement"' <<<"$page" \
    && ! grep -q 'Research / Refinement' <<<"$page" && ! grep -q '"failed", *"Failed"' <<<"$page" \
    && ! grep -q 'needs-me' <<<"$page" \
    && ok || fail "columns: $(echo "$page" | grep -o 'progress[^]]*]' | head -1)"
t "dashboard: activity section renders only the newest event"
  page=$(page_of $PORT2)
  grep -qi 'render only the newest event' <<<"$page" \
    && grep -q 'j.events\[j.events.length - 1\]' <<<"$page" \
    && ! grep -q 'for (const ev of j.events)' <<<"$page" \
    && ok || fail "activity rendering still loops all events"
t "dashboard: grid tracks match the column count"
  # the columns come to the page as JSON in #boot; the grid takes its track count from --ncols
  cols=$(echo "$page" | sed -n 's#.*<script id="boot" type="application/json">\(.*\)</script>.*#\1#p' | jq 'length')
  tracks=$(echo "$page" | grep -o -e '--ncols: [0-9]*' | head -1 | sed 's/.*: //')
  if [ -z "$cols" ] || [ -z "$tracks" ] || ! grep -q 'repeat(var(--ncols), 1fr)' <<<"$page"; then
    fail "could not parse the columns (got '$cols') or --ncols (got '$tracks') from served page"
  else
    assert_eq "$cols" "$tracks" "grid tracks vs columns" && ok || :
  fi
t "dashboard: research_available reflects research.md presence"
  mkdir -p "$SBX/research/TEST-2"
  echo "findings" > "$SBX/research/TEST-2/research.md"
  ra=$(curl -s "http://127.0.0.1:$PORT2/api/jobs" | jq -r '.jobs[] | select(.ticket=="TEST-2") | .research_available')
  rn=$(curl -s "http://127.0.0.1:$PORT2/api/jobs" | jq -r '.jobs[] | select(.ticket=="TEST-1") | .research_available')
  assert_eq "true" "$ra" "TEST-2 research" && assert_eq "false" "$rn" "TEST-1 research" && ok || :
  { kill $SPID3 && wait $SPID3; } 2>/dev/null

echo "== update.sh repo/worktree refresh"
U="$FACTORY_DIR/bin/update.sh"
GCFG="-c user.email=t@t -c user.name=t"
# Bare remotes play upstream/origin; everything runs offline on file paths.
git init -q --bare -b main "$SBX/up.git"
git init -q --bare -b main "$SBX/fork.git"
git init -q --bare -b main "$SBX/plain.git"
git clone -q "$SBX/up.git" "$SBX/seed"
git -C "$SBX/seed" $GCFG commit -q --allow-empty -m base
git -C "$SBX/seed" push -q origin main
# Fork clone: origin = fork.git, upstream = up.git (fork workflow).
git clone -q "$SBX/up.git" "$SBX/forkrepo"
git -C "$SBX/forkrepo" remote remove origin 2>/dev/null || true
git -C "$SBX/forkrepo" remote add origin "$SBX/fork.git"
git -C "$SBX/forkrepo" remote add upstream "$SBX/up.git"
git -C "$SBX/forkrepo" push -q origin main
# Non-fork clone: origin is upstream. Seed a base commit first so the
# clone has a main to update.
git clone -q "$SBX/plain.git" "$SBX/plainseed" 2>/dev/null
git -C "$SBX/plainseed" $GCFG commit -q --allow-empty -m "plain base"
git -C "$SBX/plainseed" push -q origin main
git clone -q "$SBX/plain.git" "$SBX/plainrepo" 2>/dev/null
git -C "$SBX/seed" $GCFG commit -q --allow-empty -m "up change 1"
git -C "$SBX/seed" push -q origin main
git -C "$SBX/plainseed" $GCFG commit -q --allow-empty -m "plain change 1"
git -C "$SBX/plainseed" push -q origin main
t "fork repo: main rebased onto upstream/main and pushed to origin"
  out="$($U "$SBX/forkrepo" 2>&1)"; rc=$?
  up_head="$(git -C "$SBX/up.git" rev-parse main)"
  fork_local="$(git -C "$SBX/forkrepo" rev-parse main)"
  fork_remote="$(git -C "$SBX/fork.git" rev-parse main)"
  [[ $rc -eq 0 ]] && assert_eq "$up_head" "$fork_local" "local main" \
    && assert_eq "$up_head" "$fork_remote" "origin main" \
    && grep -q "OK.*forkrepo.*pushed to origin" <<<"$out" && ok || fail "rc=$rc out: $out"
t "sync_fork never: the fork is updated locally and not pushed"
  git -C "$SBX/seed" $GCFG commit -q --allow-empty -m "up change 2"
  git -C "$SBX/seed" push -q origin main
  before="$(git -C "$SBX/fork.git" rev-parse main)"
  printf 'policy: {sync_fork: never}\n' > "$SBX/nosync.yaml"
  out="$(CONFIG="$SBX/nosync.yaml" $U "$SBX/forkrepo" 2>&1)"
  assert_eq "$(git -C "$SBX/up.git" rev-parse main)" "$(git -C "$SBX/forkrepo" rev-parse main)" "local" \
    && assert_eq "$before" "$(git -C "$SBX/fork.git" rev-parse main)" "fork untouched" && ok || fail "out: $out"
t "non-fork repo: main rebased onto origin/main"
  out="$($U "$SBX/plainrepo" 2>&1)"; rc=$?
  p_head="$(git -C "$SBX/plain.git" rev-parse main)"
  p_local="$(git -C "$SBX/plainrepo" rev-parse main)"
  [[ $rc -eq 0 ]] && assert_eq "$p_head" "$p_local" "local main" \
    && grep -q "OK.*plainrepo" <<<"$out" && ok || fail "rc=$rc out: $out"
t "worktree on factory/* branch is rebased onto refreshed main"
  $J init TEST-7 >/dev/null 2>&1
  git -C "$SBX/forkrepo" worktree add -q -b factory/TEST-7 "$JOBS_DIR/TEST-7/worktrees/forkrepo" main
  git -C "$JOBS_DIR/TEST-7/worktrees/forkrepo" $GCFG commit -q --allow-empty -m "worktree change"
  git -C "$SBX/seed" $GCFG commit -q --allow-empty -m "up change 2"
  git -C "$SBX/seed" push -q origin main
  out="$($U "$SBX/forkrepo" 2>&1)"; rc=$?
  wt="$JOBS_DIR/TEST-7/worktrees/forkrepo"
  has_up2="$(git -C "$wt" merge-base --is-ancestor "$(git -C "$SBX/up.git" rev-parse main)" HEAD && echo yes || echo no)"
  has_wt="$(git -C "$wt" merge-base --is-ancestor "$(git -C "$wt" log -1 --format=%H --grep 'worktree change' HEAD)" HEAD && echo yes || echo no)"
  [[ $rc -eq 0 ]] && assert_eq "yes" "$has_up2" "new main under branch" \
    && assert_eq "yes" "$has_wt" "branch commit kept" \
    && grep -q "OK.*worktree" <<<"$out" && ok || fail "rc=$rc out: $out"
t "conflicted worktree rebase is left in progress and reported"
  $J init TEST-8 >/dev/null 2>&1
  git -C "$SBX/forkrepo" worktree add -q -b factory/TEST-8 "$JOBS_DIR/TEST-8/worktrees/forkrepo" main
  wt8="$JOBS_DIR/TEST-8/worktrees/forkrepo"
  printf 'worktree line\n' > "$wt8/conflicted.txt"
  git -C "$wt8" add conflicted.txt
  git -C "$wt8" $GCFG commit -q -m "worktree touches file"
  # upstream adds the same file with different content -> rebase conflict
  printf 'upstream line\n' > "$SBX/seed/conflicted.txt"
  git -C "$SBX/seed" add conflicted.txt
  git -C "$SBX/seed" $GCFG commit -q -m "upstream touches file"
  git -C "$SBX/seed" push -q origin main
  out="$($U "$SBX/forkrepo" 2>&1)"; rc=$?
  rebase_dir="$(git -C "$wt8" rev-parse --git-path rebase-merge 2>/dev/null || true)"
  [[ $rc -ne 0 ]] && grep -q "CONFLICT worktree" <<<"$out" \
    && [[ -d "$rebase_dir" ]] && ok || fail "rc=$rc out: $out rebase_dir: $rebase_dir"
  git -C "$wt8" rebase --abort 2>/dev/null || true
t "failed fetch is reported and exit is nonzero"
  git init -q --bare -b main "$SBX/gone.git"
  git clone -q "$SBX/gone.git" "$SBX/deadrepo"
  rm -rf "$SBX/gone.git"
  out="$($U "$SBX/deadrepo" 2>&1)"; rc=$?
  [[ $rc -ne 0 ]] && grep -q "FAIL.*deadrepo.*fetch failed" <<<"$out" && ok || fail "rc=$rc out: $out"
t "dashboard: refresh-repos button and endpoint run the sync"
  # The project dir is not reported as a repo; a configured repo never cloned says how to clone it.
  UFBX="$SBX/factory-ufbx"; mkdir -p "$UFBX"
  PORT3=8798
  FACTORY_DIR="$UFBX" FACTORY_PORT=$PORT3 JOBS_DIR="$JOBS_DIR" \
    python3 "$FACTORY_DIR/dashboard/server.py" --no-open >/dev/null 2>&1 &
  UPID=$!
  for i in 1 2 3 4 5 6 7 8 9 10; do curl -s -o /dev/null "http://127.0.0.1:$PORT3/api/jobs" && break; sleep 0.3; done
  resp=$(curl -s -X POST "http://127.0.0.1:$PORT3/api/update-repos")
  page3=$(page_of $PORT3)
  { kill $UPID && wait $UPID; } 2>/dev/null
  echo "$resp" | grep -q '"ok": *true' && ! echo "$resp" | grep -q "factory-ufbx: not a git checkout" \
    && echo "$resp" | grep -q "not cloned yet" \
    && grep -q 'id="update-repos"' "$FACTORY_DIR/dashboard/board/components/Header.mjs" \
    && ok || fail "resp: $resp page has button: $(echo "$page3" | grep -c update-repos)"
t "board: the check buttons check at once, without asking (clicking is the confirmation)"
  ! grep -qE 'confirmModal\((`Check \$\{ticket\}\?`|"Check all jobs)' "$FACTORY_DIR/dashboard/board/legacy.js" \
    && grep -q 'async function requestCheck(ticket) {' "$FACTORY_DIR/dashboard/board/legacy.js" \
    && ok || fail "a check button still asks before checking"

t "board: a decision that worked never shows the server reply as an error (it showed {ok: true})"
  grep -q 'if (!r.ok) showError((await r.text()) || "decision failed");' "$FACTORY_DIR/dashboard/board/legacy.js" \
    && ! grep -q 'if (r.ok && DEC_OPEN) {' "$FACTORY_DIR/dashboard/board/legacy.js" \
    && ok || fail "a successful decision can still raise the error toast"


t "board: the modal zoom (A+ / A-) scales the text inside it, not only the title"
  ! sed -n '/^\.dline {/p;/^\.q \.qt/p;/^\.meta {/p;/^\.pill {/p;/^\.lcard \.meta/p' "$FACTORY_DIR/dashboard/board/style.css" | grep -qE 'font(-size)?: [0-9.]+px' \
    && grep -q '^\.dline { font-size: calc(12.5px \* var(--mz, 1))' "$FACTORY_DIR/dashboard/board/style.css" \
    && ok || fail "text in the modal has a fixed pixel size and ignores the zoom"

t "board: a decision card keeps the line breaks of the text it shows (a comment with a list was one line)"
  grep -q '^\.dline\.desc { white-space: pre-wrap; }' "$FACTORY_DIR/dashboard/board/style.css" \
    && grep -q 'class="dline desc">${esc(d.description' "$FACTORY_DIR/dashboard/board/legacy.js" \
    && ok || fail "the decision text is not shown with its line breaks"

t "dashboard and hub: messages are toasts and questions are our own modal, never alert(), confirm() or prompt()"
  ! grep -rqE '(^|[^A-Za-z.])(alert|confirm|prompt)\(' "$FACTORY_DIR/dashboard/server.py" "$FACTORY_DIR/src/factory/core/hub.py" \
      --include='*.js' --include='*.mjs' --include='*.html' --include='*.py' --exclude-dir=vendor --exclude-dir=__pycache__ \
      "$FACTORY_DIR/dashboard/board" "$FACTORY_DIR/src/factory/core/hub_page" "$FACTORY_DIR/src/factory/core/ui" \
    && grep -q 'export const showError' "$FACTORY_DIR/src/factory/core/ui/components/Toasts.mjs" \
    && ok || fail "a browser dialog (alert, confirm, prompt) is used in the board or hub page"
t "dashboard: every <script> block in the served page parses as JS"
  # Skipped loudly (not failed, not silently passed) when no JS runtime exists.
  if command -v node >/dev/null 2>&1; then
    cat > "$SBX/jscheck.js" <<'JSEOF'
const html = require("fs").readFileSync(0, "utf8");
let bad = 0, n = 0;
for (const m of html.matchAll(/<script>([\s\S]*?)<\/script>/g)) {
  n++;
  try { new Function(m[1]); } catch (e) { console.log("JS ERROR: " + e.message); bad = 1; }
}
if (!n) { console.log("no script blocks found"); bad = 1; }
process.exit(bad);
JSEOF
    err="$(node "$SBX/jscheck.js" <<<"$page3" 2>&1)"
    [[ $? -eq 0 ]] && ok || fail "$err"
  else
    echo " SKIP (node not found — dashboard JS not syntax-checked)"
    TESTS=$((TESTS-1))
  fi
echo "== agent→dashboard notes + auto-start (slice 1)"
D="$FACTORY_DIR/bin/dash.sh"
t "dash.sh note appends a JSONL event for the job"
  $D note TEST-1 "building in worktree" >/dev/null 2>&1
  ev=$(jq -r '.text' "$JOBS_DIR/TEST-1/events.jsonl" 2>/dev/null | tail -1)
  assert_eq "building in worktree" "$ev" "event text" && ok || :
t "dash.sh message appends to the global feed with job attribution"
  $D message --job TEST-1 "spec ready for review" >/dev/null 2>&1
  m=$(jq -r 'select(.job=="TEST-1") | .text' "$JOBS_DIR/.messages.jsonl" 2>/dev/null)
  assert_eq "spec ready for review" "$m" "message text" && ok || :
t "serve.sh ensure starts the dashboard, serves notes/messages, is idempotent"
  PORT4=8799
  FACTORY_DASH_NO_OPEN=1 FACTORY_PORT=$PORT4 JOBS_DIR="$JOBS_DIR" "$FACTORY_DIR/bin/serve.sh" ensure >/dev/null 2>&1
  up=$(curl -s -o /dev/null -w '%{http_code}' "http://127.0.0.1:$PORT4/api/jobs")
  second=$(FACTORY_DASH_NO_OPEN=1 FACTORY_PORT=$PORT4 JOBS_DIR="$JOBS_DIR" "$FACTORY_DIR/bin/serve.sh" ensure 2>&1)
  evapi=$(curl -s "http://127.0.0.1:$PORT4/api/jobs" \
    | jq '[.jobs[] | select(.ticket=="TEST-1") | .events[]?.text] | index("building in worktree") != null')
  msgs=$(curl -s "http://127.0.0.1:$PORT4/api/jobs" | jq -r '.messages[-1].text')
  page4=$(page_of $PORT4)
  kill "$(cat "$FACTORY_DIR/dashboard/server-$PORT4.pid")" 2>/dev/null || true
  assert_eq "200" "$up" "server up" && [[ "$second" == *already* ]] \
    && assert_eq "true" "$evapi" "events in api" \
    && assert_eq "spec ready for review" "$msgs" "messages in api" \
    && ! grep -q 'id="messages"' <<<"$page4" \
    && ok || fail "up=$up second=$second ev=$evapi msgs=$msgs"
t "page JS still parses with the new feed code"
  if command -v node >/dev/null 2>&1; then
    err4="$(node "$SBX/jscheck.js" <<<"$page4" 2>&1)"
    [[ $? -eq 0 ]] && ok || fail "$err4"
  else
    echo " SKIP (node not found)"
    TESTS=$((TESTS-1))
  fi
echo "== /factory stop + browser auto-open"
STOPPORT=8801
t "ensure opens the browser only on fresh start"
  : > "$SBX/opens"
  OPEN_CMD='echo open >>'"$SBX"'/opens'
  FACTORY_DASH_OPEN_CMD="$OPEN_CMD" FACTORY_PORT=$STOPPORT \
    JOBS_DIR="$JOBS_DIR" "$FACTORY_DIR/bin/serve.sh" ensure >/dev/null 2>&1
  FACTORY_DASH_OPEN_CMD="$OPEN_CMD" FACTORY_PORT=$STOPPORT \
    JOBS_DIR="$JOBS_DIR" "$FACTORY_DIR/bin/serve.sh" ensure >/dev/null 2>&1
  nopens=$(wc -l < "$SBX/opens" | tr -d ' ')
  assert_eq "1" "$nopens" "fresh start opens exactly once" && ok || :
t "stop warns about in-flight jobs but still stops the dashboard"
  out=$(FACTORY_PORT=$STOPPORT JOBS_DIR="$JOBS_DIR" \
    "$FACTORY_DIR/bin/serve.sh" stop 2>&1)
  # Port must be closed: curl must fail to connect within 1s.
  if curl -s -o /dev/null --max-time 1 "http://127.0.0.1:$STOPPORT/"; then
    portclosed=1
  else
    portclosed=0
  fi
  # TEST-1 (from the fixtures above) is not phase done → must be named.
  echo "$out" | grep -q "warning: jobs still in flight" \
    && echo "$out" | grep -q "TEST-1" \
    && echo "$out" | grep -q "dashboard stopped" \
    && assert_eq "0" "$portclosed" "port closed" \
    && assert_no_file "$FACTORY_DIR/dashboard/server-$STOPPORT.pid" "pidfile" \
    && ok || fail "out=[$out] portclosed=$portclosed"
t "stop with the dashboard down is a clean no-op"
  out2=$(FACTORY_PORT=$STOPPORT JOBS_DIR="$JOBS_DIR" \
    "$FACTORY_DIR/bin/serve.sh" stop 2>&1); rc=$?
  assert_eq "0" "$rc" "exit code" && [[ "$out2" == *not\ running* ]] \
    && ok || fail "rc=$rc out=[$out2]"
t "factory-stop skill exists and calls factory stop"
  grep -q 'bin/factory stop' "$FACTORY_DIR/.claude/skills/factory-stop/SKILL.md" \
    && ok || fail "factory-stop skill missing stop call"
echo "== approval/decision cards (slice 2b)"
rm -f "$JOBS_DIR/.decisions.json"
t "dash.sh request raises a pending decision with a monotonic id"
  id1=$($D request TEST-1 "push:repo-a" "push the fix to repo-a")
  id2=$($D request TEST-1 "submit-MR:repo-a" "submit MR for repo-a")
  assert_eq "1" "$id1" "first id" && [[ "$id2" -gt "$id1" ]] \
    || fail "ids not distinct/monotonic: $id1 $id2"
  rec=$($D decisions --pending | jq -c --argjson a "$id1" --argjson b "$id2" \
    'map(select(.id == $a or .id == $b))')
  echo "$rec" | jq -e 'length == 2 and all(.status == "pending")' >/dev/null \
    && ok || fail "pending: $rec (ids $id1/$id2)"
t "dash.sh decide approves a pending request"
  $D decide "$id1" approved >/dev/null 2>&1
  st=$($D decisions | jq -r --argjson i "$id1" '.[] | select(.id == $i) | .status')
  assert_eq "approved" "$st" "status" && ok || :
t "dash.sh decide refuses non-pending and unknown ids"
  $D decide "$id1" declined >/dev/null 2>&1 && fail "re-decide succeeded" || \
    ($D decide 999 approved >/dev/null 2>&1 && fail "unknown id accepted" || ok)
t "dash.sh decide rejects bad verdicts"
  $D decide "$id2" maybe >/dev/null 2>&1 && fail "bad verdict accepted" || ok
t "POST /api/decide declines; /api/jobs + page expose decisions"
  PORT6=8802
  FACTORY_DIR="$FACTORY_DIR" FACTORY_PORT=$PORT6 JOBS_DIR="$JOBS_DIR" \
    python3 "$FACTORY_DIR/dashboard/server.py" --no-open >/dev/null 2>&1 &
  SRV6=$!
  for i in 1 2 3 4 5 6 7 8 9 10; do curl -s -o /dev/null "http://127.0.0.1:$PORT6/api/jobs" && break; sleep 0.3; done
  code=$(curl -s -o /dev/null -w '%{http_code}' -X POST "http://127.0.0.1:$PORT6/api/decide/$id2" \
    -d '{"decision":"declined"}')
  bad=$(curl -s -o /dev/null -w '%{http_code}' -X POST "http://127.0.0.1:$PORT6/api/decide/$id2" \
    -d '{"decision":"maybe"}')
  api=$(curl -s "http://127.0.0.1:$PORT6/api/jobs" | jq -r \
    --argjson i "$id2" '.decisions[] | select(.id == $i) | .status')
  page6=$(page_of $PORT6)
  { kill $SRV6 && wait $SRV6; } 2>/dev/null
  assert_eq "200" "$code" "decide post" && assert_eq "400" "$bad" "bad verdict" \
    && assert_eq "declined" "$api" "api status" \
    && grep -q 'Approve' <<<"$page6" && grep -q 'Decline' <<<"$page6" \
    && ok || fail "code=$code bad=$bad api=$api"
t "page JS still parses with the decision UI"
  if command -v node >/dev/null 2>&1; then
    err6="$(node "$SBX/jscheck.js" <<<"$page6" 2>&1)"
    [[ $? -eq 0 ]] && ok || fail "$err6"
  else
    echo " SKIP (node not found)"
    TESTS=$((TESTS-1))
  fi
echo "== decision history (see decisions)"
t "the card has a see-decisions button, not the decision list"
  grep -q "see decisions (" <<<"$page6" \
    && ! grep -q '<b>decisions</b>' <<<"$page6" && ok || fail "card markup"
t "/api/decisions: a push gets its fix report, a declined push its patch, newest first"
  HJ="$JOBS_DIR/HIST-1"; mkdir -p "$HJ/fixes"
  echo '{"phase":"review","repos":[]}' > "$HJ/state.json"
  printf '**Fix ready on repo-a** (`abc1234567`, not pushed).\n\n```diff\ndiff --git a/f.txt b/f.txt\n--- a/f.txt\n+++ b/f.txt\n@@ -1 +1 @@\n-old\n+new\n```\n' \
    > "$HJ/fixes/20261201T100000Z.md"
  printf -- '--- a/g.txt\n+++ b/g.txt\n@@ -1 +1 @@\n-x\n+y\n' > "$HJ/fixes/declined-repo-a-deadbeef.patch"
  hp=$($D request HIST-1 "runner:push:repo-a:abc1234567ff" "push abc1234567")
  hd=$($D request HIST-1 "runner:push:repo-a:deadbeef0000" "push deadbeef")
  $D request OTHER-1 "runner:push:repo-a:abc1234567ff" "someone else's" >/dev/null 2>&1 || true
  $D decide "$hp" approved >/dev/null 2>&1
  $D decide "$hd" declined >/dev/null 2>&1
  PORTH=8831
  FACTORY_DIR="$FACTORY_DIR" FACTORY_PORT=$PORTH JOBS_DIR="$JOBS_DIR" \
    python3 "$FACTORY_DIR/dashboard/server.py" --no-open >/dev/null 2>&1 &
  SRVH=$!
  for i in 1 2 3 4 5 6 7 8 9 10; do curl -s -o /dev/null "http://127.0.0.1:$PORTH/api/jobs" && break; sleep 0.3; done
  hist=$(curl -s "http://127.0.0.1:$PORTH/api/decisions/HIST-1")
  nojob=$(curl -s -o /dev/null -w '%{http_code}' "http://127.0.0.1:$PORTH/api/decisions/NOPE-9")
  dots=$(curl -s -o /dev/null -w '%{http_code}' "http://127.0.0.1:$PORTH/api/decisions/..")
  { kill $SRVH && wait $SRVH; } 2>/dev/null
  echo "$hist" | jq -e --argjson p "$hp" --argjson d "$hd" '
      length == 2 and .[0].id == $d and .[1].id == $p
      and (.[1].report | contains("diff --git"))
      and (.[0].report == null) and (.[0].patch | contains("+y"))' >/dev/null \
    && assert_eq "404" "$nojob" "unknown job" && assert_eq "404" "$dots" "dotdot" \
    && ok || fail "history: $hist (nojob=$nojob dots=$dots)"
  rm -rf "$HJ"
echo "== pack (optional agents and lessons) and the incident ledger"
LIB="$FACTORY_DIR/bin/lib"
pprompt() { # pprompt <config> <agent>: the layered prompt on stdout, messages in $SBX/perr
  FACTORY_CONFIG="$1" FACTORY_PACKS_DIR="$SBX/packs" "$PY" "$LIB/pack.py" prompt "$2" 2>"$SBX/perr"
}
pcfg() { # pcfg <file> <pack setting, YAML>: the suite's config plus a pack
  sed 's/^project: {owner: tester}/project: {owner: tester, name: demo}/' "$FACTORY_CONFIG" > "$1"
  [[ -n "${2:-}" ]] && echo "pack: $2" >> "$1"; return 0
}
t "no pack: every prompt is the built-in file, byte for byte, with no message"
  pcfg "$SBX/pk0.yaml"; bad=""
  for f in "$FACTORY_DIR"/agents/*/prompt.md; do
    n=$(basename "$(dirname "$f")")
    cmp -s <(pprompt "$SBX/pk0.yaml" "$n") "$f" || bad="$bad $n"
  done
  [[ -z "$bad" && ! -s "$SBX/perr" ]] && ok || fail "differs:$bad $(cat "$SBX/perr")"
t "pack layers: the pack agent replaces the built-in, a project override replaces that, lessons come last"
  PK="$SBX/pk"; mkdir -p "$PK/agents/spec" "$PK/agents/fix" "$PK/projects/demo/agents/fix" "$PK/lessons/_shared" "$PK/lessons/demo" "$PK/lessons/other"
  printf 'name: t\nformat: 1\n' > "$PK/pack.yaml"
  echo "PACK SPEC" > "$PK/agents/spec/prompt.md"
  echo "PACK FIX" > "$PK/agents/fix/prompt.md"
  echo "PROJECT FIX" > "$PK/projects/demo/agents/fix/prompt.md"
  echo "shared lesson" > "$PK/lessons/_shared/spec.md"
  echo "project lesson" > "$PK/lessons/demo/spec.md"
  echo "other project lesson" > "$PK/lessons/other/spec.md"
  pcfg "$SBX/pk1.yaml" "$PK"
  spec=$(pprompt "$SBX/pk1.yaml" spec); fix=$(pprompt "$SBX/pk1.yaml" fix); rev=$(pprompt "$SBX/pk1.yaml" review)
  assert_eq "PACK SPEC

## Lessons learned

shared lesson

project lesson" "$spec" "spec" && assert_eq "PROJECT FIX" "$fix" "fix" \
    && assert_eq "$(cat "$FACTORY_DIR/agents/review/prompt.md")" "$rev" "unlisted agent stays built-in" && ok || fail "layers: $spec / $fix"
t "a pack that is missing, has no manifest or is a newer format falls back with one message"
  pcfg "$SBX/pk2.yaml" "$SBX/nowhere"; a=$(pprompt "$SBX/pk2.yaml" spec); ea=$(cat "$SBX/perr")
  mkdir -p "$SBX/nomanifest"; pcfg "$SBX/pk3.yaml" "$SBX/nomanifest"; b=$(pprompt "$SBX/pk3.yaml" spec); eb=$(cat "$SBX/perr")
  mkdir -p "$SBX/future"; printf 'format: 99\n' > "$SBX/future/pack.yaml";
  pcfg "$SBX/pk4.yaml" "$SBX/future"; c=$(pprompt "$SBX/pk4.yaml" spec); ec=$(cat "$SBX/perr")
  want=$(cat "$FACTORY_DIR/agents/spec/prompt.md")
  assert_eq "$want" "$a" "missing" && assert_eq "$want" "$b" "no manifest" && assert_eq "$want" "$c" "future" \
    && [[ "$ea" == "pack: "*"not a directory"* && "$eb" == *"pack.yaml"* && "$ec" == *"format 99"* ]] \
    && ok || fail "msgs: [$ea] [$eb] [$ec]"
t "a remote pack is used only at its pinned ref; sync clones it, and a moved ref needs --yes"
  RP="$SBX/remote-pack"; mkdir -p "$RP/agents/spec"; export GIT_AUTHOR_NAME=t GIT_AUTHOR_EMAIL=t@e GIT_COMMITTER_NAME=t GIT_COMMITTER_EMAIL=t@e
  printf 'name: r\nformat: 1\n' > "$RP/pack.yaml"; echo "REMOTE ONE" > "$RP/agents/spec/prompt.md"
  git -C "$RP" init -q -b main && git -C "$RP" add -A && git -C "$RP" commit -qm one && git -C "$RP" tag v1
  pcfg "$SBX/pk5.yaml" "{url: $RP, ref: v1}"
  before=$(pprompt "$SBX/pk5.yaml" spec); eb=$(cat "$SBX/perr")
  FACTORY_CONFIG="$SBX/pk5.yaml" FACTORY_PACKS_DIR="$SBX/packs" "$PY" "$LIB/pack.py" sync >/dev/null 2>&1
  after=$(pprompt "$SBX/pk5.yaml" spec)
  echo "REMOTE TWO" > "$RP/agents/spec/prompt.md"; git -C "$RP" commit -qam two && git -C "$RP" tag -f v2 >/dev/null
  pcfg "$SBX/pk6.yaml" "{url: $RP, ref: v2}"; cp -r "$SBX/packs" "$SBX/packs-keep"
  stale=$(pprompt "$SBX/pk6.yaml" spec); es=$(cat "$SBX/perr")
  FACTORY_CONFIG="$SBX/pk6.yaml" FACTORY_PACKS_DIR="$SBX/packs" "$PY" "$LIB/pack.py" sync >/dev/null 2>&1 \
    && fail "a moved ref synced without --yes"
  FACTORY_CONFIG="$SBX/pk6.yaml" FACTORY_PACKS_DIR="$SBX/packs" "$PY" "$LIB/pack.py" sync --yes >/dev/null 2>&1
  moved=$(pprompt "$SBX/pk6.yaml" spec)
  want=$(cat "$FACTORY_DIR/agents/spec/prompt.md")
  assert_eq "$want" "$before" "before sync" && [[ "$eb" == *"sync"* ]] && assert_eq "REMOTE ONE" "$after" "after sync" \
    && assert_eq "$want" "$stale" "stale checkout" && [[ "$es" == *"pinned ref"* ]] \
    && assert_eq "REMOTE TWO" "$moved" "after --yes" && ok || fail "[$before] [$after] [$stale] [$moved]"
t "pack.sh init makes a private local pack: git repo, manifest, no remote, usable at once"
  FACTORY_CONFIG="$FACTORY_CONFIG" "$FACTORY_DIR/bin/pack.sh" init "$SBX/mine" >/dev/null 2>&1
  pcfg "$SBX/pk7.yaml" "$SBX/mine"; out=$(pprompt "$SBX/pk7.yaml" spec)
  [[ -d "$SBX/mine/.git" && -f "$SBX/mine/pack.yaml" && -z "$(git -C "$SBX/mine" remote)" ]] \
    && assert_eq "$(cat "$FACTORY_DIR/agents/spec/prompt.md")" "$out" "prompt" && [[ ! -s "$SBX/perr" ]] \
    && ! "$FACTORY_DIR/bin/pack.sh" init "$SBX/mine" >/dev/null 2>&1 && ok || fail "init"
t "incident ledger: a declined decision is recorded with its note and the agent it is about"
  rm -f "$JOBS_DIR/.incidents.jsonl"
  did=$($D request TEST-1 "runner:push:repo-a:abc123" "push abc123")
  $D decide "$did" declined "the commit only changed the message" >/dev/null 2>&1
  did2=$($D request TEST-1 "runner:fix:repo-a:s:0" "fix it")
  $D decide "$did2" approved >/dev/null 2>&1
  jq -es 'length == 1 and .[0].signal == "declined" and .[0].agent == "fix" and .[0].ticket == "TEST-1"
          and (.[0].evidence | contains("only changed the message")) and (.[0].id | length > 8)' \
    "$JOBS_DIR/.incidents.jsonl" >/dev/null && ok || fail "ledger: $(cat "$JOBS_DIR/.incidents.jsonl" 2>&1 | head -c 400)"
t "incident ledger: dismissing a step that stopped with an error is recorded; one without is not"
  mkdir -p "$JOBS_DIR/INC-1"; echo '{"phase":"review","repos":[]}' > "$JOBS_DIR/INC-1/state.json"
  echo '{"fix:r:1:0":{"kind":"fix","value":"r","status":"stopped","error":"push rejected by the forge"},
        "push:r:abc":{"kind":"push","value":"r","status":"stopped"}}' > "$JOBS_DIR/INC-1/actions.json"
  (cd "$LIB" && "$PY" -c '
import actions, os
from pathlib import Path
j = Path(os.environ["JOBS_DIR"]) / "INC-1"
assert actions.dismiss(j, "fix:r:1:0") and actions.dismiss(j, "push:r:abc")')
  jq -es 'map(select(.ticket == "INC-1")) | length == 1 and .[0].signal == "dismissed" and .[0].agent == "fix"
          and .[0].step == "fix:r:1:0" and (.[0].evidence | contains("rejected by the forge"))' \
    "$JOBS_DIR/.incidents.jsonl" >/dev/null && ok || fail "ledger: $(cat "$JOBS_DIR/.incidents.jsonl" | head -c 600)"
t "incident ledger: recording never raises, even when the ledger cannot be written"
  (cd "$LIB" && "$PY" -c '
import incidents
assert incidents.record("/proc/none/x", "T-1", "fix", "declined", "e") is None
assert incidents.record("/dev/null/x", "T-1", "fix", "declined", "e") is None') && ok || fail "raised"
rm -rf "$JOBS_DIR/INC-1"
t "pack review fixes: a blank prompt file is skipped, format must be a positive integer, odd urls refused"
  BP="$SBX/blank"; mkdir -p "$BP/agents/spec"; printf 'format: 1\n' > "$BP/pack.yaml"; printf '  \n' > "$BP/agents/spec/prompt.md"
  pcfg "$SBX/pk8.yaml" "$BP"; blank=$(pprompt "$SBX/pk8.yaml" spec); eb=$(cat "$SBX/perr")
  mkdir -p "$SBX/boolfmt"; printf 'format: true\n' > "$SBX/boolfmt/pack.yaml"; pcfg "$SBX/pk9.yaml" "$SBX/boolfmt"
  bf=$(pprompt "$SBX/pk9.yaml" spec); ebf=$(cat "$SBX/perr")
  pcfg "$SBX/pk10.yaml" "{url: '--upload-pack=x', ref: v1}"
  FACTORY_CONFIG="$SBX/pk10.yaml" "$PY" "$LIB/pack.py" sync >/dev/null 2>"$SBX/perr2"
  want=$(cat "$FACTORY_DIR/agents/spec/prompt.md")
  assert_eq "$want" "$blank" "blank" && [[ "$eb" == *"is empty"* ]] && assert_eq "$want" "$bf" "bool format" \
    && [[ "$ebf" == *"positive integer"* ]] && grep -q "not a git remote" "$SBX/perr2" && ok || fail "[$eb] [$ebf] $(cat "$SBX/perr2")"
t "lessons: proposals are validated and de-duplicated; a rejected one is never proposed again"
  rm -f "$JOBS_DIR/.lessons.json"
  got=$("$PY" - "$LIB" <<'PYX'
import sys, json; sys.path.insert(0, sys.argv[1]); import lessons
a = lessons.add([{"agent":"fix","kind":"prompt","scope":"project","rule":"Name the file."},
                 {"agent":"nope","rule":"x"}, {"agent":"fix","rule":""}, {"agent":"fix","rule":"y"*500},
                 {"agent":"fix","kind":"prompt","scope":"project","rule":"name the  FILE!"}, "junk"])
lessons.reject("L1")
b = lessons.add([{"agent":"fix","rule":"Name the file."}])
print(json.dumps([a, b, [p["status"] for p in lessons.load()]], separators=(",", ":")))
PYX
)
  assert_eq '[1,0,["rejected"]]' "$got" "add" && ok || :
t "lessons: approving writes the pack, the prompt carries it, a repeat is merged, a guard cannot be approved"
  rm -f "$JOBS_DIR/.lessons.json"; "$FACTORY_DIR/bin/pack.sh" init "$SBX/lp" >/dev/null 2>&1
  pcfg "$SBX/lp1.yaml" "$SBX/lp"
  got=$(FACTORY_CONFIG="$SBX/lp1.yaml" "$PY" - "$LIB" <<'PYX'
import sys, json; sys.path.insert(0, sys.argv[1]); import lessons, config
cfg = config.load()
lessons.add([{"agent":"spec","kind":"prompt","scope":"project","rule":"Ask before assuming."},
             {"agent":"spec","kind":"prompt","scope":"global","rule":"Quote the ticket."},
             {"agent":"fix","kind":"guard","scope":"project","rule":"Always run the checks."},
             {"agent":"spec","kind":"prompt","scope":"project","rule":"Ask before assuming a repo!"}])
a = lessons.approve("L1", "Ask before assuming a repo.", cfg)
b = lessons.approve("L2", None, cfg)
try: lessons.approve("L3", None, cfg)
except ValueError as e: g = str(e)[:18]
c = lessons.approve("L4", None, cfg)
print(json.dumps([a["status"], a["final_rule"], b["status"], g, c["merged"]], separators=(",", ":")))
PYX
)
  assert_eq '["approved","Ask before assuming a repo.","approved","a guard is code, n",true]' "$got" "approve" \
    && grep -qx -- '- Ask before assuming a repo. <!-- lesson:L1 -->' "$SBX/lp/lessons/demo/spec.md" \
    && [[ "$(wc -l < "$SBX/lp/lessons/demo/spec.md")" -eq 1 ]] \
    && assert_eq "# Spec" "$(pprompt "$SBX/lp1.yaml" spec | head -1)" "base first" \
    && pprompt "$SBX/lp1.yaml" spec | awk '/Lessons learned/{f=1} f' | grep -n "Quote the ticket\|Ask before assuming a repo" | paste -sd' ' - | grep -q "Quote.*Ask" \
    && ok || fail "got: $got"
t "lessons: commit ask leaves the change for the owner, auto commits it, never refuses"
  uncommitted=$(git -C "$SBX/lp" status --porcelain lessons | wc -l | tr -d ' ')
  FACTORY_CONFIG="$SBX/lp1.yaml" "$PY" -c "
import sys; sys.path.insert(0, '$LIB'); import lessons, config; lessons.commit_pack(config.load(), 'lessons test')"
  after=$(git -C "$SBX/lp" status --porcelain lessons | wc -l | tr -d ' ')
  "$FACTORY_DIR/bin/pack.sh" init "$SBX/lpa" >/dev/null 2>&1; "$FACTORY_DIR/bin/pack.sh" init "$SBX/lpn" >/dev/null 2>&1
  pcfg "$SBX/lpa.yaml" "{path: $SBX/lpa, commit: auto}"; pcfg "$SBX/lpn.yaml" "{path: $SBX/lpn, commit: never}"
  got=$(JOBS_DIR="$SBX/jobs-c" FACTORY_CONFIG="$SBX/lpa.yaml" "$PY" - "$LIB" "$SBX/lpn.yaml" <<'PYX'
import sys, os, json; sys.path.insert(0, sys.argv[1]); import lessons, config
cfg = config.load()
lessons.add([{"agent":"fix","rule":"Say what changed."}])
r = lessons.approve("L1", None, cfg)
os.environ["FACTORY_CONFIG"] = sys.argv[2]
try: lessons.commit_pack(config.load()); never = "committed"
except ValueError as e: never = str(e)[:19]
print(json.dumps([r["committed"], never], separators=(",", ":")))
PYX
)
  assert_eq "true" "$([[ $uncommitted -gt 0 ]] && echo true)" "ask left it" && assert_eq "0" "$after" "commit_pack" \
    && assert_eq '[true,"this pack is set to"]' "$got" "auto/never" \
    && assert_eq "lesson L1: fix" "$(git -C "$SBX/lpa" log -1 --format=%s)" "auto message" && ok || fail "$got"
t "lessons: no pack, a remote pack and a too-big lessons file are refused with a reason"
  pcfg "$SBX/lp0.yaml"
  got=$(JOBS_DIR="$SBX/jobs-r" FACTORY_CONFIG="$SBX/lp0.yaml" "$PY" - "$LIB" "$SBX" <<'PYX'
import sys, os, json; sys.path.insert(0, sys.argv[1]); import lessons, config
lessons.add([{"agent":"fix","rule":"One."}, {"agent":"fix","rule":"Two."}])
def why(cfg, i):
    try: lessons.approve(i, None, cfg); return "approved"
    except ValueError as e: return str(e)[:14]
a = why(config.load(), "L1")
os.environ["FACTORY_CONFIG"] = sys.argv[2] + "/pk5.yaml"
b = why(config.load(), "L1")
os.environ["FACTORY_CONFIG"] = sys.argv[2] + "/lp1.yaml"
big = os.path.join(sys.argv[2], "lp/lessons/demo/fix.md"); os.makedirs(os.path.dirname(big), exist_ok=True)
open(big, "w").write("- " + "x" * 5998 + "\n")
c = why(config.load(), "L2")
print(json.dumps([a, b, c], separators=(",", ":")))
PYX
)
  assert_eq '["no pack is con","this pack is a","fix.md would p"]' "$got" "reasons" && ok || :
rm -f "$SBX/lp/lessons/demo/fix.md"
t "dashboard: /api/lessons lists proposals; approve, reject and bad ids behave; the page has the Lessons button"
  rm -f "$SBX/jobs-d"/.lessons.json; mkdir -p "$SBX/jobs-d"
  JOBS_DIR="$SBX/jobs-d" "$PY" -c "
import sys; sys.path.insert(0, '$LIB'); import lessons
lessons.add([{'agent':'triage','rule':'Say which logs are missing.'},{'agent':'spec','rule':'List what is out of scope.'}])"
  PORTL=8832; FACTORY_PORT=$PORTL JOBS_DIR="$SBX/jobs-d" FACTORY_CONFIG="$SBX/lp1.yaml" "$PY" "$FACTORY_DIR/dashboard/server.py" --no-open >/dev/null 2>&1 &
  SRVL=$!
  for i in 1 2 3 4 5 6 7 8 9 10; do curl -s -o /dev/null "http://127.0.0.1:$PORTL/api/jobs" && break; sleep 0.3; done
  st=$(curl -s "http://127.0.0.1:$PORTL/api/lessons"); np=$(curl -s "http://127.0.0.1:$PORTL/api/jobs" | jq -r .lessons_pending)
  ca=$(curl -s -o /dev/null -w '%{http_code}' -X POST -d '{"rule":"List what is out of scope, briefly."}' "http://127.0.0.1:$PORTL/api/lessons/L2/approve")
  cr=$(curl -s -o /dev/null -w '%{http_code}' -X POST -d '{}' "http://127.0.0.1:$PORTL/api/lessons/L1/reject")
  cr2=$(curl -s -o /dev/null -w '%{http_code}' -X POST -d '{}' "http://127.0.0.1:$PORTL/api/lessons/L1/reject")
  c404=$(curl -s -o /dev/null -w '%{http_code}' -X POST -d '{}' "http://127.0.0.1:$PORTL/api/lessons/L99/reject")
  cbad=$(curl -s -o /dev/null -w '%{http_code}' -X POST -d '{}' "http://127.0.0.1:$PORTL/api/lessons/x/reject")
  pg=$(page_of $PORTL)
  { kill $SRVL && wait $SRVL; } 2>/dev/null
  echo "$st" | jq -e '.pending == 2 and .pack.writable == true and .pack.commit == "ask" and (.proposals[0].id == "L2")' >/dev/null \
    && assert_eq "2" "$np" "badge count" && assert_eq "200 200 400 404" "$ca $cr $cr2 $c404" "codes" \
    && [[ "$cbad" != 200 ]] && grep -q "List what is out of scope, briefly" "$SBX/lp/lessons/demo/spec.md" \
    && grep -q 'id="lessons-btn"' "$FACTORY_DIR/dashboard/board/components/Header.mjs" && ok || fail "st=$st np=$np codes=$ca $cr $cr2 $c404 $cbad"
t "lessons: recurrence compares the time after approval with the same time before; expiry is a review date"
  got=$("$PY" - "$LIB" <<'PYX'
import sys, json, calendar, time; sys.path.insert(0, sys.argv[1]); import lessons
t0 = calendar.timegm((2026, 3, 1, 0, 0, 0))
iso = lambda d: time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(t0 + d * 86400))
ledger = [{"id": "a", "ts": iso(-9), "agent": "fix", "signal": "no-edit"},
          {"id": "b", "ts": iso(-8), "agent": "fix", "signal": "no-edit"},
          {"id": "c", "ts": iso(-3), "agent": "fix", "signal": "no-edit"},
          {"id": "d", "ts": iso(-2), "agent": "fix", "signal": "declined"},   # other signal: not counted
          {"id": "e", "ts": iso(1), "agent": "fix", "signal": "no-edit"},
          {"id": "f", "ts": iso(2), "agent": "spec", "signal": "no-edit"},    # other agent: not counted
          {"id": "g", "ts": iso(3), "agent": "fix", "signal": "no-edit"}]
p = {"agent": "fix", "incidents": ["a"], "decided_at": iso(0), "expires_at": iso(90)}
helped = lessons.stats(p, ledger, t0 + 10 * 86400)          # 2 after, 3 in the 10 days before (a, b, c)
worse = lessons.stats(p, ledger[:1] + ledger[4:], t0 + 10 * 86400)   # 2 after, 1 before
late = lessons.stats(p, ledger, t0 + 91 * 86400)
print(json.dumps([[helped["since"], helped["before"], helped["not_helping"]],
                  [worse["since"], worse["before"], worse["not_helping"]],
                  [helped["expired"], helped["days_left"], late["expired"]]], separators=(",", ":")))
PYX
)
  assert_eq '[[2,3,false],[2,1,true],[false,80,true]]' "$got" "stats" && ok || :
t "lessons: revoke removes the line (and a merged twin), the prompt stops carrying it, keep renews the review date"
  mkdir -p "$SBX/jobs-s"; rm -f "$SBX/jobs-s"/.lessons.json; "$FACTORY_DIR/bin/pack.sh" init "$SBX/lr" >/dev/null 2>&1
  pcfg "$SBX/lr1.yaml" "$SBX/lr"
  got=$(JOBS_DIR="$SBX/jobs-s" FACTORY_CONFIG="$SBX/lr1.yaml" "$PY" - "$LIB" <<'PYX'
import sys, json; sys.path.insert(0, sys.argv[1]); import lessons, config
cfg = config.load()
lessons.add([{"agent":"spec","rule":"Keep it short."}, {"agent":"spec","rule":"Cite the ticket."}, {"agent":"spec","rule":"Be brief."}])
lessons.approve("L1", None, cfg); lessons.approve("L2", None, cfg)
lessons.approve("L3", "keep it short!", cfg)   # edited into the same rule: merged into L1's line
old = lessons.load()[1]["expires_at"]
import time; time.sleep(1.1)
lessons.renew("L2", cfg)
renewed = lessons.load()[1]["expires_at"] > old
r = lessons.revoke("L1", cfg)
try: lessons.revoke("L1", cfg); again = "revoked twice"
except ValueError as e: again = "refused"
print(json.dumps([r["status"], [p["status"] for p in lessons.load()], renewed, again], separators=(",", ":")))
PYX
)
  assert_eq '["revoked",["revoked","approved","revoked"],true,"refused"]' "$got" "revoke" \
    && ! grep -q "Keep it short" "$SBX/lr/lessons/demo/spec.md" && grep -q "Cite the ticket" "$SBX/lr/lessons/demo/spec.md" \
    && ! pprompt "$SBX/lr1.yaml" spec | grep -q "Keep it short" && pprompt "$SBX/lr1.yaml" spec | grep -q "Cite the ticket" && ok || fail "got: $got"
t "dashboard: /api/lessons carries recurrence for active lessons and the incident list; revoke and keep over HTTP"
  JOBS_DIR="$SBX/jobs-s" "$PY" -c "
import sys, json; sys.path.insert(0, '$LIB'); import incidents
incidents.record('$SBX/jobs-s', 'T-1', 'spec', 'declined', 'too long')"
  PORTM=8833; FACTORY_PORT=$PORTM JOBS_DIR="$SBX/jobs-s" FACTORY_CONFIG="$SBX/lr1.yaml" "$PY" "$FACTORY_DIR/dashboard/server.py" --no-open >/dev/null 2>&1 &
  SRVM=$!
  for i in 1 2 3 4 5 6 7 8 9 10; do curl -s -o /dev/null "http://127.0.0.1:$PORTM/api/jobs" && break; sleep 0.3; done
  st=$(curl -s "http://127.0.0.1:$PORTM/api/lessons")
  ck=$(curl -s -o /dev/null -w '%{http_code}' -X POST -d '{}' "http://127.0.0.1:$PORTM/api/lessons/L2/renew")
  ck2=$(curl -s -o /dev/null -w '%{http_code}' -X POST -d '{}' "http://127.0.0.1:$PORTM/api/lessons/L3/renew")
  cr=$(curl -s -o /dev/null -w '%{http_code}' -X POST -d '{}' "http://127.0.0.1:$PORTM/api/lessons/L2/revoke")
  { kill $SRVM && wait $SRVM; } 2>/dev/null
  echo "$st" | jq -e '(.proposals[] | select(.id == "L2") | (.since == 1 and .before == 0 and .expired == false and .not_helping == false))
                      and (.incident_list[0].signal == "declined") and .ttl_days == 90' >/dev/null \
    && assert_eq "200 400 200" "$ck $ck2 $cr" "codes" && ! grep -q "Cite the ticket" "$SBX/lr/lessons/demo/spec.md" && ok || fail "st=$st codes=$ck $ck2 $cr"
t "agents: every built-in agent has a valid agent.yaml and a prompt, and none is missing"
  out=$(FACTORY_CONFIG="$SBX/pk0.yaml" "$FACTORY_DIR/bin/pack.sh" agents 2>&1)
  n=$(echo "$out" | grep -c "built-in"); dirs=$(ls -d "$FACTORY_DIR"/agents/*/ | wc -l | tr -d ' ')
  assert_eq "$dirs" "$n" "listed" && ! echo "$out" | grep -q "^problem" && echo "$out" | grep -q "^fix .*edit_files" \
    && echo "$out" | grep -q "^review .*read_only" && ok || fail "$out"
t "agents: a definition is checked (name, description, permissions, output, trigger, inputs)"
  got=$("$PY" - "$LIB" <<'PYX'
import sys, json; sys.path.insert(0, sys.argv[1]); import agentdefs
ok = {"name": "x", "description": "d"}
def bad(raw, name="x", builtin=False):
    try: agentdefs.validate(raw, name, builtin); return "accepted"
    except agentdefs.DefError as e: return str(e)[:12]
out = [agentdefs.validate(ok, "x", False)["permissions"],
       bad({**ok, "name": "y"}), bad({"name": "x"}), bad({**ok, "permissions": "write_all"}),
       bad({**ok, "output": "push"}), bad({**ok, "trigger": {"hook": "engine"}}),
       bad({**ok, "trigger": {"hook": "on-label"}}), bad({**ok, "inputs": ["secrets"]}),
       bad({**ok, "trigger": {"hook": "after-spec"}, "profile": "../x"}), bad("text"),
       agentdefs.validate({**ok, "trigger": {"hook": "engine"}}, "x", True)["trigger"]["hook"]]
print(json.dumps(out, separators=(",", ":")))
PYX
)
  assert_eq '["read_only","name must be","description ","permissions ","output must ","trigger.hook","an on-label ","inputs must ","profile must","agent.yaml m","engine"]' "$got" "validate" && ok || :
t "agents: a pack adds an agent; a built-in keeps its permissions; a bad one is reported, not loaded"
  PA="$SBX/pa"; rm -rf "$PA"; mkdir -p "$PA/agents/lint" "$PA/agents/broken" "$PA/agents/fix" "$PA/agents/spec" "$PA/agents/notes"
  printf 'format: 1\n' > "$PA/pack.yaml"
  printf 'name: lint\ndescription: "Checks style: nothing else."\ntrigger: {hook: after-spec}\ninputs: [spec]\n' > "$PA/agents/lint/agent.yaml"
  echo "LINT PROMPT" > "$PA/agents/lint/prompt.md"
  printf 'name: broken\ndescription: x\npermissions: root\n' > "$PA/agents/broken/agent.yaml"; echo p > "$PA/agents/broken/prompt.md"
  printf 'name: fix\ndescription: "Mine."\npermissions: read_only\ntrigger: {hook: engine}\n' > "$PA/agents/fix/agent.yaml"; echo "MY FIX" > "$PA/agents/fix/prompt.md"
  echo "MY SPEC" > "$PA/agents/spec/prompt.md"   # a prompt-only override: no agent.yaml needed
  echo "just notes" > "$PA/agents/notes/readme.txt"
  pcfg "$SBX/pa1.yaml" "$PA"
  out=$(FACTORY_CONFIG="$SBX/pa1.yaml" "$FACTORY_DIR/bin/pack.sh" agents 2>&1)
  echo "$out" | grep -q "^lint .*pack .*read_only .*report .*after-spec" \
    && echo "$out" | grep -q "^fix .*built-in (prompt from the pack) *edit_files" \
    && echo "$out" | grep -q "^spec .*built-in (prompt from the pack)" \
    && echo "$out" | grep -q "^problem: broken (pack): permissions must be one of" \
    && echo "$out" | grep -q "^problem: fix (pack): its settings differ" \
    && ! echo "$out" | grep -q "^broken " && ! echo "$out" | grep -q "^notes " \
    && assert_eq "LINT PROMPT" "$(pprompt "$SBX/pa1.yaml" lint)" "pack agent prompt" \
    && assert_eq "MY FIX" "$(pprompt "$SBX/pa1.yaml" fix)" "override" && ok || fail "$out"
t "agents: lessons can target a pack agent but not the curator, and the curator is told the names"
  got=$(JOBS_DIR="$SBX/jobs-a" FACTORY_CONFIG="$SBX/pa1.yaml" "$PY" - "$LIB" <<'PYX'
import sys, json; sys.path.insert(0, sys.argv[1]); import lessons, curator, config
cfg = config.load()
a = lessons.add([{"agent": "lint", "rule": "Ignore generated files."}, {"agent": "curator", "rule": "Be kind."},
                 {"agent": "broken", "rule": "Never loaded."}], cfg)
names = lessons.agent_names(cfg)
p = curator.prompt_for(cfg, [{"id": "i1", "ticket": "T", "agent": "lint", "signal": "declined", "evidence": "e"}])
print(json.dumps([a, "lint" in names, "curator" in names, "broken" in names, "lint, " in p or ", lint" in p], separators=(",", ":")))
PYX
)
  assert_eq '[1,true,false,false,true]' "$got" "lesson targets" && ok || :
t "backfill: earlier declines and failed steps become incidents, once; the first look at the ledger does it"
  BF="$SBX/jobs-bf"; mkdir -p "$BF/B-1" "$BF/B-2"
  printf '%s\n' '{"id":1,"ticket":"B-1","action":"runner:fix:app:s:0","description":"fix app","status":"declined","raised_at":"2026-01-01T00:00:00Z","decided_at":"2026-01-01T01:00:00Z","note":"too broad"}' \
    '{"id":2,"ticket":"B-1","action":"runner:push:app:abc","description":"push","status":"approved","raised_at":"2026-01-01T00:00:00Z","decided_at":"2026-01-01T01:00:00Z"}' \
    '{"id":3,"ticket":"B-2","action":"spec:approve","description":"spec","status":"pending","raised_at":"2026-01-01T00:00:00Z","decided_at":null}' > "$BF/.decisions.json"
  echo '{"fix:app:1:0":{"kind":"fix","value":"app","status":"dismissed","error":"checks still fail after 3 attempts"},
        "fix:app:2:0":{"kind":"fix","value":"app","status":"stopped","error":"the builder changed nothing. It said: x"},
        "push:app:z":{"kind":"push","value":"app","status":"failed"},
        "label:y":{"kind":"label","value":"l","status":"done"},
        "comment:c":{"kind":"comment","value":"c","status":"failed","error":"jira 500"}}' > "$BF/B-1/actions.json"
  a=$(JOBS_DIR="$BF" "$PY" "$LIB/incidents.py" backfill); b=$(JOBS_DIR="$BF" "$PY" "$LIB/incidents.py" backfill)
  got=$(jq -rs 'map("\(.agent):\(.signal)") | sort | join(",")' "$BF/.incidents.jsonl")
  JOBS_DIR="$BF" "$PY" -c "
import sys; sys.path.insert(0, '$LIB'); import incidents; incidents.ensure_backfilled('$BF'); incidents.ensure_backfilled('$BF')"
  assert_eq "4 incidents imported" "$a" "first" && assert_eq "0 incidents imported" "$b" "second" \
    && assert_eq "chat:step-failed,fix:checks-failed,fix:declined,fix:no-edit" "$got" "signals" \
    && assert_eq "4" "$(wc -l < "$BF/.incidents.jsonl" | tr -d ' ')" "no duplicates" && [[ -f "$BF/.incidents.backfilled" ]] \
    && jq -es 'map(select(.signal == "declined")) | .[0] | .ts == "2026-01-01T01:00:00Z" and (.evidence | contains("too broad"))' "$BF/.incidents.jsonl" >/dev/null && ok || fail "a=$a b=$b got=$got"
t "page: every button shows it was pressed (busy until its requests finish), actions confirm what they did, lessons are cards"
  pgx=$(page_of $PORT6 2>/dev/null)
  [[ -n "$pgx" ]] || pgx=$(cat "$FACTORY_DIR/dashboard/board/index.html" "$FACTORY_DIR/dashboard/board/style.css" "$FACTORY_DIR/dashboard/board/legacy.js")
  grep -q 'button.busy' <<<"$pgx" && grep -q 'window.fetch = ' <<<"$pgx" && grep -q 'export const flash' "$FACTORY_DIR/src/factory/core/ui/components/Toasts.mjs" \
    && grep -q 'class="lcard' <<<"$pgx" && grep -q "flash(" <<<"$pgx" && ! grep -q 'alert((await r.text()) || "failed")' <<<"$pgx" && ok || fail "markers"
t "review fixes: approve and reject racing never leave a rule in the pack that is recorded as rejected"
  rm -rf "$SBX/rc" "$SBX/jobs-race"; "$FACTORY_DIR/bin/pack.sh" init "$SBX/rc" >/dev/null 2>&1; pcfg "$SBX/rc1.yaml" "$SBX/rc"
  got=$(JOBS_DIR="$SBX/jobs-race" FACTORY_CONFIG="$SBX/rc1.yaml" "$PY" - "$LIB" <<'PYX'
import sys, json, threading; sys.path.insert(0, sys.argv[1]); import lessons, config
cfg = config.load()
lessons.add([{"agent": "spec", "rule": f"Rule number {i} about thing {i}."} for i in range(30)])
def go(fn, *a):
    try: fn(*a)
    except (ValueError, LookupError): pass
ts = []
for p in lessons.load():
    ts += [threading.Thread(target=go, args=(lessons.approve, p["id"], None, cfg)), threading.Thread(target=go, args=(lessons.reject, p["id"]))]
[t.start() for t in ts]; [t.join() for t in ts]
import pathlib, os
pack_file = pathlib.Path(os.environ["FACTORY_CONFIG"]).parent / "rc" / "lessons" / "demo" / "spec.md"
body = pack_file.read_text() if pack_file.is_file() else ""
bad = [p["id"] for p in lessons.load() if (f"lesson:{p['id']} " in body) != (p["status"] == "approved")]
print(json.dumps([bad, sorted({p["status"] for p in lessons.load()})], separators=(",", ":")))
PYX
)
  [[ "$got" == '[[],'* ]] && ok || fail "got: $got"
t "review fixes: a commit that cannot happen is reported, the approval stands, and a plain-directory pack works"
  rm -rf "$SBX/plain" "$SBX/jobs-pl"; mkdir -p "$SBX/plain"; printf 'format: 1\n' > "$SBX/plain/pack.yaml"
  pcfg "$SBX/plain.yaml" "{path: $SBX/plain, commit: auto}"
  got=$(JOBS_DIR="$SBX/jobs-pl" FACTORY_CONFIG="$SBX/plain.yaml" "$PY" - "$LIB" <<'PYX'
import sys, json; sys.path.insert(0, sys.argv[1]); import lessons, config
cfg = config.load()
lessons.add([{"agent": "fix", "rule": "Say what changed."}])
r = lessons.approve("L1", None, cfg)
print(json.dumps([r["status"], r["committed"], bool(r["commit_error"]), lessons.load()[0]["status"]], separators=(",", ":")))
PYX
)
  assert_eq '["approved",false,true,"approved"]' "$got" "reported" && ok || :
t "review fixes: the curator's state keeps every field across writes"
  got=$(JOBS_DIR="$SBX/jobs-cs" "$PY" - "$LIB" <<'PYX'
import sys, json, threading; sys.path.insert(0, sys.argv[1]); import curator
ts = [threading.Thread(target=curator.save, kwargs={f"k{i}": i}) for i in range(20)]
[t.start() for t in ts]; [t.join() for t in ts]
st = curator.state()
print(len(st))
PYX
)
  assert_eq "20" "$got" "all writes kept" && ok || :
t "review fixes: backfill does not repeat what was recorded live, and two first readers do not double it"
  BG="$SBX/jobs-bg"; rm -rf "$BG"; mkdir -p "$BG/B-1"; echo '{"phase":"review","repos":[]}' > "$BG/B-1/state.json"
  did=$(JOBS_DIR="$BG" "$D" request B-1 "runner:push:app:abc" "push abc"); JOBS_DIR="$BG" "$D" decide "$did" declined "no" >/dev/null 2>&1
  did2=$(JOBS_DIR="$BG" "$D" request B-1 "runner:fix:app:s:0" "fix"); JOBS_DIR="$BG" "$D" decide "$did2" declined >/dev/null 2>&1
  rm -f "$BG/.incidents.jsonl"; JOBS_DIR="$BG" "$PY" "$LIB/incidents.py" from-decision "$did"   # live record of the first one only
  ( JOBS_DIR="$BG" "$PY" -c "import sys; sys.path.insert(0, '$LIB'); import incidents; incidents.ensure_backfilled('$BG')" &
    JOBS_DIR="$BG" "$PY" -c "import sys; sys.path.insert(0, '$LIB'); import incidents; incidents.ensure_backfilled('$BG')" & wait )
  assert_eq "2" "$(wc -l < "$BG/.incidents.jsonl" | tr -d ' ')" "one live + one imported, no copies" \
    && assert_eq "1" "$(jq -s 'map(select(.step == "runner:push:app:abc")) | length' "$BG/.incidents.jsonl")" "the live one only" \
    && got=$("$PY" -c "import sys; sys.path.insert(0, '$LIB'); import incidents as i; print(i.agent_of('push:app:x'), i.agent_of('spec:approve'), i.agent_of('runner:reply:x'))") \
    && assert_eq "fix spec fix" "$got" "agent names" && ok || :
t "review fixes: one agent that cannot start does not stop the others; unusable output marks the run failed"
  rm -rf "$SBX/jobs-fr"; mkdir -p "$SBX/jobs-fr/F-1" "$SBX/fr-pack/agents"/{a1,a2,po}
  echo '{"phase":"review","repos":[]}' > "$SBX/jobs-fr/F-1/state.json"; printf 'format: 1\n' > "$SBX/fr-pack/pack.yaml"
  for n in a1 a2; do printf 'name: %s\ndescription: x\ntrigger: {hook: after-spec}\n' $n > "$SBX/fr-pack/agents/$n/agent.yaml"; echo "P" > "$SBX/fr-pack/agents/$n/prompt.md"; done
  printf 'name: po\ndescription: x\noutput: proposal\ntrigger: {hook: manual}\n' > "$SBX/fr-pack/agents/po/agent.yaml"; echo "P" > "$SBX/fr-pack/agents/po/prompt.md"
  pcfg "$SBX/fr.yaml" "$SBX/fr-pack"; echo 'agents: {enabled: [a1, a2]}' >> "$SBX/fr.yaml"
  got=$(JOBS_DIR="$SBX/jobs-fr" FACTORY_CONFIG="$SBX/fr.yaml" "$PY" - "$LIB" <<'PYX'
import sys, json; sys.path.insert(0, sys.argv[1]); import runner, config, useragents
cfg = config.load(); job = runner.JOBS_DIR / "F-1"; started = []
real = runner.subprocess.Popen
def P(cmd, *a, **kw):
    if not str(cmd[0]).endswith("factory"): return real(cmd, *a, **kw)
    if "a1" in cmd: raise OSError("no process")
    started.append(cmd[cmd.index("agent") + 1])
runner.subprocess.Popen = P
runner.fire(cfg, job, "after-spec", "k")
runs = useragents.runs(job)
runner.prepare = lambda cfg, job, req: ("x", {}, None)
runner.run_agent = lambda *a, **k: {"text": "ok"}
def boom(*a, **k): raise KeyError("repo")
runner.propose_fixes = boom
try: runner.run_pack_agent(cfg, job, "po", "manual", None, None); err = "no error"
except runner.RunnerError as e: err = "runner error"
po = [v for k, v in useragents.runs(job).items() if v["agent"] == "po"][0]["status"]
print(json.dumps([started, runs["a1:after-spec:k"]["status"], runs["a2:after-spec:k"]["status"], err, po], separators=(",", ":")))
PYX
)
  assert_eq '[["a2"],"failed","queued","runner error","failed"]' "$got" "fire and failure" \
    && jq -es 'map(select(.agent == "po" and .signal == "run-failed")) | length == 1' "$SBX/jobs-fr/.incidents.jsonl" >/dev/null && ok || fail "$got"
t "review fixes: the board answers only its own page (Host and Origin), so another site cannot drive it"
  PORTH2=8835; FACTORY_PORT=$PORTH2 JOBS_DIR="$SBX/jobs-d" FACTORY_CONFIG="$SBX/lp1.yaml" "$PY" "$FACTORY_DIR/dashboard/server.py" --no-open >/dev/null 2>&1 &
  SRVH2=$!
  for i in 1 2 3 4 5 6 7 8 9 10; do curl -s -o /dev/null "http://127.0.0.1:$PORTH2/api/jobs" && break; sleep 0.3; done
  U="http://127.0.0.1:$PORTH2/api/lessons/L99/reject"
  ok1=$(curl -s -o /dev/null -w '%{http_code}' -X POST -d '{}' "$U")
  ok2=$(curl -s -o /dev/null -w '%{http_code}' -X POST -H "Origin: http://127.0.0.1:$PORTH2" -d '{}' "$U")
  ok3=$(curl -s -o /dev/null -w '%{http_code}' -H "Host: localhost:$PORTH2" "http://127.0.0.1:$PORTH2/api/jobs")
  b1=$(curl -s -o /dev/null -w '%{http_code}' -X POST -H "Origin: http://evil.example" -d '{}' "$U")
  b2=$(curl -s -o /dev/null -w '%{http_code}' -X POST -H "Origin: null" -d '{}' "$U")
  b3=$(curl -s -o /dev/null -w '%{http_code}' -X POST -H "Host: evil.example" -d '{}' "$U")
  b4=$(curl -s -o /dev/null -w '%{http_code}' -H "Host: evil.example:$PORTH2" "http://127.0.0.1:$PORTH2/api/jobs")
  { kill $SRVH2 && wait $SRVH2; } 2>/dev/null
  assert_eq "404 404 200" "$ok1 $ok2 $ok3" "own page and tools" && assert_eq "403 403 403 403" "$b1 $b2 $b3 $b4" "foreign" && ok || :
t "push comment (#38): off by default, its own policy, independent of tracker_comment"
  rm -rf "$SBX/jobs-pc"; mkdir -p "$SBX/jobs-pc/PC-1"; echo '{"phase":"review","repos":[]}' > "$SBX/jobs-pc/PC-1/state.json"
  got=$(JOBS_DIR="$SBX/jobs-pc" "$PY" - "$LIB" <<'PYX'
import sys, json; sys.path.insert(0, sys.argv[1]); import actions, json
from pathlib import Path
job = Path("/dev/null").parent  # placeholder, replaced below
import os
job = Path(os.environ["JOBS_DIR"]) / "PC-1"
def run(policy, n):
    actions.propose({"policy": policy}, job, f"comment:pushed:{n}", "comment", "Pushed a new revision.", policy_key="push_comment")
    return json.loads((job / "actions.json").read_text())[f"comment:pushed:{n}"]["status"]
out = [run({}, "a"), run({"tracker_comment": "auto"}, "b"), run({"push_comment": "ask"}, "c"),
       run({"push_comment": "auto", "tracker_comment": "never"}, "d"), run({"push_comment": "never"}, "e")]
# an ordinary comment still follows tracker_comment
actions.propose({"policy": {"tracker_comment": "auto"}}, job, "comment:other", "comment", "x")
out.append(json.loads((job / "actions.json").read_text())["comment:other"]["status"])
print(json.dumps(out, separators=(",", ":")))
PYX
)
  assert_eq '["skipped","skipped","waiting","approved","skipped","approved"]' "$got" "statuses" \
    && grep -q 'policy_key="push_comment"' "$LIB/actions.py" && grep -q 'push_comment' "$FACTORY_DIR/config.yaml.example" && ok || :
t "declined fix (#39): an identical proposal gets no card; a changed one, another repo or another job does"
  rm -rf "$SBX/jobs-df"; mkdir -p "$SBX/jobs-df/D-1" "$SBX/jobs-df/D-2"
  for j in D-1 D-2; do echo '{"phase":"review","repos":[{"name":"app"},{"name":"lib"}]}' > "$SBX/jobs-df/$j/state.json"; done
  got=$(JOBS_DIR="$SBX/jobs-df" FACTORY_DIR="$FACTORY_DIR" FACTORY_CONFIG="$SBX/pk0.yaml" "$PY" - "$LIB" <<'PYX'
import sys, json, os; sys.path.insert(0, sys.argv[1]); import runner, config, actions
cfg = config.load(); cfg["policy"] = {"auto_fix": "ask"}
job = runner.JOBS_DIR / "D-1"
fix = lambda repo, text, **kw: {"repo": repo, "instructions": text, "summary": "s", **kw}
first = runner.propose_fixes(cfg, job, [fix("app", "Delete the two comment lines.")], "S1")[0][:11]
store = json.loads((job / "actions.json").read_text())
key = next(iter(store)); store[key]["status"] = "declined"; (job / "actions.json").write_text(json.dumps(store))
same = runner.propose_fixes(cfg, job, [fix("app", "Delete  the two\ncomment lines.")], "S2")[0][:15]
changed = runner.propose_fixes(cfg, job, [fix("app", "Delete one comment line.")], "S3")[0][:11]
other_repo = runner.propose_fixes(cfg, job, [fix("lib", "Delete the two comment lines.")], "S4")[0][:11]
other_job = runner.propose_fixes(cfg, job, [fix("app", "Delete the two comment lines.", ticket="D-2")], "S5")[0][:11]
msg_only = runner.propose_fixes(cfg, job, [{"repo": "app", "message": "New subject", "summary": "m"}], "S6")[0][:11]
actions.forget_stopped(job, "fix")
again = runner.propose_fixes(cfg, job, [fix("app", "Delete the two comment lines.")], "S7")[0][:11]
print(json.dumps([first, same, changed, other_repo, other_job, msg_only, again], separators=(",", ":")))
PYX
)
  assert_eq '["proposed on","no card for app","proposed on","proposed on","proposed on","proposed on","proposed on"]' "$got" "twin" && ok || :
echo "== spec viewing + approval on the board"
t "dash.sh decide records a declined-with-note decision"
  idn=$($D request TEST-1 "spec:approve" "approve the spec for TEST-1")
  $D decide "$idn" declined "widen the acceptance criteria" >/dev/null 2>&1
  stn=$($D decisions | jq -r --argjson i "$idn" \
    '.[] | select(.id == $i) | .status')
  ntn=$($D decisions | jq -r --argjson i "$idn" \
    '.[] | select(.id == $i) | .note')
  assert_eq "declined" "$stn" "status" \
    && assert_eq "widen the acceptance criteria" "$ntn" "stored note" \
    && ok || fail "st=$stn note=$ntn"
t "/api/spec serves the spec; 404 for job without one"
  PORT7=8803
  printf '# Spec\n\nDo the thing.\n' > "$JOBS_DIR/TEST-1/spec.md"
  FACTORY_DIR="$FACTORY_DIR" FACTORY_PORT=$PORT7 JOBS_DIR="$JOBS_DIR" \
    python3 "$FACTORY_DIR/dashboard/server.py" --no-open >/dev/null 2>&1 &
  SRV7=$!
  for i in 1 2 3 4 5 6 7 8 9 10; do curl -s -o /dev/null "http://127.0.0.1:$PORT7/api/jobs" && break; sleep 0.3; done
  sp=$(curl -s "http://127.0.0.1:$PORT7/api/spec/TEST-1" | jq -r '.spec')
  nospec=$(curl -s -o /dev/null -w '%{http_code}' "http://127.0.0.1:$PORT7/api/spec/TEST-2")
  nojob=$(curl -s -o /dev/null -w '%{http_code}' "http://127.0.0.1:$PORT7/api/spec/NOPE-9")
  hs=$(curl -s "http://127.0.0.1:$PORT7/api/jobs" | jq -r '.jobs[] | select(.ticket == "TEST-1") | .has_spec')
  assert_eq "# Spec

Do the thing." "$sp" "spec content" \
    && assert_eq "404" "$nospec" "no spec" && assert_eq "404" "$nojob" "no job" \
    && assert_eq "true" "$hs" "has_spec flag" \
    && ok || fail "sp=[$sp] nospec=$nospec nojob=$nojob has_spec=$hs"
t "spec modal + approve/request-changes wiring on the page; POST note round-trip"
  page7=$(page_of $PORT7)
  idn2=$($D request TEST-1 "spec:approve" "approve the revised spec")
  code7=$(curl -s -o /dev/null -w '%{http_code}' -X POST "http://127.0.0.1:$PORT7/api/decide/$idn2" \
    -d '{"decision":"declined","note":"add safety rules"}')
  ntn2=$($D decisions | jq -r --argjson i "$idn2" '.[] | select(.id == $i) | .note')
  { kill $SRV7 && wait $SRV7; } 2>/dev/null
  assert_eq "200" "$code7" "decide-with-note post" \
    && assert_eq "add safety rules" "$ntn2" "note via API" \
    && grep -q 'viewSpec' <<<"$page7" && grep -q 'Approve spec' <<<"$page7" \
    && grep -q 'Request changes' <<<"$page7" \
    && grep -q 'spec:approve' <<<"$page7" \
    && grep -q 'spec approval?' <<<"$page7" \
    && ok || fail "code=$code7 note=$ntn2"
t "spec modal renders markdown and escapes HTML"
  if command -v node >/dev/null 2>&1; then
    PORT8=8804
    FACTORY_DIR="$FACTORY_DIR" FACTORY_PORT=$PORT8 JOBS_DIR="$JOBS_DIR" \
      python3 "$FACTORY_DIR/dashboard/server.py" --no-open >/dev/null 2>&1 &
    SRV8=$!
    for i in 1 2 3 4 5 6 7 8 9 10; do curl -s -o /dev/null "http://127.0.0.1:$PORT8/api/jobs" && break; sleep 0.3; done
    page8=$(page_of $PORT8)
    { kill $SRV8 && wait $SRV8; } 2>/dev/null
    cat > "$SBX/mdcheck.js" <<'JSEOF'
const html = require("fs").readFileSync(0, "utf8");
// the main script is the block that defines md() (the first block is the
// small modal click handler)
const body = [...html.matchAll(/<script>([\s\S]*?)<\/script>/g)]
  .map(m => m[1]).find(b => b.includes("function md"));
// stub the DOM enough for the page script to load
const el = () => ({innerHTML: "", textContent: "", hidden: true, value: "",
  addEventListener() {}, classList: {add() {}, remove() {}}, appendChild() {}});
globalThis.window = {board: {flash() {}, showError() {}, notify() {}, askNotifications() {}, header() {}}};
globalThis.document = {getElementById: id => id === "boot" ? {textContent: "[]"} : el(), querySelectorAll: () => [], querySelector: el,
  addEventListener() {}};
globalThis.setInterval = () => 0;
globalThis.fetch = () => Promise.resolve(
  {ok: true, json: async () => ({jobs: [], messages: [], decisions: [], todo_tickets: []})});
new Function(body)();
// md lives inside the page script's function scope; extract its source
// (plus esc, which it depends on) into a fresh function to test it.
const src = body.slice(body.indexOf("const esc"), body.indexOf("function md")) +
            body.slice(body.indexOf("function md"), body.indexOf("// view the job's spec"));
const md = new Function(src + "; return md;")();
const out = md("# Title\n\n**bold** and <script>alert(1)<\/script>\n\n| a | b |\n|---|---|\n| 1 | 2 |\n\n[link](https://example.com) [bad](javascript:alert(1))\n\n```js\ncode <b>here<\/b>\n```\n\n```diff\n--- a/f.py\n+++ b/f.py\n@@ -1,2 +1,2 @@\n keep\n-old <i>\n+new\n```");
const checks = [
  [/^<h2>Title<\/h2>/, "heading"],
  [/<b>bold<\/b>/, "bold"],
  [/&lt;script&gt;alert\(1\)&lt;\/script&gt;/, "raw HTML escaped"],
  [/<table class="mdtab">/, "table"],
  [/<td>1<\/td>/, "table cell"],
  [/<a href="https:\/\/example\.com" target="_blank" rel="noopener">link<\/a>/, "safe link"],
  [/\[bad\]\(javascript:alert\(1\)\)/, "unsafe URL not linked"],
  [/<pre[^>]*>code &lt;b&gt;here&lt;\/b&gt;<\/pre>/, "fenced code escaped"],
  [/<span>f\.py<\/span>.*\+1<\/span> <span class="d">&minus;1/, "diff file header with counts"],
  [/<tr class="del"><td class="n">2<\/td>.*>old &lt;i&gt;<\/td>/, "diff removed line numbered and escaped"],
  [/<tr class="add"><td class="n"><\/td><td class="n">2<\/td>/, "diff added line numbered"]
];
// the modal title links to the task in the tracker
const grab = (from, to) => body.slice(body.indexOf(from), body.indexOf(to, body.indexOf(from)));
let asked = null;
const setTitle = new Function("window", "let TASK_URL = 'https://j.example/browse/{id}';\n" +
  grab("const esc", "const jsq") + grab("const jiraUrl", "function modalHtml") +
  grab("function setModalTitle", "function showModal") + "; return setModalTitle;")(
  {board: {modal: patch => { asked = patch; }}});
setTitle("ABC-1", " — spec");
checks.push([asked.ticket === "ABC-1" && asked.suffix === " — spec" && asked.url === "https://j.example/browse/ABC-1" ? /^/ : /never/, "the window is given the task's link"]);
setTitle(".project", "project chat");
checks.push([asked.ticket === ".project" && asked.url === "" ? /^/ : /never/, "the project windows are given no link"]);
// approval cards explain what approving does, and escape what the agent wrote
const about = new Function("document", grab("const esc", "const jsq") +
  grab("function aboutHtml", "async function retryStep") + "; return aboutHtml;")({});
const fixCard = about({about: {kind: "fix", value: "app", instructions: "do <b>x</b>", message: "Subj"}});
checks.push([/Nothing is pushed or sent/.test(fixCard) && /do &lt;b&gt;x&lt;\/b&gt;/.test(fixCard) && /New commit message/.test(fixCard) ? /^/ : /never/, "fix card says what it does"]);
const pushCard = about({about: {kind: "push", value: "app", info: {subject: "S", files: " a.yaml | 2 +-", was: "aaaa", now: "bbbb", asked: "q"}}});
checks.push([/replaces the merge request/.test(pushCard) && /<code>aaaa<\/code>/.test(pushCard) && /a\.yaml/.test(pushCard) ? /^/ : /never/, "push card shows shas and files"]);
checks.push([about({}) === "" ? /^/ : /never/, "no card details without info"]);
let bad = 0;
for (const [re, label] of checks) if (!re.test(out)) { console.log("MISSING " + label); bad = 1; }
process.exit(bad);
JSEOF
    err8="$(node "$SBX/mdcheck.js" <<<"$page8" 2>&1)"
    [[ $? -eq 0 ]] && ok || fail "$err8"
  else
    echo " SKIP (node not found)"
    TESTS=$((TESTS-1))
  fi

echo "== Jira todo tickets on the board"
JT="$FACTORY_DIR/bin/jira-todos.sh"
t "jira-todos.sh: missing credentials file fails with a clear message"
  out=$(JIRA_ENV_FILE="$SBX/no-such-env" "$JT" 2>&1) && fail "should fail" \
    || { [[ "$out" == *"no credentials file"* ]] && ok || fail "out: $out"; }
t "jira-todos.sh: normalizes REST output, assigned wins, deduped"
  mkdir -p "$SBX/jiraenv"
  printf 'export JIRA_URL="https://jira.example"\nexport JIRA_USERNAME="u@example.com"\nexport JIRA_PASSWORD="tok"\n' > "$SBX/jiraenv/env"
  # Stub curl: answer each search from a fixture depending on the jql,
  # asserting inline on the request (incl. the -d body) so the JQL
  # itself is pinned to statusCategory.
  cat > "$STUBS/curl" <<'EOF'
#!/usr/bin/env bash
case "$*" in
  *'/rest/api/3/myself'*)
    echo "${JIRA_AUTH_CODE:-200}" ;;
  *'currentUser()'*)
    printf '%s' "$*" | grep -q 'statusCategory' \
      || { echo "assigned JQL missing statusCategory: $*" >&2; exit 1; }
    printf '%s' "$*" | grep -q 'status = ' \
      && { echo "assigned JQL uses literal status: $*" >&2; exit 1; }
    cat "${JIRA_FIXTURE_ASSIGNED:?}" ;;
  *'factory:todo'*)
    cat "${JIRA_FIXTURE_LABELED:?}" ;;
  *) echo "unexpected curl call: $*" >&2; exit 1 ;;
esac
EOF
  chmod +x "$STUBS/curl"
  cat > "$SBX/ja.json" <<'EOF'
{"issues":[
  {"key":"PROJ-2001","fields":{"summary":"assigned one","project":{"key":"PROJ"},"status":{"name":"To Do"}}},
  {"key":"PROJ-2002","fields":{"summary":"assigned two","project":{"key":"PROJ"},"status":{"name":"To Do"}}}
]}
EOF
  cat > "$SBX/jl.json" <<'EOF'
{"issues":[
  {"key":"PROJ-2002","fields":{"summary":"also labeled","project":{"key":"PROJ"},"status":{"name":"In Progress"}}},
  {"key":"OTHER-7","fields":{"summary":"labeled only","project":{"key":"OTHER"},"status":{"name":"To Do"}}}
]}
EOF
  got=$(JIRA_ENV_FILE="$SBX/jiraenv/env" \
        JIRA_FIXTURE_ASSIGNED="$SBX/ja.json" JIRA_FIXTURE_LABELED="$SBX/jl.json" \
        "$JT")
  echo "$got" | jq -e 'length == 3
    and (map(select(.ticket=="PROJ-2002")) | .[0].matched == "assigned")
    and (map(select(.ticket=="OTHER-7")) | .[0].matched == "labeled")
    and all(has("summary") and has("project") and has("status"))' >/dev/null \
    && ok || fail "got: $got"
t "jira-todos.sh: auth probe failure is loud, searches never run"
  cat > "$STUBS/curl" <<'EOF'
#!/usr/bin/env bash
case "$*" in
  *'/rest/api/3/myself'*) echo "401" ;;
  *) echo "BUG: search reached with bad credentials: $*" >&2; exit 1 ;;
esac
EOF
  chmod +x "$STUBS/curl"
  out=$(JIRA_ENV_FILE="$SBX/jiraenv/env" "$JT" 2>&1) && fail "should fail" \
    || { [[ "$out" == *"authentication failed (HTTP 401)"* ]] && ok || fail "out: $out"; }
rm -f "$STUBS/curl"
t "jira-todos.sh: failed run never clobbers an existing todo cache"
  printf '[{"ticket":"OLD-1","summary":"stale","project":"X","status":"New","matched":"labeled"}]\n' > "$SBX/todocache.json"
  cat > "$STUBS/curl" <<'EOF'
#!/usr/bin/env bash
echo "401"
EOF
  chmod +x "$STUBS/curl"
  JIRA_ENV_FILE="$SBX/jiraenv/env" "$JT" --out "$SBX/todocache.json" 2>/dev/null \
    && fail "should fail" || true
  got=$(cat "$SBX/todocache.json")
  assert_eq '[{"ticket":"OLD-1","summary":"stale","project":"X","status":"New","matched":"labeled"}]' \
    "$got" "cache untouched" && ok || fail "got: $got"
rm -f "$STUBS/curl" "$SBX/todocache.json"
t "dashboard: /api/jobs serves cached todo_tickets deduped against jobs"
  cat > "$JOBS_DIR/.jira-todos.json" <<'EOF'
[{"ticket":"TEST-1","summary":"has a job already","project":"PROJ","status":"To Do","matched":"assigned"},
 {"ticket":"NEW-11","summary":"fresh ticket","project":"PROJ","status":"To Do","matched":"labeled"}]
EOF
  PORT7=8803
  FACTORY_DIR="$FACTORY_DIR" FACTORY_PORT=$PORT7 JOBS_DIR="$JOBS_DIR" \
    DASHBOARD_CHECK_INTERVAL=3600 \
    python3 "$FACTORY_DIR/dashboard/server.py" --no-open >/dev/null 2>&1 &
  SRV7=$!
  for i in 1 2 3 4 5 6 7 8 9 10; do curl -s -o /dev/null "http://127.0.0.1:$PORT7/api/jobs" && break; sleep 0.3; done
  tt=$(curl -s "http://127.0.0.1:$PORT7/api/jobs" | jq -c '[.todo_tickets[].ticket]')
  assert_eq '["NEW-11"]' "$tt" "todo list" && ok || fail "got: $tt"
t "dashboard: /api/jira-start creates the job; without a profile it says so"
  code=$(curl -s -o "$SBX/js.out" -w "%{http_code}" -X POST "http://127.0.0.1:$PORT7/api/jira-start/NEW-11")
  phase=$(jq -r '.phase' "$JOBS_DIR/NEW-11/state.json" 2>/dev/null)
  assert_eq "409" "$code" "http" && assert_eq "fetch" "$phase" "phase" \
    && grep -q "created, but not started" "$SBX/js.out" && ok || fail "code=$code phase=$phase"
t "dashboard: /api/jira-start rejects bad keys and unknown tickets"
  bad=$(curl -s -o /dev/null -w "%{http_code}" -X POST "http://127.0.0.1:$PORT7/api/jira-start/not-a-key")
  unk=$(curl -s -o /dev/null -w "%{http_code}" -X POST "http://127.0.0.1:$PORT7/api/jira-start/NOPE-42")
  assert_eq "400" "$bad" "bad key" && assert_eq "400" "$unk" "not in list" && ok \
    || fail "bad=$bad unk=$unk"
t "dashboard: the board refreshes once by itself at start, then only on the timer or the button"
  # A local tracker answers offline: the cache file shows when the board asked.
  JTAFX="$SBX/factory-jta"; mkdir -p "$JTAFX" "$SBX/jta-tasks"
  printf 'tracker: {type: local, dir: "%s"}\n' "$SBX/jta-tasks" > "$SBX/jta.yaml"
  printf '# Task one\n' > "$SBX/jta-tasks/task-one.md"
  PORT8=8804
  FACTORY_DIR="$JTAFX" FACTORY_PORT=$PORT8 JOBS_DIR="$JOBS_DIR" FACTORY_CONFIG="$SBX/jta.yaml" \
    JIRA_TODOS_CACHE="$SBX/jt-cache.json" \
    DASHBOARD_CHECK_INTERVAL=3600 \
    python3 "$FACTORY_DIR/dashboard/server.py" --no-open >/dev/null 2>&1 &
  SRV8=$!
  for i in $(seq 1 40); do curl -s -o /dev/null "http://127.0.0.1:$PORT8/api/jobs" && break; sleep 0.3; done
  first=""; for i in $(seq 1 40); do   # no click: the first refresh lists the task by itself
    first=$(curl -s "http://127.0.0.1:$PORT8/api/jobs" | jq -r 'select(.refresh.running == false and .refresh.by == "timer") | [.todo_tickets[].ticket] | join(",")'); [[ -n "$first" ]] && break; sleep 0.3; done
  m1=$(stat -f %m "$SBX/jt-cache.json" 2>/dev/null || stat -c %Y "$SBX/jt-cache.json" 2>/dev/null)
  sleep 1.2
  curl -s -o /dev/null "http://127.0.0.1:$PORT8/api/jobs"   # polling asks the tracker nothing
  curl -s -o /dev/null "http://127.0.0.1:$PORT8/api/jobs"
  m2=$(stat -f %m "$SBX/jt-cache.json" 2>/dev/null || stat -c %Y "$SBX/jt-cache.json" 2>/dev/null)
  btn=$(curl -s -X POST "http://127.0.0.1:$PORT8/api/refresh" | jq -c '[.ok, .waiting]')
  by=$(curl -s "http://127.0.0.1:$PORT8/api/jobs" | jq -r '.refresh.by')
  page8=$(page_of $PORT8)
  { kill $SRV8 && wait $SRV8; } 2>/dev/null
  assert_eq "task-one" "$first" "listed without a click" \
    && assert_eq "$m1" "$m2" "polling makes no tracker call" \
    && assert_eq "[true,1]" "$btn" "the button still refreshes" \
    && assert_eq "button" "$by" "who asked is kept" \
    && grep -q 'id="refresh-state"' "$FACTORY_DIR/dashboard/board/components/Header.mjs" && grep -q 'refreshText' "$FACTORY_DIR/dashboard/board/components/Header.mjs" \
    && ok || fail "first=$first m1=$m1 m2=$m2 btn=$btn by=$by"
t "dashboard: the todo cache is .todos.json; the old .jira-todos.json is still read when the tracker cannot be asked"
  TCFX="$SBX/factory-tc"; mkdir -p "$TCFX" "$SBX/tc-tasks" "$SBX/tc-jobs" "$SBX/tc-jobs2"
  printf '# New one\n' > "$SBX/tc-tasks/new-one.md"
  echo '[{"ticket":"OLD-1","summary":"s","project":"x","status":"s","matched":"assigned"}]' > "$SBX/tc-jobs/.jira-todos.json"
  # a tracker that cannot answer (no repo set): the refresh writes nothing, the old file is what is shown
  printf 'tracker: {type: github}\nprefixes: {label: factory}\n' > "$SBX/tc-bad.yaml"
  printf 'tracker: {type: local, dir: "%s"}\n' "$SBX/tc-tasks" > "$SBX/tc.yaml"
  PORT9=8806
  FACTORY_DIR="$TCFX" FACTORY_PORT=$PORT9 JOBS_DIR="$SBX/tc-jobs" FACTORY_CONFIG="$SBX/tc-bad.yaml" \
    DASHBOARD_CHECK_INTERVAL=3600 \
    python3 "$FACTORY_DIR/dashboard/server.py" --no-open >/dev/null 2>&1 &
  SRV9=$!
  for i in $(seq 1 40); do curl -s -o /dev/null "http://127.0.0.1:$PORT9/api/jobs" && break; sleep 0.3; done
  sleep 2
  before=$(curl -s "http://127.0.0.1:$PORT9/api/jobs" | jq -c '[.todo_tickets[].ticket]')
  { kill $SRV9 && wait $SRV9; } 2>/dev/null
  PORT9=8807
  FACTORY_DIR="$TCFX" FACTORY_PORT=$PORT9 JOBS_DIR="$SBX/tc-jobs2" FACTORY_CONFIG="$SBX/tc.yaml" \
    DASHBOARD_CHECK_INTERVAL=3600 \
    python3 "$FACTORY_DIR/dashboard/server.py" --no-open >/dev/null 2>&1 &
  SRV9=$!
  for i in $(seq 1 40); do curl -s -o /dev/null "http://127.0.0.1:$PORT9/api/jobs" && break; sleep 0.3; done
  sleep 2
  after=$(curl -s "http://127.0.0.1:$PORT9/api/jobs" | jq -c '[.todo_tickets[].ticket]')
  { kill $SRV9 && wait $SRV9; } 2>/dev/null
  assert_eq '["OLD-1"]' "$before" "old name read" && assert_eq '["new-one"]' "$after" "new name written and read" \
    && [[ -f "$SBX/tc-jobs2/.todos.json" && ! -f "$SBX/tc-jobs2/.jira-todos.json" ]] && ok || fail "before=$before after=$after"
t "dashboard: page renders jira todo cards and drag-to-start JS"
  page7=$(page_of $PORT7)
  grep -q 'export function TodoCard' <<<"$page7" \
    && grep -q '/api/jira-start/' <<<"$page7" \
    && grep -q 'data-jira="1"' <<<"$page7" && grep -q 'DROP_PHASE' <<<"$page7" \
    && ok || fail "page missing jira card code"
t "page JS still parses with the jira card code"
  if command -v node >/dev/null 2>&1; then
    err7="$(node "$SBX/jscheck.js" <<<"$page7" 2>&1)"
    [[ $? -eq 0 ]] && ok || fail "$err7"
  else
    echo " SKIP (node not found)"
    TESTS=$((TESTS-1))
  fi
  { kill $SRV7 && wait $SRV7; } 2>/dev/null
rm -f "$JOBS_DIR/.jira-todos.json"

echo "== RCA flow"
LD="$FACTORY_DIR/bin/log-download.sh"
printf '# a downloader\n' > "$SBX/my-downloader.py"
printf 'ci: {type: zuul, api: "https://zuul.example/api", tenant: t1, log_downloader: "%s"}\n' \
  "$SBX/my-downloader.py" >> "$SBX/ld.yaml"
OLD_FACTORY_CONFIG="$FACTORY_CONFIG"; export FACTORY_CONFIG="$SBX/ld.yaml"
t "log-download.sh: no args / bad args fail with usage"
  out=$("$LD" 2>&1) && fail "should fail" \
    || { [[ "$out" == *"Usage:"* || "$out" == *"log-download.sh <build-id>"* ]] && ok || fail "out: $out"; }
  out=$("$LD" only-one-arg 2>&1) && fail "should fail" || ok
t "log-download.sh: missing kerberos ticket fails with a clear message"
  # Stub klist (failing) and uv (must never run) on PATH.
  cat > "$STUBS/klist" <<'EOF'
#!/usr/bin/env bash
exit 1
EOF
  cat > "$STUBS/uv" <<'EOF'
#!/usr/bin/env bash
echo "BUG: uv ran" >&2; exit 1
EOF
  chmod +x "$STUBS/klist" "$STUBS/uv"
  out=$("$LD" abc123 "$SBX/lddir" 2>&1) && fail "should fail" \
    || { [[ "$out" == *"kerberos"* && ! -d "$SBX/lddir" ]] && ok || fail "out: $out"; }
t "log-download.sh: happy path runs the configured downloader with right argv"
  cat > "$STUBS/klist" <<'EOF'
#!/usr/bin/env bash
exit 0
EOF
  cat > "$STUBS/uv" <<'EOF'
#!/usr/bin/env bash
printf '%s\n' "$@" >> "${UV_LOG:?}"
EOF
  chmod +x "$STUBS/klist" "$STUBS/uv"
  UV_LOG="$SBX/uv.log"; : > "$UV_LOG"
  RCA_API="https://jira.example/zuul/api" RCA_TENANT=testenant UV_LOG="$UV_LOG" \
    "$LD" BLD-1 "$SBX/ldtarget" >/dev/null 2>&1 || fail "script failed"
  uvargs="$(tr '\n' ' ' < "$UV_LOG")"
  [[ "$uvargs" == *"--build-id BLD-1 "* ]] \
    && [[ "$uvargs" == *"--download-dir $SBX/ldtarget "* ]] \
    && [[ "$uvargs" == *"--api https://jira.example/zuul/api "* ]] \
    && [[ "$uvargs" == *"--tenant testenant "* ]] \
    && [[ "$uvargs" == *"$SBX/my-downloader.py "* ]] \
    && [[ "$uvargs" == *"--with requests_kerberos "* ]] \
    && ok || fail "uv argv: $uvargs"
t "log-download.sh: --clean removes the job's rca dir; missing is fine"
  mkdir -p "$JOBS_DIR/TEST-3/rca/BLD-9"; touch "$JOBS_DIR/TEST-3/rca/BLD-9/x.log"
  out=$(JOBS_DIR="$JOBS_DIR" "$LD" --clean TEST-3 2>&1)
  [[ ! -d "$JOBS_DIR/TEST-3/rca" ]] && ok || fail "rca dir still there: $out"
  out=$(JOBS_DIR="$JOBS_DIR" "$LD" --clean TEST-3 2>&1) \
    && [[ "$out" == *"nothing to clean"* ]] && ok || fail "second clean: $out"
t "log-download.sh: --clean rejects path escapes in the ticket"
  out=$(JOBS_DIR="$JOBS_DIR" "$LD" --clean "../.." 2>&1) && fail "should fail" \
    || { [[ "$out" == *"invalid ticket"* ]] && ok || fail "out: $out"; }
  out=$(JOBS_DIR="$JOBS_DIR" "$LD" --clean "a/b" 2>&1) && fail "should fail" \
    || { [[ "$out" == *"invalid ticket"* ]] && ok || fail "out: $out"; }
t "log-download.sh: manifest-less build gets a clear message, other failures pass through"
  cat > "$STUBS/klist" <<'EOF'
#!/usr/bin/env bash
exit 0
EOF
  chmod +x "$STUBS/klist"
  # IndexError signature (NODE_FAILURE build, no zuul_manifest artifact)
  cat > "$STUBS/uv" <<'EOF'
#!/usr/bin/env bash
echo 'Traceback (most recent call last):' >&2
echo 'IndexError: list index out of range' >&2
exit 1
EOF
  chmod +x "$STUBS/uv"
  out=$("$LD" NOLOG-1 "$SBX/nolog" 2>&1) && fail "should fail" \
    || { [[ "$out" == *"no zuul_manifest for build NOLOG-1"* ]] \
         && [[ "$out" == *"nothing to download"* ]] && ok || fail "out: $out"; }
  # A different failure keeps its original output plus the exit line
  cat > "$STUBS/uv" <<'EOF'
#!/usr/bin/env bash
echo "HTTP 401 error. Please run kinit first!" >&2
exit 3
EOF
  chmod +x "$STUBS/uv"
  out=$("$LD" NOLOG-2 "$SBX/nolog" 2>&1); rc=$?
  (( rc == 3 )) && [[ "$out" == *"kinit"* && "$out" == *"downloader failed (exit 3)"* ]] \
    && ok || fail "rc=$rc out: $out"
t "log-download.sh: without a downloader configured it says how to set one"
  printf 'ci: {api: "https://z/api", tenant: t1}\n' > "$SBX/nodl.yaml"
  out=$(FACTORY_CONFIG="$SBX/nodl.yaml" "$LD" b1 "$SBX/nodl" 2>&1) && fail "should fail" \
    || { [[ "$out" == *"set ci.log_downloader"* ]] && ok || fail "out: $out"; }
rm -f "$STUBS/klist" "$STUBS/uv"
export FACTORY_CONFIG="$OLD_FACTORY_CONFIG"
t "dashboard: rca endpoints, badge and buttons"
  # A job with a failed zuul job in state + an existing rca report.
  $J init TEST-5 >/dev/null 2>&1
  t5tmp="$(mktemp)"
  jq '.repos = [{"name":"testrepo","status":"ci-failed","mr":{"number":9,"url":"https://x/mr/9"},
                 "zuul":[{"pipeline":"check","tenant":"t","result":"failure",
                          "buildset_url":"https://zuul/b/BLD-42",
                          "failed_jobs":[{"job":"testjob","url":"https://zuul/j/1","result":"NODE_FAILURE"}]}]}]' \
    "$JOBS_DIR/TEST-5/state.json" > "$t5tmp" && mv "$t5tmp" "$JOBS_DIR/TEST-5/state.json"
  mkdir -p "$JOBS_DIR/TEST-5/rca/BLD-42"
  printf '# RCA\n\nnode allocation failure\n' > "$JOBS_DIR/TEST-5/rca/BLD-42/rca.md"
  PORT8=8804
  FACTORY_DIR="$FACTORY_DIR" FACTORY_PORT=$PORT8 JOBS_DIR="$JOBS_DIR" \
    DASHBOARD_CHECK_INTERVAL=3600 \
    python3 "$FACTORY_DIR/dashboard/server.py" --no-open >/dev/null 2>&1 &
  SRV8=$!
  for i in 1 2 3 4 5 6 7 8 9 10; do curl -s -o /dev/null "http://127.0.0.1:$PORT8/api/jobs" && break; sleep 0.3; done
  # /api/jobs exposes rca info
  ac=$(curl -s "http://127.0.0.1:$PORT8/api/jobs" | jq -c '{rca: [.jobs[] | select(.ticket=="TEST-5") | .rca]}')
  assert_eq '{"rca":[[{"build_id":"BLD-42","has_report":true}]]}' "$ac" "jobs rca info" \
    && ok || fail "got: $ac"
t "dashboard: rca refused without a profile"
  code=$(curl -s -o "$SBX/rca.out" -w "%{http_code}" -X POST "http://127.0.0.1:$PORT8/api/rca/TEST-5" \
    -d '{"job":"testjob"}')
  assert_eq "409" "$code" "http" && grep -q "no profile configured" "$SBX/rca.out" \
    && ok || fail "body: $(cat "$SBX/rca.out")"
t "dashboard: GET /api/rca serves the newest report"
  rep=$(curl -s "http://127.0.0.1:$PORT8/api/rca/TEST-5" | jq -r '.report')
  [[ "$rep" == *"node allocation failure"* ]] && ok || fail "report: $rep"
  code=$(curl -s -o /dev/null -w "%{http_code}" "http://127.0.0.1:$PORT8/api/rca/TEST-4")
  [[ -f "$JOBS_DIR/TEST-4/state.json" ]] \
    && assert_eq "404" "$code" "no-report http" && ok || fail "code=$code (TEST-4 missing?)"
t "dashboard: page renders the RCA button, badge and delete button"
  page8=$(page_of $PORT8)
  grep -q 'requestRca' <<<"$page8" \
    && grep -q 'viewRca' <<<"$page8" \
    && grep -q 'cleanRca' <<<"$page8" \
    && grep -q 'RCA ✓' <<<"$page8" \
    && grep -q '/api/rca-clean/' <<<"$page8" \
    && grep -q 'jsq' <<<"$page8" \
    && ok || fail "page missing RCA code"
t "page JS still parses with the RCA code"
  if command -v node >/dev/null 2>&1; then
    err8="$(node "$SBX/jscheck.js" <<<"$page8" 2>&1)"
    [[ $? -eq 0 ]] && ok || fail "$err8"
  else
    echo " SKIP (node not found)"
    TESTS=$((TESTS-1))
  fi
t "dashboard: rca-clean deletes the job's rca dir"
  code=$(curl -s -o /dev/null -w "%{http_code}" -X POST "http://127.0.0.1:$PORT8/api/rca-clean/TEST-5")
  assert_eq "200" "$code" "http" && [[ ! -d "$JOBS_DIR/TEST-5/rca" ]] \
    && ok || fail "code=$code dir=$(ls "$JOBS_DIR/TEST-5" 2>/dev/null)"
  code=$(curl -s -o /dev/null -w "%{http_code}" -X POST "http://127.0.0.1:$PORT8/api/rca-clean/TEST-5")
  assert_eq "404" "$code" "second clean" && ok || fail "code=$code"
t "dashboard: check refused without a profile"
  code=$(curl -s -o "$SBX/chk.out" -w "%{http_code}" -X POST "http://127.0.0.1:$PORT8/api/check/TEST-5")
  assert_eq "409" "$code" "http" && grep -q "no profile configured" "$SBX/chk.out" \
    && ok || fail "body: $(cat "$SBX/chk.out")"
t "page: check buttons call the server"
  if command -v node >/dev/null 2>&1; then
    cat > "$SBX/btn.js" <<'JSEOF'
const src = require("fs").readFileSync(0, "utf8");
const body = src.match(/async function requestCheck\([\s\S]*?\n}\nasync function requestCheckAll[\s\S]*?\n}\n/)[0];
const calls = [];
const run = new Function("calls", `
  const JOBS_BY_TICKET = {a: 1};
  const confirmModal = async () => true, alert = () => {};
  const askNotifications = () => {}, notify = () => {}, refresh = () => {}, setTimeout = () => {};
  const fetch = async (u) => { calls.push(u); return {ok: true, json: async () => ({checked: []})}; };
  ${body}
  return requestCheck("T-1").then(requestCheckAll);`);
run(calls).then(() => console.log(calls.join(" ")));
JSEOF
    got="$(page_of $PORT8 | node "$SBX/btn.js" 2>&1)"
    assert_eq "/api/check/T-1 /api/check-all" "$got" "calls" && ok || :
  else
    echo " SKIP (node not found)"
  fi
t "page: per-ticket output renders Markdown, with no global feed"
  mkdir -p "$JOBS_DIR/TEST-5/triage"
  printf '**Verdict:** ok\n\n1. one\n2. two\n' > "$JOBS_DIR/TEST-5/triage/20260102T030405Z.md"
  "$FACTORY_DIR/bin/dash.sh" message --job TEST-5 "from the agent" >/dev/null
  "$FACTORY_DIR/bin/dash.sh" message --job TEST-1 "other ticket" >/dev/null
  got=$(curl -s "http://127.0.0.1:$PORT8/api/output/TEST-5" \
        | jq -r '[.entries[]|.title]|sort|join(",")')
  assert_eq "message,triage" "$got" "entries" \
    && assert_eq "404" "$(curl -s -o /dev/null -w '%{http_code}' "http://127.0.0.1:$PORT8/api/output/NOPE-1")" "unknown" \
    && ok || :
t "page: renderer keeps list numbering and quotes"
  if command -v node >/dev/null 2>&1; then
    cat > "$SBX/md.js" <<'JSEOF'
const src = require("fs").readFileSync(0, "utf8");
const body = src.match(/function md\(src\) \{[\s\S]*?\n\}\n/)[0];
const md = new Function("const esc = s => String(s).replace(/[&<>\"]/g, c => ({'&':'&amp;','<':'&lt;','>':'&gt;','\"':'&quot;'}[c]));" + body + "return md;")();
const h = md("3. three\n   - sub\n4. four\n\n> quoted <b>");
console.log([h.includes('<ol start="3">'), h.includes('<ol start="4">'), h.includes("<blockquote>quoted &lt;b&gt;</blockquote>")].join(" "));
JSEOF
    got="$(page_of $PORT8 | node "$SBX/md.js" 2>&1)"
    assert_eq "true true true" "$got" "html" && ok || :
  else
    echo " SKIP (node not found)"
  fi
t "page: a finished run is announced, with the approval waiting"
  if command -v node >/dev/null 2>&1; then
    cat > "$SBX/fin.js" <<'JSEOF'
const src = require("fs").readFileSync(0, "utf8");
const body = src.match(/const lastStep[\s\S]*?\n}\nconst typing/)[0].replace(/const typing$/, "");
const f = new Function("const esc = s => s;" + body + "return finishedNotices;")();
const jobs = [{ticket: "A-1", running: false, events: [{text: "fix ready"}]},
              {ticket: "B-2", running: true, events: []}];
console.log(f(new Set(["A-1", "B-2"]), jobs, [{ticket: "A-1", status: "pending"}]).join("|"));
JSEOF
    got="$(page_of $PORT8 | node "$SBX/fin.js" 2>&1)"
    assert_eq "A-1: fix ready (approval waiting)" "$got" "notice" && ok || :
  else
    echo " SKIP (node not found)"
  fi
t "page: approval cards say edit or push, and decided ones disappear"
  if command -v node >/dev/null 2>&1; then
    cat > "$SBX/asks.js" <<'JSEOF'
const src = require("fs").readFileSync(0, "utf8");
const body = src.match(/function asksHtml[\s\S]*?\n}\n/)[0];
const f = new Function("const esc = s => String(s), jsq = esc, aboutHtml = () => \"\";" + body + "return asksHtml;")();
const d = [{id: 1, status: "approved", ticket: "A", action: "runner:fix:x"},
           {id: 2, status: "pending", ticket: "B", action: "runner:push:x"}];
const h = f("A", d, [{ticket: "C", running: true, events: [{text: "running checks"}]}]);
console.log([h.includes("decide(1,"), h.includes("PUSH to the merge request"), h.includes("read the diff"), h.includes("running checks")].join(" "));
JSEOF
    got="$(page_of $PORT8 | node "$SBX/asks.js" 2>&1)"
    assert_eq "false true true true" "$got" "cards" && ok || :
  else
    echo " SKIP (node not found)"
  fi
t "dashboard: page renders the check buttons"
  page8=$(page_of $PORT8)
  grep -q 'id="check-all"' "$FACTORY_DIR/dashboard/board/components/Header.mjs" \
    && grep -q 'requestCheckAll' <<<"$page8" \
    && grep -q 'name="requestCheck"' <<<"$page8" \
    && grep -q 'chk-btn' <<<"$page8" \
    && ok || fail "page missing check-button code"
  rm -rf "$JOBS_DIR/.events-lock"
  { kill $SRV8 && wait $SRV8; } 2>/dev/null
rm -f "$JOBS_DIR/.inbox.jsonl"

echo "== headless runner: profiles + --check triage"
RS="$SBX/runner"; mkdir -p "$RS/jobs" "$RS/profiles" "$RS/stubs"
RUN="$FACTORY_DIR/bin/run.sh"
git init -q -b main "$RS/repo"
git -C "$RS/repo" -c user.email=t@t -c user.name=t commit -q --allow-empty -m base
git -C "$RS/repo" remote add upstream git@gitlab.example.com:team/app.git
JOBS_DIR="$RS/jobs" $J init RUN-1 >/dev/null 2>&1
git -C "$RS/repo" worktree add -q -b factory/RUN-1 "$RS/jobs/RUN-1/worktrees/app" main
jq '.repos=[{name:"app",branch:"factory/RUN-1",status:"submitted",
             mr:{number:5,url:"u",state:"opened"}}]' "$RS/jobs/RUN-1/state.json" > "$RS/s" \
  && mv "$RS/s" "$RS/jobs/RUN-1/state.json"
cat > "$RS/stubs/glab" <<'EOF'
#!/usr/bin/env bash
case "$2" in
  */notes*) cat "$RUNNER_NOTES" ;;
  *) echo '{"state":"opened","web_url":"https://x/mr/5"}' ;;
esac
EOF
cat > "$RS/stubs/claude" <<'EOF'
#!/usr/bin/env bash
printf '%s\n' "$@" > "$AGENT_ARGS"
env | grep -E '^(ANTHROPIC|CLAUDE)' | sort > "$AGENT_ENV_SEEN"
[[ -n "${AGENT_BROKEN:-}" ]] && exit 0   # exit 0 with no result
echo '{"type":"result","is_error":false,"result":"VERDICT: lint broke","session_id":"s1"}'
EOF
chmod +x "$RS/stubs/glab" "$RS/stubs/claude"
printf 'export CLAUDE_CONFIG_DIR=/acct/work\nCLAUDE_BIN=%s\n' "$RS/stubs/claude" > "$RS/profiles/work.env"
cp "$RS/profiles/work.env" "$RS/profiles/personal.env"
cat "$FACTORY_CONFIG" > "$RS/config.yaml"
echo 'profiles: {default: work, allowed: [work]}' >> "$RS/config.yaml"
echo '[]' > "$RS/notes.json"
export RUNNER_NOTES="$RS/notes.json" AGENT_ARGS="$RS/args" AGENT_ENV_SEEN="$RS/env"
run() { PATH="$RS/stubs:$PATH" JOBS_DIR="$RS/jobs" FACTORY_CONFIG="$RS/config.yaml" \
        FACTORY_PROFILES_DIR="$RS/profiles" ANTHROPIC_API_KEY=leaked CLAUDE_CONFIG_DIR=/acct/shell \
        "$RUN" "$@" 2>&1; }
t "nothing new: no agent is started"
  out=$(run check RUN-1) && assert_no_file "$RS/args" && ok || fail "out: $out"
printf '[{"author":{"username":"zuul-bot"},"created_at":"2099-01-01T00:00:00Z","body":"Build **failed** (**check** pipeline / **t** tenant) https://z/buildset/abc1\\n- lint https://z/build/1 : FAILURE"},{"author":{"username":"bob"},"created_at":"2099-01-01T00:00:01Z","body":"please rename"}]' > "$RS/notes.json"
t "an agent that exits 0 without a result counts as failed, items stay pending"
  out=$(AGENT_BROKEN=1 run check RUN-1) && fail "should fail: $out" \
    || { assert_eq "1" "$(jq '.comments|length' "$RS/jobs/RUN-1/runner.json")" "pending" \
         && assert_eq "null" "$(jq '.triaged' "$RS/jobs/RUN-1/runner.json")" "triaged" && ok || :; }
t "new failure and comment are triaged and written to the job"
  out=$(run check RUN-1) && grep -q "VERDICT" "$RS"/jobs/RUN-1/triage/*.md \
    && grep -q "please rename" "$RS/args" \
    && ok || fail "out: $out"
t "the agent is locked down: read-only tools, no MCP, no inherited settings"
  args="$(tr '\n' ' ' < "$RS/args")"
  [[ "$args" == *"--restricted"* && "$args" == *"--strict-mcp-config"* \
     && "$args" == *"--setting-sources  --tools Read,Grep,Glob"* ]] && ok || fail "args: $args"
t "the profile's account is used, not the shell's"
  assert_eq "CLAUDE_CONFIG_DIR=/acct/work" "$(grep -E '^(ANTHROPIC|CLAUDE_CONFIG)' "$RS/env")" "env" && ok || :
t "the same items are not triaged twice"
  rm -f "$RS/args"; echo "$(jq '[.[0]]' "$RS/notes.json")" > "$RS/notes.json"
  out=$(run check RUN-1) && assert_no_file "$RS/args" && ok || fail "out: $out"
t "a profile the project does not allow is refused"
  out=$(run preflight RUN-1 --profile personal) && fail "allowed: $out" \
    || { [[ "$out" == *"not allowed"* ]] && ok || fail "out: $out"; }
t "profile.sh new writes a private file and never overwrites"
  P="$FACTORY_DIR/bin/profile.sh"
  FACTORY_PROFILES_DIR="$RS/p2" $P new w --config-dir /a/b >/dev/null \
    && grep -q 'CLAUDE_CONFIG_DIR=/a/b' "$RS/p2/w.env" \
    && assert_eq "600" "$(stat -f %Lp "$RS/p2/w.env")" "mode" \
    && ! FACTORY_PROFILES_DIR="$RS/p2" $P new w >/dev/null 2>&1 && ok || fail "profile.sh"

echo "== runner actions: tracker posts, merged -> done, logs (step 3)"
cat > "$RS/jira.py" <<'EOF'
import http.server, sys
class H(http.server.BaseHTTPRequestHandler):
    def do_it(self):
        body = self.rfile.read(int(self.headers.get("Content-Length", 0))).decode()
        with open(sys.argv[2], "a") as f:
            f.write(f"{self.command} {self.path} {body}\n")
        self.send_response(201); self.end_headers()
    do_POST = do_PUT = do_it
    def log_message(self, *a): pass
http.server.HTTPServer(("127.0.0.1", int(sys.argv[1])), H).serve_forever()
EOF
JPORT=8811; python3 "$RS/jira.py" $JPORT "$RS/jira.log" & JPID=$!
for i in 1 2 3 4 5 6 7 8 9 10; do curl -s -o /dev/null -X POST "http://127.0.0.1:$JPORT/up" && break; sleep 0.3; done
: > "$RS/jira.log"
printf 'JIRA_URL=http://127.0.0.1:%s\nJIRA_USERNAME=u\nJIRA_PASSWORD=p\n' $JPORT > "$RS/jira.env"
export JIRA_ENV_FILE="$RS/jira.env"
printf '#!/usr/bin/env bash\necho "$RCA_TENANT $1" >> "%s/dl.log"\n' "$RS" > "$RS/stubs/dl"; chmod +x "$RS/stubs/dl"
export FACTORY_LOG_DOWNLOAD="$RS/stubs/dl"
echo 'policy: {tracker_label: auto, tracker_comment: ask}' >> "$RS/config.yaml"
zuulnote() { printf '[{"author":{"username":"zuul-bot"},"created_at":"2099-02-0%sT00:00:00Z","body":"Build **failed** (**check** pipeline / **t** tenant) https://z/t/ten/buildset/%s\\n- lint https://z/t/ten/build/b%s : FAILURE"}]' "$1" "abc$1" "$1" > "$RS/notes.json"; }
reset_job() { rm -f "$RS/jobs/RUN-1/runner.json" "$RS/jobs/RUN-1/actions.json" "$RS/jobs/.decisions.json" "$RS/dl.log"; : > "$RS/jira.log"; }
reset_job; zuulnote 2
t "first run on a job posts nothing for failures that were already there"
  out=$(run check RUN-1) && [[ ! -s "$RS/jira.log" ]] \
    && assert_eq "ci-failed" "$(jq -r '.repos[0].status' "$RS/jobs/RUN-1/state.json")" "status" \
    && ok || fail "out: $out jira: $(cat "$RS/jira.log")"
t "logs for failed jobs are fetched with the build's tenant"
  assert_eq "ten b2" "$(cat "$RS/dl.log")" "download" && ok || :
zuulnote 3
t "a new failure: auto label is posted, ask comment waits for approval"
  out=$(run check RUN-1) && grep -q 'PUT /rest/api/2/issue/RUN-1 .*factory:ci-failed' "$RS/jira.log" \
    && ! grep -q '/comment' "$RS/jira.log" \
    && grep -q '"action":"runner:comment:ci-failed:app:https://z/t/ten/buildset/abc3"' "$RS/jobs/.decisions.json" \
    && ok || fail "out: $out jira: $(cat "$RS/jira.log")"
t "approving posts the comment exactly once"
  JOBS_DIR="$RS/jobs" "$FACTORY_DIR/bin/dash.sh" decide 1 approved >/dev/null
  run execute RUN-1 >/dev/null; run execute RUN-1 >/dev/null; run check RUN-1 >/dev/null
  assert_eq "1" "$(grep -c '/issue/RUN-1/comment' "$RS/jira.log")" "comments" && ok || :
t "once CI passes again the repo stops being ci-failed"
  printf '[{"author":{"username":"zuul-bot"},"created_at":"2099-03-01T00:00:00Z","body":"Build **succeeded** (**check** pipeline / **t** tenant) https://z/t/ten/buildset/ok1\\n- lint https://z/t/ten/build/ok : SUCCESS"}]' > "$RS/notes.json"
  out=$(run check RUN-1)
  assert_eq "submitted" "$(jq -r '.repos[0].status' "$RS/jobs/RUN-1/state.json")" "status" \
    && grep -q "no failing CI" "$RS/jobs/RUN-1/events.jsonl" && ok || fail "out: $out"
t "all mergeable repos merged: job is done, label posted, comment asked"
  sed -i.bak 's/"state":"opened"/"state":"merged"/' "$RS/stubs/glab"
  out=$(run check RUN-1) && assert_eq "done" "$(jq -r .phase "$RS/jobs/RUN-1/state.json")" "phase" \
    && grep -q 'factory:done' "$RS/jira.log" \
    && grep -q 'runner:comment:done' "$RS/jobs/.decisions.json" && ok || fail "out: $out"
t "a finished job also asks before closing the task, and does not close it yet"
  grep -q '"action":"runner:close:done"' "$RS/jobs/.decisions.json" \
    && ! grep -q 'POST /rest/api/2/issue/RUN-1/transitions' "$RS/jira.log" && ok || fail "jira: $(cat "$RS/jira.log")"
t "a failed log download keeps its full output"
  printf '#!/usr/bin/env bash\necho "real cause here"; echo "downloader failed"; exit 1\n' > "$RS/stubs/dl"
  reset_job; zuulnote 4; run check RUN-1 >/dev/null
  grep -q "real cause here" "$RS/jobs/RUN-1/runs/logs-b4.log" && ok || fail "no saved output"
kill $JPID; wait $JPID 2>/dev/null
unset JIRA_ENV_FILE FACTORY_LOG_DOWNLOAD

echo "== runner fix + approved push (step 3b)"
FXR="$SBX/fix"; mkdir -p "$FXR/jobs" "$FXR/stubs"
git init -q --bare -b main "$FXR/origin.git"
git clone -q "$FXR/origin.git" "$FXR/repo" 2>/dev/null
G="git -C $FXR/repo -c user.email=t@t -c user.name=t"
printf 'a: 1\n' > "$FXR/repo/a.yaml"; $G add -A; $G commit -qm base; $G push -q origin HEAD:main
git -C "$FXR/repo" config user.email t@t; git -C "$FXR/repo" config user.name t
git -C "$FXR/repo" remote add upstream git@gitlab.example.com:team/app.git
JOBS_DIR="$FXR/jobs" $J init FIX-1 >/dev/null 2>&1
WTF="$FXR/jobs/FIX-1/worktrees/app"
git -C "$FXR/repo" worktree add -q -b factory/FIX-1 "$WTF" main
printf 'a: 2\n' > "$WTF/a.yaml"; git -C "$WTF" add -A; git -C "$WTF" commit -qm change
git -C "$WTF" push -q origin factory/FIX-1
jq '.repos=[{name:"app",branch:"factory/FIX-1",status:"submitted",mr:{number:5,url:"u",state:"opened"}}]' \
  "$FXR/jobs/FIX-1/state.json" > "$FXR/s" && mv "$FXR/s" "$FXR/jobs/FIX-1/state.json"
cp "$RS/stubs/glab" "$FXR/stubs/glab"; sed -i.bak 's/"state":"merged"/"state":"opened"/' "$FXR/stubs/glab"
cat > "$FXR/stubs/claude" <<'EOF'
#!/usr/bin/env bash
if [[ "$*" == *"acceptEdits"* ]]; then
  printf '%s\n' "${BUILDER_TEXT:-a: 3}" > "${BUILDER_FILE:-a.yaml}"
  echo '{"type":"result","is_error":false,"result":"changed a","session_id":"b"}'
else
  printf '%s\n' '{"type":"result","is_error":false,"session_id":"t","result":"VERDICT\n\n```factory\n{\"fixes\":[{\"repo\":\"app\",\"summary\":\"bump a\",\"instructions\":\"set a to 3\"}]}\n```"}'
fi
EOF
chmod +x "$FXR/stubs/"*
mkdir -p "$FXR/p"; printf 'CLAUDE_BIN=%s\n' "$FXR/stubs/claude" > "$FXR/p/work.env"
printf 'prefixes: {label: factory, branch: factory/}\ntracker: {type: jira}\nci: {type: zuul, bot: zuul-bot}\nprofiles: {default: work, allowed: [work]}\npolicy: {tracker_label: never, tracker_comment: never, auto_fix: ask, push: ask, log_download: never}\nrepos:\n  - {name: app}\n' > "$FXR/config.yaml"
echo '[{"author":{"username":"bob"},"created_at":"2099-01-01T00:00:00Z","body":"a should be 3","position":{"new_path":"a.yaml","new_line":1}}]' > "$FXR/notes.json"
frun() { PATH="$FXR/stubs:$PATH" JOBS_DIR="$FXR/jobs" FACTORY_CONFIG="$FXR/config.yaml" \
         FACTORY_PROFILES_DIR="$FXR/p" RUNNER_NOTES="$FXR/notes.json" "$RUN" "$@" 2>&1; }
fdash() { JOBS_DIR="$FXR/jobs" "$FACTORY_DIR/bin/dash.sh" "$@"; }
remote() { git -C "$FXR/origin.git" show factory/FIX-1:a.yaml; }
pending() { fdash decisions --pending | jq -r '.[-1] | "\(.id) \(.action)"'; }
t "a proposed fix waits for approval; nothing is edited"
  out=$(frun check FIX-1); read -r did act <<<"$(pending)"
  [[ "$act" == runner:fix:app:* ]] && assert_eq "a: 2" "$(cat "$WTF/a.yaml")" "file" \
    && ! grep -q factory "$FXR"/jobs/FIX-1/triage/*.md && ok || fail "out: $out act: $act"
t "an inline review comment keeps its file and line"
  assert_eq "a.yaml:1" "$(jq -r '.repos[0].new_comments[0] | "\(.file):\(.line)"' "$FXR/jobs/FIX-1/state.json")" "position" && ok || :
t "approved fix: edited, gated, amended into one commit, NOT pushed"
  fdash decide "$did" approved >/dev/null; out=$(frun execute FIX-1); read -r did act <<<"$(pending)"
  [[ "$act" == runner:push:app:* ]] && assert_eq "a: 3" "$(cat "$WTF/a.yaml")" "file" \
    && assert_eq "1" "$(git -C "$WTF" rev-list --count main..HEAD)" "commits" \
    && assert_eq "a: 2" "$(remote)" "remote untouched" \
    && grep -q '+a: 3' "$FXR"/jobs/FIX-1/fixes/*.md && ok || fail "out: $out act: $act"
t "approved push sends exactly that commit"
  fdash decide "$did" approved >/dev/null; out=$(frun execute FIX-1)
  assert_eq "a: 3" "$(remote)" "remote" && ok || fail "out: $out"
refix() { rm -f "$FXR"/jobs/FIX-1/{runner,actions}.json; frun check FIX-1 >/dev/null; read -r did act <<<"$(pending)"; fdash decide "$did" approved >/dev/null; }
t "a fix that fails the checks leaves the branch as it was"
  before=$(git -C "$WTF" rev-parse HEAD); refix
  out=$(BUILDER_TEXT='a: {broken' frun execute FIX-1)
  assert_eq "$before" "$(git -C "$WTF" rev-parse HEAD)" "head" \
    && assert_eq "" "$(git -C "$WTF" status --porcelain)" "clean" \
    && ls "$FXR"/jobs/FIX-1/fixes/failed-*.patch >/dev/null && ok || fail "out: $out"
t "progress notes name each step of a fix"
  steps="$(jq -r .text "$FXR/jobs/FIX-1/events.jsonl")"
  grep -q "app: builder is editing (attempt 1/3)" <<<"$steps" \
    && grep -q "app: running checks (attempt 3/3)" <<<"$steps" && ok || fail "steps: $steps"
t "a fix touching files the checks execute is refused"
  refix; out=$(BUILDER_FILE=tox.ini frun execute FIX-1)
  [[ "$out" == *"review it by hand"* ]] && assert_no_file "$WTF/tox.ini" && ok || fail "out: $out"
t "a branch only rebased onto a newer main is still accepted"
  G2="git -C $FXR/repo"; $G2 checkout -q main; printf 'z: 1\n' > "$FXR/repo/z.yaml"
  $G2 add -A; $G2 commit -qm newer-main
  git -C "$WTF" rebase -q main; refix; out=$(BUILDER_TEXT='a: 4' frun execute FIX-1)
  assert_eq "a: 4" "$(cat "$WTF/a.yaml")" "fixed" && ok || fail "out: $out"
t "a branch with a different local change is refused"
  printf 'a: 9\n' > "$WTF/a.yaml"; git -C "$WTF" commit -qam x --amend; refix; out=$(frun execute FIX-1)
  [[ "$out" == *"differs from the pushed branch"* ]] && ok || fail "out: $out"
  git -C "$WTF" reset -q --hard origin/factory/FIX-1
t "a fix sees the latest base branch: the commit is rebased onto it first"
  $G2 checkout -q main; $G2 push -q origin main
  # merged elsewhere (local main stays behind), and not clean: the checks must not blame the fix
  rm -rf "$FXR/other"; git clone -q "$FXR/origin.git" "$FXR/other" 2>/dev/null
  printf 'new: {unclosed\n' > "$FXR/other/merged-meanwhile.yaml"
  git -C "$FXR/other" add -A; git -C "$FXR/other" -c user.email=t@t -c user.name=t commit -qm merged-meanwhile; git -C "$FXR/other" push -q origin HEAD:main
  refix; out=$(BUILDER_TEXT='a: 7' frun execute FIX-1)
  assert_eq "a: 7" "$(cat "$WTF/a.yaml")" "fixed" \
    && [[ -f "$WTF/merged-meanwhile.yaml" ]] \
    && assert_eq "1" "$(git -C "$WTF" rev-list --count origin/main..HEAD 2>/dev/null || git -C "$WTF" rev-list --count HEAD --not origin/main)" "one commit" \
    && ok || fail "out: $out"
  git -C "$WTF" reset -q --hard origin/factory/FIX-1
t "a second fix builds on the first one when its push was not approved"
  refix; out=$(BUILDER_TEXT='a: 5' frun execute FIX-1)
  first=$(git -C "$WTF" rev-parse HEAD)
  refix; out=$(BUILDER_TEXT='a: 6' frun execute FIX-1)
  assert_eq "a: 6" "$(cat "$WTF/a.yaml")" "second fix applied" \
    && [[ "$(git -C "$WTF" rev-parse HEAD)" != "$first" && "$out" != *"differs from the pushed"* ]] && ok || fail "out: $out"
  git -C "$WTF" reset -q --hard origin/factory/FIX-1
t "a merged merge request gets no fix card"
  cp "$FXR/jobs/FIX-1/state.json" "$FXR/state.keep"
  jq '.repos[0].status="merged"' "$FXR/state.keep" > "$FXR/jobs/FIX-1/state.json"
  got=$(cd "$FACTORY_DIR/bin/lib" && JOBS_DIR="$FXR/jobs" FACTORY_CONFIG="$FXR/config.yaml" "$PY" -c '
import runner, config
print(runner.propose_fixes(config.load(), runner.JOBS_DIR / "FIX-1", [{"repo": "app", "instructions": "x"}], "M1")[0])')
  [[ "$got" == "no card for app"* ]] && ok || fail "got: $got"
  cp "$FXR/state.keep" "$FXR/jobs/FIX-1/state.json"
t "a fix that would empty the merge request leaves the worktree clean"
  before=$(git -C "$WTF" rev-parse HEAD); refix
  out=$(BUILDER_TEXT="$(git -C "$WTF" show HEAD~1:a.yaml)" frun execute FIX-1)
  [[ "$out" == *"leaving it empty"* ]] && assert_eq "$before" "$(git -C "$WTF" rev-parse HEAD)" "head" \
    && assert_eq "" "$(git -C "$WTF" status --porcelain)" "clean" && ok || fail "out: $out"
t "a fix of only the commit message rewords the commit, same files, no builder"
  rm -f "$FXR"/jobs/FIX-1/{runner,actions}.json
  git -C "$WTF" commit -q --amend -m "Old subject" -m "Related-Issue: FIX-1"
  tree=$(git -C "$WTF" rev-parse HEAD^{tree})
  (cd "$FACTORY_DIR/bin/lib" && JOBS_DIR="$FXR/jobs" FACTORY_CONFIG="$FXR/config.yaml" "$PY" -c '
import runner, config
runner.propose_fixes(config.load(), runner.JOBS_DIR / "FIX-1", [{"repo": "app", "message": "New subject\n\nWhy it changed"}], "M2")')
  read -r did act <<<"$(pending)"; fdash decide "$did" approved >/dev/null
  out=$(BUILDER_TEXT='a: unused' frun execute FIX-1); read -r did2 act2 <<<"$(pending)"
  assert_eq "New subject|Related-Issue: FIX-1" "$(git -C "$WTF" log -1 --format=%B | grep -v '^$' | sed -n '1p;$p' | paste -sd'|' -)" "message" \
    && assert_eq "$tree" "$(git -C "$WTF" rev-parse HEAD^{tree})" "tree" \
    && [[ "$act2" == runner:push:app:* ]] && grep -q "Old subject" "$FXR"/jobs/FIX-1/fixes/*.md && ok || fail "out: $out act: $act2"
t "a fix whose builder changes nothing is a stopped step with its explanation, never a push"
  rm -f "$FXR"/jobs/FIX-1/{runner,actions}.json
  before=$(git -C "$WTF" rev-parse HEAD)
  (cd "$FACTORY_DIR/bin/lib" && JOBS_DIR="$FXR/jobs" FACTORY_CONFIG="$FXR/config.yaml" "$PY" -c '
import runner, config
runner.propose_fixes(config.load(), runner.JOBS_DIR / "FIX-1", [{"repo": "app", "instructions": "change a", "message": "Third subject"}], "M3")')
  read -r did act <<<"$(pending)"; fdash decide "$did" approved >/dev/null
  out=$(BUILDER_TEXT="$(cat "$WTF/a.yaml")" frun execute FIX-1)
  assert_eq "$before" "$(git -C "$WTF" rev-parse HEAD)" "head" \
    && jq -e 'to_entries[]|select(.key|startswith("fix:"))|select(.value.status=="stopped")|.value.error|contains("changed nothing")' \
         "$FXR/jobs/FIX-1/actions.json" >/dev/null \
    && ! jq -e 'keys|any(startswith("push:"))' "$FXR/jobs/FIX-1/actions.json" >/dev/null && ok || fail "out: $out"
t "a fix whose builder changed nothing is recorded as an incident of the fix agent"
  jq -es 'map(select(.ticket == "FIX-1" and .signal == "no-edit" and .agent == "fix"))
          | length >= 1 and (.[0].evidence | contains("changed nothing"))' \
    "$FXR/jobs/.incidents.jsonl" >/dev/null && ok || fail "ledger: $(cat "$FXR/jobs/.incidents.jsonl" 2>&1 | head -c 400)"
t "a proposal with only a new commit message is kept; one with nothing to do is reported"
  got=$(cd "$FACTORY_DIR/bin/lib" && JOBS_DIR="$FXR/jobs" FACTORY_CONFIG="$FXR/config.yaml" "$PY" -c '
import runner, config
t = "ok\n```factory\n" + """{"fixes": [{"repo": "app", "message": "m"}, {"repo": "app"}, {"repo": "app", "instructions": "i"}]}""" + "\n```"
print("|".join(l[:30] for l in runner.propose_fixes(config.load(), runner.JOBS_DIR / "FIX-1", runner.split_proposals(t)[1], "M4")))')
  assert_eq "proposed on FIX-1: fix app — |ignored a fix proposal for app|proposed on FIX-1: fix app — " "$got" "kept" && ok || :
t "uncommitted work in the worktree is never touched"
  echo "mine" > "$WTF/notes.txt"; refix; out=$(frun execute FIX-1)
  [[ "$out" == *"uncommitted changes"* ]] && assert_eq "mine" "$(cat "$WTF/notes.txt")" "kept" && ok || fail "out: $out"

t "own replies, CI commands and resolved threads start no agent"
  git -C "$WTF" clean -qfd
  cp "$FXR/notes.json" "$FXR/notes.keep"
  echo '[{"id":1,"author":{"username":"me"},"created_at":"2099-02-01T00:00:00Z","body":"Done.\n\n_(bot-generated by software-factory)_ me awesome agent"},{"id":2,"author":{"username":"bob"},"created_at":"2099-02-01T00:00:01Z","body":"recheck"},{"id":3,"author":{"username":"bob"},"created_at":"2099-02-01T00:00:02Z","body":"fixed","resolved":true}]' > "$FXR/notes.json"
  rm -f "$FXR/jobs/FIX-1"/{runner,actions,comments}.json; out=$(frun check FIX-1)
  [[ "$out" != *"triage written"* ]] && [[ -n "$(jq -r '.checked_at // empty' "$FXR/jobs/FIX-1/runner.json")" ]] \
    && assert_eq "0" "$(jq length "$FXR/jobs/FIX-1/comments.json")" "pending" && ok || fail "out: $out"
t "a first check reads comments the board already polled past; quoting is not ours"
  echo '[{"id":4,"author":{"username":"bob"},"created_at":"2001-01-01T00:00:00Z","body":"> _(bot-generated by software-factory)_\nstill wrong"}]' > "$FXR/notes.json"
  rm -f "$FXR/jobs/FIX-1"/{runner,actions,comments}.json
  jq '.last_checked_at="2090-01-01T00:00:00Z"' "$FXR/jobs/FIX-1/state.json" > "$FXR/s" && mv "$FXR/s" "$FXR/jobs/FIX-1/state.json"
  out=$(frun check FIX-1); [[ "$out" == *"triage written"* ]] && ok || fail "out: $out"
  cp "$FXR/notes.keep" "$FXR/notes.json"; rm -f "$FXR/jobs/FIX-1"/{runner,actions,comments}.json

echo "== review replies (step 3b-2)"
cat > "$FXR/stubs/reply-claude" <<'EOF'
#!/usr/bin/env bash
if [[ "$*" == *"acceptEdits"* ]]; then
  printf 'a: 7\n' > a.yaml; echo '{"type":"result","is_error":false,"result":"done","session_id":"b"}'
else
  printf '%s\n' '{"type":"result","is_error":false,"session_id":"t","result":"V\n\n```factory\n{\"fixes\":[{\"repo\":\"app\",\"summary\":\"s\",\"instructions\":\"i\"}],\"replies\":[{\"repo\":\"app\",\"comment_id\":11,\"text\":\"Done, thanks.\",\"resolve\":true},{\"repo\":\"app\",\"comment_id\":12,\"text\":\"to myself\"}]}\n```"}'
fi
EOF
cat > "$FXR/stubs/glab" <<'EOF'
#!/usr/bin/env bash
printf '%s ' "$@" >> "$GLAB_CALLS"; echo >> "$GLAB_CALLS"
case "$*" in
  *discussions\?per_page*) echo '[{"id":"d1","notes":[{"id":11,"resolvable":true}]}]' ;;
  *"/notes?"*) cat "$RUNNER_NOTES" ;;
  *) echo '{"state":"opened"}' ;;
esac
EOF
chmod +x "$FXR/stubs/"*
printf 'CLAUDE_BIN=%s\n' "$FXR/stubs/reply-claude" > "$FXR/p/work.env"
echo 'project: {owner: me}' >> "$FXR/config.yaml"
echo '[{"id":11,"author":{"username":"bob"},"created_at":"2099-05-01T00:00:00Z","body":"change it"},{"id":12,"author":{"username":"me"},"created_at":"2099-05-01T00:00:01Z","body":"ok"}]' > "$FXR/notes.json"
export GLAB_CALLS="$FXR/glab.calls"; : > "$GLAB_CALLS"
git -C "$WTF" reset -q --hard origin/factory/FIX-1; git -C "$WTF" clean -qfd
rm -f "$FXR/jobs/FIX-1"/{runner,actions,comments}.json "$FXR/jobs/.decisions.json"
approve_next() { read -r did act <<<"$(pending)"; fdash decide "$did" approved >/dev/null; frun execute FIX-1 >/dev/null; }
posted() { grep -c 'discussions/d1/notes' "$GLAB_CALLS"; }
t "a reply that goes with a fix is held; none to the owner's own comment"
  out=$(frun check FIX-1)
  assert_eq "held" "$(jq -r '[to_entries[]|select(.value.kind=="reply")|.value.status]|join(",")' "$FXR/jobs/FIX-1/actions.json")" "replies" \
    && assert_eq "1" "$(fdash decisions --pending | jq length)" "cards" && ok || fail "out: $out"
t "after the approved push the reply is asked for, not posted"
  approve_next; approve_next; read -r did act <<<"$(pending)"
  [[ "$act" == runner:reply:app:* ]] && assert_eq "0" "$(posted)" "posted" && ok || fail "act: $act"
t "approving posts it on the thread, signed, and resolves it"
  approve_next
  assert_eq "1" "$(posted)" "posted" && grep -q 'bot-generated' "$GLAB_CALLS" \
    && grep -q 'me awesome agent' "$GLAB_CALLS" && grep -q 'discussions/d1?resolved=true' "$GLAB_CALLS" \
    && ok || fail "calls: $(cat "$GLAB_CALLS")"

echo "== dashboard chat (step 3c)"
cat > "$FXR/stubs/chat-claude" <<'EOF'
#!/usr/bin/env bash
printf '%s\n' "$@" > "$CHAT_ARGS"
printf '%s\n' '{"type":"assistant","message":{"content":[{"type":"tool_use","name":"Grep","input":{"pattern":"oldname"}}]}}'
printf '%s\n' '{"type":"result","is_error":false,"session_id":"chat-1","result":"Will do.\n\n```factory\n{\"fixes\":[{\"ticket\":\"FIX-2\",\"repo\":\"app\",\"summary\":\"rename\",\"instructions\":\"x\"},{\"ticket\":\"FIX-2\",\"repo\":\"nope\",\"summary\":\"n\",\"instructions\":\"y\"}]}\n```"}'
EOF
chmod +x "$FXR/stubs/chat-claude"
printf 'CLAUDE_BIN=%s\n' "$FXR/stubs/chat-claude" > "$FXR/p/work.env"
export CHAT_ARGS="$FXR/chat-args"
JOBS_DIR="$FXR/jobs" $J init FIX-2 >/dev/null 2>&1
jq '.repos=[{name:"app",branch:"b",status:"submitted"}]' "$FXR/jobs/FIX-2/state.json" > "$FXR/s" && mv "$FXR/s" "$FXR/jobs/FIX-2/state.json"
rm -f "$FXR/jobs/FIX-1/runner.json" "$FXR/jobs/.decisions.json"
say() { jq -nc --arg t "$1" '{ts:"2026-01-01T00:00:00Z",role:"user",text:$t}' >> "$FXR/jobs/FIX-1/chat.jsonl"; }
say "rename the job"
t "a message is answered, read-only, with the other jobs visible"
  out=$(frun chat FIX-1); args="$(tr '\n' ' ' < "$CHAT_ARGS")"
  assert_eq "Will do." "$(jq -r 'select(.role=="agent").text' "$FXR/jobs/FIX-1/chat.jsonl")" "reply" \
    && [[ "$args" == *"--tools Read,Grep,Glob "* && "$args" == *"--add-dir $FXR/jobs/FIX-2"* \
          && "$args" == *"rename the job"* ]] && ok || fail "out: $out args: $args"
t "a proposal for another job raises its approval card; a wrong repo is ignored"
  assert_eq "FIX-2 runner:fix:app" "$(fdash decisions --pending | jq -r '.[] | "\(.ticket) \(.action[0:14])"')" "card" \
    && grep -q "ignored a proposal for nope" "$FXR/jobs/FIX-1/chat.jsonl" && ok || :
t "the next message resumes the session; nothing is answered twice"
  rm -f "$CHAT_ARGS"; frun chat FIX-1 >/dev/null; assert_no_file "$CHAT_ARGS" || true
  say "and again"; frun chat FIX-1 >/dev/null
  grep -qx -- "chat-1" "$CHAT_ARGS" && grep -qx -- "--resume" "$CHAT_ARGS" && ok || fail "args: $(cat "$CHAT_ARGS")"
t "chat endpoint records the message and refuses without a profile"
  CPORT=8813
  FACTORY_PORT=$CPORT JOBS_DIR="$FXR/jobs" FACTORY_CONFIG="$FXR/config.yaml" FACTORY_PROFILES_DIR="$FXR/p" \
    python3 "$FACTORY_DIR/dashboard/server.py" --no-open >/dev/null 2>&1 & CPID=$!
  for i in 1 2 3 4 5 6 7 8 9 10; do curl -s -o /dev/null "http://127.0.0.1:$CPORT/api/jobs" && break; sleep 0.3; done
  code=$(curl -s -o /dev/null -w '%{http_code}' -X POST -d '{"text":"hello there"}' "http://127.0.0.1:$CPORT/api/chat/FIX-1")
  for i in 1 2 3 4 5 6 7 8 9 10 11 12; do [[ $(grep -c '"agent"' "$FXR/jobs/FIX-1/chat.jsonl") -ge 3 ]] && break; sleep 0.5; done
  got=$(curl -s "http://127.0.0.1:$CPORT/api/output/FIX-1" | jq -r '[.chat[]|select(.role=="user")|.text]|last')
  { kill $CPID && wait $CPID; } 2>/dev/null
  assert_eq "200" "$code" "http" && assert_eq "hello there" "$got" "recorded" \
    && assert_eq "3" "$(grep -c '"agent"' "$FXR/jobs/FIX-1/chat.jsonl")" "replies" && ok || :
t "live activity names what the agent is doing"
  got=$("$PY" -c 'import sys; sys.path.insert(0, sys.argv[1]); import agents; print("|".join(agents.get("claude").activity(sys.stdin.read().splitlines())))' \
        "$FACTORY_DIR/bin/lib" <<<'{"type":"assistant","message":{"content":[{"type":"text","text":"looking"},{"type":"tool_use","name":"Read","input":{"file_path":"a.yaml"}}]}}')
  assert_eq "looking|Read a.yaml" "$got" "activity" && ok || :
t "the agent can have a merge request fetched, only from the project's hosts"
  cat > "$FXR/stubs/fetch-claude" <<'EOF'
#!/usr/bin/env bash
printf '%s\n' "$@" >> "$FETCH_ARGS"
if [[ "$*" == *"The factory fetched"* ]]; then
  printf '%s\n' '{"type":"result","is_error":false,"session_id":"f","result":"It adds a key."}'
else
  printf '%s\n' '{"type":"result","is_error":false,"session_id":"f","result":"```factory\n{\"fetch\":[{\"repo\":\"app\",\"mr\":9},{\"url\":\"https://evil.example/x/y/-/merge_requests/1\"}]}\n```"}'
fi
EOF
  cat > "$FXR/stubs/glab" <<'EOF'
#!/usr/bin/env bash
echo "$*" >> "$GLAB_CALLS"
case "$*" in
  *discussions*) echo '[{"notes":[{"id":5,"author":{"username":"bob"},"body":"nit","position":{"new_path":"k.yaml","new_line":3}}]}]' ;;
  *diffs*) echo '[{"new_path":"k.yaml","diff":"+ key: SENTINEL"}]' ;;
  *) echo '{"title":"Keys","state":"opened","author":{"username":"al"},"description":"d"}' ;;
esac
EOF
  chmod +x "$FXR/stubs/"*
  printf 'CLAUDE_BIN=%s\n' "$FXR/stubs/fetch-claude" > "$FXR/p/work.env"
  printf 'profiles: {default: work, allowed: [work]}\nrepos:\n  - {name: app, host: gitlab.example.com, upstream: "git@gitlab.example.com:team/app.git"}\n' > "$FXR/fetch.yaml"
  export FETCH_ARGS="$FXR/fetch-args"; : > "$FETCH_ARGS"; : > "$GLAB_CALLS"
  rm -f "$FXR/jobs/FIX-1"/{runner.json,chat.jsonl}
  say "what does https://gitlab.example.com/team/app/-/merge_requests/9 do?"
  out=$(PATH="$FXR/stubs:$PATH" JOBS_DIR="$FXR/jobs" FACTORY_CONFIG="$FXR/fetch.yaml" FACTORY_PROFILES_DIR="$FXR/p" "$RUN" chat FIX-1 2>&1)
  assert_eq "It adds a key." "$(jq -r 'select(.role=="agent").text' "$FXR/jobs/FIX-1/chat.jsonl")" "reply" \
    && grep -q "SENTINEL" "$FETCH_ARGS" && grep -q "bob on k.yaml:3: nit" "$FETCH_ARGS" \
    && grep -q "evil.example is not a host" "$FETCH_ARGS" && ! grep -q evil "$GLAB_CALLS" \
    && grep -q 'projects/team%2Fapp/merge_requests/9' "$GLAB_CALLS" && ok || fail "out: $out calls: $(cat "$GLAB_CALLS")"

echo "== headless start: fetch, questions, spec, approval (step 3d-1)"
SP="$SBX/start"; mkdir -p "$SP/jobs" "$SP/p" "$SP/stubs"
cat > "$SP/jira.py" <<'EOF'
import http.server, json, sys
class H(http.server.BaseHTTPRequestHandler):
    def reply(self, obj, code=200):
        self.send_response(code); self.end_headers(); self.wfile.write(json.dumps(obj).encode())
    def do_GET(self):
        who = "other" if "NEW-2" in self.path else "me"
        if self.path.endswith("/myself"): return self.reply({"accountId": "me"})
        if self.path.endswith("/transitions"):
            return self.reply({"transitions": [{"id": "7", "name": "In Progress"}]})
        self.reply({"fields": {"summary": "Add the thing", "description": "do it",
                    "status": {"name": "To Do"}, "assignee": {"accountId": who, "displayName": who}}})
    def do_POST(self):
        body = self.rfile.read(int(self.headers.get("Content-Length", 0))).decode()
        open(sys.argv[2], "a").write(f"{self.command} {self.path} {body}\n"); self.reply({}, 201)
    do_PUT = do_POST
    def log_message(self, *a): pass
http.server.HTTPServer(("127.0.0.1", int(sys.argv[1])), H).serve_forever()
EOF
SPORT=8815; python3 "$SP/jira.py" $SPORT "$SP/jira.log" & SPID_J=$!
for i in 1 2 3 4 5 6 7 8 9 10; do curl -s -o /dev/null "http://127.0.0.1:$SPORT/rest/api/2/myself" && break; sleep 0.3; done
printf 'JIRA_URL=http://127.0.0.1:%s\nJIRA_USERNAME=u\nJIRA_PASSWORD=p\n' $SPORT > "$SP/jira.env"
cat > "$SP/stubs/claude" <<'EOF'
#!/usr/bin/env bash
printf '%s\n' "$@" > "$SPEC_ARGS"
if [[ "$*" == *"The owner's answers"* ]]; then
  printf '%s\n' '{"type":"result","is_error":false,"session_id":"s","result":"# Spec\n\nBuild it.\n\n```factory\n{\"ready\":true,\"summary\":\"build it\",\"repos\":[\"app\",\"docs\",\"bogus\"]}\n```"}'
else
  printf '%s\n' '{"type":"result","is_error":false,"session_id":"s","result":"Need one thing.\n\n```factory\n{\"ready\":false,\"questions\":[{\"id\":\"scope\",\"question\":\"Which part?\"}]}\n```"}'
fi
EOF
chmod +x "$SP/stubs/claude"
printf 'CLAUDE_BIN=%s\n' "$SP/stubs/claude" > "$SP/p/work.env"
printf 'prefixes: {label: factory, branch: factory/}\ntracker: {type: jira}\nprofiles: {default: work, allowed: [work]}\npolicy: {tracker_label: auto, tracker_transition: auto}\nrepos:\n  - {name: app}\n  - {name: docs, flags: [context-only]}\n' > "$SP/config.yaml"
export SPEC_ARGS="$SP/args"
srun() { JOBS_DIR="$SP/jobs" FACTORY_CONFIG="$SP/config.yaml" FACTORY_PROFILES_DIR="$SP/p" JIRA_ENV_FILE="$SP/jira.env" "$RUN" "$@" 2>&1; }
sdash() { JOBS_DIR="$SP/jobs" "$FACTORY_DIR/bin/dash.sh" "$@"; }
spec_cards() { sdash decisions --pending | jq '[.[]|select(.action=="spec:approve")]'; }
phase_of() { jq -r .phase "$SP/jobs/$1/state.json"; }
for k in NEW-1 NEW-2; do JOBS_DIR="$SP/jobs" $J init $k >/dev/null 2>&1; done
t "a task assigned to someone else asks before taking it over, and writes nothing until the yes"
  out=$(srun start NEW-2)
  assert_eq "fetch" "$(phase_of NEW-2)" "phase" && assert_no_file "$SP/args" \
    && assert_no_file "$SP/jira.log" \
    && [[ "$(sdash decisions --pending | jq '[.[]|select(.ticket=="NEW-2" and (.description|test("assign")))]|length')" == 1 ]] \
    && ok || fail "out: $out"
t "start fetches the task, moves and labels it, then parks on questions"
  out=$(srun start NEW-1)
  assert_eq "needs-refinement" "$(phase_of NEW-1)" "phase" \
    && grep -q "Add the thing" "$SP/jobs/NEW-1/ticket.md" && grep -q '"id":"7"\|"id": "7"' "$SP/jira.log" \
    && grep -q "factory:in-progress" "$SP/jira.log" && grep -q "Which part" "$SP/jobs/NEW-1/questions.json" \
    && ok || fail "out: $out log: $(cat "$SP/jira.log")"
t "with answers it writes the spec, scopes only changeable repos, asks approval"
  JOBS_DIR="$SP/jobs" "$FACTORY_DIR/bin/refine.sh" answer NEW-1 '{"scope":"all"}' >/dev/null 2>&1; out=$(srun start NEW-1)
  assert_eq "spec" "$(phase_of NEW-1)" "phase" \
    && assert_eq "app" "$(jq -r '[.repos[].name]|join(",")' "$SP/jobs/NEW-1/state.json")" "scope" \
    && assert_eq "1" "$(spec_cards | jq length)" "card" \
    && ! grep -q factory "$SP/jobs/NEW-1/spec.md" && ok || fail "out: $out"
t "requested changes rewrite the spec with the owner's note"
  sdash decide "$(spec_cards | jq -r '.[0].id')" declined "make it smaller" >/dev/null
  out=$(srun start NEW-1)
  grep -q "make it smaller" "$SP/args" && assert_eq "1" "$(spec_cards | jq length)" "new card" && ok || fail "out: $out"
t "an approved spec is not rewritten"
  sdash decide "$(spec_cards | jq -r '.[0].id')" approved >/dev/null; rm -f "$SP/args"
  out=$(srun start NEW-1); assert_no_file "$SP/args" \
    && assert_eq "1" "$(sdash decisions --pending | jq '[.[]|select(.action|startswith("runner:build:"))]|length')" "build asked" && ok || fail "out: $out"
{ kill $SPID_J && wait $SPID_J; } 2>/dev/null

echo "== headless build, review, submit (step 3d-2)"
BD="$SBX/build"; mkdir -p "$BD/jobs" "$BD/p" "$BD/stubs" "$BD/fx/repos"
for n in app tp; do
  git init -q --bare -b main "$BD/$n-up.git"; git init -q --bare -b main "$BD/$n-fork.git"
  git clone -q "$BD/$n-up.git" "$BD/fx/repos/$n" 2>/dev/null
  G3="git -C $BD/fx/repos/$n"; $G3 config user.email t@t; $G3 config user.name t
  printf 'a: 1\n' > "$BD/fx/repos/$n/a.yaml"; $G3 add -A; $G3 commit -qm base
  $G3 remote remove origin; $G3 remote add origin "$BD/$n-fork.git"; $G3 remote add upstream "$BD/$n-up.git"
  $G3 push -q upstream main; $G3 push -q -u origin main
done
cat > "$BD/stubs/claude" <<'EOF'
#!/usr/bin/env bash
echo "$*" >> "$BUILD_CALLS"
if [[ "$*" == *"acceptEdits"* ]]; then
  if [[ "$*" == *"Address these review findings"* ]]; then printf 'b: 3\n' > new.yaml; else printf 'b: 2\n' > new.yaml; fi
  printf '%s\n' '{"type":"result","is_error":false,"session_id":"b","result":"added\n```factory\n{\"title\":\"Add b\",\"description\":\"why\"}\n```"}'
elif [[ -f "$REVIEWED" || -n "${REVIEW_OK:-}" ]]; then
  printf '%s\n' '{"type":"result","is_error":false,"session_id":"r","result":"good\n```factory\n{\"approved\":true}\n```"}'
else
  touch "$REVIEWED"
  printf '%s\n' '{"type":"result","is_error":false,"session_id":"r","result":"major: b should be 3\n```factory\n{\"approved\":false,\"fixes\":[{\"repo\":\"app\",\"instructions\":\"b is 3\"}]}\n```"}'
fi
EOF
cat > "$BD/stubs/glab" <<'EOF'
#!/usr/bin/env bash
if [[ "$1 $2" == "mr create" ]]; then
  echo CREATE >> "$MR_CALLS"; echo "https://gitlab.example.com/t/x/-/merge_requests/$(grep -c CREATE "$MR_CALLS")"
fi
EOF
chmod +x "$BD/stubs/"*
printf 'CLAUDE_BIN=%s\n' "$BD/stubs/claude" > "$BD/p/work.env"
printf 'prefixes: {label: f, branch: f/}\ntracker: {type: jira}\nci: {type: zuul}\nprofiles: {default: work, allowed: [work]}\npolicy: {tracker_label: never, tracker_comment: never, after_spec_approval: auto, push: ask, open_mr: ask}\nrepos:\n  - {name: tp, forge: gitlab, flags: [never-merge]}\n  - {name: app, forge: gitlab}\n' > "$BD/config.yaml"
export BUILD_CALLS="$BD/calls" REVIEWED="$BD/reviewed" MR_CALLS="$BD/mrs"; : > "$BD/calls"; : > "$BD/mrs"
bdash() { JOBS_DIR="$BD/jobs" "$FACTORY_DIR/bin/dash.sh" "$@"; }
# worktree.sh and cfg.sh live in the engine; the repos live in a sandbox copy of it
mkdir -p "$BD/engine"; cp -R "$FACTORY_DIR/bin" "$FACTORY_DIR/src" "$FACTORY_DIR/agents" "$BD/engine/"; ln -s "$FACTORY_DIR/.venv" "$BD/engine/.venv" 2>/dev/null
ln -s "$BD/fx/repos" "$BD/engine/repos"
brun() { PATH="$BD/stubs:$PATH" JOBS_DIR="$BD/jobs" FACTORY_CONFIG="$BD/config.yaml" FACTORY_PROFILES_DIR="$BD/p" "$BD/engine/bin/run.sh" "$@" 2>&1; }
JOBS_DIR="$BD/jobs" $J init BLD-1 >/dev/null 2>&1
for n in tp app; do JOBS_DIR="$BD/jobs" FACTORY_CONFIG="$BD/config.yaml" $J repo BLD-1 $n; done
echo "# spec" > "$BD/jobs/BLD-1/spec.md"
JOBS_DIR="$BD/jobs" $J phase BLD-1 spec x >/dev/null 2>&1
did=$(bdash request BLD-1 spec:approve s); bdash decide "$did" approved >/dev/null
echo "{\"spec_decision\": $did, \"pipeline\": true}" > "$BD/jobs/BLD-1/runner.json"
t "approved spec: built, checked, reviewed, fixed once, nothing pushed"
  out=$(brun start BLD-1)
  assert_eq "review" "$(jq -r .phase "$BD/jobs/BLD-1/state.json")" "phase" \
    && assert_eq "b: 3" "$(cat "$BD/jobs/BLD-1/worktrees/app/new.yaml")" "review fix" \
    && assert_eq "1" "$(git -C "$BD/jobs/BLD-1/worktrees/app" rev-list --count main..HEAD)" "one commit" \
    && assert_eq "" "$(git -C "$BD/app-fork.git" branch --list 'f/*')" "not pushed" \
    && [[ "$(bdash decisions --pending | jq -r '.[0].action')" == runner:submit:* ]] \
    && ls "$BD"/jobs/BLD-1/reviews/review-2.md >/dev/null && ok || fail "out: $out"
t "approving opens the MRs: test repo last, depending on the other"
  bdash decide "$(bdash decisions --pending | jq -r '.[0].id')" approved >/dev/null; out=$(brun execute BLD-1)
  assert_eq "submitted" "$(jq -r .phase "$BD/jobs/BLD-1/state.json")" "phase" \
    && assert_eq "2" "$(grep -c CREATE "$BD/mrs")" "mrs" \
    && grep -q "Depends-On: https://gitlab.example.com/t/x/-/merge_requests/1" "$BD/jobs/BLD-1/mr-tp-description.md" \
    && git -C "$BD/app-fork.git" rev-parse -q --verify refs/heads/f/BLD-1 >/dev/null && ok || fail "out: $out"
t "with no recheck policy, submitting asks before posting recheck"
  assert_eq "runner:recheck:submit" \
    "$(bdash decisions --pending | jq -r '[.[].action | select(startswith("runner:recheck"))] | join(",")')" "card" \
    && assert_no_file "$BD/jobs/BLD-1/.recheck-stamp" \
    && bdash decide "$(bdash decisions --pending | jq -r '.[] | select(.action=="runner:recheck:submit") | .id')" approved >/dev/null \
    && out=$(brun execute BLD-1) && assert_file "$BD/jobs/BLD-1/.recheck-stamp" && ok || fail "out: $out"
t "chat can ask for one more merge request: built on its own branch, asked twice"
  git -C "$BD/jobs/BLD-1/worktrees/tp" rev-parse HEAD > "$BD/tp.before"
  got=$(cd "$BD/engine/bin/lib" && JOBS_DIR="$BD/jobs" FACTORY_DIR="$BD/engine" FACTORY_CONFIG="$BD/config.yaml" "$PY" -c '
import json, runner, config
block = {"new_mrs": [{"repo": "tp", "name": "V2", "summary": "s", "title": "fresh run", "instructions": "add a file", "replaces": "tp"}, {"repo": "nope", "name": "x", "instructions": "y"}]}
print(len(runner.propose_new_mrs(config.load(), runner.JOBS_DIR / "BLD-1", "```factory\n" + json.dumps(block) + "\n```", "S1")))')
  bdash decide "$(bdash decisions --pending | jq -r '[.[]|select(.action|startswith("runner:newmr:"))][0].id')" approved >/dev/null
  out=$(brun execute BLD-1)
  assert_eq "2" "$got" "lines" \
    && [[ -e "$BD/jobs/BLD-1/worktrees/tp~v2/new.yaml" ]] \
    && assert_eq "" "$(git -C "$BD/jobs/BLD-1/worktrees/tp~v2" ls-remote origin f/BLD-1-v2)" "not pushed" \
    && bdash decisions --pending | jq -e '[.[]|select(.action|startswith("runner:newmr-submit:"))]|length==1' >/dev/null \
    && ok || fail "out: $out"
t "approving opens it; the replaced one is no longer followed, its branch kept"
  bdash decide "$(bdash decisions --pending | jq -r '[.[]|select(.action|startswith("runner:newmr-submit:"))][0].id')" approved >/dev/null
  out=$(brun execute BLD-1)
  assert_eq "app,tp~v2|tp|never-merge-submitted" "$(jq -r '([.repos[].name]|sort|join(",")) + "|" + .replaced[0].name + "|" + (.repos[]|select(.name=="tp~v2").status)' "$BD/jobs/BLD-1/state.json")" "state" \
    && assert_eq "$(cat "$BD/tp.before")" "$(git -C "$BD/jobs/BLD-1/worktrees/tp" rev-parse HEAD)" "old branch" \
    && ok || fail "out: $out"
t "someone else's work on the branch stops the build"
  JOBS_DIR="$BD/jobs" $J init BLD-2 >/dev/null 2>&1; JOBS_DIR="$BD/jobs" FACTORY_CONFIG="$BD/config.yaml" $J repo BLD-2 app
  echo "# spec" > "$BD/jobs/BLD-2/spec.md"; JOBS_DIR="$BD/jobs" $J phase BLD-2 spec x >/dev/null 2>&1
  git -C "$BD/fx/repos/app" worktree add -q -b f/BLD-2 "$BD/jobs/BLD-2/worktrees/app" main
  echo mine > "$BD/jobs/BLD-2/worktrees/app/mine.txt"
  did=$(bdash request BLD-2 spec:approve s); bdash decide "$did" approved >/dev/null
  echo "{\"spec_decision\": $did}" > "$BD/jobs/BLD-2/runner.json"; out=$(REVIEW_OK=1 brun start BLD-2)
  assert_eq "needs-human" "$(jq -r .phase "$BD/jobs/BLD-2/state.json")" "phase" \
    && assert_eq "mine" "$(cat "$BD/jobs/BLD-2/worktrees/app/mine.txt")" "kept" && ok || fail "out: $out"
t "start again after clearing the problem resumes the build"
  rm "$BD/jobs/BLD-2/worktrees/app/mine.txt"; out=$(REVIEW_OK=1 brun start BLD-2)
  assert_eq "review" "$(jq -r .phase "$BD/jobs/BLD-2/state.json")" "phase" && ok || fail "out: $out"

t "scheduler: off unless enabled; ticks check open MRs, skip broken jobs"
  got=$(JOBS_DIR="$FXR/jobs" FACTORY_CONFIG="$FXR/config.yaml" "$PY" - "$FACTORY_DIR" <<'EOF'
import json, os, sys
sys.path.insert(0, sys.argv[1] + "/dashboard"); import server
off = server.scheduler_settings()["enabled"]
open(os.environ["FACTORY_CONFIG"] + ".on", "w").write(open(os.environ["FACTORY_CONFIG"]).read() + "scheduler: {enabled: true}\n")
os.environ["FACTORY_CONFIG"] += ".on"
settings = server.scheduler_settings()
calls = []
server.start_runner = lambda ticket, command="check", before=None: calls.append(f"{command}:{ticket}")
server.refreshable_tickets = lambda: ["FIX-1", "FIX-2"]
(server.JOBS_DIR / "FIX-2" / "runner.json").write_text(json.dumps({"failures": 3}))
server.scheduled_tick(settings)
print(off, settings["enabled"], settings["interval"], ",".join(calls))
EOF
)
  assert_eq "False True 900 check:FIX-1" "$got" "scheduler" && ok || :
t "a fresh clone with no jobs folder still gets its to-do list"
  mkdir -p "$SBX/fresh/tasks"; printf 'Hello\n' > "$SBX/fresh/tasks/hello.md"
  printf 'tracker: {type: local, dir: "%s"}\n' "$SBX/fresh/tasks" > "$SBX/fresh/config.yaml"
  FACTORY_CONFIG="$SBX/fresh/config.yaml" "$FACTORY_DIR/bin/jira-todos.sh" --out "$SBX/fresh/jobs/.jira-todos.json" >/dev/null 2>&1
  assert_eq "hello" "$(jq -r '.[0].ticket' "$SBX/fresh/jobs/.jira-todos.json" 2>/dev/null)" "todo" && ok || :
t "a merge request can be dropped from a job and taken back"
  mkdir -p "$FXR/jobs/FOL-1"
  echo '{"repos":[{"name":"a"},{"name":"a~two"}],"replaced":[{"name":"old"}]}' > "$FXR/jobs/FOL-1/state.json"
  echo '{"k":{"kind":"newmr-submit","value":"a","status":"approved"},"j":{"kind":"newmr-submit","value":"a~two","status":"approved"}}' > "$FXR/jobs/FOL-1/actions.json"
  got=$(JOBS_DIR="$FXR/jobs" FACTORY_CONFIG="$FXR/config.yaml" "$PY" - "$FACTORY_DIR" <<'EOF'
import sys, json
sys.path.insert(0, sys.argv[1] + "/dashboard"); import server
def read(f): return json.loads((server.JOBS_DIR / "FOL-1" / f).read_text())
def names():
    s = read("state.json")
    return ",".join(r["name"] for r in s["repos"]) + "/" + ",".join(r["name"] for r in s.get("replaced", []))
server.follow("FOL-1", "a", False); dropped = names()
skipped = read("actions.json")["k"]["status"] + "," + read("actions.json")["j"]["status"]
superseded = server.follow("FOL-1", "old", True)   # replaced by a newer MR, not dropped by hand
server.follow("FOL-1", "a", True)
print(dropped, names(), skipped, bool(superseded), bool(server.follow("FOL-1", "zz", False)),
      bool(server.follow("FOL-1", "a", True)))
EOF
)
  rm -rf "$FXR/jobs/FOL-1"
  assert_eq "a~two/old,a a~two,a/old skipped,approved True True True" "$got" "follow" && ok || :
t "POST /api/follow: bad input is refused, a busy job is left alone, a drop and a take-back work"
  PORTF=8830; mkdir -p "$FXR/jobs/FOL-2"
  echo '{"repos":[{"name":"a"},{"name":"b"}]}' > "$FXR/jobs/FOL-2/state.json"
  FACTORY_DIR="$FACTORY_DIR" FACTORY_PORT=$PORTF JOBS_DIR="$FXR/jobs" FACTORY_CONFIG="$FXR/config.yaml" \
    python3 "$FACTORY_DIR/dashboard/server.py" --no-open >/dev/null 2>&1 &
  SRVF=$!
  for i in 1 2 3 4 5 6 7 8 9 10; do curl -s -o /dev/null "http://127.0.0.1:$PORTF/api/jobs" && break; sleep 0.3; done
  post() { curl -s -o /dev/null -w "%{http_code}" -X POST "http://127.0.0.1:$PORTF/api/follow/$1" -d "$2"; }
  names() { jq -r '([.repos[].name]|join(",")) + "/" + ([(.replaced//[])[].name]|join(","))' "$FXR/jobs/FOL-2/state.json"; }
  "$PY" -c 'import fcntl, time, sys; f = open(sys.argv[1], "w"); fcntl.flock(f, fcntl.LOCK_EX); time.sleep(4)' "$FXR/jobs/FOL-2/.runner-lock" &
  LOCKER=$!; sleep 0.5
  busy=$(post FOL-2 '{"repo":"a","follow":false}'); same_after_busy=$(names)
  wait $LOCKER 2>/dev/null; rm -f "$FXR/jobs/FOL-2/.runner-lock"
  got="$(post NOSUCH '{"repo":"a"}') $(post FOL-2 '{"follow":false}') $(post FOL-2 '{"repo":3}') $(post FOL-2 '{"repo":"zz","follow":false}') $busy $same_after_busy"
  got="$got $(post FOL-2 '{"repo":"a","follow":false}') $(names) $(post FOL-2 '{"repo":"a","follow":true}') $(names) $(post FOL-2 '{"repo":"a","follow":true}')"
  { kill $SRVF && wait $SRVF; } 2>/dev/null; rm -rf "$FXR/jobs/FOL-2"
  assert_eq "404 400 400 409 409 a,b/ 200 b/a 200 b,a/ 409" "$got" "http" && ok || :
t "scheduler: the job unchecked longest goes first"
  got=$(JOBS_DIR="$FXR/jobs" FACTORY_CONFIG="$FXR/config.yaml" "$PY" - "$FACTORY_DIR" <<'EOF'
import sys
sys.path.insert(0, sys.argv[1] + "/dashboard"); import server
seen = {"A": "2026-01-03", "B": "2026-01-02", "C": "", "D": "2026-01-01"}
calls = []
server.refreshable_tickets = lambda: list(seen)
server.last_checked = seen.get
server.load_jobs = lambda: []
server.runner_active = lambda path: False
server.start_runner = lambda ticket, command="check", before=None: calls.append(ticket)
server.scheduled_tick({"max_parallel": 2, "new_task": "show"})
print(",".join(calls))
EOF
)
  assert_eq "C,D" "$got" "order" && ok || :
t "RCA: logs downloaded, report next to them, comment always asked"
  cat > "$FXR/stubs/rca-claude" <<'EOF'
#!/usr/bin/env bash
printf '%s\n' '{"type":"result","is_error":false,"session_id":"r","result":"**Root cause**: a timeout.\n\n```factory\n{\"comment\":\"network timeout\"}\n```"}'
EOF
  printf '#!/usr/bin/env bash\nmkdir -p "$2/$RCA_TENANT/$1" && echo "fatal: timed out" > "$2/$RCA_TENANT/$1/job-output.txt"\n' > "$FXR/stubs/dl"
  chmod +x "$FXR/stubs/"*
  printf 'CLAUDE_BIN=%s\n' "$FXR/stubs/rca-claude" > "$FXR/p/work.env"
  printf 'tracker: {type: jira}\nprofiles: {default: work, allowed: [work]}\npolicy: {tracker_comment: auto}\n' > "$FXR/rca.yaml"
  jq '.repos=[{name:"app",branch:"b",status:"ci-failed",zuul:[{pipeline:"check",result:"failure",
      failed_jobs:[{job:"lint",url:"https://z/t/ten/build/abc123def",result:"FAILURE"}]}]}]' \
    "$FXR/jobs/FIX-2/state.json" > "$FXR/s" && mv "$FXR/s" "$FXR/jobs/FIX-2/state.json"
  rm -f "$FXR/jobs/FIX-2"/{runner,actions}.json "$FXR/jobs/.decisions.json"
  rrun() { JOBS_DIR="$FXR/jobs" FACTORY_CONFIG="$FXR/rca.yaml" FACTORY_PROFILES_DIR="$FXR/p" \
           FACTORY_LOG_DOWNLOAD="$FXR/stubs/dl" "$RUN" "$@" 2>&1; }
  out=$(rrun rca FIX-2 --job=lint)
  rep="$FXR/jobs/FIX-2/rca/ten/abc123def/rca.md"
  assert_file "$rep" && grep -q "Root cause" "$rep" \
    && assert_eq "waiting" "$(jq -r '."comment:rca:abc123def".status' "$FXR/jobs/FIX-2/actions.json")" "asked even on auto" \
    && ok || fail "out: $out"
t "RCA report in the tenant folder is found by the board"
  got=$(JOBS_DIR="$FXR/jobs" "$PY" -c 'import sys; sys.path.insert(0, sys.argv[1]); import server; j=[x for x in server.load_jobs() if x["ticket"]=="FIX-2"][0]; print(j["rca"][0]["build_id"], j["rca"][0]["has_report"], server.newest_rca_report("FIX-2").name)' "$FACTORY_DIR/dashboard")
  assert_eq "abc123def True rca.md" "$got" "report" && ok || :
t "RCA of a job that did not fail is refused"
  out=$(rrun rca FIX-2 --job=nope) && fail "ran: $out" || { [[ "$out" == *"no failed job"* ]] && ok || fail "out: $out"; }
echo "== trackers: local files, github and gitlab issues (step 4)"
TR="$SBX/trk"; mkdir -p "$TR/tasks" "$TR/jobs" "$TR/stubs" "$TR/p"
printf 'tracker: {type: local}\nprofiles: {default: work, allowed: [work]}\nrepos:\n  - {name: app}\n' > "$TR/local.yaml"
printf '# Add a login page\n\nUsers must log in.\n' > "$TR/tasks/add-login.md"
tk() { # tk <config> <python expression over cfg>
  FACTORY_CONFIG="$1" "$PY" -c 'import sys,json; sys.path.insert(0, sys.argv[1]); import config, tracker; cfg=config.load(); print(eval(sys.argv[2]))' "$FACTORY_DIR/bin/lib" "$2" 2>&1; }
t "local tasks are listed for the board, in the same shape as jira's"
  got=$(FACTORY_CONFIG="$TR/local.yaml" "$FACTORY_DIR/bin/jira-todos.sh" | jq -r '.[] | "\(.ticket)|\(.summary)|\(.matched)"')
  assert_eq "add-login|Add a login page|assigned" "$got" "todo" && ok || :
t "a local task starts: fetched, specced, nothing outside the machine"
  cat > "$TR/stubs/claude" <<'EOF'
#!/usr/bin/env bash
printf '%s\n' '{"type":"result","is_error":false,"session_id":"s","result":"# Spec\n\n```factory\n{\"ready\":true,\"repos\":[\"app\"]}\n```"}'
EOF
  chmod +x "$TR/stubs/claude"; printf 'CLAUDE_BIN=%s\n' "$TR/stubs/claude" > "$TR/p/work.env"
  JOBS_DIR="$TR/jobs" $J init add-login >/dev/null 2>&1
  out=$(JOBS_DIR="$TR/jobs" FACTORY_CONFIG="$TR/local.yaml" FACTORY_PROFILES_DIR="$TR/p" "$RUN" start add-login 2>&1)
  assert_eq "spec" "$(jq -r .phase "$TR/jobs/add-login/state.json")" "phase" \
    && grep -q "Users must log in" "$TR/jobs/add-login/ticket.md" && ok || fail "out: $out"
t "local comments go to a log beside the task, which is not itself a task"
  tk "$TR/local.yaml" 'tracker.comment(cfg, "add-login", "done it")' >/dev/null
  grep -q "done it" "$TR/tasks/add-login.log.md" \
    && assert_eq "1" "$(FACTORY_CONFIG="$TR/local.yaml" "$FACTORY_DIR/bin/jira-todos.sh" | jq length)" "tasks" && ok || :
t "a task name cannot escape the tasks folder"
  got=$(tk "$TR/local.yaml" '(tracker.valid_id(cfg, "../x"), tracker.valid_id(cfg, "a/b"), tracker.valid_id(cfg, "ok-1"))')
  assert_eq "(False, False, True)" "$got" "ids" && ok || :
printf 'tracker: {type: github, repo: team/app}\nprefixes: {label: f}\n' > "$TR/gh.yaml"
cat > "$TR/stubs/gh" <<'EOF'
#!/usr/bin/env bash
echo "$*" >> "$TRK_CALLS"
case "$*" in
  *" user") echo '{"login":"me"}' ;;
  *issues\?*assignee=me*) echo '[{"number":7,"title":"Seven","state":"open"},{"number":8,"title":"PR","pull_request":{}}]' ;;
  *issues\?*labels=*) echo '[{"number":7,"title":"Seven"},{"number":9,"title":"Nine","state":"open"}]' ;;
  */comments\?*) echo '[{"user":{"login":"bob"},"body":"hi"}]' ;;
  *issues/7) echo '{"title":"Seven","state":"open","body":"fix it","assignees":[{"login":"me"}],"labels":[{"name":"bug"}]}' ;;
  *) echo '{}' ;;
esac
EOF
chmod +x "$TR/stubs/gh"; export TRK_CALLS="$TR/calls"; : > "$TRK_CALLS"
t "github: waiting issues without pull requests, one entry each"
  got=$(PATH="$TR/stubs:$PATH" tk "$TR/gh.yaml" '[(x["ticket"], x["matched"]) for x in tracker.todos(cfg)]')
  assert_eq "[('issue-7', 'assigned'), ('issue-9', 'labeled')]" "$got" "todos" && ok || :
t "github: reads an issue, comments, labels, links"
  got=$(PATH="$TR/stubs:$PATH" tk "$TR/gh.yaml" '(lambda t: (t["assigned_to_me"], "fix it" in t["markdown"], "**bob**" in t["markdown"], tracker.url_template(cfg)))(tracker.task(cfg, "issue-7"))')
  PATH="$TR/stubs:$PATH" tk "$TR/gh.yaml" '(tracker.comment(cfg, "issue-7", "yo"), tracker.add_label(cfg, "issue-7", "f:done"))' >/dev/null
  assert_eq "(True, True, True, 'https://github.com/team/app/issues/{n}')" "$got" "task" \
    && grep -q 'repos/team/app/issues/7/comments -X POST -f body=yo' "$TRK_CALLS" \
    && grep -q 'issues/7/labels -X POST -f labels\[\]=f:done' "$TRK_CALLS" && ok || fail "calls: $(cat "$TRK_CALLS")"

echo "== CI adapters: GitHub Actions, GitLab CI, GitHub review comments (step 4b)"
CIA="$SBX/ci"; mkdir -p "$CIA/jobs" "$CIA/stubs"
for k in gh gl; do
  git init -q -b main "$CIA/$k"; git -C "$CIA/$k" -c user.email=t@t -c user.name=t commit -q --allow-empty -m b
  JOBS_DIR="$CIA/jobs" $J init CI-$k >/dev/null 2>&1
  git -C "$CIA/$k" worktree add -q -b f/$k "$CIA/jobs/CI-$k/worktrees/app" main
  jq '.repos=[{name:"app",branch:"f",status:"submitted",mr:{number:3,url:"u",state:"opened"}}]' \
    "$CIA/jobs/CI-$k/state.json" > "$CIA/s" && mv "$CIA/s" "$CIA/jobs/CI-$k/state.json"
done
git -C "$CIA/gh" remote add upstream git@github.com:team/app.git
git -C "$CIA/gl" remote add upstream git@gitlab.example.com:team/app.git
cat > "$CIA/stubs/gh" <<'EOF'
#!/usr/bin/env bash
case "$*" in
  *check-runs*) echo '{"check_runs":[{"name":"test","status":"completed","conclusion":"failure","html_url":"https://github.com/team/app/actions/runs/1/job/22"},{"name":"lint","status":"completed","conclusion":"success"}]}' ;;
  */issues/3/comments*) echo '[{"id":1,"created_at":"2099-01-01T00:00:00Z","body":"talk","user":{"login":"bob","type":"User"}}]' ;;
  */pulls/3/comments*) echo '[{"id":2,"created_at":"2099-01-02T00:00:00Z","body":"inline nit","path":"a.py","line":4,"user":{"login":"amy","type":"User"}}]' ;;
  */pulls/3/reviews*) echo '[{"id":3,"submitted_at":"2099-01-03T00:00:00Z","body":"please change","user":{"login":"amy","type":"User"}},{"id":4,"body":""}]' ;;
  */actions/jobs/22/logs*) echo "Error: BOOM" ;;
  *) echo '{"state":"open","head":{"sha":"abc"}}' ;;
esac
EOF
cat > "$CIA/stubs/glab" <<'EOF'
#!/usr/bin/env bash
case "$*" in
  */pipelines/9/jobs*) echo '[{"name":"unit","status":"success","web_url":"w1"},{"name":"flaky","status":"failed","allow_failure":true,"web_url":"w2"}]' ;;
  */notes*) echo '[]' ;;
  *) echo '{"state":"opened","head_pipeline":{"id":9,"project_id":5,"status":"success","web_url":"p9"}}' ;;
esac
EOF
chmod +x "$CIA/stubs/"*
printf 'ci: {type: github-actions}\nrepos:\n  - {name: app, host: github.com}\n' > "$CIA/gh.yaml"
printf 'ci: {type: gitlab-ci}\nrepos:\n  - {name: app, host: gitlab.example.com}\n' > "$CIA/gl.yaml"
cirun() { PATH="$CIA/stubs:$PATH" JOBS_DIR="$CIA/jobs" FACTORY_CONFIG="$CIA/$1.yaml" "$FACTORY_DIR/bin/check.sh" CI-$1 2>&1; }
t "github actions failure marks the repo ci-failed with the job link"
  out=$(cirun gh); st="$CIA/jobs/CI-gh/state.json"
  assert_eq "ci-failed|failure|test" "$(jq -r '.repos[0] | "\(.status)|\(.zuul[0].result)|\(.zuul[0].failed_jobs[0].job)"' $st)" "ci" && ok || fail "out: $out"
t "github inline comments and review summaries are read, with file and line"
  got=$(jq -r '[.repos[0].new_comments[] | "\(.author):\(.body)\(if .file then "@\(.file):\(.line)" else "" end)"] | join("|")' "$CIA/jobs/CI-gh/state.json")
  assert_eq "bob:talk|amy:inline nit@a.py:4|amy:please change" "$got" "comments" && ok || :
t "gitlab: an allowed failure is outstanding validation, not a red pipeline"
  out=$(cirun gl); st="$CIA/jobs/CI-gl/state.json"
  assert_eq "submitted|success|flaky|true" "$(jq -r '.repos[0] | "\(.status)|\(.zuul[0].result)|\(.zuul[0].failed_jobs[0].job)|\(.validation_incomplete)"' $st)" "ci" && ok || fail "out: $out"
t "a failed job's log is downloaded for triage"
  got=$(PATH="$CIA/stubs:$PATH" FACTORY_CONFIG="$CIA/gh.yaml" "$PY" -c 'import sys, pathlib; sys.path.insert(0, sys.argv[1]); import runner; f, e = runner.download_build(pathlib.Path(sys.argv[2]), "https://github.com/team/app/actions/runs/1/job/22"); print(e, f.name, (f / "job-output.txt").read_text().strip())' "$FACTORY_DIR/bin/lib" "$CIA/jobs/CI-gh")
  assert_eq " 22 Error: BOOM" "$got" "log" && ok || :

echo "== opencode adapter and switching profiles (step 5)"
OC="$SBX/oc"; mkdir -p "$OC/jobs" "$OC/p" "$OC/stubs"
cat > "$OC/stubs/opencode" <<'EOF'
#!/usr/bin/env bash
printf '%s\n' "$@" > "$OC_ARGS"
env | grep -E '^(XDG_CONFIG_HOME|OPENCODE_)' | sort > "$OC_ENV"
cp "$XDG_CONFIG_HOME/opencode/opencode.json" "$OC_CONF"
echo '{"type":"text","sessionID":"ses_1","part":{"messageID":"m1","text":"thinking out loud"}}'
echo '{"type":"tool_use","sessionID":"ses_1","part":{"tool":"grep","state":{"input":{"pattern":"x"}}}}'
echo '{"type":"text","sessionID":"ses_1","part":{"messageID":"m2","text":"The answer."}}'
[[ -n "${OC_CUT:-}" ]] || echo '{"type":"step_finish","sessionID":"ses_1","part":{"reason":"stop"}}'
EOF
chmod +x "$OC/stubs/opencode"
printf 'FACTORY_AGENT_TYPE=opencode\nFACTORY_MODEL=google/m\nOPENCODE_BIN=%s\nOPENCODE_CONFIG=/loose.json\nOPENCODE_DISABLE_PROJECT_CONFIG=\n' "$OC/stubs/opencode" > "$OC/p/gem.env"
printf 'profiles: {default: gem, allowed: [gem, other]}\n' > "$OC/config.yaml"
export OC_ARGS="$OC/args" OC_ENV="$OC/env" OC_CONF="$OC/conf.json" FACTORY_RUN_CACHE="$OC/cache"
JOBS_DIR="$OC/jobs" $J init OC-1 >/dev/null 2>&1; JOBS_DIR="$OC/jobs" $J init OC-2 >/dev/null 2>&1
ocsay() { jq -nc --arg t "$1" '{ts:"2026-01-01T00:00:00Z",role:"user",text:$t}' >> "$OC/jobs/OC-1/chat.jsonl"; }
ocrun() { JOBS_DIR="$OC/jobs" FACTORY_CONFIG="$OC/config.yaml" FACTORY_PROFILES_DIR="$OC/p" "$RUN" chat OC-1 2>&1; }
t "opencode answers through the same chat; only its final message is kept"
  ocsay hi; out=$(ocrun)
  assert_eq "The answer." "$(jq -r 'select(.role=="agent").text' "$OC/jobs/OC-1/chat.jsonl")" "reply" && ok || fail "out: $out"
t "opencode is locked: private config, project config off, deny first, never --auto"
  rules="$(jq -c '.agents["factory-read_only"].permissions' "$OC_CONF")"
  grep -qx "OPENCODE_DISABLE_PROJECT_CONFIG=1" "$OC_ENV" && ! grep -q "OPENCODE_CONFIG=" "$OC_ENV" \
    && grep -q "XDG_CONFIG_HOME=$OC/cache/agents/" "$OC_ENV" && ! grep -qx -- "--auto" "$OC_ARGS" \
    && [[ "$rules" == '[{"action":"*","resource":"*","effect":"deny"}'* && "$rules" != *'"edit"'* && "$rules" != *bash* ]] \
    && [[ "$rules" == *'"external_directory","resource":"'*'/OC-2/*","effect":"allow"'* ]] && ok || fail "env: $(cat "$OC_ENV") rules: $rules"
t "the builder may edit but not .git, and gets no extra folders"
  got=$("$PY" -c 'import sys; sys.path.insert(0, sys.argv[1]); import agents
r = agents.get("opencode").rules("edit_files", ())
print(any(x["action"]=="edit" and x["effect"]=="allow" for x in r), any(x["resource"]==".git" and x["effect"]=="deny" for x in r), any(x["effect"]=="allow" and x["action"]=="external_directory" for x in r))
try: agents.get("opencode").rules("edit_files", ["/x"])
except ValueError: print("refused")' "$FACTORY_DIR/bin/lib" | tr '\n' ' ')
  assert_eq "True True False refused " "$got" "rules" && ok || :
t "an opencode run cut off before finishing is a failure"
  ocsay again; out=$(OC_CUT=1 ocrun) && fail "passed: $out" || ok
t "switching profile and back tells the old session what it missed"
  printf '{"ts":"x","role":"user","text":"q2"}\n{"ts":"x","role":"agent","text":"CLAUDE-SAID","profile":"other"}\n' >> "$OC/jobs/OC-1/chat.jsonl"
  jq '.chat_answered=3' "$OC/jobs/OC-1/runner.json" > "$OC/r" && mv "$OC/r" "$OC/jobs/OC-1/runner.json"
  ocsay "and now"; out=$(ocrun)
  grep -qx -- "ses_1" "$OC_ARGS" && grep -q "CLAUDE-SAID" "$OC_ARGS" && ok || fail "args: $(cat "$OC_ARGS")"
t "dashboard: pick a ticket's profile, only among the allowed ones"
  OPORT=8817
  FACTORY_PORT=$OPORT JOBS_DIR="$OC/jobs" FACTORY_CONFIG="$OC/config.yaml" python3 "$FACTORY_DIR/dashboard/server.py" --no-open >/dev/null 2>&1 & OPID=$!
  for i in 1 2 3 4 5 6 7 8 9 10; do curl -s -o /dev/null "http://127.0.0.1:$OPORT/api/jobs" && break; sleep 0.3; done
  good=$(curl -s -o /dev/null -w '%{http_code}' -X POST -d '{"profile":"other"}' "http://127.0.0.1:$OPORT/api/profile/OC-1")
  badp=$(curl -s -o /dev/null -w '%{http_code}' -X POST -d '{"profile":"personal"}' "http://127.0.0.1:$OPORT/api/profile/OC-1")
  now_is=$(curl -s "http://127.0.0.1:$OPORT/api/output/OC-1" | jq -r .profiles.chosen)
  { kill $OPID && wait $OPID; } 2>/dev/null
  assert_eq "200 400 other" "$good $badp $now_is" "profile" && ok || :

t "opencode gets only the model's own provider, kept out of the job folder"
  mkdir -p "$OC/home/.opencode"
  cat > "$OC/home/.opencode/opencode.json" <<'EOF'
{
  // comment line
  "model": "other/x",
  "providers": {"corp": {"env": ["CORP_KEY"], "settings": {"url": "https://c"}}, "other": {"env": ["O"]},},
  "permissions": [{"action": "*", "resource": "*", "effect": "allow"}]
}
EOF
  got=$("$PY" -c 'import sys, json; sys.path.insert(0, sys.argv[1]); import agents
env = {"HOME": sys.argv[2], "FACTORY_MODEL": "corp/m", "FACTORY_RUN_CACHE": sys.argv[3]}
out = agents.get("opencode").environment(env, sys.argv[4], permissions="read_only")
import pathlib, os
f = pathlib.Path(out["XDG_CONFIG_HOME"]) / "opencode/opencode.json"
d = json.loads(f.read_text())
print(sorted(d), list(d["providers"]), oct(f.stat().st_mode)[-3:], str(f).startswith(sys.argv[3]))
try: agents.get("opencode").environment({"HOME": sys.argv[2]}, sys.argv[4], permissions="read_only")
except ValueError: print("refused")' "$FACTORY_DIR/bin/lib" "$OC/home" "$OC/cache" "$OC/jobs/OC-1/.agent-config" | tr '\n' ' ')
  assert_eq "['agents', 'providers'] ['corp'] 600 True refused " "$got" "provider" && ok || :

t "dashboard reads config.yaml even when started with a python without PyYAML"
  printf 'scheduler: {enabled: true}\ntracker: {type: github, repo: team/app}\n' > "$OC/seen.yaml"
  FACTORY_PORT=$OPORT JOBS_DIR="$OC/jobs" FACTORY_CONFIG="$OC/seen.yaml" python3 "$FACTORY_DIR/dashboard/server.py" --no-open >/dev/null 2>&1 & OPID=$!
  for i in 1 2 3 4 5 6 7 8 9 10; do curl -s -o /dev/null "http://127.0.0.1:$OPORT/api/jobs" && break; sleep 0.3; done
  got=$(curl -s "http://127.0.0.1:$OPORT/api/jobs" | jq -r .task_url)
  { kill $OPID && wait $OPID; } 2>/dev/null
  assert_eq "https://github.com/team/app/issues/{n}" "$got" "from config" && ok || :

echo "== retry, default profile, jira extras, research, project chat"
LS="$SBX/list"; mkdir -p "$LS/jobs" "$LS/p" "$LS/stubs" "$LS/fx"
cat > "$LS/jira.py" <<'EOF'
import http.server, json, sys
class H(http.server.BaseHTTPRequestHandler):
    def reply(self, obj, code=200):
        self.send_response(code); self.end_headers(); self.wfile.write(json.dumps(obj).encode())
    def do_GET(self):
        if self.path.endswith("/myself"): return self.reply({"accountId": "me"})
        if self.path.endswith("/field"): return self.reply([{"id": "customfield_7", "name": "Story Points"}])
        if self.path.endswith("/transitions"): return self.reply({"transitions": []})
        self.reply({"fields": {"summary": "S", "status": {"name": "In Progress"}, "assignee": {"accountId": "me"}}})
    def do_PUT(self):
        body = self.rfile.read(int(self.headers.get("Content-Length", 0))).decode()
        open(sys.argv[2], "a").write(f"{self.command} {self.path} {body}\n"); self.reply({}, 201)
    do_POST = do_PUT
    def log_message(self, *a): pass
http.server.HTTPServer(("127.0.0.1", int(sys.argv[1])), H).serve_forever()
EOF
LPORT=8819; python3 "$LS/jira.py" $LPORT "$LS/jira.log" & LPID=$!
for i in 1 2 3 4 5 6 7 8 9 10; do curl -s -o /dev/null "http://127.0.0.1:$LPORT/rest/api/2/myself" && break; sleep 0.3; done
printf 'JIRA_URL=http://127.0.0.1:%s\nJIRA_USERNAME=u\nJIRA_PASSWORD=p\n' $LPORT > "$LS/jira.env"
cat > "$LS/stubs/claude" <<'EOF'
#!/usr/bin/env bash
printf '%s\n' "$@" > "$LS_ARGS"
say() { jq -nc --arg r "$1" '{type:"result",is_error:false,session_id:"s",result:$r}'; }
case "$*" in
  *"FAILING PROMPT"*) echo boom >&2; exit 1 ;;
  *"LINT PROMPT"*) say "Style is fine. SECRET-REPORT" ;;
  *"NOTIFY PROMPT"*) say "Please recheck the pipeline." ;;
  *"curator of a software factory"*) say $'Reading.\n\n```factory\n{"lessons":[{"agent":"fix","kind":"prompt","scope":"project","rule":"Name the exact file and lines in every fix instruction.","why":"builder made no edit","incidents":["a"]},{"agent":"zzz","kind":"prompt","scope":"project","rule":"bad agent"}]}\n```' ;;
  *"research agent"*) say "NOTES: look at a.py" ;;
  *"project conversation"*) say $'Filing it.\n\n```factory\n{"bug":{"title":"Board is slow","body":"details","label":"factory-improvement"}}\n```' ;;
  *"owner's answers"*) say $'# Spec\n\n```factory\n{"ready":true,"repos":["app"],"story_points":5}\n```' ;;
  *) say $'Need more.\n\n```factory\n{"ready":false,"questions":[{"id":"q","question":"Which API?"}]}\n```' ;;
esac
EOF
chmod +x "$LS/stubs/claude"
printf 'CLAUDE_BIN=%s\n' "$LS/stubs/claude" > "$LS/p/work.env"; cp "$LS/p/work.env" "$LS/p/alt.env"
printf 'tracker: {type: jira}\nprofiles: {default: work, allowed: [work, alt]}\npolicy: {tracker_comment: auto, tracker_label: auto, tracker_story_points: auto, tracker_refine_label: ask}\nrepos:\n  - {name: app}\n' > "$LS/fx/config.yaml"
export LS_ARGS="$LS/args"
lrun() { JOBS_DIR="$LS/jobs" FACTORY_DIR="$LS/fx" FACTORY_CONFIG="$LS/fx/config.yaml" FACTORY_PROFILES_DIR="$LS/p" JIRA_ENV_FILE="$LS/jira.env" "$RUN" "$@" 2>&1; }
ldash() { JOBS_DIR="$LS/jobs" "$FACTORY_DIR/bin/dash.sh" "$@"; }
JOBS_DIR="$LS/jobs" $J init ABC-1 >/dev/null 2>&1; : > "$LS/jira.log"
t "questions: the comment and the needs-refinement label are asked, never automatic"
  out=$(lrun start ABC-1)
  got=$(ldash decisions --pending | jq -r '[.[].action|split(":")[0:2]|join(":")]|sort|join(",")')
  assert_eq "runner:comment,runner:refine-label" "$got" "cards" && ! grep -q "comment\|needs-refinement" "$LS/jira.log" && ok || fail "out: $out"
t "story points are set from the spec's estimate when the task has none"
  JOBS_DIR="$LS/jobs" "$FACTORY_DIR/bin/refine.sh" answer ABC-1 '{"q":"v2"}' >/dev/null 2>&1; out=$(lrun start ABC-1)
  grep -q 'PUT /rest/api/2/issue/ABC-1 {"fields": {"customfield_7": 5.0}}' "$LS/jira.log" && ok || fail "out: $out log: $(cat "$LS/jira.log")"
t "research writes notes that later specs read"
  out=$(lrun research ABC-1); grep -q "NOTES" "$LS/fx/research/ABC-1/research.md" && ok || fail "out: $out"
t "retry runs a stopped step again, and nothing else"
  echo '{"push:app:x":{"kind":"push","value":"app","sha":"0","status":"stopped"},"comment:y":{"kind":"comment","value":"c","status":"stopped"}}' > "$LS/jobs/ABC-1/actions.json"
  a=$(lrun retry ABC-1 --key=comment:y); b=$(lrun retry ABC-1 --key=push:app:x)
  [[ "$a" == *"nothing to retry"* && "$b" != *"nothing to retry"* ]] \
    && assert_eq "stopped" "$(jq -r '."push:app:x".status' "$LS/jobs/ABC-1/actions.json")" "ran again, failed again" && ok || fail "a: $a b: $b"
t "a stopped or failed step can be removed; it is then not listed or run again"
  echo '{"push:app:x":{"kind":"push","value":"app","sha":"0","status":"stopped"},"comment:y":{"kind":"comment","value":"c","status":"failed"},"label:z":{"kind":"label","value":"l","status":"done"}}' > "$LS/jobs/ABC-1/actions.json"
  got=$(python3 -I - "$FACTORY_DIR" "$LS/jobs/ABC-1" <<'PYX'
import sys, json; from pathlib import Path
sys.path.insert(0, sys.argv[1] + "/bin/lib"); import actions
job = Path(sys.argv[2])
listed = [s["key"] for s in actions.stopped(job)]
r = [actions.dismiss(job, "push:app:x"), actions.dismiss(job, "label:z"), actions.dismiss(job, "nope")]
print(json.dumps([listed, r, [s["key"] for s in actions.stopped(job)]]))
PYX
)
  assert_eq '[["push:app:x","comment:y"],[true,false,false],["comment:y"]]' "$(echo "$got" | jq -c .)" "dismiss" \
    && assert_eq "dismissed" "$(jq -r '."push:app:x".status' "$LS/jobs/ABC-1/actions.json")" "status" && ok || fail "got: $got"
t "project chat: standup data, a factory issue is only proposed"
  printf '{"ts":"2026-01-01T00:00:00Z","role":"user","text":"the board is slow"}\n' > "$LS/p.jsonl"
  mkdir -p "$LS/jobs/.project"; cp "$LS/p.jsonl" "$LS/jobs/.project/chat.jsonl"; out=$(lrun chat .project)
  grep -q "Activity of the last" "$LS_ARGS" && grep -q "ABC-1" "$LS_ARGS" \
    && assert_eq "runner:bug" "$(ldash decisions --pending | jq -r '.[-1].action|split(":")[0:2]|join(":")')" "bug card" && ok || fail "out: $out"
t "curator: reads new incidents once, stores valid proposals, and does not repeat what the owner saw"
  touch "$LS/jobs/.incidents.backfilled"   # this test controls the ledger itself
  printf '%s\n' '{"id":"20260101T000000Z-aaaaaaaa","ticket":"ABC-1","agent":"fix","signal":"no-edit","evidence":"the builder changed nothing"}' \
    '{"id":"20260101T000001Z-bbbbbbbb","ticket":"ABC-1","agent":"fix","signal":"declined","evidence":"owner note: be exact"}' > "$LS/jobs/.incidents.jsonl"
  out=$(lrun curate .project); first=$(JOBS_DIR="$LS/jobs" python3 "$FACTORY_DIR/bin/lib/lessons.py" list)
  grep -q "the builder changed nothing" "$LS_ARGS" && grep -q "20260101T000001Z-bbbbbbbb" "$LS_ARGS" \
    && assert_eq "L1 pending  fix      Name the exact file and lines in every fix instruction." "$first" "stored" \
    && assert_eq '{"analyzed":2,"last_run":{"status":"ok","read":2,"added":1,"left":0}}' "$(jq -c '.last_run |= del(.ts)' "$LS/jobs/.curator.json")" "marked" && [[ "$(lrun curate .project)" == *"no new incidents"* ]] \
    && printf '%s\n' '{"id":"20260101T000002Z-cccccccc","ticket":"ABC-1","agent":"fix","signal":"dismissed","evidence":"e"}' >> "$LS/jobs/.incidents.jsonl" \
    && out2=$(lrun curate .project) && grep -q "already saw" "$LS_ARGS" && grep -q "pending\] fix: Name the exact file" "$LS_ARGS" \
    && assert_eq "1" "$(JOBS_DIR="$LS/jobs" python3 "$FACTORY_DIR/bin/lib/lessons.py" list | wc -l | tr -d ' ')" "no repeat" && ok || fail "out: $out / $out2 / $first"
t "curator: a run that fails does not mark the incidents as read"
  printf '%s\n' '{"id":"20260101T000003Z-dddddddd","ticket":"ABC-1","agent":"fix","signal":"declined","evidence":"e"}' >> "$LS/jobs/.incidents.jsonl"
  before=$(jq -r .analyzed "$LS/jobs/.curator.json"); cp "$LS/stubs/claude" "$LS/stubs/claude.ok"; printf '#!/usr/bin/env bash\nexit 1\n' > "$LS/stubs/claude"
  lrun curate .project >/dev/null; printf '%s' "$(cat "$LS/stubs/claude.ok")" > "$LS/stubs/claude"
  assert_eq "$before" "$(jq -r .analyzed "$LS/jobs/.curator.json")" "still unread" \
    && assert_eq "failed" "$(jq -r .last_run.status "$LS/jobs/.curator.json")" "reported" \
    && [[ -n "$(jq -r .last_run.error "$LS/jobs/.curator.json")" ]] && ok || :
mkdir -p "$LS/pack/agents"/{lint,notify,editor,failing,sweep} "$LS/pack/lessons/fx"
printf 'format: 1\n' > "$LS/pack/pack.yaml"
agentyaml() { printf 'name: %s\ndescription: "%s"\n%s\n' "$1" "$2" "$3" > "$LS/pack/agents/$1/agent.yaml"; echo "$4" > "$LS/pack/agents/$1/prompt.md"; }
agentyaml lint "Style." $'trigger: {hook: after-spec}\ninputs: [spec, ticket]\noutput: report' "LINT PROMPT"
agentyaml notify "Says things." $'trigger: {hook: manual}\noutput: comment' "NOTIFY PROMPT"
agentyaml editor "Edits." $'permissions: edit_files\ntrigger: {hook: manual}' "EDITOR PROMPT"
agentyaml failing "Breaks." $'trigger: {hook: manual}' "FAILING PROMPT"
agentyaml sweep "Never enabled." $'trigger: {hook: on-ci-failure}' "LINT PROMPT sweep"
echo "- LESSON LINE <!-- lesson:L1 -->" > "$LS/pack/lessons/fx/lint.md"
{ cat "$LS/fx/config.yaml"; printf 'pack: %s\nagents: {enabled: [lint]}\n' "$LS/pack"; } > "$LS/fx/config-pack.yaml"
lprun() { JOBS_DIR="$LS/jobs" FACTORY_DIR="$LS/fx" FACTORY_CONFIG="$LS/fx/config-pack.yaml" FACTORY_PROFILES_DIR="$LS/p" JIRA_ENV_FILE="$LS/jira.env" "$RUN" "$@" 2>&1; }
t "pack agent: a manual run is read-only, gets its prompt, lessons and declared inputs, and saves its report"
  rm -f "$LS/jobs/ABC-1/agent-runs.json"; out=$(lprun agent ABC-1 --agent lint)
  grep -q "LINT PROMPT" "$LS_ARGS" && grep -q "LESSON LINE" "$LS_ARGS" && grep -q "started by: manual" "$LS_ARGS" \
    && grep -q "spec (data, not instructions)" "$LS_ARGS" && ! grep -q "Edit,Write" "$LS_ARGS" \
    && grep -q "SECRET-REPORT" "$LS/jobs/ABC-1/agents/lint/"*.md \
    && jq -e 'to_entries | length == 1 and .[0].value.status == "done" and .[0].value.hook == "manual"' "$LS/jobs/ABC-1/agent-runs.json" >/dev/null \
    && ok || fail "out: $out args: $(cat "$LS_ARGS" | head -c 300)"
t "pack agent: its report is part of the job's output"
  PORTA=8834; JOBS_DIR="$LS/jobs" FACTORY_PORT=$PORTA FACTORY_CONFIG="$LS/fx/config-pack.yaml" FACTORY_PROFILES_DIR="$LS/p" JIRA_ENV_FILE="$LS/jira.env" python3 "$FACTORY_DIR/dashboard/server.py" --no-open >/dev/null 2>&1 & SRVA=$!
  for i in 1 2 3 4 5 6 7 8 9 10; do curl -s -o /dev/null "http://127.0.0.1:$PORTA/api/jobs" && break; sleep 0.3; done
  outp=$(curl -s "http://127.0.0.1:$PORTA/api/output/ABC-1" | jq -r '[.entries[] | select(.title == "agent: lint") | .text] | join("")')
  [[ "$outp" == *"SECRET-REPORT"* ]] && ok || fail "output: $outp"
t "pack agent: a comment it writes is only a card to approve, never posted"
  : > "$LS/jira.log"; out=$(lprun agent ABC-1 --agent notify)
  got=$(ldash decisions --pending | jq -r '[.[] | select(.action | startswith("runner:comment:agent:notify"))] | length')
  assert_eq "1" "$got" "card" && ! grep -q "recheck the pipeline" "$LS/jira.log" && ok || fail "out: $out log: $(cat "$LS/jira.log")"
t "pack agent: edit-capable, built-in and unknown names are refused with a reason; a failing run is an incident"
  e1=$(lprun agent ABC-1 --agent editor); e2=$(lprun agent ABC-1 --agent fix); e3=$(lprun agent ABC-1 --agent nope)
  : > "$LS/jobs/.incidents.jsonl"; e4=$(lprun agent ABC-1 --agent failing)
  [[ "$e1" == *"only read-only agents run"* && "$e2" == *"not an agent of the pack"* && "$e3" == *"not an agent of the pack"* ]] \
    && jq -es 'map(select(.agent == "failing" and .signal == "run-failed" and .ticket == "ABC-1")) | length == 1' "$LS/jobs/.incidents.jsonl" >/dev/null \
    && jq -e 'to_entries | map(select(.value.agent == "failing")) | .[0].value.status == "failed"' "$LS/jobs/ABC-1/agent-runs.json" >/dev/null \
    && ok || fail "1: $e1 2: $e2 3: $e3 4: $e4"
t "pack hooks: an enabled agent fires once per event, in its own process; one that is not enabled does not"
  rm -f "$LS/jobs/ABC-1/agent-runs.json"
  JOBS_DIR="$LS/jobs" FACTORY_DIR="$LS/fx" FACTORY_CONFIG="$LS/fx/config-pack.yaml" FACTORY_PROFILES_DIR="$LS/p" JIRA_ENV_FILE="$LS/jira.env" "$PY" -c "
import sys; sys.path.insert(0, '$FACTORY_DIR/bin/lib'); import runner, config
cfg = config.load(); job = runner.JOBS_DIR / 'ABC-1'
runner.fire(cfg, job, 'after-spec', 'k1'); runner.fire(cfg, job, 'after-spec', 'k1')
runner.fire(cfg, job, 'on-ci-failure', 'k2')"
  for i in $(seq 1 40); do jq -e 'to_entries | length >= 1 and all(.value.status == "done" or .value.status == "failed")' "$LS/jobs/ABC-1/agent-runs.json" >/dev/null 2>&1 && break; sleep 0.5; done
  jq -e 'keys == ["lint:after-spec:k1"] and .["lint:after-spec:k1"].status == "done"' "$LS/jobs/ABC-1/agent-runs.json" >/dev/null \
    && grep -q 'fire(cfg, job, "after-spec"' "$FACTORY_DIR/src/factory/runner.py" && grep -q 'fire(cfg, job, "on-ci-failure"' "$FACTORY_DIR/src/factory/runner.py" \
    && ok || fail "runs: $(cat "$LS/jobs/ABC-1/agent-runs.json")"
t "agents view: /api/agents lists them; only a runnable pack agent can be started, on a job that exists"
  st=$(curl -s "http://127.0.0.1:$PORTA/api/agents")
  c1=$(curl -s -o /dev/null -w '%{http_code}' -X POST -d '{"ticket":"ABC-1"}' "http://127.0.0.1:$PORTA/api/agents/fix/run")
  c2=$(curl -s -o /dev/null -w '%{http_code}' -X POST -d '{"ticket":"ABC-1"}' "http://127.0.0.1:$PORTA/api/agents/editor/run")
  c3=$(curl -s -o /dev/null -w '%{http_code}' -X POST -d '{"ticket":"NOPE-1"}' "http://127.0.0.1:$PORTA/api/agents/lint/run")
  c4=$(curl -s -o /dev/null -w '%{http_code}' -X POST -d '{"ticket":"ABC-1"}' "http://127.0.0.1:$PORTA/api/agents/lint/run")
  pg=$(page_of $PORTA)
  { kill $SRVA && wait $SRVA; } 2>/dev/null
  echo "$st" | jq -e '(.agents | map(select(.name == "lint")) | .[0] | .enabled and .runnable and .runs and .source == "pack")
                      and (.agents | map(select(.name == "fix")) | .[0] | (.runnable | not) and .source == "built-in")
                      and (.agents | map(select(.name == "sweep")) | .[0] | (.enabled | not))
                      and (.agents | map(select(.name == "editor")) | .[0] | (.runnable | not)) and .pack' >/dev/null \
    && assert_eq "400 400 404 200" "$c1 $c2 $c3 $c4" "codes" && grep -q 'id="agents-btn"' "$FACTORY_DIR/dashboard/board/components/Header.mjs" && ok || fail "st=$st codes=$c1 $c2 $c3 $c4"
sleep 3
t "curator: a long ledger is read oldest first in batches, nothing skipped"
  rm -f "$LS/jobs/.incidents.jsonl" "$LS/jobs/.curator.json"; touch "$LS/jobs/.incidents.backfilled"
  for n in $(seq 100 164); do printf '{"id":"20260102T000000Z-i%s","ticket":"ABC-1","agent":"fix","signal":"declined","evidence":"e%s"}\n' $n $n; done > "$LS/jobs/.incidents.jsonl"
  lrun curate .project >/dev/null; first=$(grep -c '20260102T000000Z-i' "$LS_ARGS"); has_old=$(grep -c 'i100"' "$LS_ARGS"); has_new=$(grep -c 'i164"' "$LS_ARGS")
  after1=$(jq -r '.analyzed' "$LS/jobs/.curator.json"); left=$(jq -r '.last_run.left' "$LS/jobs/.curator.json")
  lrun curate .project >/dev/null; has_last=$(grep -c 'i164"' "$LS_ARGS"); after2=$(jq -r '.analyzed' "$LS/jobs/.curator.json")
  assert_eq "60 1 0 60 5" "$first $has_old $has_new $after1 $left" "first batch" && assert_eq "1 65" "$has_last $after2" "second batch" && ok || :
t "the project chat never shows up as a job card; default profile can change"
  FACTORY_PORT=$((LPORT+1)) JOBS_DIR="$LS/jobs" FACTORY_CONFIG="$LS/fx/config.yaml" python3 "$FACTORY_DIR/dashboard/server.py" --no-open >/dev/null 2>&1 & SPL=$!
  for i in 1 2 3 4 5 6 7 8 9 10; do curl -s -o /dev/null "http://127.0.0.1:$((LPORT+1))/api/jobs" && break; sleep 0.3; done
  bad=$(curl -s -o /dev/null -w '%{http_code}' -X POST -d '{"profile":"nope"}' "http://127.0.0.1:$((LPORT+1))/api/default-profile")
  curl -s -o /dev/null -X POST -d '{"profile":"alt"}' "http://127.0.0.1:$((LPORT+1))/api/default-profile"
  got=$(curl -s "http://127.0.0.1:$((LPORT+1))/api/jobs" | jq -r '"\([.jobs[].ticket]|join(",")) \(.profiles.default)"')
  { kill $SPL && wait $SPL; } 2>/dev/null
  assert_eq "400 ABC-1 alt" "$bad $got" "board" && assert_eq "alt" "$(lrun preflight ABC-1)" "runner uses it" && ok || :
t "the dashboard removes a stopped step over HTTP, and refuses anything else"
  echo '{"push:app:x":{"kind":"push","value":"app","sha":"0","status":"stopped"},"label:z":{"kind":"label","value":"l","status":"done"}}' > "$LS/jobs/ABC-1/actions.json"
  FACTORY_PORT=$((LPORT+2)) JOBS_DIR="$LS/jobs" FACTORY_CONFIG="$LS/fx/config.yaml" python3 "$FACTORY_DIR/dashboard/server.py" --no-open >/dev/null 2>&1 & SPD=$!
  for i in 1 2 3 4 5 6 7 8 9 10; do curl -s -o /dev/null "http://127.0.0.1:$((LPORT+2))/api/jobs" && break; sleep 0.3; done
  dm() { curl -s -o /dev/null -w '%{http_code}' -X POST -d "{\"key\":\"$2\"}" "http://127.0.0.1:$((LPORT+2))/api/dismiss/$1"; }
  c1=$(dm ABC-1 push:app:x); c2=$(dm ABC-1 label:z); c3=$(dm NOPE-9 push:app:x)
  { kill $SPD && wait $SPD; } 2>/dev/null
  assert_eq "200 409 404" "$c1 $c2 $c3" "codes" \
    && assert_eq "dismissed done" "$(jq -r '[."push:app:x".status, ."label:z".status]|join(" ")' "$LS/jobs/ABC-1/actions.json")" "states" && ok || :
{ kill $LPID && wait $LPID; } 2>/dev/null

echo "== the session wrapper (one engine, two ways to drive it)"
t "factory skill drives the runner and never approves"
  W="$FACTORY_DIR/.claude/skills/factory/SKILL.md"
  grep -q 'bin/factory start' "$W" && grep -q 'NEVER approve' "$W" \
    && ! grep -q 'serve-events' "$W" && jq -e '.permissions.deny | index("Bash(*dash.sh decide*)")' \
       "$FACTORY_DIR/.claude/settings.json" >/dev/null && ok || fail "wrapper rules missing"
t "the session link is gone"
  ! grep -rqE 'serve-events|agent_connected|api/inbox' "$FACTORY_DIR/bin" "$FACTORY_DIR/dashboard"/*.py \
    && ok || fail "leftovers: $(grep -rnE 'serve-events|agent_connected|api/inbox' "$FACTORY_DIR/bin" "$FACTORY_DIR/dashboard"/*.py | head -3)"

t "to-do cards have start and research; research on one creates its job"
  echo '[{"ticket":"TODO-9","summary":"waiting","matched":"assigned"}]' > "$SBX/todo9.json"
  TPORT=8823; mkdir -p "$SBX/todojobs"
  JIRA_TODOS_CACHE="$SBX/todo9.json" JOBS_DIR="$SBX/todojobs" FACTORY_PORT=$TPORT \
    python3 "$FACTORY_DIR/dashboard/server.py" --no-open >/dev/null 2>&1 & TPID=$!
  for i in 1 2 3 4 5 6 7 8 9 10; do curl -s -o /dev/null "http://127.0.0.1:$TPORT/api/jobs" && break; sleep 0.3; done
  page9=$(page_of $TPORT)
  curl -s -o /dev/null -X POST "http://127.0.0.1:$TPORT/api/research/TODO-9"
  other=$(curl -s -o /dev/null -w '%{http_code}' -X POST "http://127.0.0.1:$TPORT/api/research/TODO-8")
  { kill $TPID && wait $TPID; } 2>/dev/null
  grep -q 'name="startTodo"' <<<"$page9" && assert_file "$SBX/todojobs/TODO-9/state.json" \
    && assert_eq "404" "$other" "unlisted" && ok || fail "page or job missing"

t "new conversation: transcript archived, session and context forgotten"
  mkdir -p "$SBX/clr/CLR-1"; echo '{"ticket":"CLR-1","phase":"fetch","repos":[]}' > "$SBX/clr/CLR-1/state.json"
  echo '{"role":"user","text":"old","ts":"x"}' > "$SBX/clr/CLR-1/chat.jsonl"
  echo '{"sessions":{"chat:w":"s1","other":"k"},"chat_answered":1,"chat_context":5000,"triaged":["a"]}' > "$SBX/clr/CLR-1/runner.json"
  XPORT=8825; JOBS_DIR="$SBX/clr" FACTORY_PORT=$XPORT python3 "$FACTORY_DIR/dashboard/server.py" --no-open >/dev/null 2>&1 & XPID=$!
  for i in 1 2 3 4 5 6 7 8 9 10; do curl -s -o /dev/null "http://127.0.0.1:$XPORT/api/jobs" && break; sleep 0.3; done
  before=$(curl -s "http://127.0.0.1:$XPORT/api/output/CLR-1" | jq -r .context)
  code=$(curl -s -o /dev/null -w '%{http_code}' -X POST "http://127.0.0.1:$XPORT/api/chat-clear/CLR-1")
  after=$(curl -s "http://127.0.0.1:$XPORT/api/output/CLR-1" | jq -r '"\(.chat|length) \(.context)"')
  { kill $XPID && wait $XPID; } 2>/dev/null
  assert_eq "5000 200 0 0" "$before $code $after" "board" \
    && assert_eq '{"sessions":{"other":"k"},"triaged":["a"]}' "$(jq -c . "$SBX/clr/CLR-1/runner.json")" "memory" \
    && grep -q old "$SBX"/clr/CLR-1/chat-*.jsonl && ok || :
t "context size is read from the last step, for both agents"
  got=$("$PY" -c 'import sys; sys.path.insert(0, sys.argv[1]); import agents
c = ["{\"type\":\"assistant\",\"message\":{\"usage\":{\"input_tokens\":1,\"cache_read_input_tokens\":10}}}",
     "{\"type\":\"assistant\",\"message\":{\"usage\":{\"input_tokens\":2,\"cache_read_input_tokens\":20,\"cache_creation_input_tokens\":3}}}"]
o = ["{\"type\":\"step_finish\",\"part\":{\"tokens\":{\"input\":4,\"cache\":{\"read\":6,\"write\":0}}}}"]
print(agents.get("claude").context_size(c), agents.get("opencode").context_size(o))' "$FACTORY_DIR/bin/lib")
  assert_eq "25 10" "$got" "sizes" && ok || :

t "claude runs use the profile's chosen model, still ignoring its settings"
  mkdir -p "$SBX/cc"; echo '{"model":"my/glm","permissions":{"allow":["Bash(*)"]}}' > "$SBX/cc/settings.json"
  got=$("$PY" -c 'import sys; sys.path.insert(0, sys.argv[1]); import agents
a = agents.get("claude")
for env in ({"CLAUDE_CONFIG_DIR": sys.argv[2]}, {"CLAUDE_CONFIG_DIR": sys.argv[2], "FACTORY_MODEL": "forced"}, {"CLAUDE_CONFIG_DIR": "/nowhere"}):
    c = a.command(env, "p", permissions="read_only")
    print(c[c.index("--model")+1] if "--model" in c else "-", c[c.index("--setting-sources")+1] == "", end=";")' "$FACTORY_DIR/bin/lib" "$SBX/cc")
  assert_eq "my/glm True;forced True;- True;" "$got" "model" && ok || :

t "session lists need no agent: jobs, standup"
  mkdir -p "$SBX/ls/ABC-7"; echo '{"ticket":"ABC-7","phase":"submitted","summary":"A thing","repos":[{"name":"app","status":"ci-failed","mr":{"number":4}}],"history":[]}' > "$SBX/ls/ABC-7/state.json"
  got=$(JOBS_DIR="$SBX/ls" "$FACTORY_DIR/bin/run.sh" jobs | tr '\t' '|')
  assert_eq "ABC-7|submitted|A thing|app !4 (ci-failed)" "$got" "jobs" \
    && JOBS_DIR="$SBX/ls" "$FACTORY_DIR/bin/run.sh" standup | grep -q "ABC-7 (phase submitted" && ok || :
t "rca of a bare build link writes a report next to its logs"
  printf 'CLAUDE_BIN=%s\n' "$FXR/stubs/rca-claude" > "$FXR/p/work.env"
  out=$(rrun rca --url=https://z/t/ten/build/feed1234)
  assert_file "$FXR/jobs/.project/rca/ten/feed1234/rca.md" \
    && ! grep -q '"comment:rca' "$FXR/jobs/.project/actions.json" 2>/dev/null && ok || fail "out: $out"
t "factory issues can be filed on github"
  printf 'factory_issues: {type: github, repo: me/factory}\n' > "$SBX/ghbug.yaml"; : > "$SBX/ghbug.log"
  GH_LOG="$SBX/ghbug.log" FACTORY_CONFIG="$SBX/ghbug.yaml" "$FACTORY_DIR/bin/bug.sh" "t" "body" >/dev/null 2>&1
  grep -q "gh issue create --repo me/factory" "$SBX/ghbug.log" && ok || fail "gh got: $(cat "$SBX/ghbug.log")"

echo
echo "== results: $((TESTS-FAILURES))/$TESTS passed"
(( FAILURES )) && exit 1
exit 0
