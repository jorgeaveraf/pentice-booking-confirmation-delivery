#!/bin/sh
# Distinct HTTP bookings -> durable guest confirmations -> forced restart verification.
set -eu
cd "$(dirname "$0")/.."
project="pentice-scale-$$"
count="${SCALE_COUNT:-200000}"
export PORT="${SCALE_PORT:-18094}"
case "${OFFLINE_FIRST:-0}" in
  1) set -- --offline-first ;;
  0|'') set -- ;;
  *) printf 'OFFLINE_FIRST must be 0 or 1\n' >&2; exit 2 ;;
esac
mkdir -p artifacts
dc() { docker compose -p "$project" -f compose.yaml -f compose.scale.yaml "$@"; }
cleanup() { dc down --volumes --remove-orphans >/dev/null 2>&1 || true; }
trap cleanup EXIT INT TERM
dc build booking scaled-load
dc up -d --wait booking
dc run --rm scaled-load python scripts/scaled_load.py --base-url http://booking:8000 --count "$count" --concurrency 64 --deadline 1200 --drain-deadline 1200 "$@" > artifacts/scaled-run.log 2>&1
cat artifacts/scaled-run.log
dc kill -s SIGKILL booking
dc up -d --wait --wait-timeout 120 booking
dc run --rm scaled-load python scripts/verify_persisted.py --base-url http://booking:8000 --count "$count" > artifacts/scaled-restart.log 2>&1
cat artifacts/scaled-restart.log
printf '\nPASS: distinct bookings, durable unique receipts, ACKs and forced-restart verification.\n'
