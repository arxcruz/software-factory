#!/usr/bin/env bash
# Kept so old callers still work; the command is now `factory clone`. See bin/factory.
exec "$(dirname "${BASH_SOURCE[0]}")/bin/factory" shim bootstrap "$@"
