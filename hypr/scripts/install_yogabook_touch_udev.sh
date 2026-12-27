#!/usr/bin/env bash
set -euo pipefail

if [ "${EUID:-$(id -u)}" -ne 0 ]; then
    echo "Este script debe ejecutarse con sudo: sudo $0" >&2
    exit 1
fi

echo "==> Escribiendo regla udev /etc/udev/rules.d/99-yogabook-touch.rules..."
cat <<'EOF' > /etc/udev/rules.d/99-yogabook-touch.rules
ACTION=="add|change", SUBSYSTEM=="input", ATTRS{name}=="INGENIC Gadget Serial and keyboard Touchscreen Top", ENV{LIBINPUT_DEVICE_GROUP}="yogabook_top"
ACTION=="add|change", SUBSYSTEM=="input", ATTRS{name}=="INGENIC Gadget Serial and keyboard Stylus Top", ENV{LIBINPUT_DEVICE_GROUP}="yogabook_top"
ACTION=="add|change", SUBSYSTEM=="input", ATTRS{name}=="INGENIC Gadget Serial and keyboard Touchscreen Bottom", ENV{LIBINPUT_DEVICE_GROUP}="yogabook_bottom"
ACTION=="add|change", SUBSYSTEM=="input", ATTRS{name}=="INGENIC Gadget Serial and keyboard Stylus Bottom", ENV{LIBINPUT_DEVICE_GROUP}="yogabook_bottom"
EOF

echo "==> Recargando reglas udev..."
udevadm control --reload-rules
udevadm trigger --subsystem-match=input

echo "Regla udev instalada. Si Hyprland no toma los grupos nuevos al instante, reinicia sesión."
