"""Dynamic Material You + Liquid Glass ThemeManager for GTK4 / Libadwaita."""

from __future__ import annotations

import json
import os
import re
import socket
import time
from pathlib import Path
from typing import Callable

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")
gi.require_version("Gdk", "4.0")
gi.require_version("Gio", "2.0")
gi.require_version("GLib", "2.0")
from gi.repository import Adw, Gdk, Gio, GLib, Gtk

from .runner import AGS_STATE_DIR, Debouncer
from .theme_packs import ThemePack, get_theme_pack, is_valid_pack_id, render_pack_css

MATERIAL_SCSS_PATH = AGS_STATE_DIR / "scss" / "_material.scss"
LIQUIDGLASS_JSON_PATH = AGS_STATE_DIR / "user" / "liquidglass.json"
COLORMODE_TXT_PATH = AGS_STATE_DIR / "user" / "colormode.txt"
VISUAL_STYLE_JSON_PATH = AGS_STATE_DIR / "user" / "visual_style.json"

FALLBACK_TOKENS: dict[str, str] = {
    "darkmode": "true",
    "transparent": "false",
    "background": "#0E0E0F",
    "onBackground": "#E7E5E8",
    "surface": "#0E0E0F",
    "surfaceDim": "#0E0E0F",
    "surfaceBright": "#2B2C2F",
    "surfaceContainerLowest": "#000000",
    "surfaceContainerLow": "#131314",
    "surfaceContainer": "#19191B",
    "surfaceContainerHigh": "#1F1F21",
    "surfaceContainerHighest": "#252628",
    "onSurface": "#E7E5E8",
    "surfaceVariant": "#252628",
    "onSurfaceVariant": "#ACAAAD",
    "outline": "#767578",
    "outlineVariant": "#48484A",
    "inverseSurface": "#FCF8F9",
    "inverseOnSurface": "#565556",
    "primary": "#C2C6D6",
    "onPrimary": "#3B404D",
    "primaryContainer": "#424754",
    "onPrimaryContainer": "#CCD0E0",
    "secondary": "#9D9DA4",
    "onSecondary": "#1E2025",
    "secondaryContainer": "#3A3B41",
    "onSecondaryContainer": "#BFBFC5",
    "tertiary": "#E4DFFF",
    "onTertiary": "#524F6A",
    "tertiaryContainer": "#D6D0F1",
    "onTertiaryContainer": "#3D3A52",
    "error": "#FFB4AB",
    "onError": "#690005",
    "errorContainer": "#93000A",
    "onErrorContainer": "#FFDAD6",
}


def hex_to_rgba(hex_color: str, alpha: float) -> str:
    """Convert #RRGGBB to CSS rgba(r, g, b, alpha)."""
    clean = (hex_color or "").strip().lstrip("#")
    if len(clean) == 3:
        clean = "".join(c * 2 for c in clean)
    if len(clean) != 6:
        return f"rgba(25, 25, 27, {alpha:.3f})"
    try:
        r = int(clean[0:2], 16)
        g = int(clean[2:4], 16)
        b = int(clean[4:6], 16)
        return f"rgba({r}, {g}, {b}, {max(0.0, min(1.0, alpha)):.3f})"
    except ValueError:
        return f"rgba(25, 25, 27, {alpha:.3f})"


def inverse_capsule(fg_hex: str, dark_alpha: float = 0.42, light_alpha: float = 0.56) -> str:
    """Return a subtle dark capsule behind light text, or white capsule behind dark text."""
    clean = (fg_hex or "").strip().lstrip("#")
    if len(clean) == 3:
        clean = "".join(c * 2 for c in clean)
    if len(clean) != 6:
        return f"rgba(10, 12, 16, {dark_alpha:.3f})"
    try:
        r = int(clean[0:2], 16) / 255.0
        g = int(clean[2:4], 16) / 255.0
        b = int(clean[4:6], 16) / 255.0
        lum = 0.2126 * r + 0.7152 * g + 0.0722 * b
        if lum > 0.45:
            return f"rgba(10, 12, 16, {max(0.0, min(1.0, dark_alpha)):.3f})"
        return f"rgba(255, 255, 255, {max(0.0, min(1.0, light_alpha)):.3f})"
    except ValueError:
        return f"rgba(10, 12, 16, {dark_alpha:.3f})"


def parse_material_scss(path: Path = MATERIAL_SCSS_PATH) -> dict[str, str]:
    """Parse `$token: value;` entries from AGS Material You SCSS file."""
    tokens = dict(FALLBACK_TOKENS)
    if not path.exists():
        return tokens
    try:
        text = path.read_text(encoding="utf-8", errors="ignore")
    except Exception:
        return tokens

    pattern = re.compile(r"^\$([A-Za-z0-9_]+)\s*:\s*([^;]+)\s*;", re.MULTILINE)
    for match in pattern.finditer(text):
        key = match.group(1).strip()
        val = match.group(2).strip()
        if val:
            tokens[key] = val
    return tokens


def parse_liquidglass_state(path: Path = LIQUIDGLASS_JSON_PATH) -> dict:
    """Parse Liquid Glass JSON state from AGS."""
    default = {
        "enabled": False,
        "preset": "frosted",
        "material": 0,
        "frost": 78,
        "contrast": 105,
        "tint_enabled": True,
        "tint_from_wallpaper": True,
        "tint_alpha": 5,
        "tint_color": "#171F33",
        "rim": 75,
        "windows": False,
        "layers": True,
    }
    if not path.exists():
        return default
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        if isinstance(data, dict):
            default.update(data)
    except Exception:
        pass
    return default


def parse_visual_style_state(path: Path = VISUAL_STYLE_JSON_PATH) -> dict:
    """Parse visual style JSON state ('default' | 'sekaipop' | installed community pack id)."""
    default = {"style": "default", "unit": "auto"}
    if not path.exists():
        return default
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        if isinstance(data, dict):
            st = str(data.get("style") or "default").strip().lower()
            unit = str(data.get("unit") or "auto").strip().lower()
            if st in ("default", "sekaipop"):
                default["style"] = st
            elif is_valid_pack_id(st) and get_theme_pack(st) is not None:
                default["style"] = st
            else:
                default["style"] = "default"
            default["unit"] = unit or "auto"
    except Exception:
        pass
    return default


class ThemeManager:
    """Loads, generates, and live-reloads Android Material You + Liquid Glass + SekaiPop + Theme Pack GTK4 CSS."""

    def __init__(self) -> None:
        self.tokens: dict[str, str] = dict(FALLBACK_TOKENS)
        self.glass: dict = {}
        self.visual_state: dict = {"style": "default", "unit": "auto"}
        self.active_pack: ThemePack | None = None
        self.css_errors: list[str] = []
        self._provider: Gtk.CssProvider | None = None
        self._pack_provider: Gtk.CssProvider | None = None
        self._applied_mode_classes: set[str] = set()
        self._monitors: list[Gio.FileMonitor] = []
        self._windows: list[Gtk.Window] = []
        self._callbacks: list[Callable[[ThemeManager], None]] = []
        self._debouncer = Debouncer(150)
        self._hub_sock: socket.socket | None = None
        self._hub_watch_id: int | None = None
        self._hub_buf: str = ""
        self._hub_last_gen: int = -1
        self._hub_last_push_ts: float = 0.0
        self._hub_reconnect_id: int | None = None

    @property
    def is_dark(self) -> bool:
        return str(self.tokens.get("darkmode", "true")).lower() == "true"

    @property
    def is_sekaipop(self) -> bool:
        return str(self.visual_state.get("style", "default")).lower() == "sekaipop"

    @property
    def is_transparent_or_glass(self) -> bool:
        if self.active_pack is not None and self.active_pack.disable_glass:
            return False
        transparent = str(self.tokens.get("transparent", "false")).lower() == "true"
        return transparent or bool(self.glass.get("enabled", False))

    def reload_state(self, reload_scss: bool = True) -> None:
        """Read current Material You SCSS, Liquid Glass JSON, Visual Style JSON, and active ThemePack."""
        if reload_scss:
            self.tokens = parse_material_scss()
        self.glass = parse_liquidglass_state()
        self.visual_state = parse_visual_style_state()
        st = str(self.visual_state.get("style", "default")).lower()
        self.active_pack = None if st in ("default", "sekaipop") else get_theme_pack(st)

    def build_css(self) -> str:
        """Generate valid GTK4 CSS reflecting Android Settings + Material You + Liquid Glass."""
        t = self.tokens
        dark = self.is_dark
        glass_on = bool(self.glass.get("enabled", False))
        transparent = str(t.get("transparent", "false")).lower() == "true"
        use_translucent = glass_on or transparent

        bg = t.get("background", "#0E0E0F")
        surface = t.get("surface", bg)
        surface_low = t.get("surfaceContainerLow", "#131314")
        surface_card = t.get("surfaceContainer", "#19191B")
        surface_high = t.get("surfaceContainerHigh", "#1F1F21")
        surface_highest = t.get("surfaceContainerHighest", "#252628")
        on_surface = t.get("onSurface", "#E7E5E8")
        on_surface_var = t.get("onSurfaceVariant", "#ACAAAD")
        primary = t.get("primary", "#C2C6D6")
        on_primary = t.get("onPrimary", "#3B404D")
        primary_container = t.get("primaryContainer", "#424754")
        on_primary_container = t.get("onPrimaryContainer", "#CCD0E0")
        secondary = t.get("secondary", "#9D9DA4")
        secondary_container = t.get("secondaryContainer", "#3A3B41")
        on_secondary_container = t.get("onSecondaryContainer", "#BFBFC5")
        tertiary = t.get("tertiary", "#E4DFFF")
        tertiary_container = t.get("tertiaryContainer", "#D6D0F1")
        on_tertiary_container = t.get("onTertiaryContainer", "#3D3A52")
        outline_var = t.get("outlineVariant", "#48484A")
        error = t.get("error", "#FFB4AB")

        # Translucent / Liquid Glass adjustments matching AGS _liquidglass.scss
        win_bg = hex_to_rgba(bg, 0.84 if glass_on else (0.90 if transparent else 1.0))
        sidebar_bg = hex_to_rgba(surface_low, 0.72 if glass_on else (0.86 if transparent else 1.0))
        card_bg = hex_to_rgba(surface_card, 0.62 if glass_on else (0.82 if transparent else 1.0))
        card_hover_bg = hex_to_rgba(surface_high, 0.78 if use_translucent else 1.0)
        search_bg = hex_to_rgba(surface_high, 0.75 if use_translucent else 1.0)
        rim_border = "rgba(255, 255, 255, 0.18)" if (dark and use_translucent) else (
            "rgba(0, 0, 0, 0.10)" if not dark else hex_to_rgba(outline_var, 0.35)
        )
        rim_highlight = (
            ("inset 0 1px 0 rgba(255, 255, 255, 0.28)" if dark else "inset 0 1px 0 rgba(255, 255, 255, 0.78)")
            if glass_on else "none"
        )
        lg_text_shadow = (
            ("0 1px 3px rgba(0, 0, 0, 0.72), 0 0 8px rgba(0, 0, 0, 0.30)" if dark else "0 1px 3px rgba(255, 255, 255, 0.86), 0 0 8px rgba(255, 255, 255, 0.42)")
            if glass_on else "none"
        )

        # Crystal-clear AGS _liquidglass.scss surfaces (no opaque wash over refraction);
        # text contrast comes from subtle inverted text-shadow + optional Base Tint shader.
        if glass_on:
            cc_surface_bg = "rgba(255, 255, 255, 0.055)" if dark else "rgba(255, 255, 255, 0.08)"
            cc_surface_border = "rgba(255, 255, 255, 0.24)" if dark else "rgba(15, 23, 42, 0.14)"
            cc_surface_rim = "inset 0 1px 0 rgba(255, 255, 255, 0.32)" if dark else "inset 0 1px 0 rgba(255, 255, 255, 0.78)"
            cc_toggles_border = "rgba(255, 255, 255, 0.22)" if dark else "rgba(15, 23, 42, 0.12)"
            cc_group_bg = "rgba(255, 255, 255, 0.055)" if dark else "rgba(255, 255, 255, 0.08)"
            cc_group_border = "rgba(255, 255, 255, 0.16)" if dark else "rgba(15, 23, 42, 0.10)"
        else:
            cc_surface_bg = hex_to_rgba(bg, 0.86 if transparent else 0.98)
            cc_surface_border = rim_border
            cc_surface_rim = "none"
            cc_toggles_border = rim_border
            cc_group_bg = hex_to_rgba(surface_low, 0.84 if transparent else 1.0)
            cc_group_border = rim_border
        cc_toggles_bg = inverse_capsule(on_surface, 0.36, 0.52) if glass_on else hex_to_rgba(surface_card, 0.88 if transparent else 1.0)

        cc_slider_bg = inverse_capsule(on_surface, 0.34, 0.50) if glass_on else cc_group_bg
        cc_notif_bg = inverse_capsule(on_surface, 0.42, 0.58) if glass_on else card_bg
        cc_header_btn_bg = inverse_capsule(on_surface, 0.28, 0.44) if glass_on else "transparent"

        # SekaiPop Keycap palette tokens (crisp ink outline, cream/light inner ring, hard downward drop shadow)
        sp_ink = "#14141C" if not dark else "#0B0B11"
        sp_ring = "#FFFDF6" if not dark else "rgba(255, 253, 245, 0.26)"
        sp_surface = "#FFFDF7" if not dark else hex_to_rgba(surface_card, 0.96)
        sp_card = "#FFFFFF" if not dark else hex_to_rgba(surface_high, 0.98)
        sp_pill = "#F8F5EC" if not dark else hex_to_rgba(surface_highest, 0.98)
        sp_shadow_lg = f"inset 0 0 0 2px {sp_ring}, 0 6px 0 {sp_ink}"
        sp_shadow_md = f"inset 0 0 0 2px {sp_ring}, 0 4px 0 {sp_ink}"
        sp_shadow_sm = f"inset 0 0 0 1.5px {sp_ring}, 0 3px 0 {sp_ink}"
        sp_shadow_press = f"inset 0 0 0 1.5px {sp_ring}, 0 1px 0 {sp_ink}"

        return f"""
/* Saturno Settings — Dynamic Android Material You + Liquid Glass CSS */
@define-color accent_color {primary};
@define-color accent_bg_color {primary};
@define-color accent_fg_color {on_primary};
@define-color window_bg_color {bg};
@define-color window_fg_color {on_surface};
@define-color view_bg_color {surface};
@define-color view_fg_color {on_surface};
@define-color headerbar_bg_color {bg};
@define-color headerbar_fg_color {on_surface};
@define-color sidebar_bg_color {surface_low};
@define-color sidebar_fg_color {on_surface};
@define-color card_bg_color {surface_card};
@define-color card_fg_color {on_surface};
@define-color popover_bg_color {surface_high};
@define-color popover_fg_color {on_surface};

window.saturno-window,
window.control-center-window,
window.saturno-editor-window,
window.saturno-bar-window,
popover.background {{
    font-family: "Adwaita Sans", "Rubik", "Noto Sans", sans-serif;
}}

window.saturno-window {{
    background-color: {win_bg};
    color: {on_surface};
}}

window.saturno-window.standalone-module-window {{
    border-radius: 24px;
}}

.saturno-sidebar {{
    background-color: {sidebar_bg};
    border-right: 1px solid {rim_border};
}}

.saturno-detail-pane {{
    background-color: transparent;
}}

.android-header-title {{
    font-size: 26px;
    font-weight: 700;
    letter-spacing: -0.3px;
    color: {on_surface};
}}

.android-search-bar {{
    background-color: {search_bg};
    border: 1px solid {rim_border};
    border-radius: 28px;
    min-height: 44px;
    padding-left: 14px;
    padding-right: 14px;
    color: {on_surface};
    box-shadow: {rim_highlight};
}}

.android-search-bar:focus-within {{
    border-color: {primary};
}}

.android-section-label {{
    font-size: 12px;
    font-weight: 700;
    letter-spacing: 0.4px;
    color: {primary};
    margin-top: 10px;
    margin-bottom: 4px;
    margin-left: 12px;
}}

.android-category-row {{
    border-radius: 20px;
    margin-top: 2px;
    margin-bottom: 2px;
    padding-top: 6px;
    padding-bottom: 6px;
    padding-left: 10px;
    padding-right: 10px;
    transition: background-color 150ms ease;
}}

.android-category-row:hover {{
    background-color: {card_hover_bg};
}}

.android-category-row.is-selected {{
    background-color: {primary_container};
    color: {on_primary_container};
}}

.android-category-title {{
    font-size: 15px;
    font-weight: 600;
}}

.android-category-subtitle {{
    font-size: 12px;
    color: {on_surface_var};
}}

.android-badge {{
    min-width: 40px;
    min-height: 40px;
    padding: 0;
    border-radius: 999px;
    color: #FFFFFF;
}}

.android-badge.android-badge-sm {{
    min-width: 32px;
    min-height: 32px;
}}

.android-badge-primary {{
    background-color: {primary_container};
    color: {on_primary_container};
}}

.android-badge-secondary {{
    background-color: {secondary_container};
    color: {on_secondary_container};
}}

.android-badge-tertiary {{
    background-color: {tertiary_container};
    color: {on_tertiary_container};
}}

.android-badge-blue {{
    background-color: #2563EB;
    color: #FFFFFF;
}}

.android-badge-teal {{
    background-color: #0D9488;
    color: #FFFFFF;
}}

.android-badge-amber {{
    background-color: #D97706;
    color: #FFFFFF;
}}

.android-badge-purple {{
    background-color: #7C3AED;
    color: #FFFFFF;
}}

.android-badge-rose {{
    background-color: #E11D48;
    color: #FFFFFF;
}}

.android-badge-neutral {{
    background-color: {surface_highest};
    color: {on_surface};
}}

list.boxed-list {{
    border-radius: 24px;
    background-color: {card_bg};
    border: 1px solid {rim_border};
    box-shadow: {rim_highlight};
}}

list.boxed-list > row {{
    background-color: transparent;
}}

.coming-soon-pill {{
    background-color: {secondary_container};
    color: {on_secondary_container};
    border: 1px solid {hex_to_rgba(outline_var, 0.55)};
    border-radius: 999px;
    padding: 3px 10px;
    font-size: 11px;
    font-weight: 700;
}}

.value-pill {{
    background-color: {surface_highest};
    color: {primary};
    border-radius: 999px;
    padding: 2px 9px;
    font-size: 12px;
    font-weight: 700;
    font-variant-numeric: tabular-nums;
    min-width: 42px;
}}

.status-pill-active {{
    background-color: {primary_container};
    color: {on_primary_container};
    border-radius: 999px;
    padding: 3px 10px;
    font-size: 11px;
    font-weight: 700;
}}

.saturno-hero-card {{
    background-color: {card_bg};
    border: 1px solid {rim_border};
    border-radius: 24px;
    padding: 14px;
    box-shadow: {rim_highlight};
}}

.wallpaper-preview-frame {{
    border-radius: 18px;
    border: 1px solid {rim_border};
    background-color: {surface_highest};
}}

.wallpaper-gallery-card {{
    background-color: {card_bg};
    border: 2px solid transparent;
    border-radius: 14px;
    padding: 5px;
    transition: border-color 140ms ease, background-color 140ms ease;
}}

.wallpaper-gallery-card:hover {{
    border-color: {hex_to_rgba(primary, 0.70)};
    background-color: {card_hover_bg};
}}

.wallpaper-gallery-card.is-active {{
    border-color: {primary};
    background-color: {hex_to_rgba(primary_container, 0.75)};
}}

.wallpaper-gallery-thumb {{
    border-radius: 10px;
}}

.color-swatch {{
    min-width: 34px;
    min-height: 34px;
    border-radius: 12px;
    border: 1px solid {rim_border};
}}

.palette-preset-btn {{
    border-radius: 999px;
    padding: 0;
    min-width: 40px;
    min-height: 40px;
    border: 2px solid transparent;
    background-color: {surface_high};
}}

.palette-preset-btn:hover {{
    border-color: {primary};
}}

.palette-preset-btn.is-active {{
    border-color: {primary};
    background-color: {primary_container};
}}

.palette-dot {{
    min-width: 26px;
    min-height: 26px;
    border-radius: 999px;
    border: 1px solid rgba(255, 255, 255, 0.25);
}}

.error-accent {{
    color: {error};
}}

.mode-liquid-glass headerbar {{
    background-color: transparent;
}}

window.mode-liquid-glass:not(.mode-sekaipop) .cc-surface label,
window.mode-liquid-glass:not(.mode-sekaipop) .startmenu-surface label,
window.mode-liquid-glass:not(.mode-sekaipop) .carrier-surface label,
window.mode-liquid-glass:not(.mode-sekaipop) .saturno-editor-surface label {{
    text-shadow: {lg_text_shadow};
}}

window.mode-liquid-glass:not(.mode-sekaipop) .cc-surface .dim-label,
window.mode-liquid-glass:not(.mode-sekaipop) .cc-surface .caption {{
    font-weight: 500;
}}

/* Control Center Layer-Shell Shade (matches AGS SideRight + Liquid Glass 2.0) */
window.control-center-window,
window.control-center-window.csd,
window.control-center-window.csd:backdrop,
window.control-center-window.solid-csd,
window.control-center-window.solid-csd:backdrop,
window.control-center-window.background {{
    background-color: transparent;
    background-image: none;
    border: none;
    border-radius: 0;
    box-shadow: none;
    outline: none;
    outline-width: 0;
    outline-color: transparent;
    padding: 0;
    margin: 0;
    transition: none;
}}

window.cc-backdrop-window {{
    background-color: rgba(0, 0, 0, 0.004);
    border: none;
    box-shadow: none;
}}

.cc-surface {{
    background-color: {cc_surface_bg};
    border: 1px solid {cc_surface_border};
    border-radius: 26px;
    padding: 12px;
    min-width: 410px;
    box-shadow: {cc_surface_rim};
}}

.cc-clock-lbl {{
    font-size: 18px;
    font-weight: 800;
    letter-spacing: -0.3px;
    color: {on_surface};
}}

.cc-text-capsule,
.cc-text-capsule-dim,
.cc-text-capsule-multiline {{
    background-color: transparent;
    padding: 0;
}}

.cc-toggles-pill {{
    background-color: {cc_toggles_bg};
    border: 1px solid {cc_toggles_border};
    border-radius: 999px;
    padding: 5px 6px;
    box-shadow: {rim_highlight};
}}

.cc-toggle-icon {{
    min-width: 36px;
    min-height: 36px;
    border-radius: 999px;
    padding: 0;
    background-color: transparent;
    color: {on_surface};
    transition: background-color 140ms ease;
}}

.cc-toggle-icon:hover,
.cc-toggle-icon:focus {{
    background-color: {card_hover_bg};
}}

.cc-toggle-icon.is-active {{
    background-color: {primary};
    color: {on_primary};
}}

.cc-toggle-icon.is-recording {{
    background-color: #E11D48;
    color: #FFFFFF;
}}

.cc-toggle-icon.is-recording:hover,
.cc-toggle-icon.is-recording:focus {{
    background-color: #BE123C;
}}

.cc-rec-banner {{
    background-color: rgba(225, 29, 72, 0.16);
    border: 1px solid rgba(225, 29, 72, 0.45);
    border-radius: 18px;
    padding: 8px 12px;
}}

.cc-rec-dot {{
    min-width: 32px;
    min-height: 32px;
    border-radius: 999px;
    background-color: #E11D48;
    color: #FFFFFF;
}}

.cc-rec-option-btn {{
    border-radius: 14px;
    padding: 8px 10px;
    background-color: {surface_high};
    border: 1px solid {rim_border};
    color: {on_surface};
    transition: background-color 140ms ease;
}}

.cc-rec-option-btn:hover {{
    background-color: {card_hover_bg};
}}

.cc-rec-option-btn.is-selected {{
    background-color: {primary_container};
    color: {on_primary_container};
    border-color: {primary};
    font-weight: 600;
}}

.cc-header-btn {{
    min-width: 36px;
    min-height: 36px;
    border-radius: 999px;
    padding: 0;
    background-color: {cc_header_btn_bg};
    color: {on_surface};
}}

.cc-header-btn:hover {{
    background-color: {card_hover_bg};
}}

.cc-slider-strip {{
    background-color: {cc_slider_bg};
    border: 1px solid {cc_group_border};
    border-radius: 20px;
    padding: 8px 14px;
}}

.cc-group {{
    background-color: {cc_group_bg};
    border: 1px solid {cc_group_border};
    border-radius: 22px;
    padding: 8px;
}}

.cc-tab-bar {{
    padding: 2px 4px 6px 4px;
}}

.cc-tab-btn {{
    border-radius: 999px;
    padding: 6px 8px;
    min-height: 34px;
    background-color: transparent;
    color: {on_surface_var};
    transition: background-color 180ms ease, color 180ms ease;
}}

.cc-tab-btn:hover {{
    background-color: {card_hover_bg};
    color: {on_surface};
}}

.cc-tab-btn.is-active {{
    background-color: {secondary_container};
    color: {on_secondary_container};
}}

.cc-notif-card {{
    background-color: {cc_notif_bg};
    border: 1px solid {rim_border};
    border-radius: 18px;
    padding: 10px 12px;
}}

.cc-notif-thumb {{
    border-radius: 10px;
}}

.cc-notif-action-btn {{
    min-height: 26px;
    padding: 2px 10px;
    font-size: 12px;
    border-radius: 999px;
}}

window.control-center-window list.boxed-list {{
    box-shadow: none;
}}

window.control-center-window scrolledwindow > overshoot.top,
window.control-center-window scrolledwindow > overshoot.bottom,
window.control-center-window scrolledwindow > undershoot.top,
window.control-center-window scrolledwindow > undershoot.bottom {{
    background: none;
    box-shadow: none;
}}

.inline-modal-scrim {{
    background-color: rgba(0, 0, 0, 0.52);
}}

window.control-center-window .inline-modal-scrim {{
    border-radius: 26px;
}}

.inline-modal-card {{
    background-color: {hex_to_rgba(surface_low, 0.96) if use_translucent else surface_low};
    border: 1px solid {rim_border};
    border-radius: 22px;
    box-shadow: 0 12px 32px rgba(0, 0, 0, 0.45);
}}

.inline-modal-header {{
    padding: 10px 12px;
    border-bottom: 1px solid {rim_border};
}}

.inline-modal-body {{
    padding: 12px;
}}

.inline-modal-footer {{
    padding: 10px 12px;
    border-top: 1px solid {rim_border};
}}

/* Saturno Floating Adaptive Bar/Dock Editor (namespace='saturno') */
window.saturno-editor-window,
window.saturno-editor-window.csd,
window.saturno-editor-window.csd:backdrop,
window.saturno-editor-window.solid-csd,
window.saturno-editor-window.solid-csd:backdrop,
window.saturno-editor-window.background {{
    background-color: transparent;
    background-image: none;
    border: none;
    border-radius: 0;
    box-shadow: none;
    outline: none;
    outline-width: 0;
    outline-color: transparent;
    padding: 0;
    margin: 0;
    transition: none;
}}

.saturno-editor-surface {{
    background-color: {cc_surface_bg};
    border: 1px solid {cc_surface_border};
    border-radius: 22px;
    margin: 0;
    padding: 6px 10px;
    outline: none;
    box-shadow: {cc_surface_rim};
}}

.saturno-editor-surface.saturno-editor-vertical {{
    padding: 10px 6px;
}}

.saturno-editor-pill-group,
.saturno-editor-stepper {{
    background-color: {cc_toggles_bg};
    border: 1px solid {cc_toggles_border};
    border-radius: 999px;
    padding: 2px;
}}

.saturno-editor-btn {{
    min-width: 30px;
    min-height: 30px;
    border-radius: 999px;
    padding: 2px 6px;
    background-color: transparent;
    color: {on_surface};
    transition: background-color 140ms ease;
}}

.saturno-editor-btn:hover,
.saturno-editor-btn:focus {{
    background-color: {card_hover_bg};
}}

.saturno-editor-btn.is-active {{
    background-color: {primary};
    color: {on_primary};
}}

.saturno-editor-done,
.saturno-editor-done:focus {{
    background-color: {primary};
    color: {on_primary};
    font-weight: 700;
    padding: 2px 10px;
}}

.saturno-editor-done:hover {{
    background-color: {primary_container};
    color: {on_primary_container};
}}

.saturno-editor-val {{
    font-size: 11px;
    font-weight: 700;
    color: {primary};
    padding: 0 4px;
}}

.saturno-editor-surface.saturno-editor-item-mode {{
    border-color: rgba(59, 130, 246, 0.72);
    box-shadow: 0 0 12px rgba(59, 130, 246, 0.25);
}}

.saturno-editor-item-chip {{
    background-color: rgba(59, 130, 246, 0.22);
    border: 1px solid rgba(59, 130, 246, 0.65);
    border-radius: 999px;
    color: #93C5FD;
    font-size: 11px;
    font-weight: 700;
    padding: 4px 10px;
}}

.saturno-editor-surface.saturno-editor-vertical .saturno-editor-item-chip {{
    padding: 4px 4px;
    font-size: 10px;
}}

.saturno-editor-surface.saturno-editor-item-mode .saturno-editor-btn.is-active {{
    background-color: #3B82F6;
    color: #FFFFFF;
}}

.saturno-editor-sep {{
    background-color: {rim_border};
    min-width: 1px;
    min-height: 1px;
    margin: 2px;
}}

/* Horizontal Carrier & Clipboard DropdownMenu (namespace='carrier') */
window.carrier-dropdown-window,
window.carrier-dropdown-window.csd,
window.carrier-dropdown-window.solid-csd,
window.carrier-dropdown-window:backdrop {{
    background: transparent;
    background-color: transparent;
    box-shadow: none;
    outline: none;
    border: none;
}}

.carrier-surface {{
    padding: 14px 16px;
    border-radius: 22px;
}}

.carrier-header {{
    padding-bottom: 6px;
    border-bottom: 1px solid {rim_border};
}}

.carrier-hero-icon {{
    min-width: 34px;
    min-height: 34px;
    border-radius: 10px;
    background-color: alpha({primary}, 0.22);
    color: {primary};
    border: 1px solid alpha({primary}, 0.42);
}}

.carrier-title {{
    font-size: 14px;
    font-weight: 700;
}}

.carrier-sub {{
    font-size: 11px;
    opacity: 0.65;
}}

.carrier-pill-btn {{
    padding: 4px 10px;
    min-height: 28px;
    border-radius: 99px;
    font-size: 11px;
    font-weight: 600;
    background-color: alpha({on_surface}, 0.08);
    border: 1px solid {rim_border};
    transition: background-color 140ms ease, border-color 140ms ease;
}}

.carrier-pill-btn:hover {{
    background-color: alpha({primary}, 0.24);
    border-color: alpha({primary}, 0.5);
}}

.carrier-pill-btn.is-accent {{
    background-color: alpha({primary}, 0.22);
    border-color: alpha({primary}, 0.48);
    color: {on_surface};
}}

.carrier-cards-row {{
    padding: 2px 2px 6px 2px;
}}

.carrier-card {{
    padding: 10px;
    border-radius: 16px;
    background-color: alpha({on_surface}, 0.06);
    border: 1px solid {rim_border};
    transition: background-color 140ms ease, border-color 140ms ease;
}}

.carrier-card:hover {{
    background-color: alpha({primary}, 0.14);
    border-color: alpha({primary}, 0.45);
}}

.carrier-card-preview {{
    border-radius: 11px;
    background-color: rgba(0, 0, 0, 0.26);
    padding: 4px;
}}

.carrier-card-title {{
    font-size: 12px;
    font-weight: 600;
}}

.carrier-card-sub {{
    font-size: 10px;
    opacity: 0.65;
}}

.carrier-mini-btn {{
    min-width: 28px;
    min-height: 28px;
    padding: 0;
    border-radius: 9px;
    background-color: alpha({on_surface}, 0.08);
    border: none;
    transition: background-color 140ms ease;
}}

.carrier-mini-btn:hover {{
    background-color: alpha({on_surface}, 0.18);
}}

.carrier-mini-btn.is-accent:hover {{
    background-color: alpha({primary}, 0.3);
}}

.carrier-mini-btn.is-danger:hover {{
    background-color: rgba(239, 68, 68, 0.3);
}}

.carrier-empty-box {{
    padding: 24px 32px;
    border-radius: 16px;
    border: 1.5px dashed {rim_border};
    background-color: alpha({on_surface}, 0.03);
}}

/* Windows 11-style Start Menu DropdownMenu (namespace='saturno_startmenu') */
window.startmenu-dropdown-window,
window.startmenu-dropdown-window.csd,
window.startmenu-dropdown-window.solid-csd,
window.startmenu-dropdown-window:backdrop {{
    background: transparent;
    background-color: transparent;
    box-shadow: none;
    outline: none;
    border: none;
}}

.startmenu-surface {{
    padding: 18px 20px 12px 20px;
    border-radius: 26px;
}}

.startmenu-search-box {{
    background-color: {cc_slider_bg};
    border: 1px solid {cc_group_border};
    border-radius: 999px;
    padding: 4px 14px;
    min-height: 40px;
    transition: border-color 160ms ease, background-color 160ms ease;
}}

.startmenu-search-box:focus-within {{
    border-color: {primary};
}}

entry.startmenu-search-entry {{
    background: transparent;
    background-color: transparent;
    border: none;
    box-shadow: none;
    outline: none;
    color: {on_surface};
    font-size: 13.5px;
    min-height: 30px;
}}

.startmenu-section-title {{
    font-size: 13px;
    font-weight: 700;
    color: {on_surface};
    margin-left: 4px;
}}

.startmenu-pill-btn {{
    padding: 3px 11px;
    min-height: 26px;
    border-radius: 999px;
    font-size: 11.5px;
    font-weight: 600;
    background-color: {cc_slider_bg};
    border: 1px solid {cc_group_border};
    color: {on_surface};
    transition: background-color 140ms ease, border-color 140ms ease;
}}

.startmenu-pill-btn:hover {{
    background-color: {card_hover_bg};
    border-color: alpha({primary}, 0.55);
}}

.startmenu-app-tile {{
    border-radius: 16px;
    padding: 10px 6px 8px 6px;
    min-height: 84px;
    background-color: {cc_header_btn_bg};
    border: 1px solid transparent;
    color: {on_surface};
    transition: background-color 140ms ease, border-color 140ms ease;
}}

.startmenu-app-tile:hover,
.startmenu-app-tile:focus {{
    background-color: {card_hover_bg};
    border-color: alpha({primary}, 0.45);
}}

.startmenu-app-label {{
    font-size: 11px;
    font-weight: 500;
    color: {on_surface};
}}

.startmenu-recent-item {{
    border-radius: 14px;
    padding: 7px 10px;
    min-height: 46px;
    background-color: {cc_slider_bg};
    border: 1px solid transparent;
    color: {on_surface};
    transition: background-color 140ms ease, border-color 140ms ease;
}}

.startmenu-recent-item:hover,
.startmenu-recent-item:focus {{
    background-color: {card_hover_bg};
    border-color: alpha({primary}, 0.45);
}}

.startmenu-list-row {{
    border-radius: 13px;
    padding: 6px 10px;
    min-height: 42px;
    background-color: {cc_header_btn_bg};
    border: 1px solid transparent;
    color: {on_surface};
    transition: background-color 140ms ease, border-color 140ms ease;
}}

.startmenu-list-row:hover,
.startmenu-list-row:focus {{
    background-color: {card_hover_bg};
    border-color: alpha({primary}, 0.45);
}}

.startmenu-list-row.is-top-result {{
    background-color: {primary_container};
    border-color: alpha({primary}, 0.55);
    color: {on_primary_container};
}}

.startmenu-row-title {{
    font-size: 12.5px;
    font-weight: 600;
}}

.startmenu-row-sub {{
    font-size: 10.5px;
    opacity: 0.78;
}}

.startmenu-letter-hdr {{
    font-size: 11px;
    font-weight: 800;
    color: {primary};
    margin-top: 8px;
    margin-bottom: 2px;
    margin-left: 8px;
}}

.startmenu-enter-pill {{
    font-size: 10px;
    font-weight: 700;
    padding: 2px 8px;
    border-radius: 999px;
    background-color: alpha({primary}, 0.25);
    color: {on_surface};
}}

.startmenu-pin-btn {{
    min-width: 30px;
    min-height: 30px;
    padding: 0;
    border-radius: 999px;
    background-color: transparent;
    color: {on_surface_var};
    transition: background-color 140ms ease, color 140ms ease;
}}

.startmenu-pin-btn:hover {{
    background-color: {card_hover_bg};
    color: {on_surface};
}}

.startmenu-pin-btn.is-pinned {{
    background-color: alpha({primary}, 0.24);
    color: {primary};
}}

.startmenu-footer {{
    padding-top: 10px;
    border-top: 1px solid {rim_border};
}}

.startmenu-user-btn {{
    border-radius: 999px;
    padding: 4px 12px 4px 5px;
    min-height: 36px;
    background-color: {cc_slider_bg};
    border: 1px solid transparent;
    color: {on_surface};
    transition: background-color 140ms ease, border-color 140ms ease;
}}

.startmenu-user-btn:hover {{
    background-color: {card_hover_bg};
    border-color: alpha({primary}, 0.4);
}}

.startmenu-avatar {{
    min-width: 28px;
    min-height: 28px;
    border-radius: 999px;
    background-color: {primary_container};
    color: {on_primary_container};
}}

.startmenu-user-label {{
    font-size: 12.5px;
    font-weight: 600;
}}

.startmenu-footer-icon-btn {{
    min-width: 36px;
    min-height: 36px;
    padding: 0;
    border-radius: 999px;
    background-color: {cc_slider_bg};
    border: 1px solid transparent;
    color: {on_surface};
    transition: background-color 140ms ease, border-color 140ms ease;
}}

.startmenu-footer-icon-btn:hover {{
    background-color: {card_hover_bg};
    border-color: alpha({primary}, 0.45);
}}

.startmenu-power-item {{
    border-radius: 10px;
    padding: 6px 12px;
    min-width: 155px;
    background-color: transparent;
    color: {on_surface};
}}

.startmenu-power-item:hover {{
    background-color: {card_hover_bg};
}}

/* Windows 10 Classic Start Menu variant */
.startmenu-surface.is-win10 {{
    padding: 14px 16px;
    border-radius: 20px;
}}

.startmenu-w10-rail {{
    padding-right: 8px;
    border-right: 1px solid {rim_border};
}}

.startmenu-w10-rail-btn {{
    min-width: 36px;
    min-height: 36px;
    padding: 0;
    border-radius: 10px;
    background-color: {cc_header_btn_bg};
    color: {on_surface};
    transition: background-color 140ms ease, color 140ms ease;
}}

.startmenu-w10-rail-btn:hover {{
    background-color: {card_hover_bg};
    color: {primary};
}}

.startmenu-w10-list-col {{
    padding-right: 8px;
    border-right: 1px solid {rim_border};
}}

.startmenu-list-row.is-compact {{
    min-height: 34px;
    padding: 4px 8px;
    border-radius: 10px;
}}

.startmenu-w10-tile {{
    border-radius: 12px;
    padding: 8px 9px;
    min-height: 86px;
    background-color: {cc_slider_bg};
    border: 1px solid {cc_group_border};
    color: {on_surface};
    transition: background-color 140ms ease, border-color 140ms ease;
}}

.startmenu-w10-tile:hover,
.startmenu-w10-tile:focus {{
    background-color: {primary_container};
    border-color: alpha({primary}, 0.65);
    color: {on_primary_container};
}}

.startmenu-w10-tile-label {{
    font-size: 11px;
    font-weight: 600;
}}

/* Ubuntu / GNOME Overview ('Sótano') Fullscreen Start Menu variant */
.startmenu-surface.is-ubuntu {{
    padding: 36px 48px 34px 48px;
    border-radius: 0px;
    border: none;
    box-shadow: none;
    background-color: {inverse_capsule(on_surface, 0.56, 0.72) if glass_on else hex_to_rgba(bg, 0.90)};
}}

.startmenu-ubuntu-nav-btn {{
    min-width: 44px;
    min-height: 44px;
    padding: 0;
    border-radius: 999px;
    background-color: {cc_slider_bg};
    border: 1px solid {cc_group_border};
    color: {on_surface};
    transition: background-color 140ms ease, border-color 140ms ease;
}}

.startmenu-ubuntu-nav-btn:hover {{
    background-color: {card_hover_bg};
    border-color: alpha({primary}, 0.65);
}}

.startmenu-ubuntu-dots {{
    margin-top: 4px;
    margin-bottom: 6px;
}}

.startmenu-ubuntu-page-grid {{
    padding: 8px;
}}

.startmenu-ubuntu-ws-row {{
    padding: 14px 20px 10px 20px;
}}

.startmenu-ubuntu-ws-card {{
    background-color: {hex_to_rgba(surface_card, 0.85)};
    border: 2px solid {cc_group_border};
    border-radius: 16px;
    padding: 0px;
    box-shadow: 0 6px 18px rgba(0, 0, 0, 0.34);
    transition: border-color 150ms ease, box-shadow 150ms ease;
}}

.startmenu-ubuntu-ws-card.is-active {{
    border-color: {primary};
    box-shadow: 0 0 0 2px alpha({primary}, 0.35), 0 8px 20px rgba(0, 0, 0, 0.44);
}}

.startmenu-ubuntu-ws-inner {{
    border-radius: 14px;
}}

.startmenu-ubuntu-ws-bg-btn {{
    padding: 0;
    margin: 0;
    border: none;
    border-radius: 14px;
    background-color: transparent;
}}

.startmenu-ubuntu-mini-win {{
    padding: 0;
    border-radius: 7px;
    background-color: {hex_to_rgba(surface_high, 0.92)};
    border: 1px solid rgba(255, 255, 255, 0.22);
    box-shadow: 0 2px 8px rgba(0, 0, 0, 0.38);
    transition: border-color 120ms ease, background-color 120ms ease;
}}

.startmenu-ubuntu-mini-win.is-floating {{
    box-shadow: 0 4px 12px rgba(0, 0, 0, 0.52);
}}

.startmenu-ubuntu-mini-win:hover {{
    border-color: {primary};
    background-color: {hex_to_rgba(primary_container, 0.94)};
}}

.startmenu-ubuntu-mini-titlebar {{
    min-height: 5px;
    border-radius: 6px 6px 0 0;
    background-color: rgba(255, 255, 255, 0.14);
}}

.startmenu-ubuntu-mini-label {{
    font-size: 9.5px;
    font-weight: 600;
    color: {on_surface};
    opacity: 0.9;
}}

.startmenu-ubuntu-ws-badge {{
    min-height: 20px;
    padding: 1px 8px;
    border-radius: 999px;
    font-size: 10.5px;
    font-weight: 700;
    background-color: rgba(10, 12, 16, 0.72);
    color: #FFFFFF;
    border: 1px solid rgba(255, 255, 255, 0.22);
}}

.startmenu-ubuntu-ws-badge.is-active {{
    background-color: {primary};
    color: {on_primary};
    border-color: transparent;
}}

.startmenu-ubuntu-ws-apps {{
    min-height: 28px;
}}

.startmenu-ubuntu-ws-apps-empty {{
    font-size: 11px;
    color: {on_surface_var};
    opacity: 0.75;
}}

.startmenu-ubuntu-running-pill {{
    min-height: 26px;
    padding: 2px 8px;
    border-radius: 999px;
    background-color: {cc_slider_bg};
    border: 1px solid {cc_group_border};
    color: {on_surface};
    font-size: 11px;
    font-weight: 600;
    transition: background-color 130ms ease, border-color 130ms ease;
}}

.startmenu-ubuntu-running-pill:hover {{
    background-color: {primary_container};
    border-color: alpha({primary}, 0.65);
    color: {on_primary_container};
}}

.startmenu-ubuntu-ws-new {{
    border-radius: 18px;
    border: 1.5px dashed {cc_group_border};
    background-color: alpha({on_surface}, 0.04);
    color: {on_surface_var};
    font-size: 11.5px;
    font-weight: 600;
    transition: background-color 140ms ease, border-color 140ms ease;
}}

.startmenu-ubuntu-ws-new:hover {{
    background-color: {card_hover_bg};
    border-color: alpha({primary}, 0.55);
    color: {on_surface};
}}

.startmenu-ubuntu-app-tile {{
    border-radius: 24px;
    padding: 18px 10px 14px 10px;
    min-height: 150px;
    background-color: {cc_header_btn_bg};
    border: 1px solid transparent;
    color: {on_surface};
    transition: background-color 140ms ease, border-color 140ms ease;
}}

.startmenu-ubuntu-app-tile:hover,
.startmenu-ubuntu-app-tile:focus {{
    background-color: {card_hover_bg};
    border-color: alpha({primary}, 0.50);
}}

.startmenu-ubuntu-app-label {{
    font-size: 13px;
    font-weight: 600;
    color: {on_surface};
}}

.startmenu-ubuntu-notif-panel {{
    background-color: {cc_slider_bg};
    border: 1px solid {cc_group_border};
    border-radius: 24px;
    padding: 16px 16px 14px 16px;
}}

/* Visual Shortcuts Editor (Keycaps, Capture Box & Presets) */
.keycap-badge {{
    padding: 3px 9px;
    min-height: 22px;
    border-radius: 7px;
    background-color: {surface_high};
    color: {on_surface};
    border: 1px solid {rim_border};
    box-shadow: inset 0 -2px 0 rgba(0, 0, 0, 0.22);
    font-family: "JetBrains Mono", "Adwaita Mono", monospace;
    font-size: 11.5px;
    font-weight: 700;
}}

.keycap-badge.is-mod {{
    background-color: {primary_container};
    color: {on_primary_container};
    border-color: alpha({primary}, 0.45);
}}

.keycap-badge.is-disabled {{
    opacity: 0.45;
}}

.keycap-plus {{
    color: {on_surface_var};
    font-size: 11px;
    font-weight: 600;
    margin-left: 1px;
    margin-right: 1px;
}}

.shortcut-capture-box {{
    padding: 18px 16px;
    border-radius: 16px;
    background-color: {surface_high};
    border: 2px dashed alpha({primary}, 0.65);
    transition: border-color 140ms ease, background-color 140ms ease;
}}

.shortcut-capture-box.is-recording {{
    background-color: alpha({primary_container}, 0.55);
    border-style: solid;
    border-color: {primary};
}}

.shortcut-conflict-banner {{
    padding: 8px 12px;
    border-radius: 10px;
    background-color: alpha({error}, 0.16);
    border: 1px solid alpha({error}, 0.45);
    color: {error};
    font-size: 12px;
    font-weight: 600;
}}

.preset-active-pill {{
    padding: 3px 10px;
    border-radius: 999px;
    background-color: {primary_container};
    color: {on_primary_container};
    font-size: 11px;
    font-weight: 700;
}}

/* ========================================================================== */
/* SekaiPop Visual Mode (Keycap Outline + Cream Inner Ring + Hard Drop Shadow) */
/* ========================================================================== */
window.mode-sekaipop.saturno-window {{
    background-color: {sp_surface};
}}

window.mode-sekaipop .saturno-sidebar {{
    background-color: {sp_pill};
    border-right: 2.5px solid {sp_ink};
}}

window.mode-sekaipop .cc-surface,
window.mode-sekaipop .startmenu-surface,
window.mode-sekaipop .carrier-surface,
window.mode-sekaipop .saturno-editor-surface {{
    background-color: {sp_surface};
    border: 2.5px solid {sp_ink};
    border-radius: 24px;
    box-shadow: {sp_shadow_lg};
}}

window.mode-sekaipop .startmenu-surface.is-ubuntu {{
    background-color: {hex_to_rgba(bg, 0.86)};
    border: none;
    border-radius: 0px;
    box-shadow: none;
}}

window.mode-sekaipop .cc-toggles-pill,
window.mode-sekaipop .cc-slider-strip,
window.mode-sekaipop .cc-group,
window.mode-sekaipop .startmenu-search-box,
window.mode-sekaipop .startmenu-ubuntu-notif-panel,
window.mode-sekaipop .android-search-bar,
window.mode-sekaipop .saturno-hero-card,
window.mode-sekaipop list.boxed-list {{
    background-color: {sp_card};
    border: 2px solid {sp_ink};
    box-shadow: {sp_shadow_md};
}}

window.mode-sekaipop .cc-notif-card,
window.mode-sekaipop .carrier-card,
window.mode-sekaipop .startmenu-app-tile,
window.mode-sekaipop .startmenu-recent-item,
window.mode-sekaipop .startmenu-list-row,
window.mode-sekaipop .startmenu-w10-tile,
window.mode-sekaipop .startmenu-ubuntu-app-tile,
window.mode-sekaipop .startmenu-ubuntu-ws-card,
window.mode-sekaipop .startmenu-user-btn,
window.mode-sekaipop .startmenu-pill-btn,
window.mode-sekaipop .carrier-pill-btn,
window.mode-sekaipop .android-category-row {{
    background-color: {sp_pill};
    border: 2px solid {sp_ink};
    box-shadow: {sp_shadow_sm};
    transition: background-color 110ms ease, box-shadow 80ms ease, transform 80ms ease;
}}

window.mode-sekaipop .startmenu-app-tile:hover,
window.mode-sekaipop .startmenu-recent-item:hover,
window.mode-sekaipop .startmenu-list-row:hover,
window.mode-sekaipop .startmenu-w10-tile:hover,
window.mode-sekaipop .startmenu-ubuntu-app-tile:hover,
window.mode-sekaipop .carrier-card:hover,
window.mode-sekaipop .startmenu-pill-btn:hover,
window.mode-sekaipop .carrier-pill-btn:hover {{
    background-color: {primary_container};
    color: {on_primary_container};
    border-color: {sp_ink};
    box-shadow: {sp_shadow_md};
}}

window.mode-sekaipop .startmenu-app-tile:active,
window.mode-sekaipop .startmenu-recent-item:active,
window.mode-sekaipop .startmenu-list-row:active,
window.mode-sekaipop .startmenu-w10-tile:active,
window.mode-sekaipop .startmenu-ubuntu-app-tile:active,
window.mode-sekaipop .cc-toggle-icon:active,
window.mode-sekaipop .cc-tab-btn:active,
window.mode-sekaipop .cc-header-btn:active,
window.mode-sekaipop .startmenu-pill-btn:active,
window.mode-sekaipop .startmenu-footer-icon-btn:active,
window.mode-sekaipop .startmenu-w10-rail-btn:active,
window.mode-sekaipop button.pill:active {{
    box-shadow: {sp_shadow_press};
}}

window.mode-sekaipop .cc-toggle-icon,
window.mode-sekaipop .cc-header-btn,
window.mode-sekaipop .cc-tab-btn,
window.mode-sekaipop .startmenu-footer-icon-btn,
window.mode-sekaipop .startmenu-w10-rail-btn,
window.mode-sekaipop .startmenu-ubuntu-nav-btn,
window.mode-sekaipop .startmenu-ubuntu-running-pill,
window.mode-sekaipop .carrier-mini-btn,
window.mode-sekaipop button.pill,
window.mode-sekaipop button.circular {{
    background-color: {sp_pill};
    border: 2px solid {sp_ink};
    box-shadow: {sp_shadow_sm};
    font-weight: 700;
}}

window.mode-sekaipop .cc-toggle-icon.is-active,
window.mode-sekaipop .cc-tab-btn.is-active,
window.mode-sekaipop .startmenu-list-row.is-top-result,
window.mode-sekaipop .startmenu-ubuntu-ws-card.is-active,
window.mode-sekaipop button.suggested-action,
window.mode-sekaipop .value-pill,
window.mode-sekaipop .status-pill-active,
window.mode-sekaipop .preset-active-pill {{
    background-color: {primary};
    color: {on_primary};
    border: 2px solid {sp_ink};
    box-shadow: {sp_shadow_sm};
    font-weight: 800;
}}

window.mode-sekaipop .cc-tab-btn.is-active label,
window.mode-sekaipop .cc-toggle-icon.is-active,
window.mode-sekaipop .startmenu-list-row.is-top-result label {{
    color: {on_primary};
}}

window.mode-sekaipop .startmenu-ubuntu-ws-card.is-active {{
    border: 3px solid {primary};
    box-shadow: 0 5px 0 {sp_ink};
}}

window.mode-sekaipop scale trough {{
    min-height: 12px;
    border-radius: 999px;
    background-color: {sp_pill};
    border: 2px solid {sp_ink};
    box-shadow: inset 0 2px 0 rgba(0, 0, 0, 0.14);
}}

window.mode-sekaipop scale highlight {{
    border-radius: 999px;
    background-color: {primary};
}}

window.mode-sekaipop scale slider {{
    min-width: 20px;
    min-height: 20px;
    border-radius: 999px;
    background-color: {sp_card};
    border: 2.5px solid {sp_ink};
    box-shadow: 0 2px 0 {sp_ink};
}}

/* ========================================================================== */
/* Native GTK 4 Multi-Bar & AppDock (SaturnoBarWindow)                        */
/* Unified across Turing Clásico, Liquid Glass 2.0, and SekaiPop Keycap UI    */
/* ========================================================================== */
window.saturno-bar-window {{
    background-color: transparent;
    background-image: none;
    border: none;
    box-shadow: none;
}}

window.saturno-bar-window .saturno-bar-shell {{
    background-color: {cc_surface_bg};
    color: {on_surface};
    border: 1px solid {cc_surface_border};
    box-shadow: {cc_surface_rim};
    padding: 4px 8px;
}}

window.saturno-bar-window .saturno-bar-shell.bar-floating {{
    border-radius: 999px;
}}

window.saturno-bar-window .saturno-bar-shell.bar-docked {{
    border-radius: 0px;
}}

window.saturno-bar-window .saturno-bar-shell.bar-vertical {{
    padding: 8px 4px;
}}

window.saturno-bar-window .saturno-bar-group {{
    background-color: {cc_group_bg};
    border: 1px solid {cc_group_border};
    border-radius: 999px;
    padding: 2px 6px;
}}

window.saturno-bar-window .saturno-bar-btn,
window.saturno-bar-window .saturno-ind-btn {{
    background-color: {cc_toggles_bg};
    color: {on_surface};
    border: 1px solid {cc_toggles_border};
    border-radius: 999px;
    min-height: 34px;
    min-width: 34px;
    padding: 2px 10px;
    font-weight: 600;
    transition: background-color 140ms ease, transform 110ms ease, box-shadow 110ms ease;
}}

window.saturno-bar-window .saturno-bar-btn:hover,
window.saturno-bar-window .saturno-ind-btn:hover {{
    background-color: {hex_to_rgba(primary, 0.24)};
    border-color: {hex_to_rgba(primary, 0.55)};
}}

window.saturno-bar-window .saturno-bar-btn:active,
window.saturno-bar-window .saturno-ind-btn:active {{
    transform: scale(0.95);
}}

window.saturno-bar-window .saturno-bar-start-btn {{
    background-color: {primary};
    color: {on_primary};
    border-color: {hex_to_rgba(primary, 0.8)};
    padding: 2px 9px;
}}

window.saturno-bar-window .saturno-bar-start-btn:hover {{
    background-color: {primary_container};
    color: {on_primary_container};
}}

window.saturno-bar-window .saturno-ind-btn {{
    background-color: transparent;
    border-color: transparent;
    min-height: 30px;
    min-width: 30px;
    padding: 2px 7px;
}}

window.saturno-bar-window .saturno-ws-btn {{
    background-color: transparent;
    color: {on_surface_var};
    border: 1px solid transparent;
    border-radius: 999px;
    min-width: 28px;
    min-height: 28px;
    padding: 0px 6px;
    font-size: 12px;
    font-weight: 700;
    transition: background-color 140ms ease, color 140ms ease, min-width 150ms ease, transform 110ms ease;
}}

window.saturno-bar-window .saturno-ws-btn.is-occupied {{
    color: {on_surface};
    background-color: {hex_to_rgba(on_surface, 0.10)};
}}

window.saturno-bar-window .saturno-ws-btn:hover {{
    background-color: {hex_to_rgba(primary, 0.24)};
    color: {on_surface};
}}

window.saturno-bar-window .saturno-ws-btn.is-active {{
    background-color: {primary};
    color: {on_primary};
    min-width: 34px;
    font-weight: 800;
}}

window.saturno-bar-window .saturno-dock-btn {{
    background-color: transparent;
    border: 1px solid transparent;
    border-radius: 12px;
    min-width: 34px;
    min-height: 34px;
    padding: 3px 6px;
    transition: background-color 140ms ease, transform 130ms ease, border-color 140ms ease;
}}

window.saturno-bar-window .saturno-dock-btn:hover {{
    background-color: {hex_to_rgba(primary, 0.22)};
    transform: translateY(-2px) scale(1.08);
}}

window.saturno-bar-window .saturno-dock-btn:active {{
    transform: scale(0.94);
}}

window.saturno-bar-window .saturno-dock-btn.is-active {{
    background-color: {hex_to_rgba(primary_container, 0.78)};
    border-color: {hex_to_rgba(primary, 0.55)};
}}

window.saturno-bar-window .saturno-dock-dot {{
    min-width: 0px;
    min-height: 3px;
    border-radius: 999px;
    background-color: transparent;
    transition: min-width 150ms ease, background-color 150ms ease;
}}

window.saturno-bar-window .saturno-dock-dot.is-running {{
    min-width: 6px;
    background-color: {on_surface_var};
}}

window.saturno-bar-window .saturno-dock-dot.is-active {{
    min-width: 14px;
    background-color: {primary};
}}

window.saturno-bar-window .saturno-bar-clock-time {{
    font-size: 13px;
    font-weight: 800;
    color: {on_surface};
}}

window.saturno-bar-window .saturno-bar-clock-date {{
    font-size: 11px;
    font-weight: 600;
    color: {on_surface_var};
}}

window.saturno-bar-window .saturno-bar-pill-lbl,
window.saturno-bar-window .saturno-bar-title-lbl {{
    font-size: 12px;
    font-weight: 700;
    color: {on_surface};
}}

/* SekaiPop Keycap override for native GTK 4 Bar */
window.mode-sekaipop.saturno-bar-window .saturno-bar-shell {{
    background-color: {sp_surface};
    border: 2.5px solid {sp_ink};
    box-shadow: {sp_shadow_md};
    margin-bottom: 4px;
}}

window.mode-sekaipop.saturno-bar-window .saturno-bar-shell.bar-floating {{
    border-radius: 18px;
}}

window.mode-sekaipop.saturno-bar-window .saturno-bar-group {{
    background-color: {sp_card};
    border: 2px solid {sp_ink};
    border-radius: 13px;
    box-shadow: {sp_shadow_sm};
}}

window.mode-sekaipop.saturno-bar-window .saturno-bar-btn {{
    background-color: {sp_pill};
    border: 2px solid {sp_ink};
    border-radius: 12px;
    box-shadow: {sp_shadow_sm};
}}

window.mode-sekaipop.saturno-bar-window .saturno-bar-btn:active {{
    box-shadow: {sp_shadow_press};
    transform: translateY(2px);
}}

window.mode-sekaipop.saturno-bar-window .saturno-bar-start-btn {{
    background-color: {primary};
    color: {on_primary};
    border: 2px solid {sp_ink};
    box-shadow: {sp_shadow_sm};
}}

window.mode-sekaipop.saturno-bar-window .saturno-ws-btn {{
    border-radius: 9px;
}}

window.mode-sekaipop.saturno-bar-window .saturno-ws-btn.is-active {{
    background-color: {primary};
    color: {on_primary};
    border: 2px solid {sp_ink};
    box-shadow: {sp_shadow_sm};
}}

window.mode-sekaipop.saturno-bar-window .saturno-dock-btn.is-active,
window.mode-sekaipop.saturno-bar-window .saturno-dock-btn:hover {{
    background-color: {primary_container};
    border: 2px solid {sp_ink};
    box-shadow: {sp_shadow_sm};
}}

/* 1-to-1 Widget Details: Badges, Segments, Popover, Carrier, TurboBattery, Minimized, Edit Mode */
window.saturno-bar-window .saturno-dock-btn.is-minimized {{
    opacity: 0.58;
}}

window.saturno-bar-window .saturno-dock-badge {{
    background-color: {primary};
    color: {on_primary};
    font-size: 9px;
    font-weight: 800;
    min-width: 14px;
    min-height: 14px;
    padding: 0px 3px;
    border-radius: 999px;
}}

window.saturno-bar-window .saturno-dock-segment {{
    min-width: 6px;
    min-height: 3px;
    border-radius: 999px;
    background-color: {on_surface_var};
}}

window.saturno-bar-window .saturno-dock-segment.is-vertical {{
    min-width: 3px;
    min-height: 6px;
}}

window.saturno-bar-window .saturno-dock-segment.seg-active {{
    min-width: 14px;
    background-color: {primary};
}}

window.saturno-bar-window .saturno-dock-segment.is-vertical.seg-active {{
    min-width: 3px;
    min-height: 14px;
}}

window.saturno-bar-window .saturno-dock-segment.seg-minimized {{
    opacity: 0.45;
}}

window.saturno-bar-window .saturno-bar-carrier-btn.is-drag-target {{
    background-color: {primary};
    color: {on_primary};
    transform: scale(1.12);
}}

window.saturno-bar-window .saturno-bar-carrier-btn.is-absorbed {{
    transform: scale(0.84);
}}

window.saturno-bar-window .saturno-turbo-battery {{
    padding: 2px 9px;
    border-radius: 999px;
    transition: padding 220ms ease, border-color 220ms ease;
}}

window.saturno-bar-window .saturno-turbo-battery.turbo-charging-pulse {{
    border-color: rgba(48, 209, 88, 0.72);
}}

window.saturno-bar-window .saturno-turbo-battery.turbo-stretch {{
    padding: 2px 12px;
}}

window.saturno-bar-window .saturno-turbo-pct,
window.saturno-bar-window .saturno-turbo-watts {{
    font-size: 11px;
    font-weight: 800;
    color: {on_surface};
}}

window.saturno-bar-window .saturno-turbo-watts {{
    color: #30d158;
}}

window.saturno-bar-window .saturno-bar-wintitle-class {{
    font-size: 10px;
    font-weight: 600;
    color: {on_surface_var};
}}

window.saturno-bar-window .saturno-minimized-btn {{
    background-color: {hex_to_rgba(surface_high, 0.75)};
    border: 1px solid {hex_to_rgba(outline_var, 0.5)};
    border-radius: 999px;
    min-width: 28px;
    min-height: 28px;
    padding: 2px;
    opacity: 0.78;
}}

window.saturno-bar-window .saturno-minimized-btn:hover {{
    opacity: 1.0;
    background-color: {hex_to_rgba(primary, 0.24)};
}}

popover.saturno-dock-popover > contents {{
    background-color: {cc_surface_bg};
    border: 1px solid {cc_surface_border};
    border-radius: 16px;
    padding: 2px;
}}

.saturno-dock-win-card {{
    background-color: {hex_to_rgba(surface_high, 0.90)};
    border: 1px solid {hex_to_rgba(outline_var, 0.45)};
    border-radius: 12px;
    padding: 6px;
}}

/* Edit Mode visual highlights (1-to-1 with _editmode.scss) */
window.saturno-bar-window .saturno-bar-shell.panel-edit-mode {{
    border: 2px dashed rgba(185, 190, 202, 0.78);
}}

window.saturno-bar-window .saturno-bar-shell.panel-edit-selected {{
    border: 2px dashed rgba(48, 209, 88, 0.95);
    box-shadow: 0 0 12px rgba(48, 209, 88, 0.35);
}}

window.saturno-bar-window .bar-module-edit-shield.bar-item-edit {{
    border: 1.5px dashed rgba(125, 175, 255, 0.58);
    border-radius: 12px;
}}

window.saturno-bar-window .bar-module-edit-shield.bar-item-selected {{
    border: 2px solid rgba(59, 130, 246, 0.98);
    background-color: rgba(59, 130, 246, 0.14);
    border-radius: 12px;
}}

window.saturno-bar-window .saturno-edit-osd {{
    background-color: rgba(14, 16, 22, 0.88);
    color: #ffffff;
    border: 1px solid rgba(255, 255, 255, 0.25);
    border-radius: 999px;
    padding: 4px 12px;
}}

window.saturno-bar-window .saturno-edit-osd-label {{
    font-size: 12px;
    font-weight: 800;
    color: #ffffff;
}}

/* ========================================================================== */
/* Desktop Widgets Grid Layer (Layer.BOTTOM + Liquid Glass + SekaiPop)        */
/* ========================================================================== */
window.desktop-widgets-window,
window.desktop-widgets-window.csd,
window.desktop-widgets-window.saturno-window {{
    background-color: transparent;
    background: transparent;
    box-shadow: none;
    border: none;
}}

window.desktop-widgets-window .dw-card {{
    background-color: {cc_surface_bg};
    border: 1px solid {cc_surface_border};
    border-radius: 22px;
    box-shadow: {cc_surface_rim};
    transition: border-color 140ms ease, background-color 140ms ease;
}}

window.mode-liquid-glass.desktop-widgets-window .dw-card label {{
    text-shadow: {lg_text_shadow};
}}

window.mode-sekaipop.desktop-widgets-window .dw-card {{
    background-color: {sp_card};
    border: 2.5px solid {sp_ink};
    box-shadow: 0 5px 0 {sp_ink}, inset 0 0 0 2px {sp_ring};
}}

window.desktop-widgets-window .dw-card.is-editing {{
    border: 1.5px dashed {primary};
}}

window.desktop-widgets-window .dw-card.is-dragging {{
    opacity: 0.9;
    border: 2px solid {primary};
}}

window.desktop-widgets-window .dw-content {{
    padding: 16px 18px;
}}

window.desktop-widgets-window .dw-clock-time {{
    font-size: 48px;
    font-weight: 800;
    letter-spacing: -0.03em;
    color: {on_surface};
}}

window.desktop-widgets-window .dw-clock-date {{
    font-size: 15px;
    font-weight: 600;
    color: {on_surface};
}}

window.desktop-widgets-window .dw-clock-sub {{
    font-size: 12px;
    font-weight: 500;
    color: {on_surface_var};
}}

window.desktop-widgets-window .dw-album-art {{
    border-radius: 14px;
    background-color: rgba(255, 255, 255, 0.08);
}}

window.desktop-widgets-window .dw-album-fallback {{
    border-radius: 14px;
    background-color: {hex_to_rgba(primary_container, 0.45)};
    color: {on_primary_container};
    min-width: 74px;
    min-height: 74px;
}}

window.desktop-widgets-window .dw-music-source {{
    font-size: 11px;
    font-weight: 700;
    letter-spacing: 0.05em;
    text-transform: uppercase;
    color: {primary};
}}

window.desktop-widgets-window .dw-music-title {{
    font-size: 15px;
    font-weight: 700;
    color: {on_surface};
}}

window.desktop-widgets-window .dw-music-artist {{
    font-size: 12px;
    font-weight: 500;
    color: {on_surface_var};
}}

window.desktop-widgets-window .dw-media-btn {{
    min-width: 34px;
    min-height: 34px;
    padding: 0;
    border-radius: 999px;
    background-color: {hex_to_rgba(surface_high, 0.36 if glass_on else 0.78)};
    color: {on_surface};
    border: 1px solid {rim_border};
}}

window.desktop-widgets-window .dw-media-btn:hover {{
    background-color: {hex_to_rgba(primary_container, 0.75)};
    color: {on_primary_container};
}}

window.desktop-widgets-window .dw-media-play {{
    min-width: 40px;
    min-height: 40px;
    background-color: {primary};
    color: {on_primary};
    border: none;
}}

window.desktop-widgets-window .dw-sys-header {{
    font-size: 11px;
    font-weight: 800;
    letter-spacing: 0.08em;
    color: {primary};
    margin-bottom: 2px;
}}

window.desktop-widgets-window .dw-sys-label {{
    font-size: 12px;
    font-weight: 700;
    color: {on_surface};
}}

window.desktop-widgets-window .dw-sys-value {{
    font-size: 12px;
    font-weight: 600;
    color: {on_surface_var};
}}

window.desktop-widgets-window progressbar.dw-progress trough {{
    min-height: 6px;
    border-radius: 999px;
    background-color: {hex_to_rgba(on_surface, 0.16)};
}}

window.desktop-widgets-window progressbar.dw-progress progress {{
    min-height: 6px;
    border-radius: 999px;
    background-color: {primary};
}}

window.desktop-widgets-window .dw-edit-toolbar {{
    background-color: {hex_to_rgba(bg, 0.88)};
    border: 1px solid {rim_border};
    border-radius: 999px;
    padding: 6px 10px 6px 14px;
    box-shadow: 0 8px 24px rgba(0, 0, 0, 0.35);
}}

window.desktop-widgets-window .dw-toolbar-title {{
    font-size: 12px;
    font-weight: 800;
    color: {on_surface};
    margin-right: 4px;
}}

window.desktop-widgets-window .dw-toolbar-btn {{
    padding: 4px 10px;
    min-height: 28px;
    font-size: 12px;
}}

window.desktop-widgets-window .dw-card-controls {{
    margin: 8px;
}}

window.desktop-widgets-window .dw-ctrl-btn {{
    min-width: 26px;
    min-height: 26px;
    padding: 0;
    border-radius: 999px;
    background-color: {hex_to_rgba(bg, 0.78)};
    color: {on_surface};
    border: 1px solid {rim_border};
}}

window.desktop-widgets-window .dw-remove-btn:hover {{
    background-color: rgba(235, 70, 70, 0.90);
    color: #ffffff;
}}

window.desktop-widgets-window .dw-corner-grip {{
    min-width: 12px;
    min-height: 12px;
    margin: 5px;
    border-radius: 999px;
    background-color: {primary};
    border: 2px solid {bg};
}}

window.desktop-widgets-window .dw-size-badge {{
    font-size: 10px;
    font-weight: 700;
    padding: 2px 8px;
    border-radius: 999px;
    background-color: {hex_to_rgba(bg, 0.80)};
    color: {on_surface};
    border: 1px solid {rim_border};
}}

window.desktop-widgets-window .dw-content.dw-compact {{
    padding: 10px 12px;
}}

window.desktop-widgets-window .dw-content.dw-compact .dw-clock-time {{
    font-size: 28px;
}}

window.desktop-widgets-window .dw-content.dw-compact .dw-clock-date {{
    font-size: 12px;
}}

window.desktop-widgets-window .dw-content.dw-wide .dw-clock-time {{
    font-size: 64px;
}}

window.desktop-widgets-window .dw-pack-title {{
    font-size: 11px;
    font-weight: 800;
    letter-spacing: 0.06em;
    color: {primary};
}}

window.desktop-widgets-window .dw-pack-value {{
    font-size: 32px;
    font-weight: 800;
    letter-spacing: -0.02em;
    color: {on_surface};
}}

window.desktop-widgets-window .dw-pack-sub {{
    font-size: 12px;
    font-weight: 500;
    color: {on_surface_var};
}}

window.desktop-widgets-window .dw-store-card {{
    background-color: {hex_to_rgba(bg, 0.94)};
    border: 1px solid {rim_border};
    border-radius: 22px;
    padding: 18px 20px;
    box-shadow: 0 18px 48px rgba(0, 0, 0, 0.45);
}}

window.desktop-widgets-window .dw-store-title {{
    font-size: 16px;
    font-weight: 800;
    color: {on_surface};
}}

window.desktop-widgets-window .dw-store-sub {{
    font-size: 11px;
    color: {on_surface_var};
}}

window.desktop-widgets-window .dw-store-row {{
    background-color: {hex_to_rgba(surface_high, 0.55)};
    border: 1px solid {rim_border};
    border-radius: 14px;
    padding: 10px 12px;
}}

window.desktop-widgets-window .dw-store-badge {{
    font-size: 9px;
    font-weight: 800;
    letter-spacing: 0.04em;
    padding: 2px 6px;
    border-radius: 6px;
    background-color: {hex_to_rgba(primary_container, 0.75)};
    color: {on_primary_container};
}}
"""

    def apply(self, reload_scss: bool = True) -> None:
        """Reload tokens (from disk or pushed hub payload), build GTK4 CSS, and apply immediately."""
        self.reload_state(reload_scss=reload_scss)

        style_mgr = Adw.StyleManager.get_default()
        if self.is_dark:
            style_mgr.set_color_scheme(Adw.ColorScheme.FORCE_DARK)
        else:
            style_mgr.set_color_scheme(Adw.ColorScheme.FORCE_LIGHT)

        css = self.build_css()
        self.css_errors.clear()

        if self._provider is None:
            self._provider = Gtk.CssProvider()
            self._provider.connect("parsing-error", self._on_css_error)
            display = Gdk.Display.get_default()
            if display is not None:
                Gtk.StyleContext.add_provider_for_display(
                    display,
                    self._provider,
                    Gtk.STYLE_PROVIDER_PRIORITY_USER,
                )

        self._provider.load_from_string(css)

        # Inject declarative community theme pack CSS (+ @keyframes) at USER + 1 priority
        if self._pack_provider is None:
            self._pack_provider = Gtk.CssProvider()
            self._pack_provider.connect("parsing-error", self._on_css_error)
            display = Gdk.Display.get_default()
            if display is not None:
                Gtk.StyleContext.add_provider_for_display(
                    display,
                    self._pack_provider,
                    Gtk.STYLE_PROVIDER_PRIORITY_USER + 1,
                )
        pack_css = ""
        if self.active_pack is not None and self.active_pack.saturno_css is not None:
            pack_css = render_pack_css(self.active_pack.saturno_css, self.tokens)
        self._pack_provider.load_from_string(pack_css)

        self._sync_window_classes()

        for cb in list(self._callbacks):
            try:
                cb(self)
            except Exception:
                pass

    def _on_css_error(self, _provider: Gtk.CssProvider, section: Any, error: GLib.Error) -> None:
        self.css_errors.append(f"{error.message} (line {section.get_start_location().lines + 1})")

    def attach_window(self, win: Gtk.Window) -> None:
        """Register a window so `.mode-liquid-glass` updates dynamically on theme reloads."""
        if win not in self._windows:
            self._windows.append(win)
        self._sync_window_classes()

    def on_theme_changed(self, callback: Callable[[ThemeManager], None]) -> None:
        if callback not in self._callbacks:
            self._callbacks.append(callback)

    def _sync_window_classes(self) -> None:
        glass_active = self.is_transparent_or_glass and not self.is_sekaipop
        style = str(self.visual_state.get("style", "default")).lower()
        next_mode_class = f"mode-{style}" if style != "default" else None
        prev_classes = set(self._applied_mode_classes) | {"mode-sekaipop"}
        alive: list[Gtk.Window] = []
        for win in self._windows:
            try:
                if glass_active:
                    win.add_css_class("mode-liquid-glass")
                else:
                    win.remove_css_class("mode-liquid-glass")
                for old_cls in prev_classes:
                    if old_cls != next_mode_class:
                        win.remove_css_class(old_cls)
                if next_mode_class:
                    win.add_css_class(next_mode_class)
                alive.append(win)
            except Exception:
                pass
        self._applied_mode_classes = {next_mode_class} if next_mode_class else set()
        self._windows = alive

    def _connect_color_hub(self) -> bool:
        self._hub_reconnect_id = None
        if self._hub_sock is not None:
            return False
        runtime = os.environ.get("XDG_RUNTIME_DIR", f"/tmp/runtime-{os.getuid()}")
        sock_path = Path(runtime) / "turing-colorgen.sock"
        if not sock_path.exists():
            return False
        try:
            sock = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
            sock.settimeout(0.2)
            sock.connect(str(sock_path))
            sock.sendall(b'{"cmd":"subscribe"}\n')
            sock.setblocking(False)
            self._hub_sock = sock
            self._hub_buf = ""
            self._hub_watch_id = GLib.io_add_watch(
                sock.fileno(),
                GLib.IOCondition.IN | GLib.IOCondition.HUP | GLib.IOCondition.ERR,
                self._on_hub_event,
            )
        except OSError:
            self._disconnect_color_hub(schedule_reconnect=True)
        return False

    def _disconnect_color_hub(self, schedule_reconnect: bool = False) -> None:
        if self._hub_watch_id is not None:
            try:
                GLib.source_remove(self._hub_watch_id)
            except Exception:
                pass
            self._hub_watch_id = None
        if self._hub_sock is not None:
            try:
                self._hub_sock.close()
            except OSError:
                pass
            self._hub_sock = None
        self._hub_buf = ""
        if schedule_reconnect and self._hub_reconnect_id is None and self._monitors:
            self._hub_reconnect_id = GLib.timeout_add(3000, self._connect_color_hub)

    def _on_hub_event(self, _fd: int, cond: GLib.IOCondition) -> bool:
        if cond & (GLib.IOCondition.HUP | GLib.IOCondition.ERR):
            self._hub_watch_id = None
            self._disconnect_color_hub(schedule_reconnect=True)
            return False
        if self._hub_sock is None:
            return False
        try:
            chunk = self._hub_sock.recv(65536)
        except BlockingIOError:
            return True
        except OSError:
            self._hub_watch_id = None
            self._disconnect_color_hub(schedule_reconnect=True)
            return False
        if not chunk:
            self._hub_watch_id = None
            self._disconnect_color_hub(schedule_reconnect=True)
            return False

        self._hub_buf += chunk.decode("utf-8", errors="ignore")
        latest_payload: dict | None = None
        while "\n" in self._hub_buf:
            line, self._hub_buf = self._hub_buf.split("\n", 1)
            line = line.strip()
            if not line:
                continue
            try:
                msg = json.loads(line)
            except Exception:
                continue
            if isinstance(msg, dict) and msg.get("event") == "palette_changed":
                latest_payload = msg

        if latest_payload is not None:
            gen_id = int(latest_payload.get("gen", -1))
            pushed_tokens = latest_payload.get("tokens")
            if isinstance(pushed_tokens, dict) and pushed_tokens:
                # Ignore redundant initial replay if gen==0 and we already loaded on startup
                if self._hub_last_gen == -1 and gen_id == 0:
                    self._hub_last_gen = 0
                elif gen_id != self._hub_last_gen:
                    self._hub_last_gen = gen_id
                    self._hub_last_push_ts = time.monotonic()
                    merged = dict(FALLBACK_TOKENS)
                    for k, v in pushed_tokens.items():
                        merged[str(k).lstrip("$")] = str(v)
                    self.tokens = merged
                    self.apply(reload_scss=False)
        return True

    def start_watching(self) -> None:
        """Subscribe to single turing-colorgen hub (0ms push) + Gio.FileMonitor fallback."""
        if self._monitors:
            return
        for target in (MATERIAL_SCSS_PATH, LIQUIDGLASS_JSON_PATH, COLORMODE_TXT_PATH, VISUAL_STYLE_JSON_PATH):
            try:
                gfile = Gio.File.new_for_path(str(target))
                monitor = gfile.monitor_file(Gio.FileMonitorFlags.NONE, None)
                monitor.connect("changed", self._on_file_changed)
                self._monitors.append(monitor)
            except Exception:
                pass
        self._connect_color_hub()

    def stop_watching(self) -> None:
        if self._hub_reconnect_id is not None:
            try:
                GLib.source_remove(self._hub_reconnect_id)
            except Exception:
                pass
            self._hub_reconnect_id = None
        self._disconnect_color_hub(schedule_reconnect=False)
        for m in self._monitors:
            try:
                m.cancel()
            except Exception:
                pass
        self._monitors.clear()

    def _on_file_changed(self, _monitor: Any = None, gfile: Any = None, *_args: Any) -> None:
        # Avoid double-applying right after an instant socket push from turing-colorgen hub
        if gfile is not None and (time.monotonic() - self._hub_last_push_ts) < 0.35:
            try:
                if gfile.get_path() == str(MATERIAL_SCSS_PATH):
                    return
            except Exception:
                pass
        self._debouncer.call(self.apply)
