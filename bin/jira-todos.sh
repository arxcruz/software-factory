#!/usr/bin/env bash
# Kept so old callers still work; the command is now `factory list tasks`. See bin/factory.
exec "$(dirname "${BASH_SOURCE[0]}")/factory" shim jira-todos "$@"
