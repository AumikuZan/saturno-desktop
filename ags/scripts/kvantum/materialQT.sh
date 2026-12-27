#!/usr/bin/env bash
set -euo pipefail

XDG_CONFIG_HOME="${XDG_CONFIG_HOME:-$HOME/.config}"
XDG_CACHE_HOME="${XDG_CACHE_HOME:-$HOME/.cache}"
XDG_STATE_HOME="${XDG_STATE_HOME:-$HOME/.local/state}"
CONFIG_DIR="$XDG_CONFIG_HOME/ags"
STATE_DIR="$XDG_STATE_HOME/ags"

get_light_dark() {
	if [ -f "$STATE_DIR/user/colormode.txt" ]; then
		sed -n '1p' "$STATE_DIR/user/colormode.txt" | tr -d '[:space:]'
	else
		echo "dark"
	fi
}

apply_qt() {
	local folder_path="$XDG_CONFIG_HOME/Kvantum/Colloid/"
	mkdir -p "$XDG_CONFIG_HOME/Kvantum/MaterialAdw"

	if [ ! -d "$folder_path" ]; then
		exit 0
	fi

	local lightdark tmp_kv
	lightdark=$(get_light_dark)
	tmp_kv="$(mktemp "$XDG_CONFIG_HOME/Kvantum/MaterialAdw/.MaterialAdw.XXXXXX.tmp")"
	if [ "$lightdark" = "light" ]; then
		cp "$XDG_CONFIG_HOME/Kvantum/Colloid/Colloid.kvconfig" "$tmp_kv" && mv -f "$tmp_kv" "$XDG_CONFIG_HOME/Kvantum/MaterialAdw/MaterialAdw.kvconfig" || rm -f "$tmp_kv"
		python3 "$CONFIG_DIR/scripts/kvantum/adwsvg.py"
	else
		cp "$XDG_CONFIG_HOME/Kvantum/Colloid/ColloidDark.kvconfig" "$tmp_kv" && mv -f "$tmp_kv" "$XDG_CONFIG_HOME/Kvantum/MaterialAdw/MaterialAdw.kvconfig" || rm -f "$tmp_kv"
		python3 "$CONFIG_DIR/scripts/kvantum/adwsvgDark.py"
	fi
}

apply_qt
