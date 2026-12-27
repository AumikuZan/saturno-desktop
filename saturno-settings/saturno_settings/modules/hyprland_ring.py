"""Hyprland & Windows (Ring 0: hyprset, floatset, App Rules & Coarsarius Bar Plugin) module."""

from __future__ import annotations

import re
import subprocess
from dataclasses import dataclass

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")
from gi.repository import Adw, Gtk

from ..core.module_base import ModuleMeta, SearchEntry, SettingsModule
from ..core.runner import (
    AGS_CONFIG_DIR,
    HYPR_CONFIG_DIR,
    build_clean_env,
    hyprctl_getoption,
    hyprctl_json,
    hyprctl_keyword,
    launch_detached,
    run_bg_async,
    run_cmd,
    run_cmd_async,
    saturno_settings_cmd,
)
from ..core.widgets import ComingSoonRow, GuardedSwitchRow, SliderRow

HYPRSET_SH = AGS_CONFIG_DIR / "scripts" / "rings" / "hyprset"
FLOATSET_SH = AGS_CONFIG_DIR / "scripts" / "rings" / "floatset"
TURING_CTL = AGS_CONFIG_DIR / "scripts" / "rings" / "turing-conf"
TURING_CONF = HYPR_CONFIG_DIR / "Turing.conf"

LAYOUTS = ["dwindle", "master"]

APP_RULE_MODES: list[tuple[str, str]] = [
    ("inherit", "Heredar global"),
    ("float", "Flotante (Ventana)"),
    ("tile", "Mosaico (Tile)"),
]
_MODE_LABELS = dict(APP_RULE_MODES)

APP_RULE_WORKSPACES: list[tuple[int | None, str]] = [
    (None, "Sin asignar"),
    *[(i, f"Escritorio {i}") for i in range(1, 11)],
]

APP_RULE_OPACITIES: list[tuple[float | None, str]] = [
    (None, "Por defecto (100%)"),
    (0.95, "95%"),
    (0.90, "90%"),
    (0.85, "85%"),
    (0.80, "80%"),
    (0.75, "75%"),
]


@dataclass
class AppRule:
    app_class: str
    mode: str = "inherit"  # inherit | float | tile
    workspace: int | None = None
    opacity: float | None = None

    def is_effective(self) -> bool:
        return bool(self.app_class.strip()) and (
            self.mode in ("float", "tile")
            or self.workspace is not None
            or self.opacity is not None
        )

    def summary(self) -> str:
        parts: list[str] = []
        if self.mode in ("float", "tile"):
            parts.append(_MODE_LABELS[self.mode])
        if self.workspace is not None:
            parts.append(f"Escritorio {self.workspace}")
        if self.opacity is not None:
            parts.append(f"Opacidad {int(round(self.opacity * 100))}%")
        return " · ".join(parts) if parts else "Sin efectos"


def _sanitize_class_name(raw: str) -> str:
    cleaned = raw.strip().replace("\n", "").replace("\r", "").replace(";", "").replace(",", "")
    return cleaned


def _class_to_hypr_regex(app_class: str) -> str:
    if app_class.startswith("^"):
        return app_class
    return f"^({re.escape(app_class)})$"


def _extract_turing_section(section_name: str, conf_path=TURING_CONF) -> str:
    if not conf_path.exists():
        return ""
    text = conf_path.read_text(encoding="utf-8", errors="ignore")
    start_marker = f"# >>> TURING:{section_name}"
    end_marker = f"# <<< TURING:{section_name}"
    lines: list[str] = []
    inside = False
    for line in text.splitlines():
        s = line.strip()
        if s == start_marker:
            inside = True
            continue
        if s == end_marker:
            break
        if inside:
            lines.append(line)
    return "\n".join(lines)


def parse_app_rules(section_text: str) -> list[AppRule]:
    """Parse structured `# @app-rule ...` entries from TURING:APP_RULES."""
    rules: list[AppRule] = []
    seen: set[str] = set()
    meta_re = re.compile(
        r"^#\s*@app-rule\s+class=(\S+)\s+mode=(inherit|float|tile)\s+workspace=(\S+)\s+opacity=(\S+)\s*$"
    )
    for line in section_text.splitlines():
        m = meta_re.match(line.strip())
        if not m:
            continue
        cls = _sanitize_class_name(m.group(1))
        if not cls or cls.lower() in seen:
            continue
        mode = m.group(2)
        ws_raw = m.group(3)
        op_raw = m.group(4)
        ws: int | None = None
        if ws_raw.isdigit() and 1 <= int(ws_raw) <= 99:
            ws = int(ws_raw)
        op: float | None = None
        if op_raw not in ("none", "default", "1.00", "1.0", "1"):
            try:
                val = float(op_raw)
                if 0.2 <= val < 1.0:
                    op = round(val, 2)
            except ValueError:
                pass
        rule = AppRule(app_class=cls, mode=mode, workspace=ws, opacity=op)
        if rule.is_effective():
            seen.add(cls.lower())
            rules.append(rule)
    return rules


def render_app_rules(rules: list[AppRule]) -> str:
    """Serialize AppRule list into valid Hyprland windowrulev2 directives."""
    lines = ["# Anillo 0: Reglas por aplicación (Saturno Settings)"]
    for rule in rules:
        cls = _sanitize_class_name(rule.app_class)
        if not cls or not rule.is_effective():
            continue
        ws_tok = str(rule.workspace) if rule.workspace is not None else "none"
        op_tok = f"{rule.opacity:.2f}" if rule.opacity is not None else "none"
        regex = _class_to_hypr_regex(cls)
        lines.append(f"# @app-rule class={cls} mode={rule.mode} workspace={ws_tok} opacity={op_tok}")
        if rule.mode == "float":
            lines.append(f"windowrulev2 = float, class:{regex}")
        elif rule.mode == "tile":
            lines.append(f"windowrulev2 = tile, class:{regex}")
        if rule.workspace is not None:
            lines.append(f"windowrulev2 = workspace {rule.workspace}, class:{regex}")
        if rule.opacity is not None:
            lines.append(f"windowrulev2 = opacity {rule.opacity:.2f} {rule.opacity:.2f}, class:{regex}")
    return "\n".join(lines)


def load_app_rules(conf_path=TURING_CONF) -> list[AppRule]:
    return parse_app_rules(_extract_turing_section("APP_RULES", conf_path=conf_path))


def save_app_rules(rules: list[AppRule], reload_hypr: bool = True) -> bool:
    """Persist APP_RULES atomically via turing-conf and reload Hyprland cleanly."""
    payload = render_app_rules(rules) + "\n"
    try:
        proc = subprocess.run(
            [str(TURING_CTL), "set-section", "APP_RULES"],
            input=payload,
            text=True,
            capture_output=True,
            timeout=4.0,
            env=build_clean_env(),
            check=False,
        )
        if proc.returncode != 0:
            return False
    except Exception:
        return False

    if reload_hypr:
        run_cmd(["hyprctl", "reload"], timeout=3.0)
    return True


def _list_open_window_classes() -> list[str]:
    clients = hyprctl_json("clients")
    if not isinstance(clients, list):
        return []
    seen: set[str] = set()
    classes: list[str] = []
    for c in clients:
        if not isinstance(c, dict):
            continue
        cls = _sanitize_class_name(str(c.get("class") or ""))
        if not cls or cls.startswith("dev.saturno.Settings"):
            continue
        key = cls.lower()
        if key not in seen:
            seen.add(key)
            classes.append(cls)
    classes.sort(key=str.lower)
    return classes


def _is_global_float_enabled() -> bool:
    section = _extract_turing_section("WINDOWS")
    for line in section.splitlines():
        s = line.strip()
        if s.startswith("windowrulev2") and "float" in s and "class:.*" in s:
            return True
    return False


def _set_hyprbars_param(key: str, val: object) -> None:
    full_key = f"plugin:hyprbars:{key}"
    hyprctl_keyword(full_key, val)
    run_cmd([str(TURING_CTL), "set-kv", "HYPRBARS", full_key, str(val)], timeout=3.0)


class HyprlandRingModule(SettingsModule):
    meta = ModuleMeta(
        id="hyprland_ring",
        title="Ventanas y mosaico",
        subtitle_default="Hyprland: tiling, flotante, gaps, bordes y Coarsarius Bar Plugin",
        icon_name="focus-windows-symbolic",
        badge_style="amber",
        aliases=("hyprland", "hypr", "windows", "ventanas", "coarsarius", "coarsarius-bar", "hyprbars", "rings0", "anillo0"),
        section="escritorio",
        order=40,
    )

    def __init__(self) -> None:
        super().__init__()
        self._updating: bool = False
        self._float_sw: GuardedSwitchRow | None = None
        self._layout_combo: Adw.ComboRow | None = None
        self._gaps_in: SliderRow | None = None
        self._gaps_out: SliderRow | None = None
        self._border_size: SliderRow | None = None
        self._rounding: SliderRow | None = None

        self._hb_enabled: GuardedSwitchRow | None = None
        self._hb_title: GuardedSwitchRow | None = None
        self._hb_blur: GuardedSwitchRow | None = None
        self._hb_touch: GuardedSwitchRow | None = None
        self._hb_sliders: dict[str, SliderRow] = {}

        # Per-application rules state & widgets
        self._app_rules: list[AppRule] = []
        self._open_classes: list[str] = []
        self._rule_picker_combo: Adw.ComboRow | None = None
        self._rule_class_entry: Adw.EntryRow | None = None
        self._rule_mode_combo: Adw.ComboRow | None = None
        self._rule_ws_combo: Adw.ComboRow | None = None
        self._rule_opacity_combo: Adw.ComboRow | None = None
        self._rules_list_group: Adw.PreferencesGroup | None = None
        self._rules_list_rows: list[Gtk.Widget] = []

        self._summary_cache: str = self.meta.subtitle_default

    def get_live_summary(self) -> str:
        return self._summary_cache

    def get_search_entries(self) -> list[SearchEntry]:
        return [
            SearchEntry(self.meta.id, "Modo flotante global (floatset)", "Alternar entre ventanas flotantes y mosaico", ("flotante", "tiling", "mosaico", "floatset"), "focus-windows-symbolic"),
            SearchEntry(self.meta.id, "Gaps, bordes y redondeo (hyprset)", "Espaciado interior/exterior y esquinas redondeadas", ("gaps", "bordes", "rounding", "dwindle", "master", "hyprset"), "zoom-fit-best-symbolic"),
            SearchEntry(self.meta.id, "Coarsarius Bar Plugin y toque en borde", "Barra de título, opacidad, tinte tiling y redimensión táctil", ("coarsarius", "coarsarius bar", "hyprbars", "titulo", "touch_resize", "borde"), "window-new-symbolic"),
            SearchEntry(self.meta.id, "Reglas por aplicación", "Asignar flotante, mosaico, escritorio u opacidad por clase", ("reglas", "workspaces", "windowrule", "aplicacion", "clase", "opacidad"), "view-paged-symbolic"),
        ]

    def build_page(self) -> Adw.PreferencesPage:
        page = Adw.PreferencesPage(title=self.meta.title, icon_name=self.meta.icon_name)

        # 1. Geometría y Layout (Anillo 0)
        geom_group = Adw.PreferencesGroup(title="Geometría y mosaico (Anillo 0)")
        self._float_sw = GuardedSwitchRow(
            title="Modo flotante global (floatset)",
            subtitle="Aplica al escritorio actual y a ventanas nuevas (sin mover otros escritorios)",
            icon_name="focus-windows-symbolic",
            active=False,
            on_toggle=lambda on: run_cmd_async([str(FLOATSET_SH), "on" if on else "off"], lambda *_: self.refresh()),
        )
        self._layout_combo = Adw.ComboRow(
            title="Algoritmo de mosaico (Layout)",
            subtitle="general:layout",
            model=Gtk.StringList.new(["Dwindle (Espiral)", "Master (Principal + pila)"]),
        )
        self._layout_combo.connect("notify::selected", self._on_layout_changed)

        self._gaps_in = SliderRow(
            title="Gaps interiores",
            subtitle="Separación entre ventanas en mosaico",
            min_val=0,
            max_val=30,
            step=1,
            value=4,
            unit=" px",
            on_change=lambda _v: self._apply_gaps(),
        )
        self._gaps_out = SliderRow(
            title="Gaps exteriores",
            subtitle="Margen respecto a los bordes del monitor",
            min_val=0,
            max_val=40,
            step=1,
            value=8,
            unit=" px",
            on_change=lambda _v: self._apply_gaps(),
        )
        self._border_size = SliderRow(
            title="Grosor de borde",
            min_val=0,
            max_val=8,
            step=1,
            value=2,
            unit=" px",
            on_change=lambda v: run_cmd_async([str(HYPRSET_SH), "border", str(int(round(v)))]),
        )
        self._rounding = SliderRow(
            title="Redondeo de esquinas",
            min_val=0,
            max_val=28,
            step=1,
            value=10,
            unit=" px",
            on_change=lambda v: run_cmd_async([str(HYPRSET_SH), "rounding", str(int(round(v)))]),
        )
        for w in (self._float_sw, self._layout_combo, self._gaps_in, self._gaps_out, self._border_size, self._rounding):
            geom_group.add(w)
        page.add(geom_group)

        # 2. Reglas por aplicación (TURING:APP_RULES)
        rules_editor_group = Adw.PreferencesGroup(
            title="Reglas por aplicación",
            description="Define si una app abre siempre en ventana flotante, mosaico, en un escritorio fijo o con opacidad propia",
        )

        self._rule_picker_combo = Adw.ComboRow(
            title="Detectar ventana abierta",
            subtitle="Selecciona una app abierta para rellenar su clase automáticamente",
            model=Gtk.StringList.new(["Seleccionar ventana abierta..."]),
        )
        self._rule_picker_combo.connect("notify::selected", self._on_open_class_picked)
        refresh_cls_btn = Gtk.Button(icon_name="view-refresh-symbolic", tooltip_text="Actualizar ventanas abiertas")
        refresh_cls_btn.set_valign(Gtk.Align.CENTER)
        refresh_cls_btn.add_css_class("flat")
        refresh_cls_btn.connect("clicked", lambda *_: self.refresh())
        self._rule_picker_combo.add_suffix(refresh_cls_btn)
        rules_editor_group.add(self._rule_picker_combo)

        self._rule_class_entry = Adw.EntryRow(title="Clase de aplicación (ej. firefox, kitty, org.kde.dolphin)")
        rules_editor_group.add(self._rule_class_entry)

        self._rule_mode_combo = Adw.ComboRow(
            title="Modo de ventana",
            subtitle="Sobrescribe el modo global para esta aplicación",
            model=Gtk.StringList.new([lbl for _, lbl in APP_RULE_MODES]),
        )
        self._rule_mode_combo.set_selected(1)  # Default to Flotante (Ventana)
        rules_editor_group.add(self._rule_mode_combo)

        self._rule_ws_combo = Adw.ComboRow(
            title="Escritorio asignado",
            subtitle="Opcional: abrir siempre en un escritorio específico",
            model=Gtk.StringList.new([lbl for _, lbl in APP_RULE_WORKSPACES]),
        )
        rules_editor_group.add(self._rule_ws_combo)

        self._rule_opacity_combo = Adw.ComboRow(
            title="Opacidad de ventana",
            subtitle="Opcional: transparencia personalizada para esta aplicación",
            model=Gtk.StringList.new([lbl for _, lbl in APP_RULE_OPACITIES]),
        )
        rules_editor_group.add(self._rule_opacity_combo)

        actions_row = Adw.ActionRow(
            title="Aplicar en Turing.conf",
            subtitle="Persiste en TURING:APP_RULES y recarga Hyprland sin mover ventanas abiertas",
        )
        actions_row.add_prefix(Gtk.Image.new_from_icon_name("view-paged-symbolic"))
        btn_box = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8, valign=Gtk.Align.CENTER)
        clear_btn = Gtk.Button(label="Limpiar")
        clear_btn.add_css_class("pill")
        clear_btn.connect("clicked", lambda *_: self._reset_rule_form())
        save_btn = Gtk.Button(label="Guardar regla")
        save_btn.add_css_class("pill")
        save_btn.add_css_class("suggested-action")
        save_btn.connect("clicked", lambda *_: self._on_save_app_rule())
        btn_box.append(clear_btn)
        btn_box.append(save_btn)
        actions_row.add_suffix(btn_box)
        rules_editor_group.add(actions_row)
        page.add(rules_editor_group)

        self._rules_list_group = Adw.PreferencesGroup(title="Reglas activas por aplicación")
        page.add(self._rules_list_group)
        self._render_app_rules_rows()

        # 3. Coarsarius Bar Plugin
        hb_group = Adw.PreferencesGroup(
            title="Coarsarius Bar Plugin",
            description="Barras de ventana personalizadas y redimensión táctil en bordes",
        )
        self._hb_enabled = GuardedSwitchRow(
            title="Activar Coarsarius Bar Plugin",
            subtitle="plugin:hyprbars:enabled",
            active=True,
            on_toggle=lambda on: run_bg_async(lambda: _set_hyprbars_param("enabled", 1 if on else 0)),
        )
        self._hb_title = GuardedSwitchRow(
            title="Mostrar título de ventana",
            subtitle="plugin:hyprbars:bar_title_enabled",
            active=True,
            on_toggle=lambda on: run_bg_async(lambda: _set_hyprbars_param("bar_title_enabled", 1 if on else 0)),
        )
        self._hb_blur = GuardedSwitchRow(
            title="Desenfoque en Coarsarius Bar",
            subtitle="plugin:hyprbars:bar_blur",
            active=False,
            on_toggle=lambda on: run_bg_async(lambda: _set_hyprbars_param("bar_blur", 1 if on else 0)),
        )
        self._hb_touch = GuardedSwitchRow(
            title="Redimensión táctil en bordes",
            subtitle="plugin:hyprbars:touch_resize_on_border",
            active=True,
            on_toggle=lambda on: run_bg_async(lambda: _set_hyprbars_param("touch_resize_on_border", 1 if on else 0)),
        )
        for w in (self._hb_enabled, self._hb_title, self._hb_blur, self._hb_touch):
            hb_group.add(w)

        hb_slider_specs = [
            ("bar_height", "Altura de barra", 10, 40, 1, 0, " px"),
            ("bar_opacity", "Opacidad de barra", 0.1, 1.0, 0.05, 2, ""),
            ("tiling_tint_strength", "Fuerza tinte en tiling", 0.0, 1.0, 0.05, 2, ""),
            ("bar_text_size", "Tamaño de texto", 8, 20, 1, 0, " pt"),
            ("touch_border_grab_outer", "Agarre táctil exterior", 8, 48, 2, 0, " px"),
            ("touch_border_grab_inner", "Agarre táctil interior", 2, 24, 1, 0, " px"),
            ("touch_border_corner_size", "Zona táctil de esquina", 16, 64, 2, 0, " px"),
        ]
        for key, title, mn, mx, st, dig, unit in hb_slider_specs:
            sr = SliderRow(
                title=title,
                min_val=mn,
                max_val=mx,
                step=st,
                digits=dig,
                value=mn,
                unit=unit,
                on_change=lambda v, k=key, d=dig: run_bg_async(
                    lambda: _set_hyprbars_param(k, round(v, d) if d > 0 else int(round(v)))
                ),
            )
            self._hb_sliders[key] = sr
            hb_group.add(sr)
        page.add(hb_group)

        # 4. Gestión avanzada de Hyprland
        future_group = Adw.PreferencesGroup(title="Gestión avanzada de Hyprland")
        shortcuts_row = Adw.ActionRow(
            title="Editor visual de atajos del sistema",
            subtitle="Preconfiguraciones (Turing / Windows), conjuntos propios y captura de teclas",
            activatable=True,
        )
        shortcuts_row.add_prefix(Gtk.Image.new_from_icon_name("input-keyboard-symbolic"))
        shortcuts_row.add_suffix(Gtk.Image.new_from_icon_name("go-next-symbolic"))
        shortcuts_row.connect("activated", self._open_shortcuts_editor)
        future_group.add(shortcuts_row)
        effects_row = Adw.ActionRow(
            title="Animaciones de ventanas y Dock (DockFX)",
            subtitle="Configurar estilos Genie, Fold, Scale y Liquid Glass en Efectos visuales",
            activatable=True,
        )
        effects_row.add_prefix(Gtk.Image.new_from_icon_name("applications-graphics-symbolic"))
        effects_row.add_suffix(Gtk.Image.new_from_icon_name("go-next-symbolic"))
        effects_row.connect("activated", self._open_visual_effects)
        future_group.add(effects_row)
        future_group.add(ComingSoonRow("Workspaces especiales", "Configurar cajones scratchpad y márgenes", "view-dual-symbolic"))
        page.add(future_group)

        self.refresh()
        return page

    def _query_state(self) -> dict:
        def _opt_num(key: str, default: float) -> float:
            d = hyprctl_getoption(key)
            if not d:
                return default
            if "int" in d:
                return float(d["int"])
            if "float" in d:
                return float(d["float"])
            return default

        def _opt_str(key: str, default: str) -> str:
            d = hyprctl_getoption(key)
            return str(d.get("str", default)) if d else default

        def _opt_gaps(key: str, default: int) -> int:
            d = hyprctl_getoption(key)
            if not d:
                return default
            if "custom" in d:
                try:
                    return int(str(d["custom"]).split()[0])
                except Exception:
                    pass
            return int(d.get("int", default))

        return {
            "floating": _is_global_float_enabled(),
            "layout": _opt_str("general:layout", "dwindle"),
            "gaps_in": _opt_gaps("general:gaps_in", 4),
            "gaps_out": _opt_gaps("general:gaps_out", 8),
            "border_size": int(_opt_num("general:border_size", 2)),
            "rounding": int(_opt_num("decoration:rounding", 10)),
            "hb_enabled": bool(_opt_num("plugin:hyprbars:enabled", 1)),
            "hb_title": bool(_opt_num("plugin:hyprbars:bar_title_enabled", 1)),
            "hb_blur": bool(_opt_num("plugin:hyprbars:bar_blur", 0)),
            "hb_touch": bool(_opt_num("plugin:hyprbars:touch_resize_on_border", 1)),
            "bar_height": _opt_num("plugin:hyprbars:bar_height", 15),
            "bar_opacity": _opt_num("plugin:hyprbars:bar_opacity", 0.72),
            "tiling_tint_strength": _opt_num("plugin:hyprbars:tiling_tint_strength", 0.28),
            "bar_text_size": _opt_num("plugin:hyprbars:bar_text_size", 10),
            "touch_border_grab_outer": _opt_num("plugin:hyprbars:touch_border_grab_outer", 22),
            "touch_border_grab_inner": _opt_num("plugin:hyprbars:touch_border_grab_inner", 6),
            "touch_border_corner_size": _opt_num("plugin:hyprbars:touch_border_corner_size", 36),
            "app_rules": load_app_rules(),
            "open_classes": _list_open_window_classes(),
        }

    def refresh(self) -> None:
        run_bg_async(self._query_state, self._apply_state)

    def _apply_state(self, data: dict | None, err: Exception | None) -> None:
        if err or not data:
            return
        self._updating = True
        try:
            mode_txt = "Flotante" if data["floating"] else "Mosaico"
            rules = data.get("app_rules", [])
            rules_suffix = f" · {len(rules)} reglas" if rules else ""
            self._summary_cache = (
                f"{mode_txt} ({data['layout']}) · Gaps {data['gaps_in']}/{data['gaps_out']} · Radio {data['rounding']}px{rules_suffix}"
            )

            if self._float_sw:
                self._float_sw.set_active_silent(data["floating"])
            if self._layout_combo:
                self._layout_combo.set_selected(0 if data["layout"] == "dwindle" else 1)
            if self._gaps_in:
                self._gaps_in.set_value_silent(data["gaps_in"])
            if self._gaps_out:
                self._gaps_out.set_value_silent(data["gaps_out"])
            if self._border_size:
                self._border_size.set_value_silent(data["border_size"])
            if self._rounding:
                self._rounding.set_value_silent(data["rounding"])

            if self._hb_enabled:
                self._hb_enabled.set_active_silent(data["hb_enabled"])
            if self._hb_title:
                self._hb_title.set_active_silent(data["hb_title"])
            if self._hb_blur:
                self._hb_blur.set_active_silent(data["hb_blur"])
            if self._hb_touch:
                self._hb_touch.set_active_silent(data["hb_touch"])

            for key, sr in self._hb_sliders.items():
                if key in data:
                    sr.set_value_silent(float(data[key]))

            self._app_rules = list(rules)
            self._open_classes = list(data.get("open_classes", []))
            if self._rule_picker_combo is not None:
                labels = ["Seleccionar ventana abierta...", *self._open_classes]
                self._rule_picker_combo.set_model(Gtk.StringList.new(labels))
                self._rule_picker_combo.set_selected(0)
            self._render_app_rules_rows()
        finally:
            self._updating = False

    def _render_app_rules_rows(self) -> None:
        if self._rules_list_group is None:
            return
        for row in self._rules_list_rows:
            self._rules_list_group.remove(row)
        self._rules_list_rows.clear()

        if not self._app_rules:
            empty = Adw.ActionRow(
                title="Sin reglas personalizadas",
                subtitle="Añade arriba una clase (por ejemplo firefox o kitty) para forzar flotante, mosaico o escritorio",
            )
            empty.add_prefix(Gtk.Image.new_from_icon_name("view-paged-symbolic"))
            self._rules_list_group.add(empty)
            self._rules_list_rows.append(empty)
            return

        for rule in self._app_rules:
            row = Adw.ActionRow(title=rule.app_class, subtitle=rule.summary())
            row.add_prefix(Gtk.Image.new_from_icon_name("application-x-executable-symbolic"))

            edit_btn = Gtk.Button(icon_name="document-edit-symbolic", tooltip_text="Cargar en el formulario")
            edit_btn.set_valign(Gtk.Align.CENTER)
            edit_btn.add_css_class("flat")
            edit_btn.connect("clicked", lambda _b, r=rule: self._load_rule_into_form(r))

            del_btn = Gtk.Button(icon_name="user-trash-symbolic", tooltip_text="Eliminar regla")
            del_btn.set_valign(Gtk.Align.CENTER)
            del_btn.add_css_class("flat")
            del_btn.add_css_class("destructive-action")
            del_btn.connect("clicked", lambda _b, cls=rule.app_class: self._on_delete_app_rule(cls))

            row.add_suffix(edit_btn)
            row.add_suffix(del_btn)
            self._rules_list_group.add(row)
            self._rules_list_rows.append(row)

    def _on_open_class_picked(self, combo: Adw.ComboRow, _param) -> None:
        if self._updating or self._rule_class_entry is None:
            return
        idx = combo.get_selected()
        if idx > 0 and idx - 1 < len(self._open_classes):
            self._rule_class_entry.set_text(self._open_classes[idx - 1])

    def _load_rule_into_form(self, rule: AppRule) -> None:
        self._updating = True
        try:
            if self._rule_class_entry is not None:
                self._rule_class_entry.set_text(rule.app_class)
            if self._rule_mode_combo is not None:
                m_idx = next((i for i, (k, _) in enumerate(APP_RULE_MODES) if k == rule.mode), 0)
                self._rule_mode_combo.set_selected(m_idx)
            if self._rule_ws_combo is not None:
                w_idx = next((i for i, (ws, _) in enumerate(APP_RULE_WORKSPACES) if ws == rule.workspace), 0)
                self._rule_ws_combo.set_selected(w_idx)
            if self._rule_opacity_combo is not None:
                o_idx = next(
                    (
                        i
                        for i, (op, _) in enumerate(APP_RULE_OPACITIES)
                        if (op is None and rule.opacity is None)
                        or (op is not None and rule.opacity is not None and abs(op - rule.opacity) < 0.01)
                    ),
                    0,
                )
                self._rule_opacity_combo.set_selected(o_idx)
        finally:
            self._updating = False

    def _reset_rule_form(self) -> None:
        self._updating = True
        try:
            if self._rule_picker_combo is not None:
                self._rule_picker_combo.set_selected(0)
            if self._rule_class_entry is not None:
                self._rule_class_entry.set_text("")
            if self._rule_mode_combo is not None:
                self._rule_mode_combo.set_selected(1)
            if self._rule_ws_combo is not None:
                self._rule_ws_combo.set_selected(0)
            if self._rule_opacity_combo is not None:
                self._rule_opacity_combo.set_selected(0)
        finally:
            self._updating = False

    def _on_save_app_rule(self) -> None:
        if self._rule_class_entry is None:
            return
        cls = _sanitize_class_name(self._rule_class_entry.get_text())
        if not cls:
            return
        mode = APP_RULE_MODES[self._rule_mode_combo.get_selected()][0] if self._rule_mode_combo else "inherit"
        ws = APP_RULE_WORKSPACES[self._rule_ws_combo.get_selected()][0] if self._rule_ws_combo else None
        op = APP_RULE_OPACITIES[self._rule_opacity_combo.get_selected()][0] if self._rule_opacity_combo else None
        new_rule = AppRule(app_class=cls, mode=mode, workspace=ws, opacity=op)
        if not new_rule.is_effective():
            return

        updated = [r for r in self._app_rules if r.app_class.lower() != cls.lower()]
        updated.append(new_rule)
        updated.sort(key=lambda r: r.app_class.lower())
        self._app_rules = updated
        self._render_app_rules_rows()
        self._reset_rule_form()
        run_bg_async(lambda rules=list(updated): save_app_rules(rules, reload_hypr=True), lambda *_: self.refresh())

    def _on_delete_app_rule(self, app_class: str) -> None:
        updated = [r for r in self._app_rules if r.app_class.lower() != app_class.lower()]
        self._app_rules = updated
        self._render_app_rules_rows()
        run_bg_async(lambda rules=list(updated): save_app_rules(rules, reload_hypr=True), lambda *_: self.refresh())

    def _apply_gaps(self) -> None:
        if self._updating or not self._gaps_in or not self._gaps_out:
            return
        gi_val = int(round(self._gaps_in.get_value()))
        go_val = int(round(self._gaps_out.get_value()))
        run_cmd_async([str(HYPRSET_SH), "gaps", str(gi_val), str(go_val)])

    def _on_layout_changed(self, combo: Adw.ComboRow, _param) -> None:
        if self._updating:
            return
        layout = LAYOUTS[combo.get_selected()]
        run_cmd_async([str(HYPRSET_SH), "layout", layout])

    def _open_shortcuts_editor(self, row: Adw.ActionRow) -> None:
        root = row.get_root()
        if root is not None and hasattr(root, "select_module"):
            root.select_module("shortcuts", push_nav=True)
            return
        launch_detached(saturno_settings_cmd("--shortcuts"))

    def _open_visual_effects(self, row: Adw.ActionRow) -> None:
        root = row.get_root()
        if root is not None and hasattr(root, "select_module"):
            root.select_module("liquid_glass", push_nav=True)
            return
        launch_detached(saturno_settings_cmd("--glass"))
