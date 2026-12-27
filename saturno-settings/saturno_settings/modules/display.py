"""Display, Brightness & Advanced Hyprland Monitor Settings module."""

from __future__ import annotations

import os
import re
import tempfile
import threading
from pathlib import Path
from typing import Any

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")
from gi.repository import Adw, GLib, Gtk

from ..core.hardware import has_accelerometer, has_backlight, has_yogabook_deck
from ..core.module_base import ModuleMeta, SearchEntry, SettingsModule
from ..core.runner import (
    HYPR_CONFIG_DIR,
    hyprctl_getoption,
    hyprctl_json,
    hyprctl_keyword,
    run_bg_async,
    run_cmd,
    run_cmd_async,
)
from ..core.widgets import ComingSoonRow, GuardedSwitchRow, SliderRow

MONITORS_CONF = HYPR_CONFIG_DIR / "monitors.conf"
HYPRLAND_CONF = HYPR_CONFIG_DIR / "hyprland.conf"
_MONITORS_LOCK = threading.Lock()

_MODE_RE = re.compile(r"^(\d+)x(\d+)@([0-9]+(?:\.[0-9]+)?)Hz$", re.IGNORECASE)

TRANSFORMS: list[tuple[int, str]] = [
    (0, "Normal (0°)"),
    (1, "90°"),
    (2, "180° (Invertido)"),
    (3, "270°"),
    (4, "Volteado (0°)"),
    (5, "Volteado (90°)"),
    (6, "Volteado (180°)"),
    (7, "Volteado (270°)"),
]

SCALES: list[tuple[str, str]] = [
    ("auto", "Automática"),
    ("1", "1.0x"),
    ("1.25", "1.25x"),
    ("1.333333", "1.33x"),
    ("1.5", "1.5x"),
    ("1.75", "1.75x"),
    ("2", "2.0x"),
    ("2.5", "2.5x"),
    ("3", "3.0x"),
]

BITDEPTHS: list[tuple[int, str]] = [
    (8, "8-bit (Estándar)"),
    (10, "10-bit (Amplia gama / HDR)"),
]

COLOR_MODES: list[tuple[str, str]] = [
    ("srgb", "sRGB (Estándar)"),
    ("auto", "Automático"),
    ("wide", "Gama amplia (Wide)"),
    ("hdr", "HDR"),
    ("hdredid", "HDR (EDID)"),
]

VRR_MODES: list[tuple[int, str]] = [
    (0, "Desactivado"),
    (1, "Siempre activo"),
    (2, "Solo pantalla completa"),
]

DIRECT_SCANOUT_MODES: list[tuple[int, str]] = [
    (0, "Desactivado"),
    (1, "Activo"),
    (2, "Solo juegos"),
]


def _parse_available_modes(
    raw_modes: list[str] | None,
    cur_w: int,
    cur_h: int,
    cur_hz: float,
) -> dict[tuple[int, int], list[float]]:
    """Group available modes into {(w, h): [hz_desc, ...]} including the active mode."""
    by_res: dict[tuple[int, int], list[float]] = {}
    for entry in raw_modes or []:
        m = _MODE_RE.match(str(entry).strip())
        if not m:
            continue
        w, h, hz = int(m.group(1)), int(m.group(2)), round(float(m.group(3)), 2)
        rates = by_res.setdefault((w, h), [])
        if not any(abs(r - hz) < 0.05 for r in rates):
            rates.append(hz)

    if cur_w > 0 and cur_h > 0:
        rates = by_res.setdefault((cur_w, cur_h), [])
        rounded = round(float(cur_hz), 2)
        if rounded > 0 and not any(abs(r - rounded) < 0.05 for r in rates):
            rates.append(rounded)

    ordered: dict[tuple[int, int], list[float]] = {}
    for res in sorted(by_res.keys(), key=lambda r: (r[0] * r[1], r[0]), reverse=True):
        ordered[res] = sorted(by_res[res], reverse=True)
    return ordered


def _ensure_monitors_conf_sourced() -> None:
    """Ensure ~/.config/hypr/hyprland.conf sources ~/.config/hypr/monitors.conf."""
    if not HYPRLAND_CONF.exists():
        return
    try:
        text = HYPRLAND_CONF.read_text(encoding="utf-8", errors="ignore")
    except OSError:
        return
    if "monitors.conf" in text:
        return
    lines = text.splitlines()
    insert_at = len(lines)
    for idx, line in enumerate(lines):
        if "hardware.conf" in line or line.strip().startswith("monitor="):
            insert_at = idx + 1
    lines.insert(insert_at, "source = ~/.config/hypr/monitors.conf")
    try:
        HYPRLAND_CONF.write_text("\n".join(lines) + "\n", encoding="utf-8")
    except OSError:
        pass


def _atomic_write_text(path: Path, content: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(prefix=".monitors.", dir=str(path.parent))
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            fh.write(content)
        os.replace(tmp_name, path)
    except Exception:
        try:
            os.unlink(tmp_name)
        except OSError:
            pass
        raise


def _read_monitors_conf() -> tuple[dict[str, str], dict[str, str]]:
    """Return (monitor_rules_by_name, global_kv_by_key) from ~/.config/hypr/monitors.conf."""
    mon_rules: dict[str, str] = {}
    global_opts: dict[str, str] = {}
    if not MONITORS_CONF.exists():
        return mon_rules, global_opts
    try:
        lines = MONITORS_CONF.read_text(encoding="utf-8", errors="ignore").splitlines()
    except OSError:
        return mon_rules, global_opts

    for raw in lines:
        s = raw.strip()
        if not s or s.startswith("#") or "=" not in s:
            continue
        k, _, v = s.partition("=")
        k = k.strip()
        v = v.strip()
        if k == "monitor":
            mon_name = v.split(",", 1)[0].strip()
            if mon_name:
                mon_rules[mon_name] = v
        elif ":" in k:
            global_opts[k] = v
    return mon_rules, global_opts


def _write_monitors_conf(mon_rules: dict[str, str], global_opts: dict[str, str]) -> None:
    lines = [
        "# Managed by Saturno Settings (Display / Pantalla)",
        "# Monitor rules and advanced display options persisted across sessions and hardware changes.",
        "",
    ]
    for mon_name in sorted(mon_rules.keys()):
        lines.append(f"monitor = {mon_rules[mon_name]}")
    if global_opts:
        if mon_rules:
            lines.append("")
        for key in sorted(global_opts.keys()):
            lines.append(f"{key} = {global_opts[key]}")
    lines.append("")
    _atomic_write_text(MONITORS_CONF, "\n".join(lines))
    _ensure_monitors_conf_sourced()


def persist_monitor_rule(mon_name: str, rule: str | None) -> None:
    """Persist (or remove when rule is None) a monitor rule in ~/.config/hypr/monitors.conf."""
    with _MONITORS_LOCK:
        mon_rules, global_opts = _read_monitors_conf()
        if rule is None:
            mon_rules.pop(mon_name, None)
        else:
            mon_rules[mon_name] = rule
        _write_monitors_conf(mon_rules, global_opts)


def persist_global_display_option(key: str, value: Any) -> None:
    """Persist a global Hyprland display option (e.g. misc:vrr) in ~/.config/hypr/monitors.conf."""
    with _MONITORS_LOCK:
        mon_rules, global_opts = _read_monitors_conf()
        global_opts[key] = str(value)
        _write_monitors_conf(mon_rules, global_opts)


class DisplayModule(SettingsModule):
    meta = ModuleMeta(
        id="display",
        title="Pantalla",
        subtitle_default="Brillo, resolución, frecuencia (Hz) y ajustes avanzados"
        if has_backlight()
        else "Resolución, frecuencia (Hz), escala y ajustes avanzados",
        icon_name="preferences-desktop-display-symbolic",
        badge_style="amber",
        aliases=("screen", "monitor", "monitors", "brightness", "pantalla", "brillo", "hz", "fps", "refresco"),
        section="hardware",
        order=10,
    )

    def __init__(self) -> None:
        super().__init__()
        self._brightness_slider: SliderRow | None = None
        self._monitors_group: Adw.PreferencesGroup | None = None
        self._monitor_rows: list[Gtk.Widget] = []
        self._vrr_combo: Adw.ComboRow | None = None
        self._tearing_sw: GuardedSwitchRow | None = None
        self._scanout_combo: Adw.ComboRow | None = None
        self._xwayland_scale_sw: GuardedSwitchRow | None = None
        self._updating_global: bool = False
        self._brightness_pct: int = 75
        self._monitor_summary: str = ""

    def get_live_summary(self) -> str:
        if has_backlight():
            if self._monitor_summary:
                return f"Brillo {self._brightness_pct}% · {self._monitor_summary}"
            return f"Brillo al {self._brightness_pct}%"
        return self._monitor_summary or self.meta.subtitle_default

    def get_search_entries(self) -> list[SearchEntry]:
        entries: list[SearchEntry] = []
        if has_backlight():
            entries.append(
                SearchEntry(
                    self.meta.id,
                    "Nivel de brillo",
                    "Control de retroiluminación de pantalla",
                    ("brillo", "backlight", "brightness"),
                    "display-brightness-symbolic",
                )
            )
        entries.append(
            SearchEntry(
                self.meta.id,
                "Resolución y frecuencia (Hz / FPS)",
                "Cambiar resolución, 60/120/144/165 Hz, escala HiDPI y rotación",
                ("monitor", "escala", "rotacion", "resolucion", "hz", "fps", "frecuencia", "refresco", "120", "144", "165"),
                "preferences-desktop-display-symbolic",
            )
        )
        entries.append(
            SearchEntry(
                self.meta.id,
                "Configuración avanzada de pantalla",
                "Posición X/Y, 10-bit, HDR, espejo, VRR, Tearing y Direct Scanout",
                ("avanzada", "vrr", "tearing", "scanout", "hdr", "10-bit", "bitdepth", "color", "posicion", "mirror", "xwayland"),
                "video-display-symbolic",
            )
        )
        entries.append(
            SearchEntry(
                self.meta.id,
                "Luz nocturna",
                "Filtro cálido programado hyprsunset (Próximamente)",
                ("luz nocturna", "night light", "hyprsunset"),
                "night-light-symbolic",
                True,
            )
        )
        if has_accelerometer() or has_yogabook_deck():
            entries.append(
                SearchEntry(
                    self.meta.id,
                    "Auto-rotación táctil",
                    "Sensor acelerómetro para modo tablet / YogaBook (Próximamente)",
                    ("rotacion", "yogabook", "tablet"),
                    "object-rotate-right-symbolic",
                    True,
                )
            )
        return entries

    def build_page(self) -> Adw.PreferencesPage:
        page = Adw.PreferencesPage(title=self.meta.title, icon_name=self.meta.icon_name)

        if has_backlight():
            bright_group = Adw.PreferencesGroup(title="Brillo")
            self._brightness_slider = SliderRow(
                title="Nivel de brillo",
                subtitle="Retroiluminación del panel principal",
                icon_name="display-brightness-symbolic",
                min_val=1,
                max_val=100,
                step=2,
                value=75,
                unit="%",
                on_change=lambda v: run_cmd_async(["brightnessctl", "set", f"{int(round(v))}%"]),
                debounce_ms=45,
            )
            bright_group.add(self._brightness_slider)
            page.add(bright_group)
        else:
            self._brightness_slider = None

        self._monitors_group = Adw.PreferencesGroup(
            title="Pantallas conectadas (Hyprland)",
            description="Los cambios se aplican en vivo y se guardan en ~/.config/hypr/monitors.conf",
        )
        refresh_btn = Gtk.Button(label="Detectar")
        refresh_btn.add_css_class("flat")
        refresh_btn.set_valign(Gtk.Align.CENTER)
        refresh_btn.connect("clicked", lambda *_: self.refresh())
        self._monitors_group.set_header_suffix(refresh_btn)
        page.add(self._monitors_group)

        sync_group = Adw.PreferencesGroup(
            title="Sincronización y rendimiento avanzado",
            description="Control global de latencia, VRR y escalado de compositor",
        )

        self._vrr_combo = Adw.ComboRow(
            title="Tasa de refresco variable (VRR / FreeSync)",
            subtitle="Adaptive Sync (misc:vrr)",
            model=Gtk.StringList.new([lbl for _, lbl in VRR_MODES]),
        )
        self._vrr_combo.add_prefix(Gtk.Image.new_from_icon_name("media-playback-start-symbolic"))
        self._vrr_combo.connect("notify::selected", self._on_vrr_changed)

        self._tearing_sw = GuardedSwitchRow(
            title="Permitir Tearing",
            subtitle="Reduce latencia en juegos a pantalla completa (general:allow_tearing)",
            icon_name="input-gaming-symbolic",
            active=False,
            on_toggle=self._on_tearing_toggled,
        )

        self._scanout_combo = Adw.ComboRow(
            title="Direct Scanout",
            subtitle="Omite el compositor en pantalla completa para máxima fluidez (render:direct_scanout)",
            model=Gtk.StringList.new([lbl for _, lbl in DIRECT_SCANOUT_MODES]),
        )
        self._scanout_combo.add_prefix(Gtk.Image.new_from_icon_name("applications-graphics-symbolic"))
        self._scanout_combo.connect("notify::selected", self._on_scanout_changed)

        self._xwayland_scale_sw = GuardedSwitchRow(
            title="Escala nativa en XWayland",
            subtitle="Evita borrosidad en apps X11 con escala HiDPI (xwayland:force_zero_scaling)",
            icon_name="zoom-fit-best-symbolic",
            active=False,
            on_toggle=self._on_xwayland_scale_toggled,
        )

        sync_group.add(self._vrr_combo)
        sync_group.add(self._tearing_sw)
        sync_group.add(self._scanout_combo)
        sync_group.add(self._xwayland_scale_sw)
        page.add(sync_group)

        future_group = Adw.PreferencesGroup(title="Pantalla adaptativa")
        future_group.add(
            ComingSoonRow("Luz nocturna programada", "Temperatura cálida automática con hyprsunset", "night-light-symbolic")
        )
        if has_accelerometer() or has_yogabook_deck():
            future_group.add(
                ComingSoonRow("Auto-rotación táctil", "Giro automático para modo tablet / YogaBook", "object-rotate-right-symbolic")
            )
        future_group.add(
            ComingSoonRow("Tiempo de espera de pantalla", "Suspensión y bloqueo con hypridle", "preferences-desktop-screensaver-symbolic")
        )
        future_group.add(
            ComingSoonRow("Perfiles de color ICC", "Calibración de panel OLED / sRGB", "color-select-symbolic")
        )
        page.add(future_group)

        self.refresh()
        return page

    def _on_vrr_changed(self, combo: Adw.ComboRow, _param) -> None:
        if self._updating_global:
            return
        idx = combo.get_selected()
        if 0 <= idx < len(VRR_MODES):
            val = VRR_MODES[idx][0]
            run_bg_async(lambda v=val: (hyprctl_keyword("misc:vrr", v), persist_global_display_option("misc:vrr", v)))

    def _on_tearing_toggled(self, on: bool) -> None:
        if self._updating_global:
            return
        val = 1 if on else 0
        run_bg_async(
            lambda v=val: (
                hyprctl_keyword("general:allow_tearing", v),
                persist_global_display_option("general:allow_tearing", v),
            )
        )

    def _on_scanout_changed(self, combo: Adw.ComboRow, _param) -> None:
        if self._updating_global:
            return
        idx = combo.get_selected()
        if 0 <= idx < len(DIRECT_SCANOUT_MODES):
            val = DIRECT_SCANOUT_MODES[idx][0]
            run_bg_async(
                lambda v=val: (
                    hyprctl_keyword("render:direct_scanout", v),
                    persist_global_display_option("render:direct_scanout", v),
                )
            )

    def _on_xwayland_scale_toggled(self, on: bool) -> None:
        if self._updating_global:
            return
        val = "true" if on else "false"
        run_bg_async(
            lambda v=val: (
                hyprctl_keyword("xwayland:force_zero_scaling", v),
                persist_global_display_option("xwayland:force_zero_scaling", v),
            )
        )

    def _query_state(self) -> dict:
        pct = 75
        if has_backlight():
            ok_b, out_b, _ = run_cmd(["brightnessctl", "-m"], timeout=2.5)
            if ok_b and out_b:
                for part in out_b.split(","):
                    if part.strip().endswith("%"):
                        try:
                            pct = int(part.strip().rstrip("%"))
                        except ValueError:
                            pass
                        break

        monitors = hyprctl_json("monitors all") or hyprctl_json("monitors") or []
        vrr_opt = hyprctl_getoption("misc:vrr")
        tearing_opt = hyprctl_getoption("general:allow_tearing")
        scanout_opt = hyprctl_getoption("render:direct_scanout")
        xwl_opt = hyprctl_getoption("xwayland:force_zero_scaling")
        return {
            "brightness": pct,
            "monitors": monitors if isinstance(monitors, list) else [],
            "vrr": int(vrr_opt.get("int", 0)) if isinstance(vrr_opt, dict) else 0,
            "allow_tearing": bool(tearing_opt.get("int", 0)) if isinstance(tearing_opt, dict) else False,
            "direct_scanout": int(scanout_opt.get("int", 0)) if isinstance(scanout_opt, dict) else 0,
            "xwayland_zero_scale": bool(xwl_opt.get("int", 0)) if isinstance(xwl_opt, dict) else False,
        }

    def refresh(self) -> None:
        run_bg_async(self._query_state, self._apply_state)

    def _apply_state(self, data: dict | None, err: Exception | None) -> None:
        if err or not data:
            return
        self._brightness_pct = data["brightness"]
        if self._brightness_slider:
            self._brightness_slider.set_value_silent(self._brightness_pct)

        self._updating_global = True
        try:
            if self._vrr_combo is not None:
                v_idx = next((i for i, (code, _) in enumerate(VRR_MODES) if code == data["vrr"]), 0)
                self._vrr_combo.set_selected(v_idx)
            if self._tearing_sw is not None:
                self._tearing_sw.set_active_silent(bool(data["allow_tearing"]))
            if self._scanout_combo is not None:
                s_idx = next((i for i, (code, _) in enumerate(DIRECT_SCANOUT_MODES) if code == data["direct_scanout"]), 0)
                self._scanout_combo.set_selected(s_idx)
            if self._xwayland_scale_sw is not None:
                self._xwayland_scale_sw.set_active_silent(bool(data["xwayland_zero_scale"]))
        finally:
            self._updating_global = False

        monitors: list[dict] = data["monitors"]
        active_monitors = [m for m in monitors if not m.get("disabled", False)]
        if active_monitors:
            m0 = active_monitors[0]
            self._monitor_summary = f"{m0.get('width')}×{m0.get('height')} @ {float(m0.get('refreshRate', 60.0)):.0f} Hz"

        if self._monitors_group is None:
            return
        for r in self._monitor_rows:
            self._monitors_group.remove(r)
        self._monitor_rows.clear()

        if not monitors:
            empty = Adw.ActionRow(title="No se detectaron monitores vía hyprctl")
            self._monitors_group.add(empty)
            self._monitor_rows.append(empty)
            return

        all_names = [str(m.get("name", "")) for m in monitors if m.get("name")]
        active_count = len(active_monitors)

        for mon in monitors:
            self._add_monitor_controls(mon, all_names, active_count)

    def _add_monitor_controls(self, mon: dict, all_names: list[str], active_count: int) -> None:
        assert self._monitors_group is not None
        name = str(mon.get("name", "HDMI-A-1"))
        desc = str(mon.get("description", "") or "Monitor Hyprland")
        w = int(mon.get("width", 1920) or 1920)
        h = int(mon.get("height", 1080) or 1080)
        hz = float(mon.get("refreshRate", 60.0) or 60.0)
        x = int(mon.get("x", 0) or 0)
        y = int(mon.get("y", 0) or 0)
        scale = float(mon.get("scale", 1.0) or 1.0)
        transform = int(mon.get("transform", 0) or 0)
        disabled = bool(mon.get("disabled", False))
        cur_fmt = str(mon.get("currentFormat", "XRGB8888") or "XRGB8888")
        cur_bitdepth = 10 if "2101010" in cur_fmt else 8
        cur_cm = str(mon.get("colorManagementPreset", "srgb") or "srgb").lower()
        mirror_of = str(mon.get("mirrorOf", "none") or "none")

        modes_map = _parse_available_modes(mon.get("availableModes"), w, h, hz)
        res_list = list(modes_map.keys()) or [(w, h)]

        status_txt = "Deshabilitado" if disabled else f"{w}×{h} @ {hz:.2f} Hz"
        info_row = Adw.ActionRow(
            title=f"{name} — {status_txt}",
            subtitle=f"{desc} · {cur_fmt} · Posición {x},{y}",
        )
        info_row.add_prefix(Gtk.Image.new_from_icon_name("video-display-symbolic"))

        reset_btn = Gtk.Button(label="Auto")
        reset_btn.set_tooltip_text("Restablecer resolución, frecuencia y escala automáticas")
        reset_btn.add_css_class("flat")
        reset_btn.set_valign(Gtk.Align.CENTER)
        info_row.add_suffix(reset_btn)

        self._monitors_group.add(info_row)
        self._monitor_rows.append(info_row)

        # State holder for this monitor's widgets
        state: dict[str, Any] = {
            "updating": True,
            "res_list": res_list,
            "hz_list": modes_map.get((w, h), [round(hz, 2)]),
            "pos_auto": False,
        }

        # Resolution selector
        res_labels = [f"{rw} × {rh}" for rw, rh in res_list]
        res_row = Adw.ComboRow(
            title="Resolución",
            subtitle="Modos reportados por el panel",
            model=Gtk.StringList.new(res_labels),
        )
        res_row.add_prefix(Gtk.Image.new_from_icon_name("preferences-desktop-display-symbolic"))
        res_idx = next((i for i, r in enumerate(res_list) if r == (w, h)), 0)
        res_row.set_selected(res_idx)

        # Refresh rate (Hz) selector
        init_rates = modes_map.get(res_list[res_idx], [round(hz, 2)])
        state["hz_list"] = init_rates
        hz_row = Adw.ComboRow(
            title="Frecuencia de actualización (Hz / FPS)",
            subtitle="Tasas soportadas para la resolución seleccionada",
            model=Gtk.StringList.new([f"{r:.2f} Hz" for r in init_rates]),
        )
        hz_row.add_prefix(Gtk.Image.new_from_icon_name("view-refresh-symbolic"))
        hz_idx = min(range(len(init_rates)), key=lambda i: abs(init_rates[i] - hz))
        hz_row.set_selected(hz_idx)

        # Scale selector
        scale_row = Adw.ComboRow(
            title="Escala HiDPI",
            subtitle=f"Actual: {scale:.2f}x",
            model=Gtk.StringList.new([lbl for _, lbl in SCALES]),
        )
        scale_row.add_prefix(Gtk.Image.new_from_icon_name("zoom-in-symbolic"))
        numeric_scales = [(i, float(val)) for i, (val, _) in enumerate(SCALES) if val != "auto"]
        best_scale_idx = min(numeric_scales, key=lambda item: abs(item[1] - scale))[0]
        scale_row.set_selected(best_scale_idx)

        # Orientation / transform selector
        trans_row = Adw.ComboRow(
            title="Orientación",
            subtitle="Rotación o volteo del panel",
            model=Gtk.StringList.new([lbl for _, lbl in TRANSFORMS]),
        )
        trans_row.add_prefix(Gtk.Image.new_from_icon_name("object-rotate-right-symbolic"))
        t_idx = next((i for i, (code, _) in enumerate(TRANSFORMS) if code == transform), 0)
        trans_row.set_selected(t_idx)

        # Advanced per-monitor settings expander
        adv_expander = Adw.ExpanderRow(
            title="Configuración avanzada del monitor",
            subtitle="Posición X/Y, profundidad de color (10-bit), modo HDR/sRGB y estado",
        )
        adv_expander.add_prefix(Gtk.Image.new_from_icon_name("emblem-system-symbolic"))

        # Position X / Y row
        pos_row = Adw.ActionRow(
            title="Posición en el escritorio (X, Y)",
            subtitle="Coordenadas en píxeles para arreglos multimonitor",
        )
        pos_box = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=6, valign=Gtk.Align.CENTER)
        x_spin = Gtk.SpinButton.new_with_range(-7680, 7680, 10)
        x_spin.set_value(x)
        x_spin.set_width_chars(5)
        y_spin = Gtk.SpinButton.new_with_range(-4320, 4320, 10)
        y_spin.set_value(y)
        y_spin.set_width_chars(5)
        apply_pos_btn = Gtk.Button(label="Aplicar")
        apply_pos_btn.add_css_class("pill")
        pos_box.append(Gtk.Label(label="X:"))
        pos_box.append(x_spin)
        pos_box.append(Gtk.Label(label="Y:"))
        pos_box.append(y_spin)
        pos_box.append(apply_pos_btn)
        pos_row.add_suffix(pos_box)
        adv_expander.add_row(pos_row)

        # Bitdepth selector
        bd_row = Adw.ComboRow(
            title="Profundidad de color",
            subtitle="10-bit requiere soporte del monitor y cable HDMI/DP",
            model=Gtk.StringList.new([lbl for _, lbl in BITDEPTHS]),
        )
        bd_idx = next((i for i, (b, _) in enumerate(BITDEPTHS) if b == cur_bitdepth), 0)
        bd_row.set_selected(bd_idx)
        adv_expander.add_row(bd_row)

        # Color management selector
        cm_row = Adw.ComboRow(
            title="Espacio de color (CM)",
            subtitle="Preset de color de Hyprland (sRGB / Wide / HDR)",
            model=Gtk.StringList.new([lbl for _, lbl in COLOR_MODES]),
        )
        cm_idx = next((i for i, (cid, _) in enumerate(COLOR_MODES) if cid == cur_cm), 0)
        cm_row.set_selected(cm_idx)
        adv_expander.add_row(cm_row)

        # Mirror selector (only when 2+ monitors exist)
        other_monitors = [n for n in all_names if n != name]
        mirror_options = ["none", *other_monitors]
        mirror_row: Adw.ComboRow | None = None
        if other_monitors:
            mirror_labels = ["Ninguno (Extendido)", *[f"Espejo de {n}" for n in other_monitors]]
            mirror_row = Adw.ComboRow(
                title="Modo espejo (Mirror)",
                subtitle="Duplicar la salida de otro monitor",
                model=Gtk.StringList.new(mirror_labels),
            )
            m_idx = mirror_options.index(mirror_of) if mirror_of in mirror_options else 0
            mirror_row.set_selected(m_idx)
            adv_expander.add_row(mirror_row)

        # Enable/Disable switch (guarded so user cannot disable their only active monitor)
        can_disable = disabled or active_count > 1
        enabled_sw = GuardedSwitchRow(
            title="Monitor habilitado",
            subtitle="Desactivar esta salida de vídeo" if can_disable else "No se puede desactivar el único monitor activo",
            active=not disabled,
        )
        enabled_sw.set_sensitive(can_disable)
        adv_expander.add_row(enabled_sw)

        def _build_and_apply(force_auto_pos: bool = False) -> None:
            if state["updating"]:
                return
            if not enabled_sw.get_active():
                rule = f"{name},disable"
                info_row.set_title(f"{name} — Deshabilitado")
                run_bg_async(
                    lambda r=rule, mn=name: (hyprctl_keyword("monitor", r), persist_monitor_rule(mn, r)),
                    lambda *_: GLib.timeout_add(300, lambda: (self.refresh(), False)[1]),
                )
                return

            r_i = res_row.get_selected()
            sel_w, sel_h = state["res_list"][r_i] if 0 <= r_i < len(state["res_list"]) else (w, h)
            h_i = hz_row.get_selected()
            sel_hz = state["hz_list"][h_i] if 0 <= h_i < len(state["hz_list"]) else hz
            s_i = scale_row.get_selected()
            sel_scale = SCALES[s_i][0] if 0 <= s_i < len(SCALES) else "1"
            t_i = trans_row.get_selected()
            sel_tr = TRANSFORMS[t_i][0] if 0 <= t_i < len(TRANSFORMS) else 0
            b_i = bd_row.get_selected()
            sel_bd = BITDEPTHS[b_i][0] if 0 <= b_i < len(BITDEPTHS) else 8
            c_i = cm_row.get_selected()
            sel_cm = COLOR_MODES[c_i][0] if 0 <= c_i < len(COLOR_MODES) else "srgb"

            pos_str = "auto" if force_auto_pos else f"{int(x_spin.get_value())}x{int(y_spin.get_value())}"
            parts = [name, f"{sel_w}x{sel_h}@{sel_hz:.2f}", pos_str, sel_scale]
            if sel_tr != 0:
                parts.extend(["transform", str(sel_tr)])
            if sel_bd == 10:
                parts.extend(["bitdepth", "10"])
            if sel_cm != "srgb":
                parts.extend(["cm", sel_cm])
            if mirror_row is not None:
                mi = mirror_row.get_selected()
                if 0 < mi < len(mirror_options):
                    parts.extend(["mirror", mirror_options[mi]])

            rule = ", ".join(parts)
            info_row.set_title(f"{name} — {sel_w}×{sel_h} @ {sel_hz:.2f} Hz")
            scale_row.set_subtitle(f"Actual: {SCALES[s_i][1]}" if 0 <= s_i < len(SCALES) else "")

            def _do_apply(r=rule, mn=name) -> None:
                hyprctl_keyword("monitor", r)
                persist_monitor_rule(mn, r)

            run_bg_async(_do_apply)

        def _on_res_changed(_combo: Adw.ComboRow, _param) -> None:
            if state["updating"]:
                return
            r_i = res_row.get_selected()
            if not (0 <= r_i < len(state["res_list"])):
                return
            new_res = state["res_list"][r_i]
            prev_hz = state["hz_list"][hz_row.get_selected()] if 0 <= hz_row.get_selected() < len(state["hz_list"]) else hz
            new_rates = modes_map.get(new_res, [60.0])
            state["updating"] = True
            try:
                state["hz_list"] = new_rates
                hz_row.set_model(Gtk.StringList.new([f"{r:.2f} Hz" for r in new_rates]))
                best_hz_idx = min(range(len(new_rates)), key=lambda i: abs(new_rates[i] - prev_hz))
                hz_row.set_selected(best_hz_idx)
            finally:
                state["updating"] = False
            _build_and_apply()

        def _on_reset_clicked(_btn: Gtk.Button) -> None:
            rule = f"{name}, preferred, auto, auto"
            run_bg_async(
                lambda r=rule, mn=name: (hyprctl_keyword("monitor", r), persist_monitor_rule(mn, None)),
                lambda *_: GLib.timeout_add(300, lambda: (self.refresh(), False)[1]),
            )

        res_row.connect("notify::selected", _on_res_changed)
        hz_row.connect("notify::selected", lambda *_: _build_and_apply())
        scale_row.connect("notify::selected", lambda *_: _build_and_apply())
        trans_row.connect("notify::selected", lambda *_: _build_and_apply())
        bd_row.connect("notify::selected", lambda *_: _build_and_apply())
        cm_row.connect("notify::selected", lambda *_: _build_and_apply())
        if mirror_row is not None:
            mirror_row.connect("notify::selected", lambda *_: _build_and_apply())
        apply_pos_btn.connect("clicked", lambda *_: _build_and_apply(force_auto_pos=False))
        enabled_sw._on_toggle = lambda _on: _build_and_apply()
        reset_btn.connect("clicked", _on_reset_clicked)

        state["updating"] = False

        for widget in (res_row, hz_row, scale_row, trans_row, adv_expander):
            self._monitors_group.add(widget)
            self._monitor_rows.append(widget)
