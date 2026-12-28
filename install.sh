#!/usr/bin/env bash
set -euo pipefail

REPO_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
SATURNO_DIR="$HOME/.local/share/saturno-desktop"
AGS_DIR="$HOME/.config/ags"
BIN_DIR="$HOME/.local/bin"

echo "[Saturno] Inyectando saturno-settings en $SATURNO_DIR..."
mkdir -p "$SATURNO_DIR" "$AGS_DIR" "$BIN_DIR"
rm -rf "$SATURNO_DIR/saturno-settings"
cp -a "$REPO_DIR/saturno-settings" "$SATURNO_DIR/saturno-settings"
cp -f "$REPO_DIR/VERSION" "$SATURNO_DIR/VERSION"

echo "[Saturno] Actualizando AGS (conservando positions.json)..."
TMP_POS=""
if [ -f "$AGS_DIR/positions.json" ]; then
  TMP_POS="$(mktemp)"
  cp -f "$AGS_DIR/positions.json" "$TMP_POS"
fi
cp -a "$REPO_DIR/ags/." "$AGS_DIR/"
if [ -n "$TMP_POS" ] && [ -f "$TMP_POS" ]; then
  mv -f "$TMP_POS" "$AGS_DIR/positions.json"
fi

# Instalar fuentes Material Symbols e iconos simbólicos de Saturno/Turing
mkdir -p "$HOME/.local/share/fonts" "$HOME/.local/share/icons/hicolor/scalable/apps"
if [ -d "$REPO_DIR/fonts" ]; then
  cp -f "$REPO_DIR/fonts/"*.ttf "$HOME/.local/share/fonts/" 2>/dev/null || true
  command -v fc-cache >/dev/null 2>&1 && fc-cache -f >/dev/null 2>&1 || true
fi
if [ -d "$REPO_DIR/icons" ]; then
  cp -f "$REPO_DIR/icons/"*.svg "$HOME/.local/share/icons/hicolor/scalable/apps/" 2>/dev/null || true
fi
for ic in turing-start-symbolic.svg turing-symbolic.svg; do
  [ -f "$AGS_DIR/assets/icons/$ic" ] && cp -f "$AGS_DIR/assets/icons/$ic" "$HOME/.local/share/icons/hicolor/scalable/apps/$ic"
done

if [ -f "$REPO_DIR/dist/saturno-bin-x86_64.tar.gz" ]; then
  echo "[Saturno] Instalando binarios nativos y plugins de Hyprland 0.52.2..."
  TMP_BIN="$(mktemp -d)"
  tar -xzf "$REPO_DIR/dist/saturno-bin-x86_64.tar.gz" -C "$TMP_BIN"
  for f in "$TMP_BIN"/*; do
    [ -f "$f" ] || continue
    cp -f "$f" "$BIN_DIR/"
    chmod +x "$BIN_DIR/$(basename "$f")"
  done
  if [ -d "$TMP_BIN/plugins" ]; then
    mkdir -p "$SATURNO_DIR/plugins" \
      "$HOME/hyprbars-custom/build" \
      "$HOME/.config/ags/plugins/liquidglass/build" \
      "$HOME/.config/ags/plugins/dockfx/build"
    cp -f "$TMP_BIN/plugins/"*.so "$SATURNO_DIR/plugins/"
    ln -sfn "$SATURNO_DIR/plugins/libhyprbars.so" "$HOME/hyprbars-custom/build/libhyprbars.so"
    ln -sfn "$SATURNO_DIR/plugins/libliquidglass.so" "$HOME/.config/ags/plugins/liquidglass/build/libliquidglass.so"
    ln -sfn "$SATURNO_DIR/plugins/libdockfx.so" "$HOME/.config/ags/plugins/dockfx/build/libdockfx.so"
    echo "[Saturno] Plugins actualizados (se activarán al reiniciar la sesión de Hyprland)."
  fi
  rm -rf "$TMP_BIN"
fi

echo "[Saturno] Recargando widgets, fondos y barras..."
pkill -x turing-widgets 2>/dev/null || true
[ -x "$BIN_DIR/turing-widgets" ] && nohup "$BIN_DIR/turing-widgets" >/dev/null 2>&1 &
pkill -x mpvpaper-daemon 2>/dev/null || true
[ -x "$BIN_DIR/mpvpaper-daemon" ] && nohup "$BIN_DIR/mpvpaper-daemon" daemon >/dev/null 2>&1 &
pkill -x ags 2>/dev/null || true
command -v ags >/dev/null 2>&1 && nohup ags >/dev/null 2>&1 &

echo "[Saturno] Listo (v$(cat "$SATURNO_DIR/VERSION"))."
