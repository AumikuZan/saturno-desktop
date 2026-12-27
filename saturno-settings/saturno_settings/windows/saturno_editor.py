"""Resident GTK4 + Gtk4LayerShell Floating Saturno Bar/Dock Editor (namespace='saturno')."""

from __future__ import annotations

import json
from typing import Any, Callable

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Gdk", "4.0")
gi.require_version("GLib", "2.0")
from gi.repository import Gdk, GLib, Gtk, Pango

from ..core.runner import (
    ags_eval,
    ags_is_running,
    hyprctl_json,
    run_bg_async,
    run_cmd_async,
)
from ..core.theme_manager import ThemeManager
from ..modules.saturno import BARSET_SH, POSITIONS_JSON, read_positions

_MODE_CYCLE = [
    ("normal", "Normal", "Modo de barra: Normal (clic para cambiar a Focus)"),
    ("focus", "Focus", "Modo de barra: Focus (clic para ocultar)"),
    ("nothing", "Oculta", "Modo de barra: Oculta (clic para Normal)"),
]

_MODULE_LABELS = {
    "windowtitle": "Título",
    "workspaces": "Escritorios",
    "system": "Reloj",
    "indicators": "Indicadores",
    "dockapps": "Dock Apps",
    "barapps": "Apps",
    "carrier": "Carrier",
    "startmenu": "Inicio",
}


def _bar_sort_key(bar_id: str) -> tuple[int, int | str]:
    if bar_id == "bar":
        return (0, 0)
    if bar_id == "dock":
        return (0, 1)
    if bar_id.startswith("bar") and bar_id[3:].isdigit():
        return (1, int(bar_id[3:]))
    return (2, bar_id)


def _get_ordered_bar_ids(pos_data: dict[str, Any]) -> list[str]:
    if not isinstance(pos_data, dict) or not pos_data:
        return ["bar", "dock"]
    ids = [
        k for k in pos_data.keys()
        if k == "bar" or k == "dock" or (k.startswith("bar") and k[3:].isdigit())
    ]
    if "bar" not in ids:
        ids.append("bar")
    ids.sort(key=_bar_sort_key)
    return ids


def _bar_display_label(bar_id: str, idx: int) -> str:
    if bar_id == "bar":
        return "Barra 1"
    if bar_id == "dock":
        return "Barra 2"
    if bar_id.startswith("bar") and bar_id[3:].isdigit():
        return f"Barra {bar_id[3:]}"
    return f"Barra {idx + 1}"


class SaturnoBarEditorWindow(Gtk.ApplicationWindow):
    """Floating adaptive toolbar for editing Bar & Dock directly next to the active edge.

    Stays pre-built in RAM inside --panel-daemon and maps/unmaps cleanly via set_visible()
    so Hyprland's native layer slide animation runs smoothly while adapting anchor edge and
    horizontal/vertical orientation to the active bar or dock:
      - bottom -> horizontal toolbar centered above the bar
      - top    -> horizontal toolbar centered below the bar
      - right  -> vertical toolbar centered to the left of the bar
      - left   -> vertical toolbar centered to the right of the bar
    """

    def __init__(
        self,
        app: Gtk.Application,
        theme_manager: ThemeManager,
        layer_shell: Any,
        set_passthrough: Callable[[Gtk.Window, bool], None],
        on_open_full_settings: Callable[[], None] | None = None,
    ) -> None:
        super().__init__(application=app, title="saturno")
        self.theme_manager = theme_manager
        self._layer_shell = layer_shell
        self._set_passthrough = set_passthrough
        self._on_open_full_settings = on_open_full_settings

        self._target: str = "bar"
        self._selected_item: dict[str, Any] | None = None
        self._current_pos: str = "top"
        self._vertical: bool = False
        self._last_applied_mon: Gdk.Monitor | None = None
        self._last_orient_key: tuple[str, str, bool] | None = None

        self._is_open: bool = False
        self._remap_idle_id: int | None = None
        self._updating: bool = False
        self._pos_data: dict[str, Any] = read_positions()
        self._bar_mode_idx: int = 0

        self.set_decorated(False)
        self.set_resizable(False)
        self.add_css_class("saturno-window")
        self.add_css_class("saturno-editor-window")
        self.theme_manager.attach_window(self)

        sc = Gtk.ShortcutController()
        sc.add_shortcut(
            Gtk.Shortcut.new(
                Gtk.KeyvalTrigger.new(Gdk.KEY_Escape, Gdk.ModifierType(0)),
                Gtk.CallbackAction.new(lambda *_: (self.close_editor(sync_ags=True), True)[1]),
            )
        )
        self.add_controller(sc)

        self._init_layer_shell()
        self._build_ui()

        self.connect("close-request", self._on_close_request)

        self.sync_orientation(force=True)
        self._sync_controls()
        self.set_visible(False)

    @property
    def is_open(self) -> bool:
        return bool(self._is_open and self.get_visible())

    def _on_close_request(self, *_args) -> bool:
        self.close_editor(sync_ags=True)
        return True

    def _init_layer_shell(self) -> None:
        L = self._layer_shell
        if L is None:
            return
        focused = self._get_focused_gdk_monitor()
        L.init_for_window(self)
        L.set_namespace(self, "saturno")
        L.set_layer(self, L.Layer.OVERLAY)
        L.set_keyboard_mode(self, L.KeyboardMode.NONE)
        L.set_exclusive_zone(self, 0)
        if focused is not None:
            L.set_monitor(self, focused)
            self._last_applied_mon = focused

    def _make_btn(
        self,
        icon_name: str,
        tooltip: str,
        on_click: Callable[[], None],
        label_text: str | None = None,
        extra_class: str | None = None,
    ) -> tuple[Gtk.Button, Gtk.Label | None]:
        btn = Gtk.Button(tooltip_text=tooltip)
        btn.add_css_class("saturno-editor-btn")
        if extra_class:
            btn.add_css_class(extra_class)
        box = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=5, halign=Gtk.Align.CENTER, valign=Gtk.Align.CENTER)
        icon = Gtk.Image.new_from_icon_name(icon_name)
        icon.set_pixel_size(15)
        box.append(icon)
        lbl: Gtk.Label | None = None
        if label_text is not None:
            lbl = Gtk.Label(label=label_text)
            lbl.add_css_class("saturno-editor-h-label")
            box.append(lbl)
        btn.set_child(box)
        btn.connect("clicked", lambda *_: on_click())
        return btn, lbl

    def _make_sep(self) -> Gtk.Separator:
        sep = Gtk.Separator(orientation=Gtk.Orientation.VERTICAL)
        sep.add_css_class("saturno-editor-sep")
        return sep

    def _build_ui(self) -> None:
        self._surface = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=6)
        self._surface.add_css_class("saturno-editor-surface")
        self._surface.add_css_class("saturno-editor-horizontal")

        self._h_labels: list[Gtk.Label] = []
        self._orientable_boxes: list[Gtk.Box] = [self._surface]
        self._separators: list[Gtk.Separator] = []

        self._bar_controls_box = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=6)
        self._orientable_boxes.append(self._bar_controls_box)
        self._item_controls_box = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=6)
        self._orientable_boxes.append(self._item_controls_box)

        # 1. Target switcher: Barra 1, Barra 2, ... + Añadir barra
        self._target_pill = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=2)
        self._target_pill.add_css_class("saturno-editor-pill-group")
        self._orientable_boxes.append(self._target_pill)
        self._target_btns: dict[str, Gtk.Button] = {}
        self._target_btn_labels: list[Gtk.Label] = []
        self._add_bar_btn, _ = self._make_btn(
            "list-add-symbolic",
            "Añadir nueva barra",
            self._add_new_bar,
        )
        self._bars_sig: tuple[str, ...] = ()

        # 2. Edge position buttons (top / bottom / left / right)
        pos_pill = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=2)
        pos_pill.add_css_class("saturno-editor-pill-group")
        self._orientable_boxes.append(pos_pill)

        self._pos_btns: dict[str, Gtk.Button] = {}
        for edge, icon, tip in (
            ("top", "go-up-symbolic", "Mover arriba"),
            ("bottom", "go-down-symbolic", "Mover abajo"),
            ("left", "go-previous-symbolic", "Mover a la izquierda"),
            ("right", "go-next-symbolic", "Mover a la derecha"),
        ):
            btn, _ = self._make_btn(icon, tip, lambda e=edge: self._patch_target({"pos": e}))
            self._pos_btns[edge] = btn
            pos_pill.append(btn)

        # 3. Alignment buttons (start / center / end)
        align_pill = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=2)
        align_pill.add_css_class("saturno-editor-pill-group")
        self._orientable_boxes.append(align_pill)

        self._align_btns: dict[str, Gtk.Button] = {}
        for align_val, icon, tip in (
            ("start", "format-justify-left-symbolic", "Alinear al inicio"),
            ("center", "format-justify-center-symbolic", "Centrar contenido"),
            ("end", "format-justify-right-symbolic", "Alinear al final"),
        ):
            btn, _ = self._make_btn(icon, tip, lambda a=align_val: self._patch_target({"align": a}))
            self._align_btns[align_val] = btn
            align_pill.append(btn)

        # 4. Thickness stepper
        thick_pill = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=1)
        thick_pill.add_css_class("saturno-editor-stepper")
        thick_pill.set_tooltip_text("Grosor (clic o rueda del ratón)")
        self._orientable_boxes.append(thick_pill)

        thick_dec, _ = self._make_btn("list-remove-symbolic", "Reducir grosor (−4px)", lambda: self._step_thickness(-4))
        self._thick_val_lbl = Gtk.Label(label="34px")
        self._thick_val_lbl.add_css_class("saturno-editor-val")
        thick_inc, _ = self._make_btn("list-add-symbolic", "Aumentar grosor (+4px)", lambda: self._step_thickness(4))
        thick_pill.append(thick_dec)
        thick_pill.append(self._thick_val_lbl)
        thick_pill.append(thick_inc)
        self._attach_wheel(thick_pill, lambda delta: self._step_thickness(4 if delta < 0 else -4))

        # 5. Gap stepper
        gap_pill = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=1)
        gap_pill.add_css_class("saturno-editor-stepper")
        gap_pill.set_tooltip_text("Margen / separación del borde (clic o rueda)")
        self._orientable_boxes.append(gap_pill)

        gap_dec, _ = self._make_btn("list-remove-symbolic", "Reducir margen (−2px)", lambda: self._step_gap(-2))
        self._gap_val_lbl = Gtk.Label(label="8px")
        self._gap_val_lbl.add_css_class("saturno-editor-val")
        gap_inc, _ = self._make_btn("list-add-symbolic", "Aumentar margen (+2px)", lambda: self._step_gap(2))
        gap_pill.append(gap_dec)
        gap_pill.append(self._gap_val_lbl)
        gap_pill.append(gap_inc)
        self._attach_wheel(gap_pill, lambda delta: self._step_gap(2 if delta < 0 else -2))

        # 6. Fill / Floating Capsule + Bar Mode cycle + Settings shortcut
        layout_pill = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=2)
        layout_pill.add_css_class("saturno-editor-pill-group")
        self._orientable_boxes.append(layout_pill)

        self._fill_btn, self._fill_lbl = self._make_btn(
            "view-fullscreen-symbolic",
            "Alternar borde completo / cápsula flotante",
            self._toggle_fill,
            label_text="Borde",
        )
        if self._fill_lbl is not None:
            self._h_labels.append(self._fill_lbl)
        layout_pill.append(self._fill_btn)

        self._mode_btn, self._mode_lbl = self._make_btn(
            "view-reveal-symbolic",
            _MODE_CYCLE[0][2],
            self._cycle_bar_mode,
            label_text=_MODE_CYCLE[0][1],
        )
        if self._mode_lbl is not None:
            self._h_labels.append(self._mode_lbl)
        layout_pill.append(self._mode_btn)

        settings_btn, _ = self._make_btn(
            "preferences-system-symbolic",
            "Abrir módulo Saturno completo en Ajustes",
            self._open_full,
        )
        self._delete_bar_btn, _ = self._make_btn(
            "user-trash-symbolic",
            "Eliminar esta barra (mueve sus módulos a Barra 1)",
            self._delete_current_bar,
        )
        self._delete_bar_btn.set_visible(False)

        bar_groups: list[Gtk.Widget] = [
            self._target_pill,
            pos_pill,
            align_pill,
            thick_pill,
            gap_pill,
            layout_pill,
            self._delete_bar_btn,
            settings_btn,
        ]
        self._delete_bar_sep = None
        for idx, grp in enumerate(bar_groups):
            if idx > 0:
                sep = self._make_sep()
                self._separators.append(sep)
                self._bar_controls_box.append(sep)
                if grp is self._delete_bar_btn:
                    self._delete_bar_sep = sep
            self._bar_controls_box.append(grp)
        if self._delete_bar_sep is not None:
            self._delete_bar_sep.set_visible(False)

        # Element selection mode (Blue selection): Microapp or Individual App
        back_btn, back_lbl = self._make_btn(
            "go-previous-symbolic",
            "Volver a editar propiedades de la barra",
            self._return_to_bar,
            label_text="Barra",
        )
        if back_lbl is not None:
            self._h_labels.append(back_lbl)

        self._item_chip_lbl = Gtk.Label(label="Elemento")
        self._item_chip_lbl.add_css_class("saturno-editor-item-chip")
        self._item_chip_lbl.set_ellipsize(Pango.EllipsizeMode.END)

        self._item_bar_pill = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=2)
        self._item_bar_pill.add_css_class("saturno-editor-pill-group")
        self._orientable_boxes.append(self._item_bar_pill)
        self._item_bar_btns: dict[str, Gtk.Button] = {}
        self._item_bar_labels: list[Gtk.Label] = []
        self._rebuild_bar_buttons()

        item_slot_pill = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=2)
        item_slot_pill.add_css_class("saturno-editor-pill-group")
        self._orientable_boxes.append(item_slot_pill)
        self._item_slot_btns: dict[str, Gtk.Button] = {}
        for slot_val, icon, lbl_txt, tip in (
            ("start", "format-justify-left-symbolic", "Izq", "Colocar al inicio / izquierda de la barra"),
            ("center", "format-justify-center-symbolic", "Centro", "Colocar en el centro de la barra"),
            ("end", "format-justify-right-symbolic", "Der", "Colocar al final / derecha de la barra"),
        ):
            btn, lbl = self._make_btn(icon, tip, lambda s=slot_val: self._set_item_slot(s), label_text=lbl_txt)
            self._item_slot_btns[slot_val] = btn
            if lbl is not None:
                self._h_labels.append(lbl)
            item_slot_pill.append(btn)

        item_order_pill = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=2)
        item_order_pill.add_css_class("saturno-editor-pill-group")
        self._orientable_boxes.append(item_order_pill)
        ord_prev, _ = self._make_btn("go-previous-symbolic", "Mover una posición antes", lambda: self._nudge_item_order(-1))
        ord_next, _ = self._make_btn("go-next-symbolic", "Mover una posición después", lambda: self._nudge_item_order(1))
        item_order_pill.append(ord_prev)
        item_order_pill.append(ord_next)

        self._item_parent_btn, parent_lbl = self._make_btn(
            "view-app-grid-symbolic",
            "Editar el bloque de apps completo",
            self._select_parent_module,
            label_text="Bloque",
        )
        if parent_lbl is not None:
            self._h_labels.append(parent_lbl)

        self._item_sm_style_btns: dict[str, Gtk.Button] = {}
        self._item_sm_style_pill = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=2)
        self._item_sm_style_pill.add_css_class("saturno-editor-pill-group")
        self._orientable_boxes.append(self._item_sm_style_pill)
        for st_val, st_icon, st_lbl, st_tip in (
            ("win11", "view-app-grid-symbolic", "Win 11", "Estilo Windows 11 (centrado)"),
            ("win10", "view-list-symbolic", "Win 10", "Estilo Windows 10 (clásico en esquina)"),
            ("ubuntu", "view-grid-symbolic", "Ubuntu", "Estilo Ubuntu / Sótano (escritorios y apps)"),
        ):
            sbtn, slbl = self._make_btn(st_icon, st_tip, lambda s=st_val: self._set_item_startmenu_style(s), label_text=st_lbl)
            self._item_sm_style_btns[st_val] = sbtn
            if slbl is not None:
                self._h_labels.append(slbl)
            self._item_sm_style_pill.append(sbtn)

        self._item_parent_sep = self._make_sep()
        self._separators.append(self._item_parent_sep)
        self._item_sm_style_sep = self._make_sep()
        self._separators.append(self._item_sm_style_sep)
        item_groups: list[Gtk.Widget] = [
            back_btn,
            self._item_chip_lbl,
            self._item_bar_pill,
            item_slot_pill,
            item_order_pill,
            self._item_sm_style_pill,
            self._item_parent_btn,
        ]
        for idx, grp in enumerate(item_groups):
            if idx > 0:
                if grp is self._item_parent_btn:
                    self._item_controls_box.append(self._item_parent_sep)
                elif grp is self._item_sm_style_pill:
                    self._item_controls_box.append(self._item_sm_style_sep)
                else:
                    sep = self._make_sep()
                    self._separators.append(sep)
                    self._item_controls_box.append(sep)
            self._item_controls_box.append(grp)
        self._item_controls_box.set_visible(False)

        # Shared trailing action: Listo
        done_btn, done_lbl = self._make_btn(
            "object-select-symbolic",
            "Finalizar edición (Super + K / Esc)",
            lambda: self.close_editor(sync_ags=True),
            label_text="Listo",
            extra_class="saturno-editor-done",
        )
        if done_lbl is not None:
            self._h_labels.append(done_lbl)

        tail_sep = self._make_sep()
        self._separators.append(tail_sep)
        self._surface.set_halign(Gtk.Align.CENTER)
        self._surface.set_valign(Gtk.Align.CENTER)
        self._surface.append(self._bar_controls_box)
        self._surface.append(tail_sep)
        self._surface.append(done_btn)

        # Menú del elemento seleccionado (azul): aparece junto al menú de la barra, que no cambia.
        self._item_surface = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=6)
        self._item_surface.add_css_class("saturno-editor-surface")
        self._item_surface.add_css_class("saturno-editor-item-mode")
        self._item_surface.add_css_class("saturno-editor-horizontal")
        self._item_surface.set_halign(Gtk.Align.CENTER)
        self._item_surface.set_valign(Gtk.Align.CENTER)
        self._item_surface.append(self._item_controls_box)
        self._item_surface.set_visible(False)
        self._orientable_boxes.append(self._item_surface)
        self._item_controls_box.set_visible(True)

        self._stack = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
        self._stack.set_halign(Gtk.Align.CENTER)
        self._stack.set_valign(Gtk.Align.CENTER)
        self._stack.append(self._surface)
        self._stack.append(self._item_surface)

        self.set_child(self._stack)

    def _attach_wheel(self, widget: Gtk.Widget, on_step: Callable[[float], None]) -> None:
        ctrl = Gtk.EventControllerScroll.new(Gtk.EventControllerScrollFlags.VERTICAL)

        def _on_scroll(_c: Gtk.EventControllerScroll, _dx: float, dy: float) -> bool:
            if abs(dy) >= 0.01:
                on_step(dy)
                return True
            return False

        ctrl.connect("scroll", _on_scroll)
        widget.add_controller(ctrl)

    def _clear_remap_idle(self) -> None:
        if self._remap_idle_id is not None:
            try:
                GLib.source_remove(self._remap_idle_id)
            except Exception:
                pass
            self._remap_idle_id = None

    def _find_gdk_monitor_by_name(self, name: str | None) -> Gdk.Monitor | None:
        if not name:
            return None
        display = Gdk.Display.get_default()
        if display is None:
            return None
        monitors = display.get_monitors()
        for i in range(monitors.get_n_items()):
            gm = monitors.get_item(i)
            if gm and gm.get_connector() == name:
                return gm
        return None

    def _get_focused_gdk_monitor(self) -> Gdk.Monitor | None:
        display = Gdk.Display.get_default()
        if display is None:
            return None
        monitors = display.get_monitors()
        n = monitors.get_n_items()
        if n == 0:
            return None
        hypr_mons = hyprctl_json("monitors") or []
        focused_name = next((m.get("name") for m in hypr_mons if m.get("focused")), None)
        if focused_name:
            for i in range(n):
                gm = monitors.get_item(i)
                if gm and gm.get_connector() == focused_name:
                    return gm
        return monitors.get_item(0)

    def _apply_margins(self) -> None:
        L = self._layer_shell
        if L is None:
            return
        pos = self._current_pos
        margins = {
            L.Edge.TOP: 10 if pos == "top" else 0,
            L.Edge.BOTTOM: 10 if pos == "bottom" else 0,
            L.Edge.LEFT: 10 if pos == "left" else 0,
            L.Edge.RIGHT: 10 if pos == "right" else 0,
        }
        for edge, val in margins.items():
            L.set_margin(self, edge, val)

    def _prepare_layer_shell_for_show(self, mon: Gdk.Monitor | None = None) -> None:
        L = self._layer_shell
        if L is None:
            return
        pos = self._current_pos
        L.set_namespace(self, "saturno")
        L.set_layer(self, L.Layer.OVERLAY)
        L.set_keyboard_mode(self, L.KeyboardMode.ON_DEMAND)
        L.set_exclusive_zone(self, 0)
        target_mon = mon or self._last_applied_mon
        if target_mon is not None:
            L.set_monitor(self, target_mon)
            self._last_applied_mon = target_mon
        L.set_anchor(self, L.Edge.TOP, pos == "top")
        L.set_anchor(self, L.Edge.BOTTOM, pos == "bottom")
        L.set_anchor(self, L.Edge.LEFT, pos == "left")
        L.set_anchor(self, L.Edge.RIGHT, pos == "right")
        self._apply_margins()

    def _remap_after_edge_switch(self, mon: Gdk.Monitor | None = None) -> None:
        self._clear_remap_idle()
        if self.get_visible():
            self.set_visible(False)

        def _do_remap() -> bool:
            self._remap_idle_id = None
            if not self._is_open:
                return False
            self.sync_orientation(mon=mon, force=True)
            self._prepare_layer_shell_for_show(mon=mon)
            self.set_opacity(1.0)
            self._surface.set_opacity(1.0)
            self.set_visible(True)
            self.present()
            self.queue_resize()
            self.queue_draw()
            return False

        self._remap_idle_id = GLib.idle_add(_do_remap)

    def sync_orientation(self, mon: Gdk.Monitor | None = None, force: bool = False) -> None:
        """Adapt editor orientation (horizontal vs vertical) & anchored edge to bar/dock."""
        entry = self._pos_data.get(self._target, self._pos_data.get("bar", {}))
        pos = entry.get("pos", "top")
        if pos not in ("top", "bottom", "left", "right"):
            pos = "top"
        self._current_pos = pos
        vertical = pos in ("left", "right")
        self._vertical = vertical

        orient_key = (self._target, pos, vertical)
        orient_changed = self._last_orient_key != orient_key
        if orient_changed:
            self._last_orient_key = orient_key
            gtk_orient = Gtk.Orientation.VERTICAL if vertical else Gtk.Orientation.HORIZONTAL
            sep_orient = Gtk.Orientation.HORIZONTAL if vertical else Gtk.Orientation.VERTICAL
            for box in self._orientable_boxes:
                box.set_orientation(gtk_orient)
            self._stack.set_orientation(Gtk.Orientation.HORIZONTAL if vertical else Gtk.Orientation.VERTICAL)
            # El menú del elemento queda del lado de adentro (más lejos del borde de la pantalla)
            if pos in ("bottom", "right"):
                self._stack.reorder_child_after(self._surface, self._item_surface)
            else:
                self._stack.reorder_child_after(self._item_surface, self._surface)
            for sep in self._separators:
                sep.set_orientation(sep_orient)
            for lbl in self._h_labels:
                lbl.set_visible(not vertical)

            for surf in (self._surface, self._item_surface):
                if vertical:
                    surf.remove_css_class("saturno-editor-horizontal")
                    surf.add_css_class("saturno-editor-vertical")
                else:
                    surf.remove_css_class("saturno-editor-vertical")
                    surf.add_css_class("saturno-editor-horizontal")
            if vertical:
                self._item_chip_lbl.set_max_width_chars(6)
            else:
                self._item_chip_lbl.set_max_width_chars(-1)

            self.set_default_size(-1, -1)
            self.queue_resize()

        self._sync_controls()

        L = self._layer_shell
        if L is None:
            return
        if mon is not None and mon != self._last_applied_mon:
            L.set_monitor(self, mon)
            self._last_applied_mon = mon

        if force or orient_changed:
            # Single-edge anchoring centers automatically along the bar/dock axis
            L.set_anchor(self, L.Edge.TOP, pos == "top")
            L.set_anchor(self, L.Edge.BOTTOM, pos == "bottom")
            L.set_anchor(self, L.Edge.LEFT, pos == "left")
            L.set_anchor(self, L.Edge.RIGHT, pos == "right")
            self._apply_margins()

    def _rebuild_bar_buttons(self) -> None:
        bar_ids = _get_ordered_bar_ids(self._pos_data)
        sig = tuple(bar_ids)
        if sig == self._bars_sig:
            return
        self._bars_sig = sig

        for lbl in self._target_btn_labels:
            if lbl in self._h_labels:
                self._h_labels.remove(lbl)
        self._target_btn_labels.clear()
        while (child := self._target_pill.get_first_child()) is not None:
            self._target_pill.remove(child)
        self._target_btns.clear()

        for lbl in self._item_bar_labels:
            if lbl in self._h_labels:
                self._h_labels.remove(lbl)
        self._item_bar_labels.clear()
        while (child := self._item_bar_pill.get_first_child()) is not None:
            self._item_bar_pill.remove(child)
        self._item_bar_btns.clear()

        for idx, bid in enumerate(bar_ids):
            lbl_txt = _bar_display_label(bid, idx)
            btn, lbl = self._make_btn(
                "view-grid-symbolic",
                f"Editar {lbl_txt}",
                lambda t=bid: self.set_target(t),
                label_text=lbl_txt,
            )
            self._target_btns[bid] = btn
            if lbl is not None:
                self._target_btn_labels.append(lbl)
                self._h_labels.append(lbl)
                lbl.set_visible(not self._vertical)
            self._target_pill.append(btn)

            ibtn, ilbl = self._make_btn(
                "view-grid-symbolic",
                f"Mover este elemento a {lbl_txt}",
                lambda b=bid: self._move_item_to_bar(b),
                label_text=lbl_txt,
            )
            self._item_bar_btns[bid] = ibtn
            if ilbl is not None:
                self._item_bar_labels.append(ilbl)
                self._h_labels.append(ilbl)
                ilbl.set_visible(not self._vertical)
            self._item_bar_pill.append(ibtn)

        self._target_pill.append(self._add_bar_btn)

    def _add_new_bar(self) -> None:
        if not ags_is_running():
            return
        ags_eval("globalThis.addBar && globalThis.addBar()")
        GLib.timeout_add(180, self._after_bar_list_mutated, True)

    def _delete_current_bar(self) -> None:
        if self._target == "bar" or not ags_is_running():
            return
        target_id = self._target
        ags_eval(f"globalThis.removeBar && globalThis.removeBar({json.dumps(target_id)})")
        self._target = "bar"
        self._selected_item = None
        GLib.timeout_add(180, self._after_bar_list_mutated, False)

    def _after_bar_list_mutated(self, select_newest: bool) -> bool:
        self._pos_data = read_positions()
        bar_ids = _get_ordered_bar_ids(self._pos_data)
        if select_newest and bar_ids:
            self._target = bar_ids[-1]
        elif self._target not in bar_ids:
            self._target = "bar"
        self._rebuild_bar_buttons()
        self.sync_orientation(force=True)
        self.queue_resize()
        self.queue_draw()
        return GLib.SOURCE_REMOVE

    def _sync_controls(self) -> None:
        self._updating = True
        try:
            self._rebuild_bar_buttons()
            bar_ids = _get_ordered_bar_ids(self._pos_data)
            if self._target not in bar_ids:
                self._target = "bar"
            entry = self._pos_data.get(self._target, {})
            pos = entry.get("pos", "top")
            align = entry.get("align", "center")
            fill = entry.get("fill", False if self._target == "dock" else True)
            gap = int(entry.get("gap", 0))
            thickness = int(entry.get("thickness", 44 if self._target == "dock" else 34))

            show_del = self._target != "bar"
            self._delete_bar_btn.set_visible(show_del)
            if self._delete_bar_sep is not None:
                self._delete_bar_sep.set_visible(show_del)

            for tid, btn in self._target_btns.items():
                if tid == self._target:
                    btn.add_css_class("is-active")
                else:
                    btn.remove_css_class("is-active")

            for edge, btn in self._pos_btns.items():
                if edge == pos:
                    btn.add_css_class("is-active")
                else:
                    btn.remove_css_class("is-active")

            for al, btn in self._align_btns.items():
                if al == align:
                    btn.add_css_class("is-active")
                else:
                    btn.remove_css_class("is-active")

            if fill:
                self._fill_btn.add_css_class("is-active")
                if self._fill_lbl is not None:
                    self._fill_lbl.set_text("Borde")
            else:
                self._fill_btn.remove_css_class("is-active")
                if self._fill_lbl is not None:
                    self._fill_lbl.set_text("Cápsula")

            suffix = "" if self._vertical else "px"
            self._thick_val_lbl.set_text(f"{thickness}{suffix}")
            self._gap_val_lbl.set_text(f"{gap}{suffix}")

            self._mode_btn.set_visible(self._target == "bar")
            _, mode_lbl, mode_tip = _MODE_CYCLE[self._bar_mode_idx]
            if self._mode_lbl is not None:
                self._mode_lbl.set_text(mode_lbl)
            self._mode_btn.set_tooltip_text(mode_tip)

            has_item = self._selected_item is not None
            self._item_surface.set_visible(has_item)
            if has_item:
                self._sync_item_controls()
        finally:
            self._updating = False

    def _sync_item_controls(self) -> None:
        item = self._selected_item or {}
        kind = item.get("kind", "module")
        bar_id = item.get("barId", self._target)
        module_id = item.get("moduleId") or ("barapps" if bar_id == "bar" else "dockapps")
        app_id = item.get("appId") or ""

        if kind == "app":
            name = app_id.capitalize() if app_id else "App"
        else:
            name = _MODULE_LABELS.get(module_id, module_id.capitalize())
        self._item_chip_lbl.set_text(name)

        for bid, btn in self._item_bar_btns.items():
            if bid == bar_id:
                btn.add_css_class("is-active")
            else:
                btn.remove_css_class("is-active")

        host_entry = self._pos_data.get(bar_id, {})
        mods = host_entry.get("modules") or []
        cur_slot = "center"
        cur_sm_style = "win11"
        for m in mods:
            if isinstance(m, dict) and m.get("id") == module_id:
                cur_slot = m.get("slot", "center")
                cur_sm_style = str(m.get("style") or "win11").strip().lower()
                break
        for sval, btn in self._item_slot_btns.items():
            if sval == cur_slot:
                btn.add_css_class("is-active")
            else:
                btn.remove_css_class("is-active")

        is_startmenu = kind == "module" and module_id == "startmenu"
        self._item_sm_style_sep.set_visible(is_startmenu)
        self._item_sm_style_pill.set_visible(is_startmenu)
        if is_startmenu:
            for st_val, btn in self._item_sm_style_btns.items():
                if st_val == cur_sm_style:
                    btn.add_css_class("is-active")
                else:
                    btn.remove_css_class("is-active")

        self._item_parent_sep.set_visible(kind == "app")
        self._item_parent_btn.set_visible(kind == "app")

    def _return_to_bar(self) -> None:
        bar_id = (self._selected_item or {}).get("barId") or self._target
        self._selected_item = None
        self._target = str(bar_id) if bar_id else "bar"
        self._sync_controls()
        if ags_is_running():
            ags_eval(f"globalThis.selectEditBar && globalThis.selectEditBar({json.dumps(self._target)})")
        self.queue_resize()
        self.queue_draw()

    def _move_item_to_bar(self, dst_bar: str) -> None:
        if not self._selected_item:
            return
        src_bar = self._selected_item.get("barId", self._target)
        if dst_bar == src_bar:
            return
        kind = self._selected_item.get("kind", "module")
        prev_pos = self._current_pos
        if kind == "app":
            app_id = self._selected_item.get("appId")
            if not app_id:
                return
            ags_eval(f"globalThis.moveEditApp({json.dumps(app_id)}, {json.dumps(src_bar)}, {json.dumps(dst_bar)})")
            self._selected_item = {
                "kind": "app",
                "barId": dst_bar,
                "moduleId": "dockapps",
                "appId": app_id,
            }
        else:
            mod_id = self._selected_item.get("moduleId")
            if not mod_id:
                return
            ags_eval(f"globalThis.moveEditModule({json.dumps(mod_id)}, {json.dumps(src_bar)}, {json.dumps(dst_bar)}, 'center')")
            self._selected_item = {
                "kind": "module",
                "barId": dst_bar,
                "moduleId": mod_id,
                "appId": None,
            }

        self._target = "dock" if dst_bar == "dock" else "bar"
        self._pos_data = read_positions()
        new_pos = self._pos_data.get(self._target, {}).get("pos", "top")
        if self._is_open and self.get_visible() and new_pos != prev_pos:
            self._remap_after_edge_switch()
            return
        self.sync_orientation(force=True)
        self.queue_resize()
        self.queue_draw()

    def _set_item_slot(self, slot_val: str) -> None:
        if not self._selected_item:
            return
        bar_id = self._selected_item.get("barId", self._target)
        mod_id = self._selected_item.get("moduleId")
        if not mod_id:
            return
        mods = self._pos_data.setdefault(bar_id, {}).setdefault("modules", [])
        for m in mods:
            if isinstance(m, dict) and m.get("id") == mod_id:
                m["slot"] = slot_val
        ags_eval(f"globalThis.setModuleSlot({json.dumps(bar_id)}, {json.dumps(mod_id)}, {json.dumps(slot_val)})")
        self._sync_controls()

    def _set_item_startmenu_style(self, style_val: str) -> None:
        if not self._selected_item:
            return
        bar_id = self._selected_item.get("barId", self._target)
        mod_id = self._selected_item.get("moduleId")
        if mod_id != "startmenu":
            return
        mods = self._pos_data.setdefault(bar_id, {}).setdefault("modules", [])
        for m in mods:
            if isinstance(m, dict) and m.get("id") == "startmenu":
                m["style"] = style_val
        ags_eval(
            f"globalThis.setModuleConfig && globalThis.setModuleConfig({json.dumps(bar_id)}, 'startmenu', {json.dumps({'style': style_val})})"
        )
        self._sync_controls()

    def _nudge_item_order(self, delta: int) -> None:
        if not self._selected_item:
            return
        bar_id = self._selected_item.get("barId", self._target)
        if self._selected_item.get("kind") == "app":
            app_id = self._selected_item.get("appId")
            if app_id:
                ags_eval(f"globalThis.nudgeAppOrder({json.dumps(bar_id)}, {json.dumps(app_id)}, {int(delta)})")
        else:
            mod_id = self._selected_item.get("moduleId")
            if mod_id:
                ags_eval(f"globalThis.nudgeModuleOrder({json.dumps(bar_id)}, {json.dumps(mod_id)}, {int(delta)})")

    def _select_parent_module(self) -> None:
        if not self._selected_item:
            return
        bar_id = self._selected_item.get("barId", self._target)
        mod_id = self._selected_item.get("moduleId")
        if not mod_id:
            return
        next_item = {"kind": "module", "barId": bar_id, "moduleId": mod_id, "appId": None}
        self._selected_item = next_item
        self._sync_controls()
        if ags_is_running():
            ags_eval(f"globalThis.selectEditItem && globalThis.selectEditItem({json.dumps(next_item)})")
        self.queue_resize()
        self.queue_draw()

    def set_target(self, target: str) -> None:
        clean = str(target or "bar").strip() or "bar"
        self._selected_item = None
        if clean == self._target:
            self._sync_controls()
            return
        prev_pos = self._current_pos
        self._target = clean
        self._pos_data = read_positions()
        new_pos = self._pos_data.get(clean, {}).get("pos", "top")
        if ags_is_running() and self._is_open:
            ags_eval(f"globalThis.selectEditBar && globalThis.selectEditBar({json.dumps(clean)})")
        if self._is_open and self.get_visible() and new_pos != prev_pos:
            self._remap_after_edge_switch()
            return
        self.sync_orientation(force=True)
        if self._is_open:
            self.queue_resize()
            self.queue_draw()

    def _patch_target(self, patch: dict[str, Any]) -> None:
        if self._updating:
            return
        prev_pos = self._current_pos
        entry = self._pos_data.setdefault(self._target, {})
        entry.update(patch)
        if ags_is_running():
            ags_eval(f"globalThis.barSet({json.dumps(patch)}, '{self._target}')")
        else:
            def _save() -> None:
                data = read_positions()
                data.setdefault(self._target, {}).update(patch)
                POSITIONS_JSON.write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8")

            run_bg_async(_save)
        new_pos = entry.get("pos", prev_pos)
        if self._is_open and self.get_visible() and "pos" in patch and new_pos != prev_pos:
            self._remap_after_edge_switch()
            return
        self.sync_orientation(force=False)

    def _step_thickness(self, delta: int) -> None:
        entry = self._pos_data.get(self._target, {})
        cur = int(entry.get("thickness", 44 if self._target == "dock" else 34))
        nxt = max(24, min(120, cur + delta))
        if nxt != cur:
            self._patch_target({"thickness": nxt})

    def _step_gap(self, delta: int) -> None:
        entry = self._pos_data.get(self._target, {})
        cur = int(entry.get("gap", 0))
        nxt = max(0, min(32, cur + delta))
        if nxt != cur:
            self._patch_target({"gap": nxt})

    def _toggle_fill(self) -> None:
        entry = self._pos_data.get(self._target, {})
        cur = bool(entry.get("fill", False if self._target == "dock" else True))
        self._patch_target({"fill": not cur})

    def _cycle_bar_mode(self) -> None:
        self._bar_mode_idx = (self._bar_mode_idx + 1) % len(_MODE_CYCLE)
        mode_id, mode_lbl, mode_tip = _MODE_CYCLE[self._bar_mode_idx]
        if self._mode_lbl is not None:
            self._mode_lbl.set_text(mode_lbl)
        self._mode_btn.set_tooltip_text(mode_tip)
        run_cmd_async([str(BARSET_SH), "mode", mode_id])

    def _open_full(self) -> None:
        self.close_editor(sync_ags=True)
        if callable(self._on_open_full_settings):
            self._on_open_full_settings()

    def on_positions_changed(self) -> None:
        self._pos_data = read_positions()
        if self._is_open and self.get_visible():
            self.sync_orientation(force=False)

    def open_editor(
        self,
        monitor_name: str | None = None,
        target: str | None = None,
        item: dict[str, Any] | None = None,
    ) -> None:
        self._clear_remap_idle()
        prev_pos = self._current_pos
        if item is not None:
            self._selected_item = dict(item)
            if item.get("barId"):
                self._target = str(item["barId"])
        else:
            self._selected_item = None
            if target:
                self._target = str(target)
        self._pos_data = read_positions()
        mon = self._find_gdk_monitor_by_name(monitor_name) or self._get_focused_gdk_monitor()
        self._is_open = True

        new_pos = self._pos_data.get(self._target, self._pos_data.get("bar", {})).get("pos", "top")
        if self.get_visible() and new_pos != prev_pos:
            self._remap_after_edge_switch(mon=mon)
            return

        self.sync_orientation(mon=mon, force=True)
        self._prepare_layer_shell_for_show(mon=mon)
        self.set_opacity(1.0)
        self._surface.set_opacity(1.0)
        if not self.get_visible():
            self.set_visible(True)
        self.present()
        self.queue_resize()
        self.queue_draw()

    def close_editor(self, sync_ags: bool = True) -> None:
        self._clear_remap_idle()
        self._is_open = False
        self._selected_item = None

        if self._layer_shell is not None:
            self._layer_shell.set_keyboard_mode(self, self._layer_shell.KeyboardMode.NONE)
        if self.get_visible():
            self.set_visible(False)

        if sync_ags:
            ags_eval("globalThis.setEditMode(false)")

    def toggle_editor(
        self,
        monitor_name: str | None = None,
        target: str | None = None,
        item: dict[str, Any] | None = None,
    ) -> None:
        if self.is_open:
            if item is not None:
                self.open_editor(monitor_name=monitor_name, target=target, item=item)
            elif target in ("bar", "dock") and target != self._target:
                self.set_target(target)
                self.present()
            else:
                self.close_editor(sync_ags=True)
        else:
            self.open_editor(monitor_name=monitor_name, target=target, item=item)
