#!/bin/sh
# Deliberately separate from functional checks:200k requests can take minutes.
# All data is synthetic and lives in an isolated project, never the normal demo.
set -eu
cd "$(dirname "$0")/.."
project="pentice-load-$$"
export PORT="${LOAD_PORT:-18090}"
mkdir -p artifacts
dc() { docker compose -p "$project" -f compose.yaml -f compose.load.yaml "$@"; }
cleanup() { dc down --volumes --remove-orphans >/dev/null 2>&1 || true; }
trap cleanup EXIT INT TERM
dc build booking queue-load http-load
dc run --rm queue-load > artifacts/queue-load.log 2>&1
cat artifacts/queue-load.log
dc up -d --wait booking
dc run --rm http-load > artifacts/http-load.log 2>&1
cat artifacts/http-load.log
printf '\nFinished isolated load characterization. A completed benchmark is not a scalability certification.\n'
