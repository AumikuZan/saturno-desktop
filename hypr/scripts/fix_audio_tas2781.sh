#!/usr/bin/env bash
set -euo pipefail

CARD="sofhdadsp"
if ! amixer -c "$CARD" info >/dev/null 2>&1; then
    echo "TAS2781: tarjeta sofhdadsp no presente; omitiendo calibración."
    exit 0
fi

if ! amixer -c "$CARD" cget "iface=CARD,name='Speaker Profile Id'" >/dev/null 2>&1; then
    echo "TAS2781: control 'Speaker Profile Id' no encontrado en $CARD; omitiendo."
    exit 0
fi

amixer -c "$CARD" cset "iface=CARD,name='Speaker Profile Id'" 0 >/dev/null
amixer -c "$CARD" cset "iface=CARD,name='Speaker Config Id'" 0 >/dev/null
amixer -c "$CARD" cset "iface=CARD,name='Speaker Force Firmware Load'" on >/dev/null
amixer -c "$CARD" cset "iface=CARD,name='Speaker Analog Volume'" 18 >/dev/null
amixer -c "$CARD" sset 'Speaker' 100% unmute >/dev/null
amixer -c "$CARD" sset 'Bass Speaker' unmute >/dev/null
amixer -c "$CARD" sset 'DAC2' 100% >/dev/null
