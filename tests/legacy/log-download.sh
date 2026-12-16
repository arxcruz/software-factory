#!/usr/bin/env bash
# Download Zuul build logs for RCA.
#
# Usage:
#   log-download.sh <build-id> <target-dir>
#       Download the logs of a Zuul build into <target-dir> (the caller
#       passes jobs/<TICKET>/rca; the vendored downloader appends
#       <tenant>/<build-id> itself). Requires a valid kerberos ticket —
#       this script never runs kinit interactively.
#   log-download.sh --clean <TICKET>
#       Delete the job's whole jobs/<TICKET>/rca/ directory.
#
# The downloader is not part of the factory: set ci.log_downloader in
# config.yaml (e.g. local/<script>, which git ignores). It is called as
#   <downloader> --api URL --tenant T --build-id ID --download-dir DIR
# and writes into DIR/<tenant>/<build-id>/. A .py downloader runs through uv
# with requests and requests_kerberos, and needs a kerberos ticket.
#
# RCA_API / RCA_TENANT override the defaults below (used by tests).
set -euo pipefail

FACTORY_ROOT="${FACTORY_ROOT:?set FACTORY_ROOT to the repo root}"
FACTORY_DIR="${FACTORY_DIR:-$FACTORY_ROOT}"
JOBS_DIR="${JOBS_DIR:-$FACTORY_DIR/jobs}"
DOWNLOADER="$("$FACTORY_ROOT/bin/cfg.sh" get ci.log_downloader)"
DOWNLOADER="${DOWNLOADER/#\~/$HOME}"
[[ -z "$DOWNLOADER" || "$DOWNLOADER" == /* ]] || DOWNLOADER="$FACTORY_DIR/$DOWNLOADER"
RCA_API="${RCA_API:-$("$FACTORY_ROOT/bin/cfg.sh" get ci.api)}"
RCA_TENANT="${RCA_TENANT:-$("$FACTORY_ROOT/bin/cfg.sh" get ci.tenant)}"

usage() { grep '^#' "$0" | sed 's/^# \{0,1\}//' | tail -n +2; exit 1; }

if [[ "${1:-}" == "--clean" ]]; then
  ticket="${2:?--clean needs a TICKET}"
  (( $# == 2 )) || usage
  [[ "$ticket" != -* ]] || usage
  # The rca dir is rm -rf'd — never accept a path escape.
  [[ "$ticket" != *"/"* && "$ticket" != *".."* ]] \
    || { echo "log-download: invalid ticket: $ticket" >&2; exit 1; }
  rca_dir="$JOBS_DIR/$ticket/rca"
  if [[ -d "$rca_dir" ]]; then
    rm -rf "$rca_dir"
    echo "removed $rca_dir"
  else
    echo "no rca directory for $ticket (nothing to clean)"
  fi
  exit 0
fi

(( $# == 2 )) || usage
build_id="$1"
target_dir="$2"
[[ "$build_id" != -* ]] || usage

[[ -n "$RCA_API" && -n "$RCA_TENANT" ]] \
  || { echo "log-download: set ci.api and ci.tenant in config.yaml" >&2; exit 1; }

[[ -n "$DOWNLOADER" ]] \
  || { echo "log-download: set ci.log_downloader in config.yaml" >&2; exit 1; }
[[ -f "$DOWNLOADER" ]] \
  || { echo "log-download: downloader not found: $DOWNLOADER" >&2; exit 1; }

# Kerberos is required by the log API. Fail loudly instead of kinit-ing
# interactatively: this runs from agents/skills, never a login shell.
if [[ "$DOWNLOADER" == *.py ]] && ! klist -s >/dev/null 2>&1; then
  echo "log-download: no valid kerberos ticket — run kinit first" >&2
  exit 1
fi

mkdir -p "$target_dir"

if [[ "$DOWNLOADER" == *.py ]]; then
  run=(uv run --with requests --with requests_kerberos "$DOWNLOADER")
else
  run=("$DOWNLOADER")
fi

# Run (not exec) so the downloader's failure signature can be translated.
# A build with no zuul_manifest artifact (typical for NODE_FAILURE: no
# node ever ran, no logs exist) can make a downloader die with a
# bare IndexError — turn that into a clear message.
_dl_out="$(mktemp)"
if "${run[@]}" --api "$RCA_API" --tenant "$RCA_TENANT" \
    --build-id "$build_id" --download-dir "$target_dir" 2>&1 | tee "$_dl_out"; then
  rm -f "$_dl_out"
else
  rc=$?
  if grep -q "IndexError: list index out of range" "$_dl_out"; then
    echo "log-download: no zuul_manifest for build $build_id — the build produced no logs (typical for NODE_FAILURE); nothing to download" >&2
    rm -f "$_dl_out"
    exit 1
  else
    cat "$_dl_out" >&2
    echo "log-download: downloader failed (exit $rc) for build $build_id" >&2
    rm -f "$_dl_out"
    exit "$rc"
  fi
fi
