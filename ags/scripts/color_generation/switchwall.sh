#!/usr/bin/env bash

export PATH="/run/wrappers/bin:$HOME/.local/bin:$HOME/.nix-profile/bin:/etc/profiles/per-user/$USER/bin:/run/current-system/sw/bin:$PATH"

XDG_CONFIG_HOME="${XDG_CONFIG_HOME:-$HOME/.config}"
XDG_CACHE_HOME="${XDG_CACHE_HOME:-$HOME/.cache}"
CONFIG_DIR="$XDG_CONFIG_HOME/ags"
CACHE_DIR="$XDG_CACHE_HOME/ags"

CUSTOM_DIR="$XDG_CONFIG_HOME/hypr/custom"
RESTORE_SCRIPT_DIR="$CUSTOM_DIR/scripts"
RESTORE_SCRIPT="$RESTORE_SCRIPT_DIR/__restore_video_wallpaper.sh"

MPVPAPER_DAEMON_PY="$CONFIG_DIR/scripts/mpvpaper-daemon.py"
MPVPAPER_STATE="$XDG_CONFIG_HOME/mpvpaper-daemon/state.json"

mkdir -p "$RESTORE_SCRIPT_DIR"

run_mpvpaper_daemon() {
	if command -v mpvpaper-daemon >/dev/null 2>&1; then
		mpvpaper-daemon "$@"
	elif [ -f "$MPVPAPER_DAEMON_PY" ]; then
		python3 "$MPVPAPER_DAEMON_PY" "$@"
	else
		return 127
	fi
}

create_restore_script() {
	cat > "$RESTORE_SCRIPT.tmp" << EOF
#!/usr/bin/env bash
# Managed by mpvpaper-daemon
if command -v mpvpaper-daemon >/dev/null 2>&1; then
	mpvpaper-daemon daemon &
elif [ -x "$HOME/.config/ags/scripts/mpvpaper-daemon.py" ]; then
	python3 "$HOME/.config/ags/scripts/mpvpaper-daemon.py" daemon &
fi
EOF

	mv "$RESTORE_SCRIPT.tmp" "$RESTORE_SCRIPT"
	chmod +x "$RESTORE_SCRIPT"
}

switch() {
	local imgpath="$1"

	if [ -z "$imgpath" ]; then
		echo 'Aborted'
		exit 0
	fi

	if [ ! -f "$imgpath" ]; then
		echo "Error: Wallpaper file not found: $imgpath" >&2
		exit 1
	fi

	if ! run_mpvpaper_daemon set "$imgpath"; then
		echo "Error: mpvpaper-daemon failed to set wallpaper: $imgpath" >&2
		exit 1
	fi

	create_restore_script
}

if [ "$1" == "--noswitch" ]; then
	if [ -f "$MPVPAPER_STATE" ]; then
		imgpath=$(python3 -c '
import json, sys
try:
    with open(sys.argv[1], "r", encoding="utf-8") as f:
        d = json.load(f)
    print(d.get("original_path") or d.get("effective_path") or "")
except Exception:
    pass
' "$MPVPAPER_STATE")
	fi
	if [ -z "${imgpath:-}" ] && pgrep -x mpvpaper >/dev/null 2>&1; then
		imgpath=$(ps -eo cmd | grep '[m]pvpaper ' | awk '{for(i=NF;i>0;i--) if($i!~/^-/) {print $i; break}}' | head -n 1)
	fi
	echo "${imgpath:-}"
elif [ -n "${1:-}" ]; then
	switch "$1"
else
	if [ -d "$HOME/Wallpapers" ]; then
		cd "$HOME/Wallpapers" || exit 1
	elif [ -d "$(xdg-user-dir PICTURES 2>/dev/null)/Wallpapers" ]; then
		cd "$(xdg-user-dir PICTURES)/Wallpapers" || exit 1
	elif [ -d "$HOME/Pictures/Wallpapers" ]; then
		cd "$HOME/Pictures/Wallpapers" || exit 1
	fi

	if command -v yad >/dev/null 2>&1; then
		chosen=$(yad --width 1200 --height 800 --file --add-preview --large-preview --title='Choose wallpaper')
		switch "$chosen"
	else
		echo "Usage: switchwall.sh <path-to-image-or-video>" >&2
		exit 1
	fi
fi
