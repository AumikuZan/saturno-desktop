#!/usr/bin/env bash

export PATH="/run/wrappers/bin:$HOME/.local/bin:$HOME/.nix-profile/bin:/etc/profiles/per-user/$USER/bin:/run/current-system/sw/bin:$PATH"

XDG_CONFIG_HOME="${XDG_CONFIG_HOME:-$HOME/.config}"
XDG_CACHE_HOME="${XDG_CACHE_HOME:-$HOME/.cache}"
XDG_STATE_HOME="${XDG_STATE_HOME:-$HOME/.local/state}"
XDG_RUNTIME_DIR="${XDG_RUNTIME_DIR:-/tmp}"
CONFIG_DIR="$XDG_CONFIG_HOME/ags"
CACHE_DIR="$XDG_CACHE_HOME/ags"
STATE_DIR="$XDG_STATE_HOME/ags"

mkdir -p "$CACHE_DIR/user/generated" "$STATE_DIR/user" "$STATE_DIR/scss"

# check if no arguments
if [ $# -eq 0 ]; then
    echo "Usage: colorgen.sh /path/to/image (--apply)"
    exit 1
fi

# Fast-path: use native Rust turing-colorgen when available (and backend is material)
if command -v turing-colorgen >/dev/null 2>&1; then
    _backend="material"
    if [ -f "$STATE_DIR/user/colorbackend.txt" ]; then
        _backend=$(cat "$STATE_DIR/user/colorbackend.txt")
    fi
    if [[ "$1" = "#"* ]] || [ "$_backend" != "pywal" ]; then
        exec turing-colorgen "$@"
    fi
fi

# Serialize concurrent colorgen/applycolor invocations to prevent races
LOCK_FILE="$XDG_RUNTIME_DIR/turing-color-${UID:-$(id -u)}.lock"
if command -v flock >/dev/null 2>&1; then
    exec 9>"$LOCK_FILE"
    flock -x 9
fi

atomic_write_material() {
    local src="$1"
    local tmp_mat
    tmp_mat="$(mktemp "$STATE_DIR/scss/.material.XXXXXX.tmp")"
    if cp "$src" "$tmp_mat" && [ -s "$tmp_mat" ]; then
        mv -f "$tmp_mat" "$STATE_DIR/scss/_material.scss"
    else
        rm -f "$tmp_mat"
        return 1
    fi
}

# check if the file $STATE_DIR/user/colormode.txt exists. if not, create it. else, read it to $lightdark
colormodefile="$STATE_DIR/user/colormode.txt"
lightdark="dark"
transparency="opaque"
materialscheme="vibrant"
terminalscheme="$XDG_CONFIG_HOME/ags/scripts/templates/terminal/scheme-base.json"

if [ ! -f "$colormodefile" ]; then
    printf "dark\nopaque\nvibrant\n" > "$colormodefile"
else
    lightdark=$(sed -n '1p' "$colormodefile")
    transparency=$(sed -n '2p' "$colormodefile")
    materialscheme=$(sed -n '3p' "$colormodefile")
    if [ "$materialscheme" = "monochrome" ]; then
      terminalscheme="$XDG_CONFIG_HOME/ags/scripts/templates/terminal/scheme-monochrome.json"
    fi
fi
backend="material" # color generator backend
if [ ! -f "$STATE_DIR/user/colorbackend.txt" ]; then
    echo "material" > "$STATE_DIR/user/colorbackend.txt"
else
    backend=$(cat "$STATE_DIR/user/colorbackend.txt")
fi

if [ "$backend" = "pywal" ]; then
    _has_wal=0
    if command -v wal >/dev/null 2>&1; then
        _has_wal=1
    fi
    if [ "$_has_wal" -eq 0 ]; then
        echo "[colorgen] pywal (wal) no está instalado; usando backend material como respaldo." >&2
        backend="material"
        echo "material" > "$STATE_DIR/user/colorbackend.txt"
    fi
fi

cd "$CONFIG_DIR/scripts/" || exit 1
TMP_GEN="$(mktemp "$CACHE_DIR/user/generated/.material_colors.XXXXXX.scss")"
trap 'rm -f "$TMP_GEN"' EXIT

if [[ "$1" = "#"* ]]; then # this is a color
    python3 color_generation/generate_colors_material.py --color "$1" \
    --mode "$lightdark" --scheme "$materialscheme" --transparency "$transparency" \
    --termscheme "$terminalscheme" --blend_bg_fg \
    > "$TMP_GEN" 2>/dev/null || true
    if [ ! -s "$TMP_GEN" ]; then
        cp "$CONFIG_DIR/scss/fallback/_material.scss" "$TMP_GEN"
    fi
    mv -f "$TMP_GEN" "$CACHE_DIR/user/generated/material_colors.scss"
    if [ "$2" = "--apply" ]; then
        atomic_write_material "$CACHE_DIR/user/generated/material_colors.scss"
        TURING_COLOR_LOCK_HELD=1 color_generation/applycolor.sh
    fi
elif [ "$backend" = "material" ]; then
    extra_flags=("${@:3}")
    python3 color_generation/generate_colors_material.py --path "$(realpath "$1")" \
    --mode "$lightdark" --scheme "$materialscheme" --transparency "$transparency" \
    --termscheme "$terminalscheme" --blend_bg_fg \
    --cache "$STATE_DIR/user/color.txt" "${extra_flags[@]}" \
    > "$TMP_GEN" 2>/dev/null || true
    if [ ! -s "$TMP_GEN" ]; then
        cp "$CONFIG_DIR/scss/fallback/_material.scss" "$TMP_GEN"
    fi
    mv -f "$TMP_GEN" "$CACHE_DIR/user/generated/material_colors.scss"
    if [ "$2" = "--apply" ]; then
        atomic_write_material "$CACHE_DIR/user/generated/material_colors.scss"
        TURING_COLOR_LOCK_HELD=1 color_generation/applycolor.sh
    fi
elif [ "$backend" = "pywal" ]; then
    # clear and generate
    wal -c || true
    wal -i "$1" -n "$lightdark" -q || true
    # copy scss safely
    if [ ! -s "$XDG_CACHE_HOME/wal/colors.scss" ]; then
        echo "[colorgen] pywal no generó colors.scss; usando fallback." >&2
        cp "$CONFIG_DIR/scss/fallback/_material.scss" "$TMP_GEN"
    else
        cp "$XDG_CACHE_HOME/wal/colors.scss" "$TMP_GEN"
        cat color_generation/pywal_to_material.scss >> "$TMP_GEN"
    fi
    mv -f "$TMP_GEN" "$CACHE_DIR/user/generated/material_colors.scss"
    if [ "$2" = "--apply" ]; then
        TMP_CLASSES="$(mktemp "$CACHE_DIR/user/generated/.colors_classes.XXXXXX.scss")"
        if sass -I "$STATE_DIR/scss" -I "$CONFIG_DIR/scss/fallback" "$CACHE_DIR/user/generated/material_colors.scss" "$TMP_CLASSES" --style compressed 2>/dev/null && [ -s "$TMP_CLASSES" ]; then
            sed -i "s/{color//g" "$TMP_CLASSES"
            sed -i "s/\./$/g" "$TMP_CLASSES"
            sed -i "s/\:/: /g" "$TMP_CLASSES"
            sed -i "s/}/;\n/g" "$TMP_CLASSES"
            if [ "$lightdark" = "light" ]; then
                printf "\n""\$darkmode: false;""\n" >> "$TMP_CLASSES"
            else
                printf "\n""\$darkmode: true;""\n" >> "$TMP_CLASSES"
            fi
            if [ "$transparency" = "transparent" ]; then
                printf "\$transparent: true;\n" >> "$TMP_CLASSES"
            else
                printf "\$transparent: false;\n" >> "$TMP_CLASSES"
            fi

            mv -f "$TMP_CLASSES" "$CACHE_DIR/user/generated/colors_classes.scss"
            atomic_write_material "$CACHE_DIR/user/generated/colors_classes.scss"
            TURING_COLOR_LOCK_HELD=1 color_generation/applycolor.sh
        else
            rm -f "$TMP_CLASSES"
            echo "[colorgen] Falló la compilación pywal; conservando paleta actual." >&2
        fi
    fi
fi
