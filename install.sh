#!/usr/bin/env bash
set -euo pipefail

REPO_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
SATURNO_DIR="$HOME/.local/share/saturno-desktop"
AGS_DIR="$HOME/.config/ags"
BIN_DIR="$HOME/.local/bin"

mkdir -p "$SATURNO_DIR" "$AGS_DIR" "$BIN_DIR" "$HOME/.local/share/fonts" "$HOME/.local/share/icons/hicolor/scalable/apps"

rm -rf "$SATURNO_DIR/saturno-settings"
cp -a "$REPO_DIR/saturno-settings" "$SATURNO_DIR/saturno-settings"
cp -f "$REPO_DIR/VERSION" "$SATURNO_DIR/VERSION"

# Si el wrapper de sistema aún no prioriza ~/.local/share/saturno-desktop, crear wrapper local en ~/.local/bin
SYS_SAT="/run/current-system/sw/bin/saturno-settings"
if [ -f "$SYS_SAT" ] && ! grep -q "saturno-desktop/saturno-settings" "$SYS_SAT" 2>/dev/null; then
  rm -f "$BIN_DIR/saturno-settings"
  sed "s|PKG_DIR=.*|PKG_DIR=\"\$HOME/.local/share/saturno-desktop/saturno-settings\"|g; s|PROJECT_DIR=.*|PROJECT_DIR=\"\$HOME/.local/share/saturno-desktop/saturno-settings\"|g" \
    "$SYS_SAT" > "$BIN_DIR/saturno-settings"
  chmod u+rwx "$BIN_DIR/saturno-settings"
fi

TMP_POS=""
if [ -f "$AGS_DIR/positions.json" ]; then
  TMP_POS="$(mktemp)"
  cp -f "$AGS_DIR/positions.json" "$TMP_POS"
fi
cp -af "$REPO_DIR/ags/." "$AGS_DIR/"
if [ -n "$TMP_POS" ] && [ -f "$TMP_POS" ]; then
  mv -f "$TMP_POS" "$AGS_DIR/positions.json"
fi

if [ -d "$REPO_DIR/fonts" ]; then
  cp -f "$REPO_DIR/fonts/"*.ttf "$HOME/.local/share/fonts/" 2>/dev/null || true
  command -v fc-cache >/dev/null 2>&1 && fc-cache -f >/dev/null 2>&1 || true
fi
if [ -d "$REPO_DIR/icons" ]; then
  cp -f "$REPO_DIR/icons/"*.svg "$HOME/.local/share/icons/hicolor/scalable/apps/" 2>/dev/null || true
fi

if [ -f "$REPO_DIR/dist/saturno-bin-x86_64.tar.gz" ]; then
  TMP_BIN="$(mktemp -d)"
  tar -xzf "$REPO_DIR/dist/saturno-bin-x86_64.tar.gz" -C "$TMP_BIN"
  for f in "$TMP_BIN"/*; do
    [ -f "$f" ] || continue
    cp -f "$f" "$BIN_DIR/"
    chmod u+rwx "$BIN_DIR/$(basename "$f")"
  done
  if [ -d "$TMP_BIN/plugins" ]; then
    mkdir -p "$SATURNO_DIR/plugins" \
      "$HOME/hyprbars-custom/build" \
      "$HOME/.config/ags/plugins/liquidglass/build" \
      "$HOME/.config/ags/plugins/dockfx/build"
    cp -f "$TMP_BIN/plugins/"*.so "$SATURNO_DIR/plugins/"
    chmod u+rw "$SATURNO_DIR/plugins/"*.so || true
    ln -sfn "$SATURNO_DIR/plugins/libhyprbars.so" "$HOME/hyprbars-custom/build/libhyprbars.so"
    ln -sfn "$SATURNO_DIR/plugins/libliquidglass.so" "$HOME/.config/ags/plugins/liquidglass/build/libliquidglass.so"
    ln -sfn "$SATURNO_DIR/plugins/libdockfx.so" "$HOME/.config/ags/plugins/dockfx/build/libdockfx.so"
  fi
  rm -rf "$TMP_BIN"
fi

chmod -R u+w "$SATURNO_DIR" "$AGS_DIR" 2>/dev/null || true

pkill -x turing-widgets 2>/dev/null || true
[ -x "$BIN_DIR/turing-widgets" ] && nohup "$BIN_DIR/turing-widgets" >/dev/null 2>&1 &
pkill -x mpvpaper-daemon 2>/dev/null || true
[ -x "$BIN_DIR/mpvpaper-daemon" ] && nohup "$BIN_DIR/mpvpaper-daemon" daemon >/dev/null 2>&1 &
pkill -x ags 2>/dev/null || true
command -v ags >/dev/null 2>&1 && nohup ags >/dev/null 2>&1 &

echo "Saturno Desktop v$(cat "$SATURNO_DIR/VERSION") instalado. Reinicia sesión si se actualizaron plugins de Hyprland."
