#!/usr/bin/env bash
# scripts/ci.sh — Alias hacia scripts/gauntlet.sh (#378)
set -e

DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
exec "$DIR/gauntlet.sh" "$@"
