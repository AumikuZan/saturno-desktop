"""System shortcuts manager, presets (Turing Default & Windows), and user sets for Hyprland."""

from __future__ import annotations

import copy
import json
import os
import re
import tempfile
import uuid
from dataclasses import asdict, dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Any

from .runner import HOME_DIR, HYPR_CONFIG_DIR, run_cmd_async

SATURNO_SETTINGS_CONFIG_DIR = HOME_DIR / ".config" / "saturno-settings"
SHORTCUTS_STATE_FILE = SATURNO_SETTINGS_CONFIG_DIR / "shortcuts.json"
HYPR_MAIN_CONF = HYPR_CONFIG_DIR / "hyprland.conf"
HYPR_KEYBINDS_CONF = HYPR_CONFIG_DIR / "keybinds.conf"

MOD_ORDER = ("SUPER", "CTRL", "ALT", "SHIFT")

MOD_ALIASES: dict[str, str] = {
    "SUPER": "SUPER",
    "SUPER_L": "SUPER",
    "SUPER_R": "SUPER",
    "MOD4": "SUPER",
    "$MAINMOD": "SUPER",
    "META": "SUPER",
    "WIN": "SUPER",
    "CTRL": "CTRL",
    "CONTROL": "CTRL",
    "CONTROL_L": "CTRL",
    "CONTROL_R": "CTRL",
    "ALT": "ALT",
    "MOD1": "ALT",
    "ALT_L": "ALT",
    "ALT_R": "ALT",
    "SHIFT": "SHIFT",
    "SHIFT_L": "SHIFT",
    "SHIFT_R": "SHIFT",
}

BIND_TYPES: list[tuple[str, str]] = [
    ("bind", "Normal (al pulsar)"),
    ("bindr", "Al soltar tecla"),
    ("binde", "Repetible al mantener"),
    ("bindl", "Funciona con pantalla bloqueada"),
    ("bindel", "Repetible + pantalla bloqueada"),
    ("bindm", "Acción con ratón"),
]

CATEGORIES: list[tuple[str, str, str]] = [
    ("sistema", "Sistema y menú", "system-run-symbolic"),
    ("apps", "Aplicaciones", "view-app-grid-symbolic"),
    ("ventanas", "Ventanas y mosaico", "focus-windows-symbolic"),
    ("workspaces", "Espacios de trabajo", "view-grid-symbolic"),
    ("multimedia", "Multimedia y brillo", "audio-volume-high-symbolic"),
    ("raton", "Ratón y gestos", "input-mouse-symbolic"),
    ("personalizado", "Personalizados", "starred-symbolic"),
]

CATEGORY_LABELS: dict[str, str] = {cid: label for cid, label, _ in CATEGORIES}
CATEGORY_ICONS: dict[str, str] = {cid: icon for cid, _, icon in CATEGORIES}

DISPATCHER_PRESETS: list[tuple[str, str]] = [
    ("exec", "Ejecutar comando / app (exec)"),
    ("killactive", "Cerrar ventana activa (killactive)"),
    ("togglefloating", "Alternar flotante (togglefloating)"),
    ("fullscreen", "Pantalla completa / maximizar (fullscreen)"),
    ("movefocus", "Mover foco (movefocus l/r/u/d)"),
    ("movewindow", "Mover ventana (movewindow l/r/u/d)"),
    ("resizewindow", "Redimensionar ventana (resizewindow)"),
    ("cyclenext", "Cambiar de ventana (cyclenext)"),
    ("workspace", "Cambiar espacio de trabajo (workspace)"),
    ("movetoworkspace", "Mover a espacio de trabajo (movetoworkspace)"),
    ("togglespecialworkspace", "Espacio especial / scratchpad"),
    ("pseudo", "Alternar pseudotiling (pseudo)"),
    ("layoutmsg", "Mensaje de layout (layoutmsg)"),
    ("exit", "Salir de Hyprland (exit)"),
]

KEY_DISPLAY_NAMES: dict[str, str] = {
    "SUPER": "Super",
    "CTRL": "Ctrl",
    "ALT": "Alt",
    "SHIFT": "Shift",
    "Super_L": "Super Izq",
    "Super_R": "Super Der",
    "Return": "Enter",
    "Escape": "Esc",
    "space": "Espacio",
    "Space": "Espacio",
    "BackSpace": "Borrar",
    "Delete": "Supr",
    "Tab": "Tab",
    "ISO_Left_Tab": "Tab",
    "left": "←",
    "Left": "←",
    "right": "→",
    "Right": "→",
    "up": "↑",
    "Up": "↑",
    "down": "↓",
    "Down": "↓",
    "Page_Up": "RePág",
    "Page_Down": "AvPág",
    "Home": "Inicio",
    "End": "Fin",
    "Print": "ImprPant",
    "mouse:272": "Clic Izq",
    "mouse:273": "Clic Der",
    "mouse:274": "Clic Medio",
    "mouse_down": "Rueda ↓",
    "mouse_up": "Rueda ↑",
    "XF86AudioRaiseVolume": "Vol +",
    "XF86AudioLowerVolume": "Vol −",
    "XF86AudioMute": "Silenciar",
    "XF86AudioMicMute": "Silenciar Mic",
    "XF86MonBrightnessUp": "Brillo +",
    "XF86MonBrightnessDown": "Brillo −",
    "XF86AudioNext": "Siguiente",
    "XF86AudioPrev": "Anterior",
    "XF86AudioPlay": "Reproducir",
    "XF86AudioPause": "Pausar",
}

# GDK keyval name -> Hyprland key name normalization
GDK_TO_HYPR_KEY: dict[str, str] = {
    "Left": "left",
    "Right": "right",
    "Up": "up",
    "Down": "down",
    "ISO_Left_Tab": "Tab",
    "KP_Enter": "Return",
}

MODIFIER_KEY_NAMES = {
    "Shift_L",
    "Shift_R",
    "Control_L",
    "Control_R",
    "Alt_L",
    "Alt_R",
    "Meta_L",
    "Meta_R",
    "Super_L",
    "Super_R",
    "Hyper_L",
    "Hyper_R",
    "Caps_Lock",
    "ISO_Level3_Shift",
}


def normalize_mods(mods: list[str] | str) -> list[str]:
    """Normalize a list or string of Hyprland modifiers into canonical order."""
    if isinstance(mods, str):
        tokens = [t for t in re.split(r"[\s+,]+", mods.strip()) if t]
    else:
        tokens = [str(t).strip() for t in mods if str(t).strip()]
    seen: set[str] = set()
    for tok in tokens:
        mapped = MOD_ALIASES.get(tok.upper())
        if mapped:
            seen.add(mapped)
    return [m for m in MOD_ORDER if m in seen]


def normalize_key(key: str) -> str:
    """Normalize key names for consistent Hyprland syntax and conflict detection."""
    clean = (key or "").strip()
    if not clean:
        return ""
    if clean in GDK_TO_HYPR_KEY:
        return GDK_TO_HYPR_KEY[clean]
    if len(clean) == 1 and clean.isalpha():
        return clean.upper()
    if re.fullmatch(r"f([1-9]|1[0-2])", clean, flags=re.IGNORECASE):
        return f"F{clean[1:]}"
    return clean


def key_conflict_signature(bind_type: str, mods: list[str], key: str) -> tuple[str, tuple[str, ...], str]:
    """Return a canonical tuple identifying a binding trigger for conflict checks."""
    return (
        (bind_type or "bind").strip().lower(),
        tuple(normalize_mods(mods)),
        normalize_key(key).lower(),
    )


def format_key_label(key: str) -> str:
    """Format a Hyprland key name into a friendly keycap label."""
    if not key:
        return "—"
    if key in KEY_DISPLAY_NAMES:
        return KEY_DISPLAY_NAMES[key]
    if re.fullmatch(r"f([1-9]|1[0-2])", key, flags=re.IGNORECASE):
        return key.upper()
    if len(key) == 1:
        return key.upper()
    return key


def format_shortcut_chips(mods: list[str], key: str, bind_type: str = "bind") -> list[str]:
    """Return a list of keycap strings for visual rendering."""
    chips = [KEY_DISPLAY_NAMES.get(m, m) for m in normalize_mods(mods)]
    if key:
        chips.append(format_key_label(key))
    if bind_type == "bindr" and key in ("Super_L", "Super_R"):
        # Super_L/Super_R release bind is triggered by pressing & releasing Super alone
        return [format_key_label(key)]
    return chips or ["Sin asignar"]


def gdk_event_to_shortcut(keyval_name: str | None, state_flags: int) -> tuple[list[str], str] | None:
    """Convert GDK keyval name + modifier bitmask into (mods, hypr_key).

    Returns None when only a modifier key was pressed (except standalone Super_L/Super_R
    which callers can handle explicitly if needed).
    """
    if not keyval_name:
        return None
    if keyval_name in MODIFIER_KEY_NAMES:
        return None

    # Gdk.ModifierType standard bit values (GTK4):
    # SHIFT_MASK = 1 << 0, CONTROL_MASK = 1 << 2, ALT_MASK = 1 << 3, SUPER_MASK = 1 << 26, META_MASK = 1 << 28
    mods: list[str] = []
    if state_flags & (1 << 26) or state_flags & (1 << 28):
        mods.append("SUPER")
    if state_flags & (1 << 2):
        mods.append("CTRL")
    if state_flags & (1 << 3):
        mods.append("ALT")
    if state_flags & (1 << 0):
        mods.append("SHIFT")

    hypr_key = normalize_key(keyval_name)
    if not hypr_key:
        return None
    return (normalize_mods(mods), hypr_key)


@dataclass
class ShortcutItem:
    """Single Hyprland keybinding entry."""

    id: str
    title: str
    category: str
    bind_type: str
    mods: list[str]
    key: str
    dispatcher: str
    arg: str = ""
    enabled: bool = True
    comment: str = ""

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_dict(cls, raw: dict[str, Any]) -> ShortcutItem:
        return cls(
            id=str(raw.get("id") or f"bind_{uuid.uuid4().hex[:8]}"),
            title=str(raw.get("title") or "Atajo sin nombre"),
            category=str(raw.get("category") or "personalizado"),
            bind_type=str(raw.get("bind_type") or "bind"),
            mods=normalize_mods(raw.get("mods") or []),
            key=normalize_key(str(raw.get("key") or "")),
            dispatcher=str(raw.get("dispatcher") or "exec"),
            arg=str(raw.get("arg") or ""),
            enabled=bool(raw.get("enabled", True)),
            comment=str(raw.get("comment") or ""),
        )

    def to_hypr_line(self) -> str:
        """Render this shortcut as a valid Hyprland config line."""
        mods_str = " ".join(normalize_mods(self.mods))
        key_str = self.key.strip()
        disp = self.dispatcher.strip()
        arg = self.arg.strip()
        btype = self.bind_type.strip() or "bind"
        if arg:
            line = f"{btype} = {mods_str}, {key_str}, {disp}, {arg}"
        elif btype == "bindm":
            line = f"{btype} = {mods_str}, {key_str}, {disp}"
        else:
            line = f"{btype} = {mods_str}, {key_str}, {disp},"
        if not self.enabled:
            return f"# [desactivado] {line}"
        return line


@dataclass
class ShortcutPreset:
    """Built-in or user-saved collection of shortcuts."""

    id: str
    name: str
    description: str
    builtin: bool = False
    created_at: str = ""
    bindings: list[ShortcutItem] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "name": self.name,
            "description": self.description,
            "builtin": self.builtin,
            "created_at": self.created_at,
            "bindings": [b.to_dict() for b in self.bindings],
        }

    @classmethod
    def from_dict(cls, raw: dict[str, Any]) -> ShortcutPreset:
        return cls(
            id=str(raw.get("id") or f"set_{uuid.uuid4().hex[:8]}"),
            name=str(raw.get("name") or "Conjunto personalizado"),
            description=str(raw.get("description") or ""),
            builtin=bool(raw.get("builtin", False)),
            created_at=str(raw.get("created_at") or ""),
            bindings=[ShortcutItem.from_dict(b) for b in (raw.get("bindings") or [])],
        )


def _workspace_bindings() -> list[ShortcutItem]:
    items: list[ShortcutItem] = []
    for n in range(1, 11):
        key = str(n % 10)
        items.append(
            ShortcutItem(
                id=f"ws_switch_{n}",
                title=f"Ir al escritorio {n}",
                category="workspaces",
                bind_type="bind",
                mods=["SUPER"],
                key=key,
                dispatcher="exec",
                arg=f"~/.config/hypr/scripts/ws_monitor.sh switch {n}",
            )
        )
    for n in range(1, 11):
        key = str(n % 10)
        items.append(
            ShortcutItem(
                id=f"ws_move_{n}",
                title=f"Mover ventana al escritorio {n}",
                category="workspaces",
                bind_type="bind",
                mods=["SUPER", "SHIFT"],
                key=key,
                dispatcher="exec",
                arg=f"~/.config/hypr/scripts/ws_monitor.sh move {n}",
            )
        )
    return items


def _common_mouse_and_media_bindings() -> list[ShortcutItem]:
    return [
        ShortcutItem("ws_scroll_next", "Siguiente escritorio (rueda)", "raton", "bind", ["SUPER"], "mouse_down", "workspace", "m+1"),
        ShortcutItem("ws_scroll_prev", "Escritorio anterior (rueda)", "raton", "bind", ["SUPER"], "mouse_up", "workspace", "m-1"),
        ShortcutItem("mouse_move", "Mover ventana arrastrando", "raton", "bindm", ["SUPER"], "mouse:272", "movewindow", ""),
        ShortcutItem("mouse_resize", "Redimensionar ventana arrastrando", "raton", "bindm", ["SUPER"], "mouse:273", "resizewindow", ""),
        ShortcutItem("media_vol_up", "Subir volumen (+5%)", "multimedia", "bindel", [], "XF86AudioRaiseVolume", "exec", "wpctl set-volume -l 1 @DEFAULT_AUDIO_SINK@ 5%+"),
        ShortcutItem("media_vol_down", "Bajar volumen (−5%)", "multimedia", "bindel", [], "XF86AudioLowerVolume", "exec", "wpctl set-volume -l 1 @DEFAULT_AUDIO_SINK@ 5%-"),
        ShortcutItem("media_vol_mute", "Silenciar audio", "multimedia", "bindel", [], "XF86AudioMute", "exec", "wpctl set-mute @DEFAULT_AUDIO_SINK@ toggle"),
        ShortcutItem("media_mic_mute", "Silenciar micrófono", "multimedia", "bindel", [], "XF86AudioMicMute", "exec", "wpctl set-mute @DEFAULT_AUDIO_SOURCE@ toggle"),
        ShortcutItem("media_bright_up", "Subir brillo (+5%)", "multimedia", "bindel", [], "XF86MonBrightnessUp", "exec", "~/.config/hypr/scripts/brightness.sh 5%+"),
        ShortcutItem("media_bright_down", "Bajar brillo (−5%)", "multimedia", "bindel", [], "XF86MonBrightnessDown", "exec", "~/.config/hypr/scripts/brightness.sh 5%-"),
        ShortcutItem("media_next", "Pista siguiente", "multimedia", "bindl", [], "XF86AudioNext", "exec", "playerctl next"),
        ShortcutItem("media_pause", "Pausar / Reproducir (Pause)", "multimedia", "bindl", [], "XF86AudioPause", "exec", "playerctl play-pause"),
        ShortcutItem("media_play", "Reproducir / Pausar (Play)", "multimedia", "bindl", [], "XF86AudioPlay", "exec", "playerctl play-pause"),
        ShortcutItem("media_prev", "Pista anterior", "multimedia", "bindl", [], "XF86AudioPrev", "exec", "playerctl previous"),
        # Capturas de pantalla (sistema nativo de Turing)
        ShortcutItem("ss_default", "Captura de pantalla (modo configurado)", "sistema", "bind", [], "Print", "exec", "~/.local/bin/saturno-settings --screenshot"),
        ShortcutItem("ss_region", "Captura de región", "sistema", "bind", ["SHIFT"], "Print", "exec", "~/.local/bin/saturno-settings --screenshot --area region"),
        ShortcutItem("ss_fullscreen", "Captura de pantalla completa", "sistema", "bind", ["CTRL"], "Print", "exec", "~/.local/bin/saturno-settings --screenshot --area fullscreen"),
    ]


def build_turing_default_preset() -> ShortcutPreset:
    """Exact default preset matching the user's current Turing Linux Hyprland configuration."""
    bindings: list[ShortcutItem] = [
        # Sistema y menú
        ShortcutItem("start_menu_l", "Abrir menú Inicio (Super izquierdo)", "sistema", "bindr", ["SUPER"], "Super_L", "exec", "~/.local/bin/saturno-settings --start-menu --toggle"),
        ShortcutItem("start_menu_r", "Abrir menú Inicio (Super derecho)", "sistema", "bindr", ["SUPER"], "Super_R", "exec", "~/.local/bin/saturno-settings --start-menu --toggle"),
        ShortcutItem("app_launcher", "Lanzador de aplicaciones (Wofi)", "sistema", "bind", ["SUPER"], "R", "exec", "$menu"),
        ShortcutItem("saturno_rings", "Saturno: Sistema en Anillos", "sistema", "bind", ["SUPER"], "K", "exec", "~/.config/ags/scripts/rings/saturno"),
        ShortcutItem("hypr_exit", "Cerrar sesión de Hyprland", "sistema", "bind", ["SUPER"], "M", "exit", ""),
        # Aplicaciones
        ShortcutItem("app_terminal", "Abrir terminal", "apps", "bind", ["SUPER"], "Q", "exec", "$terminal"),
        ShortcutItem("app_files", "Gestor de archivos", "apps", "bind", ["SUPER"], "E", "exec", "$fileManager"),
        ShortcutItem("app_browser", "Navegador web (Firefox)", "apps", "bind", ["SUPER"], "A", "exec", "$firefox"),
        # Ventanas y mosaico
        ShortcutItem("win_close", "Cerrar ventana activa", "ventanas", "bind", ["ALT"], "F4", "killactive", ""),
        ShortcutItem("win_float", "Alternar ventana flotante", "ventanas", "bind", ["SUPER"], "V", "togglefloating", ""),
        ShortcutItem("win_pseudo", "Alternar pseudotiling (dwindle)", "ventanas", "bind", ["SUPER"], "P", "pseudo", ""),
        ShortcutItem("win_split", "Alternar división vertical/horizontal", "ventanas", "bind", ["SUPER"], "J", "layoutmsg", "togglesplit"),
        ShortcutItem("focus_left", "Enfocar ventana a la izquierda", "ventanas", "bind", ["SUPER"], "left", "movefocus", "l"),
        ShortcutItem("focus_right", "Enfocar ventana a la derecha", "ventanas", "bind", ["SUPER"], "right", "movefocus", "r"),
        ShortcutItem("focus_up", "Enfocar ventana arriba", "ventanas", "bind", ["SUPER"], "up", "movefocus", "u"),
        ShortcutItem("focus_down", "Enfocar ventana abajo", "ventanas", "bind", ["SUPER"], "down", "movefocus", "d"),
        ShortcutItem("open_settings", "Abrir Ajustes", "sistema", "bind", ["SUPER"], "S", "exec", "saturno-settings"),
        ShortcutItem("scratch_toggle", "Mostrar / ocultar cajón especial (magic)", "ventanas", "bind", ["SUPER", "ALT"], "S", "togglespecialworkspace", "magic"),
        ShortcutItem("scratch_move", "Enviar ventana al cajón especial", "ventanas", "bind", ["SUPER", "SHIFT"], "S", "movetoworkspace", "special:magic"),
    ]
    bindings.extend(_workspace_bindings())
    bindings.extend(_common_mouse_and_media_bindings())
    return ShortcutPreset(
        id="turing_default",
        name="Turing Linux (Predeterminado)",
        description="Tu configuración actual de Turing Linux con navegación Hyprland y Menú Inicio",
        builtin=True,
        bindings=bindings,
    )


def build_windows_preset() -> ShortcutPreset:
    """Windows 10/11-inspired shortcut preset adapted for Hyprland & Turing Linux."""
    bindings: list[ShortcutItem] = [
        # Sistema y menú
        ShortcutItem("start_menu_l", "Abrir menú Inicio (Super izquierdo)", "sistema", "bindr", ["SUPER"], "Super_L", "exec", "~/.local/bin/saturno-settings --start-menu --toggle"),
        ShortcutItem("start_menu_r", "Abrir menú Inicio (Super derecho)", "sistema", "bindr", ["SUPER"], "Super_R", "exec", "~/.local/bin/saturno-settings --start-menu --toggle"),
        ShortcutItem("app_launcher", "Ejecutar / Lanzador rápido", "sistema", "bind", ["SUPER"], "R", "exec", "$menu"),
        ShortcutItem("open_settings", "Abrir Ajustes del sistema", "sistema", "bind", ["SUPER"], "I", "exec", "~/.local/bin/saturno-settings"),
        ShortcutItem("open_control_center", "Centro de Control y Notificaciones", "sistema", "bind", ["SUPER"], "N", "exec", "~/.local/bin/saturno-settings --panel --toggle"),
        ShortcutItem("lock_screen", "Bloquear pantalla", "sistema", "bind", ["SUPER"], "L", "exec", "hyprlock"),
        ShortcutItem("ss_win_snip", "Recorte de pantalla (región)", "sistema", "bind", ["SUPER", "SHIFT"], "S", "exec", "~/.local/bin/saturno-settings --screenshot --area region"),
        ShortcutItem("saturno_rings", "Saturno: Sistema en Anillos", "sistema", "bind", ["SUPER"], "K", "exec", "~/.config/ags/scripts/rings/saturno"),
        ShortcutItem("task_manager", "Administrador de tareas", "sistema", "bind", ["CTRL", "SHIFT"], "Escape", "exec", "missioncenter || gnome-system-monitor"),
        # Aplicaciones
        ShortcutItem("app_files", "Explorador de archivos", "apps", "bind", ["SUPER"], "E", "exec", "$fileManager"),
        ShortcutItem("app_terminal", "Abrir terminal", "apps", "bind", ["SUPER"], "X", "exec", "$terminal"),
        ShortcutItem("app_terminal_alt", "Abrir terminal (Ctrl + Alt + T)", "apps", "bind", ["CTRL", "ALT"], "T", "exec", "$terminal"),
        ShortcutItem("app_browser", "Navegador web (Firefox)", "apps", "bind", ["SUPER"], "B", "exec", "$firefox"),
        # Ventanas y mosaico (estilo Snap / Alt+Tab de Windows)
        ShortcutItem("win_close", "Cerrar ventana activa", "ventanas", "bind", ["ALT"], "F4", "killactive", ""),
        ShortcutItem("win_alt_tab", "Cambiar a ventana siguiente", "ventanas", "bind", ["ALT"], "Tab", "cyclenext", ""),
        ShortcutItem("win_alt_shift_tab", "Cambiar a ventana anterior", "ventanas", "bind", ["ALT", "SHIFT"], "Tab", "cyclenext", "prev"),
        ShortcutItem("win_maximize", "Maximizar / restaurar ventana", "ventanas", "bind", ["SUPER"], "up", "fullscreen", "1"),
        ShortcutItem("win_float", "Alternar ventana flotante", "ventanas", "bind", ["SUPER"], "down", "togglefloating", ""),
        ShortcutItem("win_snap_left", "Acoplar ventana a la izquierda", "ventanas", "bind", ["SUPER"], "left", "movewindow", "l"),
        ShortcutItem("win_snap_right", "Acoplar ventana a la derecha", "ventanas", "bind", ["SUPER"], "right", "movewindow", "r"),
        ShortcutItem("win_fullscreen", "Pantalla completa", "ventanas", "bind", [], "F11", "fullscreen", "0"),
        ShortcutItem("win_split", "Alternar división de mosaico", "ventanas", "bind", ["SUPER"], "J", "layoutmsg", "togglesplit"),
        ShortcutItem("scratch_toggle", "Mostrar / ocultar cajón especial", "ventanas", "bind", ["SUPER"], "D", "togglespecialworkspace", "magic"),
        ShortcutItem("scratch_move", "Enviar ventana al cajón especial", "ventanas", "bind", ["SUPER", "SHIFT"], "D", "movetoworkspace", "special:magic"),
        # Espacios de trabajo estilo Windows (Ctrl+Win+Izq/Der) + numéricos
        ShortcutItem("ws_prev_win", "Escritorio virtual anterior", "workspaces", "bind", ["SUPER", "CTRL"], "left", "workspace", "m-1"),
        ShortcutItem("ws_next_win", "Escritorio virtual siguiente", "workspaces", "bind", ["SUPER", "CTRL"], "right", "workspace", "m+1"),
    ]
    bindings.extend(_workspace_bindings())
    bindings.extend(_common_mouse_and_media_bindings())
    return ShortcutPreset(
        id="windows",
        name="Estilo Windows",
        description="Atajos clásicos de Windows: Alt+Tab, Win+E, Win+I, Win+L, Win+Flechas y Ctrl+Win+Flechas",
        builtin=True,
        bindings=bindings,
    )


def get_builtin_presets() -> list[ShortcutPreset]:
    """Return fresh instances of all built-in shortcut presets."""
    return [build_turing_default_preset(), build_windows_preset()]


def _atomic_write_text(path: Path, content: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(prefix=f".{path.name}.", suffix=".tmp", dir=str(path.parent))
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            fh.write(content)
            fh.flush()
            os.fsync(fh.fileno())
        os.replace(tmp_name, path)
    except Exception:
        try:
            os.unlink(tmp_name)
        except OSError:
            pass
        raise


def render_keybinds_conf(bindings: list[ShortcutItem], profile_name: str = "") -> str:
    """Render bindings into a clean, grouped ~/.config/hypr/keybinds.conf file."""
    lines = [
        "# =============================================================================",
        "# Turing Linux — Atajos de teclado (keybinds.conf)",
        "# Gestionado automáticamente por Saturno Settings (Editor visual de atajos)",
        f"# Perfil activo: {profile_name or 'Personalizado'}",
        "# =============================================================================",
        "",
    ]

    grouped: dict[str, list[ShortcutItem]] = {}
    for item in bindings:
        grouped.setdefault(item.category, []).append(item)

    ordered_cats = [cid for cid, _, _ in CATEGORIES]
    for extra_cat in grouped:
        if extra_cat not in ordered_cats:
            ordered_cats.append(extra_cat)

    for cid in ordered_cats:
        cat_items = grouped.get(cid)
        if not cat_items:
            continue
        lines.append(f"# --- {CATEGORY_LABELS.get(cid, cid.title())} ---")
        for item in cat_items:
            if item.title:
                lines.append(f"# {item.title}")
            lines.append(item.to_hypr_line())
        lines.append("")

    # Dedicated submap for Saturno Edit Mode (ghost workspace): blocks all other keybinds
    saturno_exit_binds = [
        "bind = , Escape, exec, ~/.config/ags/scripts/rings/saturno off",
    ]
    saturno_item = next(
        (b for b in bindings if b.id == "saturno_rings" and b.enabled and b.key.strip()),
        None,
    )
    if saturno_item is not None:
        mods_str = " ".join(normalize_mods(saturno_item.mods))
        saturno_exit_binds.append(
            f"bind = {mods_str}, {saturno_item.key.strip()}, exec, ~/.config/ags/scripts/rings/saturno off"
        )
    else:
        saturno_exit_binds.append(
            "bind = SUPER, K, exec, ~/.config/ags/scripts/rings/saturno off"
        )

    lines.extend([
        "# --- Modo Edición Saturno (bloqueo de atajos en escritorio fantasma) ---",
        "submap = saturno-edit",
        *saturno_exit_binds,
        "submap = reset",
        "",
    ])

    return "\n".join(lines).rstrip() + "\n"


def ensure_hyprland_keybinds_source(
    hypr_conf: Path = HYPR_MAIN_CONF,
    keybinds_conf: Path = HYPR_KEYBINDS_CONF,
) -> bool:
    """Migrate inline ### KEYBINDINGS ### in hyprland.conf to `source = ~/.config/hypr/keybinds.conf`.

    Returns True if hyprland.conf was modified, False if already migrated or missing.
    """
    if not hypr_conf.exists():
        return False

    text = hypr_conf.read_text(encoding="utf-8", errors="ignore")
    source_line = "source = ~/.config/hypr/keybinds.conf"
    if any(l.strip() == source_line for l in text.splitlines()):
        return False

    # Create a one-time backup before modifying hyprland.conf
    backup_path = hypr_conf.with_name(f"{hypr_conf.name}.bak-pre-keybinds")
    if not backup_path.exists():
        _atomic_write_text(backup_path, text)

    lines = text.splitlines()
    start_idx: int | None = None
    end_idx: int | None = None
    for idx, line in enumerate(lines):
        if start_idx is None and "### KEYBINDINGS ###" in line:
            start_idx = idx
        elif start_idx is not None and idx > start_idx + 2 and "### WINDOWS AND WORKSPACES ###" in line:
            # Walk back over the preceding ### banner line if present
            end_idx = idx - 1 if idx > 0 and lines[idx - 1].strip().startswith("###") else idx
            break

    if start_idx is not None and end_idx is not None:
        new_section = [
            "### KEYBINDINGS ###",
            "###################",
            "",
            "# See https://wiki.hypr.land/Configuring/Keywords/",
            "$mainMod = SUPER # Sets \"Windows\" key as main modifier",
            "",
            "# Atajos gestionados por Saturno Settings (Editor visual de atajos)",
            source_line,
            "",
        ]
        # Replace from start_idx up to end_idx
        updated_lines = lines[:start_idx] + new_section + lines[end_idx:]
    else:
        # Fallback: comment out top-level bind lines and append source before Turing.conf
        updated_lines = []
        inserted = False
        for line in lines:
            stripped = line.strip()
            if re.match(r"^bind[a-z]*\s*=", stripped):
                updated_lines.append(f"# [migrado a keybinds.conf] {line}")
                continue
            if not inserted and stripped == "source = ~/.config/hypr/Turing.conf":
                updated_lines.append(source_line)
                inserted = True
            updated_lines.append(line)
        if not inserted:
            updated_lines.append(source_line)

    _atomic_write_text(hypr_conf, "\n".join(updated_lines) + "\n")
    return True


class ShortcutsManager:
    """Manages active shortcuts, built-in presets, custom user sets, and Hyprland sync."""

    def __init__(
        self,
        state_file: Path = SHORTCUTS_STATE_FILE,
        keybinds_conf: Path = HYPR_KEYBINDS_CONF,
        hypr_conf: Path = HYPR_MAIN_CONF,
    ) -> None:
        self.state_file = state_file
        self.keybinds_conf = keybinds_conf
        self.hypr_conf = hypr_conf
        self._builtin_presets: dict[str, ShortcutPreset] = {p.id: p for p in get_builtin_presets()}
        self.active_profile_id: str = "turing_default"
        self.bindings: list[ShortcutItem] = copy.deepcopy(self._builtin_presets["turing_default"].bindings)
        self.custom_sets: dict[str, ShortcutPreset] = {}
        self.load()

    def load(self) -> None:
        """Load saved state & custom sets from disk, falling back to Turing Default."""
        if not self.state_file.exists():
            self.active_profile_id = "turing_default"
            self.bindings = copy.deepcopy(self._builtin_presets["turing_default"].bindings)
            self.custom_sets = {}
            return
        try:
            data = json.loads(self.state_file.read_text(encoding="utf-8"))
        except Exception:
            return

        if not isinstance(data, dict):
            return

        self.active_profile_id = str(data.get("active_profile_id") or "turing_default")
        raw_bindings = data.get("active_bindings")
        if isinstance(raw_bindings, list) and raw_bindings:
            self.bindings = [ShortcutItem.from_dict(b) for b in raw_bindings if isinstance(b, dict)]
        else:
            self.bindings = copy.deepcopy(self._builtin_presets["turing_default"].bindings)

        self.custom_sets = {}
        raw_sets = data.get("custom_sets")
        if isinstance(raw_sets, dict):
            for sid, sdata in raw_sets.items():
                if isinstance(sdata, dict):
                    preset = ShortcutPreset.from_dict({**sdata, "id": sid, "builtin": False})
                    self.custom_sets[preset.id] = preset

    def save_state(self) -> None:
        """Persist active bindings and user-saved custom sets to JSON."""
        payload = {
            "version": 1,
            "active_profile_id": self.active_profile_id,
            "active_bindings": [b.to_dict() for b in self.bindings],
            "custom_sets": {sid: s.to_dict() for sid, s in self.custom_sets.items()},
        }
        _atomic_write_text(self.state_file, json.dumps(payload, indent=2, ensure_ascii=False) + "\n")

    def list_presets(self) -> list[ShortcutPreset]:
        """Return built-in presets followed by user-saved sets sorted by name."""
        builtins = [copy.deepcopy(p) for p in self._builtin_presets.values()]
        customs = sorted(
            (copy.deepcopy(p) for p in self.custom_sets.values()),
            key=lambda p: p.name.lower(),
        )
        return builtins + customs

    def get_active_profile_name(self) -> str:
        if self.active_profile_id in self._builtin_presets:
            return self._builtin_presets[self.active_profile_id].name
        if self.active_profile_id in self.custom_sets:
            return self.custom_sets[self.active_profile_id].name
        return "Personalizado"

    def is_modified_from_active_profile(self) -> bool:
        """Return True if current bindings differ from the active profile's stored bindings."""
        ref: ShortcutPreset | None = (
            self._builtin_presets.get(self.active_profile_id)
            or self.custom_sets.get(self.active_profile_id)
        )
        if ref is None:
            return True
        return [b.to_dict() for b in self.bindings] != [b.to_dict() for b in ref.bindings]

    def sync_to_hyprland(self, reload_hypr: bool = True) -> None:
        """Write keybinds.conf, ensure hyprland.conf sources it, and optionally reload Hyprland."""
        self.save_state()
        ensure_hyprland_keybinds_source(self.hypr_conf, self.keybinds_conf)
        conf_text = render_keybinds_conf(self.bindings, profile_name=self.get_active_profile_name())
        _atomic_write_text(self.keybinds_conf, conf_text)
        if reload_hypr:
            run_cmd_async(["hyprctl", "reload"], timeout=4.0)

    def apply_profile(self, profile_id: str, reload_hypr: bool = True) -> bool:
        """Apply a built-in preset or user-saved set by ID."""
        source = self._builtin_presets.get(profile_id) or self.custom_sets.get(profile_id)
        if source is None:
            return False
        self.active_profile_id = source.id
        self.bindings = copy.deepcopy(source.bindings)
        self.sync_to_hyprland(reload_hypr=reload_hypr)
        return True

    def save_custom_set(
        self,
        name: str,
        description: str = "",
        set_id: str | None = None,
        reload_hypr: bool = False,
    ) -> ShortcutPreset:
        """Save the current bindings as a named user shortcut set."""
        clean_name = name.strip()
        if not clean_name:
            raise ValueError("El nombre del conjunto no puede estar vacío")

        # If overwriting an existing custom set by matching name (case-insensitive)
        target_id = set_id
        if target_id is None:
            for existing in self.custom_sets.values():
                if existing.name.lower() == clean_name.lower():
                    target_id = existing.id
                    break
        if target_id is None or target_id in self._builtin_presets:
            slug = re.sub(r"[^a-z0-9]+", "_", clean_name.lower()).strip("_") or "custom"
            target_id = f"user_{slug}_{uuid.uuid4().hex[:6]}"

        preset = ShortcutPreset(
            id=target_id,
            name=clean_name,
            description=description.strip() or f"Conjunto guardado ({len(self.bindings)} atajos)",
            builtin=False,
            created_at=datetime.now().isoformat(timespec="seconds"),
            bindings=copy.deepcopy(self.bindings),
        )
        self.custom_sets[preset.id] = preset
        self.active_profile_id = preset.id
        if reload_hypr:
            self.sync_to_hyprland(reload_hypr=True)
        else:
            self.save_state()
        return copy.deepcopy(preset)

    def delete_custom_set(self, set_id: str) -> bool:
        """Delete a user-saved shortcut set (built-in presets cannot be deleted)."""
        if set_id not in self.custom_sets:
            return False
        del self.custom_sets[set_id]
        if self.active_profile_id == set_id:
            self.active_profile_id = "custom"
        self.save_state()
        return True

    def find_conflicts(
        self,
        mods: list[str],
        key: str,
        bind_type: str = "bind",
        exclude_id: str | None = None,
    ) -> list[ShortcutItem]:
        """Find enabled bindings sharing the same trigger signature."""
        sig = key_conflict_signature(bind_type, mods, key)
        if not sig[2]:
            return []
        conflicts: list[ShortcutItem] = []
        for b in self.bindings:
            if not b.enabled or b.id == exclude_id:
                continue
            if key_conflict_signature(b.bind_type, b.mods, b.key) == sig:
                conflicts.append(b)
        return conflicts

    def update_binding(self, item: ShortcutItem, reload_hypr: bool = True) -> bool:
        """Update an existing binding by ID or append if new, then sync."""
        item.mods = normalize_mods(item.mods)
        item.key = normalize_key(item.key)
        for idx, existing in enumerate(self.bindings):
            if existing.id == item.id:
                self.bindings[idx] = copy.deepcopy(item)
                self.sync_to_hyprland(reload_hypr=reload_hypr)
                return True
        self.bindings.append(copy.deepcopy(item))
        self.sync_to_hyprland(reload_hypr=reload_hypr)
        return True

    def add_binding(
        self,
        title: str,
        mods: list[str],
        key: str,
        dispatcher: str = "exec",
        arg: str = "",
        category: str = "personalizado",
        bind_type: str = "bind",
        reload_hypr: bool = True,
    ) -> ShortcutItem:
        """Create and persist a new custom shortcut."""
        item = ShortcutItem(
            id=f"custom_{uuid.uuid4().hex[:8]}",
            title=title.strip() or "Atajo personalizado",
            category=category if category in CATEGORY_LABELS else "personalizado",
            bind_type=bind_type or "bind",
            mods=normalize_mods(mods),
            key=normalize_key(key),
            dispatcher=dispatcher.strip() or "exec",
            arg=arg.strip(),
            enabled=True,
        )
        self.bindings.append(item)
        self.sync_to_hyprland(reload_hypr=reload_hypr)
        return copy.deepcopy(item)

    def delete_binding(self, bind_id: str, reload_hypr: bool = True) -> bool:
        """Delete a shortcut by ID and sync."""
        before = len(self.bindings)
        self.bindings = [b for b in self.bindings if b.id != bind_id]
        if len(self.bindings) == before:
            return False
        self.sync_to_hyprland(reload_hypr=reload_hypr)
        return True

    def set_binding_enabled(self, bind_id: str, enabled: bool, reload_hypr: bool = True) -> bool:
        """Enable or disable a shortcut by ID and sync."""
        for b in self.bindings:
            if b.id == bind_id:
                b.enabled = bool(enabled)
                self.sync_to_hyprland(reload_hypr=reload_hypr)
                return True
        return False
