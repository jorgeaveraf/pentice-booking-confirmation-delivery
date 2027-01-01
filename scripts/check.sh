#!/bin/sh
# Isolated volumes and port; never delete or mutate the normal demo's data.
set -eu
cd "$(dirname "$0")/.."
project="pentice-e2e-$$"
export PORT="${CHECK_PORT:-18080}"
dc() { docker compose -p "$project" -f compose.yaml -f compose.checks.yaml "$@"; }
cleanup() { dc down --volumes --remove-orphans >/dev/null 2>&1 || true; }
trap cleanup EXIT INT TERM
dc build booking unit-tests protocol-tests browser-tests
dc run --rm --no-deps unit-tests
dc up -d --wait booking
dc run --rm protocol-tests python scripts/protocol_e2e.py prepare
dc restart booking
dc up -d --wait booking
dc run --rm protocol-tests python scripts/protocol_e2e.py lost-ack
dc restart booking
dc up -d --wait booking
dc run --rm protocol-tests python scripts/protocol_e2e.py finish
dc run --rm protocol-tests python scripts/contact_protocol_e2e.py prepare
dc restart booking
dc up -d --wait booking
dc run --rm protocol-tests python scripts/contact_protocol_e2e.py lost
dc restart booking
dc up -d --wait booking
dc run --rm protocol-tests python scripts/contact_protocol_e2e.py finish
dc run --name "$project-browser" browser-tests
mkdir -p artifacts/defense
docker cp "$project-browser:/tmp/screenshots/." artifacts/
docker rm "$project-browser" >/dev/null
dc run --name "$project-contact-browser" browser-tests python scripts/contact_browser_e2e.py
docker cp "$project-contact-browser:/tmp/screenshots/contact-change.png" artifacts/defense/contact-change.png
docker rm "$project-contact-browser" >/dev/null
printf '\nPASS: unit, integration, container restart and Chromium E2E. Screenshots: artifacts/\n'
