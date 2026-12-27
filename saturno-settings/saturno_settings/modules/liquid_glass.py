"""Liquid Glass 2.0 & Visual Effects (Ring 2) module."""

from __future__ import annotations

import json

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")
gi.require_version("Gdk", "4.0")
from gi.repository import Adw, Gdk, Gtk

from ..core.hardware import has_battery
from ..core.dockfx_manager import DockFxSettingsSection, fetch_dockfx_state
from ..core.module_base import ModuleMeta, SearchEntry, SettingsModule
from ..core.runner import (
    AGS_CONFIG_DIR,
    AGS_STATE_DIR,
    ags_eval,
    ags_is_running,
    hyprctl_batch,
    hyprctl_getoption,
    run_bg_async,
    run_cmd_async,
)
from ..core.theme_manager import parse_liquidglass_state
from ..core.widgets import ComingSoonRow, GuardedSwitchRow, InlineColorPickerButton, SliderRow

FXSET_SH = AGS_CONFIG_DIR / "scripts" / "rings" / "fxset"
LIQUIDGLASS_JSON = AGS_STATE_DIR / "user" / "liquidglass.json"

parse_dockfx_state = fetch_dockfx_state

PRESETS = [
    ("clear", "Lente clara (0% frost)"),
    ("frosted", "Esmerilado (Frosted)"),
    ("mineral", "Cristal mineral (Voronoi)"),
    ("custom", "Shader personalizado (custom.frag)"),
]

MATERIALS = [
    "0 — Liquid Glass",
    "1 — Mineral Crystal",
    "2 — Custom Shader",
]


class LiquidGlassModule(SettingsModule):
    meta = ModuleMeta(
        id="liquid_glass",
        title="Efectos visuales",
        subtitle_default="Liquid Glass, animaciones DockFX, blur y sombras",
        icon_name="applications-graphics-symbolic",
        badge_style="tertiary",
        aliases=("glass", "liquidglass", "fx", "effects", "efectos", "anillo2", "dockfx", "animaciones", "genie"),
        section="escritorio",
        order=20,
    )

    def __init__(self) -> None:
        super().__init__()
        self._updating: bool = False
        self._state: dict = parse_liquidglass_state()
        self._dockfx_state: dict = fetch_dockfx_state()

        self._blur_sw: GuardedSwitchRow | None = None
        self._shadow_sw: GuardedSwitchRow | None = None
        self._anim_sw: GuardedSwitchRow | None = None

        self._dockfx_section: DockFxSettingsSection = DockFxSettingsSection(on_changed=self.refresh)

        self._lg_enabled_sw: GuardedSwitchRow | None = None
        self._preset_combo: Adw.ComboRow | None = None
        self._material_combo: Adw.ComboRow | None = None
        self._layers_sw: GuardedSwitchRow | None = None
        self._windows_sw: GuardedSwitchRow | None = None
        self._tint_enabled_sw: GuardedSwitchRow | None = None
        self._tint_from_wall_sw: GuardedSwitchRow | None = None
        self._tint_color_row: Adw.ActionRow | None = None
        self._tint_color_btn: InlineColorPickerButton | None = None
        self._sliders: dict[str, SliderRow] = {}

    def get_live_summary(self) -> str:
        dfx_on = bool(self._dockfx_state.get("enabled", True))
        dfx_style = str(self._dockfx_state.get("style", "genie"))
        if not self._state.get("enabled"):
            if dfx_on:
                return f"DockFX ({dfx_style}) · Efectos Hyprland"
            return "Liquid Glass apagado · Efectos Hyprland"
        lg_part = f"Liquid Glass ({self._state.get('preset', 'frosted')}) · Frost {self._state.get('frost', 78)}%"
        return f"{lg_part} · DockFX ({dfx_style})" if dfx_on else lg_part

    def get_search_entries(self) -> list[SearchEntry]:
        return [
            SearchEntry(self.meta.id, "Animaciones del Dock (DockFX)", "Apertura, minimización, restauración y caja animadas (Genie, Scale, Suction, Fold)", ("dockfx", "animaciones", "apertura", "minimizar", "restaurar", "genie", "scale", "suction", "fold", "dock"), "view-reveal-symbolic"),
            SearchEntry(self.meta.id, "Liquid Glass 2.0", "Activar motor óptico, presets y refracción", ("liquid glass", "vidrio", "cristal", "frost", "refraccion", "dispersion"), "applications-graphics-symbolic"),
            SearchEntry(self.meta.id, "Perfiles de rendimiento (FX)", "Calidad visual vs Modo eco/rendimiento", ("rendimiento", "blur", "sombras", "animaciones", "fxset"), "power-profile-performance-symbolic"),
            SearchEntry(self.meta.id, "Editor de custom.frag", "Editar shader GLSL en vivo (Próximamente)", ("shader", "custom.frag", "glsl"), "document-edit-symbolic", True),
            SearchEntry(self.meta.id, "Excepciones por aplicación", "Desactivar vidrio en apps pesadas (Próximamente)", ("excepciones", "ventanas", "gpu"), "window-new-symbolic", True),
        ]

    def build_page(self) -> Adw.PreferencesPage:
        page = Adw.PreferencesPage(title=self.meta.title, icon_name=self.meta.icon_name)

        # 1. Perfiles rápidos de Anillo 2
        perf_group = Adw.PreferencesGroup(title="Rendimiento y composición (Hyprland)")
        profiles_row = Adw.ActionRow(
            title="Perfil visual rápido",
            subtitle="Alterna todos los efectos con fxset",
        )
        profiles_row.add_prefix(Gtk.Image.new_from_icon_name("power-profile-performance-symbolic"))
        btn_box = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8, valign=Gtk.Align.CENTER)
        q_btn = Gtk.Button(label="Calidad")
        q_btn.add_css_class("pill")
        q_btn.add_css_class("suggested-action")
        q_btn.connect("clicked", lambda *_: run_cmd_async([str(FXSET_SH), "quality"], lambda *_: self.refresh()))
        p_btn = Gtk.Button(label="Eco / Rendimiento")
        p_btn.add_css_class("pill")
        p_btn.connect("clicked", lambda *_: run_cmd_async([str(FXSET_SH), "performance"], lambda *_: self.refresh()))
        btn_box.append(q_btn)
        btn_box.append(p_btn)
        profiles_row.add_suffix(btn_box)
        perf_group.add(profiles_row)

        self._blur_sw = GuardedSwitchRow(
            title="Desenfoque (Blur)",
            subtitle="decoration:blur:enabled (Turing.conf)",
            icon_name="weather-fog-symbolic",
            active=True,
            on_toggle=lambda on: run_cmd_async([str(FXSET_SH), "blur", "on" if on else "off"]),
        )
        self._shadow_sw = GuardedSwitchRow(
            title="Sombras de ventanas",
            subtitle="decoration:shadow:enabled (Turing.conf)",
            icon_name="preferences-desktop-display-symbolic",
            active=False,
            on_toggle=lambda on: run_cmd_async([str(FXSET_SH), "shadow", "on" if on else "off"]),
        )
        self._anim_sw = GuardedSwitchRow(
            title="Animaciones del compositor",
            subtitle="animations:enabled (Turing.conf)",
            icon_name="media-playback-start-symbolic",
            active=True,
            on_toggle=lambda on: run_cmd_async([str(FXSET_SH), "anim", "on" if on else "off"]),
        )
        perf_group.add(self._blur_sw)
        perf_group.add(self._shadow_sw)
        perf_group.add(self._anim_sw)
        page.add(perf_group)

        # 1b. Animaciones del Dock (DockFX)
        page.add(self._dockfx_section.build_group(self._dockfx_state))

        # 2. Liquid Glass Master + Presets
        lg_group = Adw.PreferencesGroup(
            title="Motor Óptico Liquid Glass",
            description="Sincronizado en tiempo real con AGS, Hyprland y Turing.conf",
        )
        self._lg_enabled_sw = GuardedSwitchRow(
            title="Activar Liquid Glass",
            subtitle="Refracción física de Snell, escarcha y borde especular",
            icon_name="applications-graphics-symbolic",
            active=False,
            on_toggle=self._on_lg_toggled,
        )
        self._preset_combo = Adw.ComboRow(
            title="Preset óptico",
            subtitle="Configuración preestablecida de material",
            model=Gtk.StringList.new([lbl for _, lbl in PRESETS]),
        )
        init_preset_idx = next((i for i, (pid, _) in enumerate(PRESETS) if pid == self._state.get("preset")), 1)
        self._preset_combo.set_selected(init_preset_idx)
        self._preset_combo.connect("notify::selected", self._on_preset_changed)

        self._material_combo = Adw.ComboRow(
            title="Material del motor",
            subtitle="Tipo de shader aplicado a las superficies",
            model=Gtk.StringList.new(MATERIALS),
        )
        self._material_combo.set_selected(max(0, min(2, int(self._state.get("material", 0)))))
        self._material_combo.connect("notify::selected", self._on_material_changed)

        self._layers_sw = GuardedSwitchRow(
            title="Aplicar en capas del shell (Barras / Dock)",
            subtitle="plugin:liquidglass:layers",
            active=True,
            on_toggle=lambda on: self._set_param("layers", bool(on)),
        )
        self._windows_sw = GuardedSwitchRow(
            title="Aplicar en ventanas normales",
            subtitle="plugin:liquidglass:windows",
            active=False,
            on_toggle=lambda on: self._set_param("windows", bool(on)),
        )

        reload_row = Adw.ActionRow(
            title="Recargar custom.frag",
            subtitle="Compila ~/.config/ags/materials/custom.frag en caliente",
        )
        reload_btn = Gtk.Button(label="Recargar shader", valign=Gtk.Align.CENTER)
        reload_btn.add_css_class("pill")
        reload_btn.connect("clicked", lambda *_: run_cmd_async([str(FXSET_SH), "glass", "reload"]))
        reload_row.add_suffix(reload_btn)

        lg_group.add(self._lg_enabled_sw)
        lg_group.add(self._preset_combo)
        lg_group.add(self._material_combo)
        lg_group.add(self._layers_sw)
        lg_group.add(self._windows_sw)
        lg_group.add(reload_row)
        page.add(lg_group)

        # 3. Optical sliders
        params_group = Adw.PreferencesGroup(title="Ajuste fino óptico")
        slider_specs = [
            ("frost", "Escarcha (Blur / Frost)", "Intensidad de difusión en la capa superior", 0, 100, 2, "%"),
            ("refraction", "Refracción Snell 3D", "Deformación de menisco en bordes curvos", 0, 100, 2, "%"),
            ("dispersion", "Dispersión cromática", "Separación espectral en los bordes", 0, 100, 2, "%"),
            ("bevel", "Ancho de bisel (Bevel)", "Grosor de curvatura en píxeles lógicos", 4, 64, 1, " px"),
            ("rim", "Brillo especular (Rim Light)", "Reflejo direccional Fresnel", 0, 100, 2, "%"),
            ("vibrancy", "Vibrancia de color", "Saturación cromática transmitida", 0, 100, 2, "%"),
            ("contrast", "Contraste óptico", "Ajusta el contraste del vidrio y los reflejos", 50, 180, 2, "%"),
            ("grain", "Grano mineral / Voronoi", "Facetas cristalinas e iridiscencia", 0, 100, 2, "%"),
        ]
        for key, title, sub, mn, mx, st, unit in slider_specs:
            sr = SliderRow(
                title=title,
                subtitle=sub,
                min_val=mn,
                max_val=mx,
                step=st,
                value=float(self._state.get(key, mn)),
                unit=unit,
                on_change=lambda v, k=key: self._set_param(k, int(round(v))),
                debounce_ms=45,
            )
            self._sliders[key] = sr
            params_group.add(sr)
        page.add(params_group)

        # 3.5 Physical Beer-Lambert Optical Glass Color Filter (any color + on/off switch)
        tint_group = Adw.PreferencesGroup(
            title="Color óptico del cristal",
            description="Absorción física Beer–Lambert (filtra la luz sin lavar negros ni reflejos)",
        )
        tint_on = bool(self._state.get("tint_enabled", int(self._state.get("tint_alpha", 5)) > 0))
        from_wall = bool(self._state.get("tint_from_wallpaper", True))

        self._tint_enabled_sw = GuardedSwitchRow(
            title="Cristal de color",
            subtitle="Apágalo para vidrio incoloro 100% neutro",
            icon_name="color-select-symbolic",
            active=tint_on,
            on_toggle=self._on_tint_enabled_toggled,
        )
        tint_group.add(self._tint_enabled_sw)

        self._tint_from_wall_sw = GuardedSwitchRow(
            title="Tomar del fondo",
            subtitle="Sincroniza el tono del cristal con el color extraído del fondo",
            icon_name="preferences-desktop-wallpaper-symbolic",
            active=from_wall,
            on_toggle=self._on_tint_from_wall_toggled,
        )
        self._tint_from_wall_sw.set_visible(tint_on)
        tint_group.add(self._tint_from_wall_sw)

        self._tint_color_row = Adw.ActionRow(
            title="Color del cristal",
            subtitle="Longitud de onda transmitida por el vidrio",
        )
        self._tint_color_row.add_prefix(Gtk.Image.new_from_icon_name("preferences-color-symbolic"))
        self._tint_color_btn = InlineColorPickerButton(
            str(self._state.get("tint_color", "#171F33")),
            title="Color del cristal",
            subtitle="Elige el color óptico que filtra el vidrio",
            on_change=self._on_tint_color_picked,
        )
        self._tint_color_row.add_suffix(self._tint_color_btn)
        self._tint_color_row.set_visible(tint_on and not from_wall)
        tint_group.add(self._tint_color_row)

        tint_sr = SliderRow(
            title="Densidad óptica",
            subtitle="Grosor de absorción Beer–Lambert (0% = cristal incoloro)",
            min_val=0,
            max_val=50,
            step=1,
            value=float(self._state.get("tint_alpha", 5)),
            unit="%",
            on_change=lambda v: self._set_param("tint_alpha", int(round(v))),
            debounce_ms=45,
        )
        tint_sr.set_visible(tint_on)
        self._sliders["tint_alpha"] = tint_sr
        tint_group.add(tint_sr)
        page.add(tint_group)

        # 4. Próximamente
        future_group = Adw.PreferencesGroup(title="Herramientas ópticas futuras")
        future_group.add(ComingSoonRow("Editor integrado de custom.frag", "Edición GLSL con vista previa y detección de errores", "document-edit-symbolic"))
        future_group.add(ComingSoonRow("Excepciones de vidrio por aplicación", "Reglas por clase de ventana", "window-new-symbolic"))
        if has_battery():
            future_group.add(ComingSoonRow("Modo ahorro GPU en batería", "Reducir escarcha y refracción al desconectar cargador", "battery-good-symbolic"))
        page.add(future_group)

        self.refresh()
        return page

    def build_compact_page(self) -> Adw.PreferencesPage:
        """Compact view for Notification & Control Center: Preset, 3 key sliders & quick FX."""
        page = Adw.PreferencesPage(title=self.meta.title, icon_name=self.meta.icon_name)

        lg_group = Adw.PreferencesGroup(title="Liquid Glass 2.0")
        self._lg_enabled_sw = GuardedSwitchRow(
            title="Activar Liquid Glass",
            icon_name="applications-graphics-symbolic",
            active=False,
            on_toggle=self._on_lg_toggled,
        )
        self._preset_combo = Adw.ComboRow(
            title="Preset óptico",
            model=Gtk.StringList.new([lbl for _, lbl in PRESETS]),
        )
        init_preset_idx = next((i for i, (pid, _) in enumerate(PRESETS) if pid == self._state.get("preset")), 1)
        self._preset_combo.set_selected(init_preset_idx)
        self._preset_combo.connect("notify::selected", self._on_preset_changed)

        lg_group.add(self._lg_enabled_sw)
        lg_group.add(self._preset_combo)

        compact_sliders = [
            ("frost", "Escarcha (Frost)", 0, 100, 2, "%"),
            ("contrast", "Contraste", 50, 180, 2, "%"),
            ("rim", "Brillo de borde", 0, 100, 2, "%"),
        ]
        self._sliders.clear()
        for key, title, mn, mx, st, unit in compact_sliders:
            sr = SliderRow(
                title=title,
                min_val=mn,
                max_val=mx,
                step=st,
                value=float(self._state.get(key, mn)),
                unit=unit,
                on_change=lambda v, k=key: self._set_param(k, int(round(v))),
                debounce_ms=45,
            )
            self._sliders[key] = sr
            lg_group.add(sr)

        tint_on = bool(self._state.get("tint_enabled", int(self._state.get("tint_alpha", 5)) > 0))
        from_wall = bool(self._state.get("tint_from_wallpaper", True))

        self._tint_enabled_sw = GuardedSwitchRow(
            title="Color del cristal",
            icon_name="color-select-symbolic",
            active=tint_on,
            on_toggle=self._on_tint_enabled_toggled,
        )
        self._tint_color_row = None
        self._tint_color_btn = InlineColorPickerButton(
            str(self._state.get("tint_color", "#171F33")),
            title="Color del cristal",
            subtitle="Elige el color óptico que filtra el vidrio",
            on_change=self._on_tint_color_picked,
        )
        self._tint_color_btn.set_visible(tint_on and not from_wall)
        self._tint_enabled_sw.add_suffix(self._tint_color_btn)
        lg_group.add(self._tint_enabled_sw)

        self._tint_from_wall_sw = GuardedSwitchRow(
            title="Tomar del fondo",
            icon_name="preferences-desktop-wallpaper-symbolic",
            active=from_wall,
            on_toggle=self._on_tint_from_wall_toggled,
        )
        self._tint_from_wall_sw.set_visible(tint_on)
        lg_group.add(self._tint_from_wall_sw)

        tint_sr = SliderRow(
            title="Densidad óptica",
            min_val=0,
            max_val=50,
            step=1,
            value=float(self._state.get("tint_alpha", 5)),
            unit="%",
            on_change=lambda v: self._set_param("tint_alpha", int(round(v))),
            debounce_ms=45,
        )
        tint_sr.set_visible(tint_on)
        self._sliders["tint_alpha"] = tint_sr
        lg_group.add(tint_sr)
        page.add(lg_group)

        fx_group = Adw.PreferencesGroup(title="Efectos rápidos")
        profiles_row = Adw.ActionRow(title="Perfil visual")
        btn_box = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=6, valign=Gtk.Align.CENTER)
        q_btn = Gtk.Button(label="Calidad")
        q_btn.add_css_class("pill")
        q_btn.add_css_class("suggested-action")
        q_btn.connect("clicked", lambda *_: run_cmd_async([str(FXSET_SH), "quality"], lambda *_: self.refresh()))
        p_btn = Gtk.Button(label="Eco")
        p_btn.add_css_class("pill")
        p_btn.connect("clicked", lambda *_: run_cmd_async([str(FXSET_SH), "performance"], lambda *_: self.refresh()))
        btn_box.append(q_btn)
        btn_box.append(p_btn)
        profiles_row.add_suffix(btn_box)
        fx_group.add(profiles_row)

        self._blur_sw = GuardedSwitchRow(
            title="Desenfoque (Blur)",
            active=True,
            on_toggle=lambda on: run_cmd_async([str(FXSET_SH), "blur", "on" if on else "off"]),
        )
        self._shadow_sw = GuardedSwitchRow(
            title="Sombras",
            active=False,
            on_toggle=lambda on: run_cmd_async([str(FXSET_SH), "shadow", "on" if on else "off"]),
        )
        self._anim_sw = GuardedSwitchRow(
            title="Animaciones",
            active=True,
            on_toggle=lambda on: run_cmd_async([str(FXSET_SH), "anim", "on" if on else "off"]),
        )
        fx_group.add(self._blur_sw)
        fx_group.add(self._shadow_sw)
        fx_group.add(self._anim_sw)
        self._dockfx_section.attach_compact_rows(fx_group, self._dockfx_state)
        page.add(fx_group)

        self.refresh()
        return page

    @staticmethod
    def _get_display():
        from gi.repository import Gdk
        return Gdk.Display.get_default()

    def _query_state(self) -> dict:
        lg = parse_liquidglass_state()
        dfx = fetch_dockfx_state()
        blur_opt = hyprctl_getoption("decoration:blur:enabled")
        shadow_opt = hyprctl_getoption("decoration:shadow:enabled")
        anim_opt = hyprctl_getoption("animations:enabled")
        return {
            "lg": lg,
            "dockfx": dfx,
            "blur": bool(blur_opt.get("int", 1)) if blur_opt else True,
            "shadow": bool(shadow_opt.get("int", 0)) if shadow_opt else False,
            "anim": bool(anim_opt.get("int", 1)) if anim_opt else True,
        }

    def refresh(self) -> None:
        run_bg_async(self._query_state, self._apply_state)

    def _apply_state(self, data: dict | None, err: Exception | None) -> None:
        if err or not data:
            return
        self._updating = True
        try:
            lg = data["lg"]
            self._state = lg
            dfx = data.get("dockfx", {})
            if dfx:
                self._dockfx_state = dfx
            if self._blur_sw:
                self._blur_sw.set_active_silent(data["blur"])
            if self._shadow_sw:
                self._shadow_sw.set_active_silent(data["shadow"])
            if self._anim_sw:
                self._anim_sw.set_active_silent(data["anim"])

            self._dockfx_section.apply_state(dfx)

            if self._lg_enabled_sw:
                self._lg_enabled_sw.set_active_silent(bool(lg.get("enabled", False)))
            if self._preset_combo:
                p_idx = next((i for i, (pid, _) in enumerate(PRESETS) if pid == lg.get("preset")), 1)
                self._preset_combo.set_selected(p_idx)
            if self._material_combo:
                mat = max(0, min(2, int(lg.get("material", 0))))
                self._material_combo.set_selected(mat)
            if self._layers_sw:
                self._layers_sw.set_active_silent(bool(lg.get("layers", True)))
            if self._windows_sw:
                self._windows_sw.set_active_silent(bool(lg.get("windows", False)))
            tint_on = bool(lg.get("tint_enabled", int(lg.get("tint_alpha", 5)) > 0))
            from_wall = bool(lg.get("tint_from_wallpaper", True))
            if self._tint_enabled_sw:
                self._tint_enabled_sw.set_active_silent(tint_on)
            if self._tint_from_wall_sw:
                self._tint_from_wall_sw.set_active_silent(from_wall)
                self._tint_from_wall_sw.set_visible(tint_on)
            if self._tint_color_row:
                self._tint_color_row.set_visible(tint_on and not from_wall)
            if self._tint_color_btn:
                if self._tint_color_row is None:
                    self._tint_color_btn.set_visible(tint_on and not from_wall)
                self._tint_color_btn.set_sensitive(tint_on and not from_wall)
                self._tint_color_btn.set_hex_color_silent(str(lg.get("tint_color", "#171F33")))
            if "tint_alpha" in self._sliders:
                self._sliders["tint_alpha"].set_visible(tint_on)
                self._sliders["tint_alpha"].set_sensitive(tint_on)
            for key, sr in self._sliders.items():
                if key in lg:
                    sr.set_value_silent(float(lg[key]))
        finally:
            self._updating = False

    def _on_lg_toggled(self, enabled: bool) -> None:
        run_cmd_async([str(FXSET_SH), "glass", "on" if enabled else "off"], lambda *_: self.refresh())

    def _on_preset_changed(self, combo: Adw.ComboRow, _param) -> None:
        if self._updating:
            return
        idx = combo.get_selected()
        if 0 <= idx < len(PRESETS):
            preset_id = PRESETS[idx][0]
            run_cmd_async([str(FXSET_SH), "glass", preset_id], lambda *_: self.refresh())

    def _on_material_changed(self, combo: Adw.ComboRow, _param) -> None:
        if self._updating:
            return
        mat = int(combo.get_selected())
        self._set_param("material", mat)

    def _sync_tint_visibility(self) -> None:
        tint_on = bool(self._state.get("tint_enabled", True))
        from_wall = bool(self._state.get("tint_from_wallpaper", True))
        if self._tint_from_wall_sw:
            self._tint_from_wall_sw.set_visible(tint_on)
        if self._tint_color_row:
            self._tint_color_row.set_visible(tint_on and not from_wall)
        if self._tint_color_btn:
            if self._tint_color_row is None:
                self._tint_color_btn.set_visible(tint_on and not from_wall)
            self._tint_color_btn.set_sensitive(tint_on and not from_wall)
        if "tint_alpha" in self._sliders:
            self._sliders["tint_alpha"].set_visible(tint_on)
            self._sliders["tint_alpha"].set_sensitive(tint_on)

    def _read_wallpaper_primary_hex(self) -> str | None:
        import re

        mat_path = AGS_STATE_DIR / "scss" / "_material.scss"
        if not mat_path.exists():
            return None
        try:
            txt = mat_path.read_text(encoding="utf-8", errors="ignore")
            m = re.search(r"^\s*\$primary\s*:\s*(#[0-9a-fA-F]{6})\s*;", txt, re.MULTILINE)
            if m:
                return m.group(1).upper()
        except Exception:
            pass
        return None

    def _on_tint_enabled_toggled(self, enabled: bool) -> None:
        if self._updating:
            return
        self._state["tint_enabled"] = bool(enabled)
        self._sync_tint_visibility()
        self._set_param("tint_enabled", bool(enabled))
        if enabled and bool(self._state.get("tint_from_wallpaper", True)):
            wall_hex = self._read_wallpaper_primary_hex()
            if wall_hex:
                self._state["tint_color"] = wall_hex
                if self._tint_color_btn:
                    self._tint_color_btn.set_hex_color_silent(wall_hex)
                self._set_param("tint_color", wall_hex)

    def _on_tint_from_wall_toggled(self, enabled: bool) -> None:
        if self._updating:
            return
        self._state["tint_from_wallpaper"] = bool(enabled)
        self._sync_tint_visibility()
        self._set_param("tint_from_wallpaper", bool(enabled))
        if enabled:
            wall_hex = self._read_wallpaper_primary_hex()
            if wall_hex:
                self._state["tint_color"] = wall_hex
                if self._tint_color_btn:
                    self._tint_color_btn.set_hex_color_silent(wall_hex)
                self._set_param("tint_color", wall_hex)

    def _on_tint_color_picked(self, hex_val: str) -> None:
        if self._updating:
            return
        self._state["tint_color"] = hex_val
        self._set_param("tint_color", hex_val)

    def _set_param(self, key: str, value: int | bool | str) -> None:
        self._state[key] = value
        if key == "tint_enabled":
            h_alpha = int(self._state.get("tint_alpha", 5)) if value else 0
            run_bg_async(lambda: hyprctl_batch([f"keyword plugin:liquidglass:tint_alpha {h_alpha}", "liquidglass damage"]))
        elif key == "tint_from_wallpaper":
            pass
        elif key == "tint_alpha":
            effective = int(value) if self._state.get("tint_enabled", True) else 0
            run_bg_async(lambda: hyprctl_batch([f"keyword plugin:liquidglass:tint_alpha {effective}", "liquidglass damage"]))
        elif key == "tint_color":
            clean_hex = str(value).strip().lstrip("#").upper()
            run_bg_async(lambda c=clean_hex: hyprctl_batch([f"keyword plugin:liquidglass:tint_color {c}", "liquidglass damage"]))
        else:
            h_val = (1 if value else 0) if isinstance(value, bool) else value
            run_bg_async(lambda: hyprctl_batch([f"keyword plugin:liquidglass:{key} {h_val}", "liquidglass damage"]))
        if ags_is_running():
            if isinstance(value, bool):
                js_val = "true" if value else "false"
            elif isinstance(value, str):
                js_val = json.dumps(value)
            else:
                js_val = str(value)
            ags_eval(f"globalThis.liquidGlass?.setParam('{key}', {js_val})")
        else:
            # Persist directly if AGS is not running
            def _fallback_apply() -> None:
                cur = parse_liquidglass_state()
                cur[key] = value
                LIQUIDGLASS_JSON.parent.mkdir(parents=True, exist_ok=True)
                LIQUIDGLASS_JSON.write_text(json.dumps(cur, indent=2) + "\n", encoding="utf-8")
                turing_ctl = AGS_CONFIG_DIR / "scripts" / "rings" / "turing-conf"
                eff_tint = cur.get("tint_alpha", 5) if cur.get("tint_enabled", True) else 0
                block = (
                    "# Anillo 2: Liquid Glass 2.0\n"
                    "plugin {\n"
                    "    liquidglass {\n"
                    f"        enabled = {1 if cur.get('enabled') else 0}\n"
                    f"        layers = {1 if cur.get('layers', True) else 0}\n"
                    f"        windows = {1 if cur.get('windows') else 0}\n"
                    f"        material = {cur.get('material', 0)}\n"
                    f"        frost = {cur.get('frost', 78)}\n"
                    f"        refraction = {cur.get('refraction', 68)}\n"
                    f"        dispersion = {cur.get('dispersion', 40)}\n"
                    f"        bevel = {cur.get('bevel', 22)}\n"
                    f"        rim = {cur.get('rim', 75)}\n"
                    f"        vibrancy = {cur.get('vibrancy', 22)}\n"
                    f"        contrast = {cur.get('contrast', 105)}\n"
                    f"        grain = {cur.get('grain', 62)}\n"
                    f"        tint_alpha = {eff_tint}\n"
                    f"        tint_color = {str(cur.get('tint_color', '#171F33')).lstrip('#')}\n"
                    "    }\n"
                    "}"
                )
                import subprocess
                from ..core.runner import build_clean_env
                subprocess.run(
                    [str(turing_ctl), "set-section", "LIQUIDGLASS"],
                    input=block,
                    text=True,
                    env=build_clean_env(),
                    check=False,
                )

            run_bg_async(_fallback_apply)
