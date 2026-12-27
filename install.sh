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

if [ -f "$REPO_DIR/dist/saturno-bin-x86_64.tar.gz" ]; then
  echo "[Saturno] Instalando binarios nativos en $BIN_DIR..."
  tar -xzf "$REPO_DIR/dist/saturno-bin-x86_64.tar.gz" -C "$BIN_DIR"
  chmod +x "$BIN_DIR/"* 2>/dev/null || true
fi

echo "[Saturno] Recargando widgets y barras..."
pkill -x turing-widgets 2>/dev/null || true
[ -x "$BIN_DIR/turing-widgets" ] && nohup "$BIN_DIR/turing-widgets" >/dev/null 2>&1 &
pkill -x ags 2>/dev/null || true
command -v ags >/dev/null 2>&1 && nohup ags >/dev/null 2>&1 &

echo "[Saturno] Listo (v$(cat "$SATURNO_DIR/VERSION"))."
