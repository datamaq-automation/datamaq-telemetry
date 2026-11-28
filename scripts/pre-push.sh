#!/usr/bin/env bash
# scripts/pre-push.sh — Alias hacia scripts/gauntlet.sh (#378)
set -e

DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
exec "$DIR/gauntlet.sh" "$@"
