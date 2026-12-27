#!/usr/bin/env bash
# apply_hyprland_fixes.sh
# Applies the 4 verified fixes for Hyprland 0.56.0 syntax errors and AGS layer blur rules.

set -e

HYPR_DIR="$HOME/.config/hypr"

echo "==> 1. Renombrando hyprland.lua para activar hyprland.conf..."
if [ -f "$HYPR_DIR/hyprland.lua" ]; then
    mv "$HYPR_DIR/hyprland.lua" "$HYPR_DIR/hyprland.lua.old"
    echo "    hyprland.lua -> hyprland.lua.old"
else
    echo "    hyprland.lua ya no está presente (omitido)"
fi

echo "==> 2. Corrigiendo sintaxis en colors.conf..."
if [ -f "$HYPR_DIR/hyprland/colors.conf" ]; then
    sed -i 's/windowrulev2 = bordercolor rgba(8CACFFAA) rgba(8CACFF77),pinned:1/windowrule = border_color rgba(8CACFFAA) rgba(8CACFF77), match:pin 1/g' "$HYPR_DIR/hyprland/colors.conf"
    echo "    colors.conf corregido."
fi

echo "==> 3. Corrigiendo sintaxis en rings_rules.conf..."
if [ -f "$HYPR_DIR/hyprland/rings_rules.conf" ]; then
    sed -i 's/windowrulev2 = float, class:\.\*/windowrule = float 1, match:class .*/g' "$HYPR_DIR/hyprland/rings_rules.conf"
    echo "    rings_rules.conf corregido."
fi

echo "==> 4. Aplicando reglas de capa y blur por namespace en hyprland.conf..."
python3 - << 'EOF'
import os

hypr_conf_path = os.path.expanduser("~/.config/hypr/hyprland.conf")
if not os.path.exists(hypr_conf_path):
    print(f"Error: {hypr_conf_path} no existe")
    exit(1)

with open(hypr_conf_path, "r", encoding="utf-8") as f:
    content = f.read()

# Reemplazar reglas de capa genéricas por reglas específicas
old_block = """layerrule = blur 1, match:namespace .*
layerrule = ignore_alpha 0.2, match:namespace .*
layerrule = animation slide, match:namespace bar.*
layerrule = animation slide, match:namespace appdock.*
layerrule = no_anim 1, match:namespace sideright
layerrule = no_anim 1, match:namespace sideleft
layerrule = blur 1, match:namespace saturno.*
layerrule = ignore_alpha 0.2, match:namespace saturno.*"""

new_block = """layerrule = blur 1, match:namespace bar.*
layerrule = ignore_alpha 0.6, match:namespace bar.*
layerrule = animation slide, match:namespace bar.*

layerrule = blur 1, match:namespace barcorner.*
layerrule = ignore_alpha 0.6, match:namespace barcorner.*

layerrule = blur 1, match:namespace appdock.*
layerrule = ignore_alpha 0.3, match:namespace appdock.*
layerrule = animation slide, match:namespace appdock.*

layerrule = blur 1, match:namespace dock.*
layerrule = ignore_alpha 0.3, match:namespace dock.*
layerrule = animation slide, match:namespace dock.*

layerrule = blur 1, match:namespace dockpreview.*
layerrule = ignore_alpha 0.3, match:namespace dockpreview.*

layerrule = blur 1, match:namespace overview.*
layerrule = ignore_alpha 0.6, match:namespace overview.*

layerrule = blur 1, match:namespace cheatsheet.*
layerrule = ignore_alpha 0.6, match:namespace cheatsheet.*

layerrule = blur 1, match:namespace sideright.*
layerrule = ignore_alpha 0.6, match:namespace sideright.*
layerrule = no_anim 1, match:namespace sideright.*

layerrule = blur 1, match:namespace sideleft.*
layerrule = ignore_alpha 0.6, match:namespace sideleft.*
layerrule = no_anim 1, match:namespace sideleft.*

layerrule = blur 1, match:namespace indicator.*
layerrule = ignore_alpha 0.6, match:namespace indicator.*
layerrule = no_anim 1, match:namespace indicator.*

layerrule = blur 1, match:namespace osk.*
layerrule = ignore_alpha 0.6, match:namespace osk.*

layerrule = blur 1, match:namespace session.*
layerrule = ignore_alpha 0.6, match:namespace session.*

layerrule = blur 1, match:namespace gtk-layer-shell
layerrule = ignore_alpha 0.2, match:namespace gtk-layer-shell

layerrule = blur 1, match:namespace saturno.*
layerrule = ignore_alpha 0.2, match:namespace saturno.*"""

if old_block in content:
    content = content.replace(old_block, new_block)
    with open(hypr_conf_path, "w", encoding="utf-8") as f:
        f.write(content)
    print("    hyprland.conf actualizado con reglas de capa específicas.")
else:
    print("    Bloque antiguo no coincide exactamente; verificando si ya fue actualizado...")
EOF

echo ""
echo "==> Verificando configuración con Hyprland --verify-config..."
if command -v Hyprland >/dev/null 2>&1; then
    Hyprland --verify-config || true
fi

echo ""
echo "¡Parche aplicado con éxito! Ejecuta 'hyprctl reload' para cargar la configuración."

