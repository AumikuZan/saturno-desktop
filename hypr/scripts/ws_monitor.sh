#!/usr/bin/env bash
set -euo pipefail

ACTION="${1:-switch}"
REL_WS="${2:-1}"

HW_ENV="${XDG_CACHE_HOME:-$HOME/.cache}/turing/hardware.env"
if [ -z "${TURING_HAS_YOGABOOK_DECK:-}" ] && [ -r "$HW_ENV" ]; then
    # shellcheck source=/dev/null
    . "$HW_ENV"
fi

# 9 = Shared Bridge workspace across both monitors
if [ "$REL_WS" = "9" ]; then
    case "$ACTION" in
        switch)
            hyprctl dispatch focusworkspaceoncurrentmonitor 9 >/dev/null
            ;;
        move)
            hyprctl dispatch movetoworkspace 9 >/dev/null
            ;;
        movesilent)
            hyprctl dispatch movetoworkspacesilent 9 >/dev/null
            ;;
    esac
    exit 0
fi

# 10 (key 0) = Toggle Yoga Book Digital Keyboard workspace (20) on eDP-2 (only on Yoga Book / eDP-2)
if [ "$REL_WS" = "10" ]; then
    HAS_DECK="${TURING_HAS_YOGABOOK_DECK:-0}"
    if [ "$HAS_DECK" != "1" ] && command -v jq >/dev/null 2>&1; then
        if hyprctl monitors -j 2>/dev/null | jq -e '.[] | select(.name == "eDP-2")' >/dev/null 2>&1; then
            HAS_DECK="1"
        fi
    fi
    if [ "$HAS_DECK" = "1" ]; then
        if [ "$ACTION" = "switch" ]; then
            ags -r 'globalThis.toggleYogaBookDeck()' >/dev/null 2>&1 || hyprctl --batch "dispatch focusmonitor eDP-2 ; dispatch workspace 20 ; dispatch focusmonitor eDP-1" >/dev/null
        fi
        exit 0
    fi
fi

FOCUSED_ID=0
if command -v jq >/dev/null 2>&1; then
    FOCUSED_ID="$(hyprctl monitors -j | jq -r '.[] | select(.focused == true) | .id' | head -n1)"
fi
FOCUSED_ID="${FOCUSED_ID:-0}"

TARGET_WS=$(( FOCUSED_ID * 10 + REL_WS ))

case "$ACTION" in
    switch)
        hyprctl dispatch workspace "$TARGET_WS" >/dev/null
        ;;
    move)
        hyprctl dispatch movetoworkspace "$TARGET_WS" >/dev/null
        ;;
    movesilent)
        hyprctl dispatch movetoworkspacesilent "$TARGET_WS" >/dev/null
        ;;
    *)
        exit 1
        ;;
esac
