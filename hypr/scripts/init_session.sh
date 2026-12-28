#!/usr/bin/env bash
# ==============================================================================
# Inicio de Sesión Hyprland:
# Bloquea de inmediato con hyprlock (fondo desenfocado) y NO carga nada hasta desbloquear.
# ==============================================================================
STATE_FILE="$HOME/.config/mpvpaper-daemon/state.json"
CACHE_DIR="$HOME/.cache"
TURING_CACHE="$CACHE_DIR/turing"
HW_ENV="$TURING_CACHE/hardware.env"
HW_DETECT="$HOME/.config/hypr/scripts/turing-hw-detect.sh"
TARGET_WALL="$CACHE_DIR/current_wallpaper.jpg"
DEFAULT_WALL="$HOME/.config/ags/assets/images/default_wallpaper.jpg"

mkdir -p "$CACHE_DIR" "$TURING_CACHE"

if [ ! -r "$HW_ENV" ] && [ -x "$HW_DETECT" ]; then
    "$HW_DETECT" || true
fi
[ -r "$HW_ENV" ] && . "$HW_ENV"

if [ -f "$STATE_FILE" ] && command -v jq >/dev/null 2>&1; then
    THUMB=$(jq -r '.thumbnail_path // empty' "$STATE_FILE" 2>/dev/null)
    if [ -n "$THUMB" ] && [ -f "$THUMB" ]; then
        cp -f "$THUMB" "$TARGET_WALL" 2>/dev/null || true
    else
        IMG=$(jq -r '.effective_path // empty' "$STATE_FILE" 2>/dev/null)
        if [ -n "$IMG" ] && [ -f "$IMG" ] && [[ "$IMG" =~ \.(jpg|jpeg|png|webp)$ ]]; then
            cp -f "$IMG" "$TARGET_WALL" 2>/dev/null || true
        fi
    fi
fi

if [ ! -f "$TARGET_WALL" ] && [ -f "$DEFAULT_WALL" ]; then
    cp -f "$DEFAULT_WALL" "$TARGET_WALL" 2>/dev/null || true
fi

# 2. Esperar a que el socket de Wayland esté listo e iniciar hyprlock sin pausas
while [ -z "$WAYLAND_DISPLAY" ] || [ ! -S "${XDG_RUNTIME_DIR}/${WAYLAND_DISPLAY}" ]; do
    sleep 0.05
done

if command -v dbus-update-activation-environment >/dev/null 2>&1; then
    dbus-update-activation-environment --systemd WAYLAND_DISPLAY DISPLAY XDG_CURRENT_DESKTOP HYPRLAND_INSTANCE_SIGNATURE >/dev/null 2>&1 || true
fi
systemctl --user start turing-hyprland-session.target >/dev/null 2>&1 || true

# 3. BLOQUEO INMEDIATO: hyprlock se ejecuta en primer plano.
# Mientras la pantalla esté bloqueada, el script espera aquí.
# ¡Nada del escritorio (AGS, barra, apps, mpvpaper) se cargará todavía!
if ! hyprlock --immediate; then
    sleep 0.1
    hyprlock --immediate
fi

# 4. TRAS DESBLOQUEAR CON ÉXITO:
# En escritorio sin batería evitar power-saver para respuesta instantánea
if [ "${TURING_IS_DESKTOP:-0}" = "1" ] && command -v powerprofilesctl >/dev/null 2>&1; then
    if [ "$(powerprofilesctl get 2>/dev/null || true)" = "power-saver" ]; then
        powerprofilesctl set balanced 2>/dev/null || true
    fi
fi

# Levantar nodo único de color (Rust), AGS, menú contextual de escritorio (Rust), widgets (Rust) y Panel Saturno
if [ -x "$HOME/.local/bin/turing-colorgen" ]; then
    mkdir -p "$TURING_CACHE"
    pkill -x turing-colorgen 2>/dev/null || true
    rm -f "${XDG_RUNTIME_DIR:-/run/user/$(id -u)}/turing-colorgen.sock" 2>/dev/null || true
    "$HOME/.local/bin/turing-colorgen" daemon >"$TURING_CACHE/turing-colorgen.log" 2>&1 &
fi
ags &
if [ -x "$HOME/.local/bin/turing-desktop-menu" ]; then
    mkdir -p "$TURING_CACHE"
    "$HOME/.local/bin/turing-desktop-menu" >"$TURING_CACHE/desktop-menu.log" 2>&1 &
    sleep 0.2
fi
if [ -x "$HOME/.local/bin/turing-widgets" ]; then
    mkdir -p "$TURING_CACHE"
    "$HOME/.local/bin/turing-widgets" >"$TURING_CACHE/turing-widgets.log" 2>&1 &
fi
SATURNO_BIN=""
if [ -x "$HOME/.local/bin/saturno-settings" ]; then
    SATURNO_BIN="$HOME/.local/bin/saturno-settings"
elif command -v saturno-settings >/dev/null 2>&1; then
    SATURNO_BIN="$(command -v saturno-settings)"
fi
if [ -n "$SATURNO_BIN" ]; then
    mkdir -p "$TURING_CACHE"
    "$SATURNO_BIN" --panel-daemon >"$TURING_CACHE/panel-daemon.log" 2>&1 &
fi

# Quick Share (Packet) en segundo plano
if command -v flatpak >/dev/null 2>&1 && flatpak info io.github.nozwock.Packet >/dev/null 2>&1; then
    flatpak run io.github.nozwock.Packet --background >/dev/null 2>&1 &
fi

# Daemon táctil/stylus únicamente en Yoga Book 9i
if [ "${TURING_HAS_YOGABOOK_DECK:-0}" = "1" ] && [ -x "$HOME/.config/ags/scripts/wayland_input_daemon.py" ]; then
    python3 "$HOME/.config/ags/scripts/wayland_input_daemon.py" &
fi

if command -v hypridle >/dev/null 2>&1; then
    hypridle &
fi

# Restaurar Luz nocturna (gammastep) si estaba activa en Ajustes -> Pantalla
if command -v gammastep >/dev/null 2>&1 && [ -f "$HOME/.local/state/saturno/display_prefs.json" ]; then
    NL_TEMP=$(python3 -c 'import json,sys; d=json.load(open(sys.argv[1])); print(int(d.get("night_light_temp",4000)) if d.get("night_light_enabled") else "")' "$HOME/.local/state/saturno/display_prefs.json" 2>/dev/null || true)
    if [ -n "$NL_TEMP" ]; then
        pkill -x gammastep 2>/dev/null || true
        gammastep -m wayland -P -O "$NL_TEMP" >/dev/null 2>&1 &
    fi
fi

# En Turing Safe Mode se omiten mpvpaper y plugins C++ para evitar crashes
if [ "${TURING_SAFE_MODE:-0}" = "1" ]; then
    (
        sleep 2
        if command -v notify-send >/dev/null 2>&1; then
            notify-send -u critical "Turing Safe Mode" "Hyprland falló al iniciar y arrancó sin plugins/efectos. Log: ~/.cache/hyprland.log"
        fi
    ) >/dev/null 2>&1 &
else
    pkill -x mpvpaper-daemon 2>/dev/null || true
    pkill -x saturno-wall-gpu 2>/dev/null || true
    rm -f "${XDG_RUNTIME_DIR:-/run/user/$(id -u)}/saturno-wall-gpu.sock" "${XDG_RUNTIME_DIR:-/run/user/$(id -u)}/mpvpaper-daemon.sock" 2>/dev/null || true
    if [ -x "$HOME/.local/bin/mpvpaper-daemon" ]; then
        "$HOME/.local/bin/mpvpaper-daemon" daemon >"$TURING_CACHE/mpvpaper-daemon.log" 2>&1 &
    elif [ -x "$HOME/.config/ags/scripts/mpvpaper-daemon.py" ]; then
        python3 "$HOME/.config/ags/scripts/mpvpaper-daemon.py" daemon &
    fi

    if [ -f "$HOME/.local/share/saturno-desktop/plugins/libhyprbars.so" ]; then
        hyprctl plugin load "$HOME/.local/share/saturno-desktop/plugins/libhyprbars.so" 2>/dev/null || true
    elif [ -f "/etc/turing-plugins/libhyprbars.so" ]; then
        hyprctl plugin load "/etc/turing-plugins/libhyprbars.so" 2>/dev/null || true
    elif [ -f "$HOME/hyprbars-custom/build/libhyprbars.so" ]; then
        hyprctl plugin load "$HOME/hyprbars-custom/build/libhyprbars.so" 2>/dev/null || true
    fi

    # Liquid Glass 2.0 (Physical Snell meniscus refraction & frosted optical glass)
    if [ -f "$HOME/.local/share/saturno-desktop/plugins/libliquidglass.so" ]; then
        hyprctl plugin load "$HOME/.local/share/saturno-desktop/plugins/libliquidglass.so" 2>/dev/null || true
    elif [ -f "$HOME/.config/ags/plugins/liquidglass/build/libliquidglass.so" ]; then
        hyprctl plugin load "$HOME/.config/ags/plugins/liquidglass/build/libliquidglass.so" 2>/dev/null || true
    elif [ -f "/etc/turing-plugins/libliquidglass.so" ]; then
        hyprctl plugin load "/etc/turing-plugins/libliquidglass.so" 2>/dev/null || true
    fi

    # DockFX (GPU-accelerated dock open/minimize/restore/stash shader animations)
    if [ -f "$HOME/.local/share/saturno-desktop/plugins/libdockfx.so" ]; then
        hyprctl plugin load "$HOME/.local/share/saturno-desktop/plugins/libdockfx.so" 2>/dev/null || true
    elif [ -f "/etc/turing-plugins/libdockfx.so" ]; then
        hyprctl plugin load "/etc/turing-plugins/libdockfx.so" 2>/dev/null || true
    elif [ -f "$HOME/.config/ags/plugins/dockfx/build/libdockfx.so" ]; then
        hyprctl plugin load "$HOME/.config/ags/plugins/dockfx/build/libdockfx.so" 2>/dev/null || true
    fi
fi

# Guía rápida de primer inicio (Windows / Ubuntu) si aún no se completó
if [ ! -f "$HOME/.local/state/turing/welcome_done" ]; then
    (
        sleep 2
        if [ -x "$HOME/.local/bin/saturno-settings" ]; then
            "$HOME/.local/bin/saturno-settings" --welcome
        elif command -v saturno-settings >/dev/null 2>&1; then
            saturno-settings --welcome
        fi
    ) >/dev/null 2>&1 &
fi
