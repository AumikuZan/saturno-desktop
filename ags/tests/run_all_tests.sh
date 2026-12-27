#!/usr/bin/env bash
# run_all_tests.sh
# Master executable entrypoint for AGS Reconstruction & Saturn Mode E2E Test Suite.
# Exits with 0 on 100% pass, non-zero on failure.

set -e

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
PROJECT_ROOT="$(dirname "$SCRIPT_DIR")"

cd "$PROJECT_ROOT"

# Ensure runner is executable
chmod +x "$SCRIPT_DIR/runner.js" 2>/dev/null || true
chmod +x "$SCRIPT_DIR/helpers/css_validator.py" 2>/dev/null || true

# Execute runner with all arguments passed through
exec node "$SCRIPT_DIR/runner.js" "$@"
