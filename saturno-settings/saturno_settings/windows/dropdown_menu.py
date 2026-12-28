"""Reusable resident GTK4 + Gtk4LayerShell DropdownMenu base class.

Provides a unified foundation for drop-down shell panels (Notifications/Control Center,
Carrier, and future menus) with:
- Centralized edge/position map (top, bottom, left, right) supporting `corner` and `center` alignment.
- Native Hyprland `animation slide <edge>` sync matching the host bar edge.
- Resident off-screen parking (`opacity=0`, input passthrough) so GPU buffers stay warm for 0ms opens.
- Multi-monitor transparent backdrop windows so clicks outside close the menu while clicks inside do not.
"""

from __future__ import annotations

import ctypes
import json
import os
import socket
import subprocess
import time
import weakref
from pathlib import Path
from typing import Any

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")
from gi.repository import Adw, Gdk, Gio, GLib, Gtk

from ..core.runner import hyprctl_keyword, run_bg_async
from ..core.theme_manager import ThemeManager
from ..modules.saturno import read_positions

OFFSCREEN_PAD = 240
_PASSTHROUGH_CACHE: dict[str, object] = {}


def _hypr_ipc_cmd(cmd: str) -> str:
    sig = os.environ.get("HYPRLAND_INSTANCE_SIGNATURE")
    if not sig:
        return ""
    runtime = os.environ.get("XDG_RUNTIME_DIR", f"/tmp/runtime-{os.getuid()}")
    sock_path = Path(runtime) / "hypr" / sig / ".socket.sock"
    if not sock_path.exists():
        return ""
    try:
        s = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        s.settimeout(0.15)
        try:
            s.connect(str(sock_path))
            s.sendall(cmd.encode("utf-8"))
            return s.recv(128).decode("utf-8", errors="ignore").strip()
        finally:
            s.close()
    except Exception:
        return ""


def damage_liquidglass_bg() -> None:
    """Refresh Liquid Glass 2.0 background capture so live app windows appear behind the panel."""
    _hypr_ipc_cmd("liquidglass damage")


def refocus_pointer_under_cursor() -> None:
    """Nudge cursor 1px and restore exact (x, y) 16ms later via Hyprland IPC socket.

    Forces Hyprland to re-emit wl_pointer.enter to bar buttons after a dropdown slides/unmaps
    while the physical mouse stays completely stationary.
    """
    pos_raw = _hypr_ipc_cmd("cursorpos")
    parts = [p.strip() for p in pos_raw.split(",")]
    if len(parts) != 2:
        return
    try:
        x, y = int(float(parts[0])), int(float(parts[1]))
    except ValueError:
        return
    nx = x + 1 if x < 1919 else x - 1
    _hypr_ipc_cmd(f"dispatch movecursor {nx} {y}")
    GLib.timeout_add(16, lambda ox=x, oy=y: (_hypr_ipc_cmd(f"dispatch movecursor {ox} {oy}"), False)[1])


def load_layer_shell():
    """Return gi.repository.Gtk4LayerShell if available on Wayland, else None."""
    try:
        gi.require_version("Gtk4LayerShell", "1.0")
        from gi.repository import Gtk4LayerShell as L

        if L.is_supported():
            return L
    except Exception:
        pass
    return None


def _process_symbols():
    try:
        return ctypes.CDLL(None)
    except OSError:
        return None


def set_surface_input_passthrough(win: Gtk.Widget, passthrough: bool) -> None:
    """Toggle empty GdkSurface input region safely via libgtk-4 + libcairo + wl_surface_commit."""
    surface = win.get_surface()
    if surface is None:
        return
    try:
        if _PASSTHROUGH_CACHE.get("unavailable"):
            return
        if not _PASSTHROUGH_CACHE:
            proc = _process_symbols()
            required = ("cairo_region_create", "gdk_surface_set_input_region", "g_type_name_from_instance")
            if proc is None or not all(hasattr(proc, s) for s in required):
                _PASSTHROUGH_CACHE["unavailable"] = True
                return
            libcairo = libgtk4 = libgobj = proc
            libcairo.cairo_region_create.restype = ctypes.c_void_p
            libgtk4.gdk_surface_set_input_region.argtypes = [ctypes.c_void_p, ctypes.c_void_p]
            libgtk4.gdk_surface_set_input_region.restype = None
            libgobj.g_type_name_from_instance.argtypes = [ctypes.c_void_p]
            libgobj.g_type_name_from_instance.restype = ctypes.c_char_p
            libwl = None
            if hasattr(libgtk4, "gdk_wayland_surface_get_wl_surface"):
                if hasattr(proc, "wl_proxy_marshal_flags") and hasattr(proc, "wl_proxy_get_version"):
                    libwl = proc
                    libgtk4.gdk_wayland_surface_get_wl_surface.argtypes = [ctypes.c_void_p]
                    libgtk4.gdk_wayland_surface_get_wl_surface.restype = ctypes.c_void_p
                    libwl.wl_proxy_get_version.argtypes = [ctypes.c_void_p]
                    libwl.wl_proxy_get_version.restype = ctypes.c_uint32
                    libwl.wl_proxy_marshal_flags.argtypes = [
                        ctypes.c_void_p,
                        ctypes.c_uint32,
                        ctypes.c_void_p,
                        ctypes.c_uint32,
                        ctypes.c_uint32,
                    ]
                    libwl.wl_proxy_marshal_flags.restype = ctypes.c_void_p
            empty_reg = libcairo.cairo_region_create()
            _PASSTHROUGH_CACHE.update({
                "gtk4": libgtk4,
                "gobj": libgobj,
                "wl": libwl,
                "empty_reg": empty_reg,
            })

        ptr = ctypes.c_void_p.from_address(id(surface) + object.__basicsize__).value
        if not ptr:
            return
        gobj = _PASSTHROUGH_CACHE["gobj"]
        tname = gobj.g_type_name_from_instance(ptr)
        if not tname or b"Surface" not in tname:
            return
        region_ptr = _PASSTHROUGH_CACHE["empty_reg"] if passthrough else 0
        gtk4 = _PASSTHROUGH_CACHE["gtk4"]
        gtk4.gdk_surface_set_input_region(ptr, region_ptr)
        libwl = _PASSTHROUGH_CACHE.get("wl")
        if libwl is not None and b"Wayland" in tname:
            wl_surf = gtk4.gdk_wayland_surface_get_wl_surface(ptr)
            if wl_surf:
                ver = libwl.wl_proxy_get_version(wl_surf)
                libwl.wl_proxy_marshal_flags(wl_surf, 6, None, ver, 0)
    except Exception:
        pass


class _CairoIntRect(ctypes.Structure):
    _fields_ = [
        ("x", ctypes.c_int),
        ("y", ctypes.c_int),
        ("width", ctypes.c_int),
        ("height", ctypes.c_int),
    ]


def set_surface_input_rects(
    win: Gtk.Widget,
    rects: list[tuple[int, int, int, int]] | None,
) -> None:
    """Set Wayland input region to an exact list of `(x, y, w, h)` rects.

    - `None` restores full-surface input.
    - `[]` makes the entire surface click-through.
    - Non-empty list lets clicks pass through everywhere EXCEPT inside the rects.
    """
    if rects is None:
        set_surface_input_passthrough(win, False)
        return
    if not rects:
        set_surface_input_passthrough(win, True)
        return
    surface = win.get_surface()
    if surface is None:
        return
    try:
        set_surface_input_passthrough(win, True)
        if _PASSTHROUGH_CACHE.get("unavailable"):
            return
        proc = _process_symbols()
        needed = (
            "cairo_region_create",
            "cairo_region_union_rectangle",
            "cairo_region_destroy",
            "gdk_surface_set_input_region",
            "g_type_name_from_instance",
        )
        if proc is None or not all(hasattr(proc, s) for s in needed):
            return
        proc.cairo_region_create.restype = ctypes.c_void_p
        proc.cairo_region_union_rectangle.argtypes = [ctypes.c_void_p, ctypes.POINTER(_CairoIntRect)]
        proc.cairo_region_union_rectangle.restype = ctypes.c_int
        proc.cairo_region_destroy.argtypes = [ctypes.c_void_p]
        proc.cairo_region_destroy.restype = None

        ptr = ctypes.c_void_p.from_address(id(surface) + object.__basicsize__).value
        if not ptr:
            return
        gobj = _PASSTHROUGH_CACHE["gobj"]
        tname = gobj.g_type_name_from_instance(ptr)
        if not tname or b"Surface" not in tname:
            return

        reg = proc.cairo_region_create()
        if not reg:
            return
        try:
            for rx, ry, rw, rh in rects:
                if rw <= 0 or rh <= 0:
                    continue
                cr = _CairoIntRect(int(rx), int(ry), int(rw), int(rh))
                proc.cairo_region_union_rectangle(reg, ctypes.byref(cr))
            gtk4 = _PASSTHROUGH_CACHE["gtk4"]
            gtk4.gdk_surface_set_input_region(ptr, reg)
            libwl = _PASSTHROUGH_CACHE.get("wl")
            if libwl is not None and b"Wayland" in tname:
                wl_surf = gtk4.gdk_wayland_surface_get_wl_surface(ptr)
                if wl_surf:
                    ver = libwl.wl_proxy_get_version(wl_surf)
                    libwl.wl_proxy_marshal_flags(wl_surf, 6, None, ver, 0)
        finally:
            proc.cairo_region_destroy(reg)
    except Exception:
        pass


# Centralized position table shared by all dropdown menus.
# Keys are host bar edges ("top", "bottom", "left", "right").
DROPDOWN_POSITION_MAP: dict[str, dict[str, dict[str, Any]]] = {
    "corner": {
        "top": {
            "anchors": {"top": True, "bottom": False, "left": False, "right": True},
            "slide_edge": "top",
            "open_margins": {"top": 8, "bottom": 0, "left": 0, "right": 8},
        },
        "bottom": {
            "anchors": {"top": False, "bottom": True, "left": False, "right": True},
            "slide_edge": "bottom",
            "open_margins": {"top": 0, "bottom": 8, "left": 0, "right": 8},
        },
        "left": {
            "anchors": {"top": True, "bottom": False, "left": True, "right": False},
            "slide_edge": "left",
            "open_margins": {"top": 8, "bottom": 0, "left": 8, "right": 0},
        },
        "right": {
            "anchors": {"top": True, "bottom": False, "left": False, "right": True},
            "slide_edge": "right",
            "open_margins": {"top": 8, "bottom": 0, "left": 0, "right": 8},
        },
    },
    "center": {
        "top": {
            "anchors": {"top": True, "bottom": False, "left": False, "right": False},
            "slide_edge": "top",
            "open_margins": {"top": 8, "bottom": 0, "left": 0, "right": 0},
        },
        "bottom": {
            "anchors": {"top": False, "bottom": True, "left": False, "right": False},
            "slide_edge": "bottom",
            "open_margins": {"top": 0, "bottom": 8, "left": 0, "right": 0},
        },
        "left": {
            "anchors": {"top": False, "bottom": False, "left": True, "right": False},
            "slide_edge": "left",
            "open_margins": {"top": 0, "bottom": 0, "left": 8, "right": 0},
        },
        "right": {
            "anchors": {"top": False, "bottom": False, "left": False, "right": True},
            "slide_edge": "right",
            "open_margins": {"top": 0, "bottom": 0, "left": 0, "right": 8},
        },
    },
    "start_corner": {
        "top": {
            "anchors": {"top": True, "bottom": False, "left": True, "right": False},
            "slide_edge": "top",
            "open_margins": {"top": 8, "bottom": 0, "left": 8, "right": 0},
        },
        "bottom": {
            "anchors": {"top": False, "bottom": True, "left": True, "right": False},
            "slide_edge": "bottom",
            "open_margins": {"top": 0, "bottom": 8, "left": 8, "right": 0},
        },
        "left": {
            "anchors": {"top": True, "bottom": False, "left": True, "right": False},
            "slide_edge": "left",
            "open_margins": {"top": 8, "bottom": 0, "left": 8, "right": 0},
        },
        "right": {
            "anchors": {"top": True, "bottom": False, "left": False, "right": True},
            "slide_edge": "right",
            "open_margins": {"top": 8, "bottom": 0, "left": 0, "right": 8},
        },
    },
    "fullscreen": {
        "top": {
            "anchors": {"top": True, "bottom": False, "left": False, "right": False},
            "slide_edge": "top",
            "open_margins": {"top": 0, "bottom": 0, "left": 0, "right": 0},
        },
        "bottom": {
            "anchors": {"top": False, "bottom": True, "left": False, "right": False},
            "slide_edge": "bottom",
            "open_margins": {"top": 0, "bottom": 0, "left": 0, "right": 0},
        },
        "left": {
            "anchors": {"top": False, "bottom": False, "left": True, "right": False},
            "slide_edge": "left",
            "open_margins": {"top": 0, "bottom": 0, "left": 0, "right": 0},
        },
        "right": {
            "anchors": {"top": False, "bottom": False, "left": False, "right": True},
            "slide_edge": "right",
            "open_margins": {"top": 0, "bottom": 0, "left": 0, "right": 0},
        },
    },
}


class DropdownMenu(Adw.ApplicationWindow):
    """Unified resident layer-shell dropdown panel with backdrop & orientation map."""

    _instances: weakref.WeakSet[DropdownMenu] = weakref.WeakSet()

    @classmethod
    def close_all(cls, exclude: tuple[object, ...] = ()) -> int:
        """Close every open DropdownMenu instance except those listed in `exclude`."""
        closed = 0
        for inst in list(cls._instances):
            if inst in exclude:
                continue
            try:
                if inst.is_dropdown_open:
                    inst.close_dropdown()
                    closed += 1
            except Exception:
                pass
        return closed

    def __init__(
        self,
        app: Adw.Application,
        theme_manager: ThemeManager,
        namespace: str,
        backdrop_namespace: str,
        align_mode: str = "corner",
        resident: bool = True,
        layer_shell=None,
        unmap_when_closed: bool = True,
    ) -> None:
        super().__init__(application=app, title=namespace)
        type(self)._instances.add(self)
        self.theme_manager = theme_manager
        self.resident = resident
        self._namespace = namespace
        self._backdrop_namespace = backdrop_namespace
        self._align_mode = align_mode if align_mode in DROPDOWN_POSITION_MAP else "corner"
        self._unmap_when_closed = unmap_when_closed

        self._layer_shell = layer_shell if layer_shell is not None else load_layer_shell()
        self._backdrop_wins: list[Gtk.Window] = []
        self._current_pos: str = "top"
        self._last_anim_pos: str | None = None
        self._last_applied_mon: Gdk.Monitor | None = None
        self._last_applied_orient: tuple[str, str, int, int] | None = None
        self._needs_orient_sync: bool = False
        self._is_open: bool = False
        self._is_parked: bool = False
        self._last_open_ts: float = 0.0
        self._last_close_ts: float = 0.0
        self._last_toggle_ts: float = 0.0
        self._cached_focused_mon: tuple[float, Gdk.Monitor | None] = (0.0, None)
        self._close_timer_id: int | None = None
        self._refocus_timer_id: int | None = None
        self._dropdown_content_widget: Gtk.Widget | None = None

        self.set_decorated(False)
        self.set_resizable(False)
        self.add_css_class("saturno-window")
        self.theme_manager.attach_window(self)

        # Escape closes active dropdown (subclasses can override _on_escape)
        sc = Gtk.ShortcutController()
        sc.add_shortcut(
            Gtk.Shortcut.new(
                Gtk.KeyvalTrigger.new(Gdk.KEY_Escape, Gdk.ModifierType(0)),
                Gtk.CallbackAction.new(lambda *_: (self._on_escape(), True)[1]),
            )
        )
        self.add_controller(sc)

        self._init_dropdown_layer_shell()
        if self._layer_shell is not None:
            self._init_backdrops()

        self.connect("realize", lambda *_a: self._is_parked and set_surface_input_passthrough(self, True))

    @property
    def is_dropdown_open(self) -> bool:
        return bool(self._is_open and not self._is_parked)

    def _on_escape(self) -> None:
        self.close_dropdown()

    def _init_dropdown_layer_shell(self) -> None:
        L = self._layer_shell
        if L is None:
            return
        focused = self._get_focused_gdk_monitor()
        L.init_for_window(self)
        L.set_namespace(self, self._namespace)
        L.set_layer(self, L.Layer.OVERLAY)
        L.set_keyboard_mode(self, L.KeyboardMode.ON_DEMAND)
        L.set_exclusive_zone(self, 0)
        if focused is not None:
            L.set_monitor(self, focused)

    # ── Transparent multi-monitor backdrop (outside click closes, inside does not) ──

    def _on_backdrop_activated(self) -> None:
        if self._is_open and (time.monotonic() - self._last_open_ts) >= 0.10:
            self.close_dropdown()

    def _on_backdrop_legacy_event(self, _ctrl: Gtk.EventControllerLegacy, event: Gdk.Event) -> bool:
        if event is None:
            return False
        et = event.get_event_type()
        if et in (Gdk.EventType.BUTTON_PRESS, Gdk.EventType.TOUCH_BEGIN):
            self._on_backdrop_activated()
            return True
        return False

    def _create_backdrop_window(self, app: Adw.Application, monitor: Gdk.Monitor) -> Gtk.Window:
        L = self._layer_shell
        backdrop = Gtk.Window(application=app, title=self._backdrop_namespace)
        backdrop.set_decorated(False)
        backdrop.set_resizable(True)
        backdrop.set_default_size(1, 1)
        backdrop.add_css_class("cc-backdrop-window")

        L.init_for_window(backdrop)
        L.set_namespace(backdrop, self._backdrop_namespace)
        L.set_layer(backdrop, L.Layer.TOP)
        L.set_keyboard_mode(backdrop, L.KeyboardMode.NONE)
        L.set_exclusive_zone(backdrop, 0)
        L.set_monitor(backdrop, monitor)
        for edge in (L.Edge.TOP, L.Edge.BOTTOM, L.Edge.LEFT, L.Edge.RIGHT):
            L.set_anchor(backdrop, edge, True)
            L.set_margin(backdrop, edge, 0)

        legacy = Gtk.EventControllerLegacy()
        legacy.set_propagation_phase(Gtk.PropagationPhase.CAPTURE)
        legacy.connect("event", self._on_backdrop_legacy_event)
        backdrop.add_controller(legacy)

        catcher = Gtk.Box()
        catcher.set_hexpand(True)
        catcher.set_vexpand(True)
        gesture = Gtk.GestureClick()
        gesture.set_button(0)
        gesture.set_propagation_phase(Gtk.PropagationPhase.CAPTURE)
        gesture.connect("pressed", lambda *_args: self._on_backdrop_activated())
        catcher.add_controller(gesture)
        backdrop.set_child(catcher)

        backdrop.connect("realize", lambda bw: set_surface_input_passthrough(bw, not self._is_open))
        backdrop.connect("map", lambda bw: set_surface_input_passthrough(bw, not self._is_open))

        def _on_bd_close(bw: Gtk.Window) -> bool:
            if self.resident:
                set_surface_input_passthrough(bw, True)
                bw.set_visible(False)
                return True
            return False

        backdrop.connect("close-request", _on_bd_close)
        backdrop.set_visible(False)
        return backdrop

    def _init_backdrops(self) -> None:
        self._sync_backdrops()
        display = Gdk.Display.get_default()
        if display is not None:
            monitors = display.get_monitors()
            if monitors is not None:
                monitors.connect("items-changed", lambda *_a: GLib.idle_add(lambda: (self._sync_backdrops(), False)[1]))

    def _sync_backdrops(self) -> None:
        L = self._layer_shell
        if L is None:
            return
        app = self.get_application()
        display = Gdk.Display.get_default()
        if app is None or display is None:
            return
        monitors_model = display.get_monitors()
        if monitors_model is None:
            return
        monitors = [monitors_model.get_item(i) for i in range(monitors_model.get_n_items())]
        monitors = [m for m in monitors if m is not None]
        if not monitors:
            return

        while len(self._backdrop_wins) < len(monitors):
            idx = len(self._backdrop_wins)
            self._backdrop_wins.append(self._create_backdrop_window(app, monitors[idx]))
        while len(self._backdrop_wins) > len(monitors):
            stale = self._backdrop_wins.pop()
            try:
                stale.destroy()
            except Exception:
                pass
        for idx, mon in enumerate(monitors):
            bwin = self._backdrop_wins[idx]
            L.set_monitor(bwin, mon)
            if self._is_open:
                L.set_layer(bwin, L.Layer.TOP)

    def _set_backdrops_active(self, active: bool) -> None:
        L = self._layer_shell
        if L is None:
            return
        for bwin in self._backdrop_wins:
            if active:
                was_visible = bwin.get_visible()
                if not was_visible:
                    bwin.set_visible(True)
                    GLib.idle_add(lambda bw=bwin: (self._is_open and set_surface_input_passthrough(bw, False), False)[1])
                else:
                    set_surface_input_passthrough(bwin, False)
            else:
                if bwin.get_visible():
                    set_surface_input_passthrough(bwin, True)
                    bwin.set_visible(False)

    def _destroy_backdrops(self) -> None:
        for bwin in self._backdrop_wins:
            try:
                bwin.destroy()
            except Exception:
                pass
        self._backdrop_wins.clear()

    # ── Monitor helpers ──

    def _get_focused_gdk_monitor(self) -> Gdk.Monitor | None:
        display = Gdk.Display.get_default()
        if display is None:
            return None
        monitors = display.get_monitors()
        if monitors is None or monitors.get_n_items() == 0:
            return None
        if monitors.get_n_items() == 1:
            return monitors.get_item(0)
        now = time.monotonic()
        cached_ts, cached_mon = self._cached_focused_mon
        if cached_mon is not None and (now - cached_ts) < 0.6:
            return cached_mon
        result = monitors.get_item(0)
        try:
            out = subprocess.check_output(["hyprctl", "monitors", "-j"], timeout=0.4, text=True)
            for m in json.loads(out):
                if m.get("focused"):
                    target_name = m.get("name")
                    for i in range(monitors.get_n_items()):
                        gm = monitors.get_item(i)
                        if gm is not None and gm.get_connector() == target_name:
                            result = gm
                            break
                    break
        except Exception:
            pass
        self._cached_focused_mon = (now, result)
        return result

    def _find_gdk_monitor_by_name(self, name: str | None) -> Gdk.Monitor | None:
        if not name:
            return None
        display = Gdk.Display.get_default()
        if display is None:
            return None
        monitors = display.get_monitors()
        if monitors is None:
            return None
        for i in range(monitors.get_n_items()):
            gm = monitors.get_item(i)
            if gm is not None and gm.get_connector() == name:
                return gm
        return None

    # ── Position map & resident offscreen parking ──

    def get_host_bar_pos(self) -> str:
        """Return edge ('top'|'bottom'|'left'|'right') of the host bar."""
        pos = read_positions().get("bar", {}).get("pos", "top")
        return pos if pos in ("top", "bottom", "left", "right") else "top"

    def get_dropdown_size(self, pos: str, mon: Gdk.Monitor | None = None) -> tuple[int, int]:
        """Override in subclasses to compute (width, height) for a given edge and monitor."""
        return (436, 600)

    def _edge_obj(self, edge_name: str):
        L = self._layer_shell
        return {
            "top": L.Edge.TOP,
            "bottom": L.Edge.BOTTOM,
            "left": L.Edge.LEFT,
            "right": L.Edge.RIGHT,
        }[edge_name]

    def _get_slide_edge_and_margin(self) -> tuple[object, int]:
        L = self._layer_shell
        spec = DROPDOWN_POSITION_MAP[self._align_mode][self._current_pos]
        slide_name = spec["slide_edge"]
        w, h = (
            (self._last_applied_orient[2], self._last_applied_orient[3])
            if self._last_applied_orient
            else self.get_dropdown_size(self._current_pos)
        )
        alloc_w = max(w, self.get_width() or 0)
        alloc_h = max(h, self.get_height() or 0)
        extent = alloc_w if slide_name in ("left", "right") else alloc_h
        return (self._edge_obj(slide_name), -(extent + OFFSCREEN_PAD + 160))

    def _apply_margins(self, parked: bool) -> None:
        L = self._layer_shell
        if L is None:
            return
        spec = DROPDOWN_POSITION_MAP[self._align_mode][self._current_pos]
        margins = {
            self._edge_obj(k): v
            for k, v in spec["open_margins"].items()
        }
        if parked:
            slide_edge, slide_margin = self._get_slide_edge_and_margin()
            margins[slide_edge] = slide_margin
        for edge, val in margins.items():
            L.set_margin(self, edge, val)

    def _hide_parked_surface(self) -> bool:
        self._close_timer_id = None
        if self._is_parked and not self._is_open:
            self.set_opacity(0.0)
            if self._dropdown_content_widget is not None:
                self._dropdown_content_widget.set_opacity(0.0)
            if self._unmap_when_closed or self._align_mode == "fullscreen":
                if self.get_visible():
                    self.set_visible(False)
            else:
                self.queue_draw()
        return False

    def _sync_hypr_slide_rule(self, pos: str, force: bool = False) -> None:
        if pos not in ("top", "bottom", "left", "right"):
            return
        if not force and pos == self._last_anim_pos:
            return
        self._last_anim_pos = pos
        # Synchronous Unix socket IPC (~0.2ms) so Hyprland has the exact slide edge
        # BEFORE set_visible(True) maps the layer surface.
        if not _hypr_ipc_cmd(f"keyword layerrule animation slide {pos}, {self._namespace}.*"):
            ns = self._namespace
            run_bg_async(lambda p=pos, n=ns: hyprctl_keyword("layerrule", f"animation slide {p}, {n}.*"))

    def _apply_parked_geometry(self, parked: bool, hide_immediately: bool = False) -> None:
        L = self._layer_shell
        if L is None:
            return
        use_unmap = self._unmap_when_closed or self._align_mode == "fullscreen"
        if parked:
            if self._close_timer_id is not None:
                try:
                    GLib.source_remove(self._close_timer_id)
                except Exception:
                    pass
                self._close_timer_id = None
            self._is_parked = True
            L.set_keyboard_mode(self, L.KeyboardMode.NONE)
            L.set_exclusive_zone(self, 0)
            set_surface_input_passthrough(self, True)
            if use_unmap:
                # Keep open margins & opacity=1.0 so Hyprland plays its native
                # smooth `animation slide <edge>` on unmap without mid-flight jumps.
                self.set_opacity(1.0)
                if self._dropdown_content_widget is not None:
                    self._dropdown_content_widget.set_opacity(1.0)
                if self.get_visible():
                    self.set_visible(False)
            else:
                self._apply_margins(True)
                if hide_immediately:
                    self.set_opacity(0.0)
                    if self._dropdown_content_widget is not None:
                        self._dropdown_content_widget.set_opacity(0.0)
                    self.queue_draw()
                else:
                    self._close_timer_id = GLib.timeout_add(50, self._hide_parked_surface)
        else:
            if self._close_timer_id is not None:
                try:
                    GLib.source_remove(self._close_timer_id)
                except Exception:
                    pass
                self._close_timer_id = None
            self._is_parked = False
            L.set_layer(self, L.Layer.OVERLAY)
            L.set_exclusive_zone(self, -1 if self._align_mode == "fullscreen" else 0)
            L.set_keyboard_mode(self, L.KeyboardMode.ON_DEMAND)
            self.set_opacity(1.0)
            if self._dropdown_content_widget is not None:
                self._dropdown_content_widget.set_opacity(1.0)
            self._apply_margins(False)
            set_surface_input_passthrough(self, False)

    def sync_dropdown_orientation(self, mon: Gdk.Monitor | None = None, force: bool = False) -> tuple[int, int]:
        """Apply anchors, dimensions, margins, and Hyprland slide rule from DROPDOWN_POSITION_MAP."""
        use_unmap = self._unmap_when_closed or self._align_mode == "fullscreen"
        # For mapped offscreen parking only, defer geometry mutations while closed so it doesn't slide onto screen.
        if (not use_unmap) and self._is_parked and not self._is_open and self._last_applied_orient is not None:
            self._needs_orient_sync = True
            return (self._last_applied_orient[2], self._last_applied_orient[3])

        self._needs_orient_sync = False
        pos = self.get_host_bar_pos()
        if pos not in ("top", "bottom", "left", "right"):
            pos = "top"
        self._current_pos = pos

        fixed_w, fixed_h = self.get_dropdown_size(pos, mon=mon)
        orient_key = (self._align_mode, pos, fixed_w, fixed_h)
        if not force and self._last_applied_orient == orient_key:
            self._sync_hypr_slide_rule(pos, force=False)
            return (fixed_w, fixed_h)
        self._last_applied_orient = orient_key

        self.set_default_size(fixed_w, fixed_h)
        if self._dropdown_content_widget is not None:
            self._dropdown_content_widget.set_size_request(fixed_w, fixed_h)

        L = self._layer_shell
        if L is None:
            return (fixed_w, fixed_h)

        self._sync_hypr_slide_rule(pos, force=force)

        spec = DROPDOWN_POSITION_MAP[self._align_mode][pos]
        anchors = spec["anchors"]
        is_parked_now = (not use_unmap) and self._is_parked and not self._is_open
        L.set_exclusive_zone(self, -1 if (self._align_mode == "fullscreen" and not (self._is_parked and not self._is_open)) else 0)
        L.set_anchor(self, L.Edge.TOP, anchors["top"])
        L.set_anchor(self, L.Edge.BOTTOM, anchors["bottom"])
        L.set_anchor(self, L.Edge.LEFT, anchors["left"])
        L.set_anchor(self, L.Edge.RIGHT, anchors["right"])

        self._apply_margins(is_parked_now)
        return (fixed_w, fixed_h)

    def open_dropdown(self, monitor_name: str | None = None) -> None:
        """Unpark preloaded surface with native Hyprland slide animation and active backdrop."""
        mon: Gdk.Monitor | None = None
        if self._layer_shell is not None:
            mon = self._find_gdk_monitor_by_name(monitor_name) or self._get_focused_gdk_monitor()
            if mon is not None and mon != self._last_applied_mon:
                self._layer_shell.set_monitor(self, mon)
                self._last_applied_mon = mon

        self._is_open = True
        self._last_open_ts = time.monotonic()

        prev_orient = self._last_applied_orient
        self.sync_dropdown_orientation(mon=mon, force=self._needs_orient_sync)
        orient_changed = self._last_applied_orient != prev_orient

        if self._layer_shell is not None:
            if not self._backdrop_wins:
                self._sync_backdrops()
            self._set_backdrops_active(True)

        if self.resident and self._layer_shell is not None:
            self._apply_parked_geometry(False)
        if not self.get_visible():
            self.set_visible(True)
        self.present()
        if orient_changed:
            self.queue_resize()
        damage_liquidglass_bg()
        self._schedule_pointer_refocus(120)

    def _schedule_pointer_refocus(self, delay_ms: int = 80) -> None:
        if self._refocus_timer_id is not None:
            try:
                GLib.source_remove(self._refocus_timer_id)
            except Exception:
                pass
            self._refocus_timer_id = None

        def _do_refocus() -> bool:
            self._refocus_timer_id = None
            refocus_pointer_under_cursor()
            return False

        self._refocus_timer_id = GLib.timeout_add(delay_ms, _do_refocus)

    def close_dropdown(self) -> None:
        """Park preloaded surface off-screen with zero idle draw and disable backdrop."""
        if not self._is_open and self._is_parked:
            return
        self._is_open = False
        self._last_close_ts = time.monotonic()

        if self._layer_shell is not None:
            self._set_backdrops_active(False)

        if self.resident and self._layer_shell is not None:
            self._apply_parked_geometry(True)
        else:
            if self.get_visible():
                self.set_visible(False)
        self._schedule_pointer_refocus(85)

    def toggle_dropdown(self, monitor_name: str | None = None) -> None:
        now = time.monotonic()
        if (now - self._last_toggle_ts) < 0.075:
            return
        self._last_toggle_ts = now
        if self.is_dropdown_open and self.get_visible():
            self.close_dropdown()
        else:
            self.open_dropdown(monitor_name=monitor_name)
