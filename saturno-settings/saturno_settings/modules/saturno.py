"""Saturno — Ring 1 Settings module (Unified Bars N, Widgets per Bar, and Interactive Edit Mode)."""

from __future__ import annotations

import json
import os
import socket
from pathlib import Path

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")
from gi.repository import Adw, GLib, Gtk

from ..core.hardware import has_touchscreen, has_yogabook_deck
from ..core.module_base import ModuleMeta, SearchEntry, SettingsModule
from ..core.runner import AGS_CONFIG_DIR, AGS_STATE_DIR, ags_eval, ags_is_running, run_bg_async, run_cmd_async
from ..core.widgets import ComingSoonRow, GuardedSwitchRow, InlineModalDialog, SliderRow

POSITIONS_JSON = AGS_CONFIG_DIR / "positions.json"
BAR_ANIMATIONS_JSON = AGS_STATE_DIR / "user" / "bar_animations.json"
BARSET_SH = AGS_CONFIG_DIR / "scripts" / "rings" / "barset"
SATURNO_SH = AGS_CONFIG_DIR / "scripts" / "rings" / "saturno"


def read_bar_animations_enabled() -> bool:
    try:
        if BAR_ANIMATIONS_JSON.exists():
            data = json.loads(BAR_ANIMATIONS_JSON.read_text(encoding="utf-8"))
            if isinstance(data, dict) and isinstance(data.get("enabled"), bool):
                return data["enabled"]
    except Exception:
        pass
    return True


def write_bar_animations_enabled(enabled: bool) -> None:
    try:
        BAR_ANIMATIONS_JSON.parent.mkdir(parents=True, exist_ok=True)
        BAR_ANIMATIONS_JSON.write_text(json.dumps({"enabled": bool(enabled)}, indent=2) + "\n", encoding="utf-8")
    except Exception:
        pass

POS_OPTIONS = [("top", "Arriba (top)"), ("bottom", "Abajo (bottom)"), ("left", "Izquierda (left)"), ("right", "Derecha (right)")]
ALIGN_OPTIONS = [("start", "Inicio (start)"), ("center", "Centro (center)"), ("end", "Final (end)")]
BAR_MODES = [("normal", "Normal (Completa)"), ("focus", "Focus (Compacta)"), ("nothing", "Oculta (Nothing)")]
STARTMENU_STYLE_OPTIONS = [
    ("win11", "Windows 11 (Centrado)"),
    ("win10", "Windows 10 (Clásico en esquina)"),
    ("ubuntu", "Ubuntu / Sótano (Escritorios y Apps)"),
]
_STARTMENU_STYLE_LABELS = {k: v for k, v in STARTMENU_STYLE_OPTIONS}
PANEL_SOCKET_PATH = Path(os.environ.get("XDG_RUNTIME_DIR", f"/tmp/runtime-{os.getuid()}")) / "saturno-panel.sock"
SLOT_LABELS = {"start": "Inicio / Izquierda", "center": "Centro", "end": "Final / Derecha"}


def _notify_startmenu_bar_style(bar_id: str, style: str) -> None:
    try:
        if PANEL_SOCKET_PATH.exists():
            sock = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
            sock.settimeout(0.35)
            try:
                sock.connect(str(PANEL_SOCKET_PATH))
                sock.sendall((json.dumps({"start_menu_style": style, "bar_id": bar_id}) + "\n").encode("utf-8"))
                sock.recv(64)
            finally:
                sock.close()
    except OSError:
        pass

WIDGET_CATALOG: list[tuple[str, str, str, str]] = [
    ("windowtitle", "Título de ventana", "window-symbolic", "Muestra el título de la ventana activa"),
    ("workspaces", "Escritorios", "view-grid-symbolic", "Indicador y selector de espacios de trabajo"),
    ("system", "Reloj y sistema", "preferences-system-time-symbolic", "Hora, fecha y estado del sistema"),
    ("indicators", "Indicadores", "preferences-system-symbolic", "Red, audio, notificaciones y energía"),
    ("dockapps", "AppDock", "view-app-grid-symbolic", "Apps ancladas y ventanas abiertas en ejecución"),
    ("barapps", "Apps (solo ancladas)", "application-x-executable-symbolic", "Solo accesos directos anclados"),
    ("carrier", "Carrier", "folder-download-symbolic", "Caja de transferencia de ventanas, fotos y portapapeles"),
    ("startmenu", "Inicio (Apps)", "turing-start-symbolic", "Menú desplegable de aplicaciones estilo Windows (Super)"),
]
_WIDGET_META = {wid: (lbl, icon, desc) for wid, lbl, icon, desc in WIDGET_CATALOG}

_DEFAULT_BAR_MODULES = [
    {"id": "windowtitle", "slot": "start"},
    {"id": "workspaces", "slot": "center"},
    {"id": "system", "slot": "center"},
    {"id": "indicators", "slot": "end"},
]
_DEFAULT_DOCK_MODULES = [
    {"id": "dockapps", "slot": "center"},
]


def _bar_sort_key(bar_id: str) -> tuple[int, int | str]:
    if bar_id == "bar":
        return (0, 0)
    if bar_id == "dock":
        return (0, 1)
    if bar_id.startswith("bar") and bar_id[3:].isdigit():
        return (1, int(bar_id[3:]))
    return (2, bar_id)


def _is_bar_key(k: str) -> bool:
    return k == "bar" or k == "dock" or (k.startswith("bar") and k[3:].isdigit())


def _ordered_bar_ids(data: dict) -> list[str]:
    if not isinstance(data, dict) or not data:
        return ["bar", "dock"]
    ids = [k for k in data.keys() if _is_bar_key(k)]
    if "bar" not in ids:
        ids.append("bar")
    ids.sort(key=_bar_sort_key)
    return ids


def _bar_label(bar_id: str, idx: int) -> str:
    if bar_id == "bar":
        return "Barra 1"
    if bar_id == "dock":
        return "Barra 2"
    if bar_id.startswith("bar") and bar_id[3:].isdigit():
        return f"Barra {bar_id[3:]}"
    return f"Barra {idx + 1}"


_POSITIONS_CACHE_STAT: tuple[int, int] | None = None
_POSITIONS_CACHE_DATA: dict | None = None


def read_positions() -> dict:
    global _POSITIONS_CACHE_STAT, _POSITIONS_CACHE_DATA
    default = {
        "bar": {
            "pos": "top",
            "align": "center",
            "fill": False,
            "gap": 8,
            "thickness": 34,
            "pinned": [],
            "modules": list(_DEFAULT_BAR_MODULES),
        },
        "dock": {
            "pos": "left",
            "align": "center",
            "fill": False,
            "gap": 4,
            "thickness": 44,
            "pinned": ["firefox", "code", "kitty", "dolphin"],
            "modules": list(_DEFAULT_DOCK_MODULES),
        },
    }
    try:
        st = POSITIONS_JSON.stat()
        stat_key = (st.st_mtime_ns, st.st_size)
        if _POSITIONS_CACHE_STAT == stat_key and _POSITIONS_CACHE_DATA is not None:
            return _POSITIONS_CACHE_DATA
    except OSError:
        _POSITIONS_CACHE_STAT = None
        _POSITIONS_CACHE_DATA = None
        return default
    try:
        data = json.loads(POSITIONS_JSON.read_text(encoding="utf-8"))
        if isinstance(data, dict):
            result: dict = {}
            for k, v in data.items():
                if _is_bar_key(k) and isinstance(v, dict):
                    fallback_mods = (
                        _DEFAULT_BAR_MODULES if k == "bar"
                        else (_DEFAULT_DOCK_MODULES if k == "dock" else [])
                    )
                    base = dict(default.get(k, {
                        "pos": "bottom",
                        "align": "center",
                        "fill": False,
                        "gap": 8,
                        "thickness": 44,
                        "pinned": [],
                        "modules": list(fallback_mods),
                    }))
                    base.update(v)
                    if not isinstance(base.get("modules"), list):
                        base["modules"] = list(fallback_mods)
                    result[k] = base
            if "bar" not in result:
                result["bar"] = default["bar"]
            _POSITIONS_CACHE_STAT = stat_key
            _POSITIONS_CACHE_DATA = result
            return result
    except Exception:
        pass
    return default


class SaturnoModule(SettingsModule):
    meta = ModuleMeta(
        id="saturno",
        title="Barras y Dock",
        subtitle_default="Saturno: barras, dock, widgets y Modo Edición",
        icon_name="view-grid-symbolic",
        badge_style="purple",
        aliases=("bars", "bar", "dock", "barset", "dockset", "rings1", "anillo1", "multibarra", "widgets", "appdock"),
        section="escritorio",
        order=30,
    )

    def __init__(self) -> None:
        super().__init__()
        self._updating: bool = False
        self._pos_data: dict = read_positions()
        self._full_page: Adw.PreferencesPage | None = None
        self._bar_groups: list[Adw.PreferencesGroup] = []
        self._bar_widgets: dict[str, dict] = {}
        self._compact_group: Adw.PreferencesGroup | None = None
        self._compact_rows: list[Gtk.Widget] = []
        self._compact_widgets: dict[str, dict] = {}
        self._bar_anim_switches: list[GuardedSwitchRow] = []

    def get_live_summary(self) -> str:
        ids = _ordered_bar_ids(self._pos_data)
        parts = []
        for idx, bid in enumerate(ids[:3]):
            entry = self._pos_data.get(bid, {})
            parts.append(f"{_bar_label(bid, idx)}: {entry.get('pos', 'top')} ({entry.get('thickness', 44)}px)")
        if len(ids) > 3:
            parts.append(f"+{len(ids) - 3} más")
        return " · ".join(parts)

    def get_search_entries(self) -> list[SearchEntry]:
        return [
            SearchEntry(self.meta.id, "Modo Edición Interactivo Saturno", "Arrastrar y redimensionar barras en vivo (Super + K)", ("saturno", "editmode", "arrastrar", "anillo 1"), "input-mouse-symbolic"),
            SearchEntry(self.meta.id, "Gestor multi-barra (Barra N)", "Añadir nuevas barras, posición, alineación, relleno y grosor", ("barra", "bar", "multibarra", "barset", "grosor", "gap"), "view-grid-symbolic"),
            SearchEntry(self.meta.id, "Widgets y AppDock por barra", "Añadir o quitar widgets y apps ancladas en cada barra", ("dock", "appdock", "widgets", "pin", "apps"), "view-app-grid-symbolic"),
            SearchEntry(self.meta.id, "Estilo del Menú Inicio (por barra)", "Configura Windows 11, Windows 10 o Ubuntu / Sótano dentro del elemento Inicio de cada barra", ("inicio", "start", "menu", "windows 10", "windows 11", "ubuntu", "sotano", "super", "lanzador"), "turing-start-symbolic"),
        ]

    def build_page(self) -> Adw.PreferencesPage:
        page = Adw.PreferencesPage(title=self.meta.title, icon_name=self.meta.icon_name)
        self._full_page = page

        # 1. Modo Edición Interactivo + Añadir Barra
        sat_group = Adw.PreferencesGroup(title="Sistema Saturno (Anillo 1)")
        edit_row = Adw.ActionRow(
            title="Modo Edición Interactivo",
            subtitle="Selecciona y edita cada barra libremente en pantalla (Super + K)",
        )
        edit_row.add_prefix(Gtk.Image.new_from_icon_name("input-mouse-symbolic"))
        toggle_edit_btn = Gtk.Button(label="Alternar Edición", valign=Gtk.Align.CENTER)
        toggle_edit_btn.add_css_class("suggested-action")
        toggle_edit_btn.add_css_class("pill")
        toggle_edit_btn.connect("clicked", lambda *_: run_cmd_async([str(SATURNO_SH)]))
        edit_row.add_suffix(toggle_edit_btn)
        sat_group.add(edit_row)

        add_bar_row = Adw.ActionRow(
            title="Añadir nueva barra",
            subtitle="Crea una barra adicional configurable en cualquier borde",
        )
        add_bar_row.add_prefix(Gtk.Image.new_from_icon_name("list-add-symbolic"))
        add_bar_btn = Gtk.Button(label="Añadir barra", valign=Gtk.Align.CENTER)
        add_bar_btn.add_css_class("pill")
        add_bar_btn.connect("clicked", lambda *_: self._add_bar())
        add_bar_row.add_suffix(add_bar_btn)
        sat_group.add(add_bar_row)

        bar_anim_sw = GuardedSwitchRow(
            title="Animaciones de botones de la barra",
            subtitle="Inicio, notificaciones, Wi-Fi, Bluetooth y brillo (apagado = vector ligero estático)",
            icon_name="applications-graphics-symbolic",
            active=read_bar_animations_enabled(),
            on_toggle=self._on_bar_animations_toggled,
        )
        self._bar_anim_switches.append(bar_anim_sw)
        sat_group.add(bar_anim_sw)
        page.add(sat_group)

        # 2. Grupos dinámicos por cada Barra N (propiedades + elementos dentro de cada barra)
        self._rebuild_full_bar_groups()

        # 3. Expansión futura (solo si este equipo tiene pantalla táctil o YogaBook Deck)
        if has_yogabook_deck() or has_touchscreen():
            future_group = Adw.PreferencesGroup(title="Expansión de Anillo 1")
            future_group.add(ComingSoonRow("Gestos táctiles y YogaBook Deck", "Control del panel secundario y zonas Saturno", "input-touchpad-symbolic"))
            page.add(future_group)

        self.refresh()
        return page

    def _rebuild_full_bar_groups(self) -> None:
        if not self._full_page:
            return
        for grp in self._bar_groups:
            try:
                self._full_page.remove(grp)
            except Exception:
                pass
        self._bar_groups.clear()
        self._bar_widgets.clear()

        bar_ids = _ordered_bar_ids(self._pos_data)
        for idx, bid in enumerate(bar_ids):
            lbl = _bar_label(bid, idx)
            grp = Adw.PreferencesGroup(title=lbl)
            if bid != "bar":
                del_btn = Gtk.Button(
                    icon_name="user-trash-symbolic",
                    valign=Gtk.Align.CENTER,
                    tooltip_text=f"Eliminar {lbl} (mueve sus módulos a Barra 1)",
                )
                del_btn.add_css_class("flat")
                del_btn.connect("clicked", lambda _b, target=bid: self._remove_bar(target))
                grp.set_header_suffix(del_btn)

            pos_row = Adw.ComboRow(title="Posición en pantalla", model=Gtk.StringList.new([l for _, l in POS_OPTIONS]))
            pos_row.connect("notify::selected", lambda c, _p, target=bid: self._patch_panel(target, {"pos": POS_OPTIONS[c.get_selected()][0]}))

            align_row = Adw.ComboRow(title="Alineación", model=Gtk.StringList.new([l for _, l in ALIGN_OPTIONS]))
            align_row.connect("notify::selected", lambda c, _p, target=bid: self._patch_panel(target, {"align": ALIGN_OPTIONS[c.get_selected()][0]}))

            fill_row = GuardedSwitchRow(
                title="Relleno completo (Fill)",
                subtitle="Expandir barra a todo lo largo del borde",
                on_toggle=lambda on, target=bid: self._patch_panel(target, {"fill": bool(on)}),
            )

            mode_row = None
            if bid == "bar":
                mode_row = Adw.ComboRow(title="Modo de visibilidad", model=Gtk.StringList.new([l for _, l in BAR_MODES]))
                mode_row.connect("notify::selected", self._on_bar_mode_changed)

            gap_row = SliderRow(
                title="Separación del borde (Gap)",
                min_val=0,
                max_val=32,
                step=1,
                value=8,
                unit=" px",
                on_change=lambda v, target=bid: self._patch_panel(target, {"gap": int(round(v))}),
            )
            thick_row = SliderRow(
                title="Grosor",
                min_val=24,
                max_val=80,
                step=1,
                value=44,
                unit=" px",
                on_change=lambda v, target=bid: self._patch_panel(target, {"thickness": int(round(v))}),
            )

            # Fila de añadir widget/elemento a esta barra
            widgets_header = Adw.ActionRow(
                title="Elementos de esta barra",
                subtitle="Widgets activos y aplicaciones incluidas",
            )
            widgets_header.add_prefix(Gtk.Image.new_from_icon_name("view-list-symbolic"))
            add_widget_btn = Gtk.MenuButton(
                label="Añadir widget",
                icon_name="list-add-symbolic",
                valign=Gtk.Align.CENTER,
            )
            add_widget_btn.add_css_class("pill")
            widgets_header.add_suffix(add_widget_btn)

            rows = [pos_row, align_row, fill_row]
            if mode_row is not None:
                rows.append(mode_row)
            rows.extend([gap_row, thick_row, widgets_header])
            for w in rows:
                grp.add(w)

            self._bar_widgets[bid] = {
                "group": grp,
                "pos": pos_row,
                "align": align_row,
                "fill": fill_row,
                "mode": mode_row,
                "gap": gap_row,
                "thickness": thick_row,
                "add_widget_btn": add_widget_btn,
                "module_rows": [],
            }
            self._bar_groups.append(grp)
            self._full_page.add(grp)

    def _rebuild_bar_module_rows(self, bid: str, entry: dict) -> None:
        fw = self._bar_widgets.get(bid)
        if not fw:
            return
        grp: Adw.PreferencesGroup = fw["group"]
        for r in fw["module_rows"]:
            try:
                grp.remove(r)
            except Exception:
                pass
        fw["module_rows"].clear()

        mods = entry.get("modules") or []
        present_ids: set[str] = set()
        for m in mods:
            mid = m.get("id") if isinstance(m, dict) else str(m)
            if mid:
                present_ids.add(mid)

        # Popover con los widgets que aún se pueden añadir a esta barra
        add_btn: Gtk.MenuButton = fw["add_widget_btn"]
        pop = Gtk.Popover()
        pop_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=4)
        pop_box.set_margin_top(6)
        pop_box.set_margin_bottom(6)
        pop_box.set_margin_start(6)
        pop_box.set_margin_end(6)

        available = [(wid, lbl, icon, desc) for wid, lbl, icon, desc in WIDGET_CATALOG if wid not in present_ids]
        if not available:
            empty_lbl = Gtk.Label(label="Todos los widgets están añadidos")
            empty_lbl.add_css_class("dim-label")
            pop_box.append(empty_lbl)
        else:
            for wid, lbl, icon, _desc in available:
                btn = Gtk.Button()
                btn.add_css_class("flat")
                row_box = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
                row_box.append(Gtk.Image.new_from_icon_name(icon))
                row_box.append(Gtk.Label(label=lbl, xalign=0.0))
                btn.set_child(row_box)
                btn.connect(
                    "clicked",
                    lambda _b, b_id=bid, m_id=wid, p=pop: (p.popdown(), self._add_module(b_id, m_id)),
                )
                pop_box.append(btn)
        pop.set_child(pop_box)
        add_btn.set_popover(pop)
        add_btn.set_sensitive(bool(available))

        if not mods:
            empty_row = Adw.ActionRow(
                title="Sin elementos",
                subtitle="Usa «Añadir widget» para colocar módulos en esta barra",
            )
            grp.add(empty_row)
            fw["module_rows"].append(empty_row)
            return

        pinned_apps = [str(a) for a in (entry.get("pinned") or []) if isinstance(a, str)]
        for m in mods:
            mid = m.get("id") if isinstance(m, dict) else str(m)
            slot = m.get("slot", "center") if isinstance(m, dict) else "center"
            if not mid:
                continue
            w_lbl, w_icon, _w_desc = _WIDGET_META.get(mid, (mid.capitalize(), "view-grid-symbolic", ""))
            slot_txt = SLOT_LABELS.get(slot, slot)

            remove_btn = Gtk.Button(
                icon_name="user-trash-symbolic",
                valign=Gtk.Align.CENTER,
                tooltip_text=f"Quitar {w_lbl} de esta barra",
            )
            remove_btn.add_css_class("flat")
            remove_btn.connect("clicked", lambda _b, b_id=bid, m_id=mid: self._remove_module(b_id, m_id))

            if mid in ("dockapps", "barapps"):
                # Fila desplegable: al abrir detalles muestra el formulario para meter más apps y la lista anclada
                exp = Adw.ExpanderRow(
                    title=w_lbl,
                    subtitle=f"Posición: {slot_txt} · {len(pinned_apps)} apps ancladas — Despliega para añadir apps",
                )
                exp.add_prefix(Gtk.Image.new_from_icon_name(w_icon))
                exp.add_suffix(remove_btn)

                pin_entry = Adw.EntryRow(title="Añadir app (clase o comando, ej: kitty)")
                pin_add_btn = Gtk.Button(icon_name="list-add-symbolic", valign=Gtk.Align.CENTER, tooltip_text="Añadir app")
                pin_add_btn.add_css_class("flat")
                pin_add_btn.connect("clicked", lambda _b, b_id=bid, r=pin_entry: self._pin_app_in_bar(b_id, r))
                pin_entry.connect("entry-activated", lambda r, b_id=bid: self._pin_app_in_bar(b_id, r))
                pin_entry.add_suffix(pin_add_btn)
                exp.add_row(pin_entry)

                if not pinned_apps:
                    none_row = Adw.ActionRow(title="Sin apps ancladas", subtitle="Escribe arriba el nombre o comando de una app")
                    exp.add_row(none_row)
                else:
                    for app_name in pinned_apps:
                        app_row = Adw.ActionRow(title=app_name, subtitle="Anclada en este módulo")
                        app_row.add_prefix(Gtk.Image.new_from_icon_name("application-x-executable-symbolic"))
                        unpin_btn = Gtk.Button(icon_name="user-trash-symbolic", valign=Gtk.Align.CENTER, tooltip_text="Quitar app")
                        unpin_btn.add_css_class("flat")
                        unpin_btn.connect("clicked", lambda _b, b_id=bid, a=app_name: self._unpin_app_in_bar(b_id, a))
                        app_row.add_suffix(unpin_btn)
                        exp.add_row(app_row)

                grp.add(exp)
                fw["module_rows"].append(exp)
            elif mid == "startmenu":
                cur_style = str(m.get("style", "win11") if isinstance(m, dict) else "win11").strip().lower()
                if cur_style not in _STARTMENU_STYLE_LABELS:
                    cur_style = "win11"
                style_txt = _STARTMENU_STYLE_LABELS[cur_style]
                exp = Adw.ExpanderRow(
                    title=w_lbl,
                    subtitle=f"Posición: {slot_txt} · Estilo: {style_txt} — Despliega para configurar",
                )
                exp.add_prefix(Gtk.Image.new_from_icon_name(w_icon))
                exp.add_suffix(remove_btn)

                style_combo = Adw.ComboRow(
                    title="Estilo del menú",
                    subtitle="Configuración independiente para este botón en esta barra",
                    model=Gtk.StringList.new([lbl for _, lbl in STARTMENU_STYLE_OPTIONS]),
                )
                style_combo.set_selected(
                    next((i for i, (v, _) in enumerate(STARTMENU_STYLE_OPTIONS) if v == cur_style), 0)
                )
                style_combo.connect(
                    "notify::selected",
                    lambda c, _p, b_id=bid: self._set_startmenu_style_in_bar(
                        b_id,
                        STARTMENU_STYLE_OPTIONS[c.get_selected()][0],
                    ),
                )
                exp.add_row(style_combo)

                cur_logo = str(m.get("logoPath", "") if isinstance(m, dict) else "").strip()
                logo_row = Adw.ActionRow(
                    title="Logo personalizado (SVG / PNG)",
                    subtitle=Path(cur_logo).name if cur_logo else "Predeterminado: Turing animado (dos esquinas)",
                )
                logo_btns = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=6, valign=Gtk.Align.CENTER)
                pick_logo_btn = Gtk.Button(label="Elegir…")
                pick_logo_btn.add_css_class("pill")
                pick_logo_btn.connect("clicked", lambda b, b_id=bid: self._pick_startmenu_logo(b, b_id))
                logo_btns.append(pick_logo_btn)
                if cur_logo:
                    reset_logo_btn = Gtk.Button(icon_name="edit-clear-symbolic", tooltip_text="Restablecer logo Turing animado")
                    reset_logo_btn.add_css_class("flat")
                    reset_logo_btn.connect("clicked", lambda _b, b_id=bid: self._patch_startmenu_cfg(b_id, {"logoPath": ""}))
                    logo_btns.append(reset_logo_btn)
                logo_row.add_suffix(logo_btns)
                exp.add_row(logo_row)

                cur_css = str(m.get("customCss", "") if isinstance(m, dict) else "").strip()
                css_row = Adw.ActionRow(
                    title="CSS personalizado del botón",
                    subtitle="Estilos GTK3 activos en este botón" if cur_css else "Sin CSS personalizado — usa .logo-menu o *",
                )
                edit_css_btn = Gtk.Button(label="Editar CSS…", valign=Gtk.Align.CENTER)
                edit_css_btn.add_css_class("pill")
                edit_css_btn.connect("clicked", lambda b, b_id=bid, initial=cur_css: self._open_startmenu_css_dialog(b, b_id, initial))
                css_row.add_suffix(edit_css_btn)
                exp.add_row(css_row)

                grp.add(exp)
                fw["module_rows"].append(exp)
            else:
                row = Adw.ActionRow(
                    title=w_lbl,
                    subtitle=f"Posición: {slot_txt}",
                )
                row.add_prefix(Gtk.Image.new_from_icon_name(w_icon))
                row.add_suffix(remove_btn)
                grp.add(row)
                fw["module_rows"].append(row)

    def build_compact_page(self) -> Adw.PreferencesPage:
        """Compact view for Notification & Control Center: Edit mode + Barra N positions."""
        page = Adw.PreferencesPage(title=self.meta.title, icon_name=self.meta.icon_name)

        group = Adw.PreferencesGroup(title="Saturno — Barras")
        self._compact_group = group
        add_btn = Gtk.Button(icon_name="list-add-symbolic", valign=Gtk.Align.CENTER, tooltip_text="Añadir nueva barra")
        add_btn.add_css_class("flat")
        add_btn.connect("clicked", lambda *_: self._add_bar())
        group.set_header_suffix(add_btn)

        edit_row = Adw.ActionRow(
            title="Modo Edición",
            subtitle="Edita cualquier barra libremente (Super + K)",
        )
        edit_row.add_prefix(Gtk.Image.new_from_icon_name("input-mouse-symbolic"))
        toggle_btn = Gtk.Button(label="Alternar", valign=Gtk.Align.CENTER)
        toggle_btn.add_css_class("suggested-action")
        toggle_btn.add_css_class("pill")
        toggle_btn.connect("clicked", lambda *_: run_cmd_async([str(SATURNO_SH)]))
        edit_row.add_suffix(toggle_btn)
        group.add(edit_row)

        bar_anim_compact = GuardedSwitchRow(
            title="Animaciones de barra",
            subtitle="Apagado = vector ligero estático",
            icon_name="applications-graphics-symbolic",
            active=read_bar_animations_enabled(),
            on_toggle=self._on_bar_animations_toggled,
        )
        self._bar_anim_switches.append(bar_anim_compact)
        group.add(bar_anim_compact)

        self._rebuild_compact_rows()
        page.add(group)

        self.refresh()
        return page

    def _rebuild_compact_rows(self) -> None:
        if not self._compact_group:
            return
        for r in self._compact_rows:
            try:
                self._compact_group.remove(r)
            except Exception:
                pass
        self._compact_rows.clear()
        self._compact_widgets.clear()

        bar_ids = _ordered_bar_ids(self._pos_data)
        for idx, bid in enumerate(bar_ids):
            lbl = _bar_label(bid, idx)
            pos_row = Adw.ComboRow(title=f"Posición — {lbl}", model=Gtk.StringList.new([l for _, l in POS_OPTIONS]))
            pos_row.connect("notify::selected", lambda c, _p, target=bid: self._patch_panel(target, {"pos": POS_OPTIONS[c.get_selected()][0]}))
            self._compact_group.add(pos_row)
            self._compact_rows.append(pos_row)
            self._compact_widgets[bid] = {"pos": pos_row}

            if bid == "bar":
                mode_row = Adw.ComboRow(title="Modo de barra", model=Gtk.StringList.new([l for _, l in BAR_MODES]))
                mode_row.connect("notify::selected", self._on_bar_mode_changed)
                self._compact_group.add(mode_row)
                self._compact_rows.append(mode_row)

    def refresh(self) -> None:
        run_bg_async(read_positions, self._apply_state)

    def _apply_state(self, data: dict | None, err: Exception | None) -> None:
        if err or not data:
            return
        self._updating = True
        try:
            old_ids = list(self._bar_widgets.keys()) or list(self._compact_widgets.keys())
            new_ids = _ordered_bar_ids(data)
            self._pos_data = data

            if self._full_page and old_ids != new_ids:
                self._rebuild_full_bar_groups()
            if self._compact_group and list(self._compact_widgets.keys()) != new_ids:
                self._rebuild_compact_rows()

            for bid in new_ids:
                entry = data.get(bid, {})
                fw = self._bar_widgets.get(bid)
                if fw:
                    fw["pos"].set_selected(next((i for i, (v, _) in enumerate(POS_OPTIONS) if v == entry.get("pos")), 0))
                    fw["align"].set_selected(next((i for i, (v, _) in enumerate(ALIGN_OPTIONS) if v == entry.get("align")), 1))
                    fw["fill"].set_active_silent(bool(entry.get("fill", False)))
                    fw["gap"].set_value_silent(float(entry.get("gap", 8)))
                    fw["thickness"].set_value_silent(float(entry.get("thickness", 44)))
                    self._rebuild_bar_module_rows(bid, entry)
                cw = self._compact_widgets.get(bid)
                if cw:
                    cw["pos"].set_selected(next((i for i, (v, _) in enumerate(POS_OPTIONS) if v == entry.get("pos")), 0))
        finally:
            self._updating = False

    def _add_bar(self) -> None:
        if ags_is_running():
            ags_eval("globalThis.addBar && globalThis.addBar()")
            GLib.timeout_add(220, lambda: (self.refresh(), GLib.SOURCE_REMOVE)[1])

    def _remove_bar(self, target: str) -> None:
        if target == "bar" or not ags_is_running():
            return
        ags_eval(f"globalThis.removeBar && globalThis.removeBar({json.dumps(target)})")
        GLib.timeout_add(220, lambda: (self.refresh(), GLib.SOURCE_REMOVE)[1])

    def _add_module(self, bar_id: str, module_id: str) -> None:
        if ags_is_running():
            ags_eval(f"globalThis.addBarModule && globalThis.addBarModule({json.dumps(bar_id)}, {json.dumps(module_id)}, 'center')")
            GLib.timeout_add(180, lambda: (self.refresh(), GLib.SOURCE_REMOVE)[1])

    def _remove_module(self, bar_id: str, module_id: str) -> None:
        if ags_is_running():
            ags_eval(f"globalThis.removeBarModule && globalThis.removeBarModule({json.dumps(bar_id)}, {json.dumps(module_id)})")
            GLib.timeout_add(180, lambda: (self.refresh(), GLib.SOURCE_REMOVE)[1])

    def _pin_app_in_bar(self, bar_id: str, entry: Adw.EntryRow) -> None:
        app = entry.get_text().strip()
        if not app:
            return
        entry.set_text("")
        if ags_is_running():
            ags_eval(f"globalThis.pinBarApp && globalThis.pinBarApp({json.dumps(bar_id)}, {json.dumps(app)})")
            GLib.timeout_add(180, lambda: (self.refresh(), GLib.SOURCE_REMOVE)[1])

    def _unpin_app_in_bar(self, bar_id: str, app: str) -> None:
        if ags_is_running():
            ags_eval(f"globalThis.unpinBarApp && globalThis.unpinBarApp({json.dumps(bar_id)}, {json.dumps(app)})")
            GLib.timeout_add(180, lambda: (self.refresh(), GLib.SOURCE_REMOVE)[1])

    def _patch_panel(self, target: str, patch: dict) -> None:
        if self._updating:
            return
        self._pos_data.setdefault(target, {}).update(patch)
        if ags_is_running():
            ags_eval(f"globalThis.barSet({json.dumps(patch)}, {json.dumps(target)})")
        else:
            def _save() -> None:
                data = read_positions()
                data.setdefault(target, {}).update(patch)
                POSITIONS_JSON.write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8")

            run_bg_async(_save)

    def _on_bar_animations_toggled(self, enabled: bool) -> None:
        val = bool(enabled)
        write_bar_animations_enabled(val)
        for sw in self._bar_anim_switches:
            sw.set_active_silent(val)
        if ags_is_running():
            ags_eval(
                f"globalThis.setBarAnimationsEnabled && globalThis.setBarAnimationsEnabled({'true' if val else 'false'})"
            )

    def _on_bar_mode_changed(self, combo: Adw.ComboRow, _param) -> None:
        if self._updating:
            return
        mode = BAR_MODES[combo.get_selected()][0]
        run_cmd_async([str(BARSET_SH), "mode", mode])

    def _set_startmenu_style_in_bar(self, bar_id: str, style: str) -> None:
        if self._updating:
            return
        clean = style if style in _STARTMENU_STYLE_LABELS else "win11"
        mods = self._pos_data.setdefault(bar_id, {}).setdefault("modules", [])
        for m in mods:
            if isinstance(m, dict) and m.get("id") == "startmenu":
                m["style"] = clean
        if ags_is_running():
            ags_eval(
                f"globalThis.setModuleConfig && globalThis.setModuleConfig({json.dumps(bar_id)}, 'startmenu', {json.dumps({'style': clean})})"
            )
        else:
            def _save() -> None:
                data = read_positions()
                for m in data.get(bar_id, {}).get("modules") or []:
                    if isinstance(m, dict) and m.get("id") == "startmenu":
                        m["style"] = clean
                POSITIONS_JSON.write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8")

            run_bg_async(_save)
        run_bg_async(lambda b=bar_id, s=clean: _notify_startmenu_bar_style(b, s))
        GLib.timeout_add(160, lambda: (self.refresh(), GLib.SOURCE_REMOVE)[1])

    def _patch_startmenu_cfg(self, bar_id: str, patch: dict) -> None:
        mods = self._pos_data.setdefault(bar_id, {}).setdefault("modules", [])
        for m in mods:
            if isinstance(m, dict) and m.get("id") == "startmenu":
                m.update(patch)
        if ags_is_running():
            ags_eval(
                f"globalThis.setModuleConfig && globalThis.setModuleConfig({json.dumps(bar_id)}, 'startmenu', {json.dumps(patch)})"
            )
            ags_eval(
                f"globalThis.setStartMenuConfig && globalThis.setStartMenuConfig({json.dumps(bar_id)}, {json.dumps(patch)})"
            )
        else:
            def _save() -> None:
                data = read_positions()
                for m in data.get(bar_id, {}).get("modules") or []:
                    if isinstance(m, dict) and m.get("id") == "startmenu":
                        m.update(patch)
                POSITIONS_JSON.write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8")

            run_bg_async(_save)
        GLib.timeout_add(160, lambda: (self.refresh(), GLib.SOURCE_REMOVE)[1])

    def _pick_startmenu_logo(self, anchor: Gtk.Widget, bar_id: str) -> None:
        from gi.repository import Gio
        dialog = Gtk.FileDialog(title="Elegir logo personalizado (SVG / PNG)")
        ff = Gtk.FileFilter()
        ff.set_name("Imágenes y vectores (SVG, PNG, JPG, WebP)")
        for pat in ("*.svg", "*.png", "*.jpg", "*.jpeg", "*.webp"):
            ff.add_pattern(pat)
        filters = Gio.ListStore.new(Gtk.FileFilter)
        filters.append(ff)
        dialog.set_filters(filters)
        root = anchor.get_root()
        parent = root if isinstance(root, Gtk.Window) else None

        def _done(dlg, res) -> None:
            try:
                f = dlg.open_finish(res)
                if f is not None:
                    p = f.get_path()
                    if p:
                        self._patch_startmenu_cfg(bar_id, {"logoPath": p})
            except Exception:
                pass

        dialog.open(parent, None, _done)

    def _open_startmenu_css_dialog(self, anchor: Gtk.Widget, bar_id: str, initial_css: str) -> None:
        from gi.repository import Gio
        body = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
        hint = Gtk.Label(
            label="Puedes escribir CSS GTK3 para este botón (ej. .logo-menu { color: #ff5588; border-radius: 12px; }) o cargar un archivo .css.",
            xalign=0,
            wrap=True,
        )
        hint.add_css_class("dim-label")
        hint.add_css_class("caption")
        body.append(hint)

        buf = Gtk.TextBuffer()
        buf.set_text(initial_css)
        tv = Gtk.TextView(buffer=buf, monospace=True, wrap_mode=Gtk.WrapMode.WORD_CHAR)
        tv.set_top_margin(8)
        tv.set_bottom_margin(8)
        tv.set_left_margin(8)
        tv.set_right_margin(8)

        scroll = Gtk.ScrolledWindow()
        scroll.set_size_request(340, 160)
        scroll.set_policy(Gtk.PolicyType.AUTOMATIC, Gtk.PolicyType.AUTOMATIC)
        scroll.set_child(tv)
        frame = Gtk.Frame()
        frame.set_child(scroll)
        body.append(frame)

        load_row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        load_btn = Gtk.Button(label="Cargar archivo .css…")
        load_btn.add_css_class("pill")

        def _load_css_file(*_args) -> None:
            fd = Gtk.FileDialog(title="Cargar hoja de estilos .css")
            ff = Gtk.FileFilter()
            ff.set_name("Hojas de estilo CSS")
            ff.add_pattern("*.css")
            filters = Gio.ListStore.new(Gtk.FileFilter)
            filters.append(ff)
            fd.set_filters(filters)
            root = anchor.get_root()
            parent = root if isinstance(root, Gtk.Window) else None

            def _done(dlg, res) -> None:
                try:
                    f = dlg.open_finish(res)
                    if f is not None and f.get_path():
                        content = Path(f.get_path()).read_text(encoding="utf-8", errors="ignore")
                        buf.set_text(content)
                except Exception:
                    pass

            fd.open(parent, None, _done)

        load_btn.connect("clicked", _load_css_file)
        clear_btn = Gtk.Button(label="Limpiar")
        clear_btn.add_css_class("flat")
        clear_btn.connect("clicked", lambda *_: buf.set_text(""))
        load_row.append(load_btn)
        load_row.append(clear_btn)
        body.append(load_row)

        dlg = InlineModalDialog(
            anchor,
            "CSS personalizado del botón Inicio",
            f"Barra: {bar_id}",
            icon_name="document-edit-symbolic",
            max_width=400,
            compact=True,
        )
        dlg.set_body(body)
        dlg.add_button("Cancelar", style="flat")

        def _apply() -> None:
            start_it, end_it = buf.get_bounds()
            css_val = buf.get_text(start_it, end_it, False)
            self._patch_startmenu_cfg(bar_id, {"customCss": css_val})

        dlg.add_button("Aplicar CSS", _apply, style="suggested-action pill")
        dlg.present()
