#!/usr/bin/env bash
set -euo pipefail

PID_FILE="/tmp/hypr-autorotate.pid"
LOCK_FILE="${XDG_CACHE_HOME:-$HOME/.cache}/hypr-autorotate.lock"

apply_orientation() {
    local orient="$1"
    case "$orient" in
        normal)
            hyprctl --batch "keyword monitor eDP-1,2880x1800@60,0x0,2,transform,2 ; keyword monitor eDP-2,2880x1800@60,0x900,2,transform,0 ; keyword device[ingenic-gadget-serial-and-keyboard-stylus-top]:transform 2 ; keyword device[ingenic-gadget-serial-and-keyboard-stylus-bottom]:transform 0" >/dev/null
            ;;
        bottom-up)
            hyprctl --batch "keyword monitor eDP-2,2880x1800@60,0x0,2,transform,2 ; keyword monitor eDP-1,2880x1800@60,0x900,2,transform,0 ; keyword device[ingenic-gadget-serial-and-keyboard-stylus-top]:transform 0 ; keyword device[ingenic-gadget-serial-and-keyboard-stylus-bottom]:transform 2" >/dev/null
            ;;
        left-up)
            hyprctl --batch "keyword monitor eDP-1,2880x1800@60,0x0,2,transform,3 ; keyword monitor eDP-2,2880x1800@60,900x0,2,transform,1 ; keyword device[ingenic-gadget-serial-and-keyboard-stylus-top]:transform 3 ; keyword device[ingenic-gadget-serial-and-keyboard-stylus-bottom]:transform 1" >/dev/null
            ;;
        right-up)
            hyprctl --batch "keyword monitor eDP-2,2880x1800@60,0x0,2,transform,3 ; keyword monitor eDP-1,2880x1800@60,900x0,2,transform,1 ; keyword device[ingenic-gadget-serial-and-keyboard-stylus-top]:transform 1 ; keyword device[ingenic-gadget-serial-and-keyboard-stylus-bottom]:transform 3" >/dev/null
            ;;
        *)
            return 1
            ;;
    esac
}

run_daemon() {
    if [ -f "$PID_FILE" ]; then
        local old_pid
        old_pid="$(cat "$PID_FILE" 2>/dev/null || true)"
        if [ -n "$old_pid" ] && [ "$old_pid" != "$$" ] && kill -0 "$old_pid" 2>/dev/null; then
            kill "$old_pid" 2>/dev/null || true
            sleep 0.2
        fi
    fi
    pkill -f '/home/tur/.config/hypr/scripts/auto-rotate.sh daemon' 2>/dev/null || true
    echo "$$" > "$PID_FILE"
    trap 'pkill -P $$ 2>/dev/null || true; rm -f "$PID_FILE"' EXIT

    local last_orient=""
    stdbuf -oL monitor-sensor | while IFS= read -r line; do
        if [[ "$line" =~ Accelerometer\ orientation\ changed:\ ([a-z-]+) ]]; then
            local orient="${BASH_REMATCH[1]}"
            if [ -f "$LOCK_FILE" ]; then
                continue
            fi
            if [ "$orient" = "$last_orient" ]; then
                continue
            fi
            if apply_orientation "$orient"; then
                last_orient="$orient"
            fi
        fi
    done
}

toggle_lock() {
    mkdir -p "$(dirname "$LOCK_FILE")"
    if [ -f "$LOCK_FILE" ]; then
        rm -f "$LOCK_FILE"
        if command -v notify-send >/dev/null 2>&1; then
            notify-send -a "Hyprland" "Rotación automática activada" "El giroscopio rotará ambas pantallas automáticamente"
        fi
    else
        touch "$LOCK_FILE"
        if command -v notify-send >/dev/null 2>&1; then
            notify-send -a "Hyprland" "Rotación automática bloqueada" "Se mantendrá la orientación actual"
        fi
    fi
}

case "${1:-daemon}" in
    daemon)
        run_daemon
        ;;
    toggle)
        toggle_lock
        ;;
    set)
        if [ -z "${2:-}" ]; then
            echo "Uso: $0 set <normal|left-up|bottom-up|right-up>" >&2
            exit 1
        fi
        apply_orientation "$2"
        ;;
    *)
        echo "Uso: $0 {daemon|toggle|set <normal|left-up|bottom-up|right-up>}" >&2
        exit 1
        ;;
esac
