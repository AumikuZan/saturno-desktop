"""Tienda de Turing — Tienda visual de Temas (.turing-theme) y Widgets Eww para Turing OS.

Interfaz de tienda moderna en GTK4/Adwaita con previsualizaciones visuales y en vivo
de temas y widgets, descarga individual o por colecciones, y explorador GitHub con
respaldo ZIP sin depender del límite de la API.
"""

from __future__ import annotations

import datetime
import math
import subprocess
import threading
from pathlib import Path
from typing import Any, Callable

import cairo
import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")
gi.require_version("Gdk", "4.0")
gi.require_version("Gio", "2.0")
gi.require_version("GLib", "2.0")
from gi.repository import Adw, Gdk, Gio, GLib, GObject, Gtk, Pango

from ..core.store_backend import (
    BUILTIN_WIDGETS,
    CURATED_REPOS,
    CURATED_THEMES,
    WIDGET_COLLECTIONS,
    RepoEntry,
    ThemeCatalogItem,
    WidgetCollection,
    WidgetSpec,
    add_widget_to_desktop,
    apply_theme_item,
    current_visual_style,
    find_collection_preview,
    get_all_themes,
    import_theme_archive,
    inspect_github_repo,
    install_collection,
    install_curated_theme,
    install_github_widgets,
    install_single_curated_widget,
    installed_count_in_collection,
    is_collection_installed,
    is_theme_installed,
    is_widget_installed,
    list_installed_widget_folders,
    remove_theme_item,
    search_github_repos,
    stage_curated_widget_for_preview,
    stage_github_widget_preview,
    uninstall_collection,
    uninstall_widget_folder,
)
from ..core.theme_manager import ThemeManager, hex_to_rgba
from ..core.widget_packs import _load_pack, run_widget_pack
from ..core.widgets import InlineModalOverlay, create_category_badge
from ..core.yuck_loader import YuckWidgetHost


# ---------------------------------------------------------------------------
# Color & Drawing Helpers (Cairo)
# ---------------------------------------------------------------------------


def _hex_rgb(hex_str: str) -> tuple[float, float, float]:
    c = (hex_str or "#1E222B").strip().lstrip("#")
    if len(c) == 3:
        c = "".join(ch * 2 for ch in c)
    if len(c) != 6:
        return (0.12, 0.13, 0.17)
    try:
        return (int(c[0:2], 16) / 255.0, int(c[2:4], 16) / 255.0, int(c[4:6], 16) / 255.0)
    except ValueError:
        return (0.12, 0.13, 0.17)


def _rounded_rect(cr: cairo.Context, x: float, y: float, w: float, h: float, r: float) -> None:
    r = max(0.0, min(r, w / 2.0, h / 2.0))
    cr.new_sub_path()
    cr.arc(x + w - r, y + r, r, -math.pi / 2, 0)
    cr.arc(x + w - r, y + h - r, r, 0, math.pi / 2)
    cr.arc(x + r, y + h - r, r, math.pi / 2, math.pi)
    cr.arc(x + r, y + r, r, math.pi, 3 * math.pi / 2)
    cr.close_path()


class ThemeMockupPreview(Gtk.DrawingArea):
    """Crisp miniature desktop preview illustrating a theme's palette, windows, bar, and dock."""

    def __init__(self, item: ThemeCatalogItem, width: int = 260, height: int = 148) -> None:
        super().__init__()
        self._item = item
        self.set_content_width(width)
        self.set_content_height(height)
        self.set_hexpand(True)
        self.set_draw_func(self._on_draw)

    def _on_draw(self, _area: Gtk.DrawingArea, cr: cairo.Context, w: int, h: int) -> None:
        bg, surface, primary, secondary, text = self._item.palette
        bgr, bgg, bgb = _hex_rgb(bg)
        sr, sg, sb = _hex_rgb(surface)
        pr, pg, pb = _hex_rgb(primary)
        cr2, cg2, cb2 = _hex_rgb(secondary)
        tr, tg, tb = _hex_rgb(text)
        rad = min(14.0, float(self._item.border_radius))

        # Clip to rounded card
        _rounded_rect(cr, 0, 0, w, h, 14)
        cr.clip()

        # Wallpaper gradient backdrop
        grad = cairo.LinearGradient(0, 0, w, h)
        grad.add_color_stop_rgb(0.0, bgr * 0.85 + pr * 0.18, bgg * 0.85 + pg * 0.18, bgb * 0.85 + pb * 0.18)
        grad.add_color_stop_rgb(0.6, bgr, bgg, bgb)
        grad.add_color_stop_rgb(1.0, bgr * 0.82 + cr2 * 0.22, bgg * 0.82 + cg2 * 0.22, bgb * 0.82 + cb2 * 0.22)
        cr.set_source(grad)
        cr.paint()

        # Ambient glow orb
        orb = cairo.RadialGradient(w * 0.78, h * 0.28, 4, w * 0.78, h * 0.28, w * 0.45)
        orb.add_color_stop_rgba(0.0, pr, pg, pb, 0.30)
        orb.add_color_stop_rgba(1.0, pr, pg, pb, 0.0)
        cr.set_source(orb)
        cr.paint()

        # Top status bar
        bar_h = max(14.0, h * 0.11)
        _rounded_rect(cr, 10, 8, w - 20, bar_h, bar_h / 2)
        cr.set_source_rgba(sr, sg, sb, 0.88)
        cr.fill_preserve()
        cr.set_source_rgba(pr, pg, pb, 0.35)
        cr.set_line_width(1.0)
        cr.stroke()

        # Top bar pills
        cr.set_source_rgba(pr, pg, pb, 0.9)
        _rounded_rect(cr, 16, 8 + bar_h * 0.3, 22, bar_h * 0.4, 3)
        cr.fill()
        cr.set_source_rgba(tr, tg, tb, 0.75)
        _rounded_rect(cr, w * 0.5 - 16, 8 + bar_h * 0.3, 32, bar_h * 0.4, 3)
        cr.fill()
        cr.set_source_rgba(cr2, cg2, cb2, 0.85)
        cr.arc(w - 22, 8 + bar_h * 0.5, 3.0, 0, 2 * math.pi)
        cr.fill()

        # Main miniature window (left)
        win_x = 12.0
        win_y = 14.0 + bar_h
        win_w = w * 0.56
        win_h = h - win_y - 24.0
        is_pop = self._item.id == "sekaipop"

        if is_pop:
            _rounded_rect(cr, win_x + 3, win_y + 4, win_w, win_h, rad * 0.7)
            cr.set_source_rgba(0.05, 0.05, 0.08, 0.92)
            cr.fill()

        _rounded_rect(cr, win_x, win_y, win_w, win_h, rad * 0.7)
        cr.set_source_rgba(sr, sg, sb, 0.92)
        cr.fill_preserve()
        cr.set_source_rgba(pr, pg, pb, 0.95 if is_pop else 0.35)
        cr.set_line_width(2.0 if is_pop else 1.0)
        cr.stroke()

        # Window sidebar + content lines
        sb_w = win_w * 0.30
        _rounded_rect(cr, win_x + 5, win_y + 6, sb_w, win_h - 12, 6)
        cr.set_source_rgba(bgr, bgg, bgb, 0.65)
        cr.fill()

        for i in range(3):
            ry = win_y + 12 + i * 12
            if ry + 6 < win_y + win_h - 8:
                _rounded_rect(cr, win_x + 9, ry, sb_w - 8, 5, 2.5)
                if i == 0:
                    cr.set_source_rgba(pr, pg, pb, 0.95)
                else:
                    cr.set_source_rgba(tr, tg, tb, 0.32)
                cr.fill()

        # Right side of mini window: header bar + primary pill button
        cx = win_x + sb_w + 11
        cw = win_w - sb_w - 18
        _rounded_rect(cr, cx, win_y + 11, cw * 0.72, 6, 3)
        cr.set_source_rgba(tr, tg, tb, 0.85)
        cr.fill()
        _rounded_rect(cr, cx, win_y + 22, cw, 5, 2.5)
        cr.set_source_rgba(tr, tg, tb, 0.35)
        cr.fill()
        _rounded_rect(cr, cx, win_y + 32, cw * 0.85, 5, 2.5)
        cr.set_source_rgba(tr, tg, tb, 0.25)
        cr.fill()
        if win_h > 52:
            _rounded_rect(cr, cx, win_y + win_h - 20, min(46, cw), 12, 6)
            cr.set_source_rgba(pr, pg, pb, 0.95)
            cr.fill()

        # Floating widget card (right)
        wx = win_x + win_w + 10
        ww = w - wx - 12
        wh = win_h * 0.62
        if ww > 34 and wh > 26:
            if is_pop:
                _rounded_rect(cr, wx + 3, win_y + 4, ww, wh, rad * 0.7)
                cr.set_source_rgba(0.05, 0.05, 0.08, 0.9)
                cr.fill()
            _rounded_rect(cr, wx, win_y, ww, wh, rad * 0.7)
            cr.set_source_rgba(sr, sg, sb, 0.86)
            cr.fill_preserve()
            cr.set_source_rgba(cr2, cg2, cb2, 0.85 if is_pop else 0.35)
            cr.set_line_width(1.8 if is_pop else 1.0)
            cr.stroke()

            # Mini circular gauge inside widget
            gx = wx + ww * 0.5
            gy = win_y + wh * 0.52
            gr = min(ww, wh) * 0.28
            cr.set_line_width(3.2)
            cr.set_source_rgba(tr, tg, tb, 0.16)
            cr.arc(gx, gy, gr, 0, 2 * math.pi)
            cr.stroke()
            cr.set_source_rgba(cr2, cg2, cb2, 0.95)
            cr.arc(gx, gy, gr, -math.pi / 2, math.pi * 0.85)
            cr.stroke()

        # Bottom dock pill
        dock_w = min(w * 0.44, 110.0)
        dock_h = 12.0
        dock_x = (w - dock_w) / 2.0
        dock_y = h - dock_h - 6.0
        _rounded_rect(cr, dock_x, dock_y, dock_w, dock_h, 6.0)
        cr.set_source_rgba(sr, sg, sb, 0.88)
        cr.fill()
        dots = [(pr, pg, pb), (cr2, cg2, cb2), (tr, tg, tb), (pr, pg, pb)]
        for i, (dr, dg, db) in enumerate(dots):
            dx = dock_x + dock_w * (0.2 + i * 0.2)
            cr.set_source_rgba(dr, dg, db, 0.92)
            cr.arc(dx, dock_y + dock_h * 0.5, 2.8, 0, 2 * math.pi)
            cr.fill()


class WidgetVisualPreview(Gtk.DrawingArea):
    """Stylized miniature visual preview for any desktop widget so no card is ever blank."""

    def __init__(self, widget_id: str, palette: tuple[str, str, str], width: int = 220, height: int = 112) -> None:
        super().__init__()
        self._wid = widget_id
        self._palette = palette
        self.set_content_width(width)
        self.set_content_height(height)
        self.set_hexpand(True)
        self.set_draw_func(self._on_draw)

    def _on_draw(self, _area: Gtk.DrawingArea, cr: cairo.Context, w: int, h: int) -> None:
        bg, accent, fg = self._palette
        bgr, bgg, bgb = _hex_rgb(bg)
        ar, ag, ab = _hex_rgb(accent)
        fr, fg_, fb = _hex_rgb(fg)

        _rounded_rect(cr, 0, 0, w, h, 14)
        cr.clip()

        # Soft backdrop
        grad = cairo.LinearGradient(0, 0, w, h)
        grad.add_color_stop_rgb(0.0, bgr, bgg, bgb)
        grad.add_color_stop_rgb(1.0, bgr * 0.85 + ar * 0.16, bgg * 0.85 + ag * 0.16, bgb * 0.85 + ab * 0.16)
        cr.set_source(grad)
        cr.paint()

        # Subtle inner rim
        _rounded_rect(cr, 0.5, 0.5, w - 1, h - 1, 14)
        cr.set_source_rgba(ar, ag, ab, 0.28)
        cr.set_line_width(1.0)
        cr.stroke()

        wid = self._wid.lower()
        cr.select_font_face("Sans", cairo.FONT_SLANT_NORMAL, cairo.FONT_WEIGHT_BOLD)

        if "arin" in wid or "resources" in wid:
            # 3 circular Cairo rings (CPU / RAM / DISK)
            vals = [(0.62, "CPU"), (0.48, "RAM"), (0.74, "DSK")]
            for i, (pct, lbl) in enumerate(vals):
                cx = w * (0.22 + i * 0.28)
                cy = h * 0.48
                r = min(w, h) * 0.22
                cr.set_line_width(4.5)
                cr.set_source_rgba(fr, fg_, fb, 0.15)
                cr.arc(cx, cy, r, 0, 2 * math.pi)
                cr.stroke()
                cr.set_source_rgba(ar, ag, ab, 0.95 - i * 0.12)
                cr.arc(cx, cy, r, -math.pi / 2, -math.pi / 2 + pct * 2 * math.pi)
                cr.stroke()
                cr.set_source_rgba(fr, fg_, fb, 0.85)
                cr.set_font_size(9)
                ext = cr.text_extents(lbl)
                cr.move_to(cx - ext.width / 2, cy + ext.height / 2)
                cr.show_text(lbl)
        elif "clock" in wid:
            now = datetime.datetime.now().strftime("%H:%M")
            cr.set_source_rgba(fr, fg_, fb, 0.96)
            cr.set_font_size(min(34, h * 0.34))
            ext = cr.text_extents(now)
            cr.move_to((w - ext.width) / 2, h * 0.55)
            cr.show_text(now)
            cr.set_source_rgba(ar, ag, ab, 0.9)
            cr.set_font_size(11)
            sub = datetime.datetime.now().strftime("%a %d %b")
            ext2 = cr.text_extents(sub)
            cr.move_to((w - ext2.width) / 2, h * 0.77)
            cr.show_text(sub)
        elif "weather" in wid:
            # Sun + cloud + temperature
            cr.set_source_rgba(1.0, 0.82, 0.32, 0.95)
            cr.arc(w * 0.28, h * 0.44, 15, 0, 2 * math.pi)
            cr.fill()
            cr.set_source_rgba(fr, fg_, fb, 0.92)
            cr.arc(w * 0.24, h * 0.54, 11, 0, 2 * math.pi)
            cr.arc(w * 0.34, h * 0.53, 13, 0, 2 * math.pi)
            cr.fill()
            cr.set_font_size(24)
            cr.move_to(w * 0.50, h * 0.54)
            cr.show_text("22°C")
            cr.set_source_rgba(ar, ag, ab, 0.9)
            cr.set_font_size(11)
            cr.move_to(w * 0.50, h * 0.74)
            cr.show_text("Despejado")
        elif "pomodoro" in wid:
            cx, cy, r = w * 0.28, h * 0.5, min(w, h) * 0.28
            cr.set_line_width(4.5)
            cr.set_source_rgba(fr, fg_, fb, 0.16)
            cr.arc(cx, cy, r, 0, 2 * math.pi)
            cr.stroke()
            cr.set_source_rgba(ar, ag, ab, 0.95)
            cr.arc(cx, cy, r, -math.pi / 2, math.pi * 0.7)
            cr.stroke()
            cr.set_source_rgba(fr, fg_, fb, 0.95)
            cr.set_font_size(22)
            cr.move_to(w * 0.48, h * 0.54)
            cr.show_text("25:00")
            cr.set_source_rgba(ar, ag, ab, 0.88)
            cr.set_font_size(10)
            cr.move_to(w * 0.48, h * 0.73)
            cr.show_text("ENFOQUE")
        elif "music" in wid:
            # Album art square + bars
            _rounded_rect(cr, 18, h * 0.22, h * 0.56, h * 0.56, 10)
            cr.set_source_rgba(ar, ag, ab, 0.85)
            cr.fill()
            tx = 28 + h * 0.56
            _rounded_rect(cr, tx, h * 0.30, w - tx - 22, 8, 4)
            cr.set_source_rgba(fr, fg_, fb, 0.9)
            cr.fill()
            _rounded_rect(cr, tx, h * 0.47, (w - tx - 22) * 0.68, 6, 3)
            cr.set_source_rgba(fr, fg_, fb, 0.45)
            cr.fill()
            _rounded_rect(cr, tx, h * 0.67, w - tx - 22, 5, 2.5)
            cr.set_source_rgba(fr, fg_, fb, 0.18)
            cr.fill()
            _rounded_rect(cr, tx, h * 0.67, (w - tx - 22) * 0.55, 5, 2.5)
            cr.set_source_rgba(ar, ag, ab, 0.95)
            cr.fill()
        elif "note" in wid:
            cr.set_source_rgba(ar, ag, ab, 0.95)
            cr.set_font_size(10)
            cr.move_to(18, 28)
            cr.show_text("NOTA RÁPIDA")
            for i, frac in enumerate((0.78, 0.64, 0.48)):
                _rounded_rect(cr, 18, 40 + i * 16, (w - 36) * frac, 7, 3.5)
                cr.set_source_rgba(fr, fg_, fb, 0.75 - i * 0.18)
                cr.fill()
        else:
            # System bars (Nord System, SysMon, Syspill, Uptime)
            bars = [("CPU", 0.58), ("RAM", 0.72), ("DSK", 0.44)]
            for i, (lbl, pct) in enumerate(bars):
                y = 24 + i * 26
                cr.set_source_rgba(fr, fg_, fb, 0.85)
                cr.set_font_size(10)
                cr.move_to(18, y + 7)
                cr.show_text(lbl)
                bx = 52
                bw = w - 70
                _rounded_rect(cr, bx, y, bw, 8, 4)
                cr.set_source_rgba(fr, fg_, fb, 0.15)
                cr.fill()
                _rounded_rect(cr, bx, y, bw * pct, 8, 4)
                cr.set_source_rgba(ar, ag, ab, 0.95 - i * 0.12)
                cr.fill()


# ---------------------------------------------------------------------------
# Drag & Drop Helper
# ---------------------------------------------------------------------------


def _attach_widget_drag(widget: Gtk.Widget, payload: str) -> None:
    """Allow dragging a widget card directly from Turing Store onto the Hyprland desktop grid."""
    src = Gtk.DragSource.new()
    src.set_actions(Gdk.DragAction.COPY)
    src.connect("prepare", lambda _s, _x, _y, text=payload: Gdk.ContentProvider.new_for_value(GObject.Value(str, text)))
    widget.add_controller(src)


# ---------------------------------------------------------------------------
# Store-Specific Scoped CSS
# ---------------------------------------------------------------------------


def _build_store_css(tm: ThemeManager) -> str:
    t = tm.tokens
    dark = tm.is_dark
    bg = t.get("background", "#0E0E0F")
    surface = t.get("surfaceContainer", "#19191B")
    surface_hi = t.get("surfaceContainerHigh", "#222328")
    primary = t.get("primary", "#8AB4F8")
    on_primary = t.get("onPrimary", "#111318")
    secondary = t.get("secondary", "#C58AF9")
    on_surface = t.get("onSurface", "#ECEFF4")
    muted = t.get("onSurfaceVariant", "#A4A7B0")
    outline = t.get("outlineVariant", "#3D404B")

    card_bg = hex_to_rgba(surface, 0.84 if dark else 0.94)
    card_hover = hex_to_rgba(surface_hi, 0.94 if dark else 1.0)
    border = hex_to_rgba(outline, 0.42 if dark else 0.28)
    border_hi = hex_to_rgba(primary, 0.65)
    hero_a = hex_to_rgba(primary, 0.22 if dark else 0.14)
    hero_b = hex_to_rgba(secondary, 0.16 if dark else 0.10)
    chip_bg = hex_to_rgba(surface_hi, 0.72)
    badge_bg = hex_to_rgba(primary, 0.18)
    ok_bg = "rgba(102, 204, 138, 0.20)"
    ok_fg = "#7CE8A5" if dark else "#196F3D"

    return f"""
window.turing-store-window .store-hero {{
    background: linear-gradient(135deg, {hero_a}, {hero_b}, {card_bg});
    border-radius: 22px;
    border: 1px solid {border_hi};
    padding: 20px;
}}

window.turing-store-window .store-card {{
    background-color: {card_bg};
    border-radius: 18px;
    border: 1px solid {border};
    transition: background-color 160ms ease, border-color 160ms ease;
}}

window.turing-store-window .store-card:hover {{
    background-color: {card_hover};
    border-color: {border_hi};
}}

window.turing-store-window .store-section-title {{
    font-size: 18px;
    font-weight: 800;
    color: {on_surface};
}}

window.turing-store-window .store-section-sub {{
    font-size: 12px;
    color: {muted};
}}

window.turing-store-window .store-chip {{
    background-color: {chip_bg};
    color: {on_surface};
    border-radius: 999px;
    border: 1px solid {border};
    padding: 5px 14px;
    font-weight: 600;
    font-size: 12px;
}}

window.turing-store-window .store-chip-active {{
    background-color: {primary};
    color: {on_primary};
    border-color: {primary};
}}

window.turing-store-window .store-badge {{
    background-color: {badge_bg};
    color: {primary};
    border-radius: 999px;
    padding: 2px 9px;
    font-size: 11px;
    font-weight: 700;
}}

window.turing-store-window .store-badge-ok {{
    background-color: {ok_bg};
    color: {ok_fg};
    border-radius: 999px;
    padding: 2px 9px;
    font-size: 11px;
    font-weight: 700;
}}

window.turing-store-window .store-swatch {{
    border-radius: 999px;
    border: 1px solid rgba(255, 255, 255, 0.24);
}}

window.turing-store-window .store-preview-stage {{
    background: linear-gradient(135deg, {hex_to_rgba(bg, 0.95)}, {hex_to_rgba(primary, 0.20)}, {hex_to_rgba(secondary, 0.18)});
    border-radius: 18px;
    border: 1px solid {border};
    padding: 18px;
    min-height: 150px;
}}

window.turing-store-window .store-preview-widget-box {{
    border-radius: 16px;
    padding: 14px 16px;
}}

window.turing-store-window .store-preview-mode-original {{
    background-color: rgba(28, 32, 42, 0.92);
    border: 1px solid rgba(255, 255, 255, 0.14);
}}

window.turing-store-window .store-preview-mode-system {{
    background-color: {card_bg};
    border: 1px solid {border_hi};
}}

window.turing-store-window .store-preview-mode-glass {{
    background-color: rgba(255, 255, 255, 0.12);
    border: 1px solid rgba(255, 255, 255, 0.30);
    box-shadow: inset 0 1px 0 rgba(255, 255, 255, 0.35);
}}

window.turing-store-window .store-code-view {{
    background-color: {hex_to_rgba(bg, 0.85)};
    border-radius: 12px;
    border: 1px solid {border};
    padding: 10px;
    font-family: monospace;
    font-size: 11px;
}}

window.turing-store-window .store-search-box {{
    background-color: {card_bg};
    border-radius: 999px;
    border: 1px solid {border};
    padding: 4px 14px;
}}
"""


# ---------------------------------------------------------------------------
# Main Store Window
# ---------------------------------------------------------------------------


class TuringStoreWindow(Adw.ApplicationWindow):
    """Standalone Storefront app for Turing Themes & Eww Widgets (dev.turing.Store)."""

    def __init__(self, app: Adw.Application, theme_manager: ThemeManager) -> None:
        super().__init__(application=app, title="Tienda de Turing")
        self.theme_manager = theme_manager
        self._store_css_provider = Gtk.CssProvider()
        self._active_yuck_hosts: list[YuckWidgetHost] = []
        self._active_timers: list[int] = []

        # Filter states
        self._theme_filter = "Todos"
        self._theme_query = ""
        self._widget_filter = "Todos"
        self._widget_query = ""
        self._github_repos: list[RepoEntry] = list(CURATED_REPOS)

        # Dynamic containers
        self._discover_box: Gtk.Box | None = None
        self._themes_flow: Gtk.FlowBox | None = None
        self._theme_chip_btns: dict[str, Gtk.Button] = {}
        self._widget_collections_flow: Gtk.FlowBox | None = None
        self._widgets_flow: Gtk.FlowBox | None = None
        self._widget_chip_btns: dict[str, Gtk.Button] = {}
        self._repos_flow: Gtk.FlowBox | None = None
        self._repo_status_lbl: Gtk.Label | None = None
        self._installed_box: Gtk.Box | None = None

        self.set_default_size(1100, 740)
        self.set_size_request(520, 520)
        self.add_css_class("saturno-window")
        self.add_css_class("turing-store-window")
        self.theme_manager.attach_window(self)
        self._apply_store_css()
        self.theme_manager.on_theme_changed(lambda _tm: self._apply_store_css())

        self._toast_overlay = Adw.ToastOverlay()
        split = Adw.NavigationSplitView()
        split.set_min_sidebar_width(236)
        split.set_max_sidebar_width(270)

        # --- Sidebar (no duplicate close buttons; hyprbars controls window) ---
        sb_toolbar = Adw.ToolbarView()
        sb_toolbar.add_css_class("saturno-sidebar")
        sb_hdr = Adw.HeaderBar()
        sb_hdr.set_show_start_title_buttons(False)
        sb_hdr.set_show_end_title_buttons(False)
        sb_hdr.set_show_title(False)

        brand = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=10)
        brand.append(create_category_badge("preferences-desktop-theme-symbolic", "primary", size=30))
        brand_lbl = Gtk.Label(label="Turing Store", xalign=0)
        brand_lbl.add_css_class("android-header-title")
        brand.append(brand_lbl)
        sb_hdr.set_title_widget(brand)
        sb_toolbar.add_top_bar(sb_hdr)

        sb_list = Gtk.ListBox()
        sb_list.set_selection_mode(Gtk.SelectionMode.SINGLE)
        sb_list.add_css_class("navigation-sidebar")
        sb_list.set_margin_start(10)
        sb_list.set_margin_end(10)
        sb_list.set_margin_top(8)

        self._sections = [
            ("discover", "Descubrir", "Destacados de temas y widgets", "starred-symbolic", "primary"),
            ("themes", "Temas", "Estilos visuales y .turing-theme", "preferences-desktop-theme-symbolic", "tertiary"),
            ("widgets", "Widgets", "Previsualizar, descargar y arrastrar", "preferences-desktop-apps-symbolic", "secondary"),
            ("github", "Explorar GitHub", "Repositorios Eww de la comunidad", "system-search-symbolic", "primary"),
            ("installed", "Instalados", "Tu biblioteca local", "folder-download-symbolic", "secondary"),
        ]
        self._sb_list = sb_list
        for _sid, title, sub, icon, badge_style in self._sections:
            row = Gtk.ListBoxRow()
            box = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=11)
            box.set_margin_top(8)
            box.set_margin_bottom(8)
            box.set_margin_start(8)
            box.set_margin_end(8)
            box.append(create_category_badge(icon, badge_style, size=34))
            tb = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=2)
            t1 = Gtk.Label(label=title, xalign=0)
            t1.add_css_class("heading")
            t2 = Gtk.Label(label=sub, xalign=0, ellipsize=Pango.EllipsizeMode.END)
            t2.add_css_class("caption")
            t2.add_css_class("dim-label")
            tb.append(t1)
            tb.append(t2)
            box.append(tb)
            row.set_child(box)
            sb_list.append(row)

        sb_toolbar.set_content(sb_list)
        split.set_sidebar(Adw.NavigationPage.new(sb_toolbar, "Tienda"))

        # --- Content pane ---
        det_toolbar = Adw.ToolbarView()
        det_toolbar.add_css_class("saturno-detail-pane")
        det_hdr = Adw.HeaderBar()
        det_hdr.set_show_start_title_buttons(False)
        det_hdr.set_show_end_title_buttons(False)
        self._det_title = Adw.WindowTitle(title="Descubrir", subtitle="Temas visuales y widgets Eww para Turing OS")
        det_hdr.set_title_widget(self._det_title)

        import_btn = Gtk.Button()
        ib_box = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=6)
        ib_box.append(Gtk.Image.new_from_icon_name("document-open-symbolic"))
        ib_box.append(Gtk.Label(label="Importar tema"))
        import_btn.set_child(ib_box)
        import_btn.add_css_class("pill")
        import_btn.set_tooltip_text("Importar un paquete .turing-theme o .zip")
        import_btn.connect("clicked", lambda _b: self._prompt_import_theme())
        det_hdr.pack_end(import_btn)
        det_toolbar.add_top_bar(det_hdr)

        self._stack = Gtk.Stack()
        self._stack.set_transition_type(Gtk.StackTransitionType.CROSSFADE)
        self._stack.set_transition_duration(180)
        self._stack.add_named(self._build_discover_page(), "discover")
        self._stack.add_named(self._build_themes_page(), "themes")
        self._stack.add_named(self._build_widgets_page(), "widgets")
        self._stack.add_named(self._build_github_page(), "github")
        self._stack.add_named(self._build_installed_page(), "installed")
        det_toolbar.set_content(self._stack)
        split.set_content(Adw.NavigationPage.new(det_toolbar, "Contenido"))

        sb_list.connect("row-selected", self._on_nav_selected)
        sb_list.select_row(sb_list.get_row_at_index(0))

        self._modal_overlay = InlineModalOverlay(split)
        self._toast_overlay.set_child(self._modal_overlay)
        self.set_content(self._toast_overlay)

        self.connect("close-request", self._on_close_request)

    def _apply_store_css(self) -> None:
        display = Gdk.Display.get_default()
        if display is None:
            return
        css = _build_store_css(self.theme_manager)
        self._store_css_provider.load_from_string(css)
        Gtk.StyleContext.add_provider_for_display(
            display,
            self._store_css_provider,
            Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION + 2,
        )

    def _toast(self, message: str, timeout: int = 3) -> None:
        toast = Adw.Toast.new(message)
        toast.set_timeout(timeout)
        self._toast_overlay.add_toast(toast)

    def _cleanup_previews(self) -> None:
        for host in self._active_yuck_hosts:
            try:
                host.destroy_host()
            except Exception:
                pass
        self._active_yuck_hosts.clear()
        for tid in self._active_timers:
            try:
                GLib.source_remove(tid)
            except Exception:
                pass
        self._active_timers.clear()

    def _on_close_request(self, *_args) -> bool:
        self._cleanup_previews()
        return False

    def present_inline_modal(self, card: Gtk.Widget, max_width: int = 620):
        return self._modal_overlay.present_modal(card, max_width=max_width)

    def _close_modal(self) -> None:
        self._cleanup_previews()
        self._modal_overlay.close_top()

    def _switch_to_section(self, sid: str) -> None:
        for idx, sec in enumerate(self._sections):
            if sec[0] == sid:
                row = self._sb_list.get_row_at_index(idx)
                if row is not None:
                    self._sb_list.select_row(row)
                break

    def _on_nav_selected(self, _lb: Gtk.ListBox, row: Gtk.ListBoxRow | None) -> None:
        if row is None:
            return
        idx = row.get_index()
        if 0 <= idx < len(self._sections):
            sid, title, sub, _, _ = self._sections[idx]
            self._det_title.set_title(title)
            self._det_title.set_subtitle(sub)
            self._stack.set_visible_child_name(sid)
            if sid == "installed":
                self._rebuild_installed_page()
            elif sid == "discover":
                self._rebuild_discover_page()

    def _refresh_all_views(self) -> None:
        self._rebuild_discover_page()
        self._rebuild_themes_grid()
        self._rebuild_widget_collections_grid()
        self._rebuild_widgets_grid()
        self._rebuild_installed_page()

    @staticmethod
    def _wrap_scrolled(content: Gtk.Widget) -> Gtk.ScrolledWindow:
        sw = Gtk.ScrolledWindow()
        sw.set_policy(Gtk.PolicyType.NEVER, Gtk.PolicyType.AUTOMATIC)
        sw.set_vexpand(True)
        sw.set_hexpand(True)
        clamp = Adw.Clamp()
        clamp.set_maximum_size(1060)
        clamp.set_tightening_threshold(700)
        clamp.set_child(content)
        sw.set_child(clamp)
        return sw

    @staticmethod
    def _make_section_header(title: str, subtitle: str, action_label: str = "", on_action: Callable | None = None) -> Gtk.Box:
        row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=12)
        left = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=2, hexpand=True)
        t = Gtk.Label(label=title, xalign=0)
        t.add_css_class("store-section-title")
        s = Gtk.Label(label=subtitle, xalign=0, wrap=True)
        s.add_css_class("store-section-sub")
        left.append(t)
        left.append(s)
        row.append(left)
        if action_label and on_action is not None:
            btn = Gtk.Button(label=action_label)
            btn.add_css_class("flat")
            btn.add_css_class("pill")
            btn.set_valign(Gtk.Align.CENTER)
            btn.connect("clicked", lambda _b: on_action())
            row.append(btn)
        return row

    @staticmethod
    def _make_palette_dots(palette: tuple[str, ...]) -> Gtk.Box:
        box = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=5)
        for hx in palette[:4]:
            dot = Gtk.DrawingArea()
            dot.set_content_width(14)
            dot.set_content_height(14)
            dot.add_css_class("store-swatch")
            r, g, b = _hex_rgb(hx)

            def _draw(_a, cr, w, h, rr=r, gg=g, bb=b):
                cr.arc(w / 2, h / 2, min(w, h) / 2 - 1, 0, 2 * math.pi)
                cr.set_source_rgb(rr, gg, bb)
                cr.fill()

            dot.set_draw_func(_draw)
            box.append(dot)
        return box

    # ------------------------------------------------------------------
    # Page 1: Discover (Storefront Home)
    # ------------------------------------------------------------------

    def _build_discover_page(self) -> Gtk.Widget:
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=22)
        box.set_margin_top(18)
        box.set_margin_bottom(28)
        box.set_margin_start(22)
        box.set_margin_end(22)
        self._discover_box = box
        self._rebuild_discover_page()
        return self._wrap_scrolled(box)

    def _rebuild_discover_page(self) -> None:
        if self._discover_box is None:
            return
        while (ch := self._discover_box.get_first_child()) is not None:
            self._discover_box.remove(ch)

        # --- Hero Banner ---
        hero_theme = CURATED_THEMES[2]  # Catppuccin Mocha featured showcase
        hero = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=22)
        hero.add_css_class("store-hero")

        hero_left = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=10, hexpand=True, valign=Gtk.Align.CENTER)
        eyebrow = Gtk.Label(label="DESTACADO DE LA SEMANA", xalign=0)
        eyebrow.add_css_class("store-badge")
        eyebrow.set_halign(Gtk.Align.START)
        hero_title = Gtk.Label(label="Personaliza tu Turing OS al instante", xalign=0, wrap=True)
        hero_title.add_css_class("title-1")
        hero_desc = Gtk.Label(
            label="Explora temas visuales con vista previa real, previsualiza widgets Eww en vivo antes de descargarlos y arrástralos directo al escritorio.",
            xalign=0,
            wrap=True,
        )
        hero_desc.add_css_class("dim-label")

        hero_actions = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=10)
        hero_actions.set_margin_top(6)
        b_themes = Gtk.Button(label="Explorar temas")
        b_themes.add_css_class("suggested-action")
        b_themes.add_css_class("pill")
        b_themes.connect("clicked", lambda _b: self._switch_to_section("themes"))
        b_widgets = Gtk.Button(label="Previsualizar widgets")
        b_widgets.add_css_class("pill")
        b_widgets.connect("clicked", lambda _b: self._switch_to_section("widgets"))
        hero_actions.append(b_themes)
        hero_actions.append(b_widgets)

        hero_left.append(eyebrow)
        hero_left.append(hero_title)
        hero_left.append(hero_desc)
        hero_left.append(hero_actions)
        hero.append(hero_left)

        hero_preview = ThemeMockupPreview(hero_theme, width=290, height=168)
        hero_preview.set_hexpand(False)
        hero_preview.set_valign(Gtk.Align.CENTER)
        hero.append(hero_preview)
        self._discover_box.append(hero)

        # --- Featured Themes ---
        self._discover_box.append(
            self._make_section_header(
                "Temas destacados",
                "Estilos listos para aplicar con paleta y bordes adaptados a Hyprland",
                action_label="Ver todos",
                on_action=lambda: self._switch_to_section("themes"),
            )
        )
        t_flow = Gtk.FlowBox()
        t_flow.set_selection_mode(Gtk.SelectionMode.NONE)
        t_flow.set_max_children_per_line(3)
        t_flow.set_min_children_per_line(2)
        t_flow.set_column_spacing(14)
        t_flow.set_row_spacing(14)
        t_flow.set_homogeneous(True)
        active_style = current_visual_style()
        for item in [t for t in CURATED_THEMES if t.featured][:3]:
            t_flow.insert(self._build_theme_card(item, active_style), -1)
        self._discover_box.append(t_flow)

        # --- Featured Widget Collections ---
        self._discover_box.append(
            self._make_section_header(
                "Colecciones de widgets Eww",
                "Previsualiza en vivo, descarga la carpeta completa o elige widgets individuales",
                action_label="Ver todos",
                on_action=lambda: self._switch_to_section("widgets"),
            )
        )
        w_flow = Gtk.FlowBox()
        w_flow.set_selection_mode(Gtk.SelectionMode.NONE)
        w_flow.set_max_children_per_line(3)
        w_flow.set_min_children_per_line(2)
        w_flow.set_column_spacing(14)
        w_flow.set_row_spacing(14)
        w_flow.set_homogeneous(True)
        for col in WIDGET_COLLECTIONS:
            w_flow.insert(self._build_collection_card(col), -1)
        self._discover_box.append(w_flow)

        # --- GitHub Community Banner ---
        gh_card = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=16)
        gh_card.add_css_class("store-card")
        gh_card.set_margin_top(4)
        gh_inner = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=14, hexpand=True)
        gh_inner.set_margin_top(14)
        gh_inner.set_margin_bottom(14)
        gh_inner.set_margin_start(16)
        gh_inner.set_margin_end(16)
        gh_inner.append(create_category_badge("system-search-symbolic", "secondary", size=42))
        gh_txt = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=2, hexpand=True, valign=Gtk.Align.CENTER)
        gt1 = Gtk.Label(label="¿Buscas más widgets en GitHub?", xalign=0)
        gt1.add_css_class("heading")
        gt2 = Gtk.Label(
            label="Busca cualquier repositorio Eww, mira sus capturas del README, previsualiza sus .yuck y descárgalos con 1 clic.",
            xalign=0,
            wrap=True,
        )
        gt2.add_css_class("caption")
        gt2.add_css_class("dim-label")
        gh_txt.append(gt1)
        gh_txt.append(gt2)
        gh_inner.append(gh_txt)
        gh_btn = Gtk.Button(label="Explorar GitHub")
        gh_btn.add_css_class("pill")
        gh_btn.set_valign(Gtk.Align.CENTER)
        gh_btn.connect("clicked", lambda _b: self._switch_to_section("github"))
        gh_inner.append(gh_btn)
        gh_card.append(gh_inner)
        self._discover_box.append(gh_card)

    # ------------------------------------------------------------------
    # Page 2: Themes Store
    # ------------------------------------------------------------------

    def _build_themes_page(self) -> Gtk.Widget:
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=16)
        box.set_margin_top(16)
        box.set_margin_bottom(28)
        box.set_margin_start(22)
        box.set_margin_end(22)

        # Search + Filter bar
        top = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=10)
        search = Gtk.SearchEntry()
        search.set_placeholder_text("Buscar temas por nombre, autor o etiqueta…")
        search.set_hexpand(True)
        search.connect("search-changed", lambda e: self._set_theme_query(e.get_text()))
        top.append(search)
        box.append(top)

        chips_row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        for cat in ("Todos", "Oficial", "Oscuro", "Minimal", "Neón", "Elegante", "Retro", "Importado"):
            btn = Gtk.Button(label=cat)
            btn.add_css_class("store-chip")
            if cat == self._theme_filter:
                btn.add_css_class("store-chip-active")
            btn.connect("clicked", lambda _b, c=cat: self._set_theme_filter(c))
            self._theme_chip_btns[cat] = btn
            chips_row.append(btn)
        sw_chips = Gtk.ScrolledWindow()
        sw_chips.set_policy(Gtk.PolicyType.AUTOMATIC, Gtk.PolicyType.NEVER)
        sw_chips.set_child(chips_row)
        box.append(sw_chips)

        flow = Gtk.FlowBox()
        flow.set_selection_mode(Gtk.SelectionMode.NONE)
        flow.set_max_children_per_line(3)
        flow.set_min_children_per_line(2)
        flow.set_column_spacing(14)
        flow.set_row_spacing(14)
        flow.set_homogeneous(True)
        self._themes_flow = flow
        box.append(flow)

        self._rebuild_themes_grid()
        return self._wrap_scrolled(box)

    def _set_theme_filter(self, cat: str) -> None:
        self._theme_filter = cat
        for k, btn in self._theme_chip_btns.items():
            if k == cat:
                btn.add_css_class("store-chip-active")
            else:
                btn.remove_css_class("store-chip-active")
        self._rebuild_themes_grid()

    def _set_theme_query(self, q: str) -> None:
        self._theme_query = q.strip().lower()
        self._rebuild_themes_grid()

    def _rebuild_themes_grid(self) -> None:
        if self._themes_flow is None:
            return
        while (ch := self._themes_flow.get_first_child()) is not None:
            self._themes_flow.remove(ch)

        active_style = current_visual_style()
        q = self._theme_query
        for item in get_all_themes():
            if self._theme_filter != "Todos" and item.category != self._theme_filter:
                continue
            if q and q not in f"{item.name} {item.author} {item.summary} {' '.join(item.tags)}".lower():
                continue
            self._themes_flow.insert(self._build_theme_card(item, active_style), -1)

    def _build_theme_card(self, item: ThemeCatalogItem, active_style: str) -> Gtk.Widget:
        is_active = active_style == item.id
        installed = is_theme_installed(item.id)

        card = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=0)
        card.add_css_class("store-card")

        # Visual preview (either pack screenshot or Cairo desktop mockup)
        prev_wrap = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
        prev_wrap.set_margin_top(10)
        prev_wrap.set_margin_start(10)
        prev_wrap.set_margin_end(10)
        if item.preview_path is not None and item.preview_path.is_file():
            pic = Gtk.Picture.new_for_filename(str(item.preview_path))
            pic.set_can_shrink(True)
            pic.set_content_fit(Gtk.ContentFit.COVER)
            pic.set_size_request(240, 140)
            pic.add_css_class("rounded")
            prev_wrap.append(pic)
        else:
            prev_wrap.append(ThemeMockupPreview(item, width=240, height=140))

        # Make preview clickable to open detail sheet
        click = Gtk.GestureClick()
        click.connect("released", lambda *_a, it=item: self._open_theme_modal(it))
        prev_wrap.add_controller(click)
        card.append(prev_wrap)

        body = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6)
        body.set_margin_top(10)
        body.set_margin_bottom(12)
        body.set_margin_start(14)
        body.set_margin_end(14)

        hdr = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=6)
        title = Gtk.Label(label=item.name, xalign=0, hexpand=True, ellipsize=Pango.EllipsizeMode.END)
        title.add_css_class("heading")
        hdr.append(title)
        if is_active:
            b = Gtk.Label(label="Activo")
            b.add_css_class("store-badge-ok")
            hdr.append(b)
        elif installed and not item.builtin:
            b = Gtk.Label(label="Instalado")
            b.add_css_class("store-badge")
            hdr.append(b)
        body.append(hdr)

        sub = Gtk.Label(label=item.summary, xalign=0, wrap=True, lines=2, ellipsize=Pango.EllipsizeMode.END)
        sub.add_css_class("caption")
        sub.add_css_class("dim-label")
        body.append(sub)

        footer = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        footer.set_margin_top(4)
        footer.append(self._make_palette_dots(item.palette))
        spacer = Gtk.Box(hexpand=True)
        footer.append(spacer)

        det_btn = Gtk.Button(label="Vista previa")
        det_btn.add_css_class("flat")
        det_btn.add_css_class("pill")
        det_btn.connect("clicked", lambda _b, it=item: self._open_theme_modal(it))
        footer.append(det_btn)

        act_btn = Gtk.Button(label="Activo" if is_active else ("Aplicar" if installed else "Obtener"))
        act_btn.add_css_class("pill")
        if is_active:
            act_btn.set_sensitive(False)
        else:
            act_btn.add_css_class("suggested-action")
            act_btn.connect("clicked", lambda _b, it=item: self._on_apply_theme(it))
        footer.append(act_btn)

        body.append(footer)
        card.append(body)
        return card

    def _on_apply_theme(self, item: ThemeCatalogItem) -> None:
        apply_theme_item(item, theme_manager=self.theme_manager)
        self._toast(f"Tema «{item.name}» aplicado")
        self._refresh_all_views()

    def _open_theme_modal(self, item: ThemeCatalogItem) -> None:
        is_active = current_visual_style() == item.id
        installed = is_theme_installed(item.id)

        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=14)
        box.set_margin_top(18)
        box.set_margin_bottom(18)
        box.set_margin_start(20)
        box.set_margin_end(20)

        hdr = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        t_lbl = Gtk.Label(label=item.name, xalign=0, hexpand=True)
        t_lbl.add_css_class("title-2")
        close_btn = Gtk.Button.new_from_icon_name("window-close-symbolic")
        close_btn.add_css_class("flat")
        close_btn.add_css_class("circular")
        close_btn.connect("clicked", lambda _b: self._close_modal())
        hdr.append(t_lbl)
        hdr.append(close_btn)
        box.append(hdr)

        if item.preview_path is not None and item.preview_path.is_file():
            pic = Gtk.Picture.new_for_filename(str(item.preview_path))
            pic.set_can_shrink(True)
            pic.set_content_fit(Gtk.ContentFit.COVER)
            pic.set_size_request(520, 230)
            pic.add_css_class("rounded")
            box.append(pic)
        else:
            box.append(ThemeMockupPreview(item, width=520, height=220))

        meta_row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=10)
        meta = Gtk.Label(label=f"Por {item.author} · Categoría: {item.category}", xalign=0, hexpand=True)
        meta.add_css_class("caption")
        meta.add_css_class("dim-label")
        meta_row.append(meta)
        meta_row.append(self._make_palette_dots(item.palette))
        box.append(meta_row)

        if item.tags:
            tags_box = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=6)
            for tag in item.tags:
                tl = Gtk.Label(label=tag)
                tl.add_css_class("store-badge")
                tags_box.append(tl)
            box.append(tags_box)

        desc = Gtk.Label(label=item.description, xalign=0, wrap=True)
        box.append(desc)

        actions = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8, halign=Gtk.Align.END)
        if installed and not item.builtin:
            rm_btn = Gtk.Button(label="Desinstalar")
            rm_btn.add_css_class("destructive-action")
            rm_btn.add_css_class("pill")
            rm_btn.connect(
                "clicked",
                lambda _b: (
                    remove_theme_item(item.id, theme_manager=self.theme_manager),
                    self._toast(f"Tema «{item.name}» desinstalado"),
                    self._close_modal(),
                    self._refresh_all_views(),
                ),
            )
            actions.append(rm_btn)

        if not installed and not item.builtin:
            dl_btn = Gtk.Button(label="Solo descargar")
            dl_btn.add_css_class("pill")
            dl_btn.connect(
                "clicked",
                lambda _b: (
                    install_curated_theme(item),
                    self._toast(f"Tema «{item.name}» descargado"),
                    self._close_modal(),
                    self._refresh_all_views(),
                ),
            )
            actions.append(dl_btn)

        apply_btn = Gtk.Button(label="Activo actualmente" if is_active else ("Aplicar tema" if installed else "Descargar y aplicar"))
        apply_btn.add_css_class("pill")
        if is_active:
            apply_btn.set_sensitive(False)
        else:
            apply_btn.add_css_class("suggested-action")
            apply_btn.connect("clicked", lambda _b: (self._on_apply_theme(item), self._close_modal()))
        actions.append(apply_btn)
        box.append(actions)

        self.present_inline_modal(box, max_width=580)

    def _prompt_import_theme(self) -> None:
        dlg = Gtk.FileDialog()
        dlg.set_title("Importar paquete .turing-theme o .zip")
        flt = Gtk.FileFilter()
        flt.set_name("Temas Turing (.turing-theme, .zip)")
        flt.add_pattern("*.turing-theme")
        flt.add_pattern("*.zip")
        filters = Gio.ListStore.new(Gtk.FileFilter)
        filters.append(flt)
        dlg.set_filters(filters)

        def _on_done(dialog: Gtk.FileDialog, result: Gio.AsyncResult) -> None:
            try:
                gfile = dialog.open_finish(result)
            except Exception:
                return
            if gfile is None or not gfile.get_path():
                return
            try:
                pack = import_theme_archive(Path(gfile.get_path()))
                self._toast(f"Tema «{pack.name}» importado correctamente")
                self._refresh_all_views()
            except Exception as exc:
                self._toast(f"Error al importar: {exc}", timeout=5)

        dlg.open(self, None, _on_done)

    # ------------------------------------------------------------------
    # Page 3: Widgets Store (Collections + Live Preview + Download + Drag)
    # ------------------------------------------------------------------

    def _build_widgets_page(self) -> Gtk.Widget:
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=18)
        box.set_margin_top(16)
        box.set_margin_bottom(28)
        box.set_margin_start(22)
        box.set_margin_end(22)

        # Search + Category chips
        search = Gtk.SearchEntry()
        search.set_placeholder_text("Buscar widgets (reloj, clima, pomodoro, nord, arin…)")
        search.connect("search-changed", lambda e: self._set_widget_query(e.get_text()))
        box.append(search)

        chips_row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        for cat in ("Todos", "Reloj y Sistema", "Productividad", "Multimedia", "Comunidad"):
            btn = Gtk.Button(label=cat)
            btn.add_css_class("store-chip")
            if cat == self._widget_filter:
                btn.add_css_class("store-chip-active")
            btn.connect("clicked", lambda _b, c=cat: self._set_widget_filter(c))
            self._widget_chip_btns[cat] = btn
            chips_row.append(btn)
        sw_chips = Gtk.ScrolledWindow()
        sw_chips.set_policy(Gtk.PolicyType.AUTOMATIC, Gtk.PolicyType.NEVER)
        sw_chips.set_child(chips_row)
        box.append(sw_chips)

        # Collections section
        box.append(
            self._make_section_header(
                "Colecciones completas",
                "Haz clic en una colección para ver capturas, previsualizar sus widgets y descargarla",
            )
        )
        col_flow = Gtk.FlowBox()
        col_flow.set_selection_mode(Gtk.SelectionMode.NONE)
        col_flow.set_max_children_per_line(3)
        col_flow.set_min_children_per_line(2)
        col_flow.set_column_spacing(14)
        col_flow.set_row_spacing(14)
        col_flow.set_homogeneous(True)
        self._widget_collections_flow = col_flow
        box.append(col_flow)

        # Individual widgets section
        box.append(
            self._make_section_header(
                "Catálogo de widgets",
                "Previsualiza en vivo antes de descargar, o arrastra cualquier tarjeta hacia el escritorio",
            )
        )
        w_flow = Gtk.FlowBox()
        w_flow.set_selection_mode(Gtk.SelectionMode.NONE)
        w_flow.set_max_children_per_line(3)
        w_flow.set_min_children_per_line(2)
        w_flow.set_column_spacing(14)
        w_flow.set_row_spacing(14)
        w_flow.set_homogeneous(True)
        self._widgets_flow = w_flow
        box.append(w_flow)

        self._rebuild_widget_collections_grid()
        self._rebuild_widgets_grid()
        return self._wrap_scrolled(box)

    def _set_widget_filter(self, cat: str) -> None:
        self._widget_filter = cat
        for k, btn in self._widget_chip_btns.items():
            if k == cat:
                btn.add_css_class("store-chip-active")
            else:
                btn.remove_css_class("store-chip-active")
        self._rebuild_widgets_grid()

    def _set_widget_query(self, q: str) -> None:
        self._widget_query = q.strip().lower()
        self._rebuild_widget_collections_grid()
        self._rebuild_widgets_grid()

    def _rebuild_widget_collections_grid(self) -> None:
        if self._widget_collections_flow is None:
            return
        while (ch := self._widget_collections_flow.get_first_child()) is not None:
            self._widget_collections_flow.remove(ch)

        q = self._widget_query
        for col in WIDGET_COLLECTIONS:
            if q and q not in f"{col.name} {col.author} {col.summary} {' '.join(w.name for w in col.widgets)}".lower():
                continue
            self._widget_collections_flow.insert(self._build_collection_card(col), -1)

    def _build_collection_card(self, col: WidgetCollection) -> Gtk.Widget:
        total = len(col.widgets)
        inst_cnt = installed_count_in_collection(col)
        all_inst = is_collection_installed(col)

        card = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=0)
        card.add_css_class("store-card")

        # Preview image or custom Cairo preview
        prev_wrap = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
        prev_wrap.set_margin_top(10)
        prev_wrap.set_margin_start(10)
        prev_wrap.set_margin_end(10)
        pic_path = find_collection_preview(col.preview_hint)
        if pic_path is not None:
            pic = Gtk.Picture.new_for_filename(str(pic_path))
            pic.set_can_shrink(True)
            pic.set_content_fit(Gtk.ContentFit.COVER)
            pic.set_size_request(240, 128)
            pic.add_css_class("rounded")
            prev_wrap.append(pic)
        else:
            first_w = col.widgets[0]
            prev_wrap.append(WidgetVisualPreview(first_w.id, first_w.preview_palette, width=240, height=128))

        click = Gtk.GestureClick()
        click.connect("released", lambda *_a, c=col: self._open_collection_modal(c))
        prev_wrap.add_controller(click)
        card.append(prev_wrap)

        body = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6)
        body.set_margin_top(10)
        body.set_margin_bottom(12)
        body.set_margin_start(14)
        body.set_margin_end(14)

        hdr = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=6)
        t = Gtk.Label(label=col.name, xalign=0, hexpand=True, ellipsize=Pango.EllipsizeMode.END)
        t.add_css_class("heading")
        hdr.append(t)
        cnt_lbl = Gtk.Label(label="1 widget" if total == 1 else f"{total} widgets")
        cnt_lbl.add_css_class("store-badge-ok" if all_inst else "store-badge")
        hdr.append(cnt_lbl)
        body.append(hdr)

        sub = Gtk.Label(label=f"{col.summary} · {col.author}", xalign=0, wrap=True, lines=2, ellipsize=Pango.EllipsizeMode.END)
        sub.add_css_class("caption")
        sub.add_css_class("dim-label")
        body.append(sub)

        footer = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        footer.set_margin_top(4)
        prev_btn = Gtk.Button(label="Previsualizar")
        prev_btn.add_css_class("flat")
        prev_btn.add_css_class("pill")
        prev_btn.connect("clicked", lambda _b, c=col: self._open_collection_modal(c))
        footer.append(prev_btn)
        footer.append(Gtk.Box(hexpand=True))

        if all_inst:
            btn = Gtk.Button(label="Instalada ✓")
            btn.add_css_class("pill")
            btn.connect("clicked", lambda _b, c=col: self._open_collection_modal(c))
        else:
            lbl = "Completar" if inst_cnt > 0 else "Descargar"
            btn = Gtk.Button(label=lbl)
            btn.add_css_class("suggested-action")
            btn.add_css_class("pill")
            btn.connect("clicked", lambda _b, c=col: self._on_download_collection(c))
        footer.append(btn)
        body.append(footer)
        card.append(body)
        return card

    def _on_download_collection(self, col: WidgetCollection) -> None:
        cnt = install_collection(col)
        if cnt > 0:
            self._toast(f"Colección «{col.name}» descargada ({cnt} widgets listos)")
        else:
            self._toast(f"No se pudo descargar «{col.name}»")
        self._refresh_all_views()

    def _rebuild_widgets_grid(self) -> None:
        if self._widgets_flow is None:
            return
        while (ch := self._widgets_flow.get_first_child()) is not None:
            self._widgets_flow.remove(ch)

        q = self._widget_query
        entries: list[tuple[WidgetSpec, WidgetCollection | None, bool]] = []
        for bw in BUILTIN_WIDGETS:
            entries.append((bw, None, True))
        for col in WIDGET_COLLECTIONS:
            for w in col.widgets:
                entries.append((w, col, False))

        for spec, col, is_builtin in entries:
            if self._widget_filter != "Todos" and spec.category != self._widget_filter:
                continue
            hay = f"{spec.name} {spec.summary} {spec.category} {col.name if col else 'turing'}".lower()
            if q and q not in hay:
                continue
            self._widgets_flow.insert(self._build_widget_card(spec, col, is_builtin), -1)

    def _build_widget_card(self, spec: WidgetSpec, col: WidgetCollection | None, is_builtin: bool) -> Gtk.Widget:
        installed = True if is_builtin else is_widget_installed(spec.id)
        kind = spec.id if is_builtin else f"pack:{spec.id}"

        card = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=0)
        card.add_css_class("store-card")

        prev_wrap = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
        prev_wrap.set_margin_top(10)
        prev_wrap.set_margin_start(10)
        prev_wrap.set_margin_end(10)
        prev_wrap.append(WidgetVisualPreview(spec.id, spec.preview_palette, width=220, height=104))
        click = Gtk.GestureClick()
        click.connect("released", lambda *_a, s=spec, c=col, b=is_builtin: self._open_widget_preview_modal(s, c, b))
        prev_wrap.add_controller(click)
        card.append(prev_wrap)

        body = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=5)
        body.set_margin_top(8)
        body.set_margin_bottom(10)
        body.set_margin_start(12)
        body.set_margin_end(12)

        hdr = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=6)
        t = Gtk.Label(label=spec.name, xalign=0, hexpand=True, ellipsize=Pango.EllipsizeMode.END)
        t.add_css_class("heading")
        hdr.append(t)
        badge = Gtk.Label(label="Nativo" if is_builtin else ("Instalado" if installed else f"{spec.default_span[0]}×{spec.default_span[1]}"))
        badge.add_css_class("store-badge-ok" if installed else "store-badge")
        hdr.append(badge)
        body.append(hdr)

        sub = Gtk.Label(label=spec.summary, xalign=0, wrap=True, lines=2, ellipsize=Pango.EllipsizeMode.END)
        sub.add_css_class("caption")
        sub.add_css_class("dim-label")
        body.append(sub)

        footer = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=6)
        footer.set_margin_top(4)

        prev_btn = Gtk.Button(label="Previsualizar")
        prev_btn.add_css_class("flat")
        prev_btn.add_css_class("pill")
        prev_btn.connect("clicked", lambda _b, s=spec, c=col, b=is_builtin: self._open_widget_preview_modal(s, c, b))
        footer.append(prev_btn)
        footer.append(Gtk.Box(hexpand=True))

        if not installed and col is not None:
            dl_btn = Gtk.Button(label="Descargar")
            dl_btn.add_css_class("suggested-action")
            dl_btn.add_css_class("pill")
            dl_btn.connect("clicked", lambda _b, c=col, s=spec: self._on_download_single_widget(c, s))
            footer.append(dl_btn)
        else:
            add_btn = Gtk.Button(label="Añadir")
            add_btn.add_css_class("pill")
            add_btn.connect(
                "clicked",
                lambda _b, k=kind, s=spec, c=col: self._on_add_to_desktop(k, s, c),
            )
            footer.append(add_btn)

        body.append(footer)
        card.append(body)
        _attach_widget_drag(card, f"turing-widget:{kind}")
        return card

    def _on_download_single_widget(self, col: WidgetCollection, spec: WidgetSpec) -> None:
        if install_single_curated_widget(col, spec):
            self._toast(f"Widget «{spec.name}» descargado e instalado")
        else:
            self._toast(f"No se pudo descargar «{spec.name}»")
        self._refresh_all_views()

    def _on_add_to_desktop(self, kind: str, spec: WidgetSpec, col: WidgetCollection | None) -> None:
        if col is not None and not is_widget_installed(spec.id):
            install_single_curated_widget(col, spec)
            self._refresh_all_views()
        wid = add_widget_to_desktop(kind, spec.default_span, custom_chrome=spec.custom_chrome)
        if wid is None:
            self._toast("No hay espacio libre en la cuadrícula del escritorio", timeout=4)
        else:
            self._toast(f"«{spec.name}» añadido al escritorio")

    # ------------------------------------------------------------------
    # Live Widget Preview Modal (Works BEFORE downloading!)
    # ------------------------------------------------------------------

    def _open_widget_preview_modal(
        self,
        spec: WidgetSpec,
        col: WidgetCollection | None,
        is_builtin: bool,
        custom_dir: Path | None = None,
    ) -> None:
        installed = True if is_builtin else is_widget_installed(spec.id)
        kind = spec.id if is_builtin else f"pack:{spec.id}"

        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=12)
        box.set_margin_top(18)
        box.set_margin_bottom(18)
        box.set_margin_start(20)
        box.set_margin_end(20)

        # Header
        hdr = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        t_lbl = Gtk.Label(label=f"Vista previa · {spec.name}", xalign=0, hexpand=True)
        t_lbl.add_css_class("title-3")
        close_btn = Gtk.Button.new_from_icon_name("window-close-symbolic")
        close_btn.add_css_class("flat")
        close_btn.add_css_class("circular")
        close_btn.connect("clicked", lambda _b: self._close_modal())
        hdr.append(t_lbl)
        hdr.append(close_btn)
        box.append(hdr)

        # Style mode switcher for preview stage
        mode_row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        mode_lbl = Gtk.Label(label="Fondo de vista previa:", xalign=0, hexpand=True)
        mode_lbl.add_css_class("caption")
        mode_lbl.add_css_class("dim-label")
        mode_row.append(mode_lbl)

        stage = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, halign=Gtk.Align.FILL, valign=Gtk.Align.CENTER)
        stage.add_css_class("store-preview-stage")

        widget_frame = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, halign=Gtk.Align.CENTER, valign=Gtk.Align.CENTER)
        widget_frame.add_css_class("store-preview-widget-box")
        widget_frame.add_css_class("store-preview-mode-original" if spec.custom_chrome else "store-preview-mode-system")
        widget_frame.set_size_request(340, 110)

        mode_btns: dict[str, Gtk.Button] = {}
        modes = [("original", "Original"), ("system", "Sistema"), ("glass", "Liquid Glass")]
        initial_mode = "original" if spec.custom_chrome else "system"

        def _set_stage_mode(m: str) -> None:
            for key, b in mode_btns.items():
                widget_frame.remove_css_class(f"store-preview-mode-{key}")
                b.remove_css_class("store-chip-active")
            widget_frame.add_css_class(f"store-preview-mode-{m}")
            mode_btns[m].add_css_class("store-chip-active")

        for mkey, mlbl in modes:
            mb = Gtk.Button(label=mlbl)
            mb.add_css_class("store-chip")
            if mkey == initial_mode:
                mb.add_css_class("store-chip-active")
            mb.connect("clicked", lambda _b, mk=mkey: _set_stage_mode(mk))
            mode_btns[mkey] = mb
            mode_row.append(mb)
        box.append(mode_row)

        # Populate live widget inside widget_frame
        yuck_code_text = ""
        pack_dir = custom_dir if custom_dir is not None else (None if is_builtin else stage_curated_widget_for_preview(spec.id))

        if is_builtin:
            self._mount_builtin_live_preview(spec.id, widget_frame)
        elif pack_dir is not None:
            pack = _load_pack(pack_dir)
            if pack is not None and pack.kind == "eww_yuck" and pack.yuck_path is not None:
                try:
                    yuck_code_text = pack.yuck_path.read_text(encoding="utf-8", errors="ignore")
                    host = YuckWidgetHost(pack.yuck_path, entry_widget=pack.entry_widget, pack_dir=pack.path)
                    self._active_yuck_hosts.append(host)
                    widget_frame.append(host)
                except Exception as exc:
                    widget_frame.append(WidgetVisualPreview(spec.id, spec.preview_palette, width=320, height=120))
                    err = Gtk.Label(label=f"Vista gráfica ({exc})", xalign=0.5)
                    err.add_css_class("caption")
                    err.add_css_class("dim-label")
                    widget_frame.append(err)
            elif pack is not None and pack.kind == "waybar_json":
                loading = Gtk.Label(label="Cargando vista previa en vivo…")
                loading.add_css_class("dim-label")
                widget_frame.append(loading)

                def _run_wb() -> None:
                    res = run_widget_pack(pack, timeout_sec=6.0)
                    GLib.idle_add(self._populate_waybar_preview, widget_frame, spec.name, res)

                threading.Thread(target=_run_wb, daemon=True).start()
            else:
                widget_frame.append(WidgetVisualPreview(spec.id, spec.preview_palette, width=320, height=120))
        else:
            widget_frame.append(WidgetVisualPreview(spec.id, spec.preview_palette, width=320, height=120))

        stage.append(widget_frame)
        _attach_widget_drag(stage, f"turing-widget:{kind}")
        box.append(stage)

        # Metadata & description
        source_lbl = f"Colección: {col.name} ({col.author})" if col else "Incluido en Turing OS"
        meta = Gtk.Label(label=f"{source_lbl} · Tamaño sugerido: {spec.default_span[0]}×{spec.default_span[1]} · Arrastrable al escritorio", xalign=0, wrap=True)
        meta.add_css_class("caption")
        meta.add_css_class("dim-label")
        box.append(meta)
        box.append(Gtk.Label(label=spec.summary, xalign=0, wrap=True))

        # Optional collapsible .yuck source viewer
        if yuck_code_text:
            exp = Gtk.Expander(label="Ver código Eww (.yuck)")
            sw_code = Gtk.ScrolledWindow()
            sw_code.set_policy(Gtk.PolicyType.AUTOMATIC, Gtk.PolicyType.AUTOMATIC)
            sw_code.set_max_content_height(150)
            sw_code.set_propagate_natural_height(True)
            tv = Gtk.TextView()
            tv.set_editable(False)
            tv.set_monospace(True)
            tv.add_css_class("store-code-view")
            tv.get_buffer().set_text(yuck_code_text[:4000])
            sw_code.set_child(tv)
            exp.set_child(sw_code)
            box.append(exp)

        # Action bar
        actions = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8, halign=Gtk.Align.END)
        if not installed and col is not None:
            dl_btn = Gtk.Button(label="Descargar widget")
            dl_btn.add_css_class("suggested-action")
            dl_btn.add_css_class("pill")
            dl_btn.connect(
                "clicked",
                lambda _b: (self._on_download_single_widget(col, spec), self._close_modal()),
            )
            actions.append(dl_btn)

        add_btn = Gtk.Button(label="Añadir al escritorio")
        add_btn.add_css_class("pill")
        if installed:
            add_btn.add_css_class("suggested-action")
        add_btn.connect(
            "clicked",
            lambda _b: (self._on_add_to_desktop(kind, spec, col), self._close_modal()),
        )
        actions.append(add_btn)
        box.append(actions)

        self.present_inline_modal(box, max_width=580)

    def _mount_builtin_live_preview(self, wid: str, container: Gtk.Box) -> None:
        if wid == "clock":
            lbl_time = Gtk.Label(label=datetime.datetime.now().strftime("%H:%M:%S"))
            lbl_time.add_css_class("title-1")
            lbl_date = Gtk.Label(label=datetime.datetime.now().strftime("%A, %d de %B"))
            lbl_date.add_css_class("dim-label")
            container.append(lbl_time)
            container.append(lbl_date)

            def _tick() -> bool:
                lbl_time.set_label(datetime.datetime.now().strftime("%H:%M:%S"))
                return True

            self._active_timers.append(GLib.timeout_add(1000, _tick))
        elif wid == "sysmon":
            title = Gtk.Label(label="MONITOR EN VIVO", xalign=0)
            title.add_css_class("caption")
            title.add_css_class("dim-label")
            container.append(title)
            try:
                mem_lines = Path("/proc/meminfo").read_text(encoding="utf-8").splitlines()
                mem_map = {ln.split(":")[0]: int(ln.split(":")[1].strip().split()[0]) for ln in mem_lines[:6] if ":" in ln}
                tot = mem_map.get("MemTotal", 1)
                avail = mem_map.get("MemAvailable", 0)
                used_pct = max(0.0, min(1.0, (tot - avail) / float(tot)))
            except Exception:
                used_pct = 0.42
            row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
            row.append(Gtk.Label(label="Memoria RAM", xalign=0, hexpand=True))
            row.append(Gtk.Label(label=f"{int(used_pct * 100)}%", xalign=1))
            bar = Gtk.ProgressBar()
            bar.set_fraction(used_pct)
            container.append(row)
            container.append(bar)
        else:
            container.append(WidgetVisualPreview(wid, ("#1B1826", "#C58AF9", "#F1E8FF"), width=300, height=110))

    @staticmethod
    def _populate_waybar_preview(container: Gtk.Box, name: str, res: dict[str, Any]) -> bool:
        while (ch := container.get_first_child()) is not None:
            container.remove(ch)
        t = Gtk.Label(label=name.upper(), xalign=0)
        t.add_css_class("caption")
        t.add_css_class("dim-label")
        val = Gtk.Label(label=str(res.get("text") or "—"), xalign=0, wrap=True)
        val.add_css_class("title-2")
        container.append(t)
        container.append(val)
        tip = str(res.get("tooltip") or "").strip()
        if tip:
            sub = Gtk.Label(label=tip[:180], xalign=0, wrap=True)
            sub.add_css_class("caption")
            sub.add_css_class("dim-label")
            container.append(sub)
        return False

    def _open_collection_modal(self, col: WidgetCollection) -> None:
        all_inst = is_collection_installed(col)
        n = len(col.widgets)
        cnt = "1 widget" if n == 1 else f"{n} widgets"

        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=12)
        box.set_margin_top(18)
        box.set_margin_bottom(18)
        box.set_margin_start(20)
        box.set_margin_end(20)

        hdr = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        t_lbl = Gtk.Label(label=f"{col.name} · {cnt}", xalign=0, hexpand=True)
        t_lbl.add_css_class("title-2")
        close_btn = Gtk.Button.new_from_icon_name("window-close-symbolic")
        close_btn.add_css_class("flat")
        close_btn.add_css_class("circular")
        close_btn.connect("clicked", lambda _b: self._close_modal())
        hdr.append(t_lbl)
        hdr.append(close_btn)
        box.append(hdr)

        preview = find_collection_preview(col.preview_hint)
        if preview is not None:
            pic = Gtk.Picture.new_for_filename(str(preview))
            pic.set_can_shrink(True)
            pic.set_content_fit(Gtk.ContentFit.COVER)
            pic.set_size_request(520, 210)
            pic.add_css_class("rounded")
            box.append(pic)

        meta = Gtk.Label(label=f"Autor: {col.author} · Origen: {col.repo} · Carpeta: {col.id}/", xalign=0, wrap=True)
        meta.add_css_class("caption")
        meta.add_css_class("dim-label")
        box.append(meta)
        box.append(Gtk.Label(label=col.description, xalign=0, wrap=True))

        # Per-widget list with Preview + Download buttons!
        list_lbl = Gtk.Label(label="Widgets incluidos:", xalign=0)
        list_lbl.add_css_class("heading")
        box.append(list_lbl)

        w_list = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6)
        for w in col.widgets:
            w_inst = is_widget_installed(w.id)
            row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=10)
            row.add_css_class("store-card")
            inner = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=10, hexpand=True)
            inner.set_margin_top(8)
            inner.set_margin_bottom(8)
            inner.set_margin_start(12)
            inner.set_margin_end(12)
            info = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=2, hexpand=True)
            wl1 = Gtk.Label(label=w.name, xalign=0)
            wl1.add_css_class("heading")
            wl2 = Gtk.Label(label=w.summary, xalign=0, ellipsize=Pango.EllipsizeMode.END)
            wl2.add_css_class("caption")
            wl2.add_css_class("dim-label")
            info.append(wl1)
            info.append(wl2)
            inner.append(info)

            p_btn = Gtk.Button(label="Previsualizar")
            p_btn.add_css_class("flat")
            p_btn.add_css_class("pill")
            p_btn.connect("clicked", lambda _b, ws=w, c=col: (self._close_modal(), self._open_widget_preview_modal(ws, c, False)))
            inner.append(p_btn)

            if w_inst:
                ab = Gtk.Button(label="Añadir")
                ab.add_css_class("pill")
                ab.connect("clicked", lambda _b, ws=w, c=col: self._on_add_to_desktop(f"pack:{ws.id}", ws, c))
                inner.append(ab)
            else:
                db = Gtk.Button(label="Descargar")
                db.add_css_class("suggested-action")
                db.add_css_class("pill")
                db.connect("clicked", lambda _b, ws=w, c=col: (self._on_download_single_widget(c, ws), self._close_modal()))
                inner.append(db)

            row.append(inner)
            w_list.append(row)
        box.append(w_list)

        actions = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8, halign=Gtk.Align.END)
        if all_inst:
            un_btn = Gtk.Button(label="Desinstalar carpeta")
            un_btn.add_css_class("destructive-action")
            un_btn.add_css_class("pill")
            un_btn.connect(
                "clicked",
                lambda _b: (
                    uninstall_collection(col),
                    self._toast(f"Carpeta «{col.name}» desinstalada"),
                    self._close_modal(),
                    self._refresh_all_views(),
                ),
            )
            actions.append(un_btn)
        else:
            in_btn = Gtk.Button(label=f"Descargar todo ({cnt})")
            in_btn.add_css_class("suggested-action")
            in_btn.add_css_class("pill")
            in_btn.connect("clicked", lambda _b: (self._on_download_collection(col), self._close_modal()))
            actions.append(in_btn)
        box.append(actions)

        self.present_inline_modal(box, max_width=600)

    # ------------------------------------------------------------------
    # Page 4: GitHub Eww Explorer (Screenshots + Live Preview + Download)
    # ------------------------------------------------------------------

    def _build_github_page(self) -> Gtk.Widget:
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=16)
        box.set_margin_top(16)
        box.set_margin_bottom(28)
        box.set_margin_start(22)
        box.set_margin_end(22)

        # Search row
        search_bar = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=10)
        entry = Gtk.SearchEntry()
        entry.set_placeholder_text("Buscar en GitHub o pegar usuario/repo (ej. adi1090x/widgets)")
        entry.set_text("eww hyprland")
        entry.set_hexpand(True)
        entry.connect("activate", lambda _e: self._search_repos(entry.get_text()))
        s_btn = Gtk.Button(label="Buscar")
        s_btn.add_css_class("suggested-action")
        s_btn.add_css_class("pill")
        s_btn.connect("clicked", lambda _b: self._search_repos(entry.get_text()))
        search_bar.append(entry)
        search_bar.append(s_btn)
        box.append(search_bar)

        # Quick search chips
        chips = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        for q_lbl, q_val in (
            ("Hyprland", "eww hyprland"),
            ("Dashboard", "eww dashboard"),
            ("Relojes", "eww clock"),
            ("Música", "eww music"),
            ("Barras", "eww bar"),
        ):
            cb = Gtk.Button(label=q_lbl)
            cb.add_css_class("store-chip")
            cb.connect("clicked", lambda _b, v=q_val: (entry.set_text(v), self._search_repos(v)))
            chips.append(cb)
        box.append(chips)

        status = Gtk.Label(label="Repositorios destacados de la comunidad Eww. Haz clic para ver capturas, previsualizar y descargar.", xalign=0, wrap=True)
        status.add_css_class("caption")
        status.add_css_class("dim-label")
        self._repo_status_lbl = status
        box.append(status)

        flow = Gtk.FlowBox()
        flow.set_selection_mode(Gtk.SelectionMode.NONE)
        flow.set_max_children_per_line(2)
        flow.set_min_children_per_line(1)
        flow.set_column_spacing(14)
        flow.set_row_spacing(14)
        flow.set_homogeneous(True)
        self._repos_flow = flow
        box.append(flow)

        self._rebuild_repos_grid(CURATED_REPOS)
        return self._wrap_scrolled(box)

    def _rebuild_repos_grid(self, repos: list[RepoEntry]) -> None:
        if self._repos_flow is None:
            return
        while (ch := self._repos_flow.get_first_child()) is not None:
            self._repos_flow.remove(ch)

        for entry in repos:
            card = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
            card.add_css_class("store-card")
            inner = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
            inner.set_margin_top(14)
            inner.set_margin_bottom(14)
            inner.set_margin_start(16)
            inner.set_margin_end(16)

            hdr = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
            t = Gtk.Label(label=entry.title, xalign=0, hexpand=True, ellipsize=Pango.EllipsizeMode.END)
            t.add_css_class("heading")
            hdr.append(t)
            if entry.stars:
                st = Gtk.Label(label=f"★ {entry.stars}")
                st.add_css_class("store-badge")
                hdr.append(st)
            inner.append(hdr)

            desc = Gtk.Label(label=entry.description, xalign=0, wrap=True, lines=2, ellipsize=Pango.EllipsizeMode.END)
            desc.add_css_class("caption")
            desc.add_css_class("dim-label")
            inner.append(desc)

            footer = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
            if entry.tags:
                for tg in entry.tags[:2]:
                    tl = Gtk.Label(label=tg)
                    tl.add_css_class("store-badge")
                    footer.append(tl)
            footer.append(Gtk.Box(hexpand=True))
            ver_btn = Gtk.Button(label="Previsualizar y descargar")
            ver_btn.add_css_class("suggested-action")
            ver_btn.add_css_class("pill")
            ver_btn.connect("clicked", lambda _b, e=entry: self._open_repo_modal(e))
            footer.append(ver_btn)
            inner.append(footer)

            card.append(inner)
            self._repos_flow.insert(card, -1)

    def _search_repos(self, query: str) -> None:
        if self._repo_status_lbl:
            self._repo_status_lbl.set_text(f"Buscando «{query}» en GitHub…")

        def _worker() -> None:
            repos, err = search_github_repos(query)
            GLib.idle_add(self._on_search_done, query, repos, err)

        threading.Thread(target=_worker, daemon=True).start()

    def _on_search_done(self, query: str, repos: list[RepoEntry], err: str | None) -> bool:
        if self._repo_status_lbl:
            self._repo_status_lbl.set_text(err if err else f"{len(repos)} repositorios encontrados para «{query}».")
        if repos:
            self._rebuild_repos_grid(repos)
        return False

    def _open_repo_modal(self, entry: RepoEntry) -> None:
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=12)
        box.set_margin_top(18)
        box.set_margin_bottom(18)
        box.set_margin_start(20)
        box.set_margin_end(20)

        hdr = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        t_lbl = Gtk.Label(label=entry.repo, xalign=0, hexpand=True)
        t_lbl.add_css_class("title-2")
        close_btn = Gtk.Button.new_from_icon_name("window-close-symbolic")
        close_btn.add_css_class("flat")
        close_btn.add_css_class("circular")
        close_btn.connect("clicked", lambda _b: self._close_modal())
        hdr.append(t_lbl)
        hdr.append(close_btn)
        box.append(hdr)

        box.append(Gtk.Label(label=entry.description, xalign=0, wrap=True))

        spin_row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        spinner = Gtk.Spinner()
        spinner.start()
        status_lbl = Gtk.Label(label="Analizando capturas, README y widgets .yuck…", xalign=0, wrap=True)
        status_lbl.add_css_class("caption")
        spin_row.append(spinner)
        spin_row.append(status_lbl)
        box.append(spin_row)

        live_stage = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
        live_stage.set_visible(False)
        box.append(live_stage)

        content_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=12)
        box.append(content_box)
        self.present_inline_modal(box, max_width=640)

        def _worker() -> None:
            info = inspect_github_repo(entry.repo)
            GLib.idle_add(self._populate_repo_modal, spinner, status_lbl, live_stage, content_box, info)

        threading.Thread(target=_worker, daemon=True).start()

    def _populate_repo_modal(
        self,
        spinner: Gtk.Spinner,
        status_lbl: Gtk.Label,
        live_stage: Gtk.Box,
        content_box: Gtk.Box,
        info: dict[str, Any],
    ) -> bool:
        spinner.stop()
        spinner.set_visible(False)
        previews: list[tuple[str, Path]] = info.get("previews", [])
        yuck_files: list[dict[str, Any]] = info.get("yuck_files", [])
        repo = str(info.get("repo", ""))
        n = len(yuck_files)
        fb_note = " (vía descarga directa ZIP)" if info.get("used_fallback") else ""
        status_lbl.set_text(f"{len(previews)} captura(s) · {n} archivo(s) .yuck detectado(s){fb_note}")

        if previews:
            scroll = Gtk.ScrolledWindow()
            scroll.set_policy(Gtk.PolicyType.AUTOMATIC, Gtk.PolicyType.NEVER)
            scroll.set_min_content_height(176)
            row_box = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=10)
            for name, path in previews:
                pic = Gtk.Picture.new_for_filename(str(path))
                pic.set_can_shrink(True)
                pic.set_content_fit(Gtk.ContentFit.COVER)
                pic.set_size_request(280, 166)
                pic.set_tooltip_text(name)
                pic.add_css_class("rounded")
                row_box.append(pic)
            scroll.set_child(row_box)
            content_box.append(scroll)

        if yuck_files:
            y_scroll = Gtk.ScrolledWindow()
            y_scroll.set_policy(Gtk.PolicyType.NEVER, Gtk.PolicyType.AUTOMATIC)
            y_scroll.set_max_content_height(210)
            y_scroll.set_propagate_natural_height(True)
            y_list = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6)

            for yf in yuck_files[:15]:
                row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
                row.add_css_class("store-card")
                inner = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8, hexpand=True)
                inner.set_margin_top(6)
                inner.set_margin_bottom(6)
                inner.set_margin_start(10)
                inner.set_margin_end(10)

                lbl = Gtk.Label(label=str(yf["path"]), xalign=0, hexpand=True, ellipsize=Pango.EllipsizeMode.START)
                lbl.add_css_class("caption")
                inner.append(lbl)

                p_btn = Gtk.Button(label="Previsualizar")
                p_btn.add_css_class("flat")
                p_btn.add_css_class("pill")
                p_btn.connect("clicked", lambda b, item=yf: self._preview_github_yuck(b, repo, item, live_stage))
                inner.append(p_btn)

                d_btn = Gtk.Button(label="Descargar")
                d_btn.add_css_class("pill")
                d_btn.connect("clicked", lambda b, item=yf: self._on_install_repo(b, status_lbl, repo, [item]))
                inner.append(d_btn)

                row.append(inner)
                y_list.append(row)

            y_scroll.set_child(y_list)
            content_box.append(y_scroll)

            actions = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8, halign=Gtk.Align.END)
            folder_name = repo.split("/")[-1]
            inst_btn = Gtk.Button(label=f"Descargar todo «{folder_name}» ({n})")
            inst_btn.add_css_class("suggested-action")
            inst_btn.add_css_class("pill")
            inst_btn.connect("clicked", lambda b: self._on_install_repo(b, status_lbl, repo, yuck_files))
            actions.append(inst_btn)
            content_box.append(actions)
        else:
            no_yuck = Gtk.Label(
                label="No se detectaron archivos .yuck en este repositorio.",
                xalign=0,
                wrap=True,
            )
            no_yuck.add_css_class("dim-label")
            content_box.append(no_yuck)
        return False

    def _preview_github_yuck(self, btn: Gtk.Button, repo: str, yf: dict[str, Any], live_stage: Gtk.Box) -> None:
        btn.set_sensitive(False)
        btn.set_label("Cargando…")

        def _worker() -> None:
            staged = stage_github_widget_preview(repo, yf)
            GLib.idle_add(self._render_github_yuck_preview, btn, yf, staged, live_stage)

        threading.Thread(target=_worker, daemon=True).start()

    def _render_github_yuck_preview(
        self,
        btn: Gtk.Button,
        yf: dict[str, Any],
        staged: Path | None,
        live_stage: Gtk.Box,
    ) -> bool:
        btn.set_sensitive(True)
        btn.set_label("Previsualizar")
        self._cleanup_previews()
        while (ch := live_stage.get_first_child()) is not None:
            live_stage.remove(ch)
        live_stage.set_visible(True)

        stage_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
        stage_box.add_css_class("store-preview-stage")

        hdr = Gtk.Label(label=f"Vista previa en vivo: {yf['path']}", xalign=0)
        hdr.add_css_class("caption")
        hdr.add_css_class("dim-label")
        stage_box.append(hdr)

        if staged is not None and (staged / "eww.yuck").is_file():
            try:
                host = YuckWidgetHost(staged / "eww.yuck", pack_dir=staged)
                self._active_yuck_hosts.append(host)
                frame = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, halign=Gtk.Align.CENTER)
                frame.add_css_class("store-preview-widget-box")
                frame.add_css_class("store-preview-mode-original")
                frame.append(host)
                stage_box.append(frame)
            except Exception as exc:
                stage_box.append(Gtk.Label(label=f"No se pudo renderizar en vivo: {exc}", xalign=0, wrap=True))
        else:
            stage_box.append(Gtk.Label(label="No se pudo descargar el archivo .yuck para previsualizar.", xalign=0))

        live_stage.append(stage_box)
        return False

    def _on_install_repo(
        self,
        btn: Gtk.Button,
        status_lbl: Gtk.Label,
        repo: str,
        yuck_files: list[dict[str, Any]],
    ) -> None:
        btn.set_sensitive(False)
        btn.set_label("Descargando…")

        def _worker() -> None:
            cnt, msg, _ids = install_github_widgets(repo, yuck_files)
            GLib.idle_add(self._on_repo_done, btn, status_lbl, cnt, msg)

        threading.Thread(target=_worker, daemon=True).start()

    def _on_repo_done(self, btn: Gtk.Button, status_lbl: Gtk.Label, cnt: int, msg: str) -> bool:
        status_lbl.set_text(msg)
        if cnt > 0:
            btn.set_label(f"Instalado ✓ ({cnt})")
            self._toast(msg)
            self._rebuild_installed_page()
        else:
            btn.set_sensitive(True)
            btn.set_label("Reintentar")
            self._toast(msg)
        return False

    # ------------------------------------------------------------------
    # Page 5: Installed Library
    # ------------------------------------------------------------------

    def _build_installed_page(self) -> Gtk.Widget:
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=18)
        box.set_margin_top(16)
        box.set_margin_bottom(28)
        box.set_margin_start(22)
        box.set_margin_end(22)
        self._installed_box = box
        self._rebuild_installed_page()
        return self._wrap_scrolled(box)

    def _rebuild_installed_page(self) -> None:
        if self._installed_box is None:
            return
        while (ch := self._installed_box.get_first_child()) is not None:
            self._installed_box.remove(ch)

        # Installed themes
        self._installed_box.append(
            self._make_section_header(
                "Temas instalados",
                "Temas oficiales y paquetes .turing-theme disponibles en tu equipo",
                action_label="Importar tema",
                on_action=self._prompt_import_theme,
            )
        )
        active = current_visual_style()
        inst_themes = [t for t in get_all_themes() if is_theme_installed(t.id)]
        t_flow = Gtk.FlowBox()
        t_flow.set_selection_mode(Gtk.SelectionMode.NONE)
        t_flow.set_max_children_per_line(3)
        t_flow.set_min_children_per_line(2)
        t_flow.set_column_spacing(14)
        t_flow.set_row_spacing(14)
        t_flow.set_homogeneous(True)
        for item in inst_themes:
            t_flow.insert(self._build_theme_card(item, active), -1)
        self._installed_box.append(t_flow)

        # Installed widget folders
        self._installed_box.append(
            self._make_section_header(
                "Carpetas de widgets instaladas",
                "Widgets descargados en ~/.local/share/turing/widgets/",
            )
        )
        folders = list_installed_widget_folders()
        if not folders:
            empty = Gtk.Label(
                label="Aún no has descargado carpetas de widgets. Explora la pestaña Widgets o GitHub para instalar algunos.",
                xalign=0,
                wrap=True,
            )
            empty.add_css_class("dim-label")
            self._installed_box.append(empty)
            return

        for f in folders:
            card = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
            card.add_css_class("store-card")
            inner = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
            inner.set_margin_top(12)
            inner.set_margin_bottom(12)
            inner.set_margin_start(14)
            inner.set_margin_end(14)

            hdr = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=10)
            t_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=2, hexpand=True)
            t1 = Gtk.Label(label=f"{f.name} ({len(f.widgets)} widgets)", xalign=0)
            t1.add_css_class("heading")
            t2 = Gtk.Label(label=str(f.path), xalign=0, ellipsize=Pango.EllipsizeMode.MIDDLE)
            t2.add_css_class("caption")
            t2.add_css_class("dim-label")
            t_box.append(t1)
            t_box.append(t2)
            hdr.append(t_box)

            open_btn = Gtk.Button.new_from_icon_name("folder-open-symbolic")
            open_btn.add_css_class("flat")
            open_btn.set_tooltip_text("Abrir carpeta")
            open_btn.connect("clicked", lambda _b, p=f.path: subprocess.Popen(["xdg-open", str(p)]))
            hdr.append(open_btn)

            rm_btn = Gtk.Button.new_from_icon_name("user-trash-symbolic")
            rm_btn.add_css_class("flat")
            rm_btn.add_css_class("error")
            rm_btn.set_tooltip_text("Desinstalar carpeta")
            rm_btn.connect(
                "clicked",
                lambda _b, p=f.path, nm=f.name: (
                    uninstall_widget_folder(p),
                    self._toast(f"Carpeta «{nm}» desinstalada"),
                    self._refresh_all_views(),
                ),
            )
            hdr.append(rm_btn)
            inner.append(hdr)

            # Chips for each widget inside folder (click to preview or add)
            w_row = Gtk.FlowBox()
            w_row.set_selection_mode(Gtk.SelectionMode.NONE)
            w_row.set_max_children_per_line(4)
            w_row.set_column_spacing(8)
            w_row.set_row_spacing(8)
            for wm in f.widgets:
                wid = str(wm.get("id") or Path(wm["_dir"]).name)
                wname = str(wm.get("name") or wid)
                span_raw = wm.get("default_span") or [6, 3]
                span = (int(span_raw[0]), int(span_raw[1])) if len(span_raw) == 2 else (6, 3)
                spec = WidgetSpec(
                    id=wid,
                    name=wname,
                    summary=str(wm.get("description") or f"Widget en {f.name}"),
                    default_span=span,
                    custom_chrome=bool(wm.get("custom_chrome", False)),
                )
                pill = Gtk.Button(label=wname)
                pill.add_css_class("store-chip")
                pill.connect(
                    "clicked",
                    lambda _b, sp=spec, d=Path(wm["_dir"]): self._open_widget_preview_modal(sp, None, False, custom_dir=d),
                )
                _attach_widget_drag(pill, f"turing-widget:pack:{wid}")
                w_row.insert(pill, -1)
            inner.append(w_row)
            card.append(inner)
            self._installed_box.append(card)
