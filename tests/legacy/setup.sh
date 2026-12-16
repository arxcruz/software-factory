#!/usr/bin/env bash
# Install the factory into its parent workspace (the directory containing
# factory/). Idempotent — safe to re-run.
#
# Usage:
#   setup.sh               # install; interview for config.yaml if missing
#   setup.sh --configure   # re-run the interview
#   setup.sh --import      # convert an older config.yaml (keeps a backup)
#
# What it does:
#   - prepares the shared venv (.venv)
#   - writes config.yaml and project.md (both ignored by git)
#   - symlinks the /factory skill into <workspace>/.claude/
#   - adds the rule that keeps a session from approving to
#     <workspace>/.claude/settings.json (other settings are preserved;
#     never touches settings.local.json)
#
# After setup, run factory/bootstrap.sh to clone the work repos.
set -euo pipefail

FACTORY_ROOT="${FACTORY_ROOT:?set FACTORY_ROOT to the repo root}"
FACTORY_DIR="${FACTORY_DIR:-$FACTORY_ROOT}"
WS="$(cd "$FACTORY_DIR/.." && pwd)"
CLAUDE_DIR="$WS/.claude"

echo "workspace: $WS"

# 1. venv
if [[ ! -x "$FACTORY_DIR/.venv/bin/python" ]]; then
  python3 -m venv "$FACTORY_DIR/.venv"
  "$FACTORY_DIR/.venv/bin/pip" install --quiet pyyaml yamllint
  echo "venv created"
else
  echo "venv exists"
fi

# 2. project config
wizard() { "$FACTORY_DIR/.venv/bin/python" "$FACTORY_ROOT/bin/lib/setup_wizard.py" "$1"; }
case "${1:-}" in
  --import) wizard import ;;
  --configure) wizard configure ;;
  "") if [[ -f "$FACTORY_DIR/config.yaml" ]]; then
        echo "config.yaml exists (--configure to change it)"
      elif [[ -t 0 ]]; then
        wizard configure
      else
        echo "no config.yaml — run bin/setup.sh from a terminal" >&2
      fi ;;
  *) echo "unknown option: $1" >&2; exit 1 ;;
esac

# 3. skill + agents symlinks
mkdir -p "$CLAUDE_DIR/skills" "$CLAUDE_DIR/agents"
ln -sfn "$FACTORY_DIR/.claude/skills/factory" "$CLAUDE_DIR/skills/factory"
for agent in factory-builder factory-intake factory-reviewer; do
  # Older installs linked sub-agents that no longer exist.
  rm -f "$CLAUDE_DIR/agents/$agent" "$CLAUDE_DIR/agents/$agent.md"
done
echo "linked: /factory skill"

# 4. approval rule in settings.json (merge, don't clobber)
python3 - "$CLAUDE_DIR/settings.json" <<'PYEOF'
import json, os, sys

settings_path = sys.argv[1]
settings = {}
if os.path.exists(settings_path):
    try:
        settings = json.load(open(settings_path))
    except json.JSONDecodeError:
        sys.exit(f"refusing: {settings_path} is not valid JSON")

# A session must never approve on the owner's behalf.
deny = settings.setdefault("permissions", {}).setdefault("deny", [])
for rule in ("Bash(*dash.sh decide*)", "Bash(*factory decide*)"):
    if rule not in deny:
        deny.append(rule)

json.dump(settings, open(settings_path, "w"), indent=2)
open(settings_path, "a").write("\n")
PYEOF

echo "done. next: factory/bootstrap.sh, then /factory run <TICKET>"
