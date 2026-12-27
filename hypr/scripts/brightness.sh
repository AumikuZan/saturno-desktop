#!/usr/bin/env bash
set -euo pipefail

export PATH="/run/wrappers/bin:$HOME/.local/bin:$HOME/.nix-profile/bin:/etc/profiles/per-user/$USER/bin:/run/current-system/sw/bin:$PATH"

get_focused_monitor() {
    if command -v jq >/dev/null 2>&1; then
        hyprctl monitors -j | jq -r '.[] | select(.focused == true) | .name' | head -n1
    else
        hyprctl monitors | awk '/^Monitor /{m=$2} /focused: yes/{print m; exit}'
    fi
}

find_backlight_for_monitor() {
    local mon="$1"
    local dev target fallback=""
    for dev in /sys/class/backlight/*; do
        [ -e "$dev" ] || continue
        local name
        name="$(basename "$dev")"
        [ -z "$fallback" ] && fallback="$name"
        target="$(readlink "$dev" 2>/dev/null || true)"
        if [ -n "$mon" ] && [[ "$target" == *"-${mon}/"* ]]; then
            echo "$name"
            return 0
        fi
    done
    [ -n "$fallback" ] && echo "$fallback"
}

ACTION="${1:-5%+}"
MONITOR="$(get_focused_monitor)"
DEVICE="$(find_backlight_for_monitor "$MONITOR")"

if [ -n "$DEVICE" ]; then
    if [ "$ACTION" = "sync" ]; then
        CUR="$(brightnessctl -d "$DEVICE" g)"
        MAX="$(brightnessctl -d "$DEVICE" m)"
        PCT="$(( (CUR * 100 + MAX / 2) / MAX ))"
        [ "$PCT" -lt 1 ] && PCT=1
        for dev in /sys/class/backlight/*; do
            [ -e "$dev" ] || continue
            brightnessctl -d "$(basename "$dev")" -n2 set "${PCT}%" -q
        done
        exit 0
    fi
    brightnessctl -d "$DEVICE" -e4 -n2 set "$ACTION" -q
    exit 0
fi

# External monitor fallback via DDC/CI (when /sys/class/backlight is empty)
[ "$ACTION" = "sync" ] && exit 0

MODE=""
AMOUNT=""
if [[ "$ACTION" =~ ^([0-9]+)%?\+$ ]] || [[ "$ACTION" =~ ^\+([0-9]+)%?$ ]]; then
    MODE="inc"
    AMOUNT="${BASH_REMATCH[1]}"
elif [[ "$ACTION" =~ ^([0-9]+)%?-$ ]] || [[ "$ACTION" =~ ^-([0-9]+)%?$ ]]; then
    MODE="dec"
    AMOUNT="${BASH_REMATCH[1]}"
elif [[ "$ACTION" =~ ^([0-9]+)%?$ ]]; then
    MODE="set"
    AMOUNT="${BASH_REMATCH[1]}"
else
    echo "Unsupported brightness action: $ACTION" >&2
    exit 1
fi

SAFE_MONITOR="${MONITOR//[^A-Za-z0-9._-]/}"

if command -v ags >/dev/null 2>&1 && pgrep -x '(\.ags-wrapped|ags)' >/dev/null 2>&1; then
    AGS_RES="$(ags -r "globalThis.adjustDdcBrightness ? globalThis.adjustDdcBrightness('${SAFE_MONITOR}', '${MODE}', ${AMOUNT}) : 'none'" 2>/dev/null || true)"
    if [[ "$AGS_RES" == *ok* ]]; then
        exit 0
    fi
fi

if command -v ddcutil >/dev/null 2>&1; then
    case "$MODE" in
        inc) exec ddcutil setvcp 10 + "$AMOUNT" ;;
        dec) exec ddcutil setvcp 10 - "$AMOUNT" ;;
        set) exec ddcutil setvcp 10 "$AMOUNT" ;;
    esac
fi

echo "No backlight device or working DDC/CI controller found." >&2
exit 1
