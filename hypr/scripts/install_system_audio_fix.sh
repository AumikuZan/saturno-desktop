#!/usr/bin/env bash
set -euo pipefail

if [ "${EUID:-$(id -u)}" -ne 0 ]; then
    echo "Este script debe ejecutarse con sudo: sudo $0" >&2
    exit 1
fi

echo "==> Instalando alsa-ucm-conf..."
apt-get update
apt-get install -y alsa-ucm-conf

echo "==> Configurando /etc/modprobe.d/snd-tas2781.conf..."
cat <<'EOF' > /etc/modprobe.d/snd-tas2781.conf
options snd-hda-intel power_save=0 power_save_controller=N
options snd_sof dsp_power_save=0
EOF

echo "==> Configurando regla udev /etc/udev/rules.d/99-tas2781-pm.rules..."
cat <<'EOF' > /etc/udev/rules.d/99-tas2781-pm.rules
ACTION=="add|change", SUBSYSTEM=="i2c", KERNEL=="i2c-TIAS2781:*", TEST=="power/control", ATTR{power/control}="on"
EOF

echo "==> Creando servicio systemd de resume /etc/systemd/system/tas2781-resume.service..."
cat <<'EOF' > /etc/systemd/system/tas2781-resume.service
[Unit]
Description=Reload TI TAS2781 smart amp firmware after suspend/hibernate
After=suspend.target hibernate.target hybrid-sleep.target suspend-then-hibernate.target

[Service]
Type=oneshot
ExecStart=/usr/bin/amixer -c sofhdadsp cset "iface=CARD,name='Speaker Force Firmware Load'" on

[Install]
WantedBy=suspend.target hibernate.target hybrid-sleep.target suspend-then-hibernate.target
EOF

echo "==> Habilitando servicio y recargando udev..."
systemctl daemon-reload
systemctl enable tas2781-resume.service
udevadm control --reload-rules
udevadm trigger --subsystem-match=i2c || true

if [ -w /sys/bus/i2c/devices/i2c-TIAS2781:00/power/control ]; then
    echo on > /sys/bus/i2c/devices/i2c-TIAS2781:00/power/control
    echo "==> Runtime PM desactivado inmediatamente en i2c-TIAS2781:00."
fi

echo ""
echo "Instalación del sistema completada."
echo "Reinicia el equipo (o reinicia PipeWire/WirePlumber) para activar los perfiles UCM2 y opciones de kernel."
