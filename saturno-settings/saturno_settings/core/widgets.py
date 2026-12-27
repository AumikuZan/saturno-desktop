"""Reusable Android Material You GTK4 / Libadwaita OOP widgets."""

from __future__ import annotations

import colorsys
import math
from typing import Callable

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")
gi.require_version("Gdk", "4.0")
gi.require_version("Graphene", "1.0")
from gi.repository import Adw, Gdk, Graphene, Gtk, Pango

from .runner import Debouncer


class FixedCoverPicture(Gtk.Widget):
    """Fixed-size clipped viewport ('window') that center-crops any image without resizing."""

    __gtype_name__ = "SaturnoFixedCoverPicture"

    def __init__(self, width: int, height: int, css_class: str = "") -> None:
        super().__init__()
        self._w = int(width)
        self._h = int(height)
        self._texture: Gdk.Texture | None = None
        self.set_size_request(self._w, self._h)
        self.set_halign(Gtk.Align.CENTER)
        self.set_valign(Gtk.Align.CENTER)
        self.set_hexpand(False)
        self.set_vexpand(False)
        self.set_overflow(Gtk.Overflow.HIDDEN)
        if css_class:
            self.add_css_class(css_class)

    def set_texture(self, texture: Gdk.Texture | None) -> None:
        self._texture = texture
        self.queue_draw()

    def set_texture_file(self, path: object) -> None:
        if not path:
            self._texture = None
            self.queue_draw()
            return
        try:
            self._texture = Gdk.Texture.new_from_filename(str(path))
        except Exception:
            self._texture = None
        self.queue_draw()

    def do_measure(self, orientation: Gtk.Orientation, for_size: int) -> tuple[int, int, int, int]:
        if orientation == Gtk.Orientation.HORIZONTAL:
            return (self._w, self._w, -1, -1)
        return (self._h, self._h, -1, -1)

    def do_get_request_mode(self) -> Gtk.SizeRequestMode:
        return Gtk.SizeRequestMode.CONSTANT_SIZE

    def do_snapshot(self, snapshot: Gtk.Snapshot) -> None:
        tex = self._texture
        if tex is None:
            return
        vw = float(self.get_width())
        vh = float(self.get_height())
        tw = float(tex.get_width())
        th = float(tex.get_height())
        if vw <= 0 or vh <= 0 or tw <= 0 or th <= 0:
            return
        scale = max(vw / tw, vh / th)
        dw = tw * scale
        dh = th * scale
        dx = (vw - dw) * 0.5
        dy = (vh - dh) * 0.5
        snapshot.push_clip(Graphene.Rect().init(0.0, 0.0, vw, vh))
        snapshot.append_texture(tex, Graphene.Rect().init(dx, dy, dw, dh))
        snapshot.pop()


class FixedViewport(Gtk.Widget):
    """Strict fixed-size clipped container: child content can never resize the host window."""

    __gtype_name__ = "SaturnoFixedViewport"

    def __init__(self, child: Gtk.Widget, width: int, height: int) -> None:
        super().__init__()
        self._w = int(width)
        self._h = int(height)
        self._child: Gtk.Widget | None = child
        self.set_size_request(self._w, self._h)
        self.set_hexpand(False)
        self.set_vexpand(False)
        self.set_overflow(Gtk.Overflow.HIDDEN)
        child.set_parent(self)

    def set_fixed_size(self, width: int, height: int) -> None:
        nw, nh = int(width), int(height)
        if nw == self._w and nh == self._h:
            return
        self._w = nw
        self._h = nh
        self.set_size_request(nw, nh)
        self.queue_resize()

    def do_measure(self, orientation: Gtk.Orientation, for_size: int) -> tuple[int, int, int, int]:
        if orientation == Gtk.Orientation.HORIZONTAL:
            return (self._w, self._w, -1, -1)
        return (self._h, self._h, -1, -1)

    def do_get_request_mode(self) -> Gtk.SizeRequestMode:
        return Gtk.SizeRequestMode.CONSTANT_SIZE

    def do_size_allocate(self, width: int, height: int, baseline: int) -> None:
        if self._child is not None and self._child.should_layout():
            self._child.measure(Gtk.Orientation.HORIZONTAL, -1)
            self._child.measure(Gtk.Orientation.VERTICAL, width)
            self._child.allocate(width, height, baseline, None)

    def do_dispose(self) -> None:
        if self._child is not None:
            self._child.unparent()
            self._child = None
        Gtk.Widget.do_dispose(self)


def lock_preferences_page_scroll(page: Gtk.Widget) -> None:
    """Prevent an Adw.PreferencesPage / ScrolledWindow from propagating natural size to host."""
    page.set_vexpand(True)
    page.set_hexpand(True)
    page.set_valign(Gtk.Align.FILL)
    page.set_halign(Gtk.Align.FILL)
    inner = page.get_first_child()
    if isinstance(inner, Gtk.ScrolledWindow):
        inner.set_vexpand(True)
        inner.set_hexpand(True)
        inner.set_valign(Gtk.Align.FILL)
        inner.set_halign(Gtk.Align.FILL)
        inner.set_policy(Gtk.PolicyType.NEVER, Gtk.PolicyType.AUTOMATIC)
        inner.set_propagate_natural_width(False)
        inner.set_propagate_natural_height(False)
        inner.set_overlay_scrolling(True)


def create_category_badge(icon_name: str, badge_style: str = "primary", size: int = 40) -> Adw.Bin:
    """Create an Android-style circular colored icon badge with exact centered icon."""
    badge = Adw.Bin()
    badge.set_hexpand(False)
    badge.set_vexpand(False)
    badge.set_halign(Gtk.Align.START)
    badge.set_valign(Gtk.Align.CENTER)
    badge.set_size_request(size, size)
    badge.add_css_class("android-badge")
    badge.add_css_class(f"android-badge-{badge_style}")
    if size <= 32:
        badge.add_css_class("android-badge-sm")

    px = 20 if size >= 38 else 16
    icon = Gtk.Image.new_from_icon_name(icon_name)
    icon.set_pixel_size(px)
    icon.set_hexpand(False)
    icon.set_vexpand(False)
    icon.set_halign(Gtk.Align.CENTER)
    icon.set_valign(Gtk.Align.CENTER)
    badge.set_child(icon)
    return badge


class ComingSoonRow(Adw.ActionRow):
    """Standardized row for planned options marked with a 'Próximamente' pill."""

    def __init__(
        self,
        title: str,
        subtitle: str,
        icon_name: str = "alarm-symbolic",
    ) -> None:
        super().__init__()
        self.set_title(title)
        self.set_subtitle(subtitle)
        self.set_activatable(False)
        self.set_sensitive(True)

        icon = Gtk.Image.new_from_icon_name(icon_name)
        icon.set_opacity(0.65)
        self.add_prefix(icon)

        pill = Gtk.Label(label="Próximamente")
        pill.add_css_class("coming-soon-pill")
        pill.set_valign(Gtk.Align.CENTER)
        self.add_suffix(pill)


class SliderRow(Adw.ActionRow):
    """Android-style preference row with embedded Gtk.Scale, numeric value pill & debouncing."""

    def __init__(
        self,
        title: str,
        subtitle: str = "",
        icon_name: str | None = None,
        min_val: float = 0.0,
        max_val: float = 100.0,
        step: float = 1.0,
        value: float = 0.0,
        unit: str = "",
        digits: int = 0,
        on_change: Callable[[float], None] | None = None,
        debounce_ms: int = 60,
    ) -> None:
        super().__init__()
        self.set_title(title)
        if subtitle:
            self.set_subtitle(subtitle)

        self._unit = unit
        self._digits = digits
        self._on_change = on_change
        self._debouncer = Debouncer(debounce_ms)
        self._updating = False
        self._is_dragging = False
        self._last_sent_value: float | None = None
        self.set_activatable(False)

        if icon_name:
            self.add_prefix(Gtk.Image.new_from_icon_name(icon_name))

        self.adjustment = Gtk.Adjustment(
            value=float(value),
            lower=float(min_val),
            upper=float(max_val),
            step_increment=float(step),
            page_increment=float(step * 5),
        )

        self.scale = Gtk.Scale(
            orientation=Gtk.Orientation.HORIZONTAL,
            adjustment=self.adjustment,
        )
        self.scale.set_draw_value(False)
        self.scale.set_digits(digits)
        self.scale.set_hexpand(False)
        self.scale.set_halign(Gtk.Align.END)
        self.scale.set_size_request(148, -1)
        self.scale.set_valign(Gtk.Align.CENTER)

        # Observe drag state in CAPTURE phase without claiming events so Gtk.Scale
        # keeps full pointer control while external refreshes are paused during drag.
        self._drag_ctrl = Gtk.GestureDrag()
        self._drag_ctrl.set_propagation_phase(Gtk.PropagationPhase.CAPTURE)
        self._drag_ctrl.connect("drag-begin", self._on_drag_begin)
        self._drag_ctrl.connect("drag-end", self._on_drag_end)
        self._drag_ctrl.connect("cancel", self._on_drag_cancel)
        self.scale.add_controller(self._drag_ctrl)
        self.scale.connect("unmap", self._on_scale_unmap)

        max_chars = max(len(self._format_val(float(min_val))), len(self._format_val(float(max_val))), 4)
        self.value_label = Gtk.Label()
        self.value_label.add_css_class("value-pill")
        self.value_label.set_width_chars(max_chars)
        self.value_label.set_xalign(1.0)
        self.value_label.set_valign(Gtk.Align.CENTER)
        self._update_label(float(value))

        box = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=10)
        box.set_valign(Gtk.Align.CENTER)
        box.set_halign(Gtk.Align.END)
        box.append(self.scale)
        box.append(self.value_label)
        self.add_suffix(box)

        self.adjustment.connect("value-changed", self._handle_value_changed)

    def _on_drag_begin(self, _gesture: Gtk.GestureDrag, _x: float, _y: float) -> None:
        self._is_dragging = True

    def _on_drag_end(self, _gesture: Gtk.GestureDrag, _ox: float, _oy: float) -> None:
        self._is_dragging = False
        self._flush_pending_change()

    def _on_drag_cancel(self, _gesture: Gtk.GestureDrag, _seq) -> None:
        self._is_dragging = False

    def _on_scale_unmap(self, _widget: Gtk.Widget) -> None:
        self._is_dragging = False

    def _flush_pending_change(self) -> None:
        if self._updating or self._on_change is None:
            return
        val = self.adjustment.get_value()
        if self._last_sent_value is not None and abs(val - self._last_sent_value) < 1e-6:
            return
        self._debouncer.cancel()
        self._last_sent_value = val
        cb = self._on_change
        cb(val)

    def _format_val(self, val: float) -> str:
        if self._digits == 0:
            num = f"{int(round(val))}"
        else:
            num = f"{val:.{self._digits}f}"
        return f"{num}{self._unit}"

    def _update_label(self, val: float) -> None:
        self.value_label.set_text(self._format_val(val))

    def set_value_silent(self, val: float) -> None:
        """Update slider position without firing on_change (ignored while user drags)."""
        if self._is_dragging:
            return
        self._updating = True
        try:
            clamped = max(self.adjustment.get_lower(), min(self.adjustment.get_upper(), float(val)))
            self.adjustment.set_value(clamped)
            self._update_label(clamped)
            self._last_sent_value = clamped
        finally:
            self._updating = False

    def get_value(self) -> float:
        return self.adjustment.get_value()

    def _handle_value_changed(self, adj: Gtk.Adjustment) -> None:
        val = adj.get_value()
        self._update_label(val)
        if self._updating or self._on_change is None:
            return
        cb = self._on_change

        def _commit() -> None:
            self._last_sent_value = val
            cb(val)

        self._debouncer.call(_commit)


class GuardedSwitchRow(Adw.ActionRow):
    """Switch preference row with silent programmatic updates so refresh never triggers side effects."""

    def __init__(
        self,
        title: str,
        subtitle: str = "",
        icon_name: str | None = None,
        active: bool = False,
        on_toggle: Callable[[bool], None] | None = None,
    ) -> None:
        super().__init__()
        self.set_title(title)
        if subtitle:
            self.set_subtitle(subtitle)
        if icon_name:
            self.add_prefix(Gtk.Image.new_from_icon_name(icon_name))

        self._updating = False
        self._on_toggle = on_toggle

        self.switch = Gtk.Switch(valign=Gtk.Align.CENTER)
        self.add_suffix(self.switch)
        self.set_activatable_widget(self.switch)

        self.set_active_silent(active)
        self.switch.connect("notify::active", self._handle_notify)

    def get_active(self) -> bool:
        return bool(self.switch.get_active())

    def set_active_silent(self, state: bool) -> None:
        self._updating = True
        try:
            self.switch.set_active(bool(state))
        finally:
            self._updating = False

    def _handle_notify(self, *_args) -> None:
        if self._updating or self._on_toggle is None:
            return
        self._on_toggle(bool(self.switch.get_active()))


class SwatchChip(Gtk.Box):
    """Compact Material You color swatch chip with live CSS color update."""

    def __init__(self, label: str, hex_color: str) -> None:
        super().__init__(orientation=Gtk.Orientation.VERTICAL, spacing=4)
        self.set_halign(Gtk.Align.CENTER)

        self.swatch = Gtk.Box()
        self.swatch.add_css_class("color-swatch")
        self._provider = Gtk.CssProvider()
        self.swatch.get_style_context().add_provider(
            self._provider, Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION
        )

        self.lbl = Gtk.Label(label=label)
        self.lbl.add_css_class("dim-label")
        self.lbl.add_css_class("caption")
        self.lbl.set_ellipsize(Pango.EllipsizeMode.END)
        self.lbl.set_max_width_chars(8)

        self.append(self.swatch)
        self.append(self.lbl)
        self.set_color(hex_color)

    def set_color(self, hex_color: str) -> None:
        clean = (hex_color or "#424754").strip()
        if not clean.startswith("#"):
            clean = f"#{clean}"
        self._provider.load_from_string(f".color-swatch {{ background-color: {clean}; }}")
        self.swatch.set_tooltip_text(clean)


class InlineModalOverlay(Gtk.Overlay):
    """In-window modal stack overlay so dialogs render over the host window without spawning new top-levels."""

    def __init__(self, base_child: Gtk.Widget) -> None:
        super().__init__()
        self._layers: list[Gtk.Widget] = []
        self.set_child(base_child)

    def has_modals(self) -> bool:
        return bool(self._layers)

    def present_modal(
        self,
        card: Gtk.Widget,
        max_width: int = 400,
        compact: bool = False,
    ) -> Callable[[], None]:
        scrim = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
        scrim.set_hexpand(True)
        scrim.set_vexpand(True)
        scrim.set_halign(Gtk.Align.FILL)
        scrim.set_valign(Gtk.Align.FILL)
        scrim.add_css_class("inline-modal-scrim")

        card_frame = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
        card_frame.add_css_class("inline-modal-card")
        if compact:
            card_frame.add_css_class("inline-modal-card-compact")
        card_frame.set_overflow(Gtk.Overflow.HIDDEN)
        card_frame.set_valign(Gtk.Align.CENTER)
        card_frame.set_halign(Gtk.Align.FILL)
        card_frame.append(card)

        clamp = Adw.Clamp(
            maximum_size=max_width,
            tightening_threshold=min(max_width, 320),
            hexpand=True,
            vexpand=True,
            valign=Gtk.Align.CENTER,
            halign=Gtk.Align.FILL,
        )
        clamp.set_margin_start(14)
        clamp.set_margin_end(14)
        clamp.set_margin_top(16)
        clamp.set_margin_bottom(16)
        clamp.set_child(card_frame)
        scrim.append(clamp)

        closed = {"done": False}

        def _close() -> None:
            if not closed["done"]:
                closed["done"] = True
                self.close_modal(scrim)

        gesture = Gtk.GestureClick()
        gesture.set_button(0)

        def _on_pressed(_g: Gtk.GestureClick, _n: int, x: float, y: float) -> None:
            picked = scrim.pick(x, y, Gtk.PickFlags.DEFAULT)
            if picked in (scrim, clamp):
                _close()

        gesture.connect("pressed", _on_pressed)
        scrim.add_controller(gesture)

        self.add_overlay(scrim)
        self._layers.append(scrim)
        return _close

    def close_modal(self, layer: Gtk.Widget) -> None:
        if layer in self._layers:
            self._layers.remove(layer)
            self.remove_overlay(layer)

    def close_top(self) -> bool:
        if not self._layers:
            return False
        self.close_modal(self._layers[-1])
        return True

    def close_all(self) -> None:
        while self._layers:
            self.close_modal(self._layers[-1])


def present_inline_modal(
    anchor: Gtk.Widget | None,
    card: Gtk.Widget,
    *,
    max_width: int = 400,
    compact: bool = False,
) -> Callable[[], None]:
    """Present an inline modal card on the anchor's root window without creating a Gtk.Window."""
    root = anchor.get_root() if anchor is not None else None
    if root is not None and hasattr(root, "present_inline_modal"):
        return root.present_inline_modal(card, max_width=max_width, compact=compact)
    return lambda: None


class InlineModalDialog:
    """Reusable in-window modal dialog (Wi-Fi style) so menus never spawn external windows."""

    def __init__(
        self,
        anchor: Gtk.Widget,
        title: str,
        subtitle: str = "",
        icon_name: str = "",
        *,
        max_width: int = 360,
        compact: bool = True,
    ) -> None:
        self._anchor = anchor
        self._max_width = max_width
        self._compact = compact
        self._close_cb: Callable[[], None] = lambda: None

        self.card = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=10)
        self.card.set_margin_top(14)
        self.card.set_margin_bottom(14)
        self.card.set_margin_start(14)
        self.card.set_margin_end(14)

        hdr = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=10)
        if icon_name:
            ico = Gtk.Image.new_from_icon_name(icon_name)
            ico.set_pixel_size(22)
            ico.set_valign(Gtk.Align.CENTER)
            hdr.append(ico)
        title_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=2, hexpand=True)
        t_lbl = Gtk.Label(label=title, xalign=0)
        t_lbl.add_css_class("heading")
        title_box.append(t_lbl)
        if subtitle:
            s_lbl = Gtk.Label(label=subtitle, xalign=0, wrap=True)
            s_lbl.add_css_class("dim-label")
            s_lbl.add_css_class("caption")
            title_box.append(s_lbl)
        hdr.append(title_box)
        self.card.append(hdr)

        self._body_slot = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
        self.card.append(self._body_slot)

        self._footer = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8, halign=Gtk.Align.END)
        self._footer.set_margin_top(4)
        self.card.append(self._footer)

    def set_body(self, widget: Gtk.Widget) -> None:
        while True:
            ch = self._body_slot.get_first_child()
            if ch is None:
                break
            self._body_slot.remove(ch)
        self._body_slot.append(widget)

    def add_button(
        self,
        label: str,
        on_click: Callable[[], None] | None = None,
        *,
        style: str = "flat",
        close_on_click: bool = True,
    ) -> Gtk.Button:
        btn = Gtk.Button(label=label)
        for cls in style.split():
            if cls:
                btn.add_css_class(cls)

        def _handle(*_args) -> None:
            if on_click is not None:
                on_click()
            if close_on_click:
                self.close()

        btn.connect("clicked", _handle)
        self._footer.append(btn)
        return btn

    def present(self) -> Callable[[], None]:
        self._close_cb = present_inline_modal(
            self._anchor,
            self.card,
            max_width=self._max_width,
            compact=self._compact,
        )
        return self._close_cb

    def close(self) -> None:
        self._close_cb()


_INLINE_COLOR_QUICK_SWATCHES = (
    "#171F33",
    "#0B0D14",
    "#F8FAFC",
    "#4A7CFF",
    "#8B5CF6",
    "#EC4899",
    "#10B981",
    "#F59E0B",
)


def _normalize_hex_color(value: str, fallback: str = "#4A7CFF") -> str:
    clean = str(value or "").strip().lstrip("#")
    if len(clean) == 6:
        try:
            int(clean, 16)
            return f"#{clean.upper()}"
        except ValueError:
            pass
    return fallback


class InlineColorPickerButton(Gtk.Button):
    """Clickable color swatch that opens an InlineModalDialog color picker (zero external windows)."""

    def __init__(
        self,
        initial_hex: str = "#4A7CFF",
        *,
        title: str = "Seleccionar color",
        subtitle: str = "Elige cualquier tono o escribe un código hex",
        on_change: Callable[[str], None] | None = None,
    ) -> None:
        super().__init__(valign=Gtk.Align.CENTER)
        self._hex = _normalize_hex_color(initial_hex)
        self._title = title
        self._subtitle = subtitle
        self._on_change = on_change

        self.add_css_class("flat")
        self.set_tooltip_text(f"Color: {self._hex}")

        self._swatch = Gtk.Box()
        self._swatch.set_size_request(36, 24)
        self._swatch.add_css_class("inline-color-swatch-btn")
        self._provider = Gtk.CssProvider()
        self._swatch.get_style_context().add_provider(
            self._provider, Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION + 1
        )
        self.set_child(self._swatch)
        self._refresh_swatch()
        self.connect("clicked", lambda *_: self._open_picker())

    def get_hex_color(self) -> str:
        return self._hex

    def set_hex_color_silent(self, hex_color: str) -> None:
        self._hex = _normalize_hex_color(hex_color, self._hex)
        self._refresh_swatch()

    def _refresh_swatch(self) -> None:
        self._provider.load_from_string(
            f".inline-color-swatch-btn {{ background-color: {self._hex}; border-radius: 8px; "
            f"border: 1px solid rgba(255, 255, 255, 0.28); }}"
        )
        self.set_tooltip_text(f"Color: {self._hex}")

    def _open_picker(self) -> None:
        r0 = int(self._hex[1:3], 16) / 255.0
        g0 = int(self._hex[3:5], 16) / 255.0
        b0 = int(self._hex[5:7], 16) / 255.0
        h0, s0, v0 = colorsys.rgb_to_hsv(r0, g0, b0)
        state = {"h": h0, "s": s0, "v": v0, "syncing": False}

        body = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=10)

        # 1. Interactive 2D Saturation x Value pad
        sv_area = Gtk.DrawingArea()
        sv_area.set_content_width(292)
        sv_area.set_content_height(144)
        sv_area.set_hexpand(True)
        sv_area.set_overflow(Gtk.Overflow.HIDDEN)

        # 2. Interactive Hue bar
        hue_area = Gtk.DrawingArea()
        hue_area.set_content_width(292)
        hue_area.set_content_height(22)
        hue_area.set_hexpand(True)
        hue_area.set_overflow(Gtk.Overflow.HIDDEN)

        # 3. Preview swatch + Hex entry
        preview_row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=10)
        preview_box = Gtk.Box()
        preview_box.set_size_request(44, 32)
        preview_box.add_css_class("inline-color-preview")
        preview_prov = Gtk.CssProvider()
        preview_box.get_style_context().add_provider(
            preview_prov, Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION + 1
        )
        hex_entry = Gtk.Entry(text=self._hex, hexpand=True)
        hex_entry.set_placeholder_text("#RRGGBB")
        preview_row.append(preview_box)
        preview_row.append(hex_entry)

        def _current_hex() -> str:
            rr, gg, bb = colorsys.hsv_to_rgb(state["h"], state["s"], state["v"])
            return f"#{int(round(rr * 255)):02X}{int(round(gg * 255)):02X}{int(round(bb * 255)):02X}"

        def _sync_ui(update_entry: bool = True) -> None:
            hx = _current_hex()
            preview_prov.load_from_string(
                f".inline-color-preview {{ background-color: {hx}; border-radius: 10px; "
                f"border: 1px solid rgba(255, 255, 255, 0.28); }}"
            )
            if update_entry:
                state["syncing"] = True
                try:
                    hex_entry.set_text(hx)
                finally:
                    state["syncing"] = False
            sv_area.queue_draw()
            hue_area.queue_draw()

        def _draw_sv(_area, cr, w: int, h: int) -> None:
            if w <= 0 or h <= 0:
                return
            import cairo
            # Base hue fill
            hr, hg, hb = colorsys.hsv_to_rgb(state["h"], 1.0, 1.0)
            cr.set_source_rgb(hr, hg, hb)
            cr.rectangle(0, 0, w, h)
            cr.fill()
            # White horizontal saturation gradient (left=white -> right=transparent)
            pat_s = cairo.LinearGradient(0, 0, w, 0)
            pat_s.add_color_stop_rgba(0.0, 1.0, 1.0, 1.0, 1.0)
            pat_s.add_color_stop_rgba(1.0, 1.0, 1.0, 1.0, 0.0)
            cr.set_source(pat_s)
            cr.rectangle(0, 0, w, h)
            cr.fill()
            # Black vertical value gradient (top=transparent -> bottom=black)
            pat_v = cairo.LinearGradient(0, 0, 0, h)
            pat_v.add_color_stop_rgba(0.0, 0.0, 0.0, 0.0, 0.0)
            pat_v.add_color_stop_rgba(1.0, 0.0, 0.0, 0.0, 1.0)
            cr.set_source(pat_v)
            cr.rectangle(0, 0, w, h)
            cr.fill()
            # Crosshair ring
            cx = state["s"] * w
            cy = (1.0 - state["v"]) * h
            cr.arc(cx, cy, 7.0, 0, math.tau)
            cr.set_source_rgba(0.0, 0.0, 0.0, 0.65)
            cr.set_line_width(3.0)
            cr.stroke()
            cr.arc(cx, cy, 7.0, 0, math.tau)
            cr.set_source_rgba(1.0, 1.0, 1.0, 0.98)
            cr.set_line_width(1.8)
            cr.stroke()

        def _draw_hue(_area, cr, w: int, h: int) -> None:
            if w <= 0 or h <= 0:
                return
            import cairo
            pat = cairo.LinearGradient(0, 0, w, 0)
            for idx, (rr, gg, bb) in enumerate((
                (1, 0, 0), (1, 1, 0), (0, 1, 0), (0, 1, 1), (0, 0, 1), (1, 0, 1), (1, 0, 0)
            )):
                pat.add_color_stop_rgb(idx / 6.0, rr, gg, bb)
            cr.set_source(pat)
            cr.rectangle(0, 0, w, h)
            cr.fill()
            hx_pos = state["h"] * w
            cr.set_source_rgba(0.0, 0.0, 0.0, 0.65)
            cr.rectangle(hx_pos - 3, 0, 6, h)
            cr.fill()
            cr.set_source_rgba(1.0, 1.0, 1.0, 0.98)
            cr.rectangle(hx_pos - 1.5, 1, 3, h - 2)
            cr.fill()

        sv_area.set_draw_func(_draw_sv)
        hue_area.set_draw_func(_draw_hue)

        def _update_sv(x: float, y: float) -> None:
            w = max(1.0, float(sv_area.get_width()))
            h = max(1.0, float(sv_area.get_height()))
            state["s"] = max(0.0, min(1.0, x / w))
            state["v"] = max(0.0, min(1.0, 1.0 - (y / h)))
            _sync_ui(True)

        sv_drag_origin = [0.0, 0.0]
        sv_drag = Gtk.GestureDrag()
        sv_drag.connect("drag-begin", lambda _g, x, y: (sv_drag_origin.__setitem__(0, x), sv_drag_origin.__setitem__(1, y), _update_sv(x, y)))
        sv_drag.connect("drag-update", lambda _g, dx, dy: _update_sv(sv_drag_origin[0] + dx, sv_drag_origin[1] + dy))
        sv_area.add_controller(sv_drag)

        def _update_hue(x: float) -> None:
            w = max(1.0, float(hue_area.get_width()))
            state["h"] = max(0.0, min(0.9999, x / w))
            _sync_ui(True)

        hue_drag_origin = [0.0]
        hue_drag = Gtk.GestureDrag()
        hue_drag.connect("drag-begin", lambda _g, x, _y: (hue_drag_origin.__setitem__(0, x), _update_hue(x)))
        hue_drag.connect("drag-update", lambda _g, dx, _dy: _update_hue(hue_drag_origin[0] + dx))
        hue_area.add_controller(hue_drag)

        def _on_entry_changed(*_args) -> None:
            if state["syncing"]:
                return
            raw = hex_entry.get_text().strip().lstrip("#")
            if len(raw) == 6:
                try:
                    rr = int(raw[0:2], 16) / 255.0
                    gg = int(raw[2:4], 16) / 255.0
                    bb = int(raw[4:6], 16) / 255.0
                    state["h"], state["s"], state["v"] = colorsys.rgb_to_hsv(rr, gg, bb)
                    _sync_ui(False)
                except ValueError:
                    pass

        hex_entry.connect("changed", _on_entry_changed)

        # 4. Quick color dots
        quick_row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=6, halign=Gtk.Align.CENTER)
        for qhex in _INLINE_COLOR_QUICK_SWATCHES:
            qbtn = Gtk.Button(tooltip_text=qhex)
            qbtn.add_css_class("flat")
            qbtn.set_size_request(28, 28)
            qdot = Gtk.Box()
            qdot.set_size_request(20, 20)
            qdot.set_halign(Gtk.Align.CENTER)
            qdot.set_valign(Gtk.Align.CENTER)
            qdot.add_css_class("inline-quick-dot")
            qp = Gtk.CssProvider()
            qp.load_from_string(
                f".inline-quick-dot {{ background-color: {qhex}; border-radius: 999px; "
                f"border: 1px solid rgba(255, 255, 255, 0.30); }}"
            )
            qdot.get_style_context().add_provider(qp, Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION + 1)
            qbtn.set_child(qdot)

            def _pick_quick(_b, hx=qhex) -> None:
                rr = int(hx[1:3], 16) / 255.0
                gg = int(hx[3:5], 16) / 255.0
                bb = int(hx[5:7], 16) / 255.0
                state["h"], state["s"], state["v"] = colorsys.rgb_to_hsv(rr, gg, bb)
                _sync_ui(True)

            qbtn.connect("clicked", _pick_quick)
            quick_row.append(qbtn)

        sv_frame = Gtk.Frame()
        sv_frame.set_child(sv_area)
        hue_frame = Gtk.Frame()
        hue_frame.set_child(hue_area)

        body.append(sv_frame)
        body.append(hue_frame)
        body.append(preview_row)
        body.append(quick_row)

        dlg = InlineModalDialog(
            self,
            self._title,
            self._subtitle,
            icon_name="preferences-color-symbolic",
            max_width=360,
            compact=True,
        )
        dlg.set_body(body)
        dlg.add_button("Cancelar", style="flat")

        def _apply() -> None:
            chosen = _current_hex()
            self._hex = chosen
            self._refresh_swatch()
            if self._on_change is not None:
                self._on_change(chosen)

        dlg.add_button("Aplicar", _apply, style="suggested-action pill")
        _sync_ui(True)
        dlg.present()
