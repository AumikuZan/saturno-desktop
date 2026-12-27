#!/usr/bin/env bash
# tests/run_adversarial_m2.sh
# Empirical Adversarial Challenge Runner for Milestone M2:
# DockAppItem OOP Architecture, Lifecycle, State Transitions, Resource Cleanup, and ButtonPool Recycling.

set -e

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
PROJECT_ROOT="$(dirname "$SCRIPT_DIR")"
cd "$PROJECT_ROOT"

echo "============================================================"
echo "      STARTING EMPIRICAL ADVERSARIAL SUITE FOR M2           "
echo "============================================================"

# 1. Run Node.js stress suite (contracts, 10,000 state fuzz, timer lifecycle, buttonPool recycling, DND)
node tests/adversarial_m2_node_dockapps.js

# 2. Run GJS GTK3 Broadway suite (real GTK3 widgets, GLib timers, mainloop cancellation, Gtk drag)
BROADWAY_PORT=53
broadwayd :${BROADWAY_PORT} >/dev/null 2>&1 &
BROADWAY_PID=$!
sleep 0.5

cleanup() {
    kill $BROADWAY_PID 2>/dev/null || true
}
trap cleanup EXIT

GDK_BACKEND=broadway BROADWAY_DISPLAY=:${BROADWAY_PORT} gjs tests/adversarial_m2_gjs_dockapps.js

echo "============================================================"
echo "    ALL EMPIRICAL ADVERSARIAL TESTS PASSED FOR M2 (100%)    "
echo "============================================================"
