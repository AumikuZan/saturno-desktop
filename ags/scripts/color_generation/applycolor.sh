#!/usr/bin/env bash

export PATH="/run/wrappers/bin:$HOME/.local/bin:$HOME/.nix-profile/bin:/etc/profiles/per-user/$USER/bin:/run/current-system/sw/bin:$PATH"

XDG_CONFIG_HOME="${XDG_CONFIG_HOME:-$HOME/.config}"
XDG_CACHE_HOME="${XDG_CACHE_HOME:-$HOME/.cache}"
XDG_STATE_HOME="${XDG_STATE_HOME:-$HOME/.local/state}"
XDG_RUNTIME_DIR="${XDG_RUNTIME_DIR:-/tmp}"
CONFIG_DIR="$XDG_CONFIG_HOME/ags"
CACHE_DIR="$XDG_CACHE_HOME/ags"
STATE_DIR="$XDG_STATE_HOME/ags"

term_alpha=100 # Set this to < 100 make all your terminals transparent
mkdir -p "$CACHE_DIR/user/generated"

# Fast-path: use native Rust turing-colorgen when available
if command -v turing-colorgen >/dev/null 2>&1; then
    exec turing-colorgen --apply-only
fi

cd "$CONFIG_DIR" || exit 1

# Acquire shared lock unless caller (colorgen.sh) already holds it
LOCK_FILE="$XDG_RUNTIME_DIR/turing-color-${UID:-$(id -u)}.lock"
if [ "${TURING_COLOR_LOCK_HELD:-0}" != "1" ] && command -v flock >/dev/null 2>&1; then
  exec 9>"$LOCK_FILE"
  flock -x 9
fi

# Snapshot _material.scss once so color names and values always come from the same palette
MAT_SRC="$STATE_DIR/scss/_material.scss"
if [ ! -s "$MAT_SRC" ]; then
  echo "[applycolor] _material.scss missing or empty; skipping." >&2
  exit 1
fi
MAT_SNAP="$(mktemp "$CACHE_DIR/user/generated/.material_snap.XXXXXX.scss")"
trap 'rm -f "$MAT_SNAP"' EXIT
cp "$MAT_SRC" "$MAT_SNAP"

# Helper: render a template atomically using the single _material.scss snapshot
# Rejects empty outputs or unrendered `{{ ... }}` placeholders before replacing destination
render_template_atomic() {
  local template="$1"
  local cache_dest="$2"
  local final_dest="$3"
  local mode="${4:-strip_hash}" # strip_hash | add_hash | term
  local check_placeholders="${5:-1}"

  if [ ! -f "$template" ]; then
    return 1
  fi

  local tmp_out
  local target_dir
  target_dir="$(dirname "$final_dest")"
  mkdir -p "$target_dir"
  tmp_out="$(mktemp "$target_dir/.$(basename "$final_dest").XXXXXX.tmp")"

  if ! python3 - "$MAT_SNAP" "$template" "$tmp_out" "$mode" "$term_alpha" <<'PY'
import re
import sys

mat_path, tpl_path, out_path, mode, term_alpha = sys.argv[1:6]
tokens = {}
pat = re.compile(r"^\s*(\$[A-Za-z0-9_]+)\s*:\s*([^;\s]+)\s*;", re.MULTILINE)
with open(mat_path, "r", encoding="utf-8", errors="ignore") as f:
    for m in pat.finditer(f.read()):
        tokens[m.group(1)] = m.group(2)

with open(tpl_path, "r", encoding="utf-8", errors="ignore") as f:
    content = f.read()

for k, v in tokens.items():
    raw = v.lstrip("#")
    if mode == "add_hash":
        rep = f"#{raw}"
        content = content.replace(f"{{{{ {k} }}}}", rep)
    elif mode == "term":
        content = content.replace(f"{k} #", raw)
    else:
        content = content.replace(f"{{{{ {k} }}}}", raw)

if mode == "term":
    content = content.replace("$alpha", term_alpha)

with open(out_path, "w", encoding="utf-8") as f:
    f.write(content)
PY
  then
    rm -f "$tmp_out"
    return 1
  fi

  if [ ! -s "$tmp_out" ]; then
    rm -f "$tmp_out"
    return 1
  fi

  if [ "$check_placeholders" = "1" ] && grep -q '{{' "$tmp_out"; then
    echo "[applycolor] Unrendered placeholder detected in $(basename "$final_dest"); keeping previous file." >&2
    rm -f "$tmp_out"
    return 1
  fi

  if [ -n "$cache_dest" ] && [ "$cache_dest" != "$final_dest" ]; then
    local cache_dir_p tmp_cache
    cache_dir_p="$(dirname "$cache_dest")"
    mkdir -p "$cache_dir_p"
    tmp_cache="$(mktemp "$cache_dir_p/.$(basename "$cache_dest").XXXXXX.tmp")"
    if cp "$tmp_out" "$tmp_cache"; then
      mv -f "$tmp_cache" "$cache_dest"
    else
      rm -f "$tmp_cache"
    fi
  fi

  mv -f "$tmp_out" "$final_dest"
}

get_light_dark() {
  local lightdark=""
  if [ ! -f "$STATE_DIR/user/colormode.txt" ]; then
    echo "" >"$STATE_DIR/user/colormode.txt"
  else
    lightdark=$(sed -n '1p' "$STATE_DIR/user/colormode.txt")
  fi
  echo "$lightdark"
}

apply_fuzzel() {
  render_template_atomic \
    "scripts/templates/fuzzel/fuzzel.theme" \
    "" \
    "$XDG_CONFIG_HOME/fuzzel/fuzzel.theme" \
    "strip_hash" \
    "1"
}

apply_term() {
  local term_out="$CACHE_DIR/user/generated/terminal/sequences.txt"
  render_template_atomic \
    "scripts/templates/terminal/sequences.txt" \
    "" \
    "$term_out" \
    "term" \
    "0" || return 0

  for file in /dev/pts/*; do
    if [[ $file =~ ^/dev/pts/[0-9]+$ ]] && [ -w "$file" ]; then
      timeout 0.5 cat "$term_out" >"$file" 2>/dev/null || true
    fi
  done
}

apply_hyprland() {
  render_template_atomic \
    "scripts/templates/hypr/hyprland/colors.conf" \
    "$CACHE_DIR/user/generated/hypr/hyprland/colors.conf" \
    "$XDG_CONFIG_HOME/hypr/hyprland/colors.conf" \
    "strip_hash" \
    "1"
}

apply_hyprlock() {
  render_template_atomic \
    "scripts/templates/hypr/hyprlock.conf" \
    "$CACHE_DIR/user/generated/hypr/hyprlock.conf" \
    "$XDG_CONFIG_HOME/hypr/hyprlock.conf" \
    "strip_hash" \
    "1"
}

apply_ags_sourceview() {
  render_template_atomic \
    "scripts/templates/ags/sourceviewtheme.xml" \
    "$CACHE_DIR/user/generated/ags/sourceviewtheme.xml" \
    "$XDG_CONFIG_HOME/ags/assets/themes/sourceviewtheme.xml" \
    "add_hash" \
    "1" || true
  render_template_atomic \
    "scripts/templates/ags/sourceviewtheme-light.xml" \
    "$CACHE_DIR/user/generated/ags/sourceviewtheme-light.xml" \
    "$XDG_CONFIG_HOME/ags/assets/themes/sourceviewtheme-light.xml" \
    "add_hash" \
    "1" || true
}

apply_lightdark() {
  local lightdark
  lightdark=$(get_light_dark)
  if [ "$lightdark" = "light" ]; then
    gsettings set org.gnome.desktop.interface color-scheme 'prefer-light'
  else
    gsettings set org.gnome.desktop.interface color-scheme 'prefer-dark'
  fi
}

apply_gtk() {
  local gtk_cache="$CACHE_DIR/user/generated/gtk/gtk-colors.css"
  render_template_atomic \
    "scripts/templates/gtk/gtk-colors.css" \
    "$gtk_cache" \
    "$XDG_CONFIG_HOME/gtk-3.0/gtk.css" \
    "add_hash" \
    "1" || return 0
  render_template_atomic \
    "scripts/templates/gtk/gtk-colors.css" \
    "" \
    "$XDG_CONFIG_HOME/gtk-4.0/gtk.css" \
    "add_hash" \
    "1" || return 0

  # And set the right variant of adw gtk3
  local lightdark
  lightdark=$(get_light_dark)
  if [ "$lightdark" = "light" ]; then
    gsettings set org.gnome.desktop.interface gtk-theme 'adw-gtk3'
  else
    gsettings set org.gnome.desktop.interface gtk-theme adw-gtk3-dark
  fi
}

apply_ags() {
  agsv1 run-js "handleStyles(false);"
  agsv1 run-js 'openColorScheme.value = true; Utils.timeout(2000, () => openColorScheme.value = false);'
}

apply_qt() {
  if [ -f "$CONFIG_DIR/scripts/kvantum/materialQT.sh" ]; then
    sh "$CONFIG_DIR/scripts/kvantum/materialQT.sh"          # generate kvantum theme
  fi
  if [ -f "$CONFIG_DIR/scripts/kvantum/changeAdwColors.py" ]; then
    python3 "$CONFIG_DIR/scripts/kvantum/changeAdwColors.py" # apply config colors
  fi
  if [ -f "$CONFIG_DIR/scripts/kvantum/syncKdeDolphin.py" ]; then
    python3 "$CONFIG_DIR/scripts/kvantum/syncKdeDolphin.py" # sync qt6ct & kdeglobals
  fi
}

apply_liquidglass() {
  local lg_state="$STATE_DIR/user/liquidglass.json"
  local src_state="$STATE_DIR/user/saturno_color_source.json"
  local mpv_cfg="$XDG_CONFIG_HOME/mpvpaper-daemon/config.json"
  local turing_conf="$XDG_CONFIG_HOME/hypr/Turing.conf"

  [ -f "$lg_state" ] || return 0

  local hex
  hex="$(python3 - "$MAT_SNAP" "$lg_state" "$src_state" "$mpv_cfg" "$turing_conf" <<'PY'
import json
import os
import re
import sys
from pathlib import Path

mat_path, lg_path, src_path, mpv_path, turing_path = sys.argv[1:6]

# Respeta el mismo apagador "Extraer color del fondo"
auto_mode = None
if os.path.isfile(src_path):
    try:
        mode = json.loads(Path(src_path).read_text(encoding="utf-8")).get("mode")
        if mode in ("auto_wallpaper", "manual_palette"):
            auto_mode = (mode == "auto_wallpaper")
    except Exception:
        pass
if auto_mode is None and os.path.isfile(mpv_path):
    try:
        auto_mode = bool(json.loads(Path(mpv_path).read_text(encoding="utf-8")).get("enable_colorgen", True))
    except Exception:
        pass
if auto_mode is not True:
    sys.exit(0)

# Respeta los interruptores propios de Liquid Glass ("Cristal de color" y "Tomar del fondo")
try:
    lg = json.loads(Path(lg_path).read_text(encoding="utf-8"))
except Exception:
    sys.exit(0)
if not lg.get("tint_enabled", int(lg.get("tint_alpha", 5)) > 0):
    sys.exit(0)
if not lg.get("tint_from_wallpaper", True):
    sys.exit(0)

mat_txt = Path(mat_path).read_text(encoding="utf-8", errors="ignore")
m = re.search(r"^\s*\$primary\s*:\s*(#[0-9a-fA-F]{6})\s*;", mat_txt, re.MULTILINE)
if not m:
    sys.exit(0)
new_hex = m.group(1).upper()
raw_hex = new_hex.lstrip("#")

changed = str(lg.get("tint_color", "")).upper() != new_hex
if changed:
    lg["tint_color"] = new_hex
    tmp = f"{lg_path}.tmp.{os.getpid()}"
    Path(tmp).write_text(json.dumps(lg, indent=2) + "\n", encoding="utf-8")
    os.replace(tmp, lg_path)

# Persistir tint_color también en Turing.conf (sin depender de DBus/AGS)
if os.path.isfile(turing_path):
    tp = Path(turing_path)
    cur = tp.read_text(encoding="utf-8", errors="ignore")
    sec_re = re.compile(r"(# >>> TURING:LIQUIDGLASS[\s\S]*?# <<< TURING:LIQUIDGLASS)")
    sm = sec_re.search(cur)
    if sm:
        sec = sm.group(1)
        new_sec = re.sub(r"(tint_color\s*=\s*)[0-9a-fA-F]{6}", rf"\g<1>{raw_hex}", sec)
        if new_sec != sec:
            updated = cur[:sm.start(1)] + new_sec + cur[sm.end(1):]
            tmp_t = f"{turing_path}.tmp.{os.getpid()}"
            Path(tmp_t).write_text(updated, encoding="utf-8")
            os.replace(tmp_t, turing_path)
            changed = True

if changed:
    print(new_hex)
PY
)"

  [ -n "$hex" ] || return 0
  local raw_hex="${hex#\#}"

  if command -v hyprctl >/dev/null 2>&1; then
    hyprctl --batch "keyword plugin:liquidglass:tint_color ${raw_hex} ; liquidglass damage" >/dev/null 2>&1 || true
  fi
  if command -v agsv1 >/dev/null 2>&1; then
    agsv1 run-js "globalThis.liquidGlass?.setParam('tint_color', '${hex}');" >/dev/null 2>&1 || true
  fi
}

apply_ags </dev/null >/dev/null 2>&1 &
apply_ags_sourceview </dev/null >/dev/null 2>&1 &
apply_hyprland </dev/null >/dev/null 2>&1 &
apply_hyprlock </dev/null >/dev/null 2>&1 &
apply_lightdark </dev/null >/dev/null 2>&1 &
apply_gtk </dev/null >/dev/null 2>&1 &
apply_qt </dev/null >/dev/null 2>&1 &
apply_fuzzel </dev/null >/dev/null 2>&1 &
apply_term </dev/null >/dev/null 2>&1 &
apply_liquidglass </dev/null >/dev/null 2>&1 &

# Wait for all writers before releasing the lock so subsequent updates cannot interleave
wait
