#!/usr/bin/env bash
export PATH="/run/wrappers/bin:$HOME/.local/bin:$HOME/.nix-profile/bin:/etc/profiles/per-user/$USER/bin:/run/current-system/sw/bin:$PATH"

XDG_CONFIG_HOME="${XDG_CONFIG_HOME:-$HOME/.config}"
CONFIG_DIR="$XDG_CONFIG_HOME/ags"
WALLSET_BIN="$CONFIG_DIR/scripts/rings/wallset"
MPVPAPER_STATE="$XDG_CONFIG_HOME/mpvpaper-daemon/state.json"

PIC_DIR="$(xdg-user-dir PICTURES 2>/dev/null || echo "$HOME/Pictures")"
SEARCH_DIRS=()
declare -A SEEN_DIRS=()

for dir in "$HOME/Wallpapers" "$PIC_DIR/Wallpapers" "$HOME/Pictures/Wallpapers"; do
    if [ -d "$dir" ]; then
        real_dir="$(realpath "$dir" 2>/dev/null || echo "$dir")"
        if [ -z "${SEEN_DIRS[$real_dir]:-}" ]; then
            SEEN_DIRS["$real_dir"]=1
            SEARCH_DIRS+=("$real_dir")
        fi
    fi
done

if [ ${#SEARCH_DIRS[@]} -eq 0 ]; then
    echo "Error: No se encontraron directorios de Wallpapers." >&2
    exit 1
fi

CANDIDATES=()
for dir in "${SEARCH_DIRS[@]}"; do
    while IFS= read -r -d '' f; do
        CANDIDATES+=("$f")
    done < <(find "$dir" -maxdepth 3 -type f \( \
        -iname '*.png' -o -iname '*.jpg' -o -iname '*.jpeg' -o -iname '*.webp' -o -iname '*.gif' \
        -o -iname '*.mp4' -o -iname '*.mkv' -o -iname '*.webm' \
    \) -print0 2>/dev/null)
done

if [ ${#CANDIDATES[@]} -eq 0 ]; then
    echo "Error: No se encontraron fondos válidos en ${SEARCH_DIRS[*]}." >&2
    exit 1
fi

CURRENT_WALL=""
if [ -f "$MPVPAPER_STATE" ]; then
    CURRENT_WALL="$(python3 -c '
import json, os, sys
try:
    with open(sys.argv[1], "r", encoding="utf-8") as f:
        p = json.load(f).get("original_path") or ""
    print(os.path.realpath(p) if p else "")
except Exception:
    pass
' "$MPVPAPER_STATE")"
fi

FILTERED=()
for c in "${CANDIDATES[@]}"; do
    real_c="$(realpath "$c" 2>/dev/null || echo "$c")"
    if [ -n "$CURRENT_WALL" ] && [ "$real_c" = "$CURRENT_WALL" ]; then
        continue
    fi
    FILTERED+=("$c")
done

POOL=("${CANDIDATES[@]}")
if [ ${#FILTERED[@]} -gt 0 ]; then
    POOL=("${FILTERED[@]}")
fi

IDX=$((RANDOM % ${#POOL[@]}))
CHOSEN="${POOL[$IDX]}"

if [ -x "$WALLSET_BIN" ]; then
    "$WALLSET_BIN" "$CHOSEN"
    exit $?
fi

"$CONFIG_DIR/scripts/color_generation/switchwall.sh" "$CHOSEN"
exit $?
