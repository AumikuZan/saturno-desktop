#!/usr/bin/env bash
# Compila libdockfx.so contra los headers del Hyprland 0.52.2 (Nix) y lo recarga en caliente.
set -euo pipefail
HERE="$(cd "$(dirname "$0")" && pwd)"
PCDIR="$HERE/.pkgconfig"
mkdir -p "$PCDIR"

HL_DEV=/nix/store/7lvv1y5wdzzlrjy14cgqk6rvyf9hp07i-hyprland-0.52.2-dev
HU_DEV=/nix/store/1b3p7ka8pr3frki8qxa78y81nh9qvgkg-hyprutils-0.10.2-dev
HLANG_DEV=/nix/store/a6b99khnw04qyx3a2qnrbmk1c5vrb3nw-hyprlang-0.6.6-dev
HCUR_DEV=/nix/store/a314fxlbqgvmzwb48pzgi243hank5kiy-hyprcursor-0.1.13-dev
HGFX_DEV=/nix/store/1q7vy14xlk5b12cjbwjl6rs26p7vbd70-hyprgraphics-0.4.0-dev
AQ_DEV=/nix/store/qyxk6rr0q03hx4vk6zihxa138apl3yrm-aquamarine-0.9.5-dev

cat > "$PCDIR/hyprland.pc" <<EOF
prefix=/nix/store/n13h1pmiv6n05w0lkd7fbaywg1fc9b4p-hyprland-0.52.2
includedir=$HL_DEV/include

Name: Hyprland
Description: Hyprland header files
Version: 0.52.2
Cflags: -I\${includedir} -I\${includedir}/hyprland/protocols -I\${includedir}/hyprland -I$HU_DEV/include -I$HLANG_DEV/include -I$HCUR_DEV/include -I$HGFX_DEV/include -I$AQ_DEV/include
EOF

export PKG_CONFIG_PATH="$PCDIR:/nix/store/1b3p7ka8pr3frki8qxa78y81nh9qvgkg-hyprutils-0.10.2-dev/lib/pkgconfig:/nix/store/a6b99khnw04qyx3a2qnrbmk1c5vrb3nw-hyprlang-0.6.6-dev/lib/pkgconfig:/nix/store/a314fxlbqgvmzwb48pzgi243hank5kiy-hyprcursor-0.1.13-dev/lib/pkgconfig:/nix/store/1q7vy14xlk5b12cjbwjl6rs26p7vbd70-hyprgraphics-0.4.0-dev/lib/pkgconfig:/nix/store/qyxk6rr0q03hx4vk6zihxa138apl3yrm-aquamarine-0.9.5-dev/lib/pkgconfig:/usr/lib/x86_64-linux-gnu/pkgconfig:/usr/share/pkgconfig"

cd "$HERE"

if [ ! -f build/Makefile ]; then
    rm -rf build/CMakeCache.txt build/CMakeFiles
    cmake -B build -S . >/dev/null
fi
rm -f "$HERE/build/libdockfx.so"
cmake --build build -j4

if [ -n "${HYPRLAND_INSTANCE_SIGNATURE:-}" ] && hyprctl version >/dev/null 2>&1; then
    :
else
    HYPRLAND_INSTANCE_SIGNATURE=""
    for d in $(ls -1dt /run/user/$(id -u)/hypr/*/ 2>/dev/null); do
        [ -d "$d" ] || continue
        sig="$(basename "$d")"
        if HYPRLAND_INSTANCE_SIGNATURE="$sig" hyprctl version >/dev/null 2>&1; then
            export HYPRLAND_INSTANCE_SIGNATURE="$sig"
            break
        fi
    done
fi

if [ -n "${HYPRLAND_INSTANCE_SIGNATURE:-}" ]; then
    hyprctl plugin unload "$HERE/build/libdockfx.so" >/dev/null 2>&1 || true
    sleep 0.05
    hyprctl plugin load "$HERE/build/libdockfx.so"
    timeout 1.5 ags -r "globalThis.syncDockFxGeometry?.()" >/dev/null 2>&1 || true
    sleep 0.1
    hyprctl dockfx status || true
fi
