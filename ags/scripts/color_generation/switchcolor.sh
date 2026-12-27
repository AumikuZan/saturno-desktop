#!/usr/bin/env bash

export PATH="/run/wrappers/bin:$HOME/.local/bin:$HOME/.nix-profile/bin:/etc/profiles/per-user/$USER/bin:/run/current-system/sw/bin:$PATH"

XDG_CONFIG_HOME="${XDG_CONFIG_HOME:-$HOME/.config}"
XDG_CACHE_HOME="${XDG_CACHE_HOME:-$HOME/.cache}"
XDG_STATE_HOME="${XDG_STATE_HOME:-$HOME/.local/state}"
CONFIG_DIR="$XDG_CONFIG_HOME/ags"
CACHE_DIR="$XDG_CACHE_HOME/ags"
STATE_DIR="$XDG_STATE_HOME/ags"

mkdir -p "$STATE_DIR/user"

if [ "${1:-}" = "--pick" ]; then
  color=$(hyprpicker --no-fancy)
elif [[ "${1:-}" = "#"* ]]; then
  color="$1"
else
  color=""
  if [ -f "$STATE_DIR/user/color.txt" ]; then
    color=$(head -n 1 "$STATE_DIR/user/color.txt" | tr -d '[:space:]')
  fi
fi

if [[ ! "$color" =~ ^#[0-9A-Fa-f]{6}$ ]]; then
  color="#4285F4"
fi

tmp_color="$STATE_DIR/user/color.txt.tmp"
printf '%s\n' "$color" > "$tmp_color" && mv -f "$tmp_color" "$STATE_DIR/user/color.txt"

# Generate colors for ags and Saturno Settings
"$CONFIG_DIR"/scripts/color_generation/colorgen.sh "${color}" --apply
