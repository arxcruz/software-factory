#!/usr/bin/env bash
# Kept so old callers still work; the stages are `factory check`, `start`, `rca`, ... See bin/factory.
exec "$(dirname "${BASH_SOURCE[0]}")/factory" shim run "$@"
