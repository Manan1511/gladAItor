#!/usr/bin/env bash
set -euo pipefail

token=${GLADAITOR_HOST_TOKEN:-}
if (( ${#token} < 32 )); then
  printf '%s\n' 'Set GLADAITOR_HOST_TOKEN to the server token (at least 32 characters).' >&2
  exit 1
fi
if (( $# == 0 )); then
  printf '%s\n' 'Usage: bash scripts/start-host.sh EVENT --server URL --backup BACKUP [host options]' >&2
  exit 2
fi
if ! docker info >/dev/null 2>&1; then
  printf '%s\n' 'Docker is unavailable. Start the Linux Docker service before starting the match machine.' >&2
  exit 1
fi
root=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd)
cd "$root"
exec uv run --frozen gladaitor-host "$@"
