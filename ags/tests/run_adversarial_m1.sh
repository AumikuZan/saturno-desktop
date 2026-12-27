#!/usr/bin/env bash
# tests/run_adversarial_m1.sh
# Empirical Adversarial Challenge Runner for Milestone M1 (modules/bar/panel.js)

set -e

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
PROJECT_ROOT="$(dirname "$SCRIPT_DIR")"
cd "$PROJECT_ROOT"

echo "============================================================"
echo "      STARTING EMPIRICAL ADVERSARIAL SUITE FOR M1           "
echo "============================================================"

# 1. Run Node.js stress suite (detectTargetEdge, quadrants, 2400 fuzz vectors, AST audit)
node tests/adversarial_m1_node_stress.js

# 2. Run GJS GTK3 Broadway suite (isOverInteractive, chip hit-test, cleanupDrag, GdkSeat)
BROADWAY_PORT=39
broadwayd :${BROADWAY_PORT} >/dev/null 2>&1 &
BROADWAY_PID=$!
sleep 0.5

cleanup() {
    kill $BROADWAY_PID 2>/dev/null || true
}
trap cleanup EXIT

GDK_BACKEND=broadway BROADWAY_DISPLAY=:${BROADWAY_PORT} gjs tests/adversarial_m1_gjs_interactive.js

echo "============================================================"
echo "    ALL EMPIRICAL ADVERSARIAL TESTS PASSED FOR M1 (100%)    "
echo "============================================================"
