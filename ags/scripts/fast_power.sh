#!/usr/bin/env bash
# ==============================================================================
# Turing OS — Apagado / Reinicio / Cierre de Sesión Ultra-Rápido
# Uso: fast_power.sh [poweroff|reboot|logout]
# ==============================================================================
ACTION="${1:-poweroff}"
UID_NUM="$(id -u)"

# 1. Desmontar de forma perezosa (lazy) portales FUSE problemáticos que cuelgan user@1000.service
umount -l "/run/user/${UID_NUM}/doc" 2>/dev/null || true
umount -l "/run/user/${UID_NUM}/gvfs" 2>/dev/null || true
pkill -9 -u "$UID_NUM" fusermount3 2>/dev/null || true
pkill -9 -u "$UID_NUM" xdg-document-portal 2>/dev/null || true

# 2. Cerrar todas las ventanas de clientes Wayland rápidamente para que no bloqueen la sesión
if command -v hyprctl >/dev/null 2>&1; then
    PIDS="$(hyprctl clients -j 2>/dev/null | jq -r '.[].pid' 2>/dev/null | sort -u)"
    if [[ -n "$PIDS" ]]; then
        kill -TERM $PIDS 2>/dev/null || true
    fi
fi

# 3. Ejecutar la acción solicitada ignorando inhibidores (-i) para que sea instantáneo
case "$ACTION" in
    poweroff|shutdown)
        systemctl poweroff -i || loginctl poweroff
        ;;
    reboot|restart)
        systemctl reboot -i || loginctl reboot
        ;;
    logout)
        hyprctl dispatch exit 0 2>/dev/null || pkill -TERM Hyprland || loginctl terminate-user "$USER"
        ;;
    *)
        systemctl poweroff -i || loginctl poweroff
        ;;
esac

