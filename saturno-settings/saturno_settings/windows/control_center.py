"""Resident GTK4 + Gtk4LayerShell Notification & Control Center (namespace='sideright')."""

from __future__ import annotations

import atexit
import ctypes
import json
import os
import re
import shutil
import socket
import subprocess
import sys
import threading
import time
from datetime import datetime
from pathlib import Path

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")
gi.require_version("Gdk", "4.0")
gi.require_version("Gio", "2.0")
gi.require_version("GLib", "2.0")
gi.require_version("Graphene", "1.0")
from gi.repository import Adw, Gdk, Gio, GLib, Graphene, Gtk, Pango
from typing import Callable

from ..core.module_base import SettingsModule
from ..core.registry import ModuleRegistry
from ..core.runner import (
    AGS_CONFIG_DIR,
    Debouncer,
    ags_eval,
    build_clean_env,
    hyprctl_batch,
    hyprctl_json,
    hyprctl_keyword,
    run_bg_async,
    run_cmd,
    run_cmd_async,
    saturno_settings_cmd,
)
from ..core.screen_recorder import (
    QUALITY_PROFILES,
    ScreenRecorder,
    apply_quality_profile,
    estimate_mb_per_minute,
    format_duration,
    load_capture_settings,
    load_recorder_prefs,
    open_screenshots_folder,
    save_capture_settings,
    take_screenshot,
)
from ..core.theme_manager import ThemeManager, parse_liquidglass_state
from ..core.widgets import (
    FixedCoverPicture,
    FixedViewport,
    GuardedSwitchRow,
    InlineModalOverlay,
    create_category_badge,
    lock_preferences_page_scroll,
)
from ..modules.bluetooth import query_bluez_powered
from ..modules.color_theme import (
    COLORGEN_SH,
    SWITCHCOLOR_SH,
    read_colormode,
    read_color_source_mode,
    resolve_mpvpaper_image_path,
    write_colormode,
)
from ..modules.hyprland_ring import _is_global_float_enabled
from ..modules.saturno import POSITIONS_JSON, read_positions
from .carrier_menu import CarrierDropdownWindow
from .desktop_widgets import DesktopWidgetsWindow
from .start_menu import StartMenuDropdownWindow
from .dropdown_menu import (
    OFFSCREEN_PAD,
    DropdownMenu,
    damage_liquidglass_bg,
    load_layer_shell as _load_layer_shell,
    set_surface_input_passthrough as _set_surface_input_passthrough,
)
from .saturno_editor import SaturnoBarEditorWindow

FXSET_SH = AGS_CONFIG_DIR / "scripts" / "rings" / "fxset"
FLOATSET_SH = AGS_CONFIG_DIR / "scripts" / "rings" / "floatset"
SATURNO_SH = AGS_CONFIG_DIR / "scripts" / "rings" / "saturno"

PANEL_SOCKET_PATH = Path(os.environ.get("XDG_RUNTIME_DIR", f"/tmp/runtime-{os.getuid()}")) / "saturno-panel.sock"
RUST_WIDGETS_SOCKET_PATH = Path(os.environ.get("XDG_RUNTIME_DIR", f"/tmp/runtime-{os.getuid()}")) / "turing-widgets.sock"


def _find_rust_widgets_bin() -> str | None:
    local_bin = Path.home() / ".local" / "bin" / "turing-widgets"
    if local_bin.is_file() and os.access(local_bin, os.X_OK):
        return str(local_bin)
    return shutil.which("turing-widgets")


class _RustWidgetsProxy:
    """Supervises the native Rust `turing-widgets` Layer.BOTTOM engine via Unix IPC."""

    def __init__(self, binary: str) -> None:
        self._bin = binary
        self._proc: subprocess.Popen | None = None
        self._edit_mode = False
        self._log_fh = None
        self.ensure_running()
        atexit.register(self.shutdown)

    def _send(self, cmd: str, timeout: float = 0.35) -> bool:
        try:
            with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as s:
                s.settimeout(timeout)
                s.connect(str(RUST_WIDGETS_SOCKET_PATH))
                s.sendall((json.dumps({"cmd": cmd}) + "\n").encode("utf-8"))
                _ = s.recv(256)
                return True
        except OSError:
            return False

    def _send_async(self, cmd: str) -> None:
        def _worker() -> None:
            if not self._send(cmd):
                self.ensure_running()
                for _ in range(10):
                    time.sleep(0.1)
                    if self._send(cmd):
                        break

        threading.Thread(target=_worker, daemon=True).start()

    def ensure_running(self) -> None:
        if self._send("ping", timeout=0.15):
            return
        if self._proc is not None and self._proc.poll() is None:
            return
        # Evitar doble instancia cuando init_session.sh ya lanzó turing-widgets hace milisegundos
        if subprocess.run(["pgrep", "-x", "turing-widgets"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL).returncode == 0:
            return
        try:
            if self._log_fh is not None:
                try:
                    self._log_fh.close()
                except OSError:
                    pass
            self._log_fh = open("/tmp/turing-widgets.log", "ab")
            self._proc = subprocess.Popen(
                [self._bin],
                stdin=subprocess.DEVNULL,
                stdout=self._log_fh,
                stderr=self._log_fh,
                env=build_clean_env(),
                start_new_session=True,
            )
        except OSError:
            self._proc = None

    def set_edit_mode(self, enabled: bool) -> None:
        self._edit_mode = bool(enabled)
        self._send_async("edit_on" if self._edit_mode else "edit_off")

    def reload_from_disk(self) -> None:
        self._send_async("reload")

    def on_positions_changed(self) -> None:
        self._send_async("reload")

    def shutdown(self) -> None:
        self._send("quit", timeout=0.2)
        if self._proc is not None and self._proc.poll() is None:
            try:
                self._proc.wait(timeout=0.5)
            except subprocess.TimeoutExpired:
                self._proc.terminate()
        self._proc = None
        if self._log_fh is not None:
            try:
                self._log_fh.close()
            except OSError:
                pass
            self._log_fh = None
NOTIF_CACHE_FILE = (
    Path(os.environ.get("XDG_CACHE_HOME", str(Path.home() / ".cache")))
    / "ags"
    / "user"
    / "turing_notifications.json"
)

ANIM_DURATION_MS = 0
OFFSCREEN_MARGIN = -860
OFFSCREEN_PAD = 240
BACKDROP_OFFSCREEN_X = 5000

_PASSTHROUGH_CACHE: dict[str, object] = {}


def _process_symbols():
    """Return a handle to the symbols already mapped in this process.

    On NixOS there is no global /usr/lib nor ld.so.cache: GTK4, Cairo, GObject and
    libwayland-client are loaded from their exact /nix/store paths by PyGObject
    (via GI_TYPELIB_PATH + RUNPATH set by the Nix wrapper). Resolving symbols from
    the running process is therefore pure, instantaneous and always ABI-matched.
    """
    try:
        return ctypes.CDLL(None)
    except OSError:
        return None


def _set_surface_input_passthrough(win: Gtk.Window, passthrough: bool) -> None:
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

class _SwipeListBox(Gtk.Box):
    """Vertical notification list that translates swiping cards horizontally without altering layout width."""

    def do_snapshot(self, snapshot: Gtk.Snapshot) -> None:
        child = self.get_first_child()
        while child is not None:
            ox = float(getattr(child, "_swipe_x", 0.0) or 0.0)
            if ox != 0.0:
                pt = Graphene.Point()
                pt.init(ox, 0.0)
                snapshot.save()
                snapshot.translate(pt)
                self.snapshot_child(child, snapshot)
                snapshot.restore()
            else:
                self.snapshot_child(child, snapshot)
            child = child.get_next_sibling()


CONTROL_TABS: list[tuple[str, str, str]] = [
    ("notifications", "preferences-system-notifications-symbolic", "Notificaciones"),
    ("audio", "audio-volume-high-symbolic", "Audio"),
    ("bluetooth", "bluetooth-active-symbolic", "Bluetooth"),
    ("network", "network-wireless-symbolic", "Wi-Fi"),
    ("liquid_glass", "applications-graphics-symbolic", "Glass / FX"),
    ("color_theme", "preferences-desktop-wallpaper-symbolic", "Color"),
    ("saturno", "view-grid-symbolic", "Saturno"),
]


def _load_layer_shell():
    """Return Gtk4LayerShell module if preloaded & supported, else None."""
    try:
        gi.require_version("Gtk4LayerShell", "1.0")
        from gi.repository import Gtk4LayerShell

        if Gtk4LayerShell.is_supported():
            return Gtk4LayerShell
    except Exception:
        pass
    return None


class ControlCenterWindow(DropdownMenu):
    """Resident GTK4 Notification & Control Shade built on DropdownMenu."""

    def __init__(
        self,
        app: Adw.Application,
        registry: ModuleRegistry,
        theme_manager: ThemeManager,
        initial_tab: str = "notifications",
        resident: bool = True,
        start_visible: bool = True,
        initial_monitor: str | None = None,
    ) -> None:
        super().__init__(
            app=app,
            theme_manager=theme_manager,
            namespace="sideright",
            backdrop_namespace="backdrop_sr",
            align_mode="corner",
            resident=resident,
        )
        self.registry = registry

        self._current_tab: str = "notifications"
        self._overview_inflight: bool = False
        self._last_overview_ts: float = 0.0
        self._open_timer_id: int | None = None
        self._focus_close_timer_id: int | None = None
        self._tab_refresh_timer_id: int | None = None
        self._prewarm_timer_id: int | None = None
        self._poll_id: int | None = None
        self._pos_monitor: Gio.FileMonitor | None = None
        self._notif_monitor: Gio.FileMonitor | None = None
        self._notif_debouncer = Debouncer(40)
        self._ipc_sock: socket.socket | None = None
        self._ipc_watch_id: int | None = None
        self._ipc_running: bool = False
        self._hypr_ev_sock: socket.socket | None = None
        self._hypr_ev_watch_id: int | None = None
        self._hypr_ev_buf: str = ""
        self._hypr_sig: str = os.environ.get("HYPRLAND_INSTANCE_SIGNATURE", "")
        self._hypr_reconnect_timer_id: int | None = None
        self._saturno_editor: SaturnoBarEditorWindow | None = None
        self._carrier_menu: CarrierDropdownWindow | None = None
        self._start_menu: StartMenuDropdownWindow | None = None
        self._desktop_widgets: DesktopWidgetsWindow | None = None

        self._embedded_modules: dict[str, SettingsModule] = {}
        self._tab_last_refresh_ts: dict[str, float] = {}
        self._tab_buttons: dict[str, Gtk.Button] = {}
        self._tab_labels: dict[str, Gtk.Revealer] = {}
        self._toggle_buttons: dict[str, Gtk.Button] = {}
        self._notif_rows: list[Gtk.Widget] = []
        self._last_notif_raw: str = ""
        self._last_notif_items_key: str = ""
        self._cached_vol: int | None = None
        self._updating_sliders: bool = False
        self._bright_debouncer = Debouncer(45)
        self._vol_debouncer = Debouncer(45)
        self._rec_timer_id: int | None = None
        self._recorder = ScreenRecorder()
        self._recorder.on_state_changed(self._on_recorder_state_changed)

        self.set_default_size(436, 740)
        self.add_css_class("control-center-window")

        # Surface card wrapped inside InlineModalOverlay -> Gtk.Revealer
        self._surface = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
        self._surface.add_css_class("cc-surface")
        self._surface.set_size_request(436, 740)
        self._surface.set_vexpand(True)

        self._surface.append(self._build_header())
        self._surface.append(self._build_recording_banner())
        self._surface.append(self._build_sliders_strip())
        self._surface.append(self._build_toggles_pill())
        self._surface.append(self._build_center_group())

        self._modal_overlay = InlineModalOverlay(self._surface)
        self._modal_overlay.set_size_request(436, 740)
        self._modal_overlay.set_vexpand(True)

        self._revealer = Gtk.Revealer()
        self._revealer.set_transition_duration(ANIM_DURATION_MS)
        self._revealer.set_transition_type(Gtk.RevealerTransitionType.NONE)
        self._revealer.set_reveal_child(True)
        self._revealer.set_size_request(436, 740)
        self._revealer.set_vexpand(True)
        self._revealer.set_child(self._modal_overlay)
        self._dropdown_content_widget = self._revealer

        self._fixed_viewport = FixedViewport(self._revealer, 436, 740)
        outer = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
        outer.set_vexpand(True)
        outer.append(self._fixed_viewport)
        self.set_content(outer)

        self.connect("close-request", self._on_close_request)
        self.connect("notify::is-active", self._on_is_active_changed)

        # Watch ~/.config/ags/positions.json & notification cache for live zero-polling updates
        self._watch_positions()
        self._watch_notifications()
        self.sync_orientation()

        resolved = self._resolve_tab_name(initial_tab)
        self.select_tab(resolved)

        if self.resident:
            self._start_ipc_socket()
            self._start_hypr_event_watch()
            self._schedule_tab_prewarm()
            if self._layer_shell is not None:
                self._saturno_editor = SaturnoBarEditorWindow(
                    app=app,
                    theme_manager=theme_manager,
                    layer_shell=self._layer_shell,
                    set_passthrough=_set_surface_input_passthrough,
                    on_open_full_settings=lambda: self._open_full_settings("saturno"),
                )
                self._carrier_menu = CarrierDropdownWindow(
                    app=app,
                    theme_manager=theme_manager,
                    layer_shell=self._layer_shell,
                )
                self._start_menu = StartMenuDropdownWindow(
                    app=app,
                    theme_manager=theme_manager,
                    registry=registry,
                    on_open_settings=self._open_full_settings,
                    layer_shell=self._layer_shell,
                )
                rust_bin = _find_rust_widgets_bin()
                if rust_bin is not None:
                    self._desktop_widgets = _RustWidgetsProxy(rust_bin)
                else:
                    self._desktop_widgets = DesktopWidgetsWindow(
                        app=app,
                        theme_manager=theme_manager,
                        layer_shell=self._layer_shell,
                        on_exit_edit=lambda: ags_eval("globalThis.setEditMode && globalThis.setEditMode(false)"),
                    )

        if start_visible:
            self.open_panel(resolved, initial_monitor)
        elif self.resident and self._layer_shell is not None:
            self._apply_parked_geometry(True, hide_immediately=True)
            self.set_visible(not self._unmap_when_closed)
        else:
            self.set_visible(False)

    def close_dropdown(self) -> None:
        self.close_panel()

    def get_host_bar_pos(self) -> str:
        data = read_positions()
        for target_mod in ("indicators", "system"):
            for bid, entry in data.items():
                if not isinstance(entry, dict):
                    continue
                for m in entry.get("modules") or []:
                    mid = m.get("id") if isinstance(m, dict) else str(m)
                    if mid == target_mod:
                        pos = entry.get("pos", "top")
                        if pos in ("top", "bottom", "left", "right"):
                            return pos
        pos = data.get("bar", {}).get("pos", "top")
        return pos if pos in ("top", "bottom", "left", "right") else "top"

    def get_dropdown_size(self, pos: str, mon: Gdk.Monitor | None = None) -> tuple[int, int]:
        return (436, self._compute_fixed_height(mon=mon))

    def _on_is_active_changed(self, *_args) -> None:
        # Outside clicks/taps on either monitor are handled deterministically by backdrop_sr;
        # ignore spurious GTK4 is-active drops during cross-monitor layer moves.
        return

    def _start_hypr_event_watch(self) -> None:
        if self._hypr_ev_watch_id is not None:
            return
        runtime = os.environ.get("XDG_RUNTIME_DIR")
        sig = os.environ.get("HYPRLAND_INSTANCE_SIGNATURE")
        if not runtime or not sig:
            return
        sock_path = Path(runtime) / "hypr" / sig / ".socket2.sock"
        if not sock_path.exists():
            return
        try:
            sock = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
            sock.connect(str(sock_path))
            sock.setblocking(False)
            self._hypr_ev_sock = sock
            self._hypr_ev_watch_id = GLib.io_add_watch(
                sock.fileno(),
                GLib.IOCondition.IN | GLib.IOCondition.HUP | GLib.IOCondition.ERR,
                self._on_hypr_event,
            )
        except OSError:
            if self._hypr_ev_sock is not None:
                try:
                    self._hypr_ev_sock.close()
                except OSError:
                    pass
                self._hypr_ev_sock = None

    def _on_hypr_event(self, _fd: int, cond: GLib.IOCondition) -> bool:
        if cond & (GLib.IOCondition.HUP | GLib.IOCondition.ERR):
            self._hypr_ev_watch_id = None
            self._stop_hypr_event_watch(remove_watch=False)
            if self.resident and self._hypr_sig:
                self._schedule_hypr_alive_check()
            return False
        if self._hypr_ev_sock is None:
            self._hypr_ev_watch_id = None
            return False
        try:
            chunk = self._hypr_ev_sock.recv(4096)
        except BlockingIOError:
            return True
        except OSError:
            self._hypr_ev_watch_id = None
            self._stop_hypr_event_watch(remove_watch=False)
            if self.resident and self._hypr_sig:
                self._schedule_hypr_alive_check()
            return False
        if not chunk:
            self._hypr_ev_watch_id = None
            self._stop_hypr_event_watch(remove_watch=False)
            if self.resident and self._hypr_sig:
                self._schedule_hypr_alive_check()
            return False

        self._hypr_ev_buf += chunk.decode("utf-8", errors="ignore")
        lines = self._hypr_ev_buf.split("\n")
        self._hypr_ev_buf = lines.pop()
        if self._is_open and not self._is_parked and (time.monotonic() - self._last_open_ts) >= 0.25:
            for line in lines:
                if line.startswith(("workspace>>", "openwindow>>")):
                    self.close_panel()
                    break
        return True

    def _schedule_hypr_alive_check(self) -> None:
        if self._hypr_reconnect_timer_id is not None:
            return

        def _check() -> bool:
            self._hypr_reconnect_timer_id = None
            runtime = os.environ.get("XDG_RUNTIME_DIR")
            if not runtime or not self._hypr_sig:
                self._quit_resident_daemon()
                return False
            sock_path = Path(runtime) / "hypr" / self._hypr_sig / ".socket2.sock"
            if not sock_path.exists():
                self._quit_resident_daemon()
                return False
            probe = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
            probe.settimeout(0.25)
            try:
                probe.connect(str(sock_path))
            except OSError:
                self._quit_resident_daemon()
                return False
            finally:
                try:
                    probe.close()
                except OSError:
                    pass
            self._start_hypr_event_watch()
            return False

        self._hypr_reconnect_timer_id = GLib.timeout_add(250, _check)

    def _quit_resident_daemon(self) -> None:
        if not self.resident:
            return
        self._stop_ipc_socket()
        self._stop_hypr_event_watch()
        app = self.get_application()
        if app is not None:
            if hasattr(app, "quit_panel_daemon"):
                app.quit_panel_daemon()
            else:
                app.quit()

    def _stop_hypr_event_watch(self, remove_watch: bool = True) -> None:
        if self._hypr_reconnect_timer_id is not None:
            try:
                GLib.source_remove(self._hypr_reconnect_timer_id)
            except Exception:
                pass
            self._hypr_reconnect_timer_id = None
        if remove_watch and self._hypr_ev_watch_id is not None:
            try:
                GLib.source_remove(self._hypr_ev_watch_id)
            except Exception:
                pass
        self._hypr_ev_watch_id = None
        if self._hypr_ev_sock is not None:
            try:
                self._hypr_ev_sock.close()
            except OSError:
                pass
            self._hypr_ev_sock = None
        self._hypr_ev_buf = ""

    def _deferred_sync_orientation(self) -> bool:
        self._close_timer_id = None
        self.sync_orientation(force=True)
        if self._saturno_editor is not None:
            self._saturno_editor.on_positions_changed()
        if self._carrier_menu is not None:
            self._carrier_menu.on_positions_changed()
        if self._start_menu is not None:
            self._start_menu.on_positions_changed()
        if self._desktop_widgets is not None:
            self._desktop_widgets.on_positions_changed()
        return False

    def _on_positions_changed(self) -> bool:
        if self._saturno_editor is not None:
            self._saturno_editor.on_positions_changed()
        if self._carrier_menu is not None:
            self._carrier_menu.on_positions_changed()
        if self._start_menu is not None:
            self._start_menu.on_positions_changed()
        if self._desktop_widgets is not None:
            self._desktop_widgets.on_positions_changed()
        if (not self._unmap_when_closed) and self._is_parked and not self._is_open:
            self._clear_anim_timers()
            if self.get_opacity() > 0.0:
                self.set_opacity(0.0)
                self._revealer.set_opacity(0.0)
                self.queue_draw()
                self._close_timer_id = GLib.timeout_add(32, self._deferred_sync_orientation)
                return False
        self.sync_orientation(force=True)
        return False

    def _watch_positions(self) -> None:
        try:
            gfile = Gio.File.new_for_path(str(POSITIONS_JSON))
            self._pos_monitor = gfile.monitor_file(Gio.FileMonitorFlags.NONE, None)
            self._pos_monitor.connect("changed", lambda *_a: GLib.idle_add(self._on_positions_changed))
        except Exception:
            pass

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

    def _watch_notifications(self) -> None:
        try:
            NOTIF_CACHE_FILE.parent.mkdir(parents=True, exist_ok=True)
            gfile = Gio.File.new_for_path(str(NOTIF_CACHE_FILE))
            self._notif_monitor = gfile.monitor_file(Gio.FileMonitorFlags.NONE, None)
            self._notif_monitor.connect(
                "changed",
                lambda *_a: self._notif_debouncer.call(self._refresh_notifications_from_cache),
            )
        except Exception:
            pass

    def _refresh_notifications_from_cache(self) -> None:
        if NOTIF_CACHE_FILE.exists():
            return
        try:
            raw = NOTIF_CACHE_FILE.read_text(encoding="utf-8")
            if raw:
                self._apply_notifications(True, raw, "")
        except Exception:
            pass

    def _start_ipc_socket(self) -> None:
        if self._ipc_running:
            return
        try:
            PANEL_SOCKET_PATH.unlink(missing_ok=True)
            srv = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
            srv.bind(str(PANEL_SOCKET_PATH))
            srv.listen(8)
            srv.setblocking(False)
        except OSError:
            return

        self._ipc_sock = srv
        self._ipc_running = True
        self._ipc_watch_id = GLib.io_add_watch(
            srv.fileno(),
            GLib.IOCondition.IN,
            self._on_ipc_accept,
        )

    def _on_ipc_accept(self, _fd: int, _cond: GLib.IOCondition) -> bool:
        if not self._ipc_running or self._ipc_sock is None:
            self._ipc_watch_id = None
            return False
        while True:
            try:
                conn, _ = self._ipc_sock.accept()
            except BlockingIOError:
                break
            except OSError:
                self._ipc_watch_id = None
                return False
            try:
                conn.settimeout(0.2)
                with conn:
                    data = conn.recv(2048).decode("utf-8", errors="ignore").strip()
                    if data:
                        try:
                            payload = json.loads(data.splitlines()[0])
                        except Exception:
                            payload = {"toggle": True}
                    else:
                        payload = {"toggle": True}
                    if payload.get("ping"):
                        ping_resp = json.dumps({
                            "ok": True,
                            "pid": os.getpid(),
                            "hypr_sig": self._hypr_sig,
                            "wayland": os.environ.get("WAYLAND_DISPLAY", ""),
                            "open": bool(self._is_open and not self._is_parked),
                            "opacity": round(float(self.get_opacity()), 2),
                            "saturno_editor_open": self._saturno_editor.is_open if self._saturno_editor is not None else False,
                            "saturno_editor_opacity": round(float(self._saturno_editor.get_opacity()), 2) if self._saturno_editor is not None else 0.0,
                            "carrier_open": self._carrier_menu.is_dropdown_open if self._carrier_menu is not None else False,
                            "start_menu_open": self._start_menu.is_dropdown_open if self._start_menu is not None else False,
                            "desktop_widgets_edit": self._desktop_widgets._edit_mode if self._desktop_widgets is not None else False,
                        }) + "\n"
                        conn.sendall(ping_resp.encode("utf-8"))
                        continue
                    tab = payload.get("tab")
                    mon_name = payload.get("monitor")
                    rec_cmd = payload.get("record")
                    sm_style = payload.get("start_menu_style")
                    if sm_style and self._start_menu is not None:
                        self._start_menu.set_menu_style(str(sm_style), bar_id=payload.get("bar_id"))
                        conn.sendall(b"ok\n")
                        continue
                    start_menu_cmd = payload.get("start_menu")
                    if start_menu_cmd and self._start_menu is not None:
                        bar_id = payload.get("bar_id")
                        if start_menu_cmd == "open":
                            if self._is_open:
                                self.close_panel()
                            if self._saturno_editor is not None and self._saturno_editor.is_open:
                                self._saturno_editor.close_editor(sync_ags=True)
                            if self._carrier_menu is not None and self._carrier_menu.is_dropdown_open:
                                self._carrier_menu.close_carrier()
                            self._start_menu.open_start_menu(mon_name, bar_id=bar_id)
                        elif start_menu_cmd == "close":
                            self._start_menu.close_start_menu()
                        elif start_menu_cmd == "toggle":
                            if not self._start_menu.is_dropdown_open:
                                if self._is_open:
                                    self.close_panel()
                                if self._saturno_editor is not None and self._saturno_editor.is_open:
                                    self._saturno_editor.close_editor(sync_ags=True)
                                if self._carrier_menu is not None and self._carrier_menu.is_dropdown_open:
                                    self._carrier_menu.close_carrier()
                            self._start_menu.toggle_start_menu(mon_name, bar_id=bar_id)
                        conn.sendall(b"ok\n")
                        continue
                    carrier_cmd = payload.get("carrier")
                    if carrier_cmd and self._carrier_menu is not None:
                        bar_id = payload.get("bar_id")
                        if carrier_cmd == "open":
                            if self._is_open:
                                self.close_panel()
                            if self._saturno_editor is not None and self._saturno_editor.is_open:
                                self._saturno_editor.close_editor(sync_ags=True)
                            if self._start_menu is not None and self._start_menu.is_dropdown_open:
                                self._start_menu.close_start_menu()
                            self._carrier_menu.open_carrier(mon_name, bar_id=bar_id)
                        elif carrier_cmd == "close":
                            self._carrier_menu.close_carrier()
                        elif carrier_cmd == "toggle":
                            if not self._carrier_menu.is_dropdown_open and self._is_open:
                                self.close_panel()
                            if not self._carrier_menu.is_dropdown_open and self._saturno_editor is not None and self._saturno_editor.is_open:
                                self._saturno_editor.close_editor(sync_ags=True)
                            if not self._carrier_menu.is_dropdown_open and self._start_menu is not None and self._start_menu.is_dropdown_open:
                                self._start_menu.close_start_menu()
                            self._carrier_menu.toggle_carrier(mon_name, bar_id=bar_id)
                        conn.sendall(b"ok\n")
                        continue
                    dw_cmd = payload.get("desktop_widgets")
                    if dw_cmd and self._desktop_widgets is not None:
                        if dw_cmd == "edit_on":
                            self._desktop_widgets.set_edit_mode(True)
                        elif dw_cmd == "edit_off":
                            self._desktop_widgets.set_edit_mode(False)
                        elif dw_cmd == "reload":
                            self._desktop_widgets.reload_from_disk()
                        if not payload.get("close_dropdowns") and not payload.get("saturno_edit"):
                            conn.sendall(b"ok\n")
                            continue
                    if payload.get("close_dropdowns"):
                        DropdownMenu.close_all(
                            exclude=(self._saturno_editor,) if (payload.get("keep_editor") and self._saturno_editor is not None) else ()
                        )
                        conn.sendall(b"ok\n")
                        continue
                    saturno_cmd = payload.get("saturno_edit")
                    if saturno_cmd and self._saturno_editor is not None:
                        target = payload.get("target")
                        item = payload.get("item") if isinstance(payload.get("item"), dict) else None
                        if saturno_cmd == "open":
                            DropdownMenu.close_all(exclude=(self._saturno_editor,))
                            self._saturno_editor.open_editor(mon_name, target, item=item)
                        elif saturno_cmd == "close":
                            self._saturno_editor.close_editor(sync_ags=False)
                        elif saturno_cmd == "toggle":
                            if not self._saturno_editor.is_open:
                                DropdownMenu.close_all(exclude=(self._saturno_editor,))
                            self._saturno_editor.toggle_editor(mon_name, target, item=item)
                        conn.sendall(b"ok\n")
                        continue
                    if rec_cmd == "stop":
                        self._recorder.stop()
                    elif rec_cmd == "open":
                        self.open_panel(tab, mon_name)
                        self._open_record_modal()
                    elif payload.get("close"):
                        self.close_panel()
                    elif payload.get("toggle"):
                        self.toggle_panel(tab, mon_name)
                    else:
                        self.open_panel(tab, mon_name)
                    conn.sendall(b"ok\n")
            except OSError:
                pass
        return True

    def _stop_ipc_socket(self) -> None:
        self._ipc_running = False
        if self._ipc_watch_id is not None:
            try:
                GLib.source_remove(self._ipc_watch_id)
            except Exception:
                pass
            self._ipc_watch_id = None
        if self._ipc_sock is not None:
            try:
                self._ipc_sock.close()
            except OSError:
                pass
            self._ipc_sock = None
        try:
            PANEL_SOCKET_PATH.unlink(missing_ok=True)
        except OSError:
            pass

    def _compute_fixed_height(self, mon: Gdk.Monitor | None = None) -> int:
        if mon is None:
            mon = self._get_focused_gdk_monitor()
        mon_h = 900
        if mon is not None:
            try:
                geom = mon.get_geometry()
                if geom.height > 0:
                    mon_h = geom.height
            except Exception:
                pass
        return min(740, max(540, mon_h - 110))

    def sync_orientation(self, mon: Gdk.Monitor | None = None, force: bool = False) -> None:
        """Adapt corner anchor, fixed dimensions, and Hyprland slide animation via DropdownMenu."""
        fixed_w, fixed_h = self.sync_dropdown_orientation(mon=mon, force=force)
        self._fixed_viewport.set_fixed_size(fixed_w, fixed_h)
        self._surface.set_size_request(fixed_w, fixed_h)
        self._modal_overlay.set_size_request(fixed_w, fixed_h)
        self._revealer.set_size_request(fixed_w, fixed_h)
        self._revealer.set_transition_type(Gtk.RevealerTransitionType.NONE)

    def _build_header(self) -> Gtk.Box:
        hbox = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        logo_path = Path(__file__).resolve().parent.parent / "assets" / "turing-linux.svg"
        if logo_path.exists():
            logo_img = Gtk.Image.new_from_file(str(logo_path))
            logo_img.set_pixel_size(28)
            hbox.append(logo_img)
        else:
            hbox.append(create_category_badge("turing-linux-symbolic", "primary", size=28))

        title_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=1, valign=Gtk.Align.CENTER)
        title_box.set_hexpand(True)
        self._clock_lbl = Gtk.Label(label=datetime.now().strftime("%H:%M"), xalign=0)
        self._clock_lbl.add_css_class("cc-clock-lbl")
        self._clock_lbl.add_css_class("cc-text-capsule")
        self._clock_lbl.set_halign(Gtk.Align.START)
        self._meta_lbl = Gtk.Label(label="TURING LINUX 1.0.0 SIAN (BETA)", xalign=0)
        self._meta_lbl.add_css_class("dim-label")
        self._meta_lbl.add_css_class("caption")
        self._meta_lbl.add_css_class("cc-text-capsule-dim")
        self._meta_lbl.set_halign(Gtk.Align.START)
        self._meta_lbl.set_ellipsize(Pango.EllipsizeMode.END)
        title_box.append(self._clock_lbl)
        title_box.append(self._meta_lbl)
        hbox.append(title_box)

        for icon, tip, cb in (
            ("view-refresh-symbolic", "Recargar Hyprland", lambda: (run_cmd_async(["hyprctl", "reload"]), self.close_panel())),
            ("preferences-system-symbolic", "Abrir Ajustes completos", lambda: self._open_full_settings()),
            ("system-lock-screen-symbolic", "Bloquear pantalla", lambda: (run_cmd_async(["hyprlock"]), self.close_panel())),
        ):
            btn = Gtk.Button(icon_name=icon, tooltip_text=tip, valign=Gtk.Align.CENTER)
            btn.add_css_class("cc-header-btn")
            btn.connect("clicked", lambda _b, fn=cb: fn())
            hbox.append(btn)

        return hbox

    def _refresh_clock(self) -> None:
        if hasattr(self, "_clock_lbl") and self._clock_lbl is not None:
            try:
                time.tzset()
            except Exception:
                pass
            self._clock_lbl.set_text(datetime.now().strftime("%H:%M"))

    def _build_toggles_pill(self) -> Gtk.Box:
        pill = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=4, halign=Gtk.Align.CENTER)
        pill.add_css_class("cc-toggles-pill")
        specs = [
            ("wifi", "network-wireless-symbolic", "Wi-Fi", self._toggle_wifi),
            ("bluetooth", "bluetooth-active-symbolic", "Bluetooth", self._toggle_bt),
            ("dark", "weather-clear-night-symbolic", "Tema Oscuro", self._toggle_dark),
            ("glass", "applications-graphics-symbolic", "Liquid Glass", self._toggle_glass),
            ("float", "focus-windows-symbolic", "Modo Flotante", self._toggle_float),
            ("saturno", "input-mouse-symbolic", "Modo Edición Saturno", lambda: (run_cmd_async([str(SATURNO_SH)]), self.close_panel())),
            ("screenshot", "camera-photo-symbolic", "Tomar captura", self._on_screenshot_toggle_clicked),
            ("record", "media-record-symbolic", "Grabar pantalla", self._on_record_toggle_clicked),
            ("dnd", "notifications-disabled-symbolic", "No Molestar", self._toggle_dnd),
        ]
        for key, icon, tip, cb in specs:
            btn = Gtk.Button(icon_name=icon, tooltip_text=tip)
            btn.add_css_class("cc-toggle-icon")
            btn.connect("clicked", lambda _b, fn=cb: fn())
            self._toggle_buttons[key] = btn
            pill.append(btn)
        return pill

    def _build_recording_banner(self) -> Gtk.Box:
        banner = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=10)
        banner.add_css_class("cc-rec-banner")
        banner.set_visible(False)

        dot = Gtk.Box(valign=Gtk.Align.CENTER, halign=Gtk.Align.CENTER)
        dot.add_css_class("cc-rec-dot")
        dot_icon = Gtk.Image.new_from_icon_name("media-record-symbolic")
        dot_icon.set_pixel_size(16)
        dot_icon.set_hexpand(True)
        dot_icon.set_vexpand(True)
        dot_icon.set_halign(Gtk.Align.CENTER)
        dot_icon.set_valign(Gtk.Align.CENTER)
        dot.append(dot_icon)
        banner.append(dot)

        text_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=1, valign=Gtk.Align.CENTER)
        text_box.set_hexpand(True)
        self._rec_banner_title = Gtk.Label(label="Grabando pantalla · 00:00", xalign=0)
        self._rec_banner_title.add_css_class("heading")
        self._rec_banner_title.set_ellipsize(Pango.EllipsizeMode.END)
        self._rec_banner_sub = Gtk.Label(label="Pantalla completa · Audio del sistema", xalign=0)
        self._rec_banner_sub.add_css_class("caption")
        self._rec_banner_sub.add_css_class("dim-label")
        self._rec_banner_sub.set_ellipsize(Pango.EllipsizeMode.END)
        text_box.append(self._rec_banner_title)
        text_box.append(self._rec_banner_sub)
        banner.append(text_box)

        stop_btn = Gtk.Button(label="Detener", valign=Gtk.Align.CENTER)
        stop_btn.add_css_class("destructive-action")
        stop_btn.add_css_class("pill")
        stop_btn.connect("clicked", lambda *_: self._recorder.stop())
        banner.append(stop_btn)

        self._rec_banner = banner
        return banner

    def _build_sliders_strip(self) -> Gtk.Box:
        strip = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=4)
        strip.add_css_class("cc-slider-strip")

        b_row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=10)
        b_row.append(Gtk.Image.new_from_icon_name("display-brightness-symbolic"))
        self._bright_adj = Gtk.Adjustment(value=75, lower=1, upper=100, step_increment=2, page_increment=10)
        b_scale = Gtk.Scale(orientation=Gtk.Orientation.HORIZONTAL, adjustment=self._bright_adj, hexpand=True)
        b_scale.set_draw_value(False)
        self._bright_lbl = Gtk.Label(label="75%")
        self._bright_lbl.add_css_class("value-pill")
        self._bright_adj.connect("value-changed", self._on_bright_changed)
        b_row.append(b_scale)
        b_row.append(self._bright_lbl)
        strip.append(b_row)

        v_row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=10)
        v_row.append(Gtk.Image.new_from_icon_name("audio-volume-high-symbolic"))
        self._vol_adj = Gtk.Adjustment(value=40, lower=0, upper=100, step_increment=2, page_increment=10)
        v_scale = Gtk.Scale(orientation=Gtk.Orientation.HORIZONTAL, adjustment=self._vol_adj, hexpand=True)
        v_scale.set_draw_value(False)
        self._vol_lbl = Gtk.Label(label="40%")
        self._vol_lbl.add_css_class("value-pill")
        self._vol_adj.connect("value-changed", self._on_vol_changed)
        v_row.append(v_scale)
        v_row.append(self._vol_lbl)
        strip.append(v_row)
        return strip

    def _build_center_group(self) -> Gtk.Box:
        group = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=4)
        group.add_css_class("cc-group")
        group.set_vexpand(True)

        # Expanding icon+label tab bar (matching AGS ExpandingIconTabContainer)
        tab_bar = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=2, halign=Gtk.Align.CENTER)
        tab_bar.add_css_class("cc-tab-bar")
        for tab_id, icon, label_txt in CONTROL_TABS:
            btn = Gtk.Button(tooltip_text=label_txt)
            btn.add_css_class("cc-tab-btn")
            hbox = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=0)
            hbox.append(Gtk.Image.new_from_icon_name(icon))
            lbl = Gtk.Label(label=label_txt)
            lbl.set_margin_start(5)
            lbl.add_css_class("caption")
            lbl.add_css_class("cc-text-capsule")
            lbl_rev = Gtk.Revealer()
            lbl_rev.set_transition_type(Gtk.RevealerTransitionType.SLIDE_RIGHT)
            lbl_rev.set_transition_duration(180)
            lbl_rev.set_reveal_child(False)
            lbl_rev.set_child(lbl)
            hbox.append(lbl_rev)
            btn.set_child(hbox)
            btn.connect("clicked", lambda _b, tid=tab_id: self.select_tab(tid))
            self._tab_buttons[tab_id] = btn
            self._tab_labels[tab_id] = lbl_rev
            tab_bar.append(btn)
        group.append(tab_bar)

        # Embedded Stack: Notifications + Pre-warmed OOP SettingsModule Pages
        self._stack = Gtk.Stack()
        self._stack.set_transition_type(Gtk.StackTransitionType.SLIDE_LEFT)
        self._stack.set_transition_duration(220)
        self._stack.set_vhomogeneous(True)
        self._stack.set_hhomogeneous(True)
        self._stack.set_vexpand(True)
        self._stack.set_hexpand(True)
        self._stack.add_named(self._build_notifications_tab(), "notifications")
        group.append(self._stack)

        # Fixed-height footer shared across Notifications + all Settings tabs (prevents vertical jumps)
        self._footer_stack = Gtk.Stack()
        self._footer_stack.set_transition_type(Gtk.StackTransitionType.CROSSFADE)
        self._footer_stack.set_transition_duration(140)
        self._footer_stack.set_vhomogeneous(True)
        self._footer_stack.set_hhomogeneous(True)
        self._footer_stack.set_margin_start(6)
        self._footer_stack.set_margin_end(6)
        self._footer_stack.set_margin_top(4)

        notif_footer = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        self._notif_header_lbl = Gtk.Label(label="Notificaciones", xalign=0, hexpand=True)
        self._notif_header_lbl.add_css_class("dim-label")
        self._notif_header_lbl.add_css_class("caption")
        clear_btn = Gtk.Button(label="Limpiar todo")
        clear_btn.add_css_class("flat")
        clear_btn.connect("clicked", lambda *_: self._clear_notifications())
        notif_footer.append(self._notif_header_lbl)
        notif_footer.append(clear_btn)

        self._module_footer = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        self._footer_title = Gtk.Label(xalign=0, hexpand=True)
        self._footer_title.add_css_class("dim-label")
        self._footer_title.add_css_class("caption")
        self._footer_title.add_css_class("cc-text-capsule-dim")
        self._footer_title.set_halign(Gtk.Align.START)

        refresh_mod_btn = Gtk.Button(icon_name="view-refresh-symbolic", tooltip_text="Actualizar módulo")
        refresh_mod_btn.add_css_class("flat")
        refresh_mod_btn.connect("clicked", lambda *_: self._refresh_active_module())

        open_full_btn = Gtk.Button(label="Abrir en Ajustes")
        open_full_btn.add_css_class("pill")
        open_full_btn.connect("clicked", lambda *_: self._open_full_settings(self._current_tab))

        self._module_footer.append(self._footer_title)
        self._module_footer.append(refresh_mod_btn)
        self._module_footer.append(open_full_btn)

        self._footer_stack.add_named(notif_footer, "notifications")
        self._footer_stack.add_named(self._module_footer, "module")
        group.append(self._footer_stack)
        return group

    def _build_notifications_tab(self) -> Gtk.Box:
        outer = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
        outer.set_margin_top(6)
        outer.set_margin_bottom(4)
        outer.set_margin_start(4)
        outer.set_margin_end(4)

        scroll = Gtk.ScrolledWindow(vexpand=True)
        scroll.set_policy(Gtk.PolicyType.NEVER, Gtk.PolicyType.AUTOMATIC)
        scroll.set_overlay_scrolling(True)
        scroll.set_kinetic_scrolling(False)
        scroll.set_propagate_natural_width(False)
        scroll.set_propagate_natural_height(False)
        self._notif_list_box = _SwipeListBox(orientation=Gtk.Orientation.VERTICAL, spacing=8)
        self._notif_list_box.set_overflow(Gtk.Overflow.HIDDEN)
        scroll.set_child(self._notif_list_box)
        outer.append(scroll)
        return outer

    def _clear_anim_timers(self) -> None:
        for attr in ("_close_timer_id", "_open_timer_id", "_focus_close_timer_id", "_tab_refresh_timer_id"):
            tid = getattr(self, attr)
            if tid is not None:
                try:
                    GLib.source_remove(tid)
                except Exception:
                    pass
                setattr(self, attr, None)

    def open_panel(self, tab: str | None = None, monitor_name: str | None = None) -> None:
        """Unpark pre-mapped surface into overlay corner immediately without recreating swapchain."""
        if self._saturno_editor is not None and self._saturno_editor.is_open:
            self._saturno_editor.close_editor(sync_ags=True)
        if self._carrier_menu is not None and self._carrier_menu.is_dropdown_open:
            self._carrier_menu.close_carrier()
        if self._start_menu is not None and self._start_menu.is_dropdown_open:
            self._start_menu.close_start_menu()
        self._clear_anim_timers()
        self._stop_rec_timer()

        mon: Gdk.Monitor | None = None
        if self._layer_shell is not None:
            mon = self._find_gdk_monitor_by_name(monitor_name) or self._get_focused_gdk_monitor()
            if mon is not None and mon != self._last_applied_mon:
                self._layer_shell.set_monitor(self, mon)
                self._last_applied_mon = mon

        self._is_open = True
        self._last_open_ts = time.monotonic()

        prev_orient = self._last_applied_orient
        self.sync_orientation(mon=mon, force=self._needs_orient_sync)
        orient_changed = self._last_applied_orient != prev_orient
        self._refresh_clock()

        if tab:
            self.select_tab(tab)
        self.refresh_overview(force=False)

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
        else:
            if not self.get_visible():
                self.set_visible(True)
            self.present()
            if orient_changed:
                self.queue_resize()
        damage_liquidglass_bg()
        self._schedule_pointer_refocus(120)

    def present_inline_modal(self, card: Gtk.Widget, max_width: int = 400, compact: bool = False):
        return self._modal_overlay.present_modal(card, max_width=max_width, compact=compact)

    def _on_escape(self) -> None:
        if self._modal_overlay.close_top():
            return
        self.close_panel()

    def close_panel(self) -> None:
        """Park resident Wayland surface off-screen so GPU buffers stay warm with zero idle draw."""
        self._clear_anim_timers()
        self._stop_rec_timer()
        self._modal_overlay.close_all()
        self._is_open = False
        self._last_close_ts = time.monotonic()

        if self._layer_shell is not None:
            self._set_backdrops_active(False)

        if self.resident and self._layer_shell is not None:
            self._apply_parked_geometry(True)
        else:
            if self.get_visible():
                self.set_visible(False)
            if not self.resident:
                app = self.get_application()
                if app is not None:
                    app.quit()
        self._schedule_pointer_refocus(85)

    def toggle_panel(self, tab: str | None = None, monitor_name: str | None = None) -> None:
        now = time.monotonic()
        if (now - self._last_toggle_ts) < 0.075:
            return
        self._last_toggle_ts = now
        if self._is_open and not self._is_parked and self.get_visible():
            if tab and self._resolve_tab_name(tab) != self._current_tab:
                self.select_tab(tab)
                self.refresh_overview(force=False)
                self.present()
            else:
                self.close_panel()
        else:
            self.open_panel(tab, monitor_name)

    def _resolve_tab_name(self, candidate: str | None) -> str:
        if not candidate or candidate.lower() in ("notifications", "notif", "notificaciones"):
            return "notifications"
        mod = self.registry.resolve(candidate)
        if mod and any(tid == mod.meta.id for tid, _, _ in CONTROL_TABS):
            return mod.meta.id
        return "notifications"

    def _ensure_tab_loaded(self, target: str) -> SettingsModule | None:
        """Build & embed a module tab once in Gtk.Stack so tab switching is instant."""
        if target == "notifications":
            return None
        if target in self._embedded_modules:
            return self._embedded_modules[target]
        mod = self.registry.create_fresh(target)
        if mod is None:
            return None
        self._embedded_modules[target] = mod
        page = mod.get_compact_page()
        lock_preferences_page_scroll(page)
        inner_scroll = page.get_first_child()
        if isinstance(inner_scroll, Gtk.ScrolledWindow):
            inner_scroll.set_kinetic_scrolling(False)
        self._stack.add_named(page, target)
        return mod

    def _schedule_tab_prewarm(self) -> None:
        """Stagger pre-loading all 6 control-center menus in RAM while parked off-screen."""
        if self._prewarm_timer_id is not None:
            return
        pending = [tid for tid, _, _ in CONTROL_TABS if tid != "notifications"]

        def _prewarm_next() -> bool:
            self._prewarm_timer_id = None
            while pending and pending[0] in self._embedded_modules:
                pending.pop(0)
            if not pending:
                return False
            tid = pending.pop(0)
            mod = self._ensure_tab_loaded(tid)
            if mod is not None:
                mod.refresh()
                self._tab_last_refresh_ts[tid] = time.monotonic()
            if pending:
                self._prewarm_timer_id = GLib.timeout_add(120, _prewarm_next)
            return False

        self._prewarm_timer_id = GLib.timeout_add(300, _prewarm_next)

    def select_tab(self, tab_id: str) -> None:
        """Switch active tab immediately, deferring backend refreshes past slide animation."""
        target = self._resolve_tab_name(tab_id)
        if self._tab_refresh_timer_id is not None:
            try:
                GLib.source_remove(self._tab_refresh_timer_id)
            except Exception:
                pass
            self._tab_refresh_timer_id = None

        mod = self._ensure_tab_loaded(target)

        tab_order = [tid for tid, _, _ in CONTROL_TABS]
        old_idx = tab_order.index(self._current_tab) if self._current_tab in tab_order else 0
        new_idx = tab_order.index(target) if target in tab_order else 0
        if target != self._current_tab:
            self._stack.set_transition_type(
                Gtk.StackTransitionType.SLIDE_LEFT
                if new_idx > old_idx
                else Gtk.StackTransitionType.SLIDE_RIGHT
            )

        self._current_tab = target
        self._stack.set_visible_child_name(target)

        for tid, btn in self._tab_buttons.items():
            active = tid == target
            if active:
                btn.add_css_class("is-active")
            else:
                btn.remove_css_class("is-active")
            lbl_rev = self._tab_labels.get(tid)
            if lbl_rev is not None:
                lbl_rev.set_reveal_child(active)

        if target == "notifications":
            self._footer_stack.set_visible_child_name("notifications")
            if not self._last_notif_raw:
                self._refresh_notifications_async()
        elif mod is not None:
            self._footer_title.set_text(mod.meta.title)
            self._footer_stack.set_visible_child_name("module")
            now = time.monotonic()
            if (now - self._tab_last_refresh_ts.get(target, 0.0)) >= 6.0:
                self._tab_last_refresh_ts[target] = now
                if self.resident:
                    def _deferred_refresh(m: SettingsModule = mod, t: str = target) -> bool:
                        self._tab_refresh_timer_id = None
                        if self._current_tab == t and not self._is_parked:
                            m.on_activated()
                        return False

                    self._tab_refresh_timer_id = GLib.timeout_add(120, _deferred_refresh)
                else:
                    mod.on_activated()

    def _refresh_active_module(self) -> None:
        mod = self._embedded_modules.get(self._current_tab)
        if mod is not None:
            self._tab_last_refresh_ts[self._current_tab] = time.monotonic()
            mod.refresh()

    def refresh_overview(self, force: bool = False) -> None:
        self._refresh_notifications_async()
        now = time.monotonic()
        if self._overview_inflight:
            return
        if not force and self._last_overview_ts > 0.0 and (now - self._last_overview_ts) < 5.0:
            return
        self._overview_inflight = True
        run_bg_async(self._query_overview, self._apply_overview)

    def _query_overview(self) -> dict:
        uptime_txt = ""
        try:
            secs = int(float(Path("/proc/uptime").read_text().split()[0]))
            h, m = divmod(secs // 60, 60)
            uptime_txt = f"Activo {h}h {m}m" if h else f"Activo {m}m"
        except Exception:
            pass

        bat_txt = ""
        for bat_cap in sorted(Path("/sys/class/power_supply").glob("BAT*/capacity")):
            try:
                pct = bat_cap.read_text(encoding="utf-8").strip()
                if pct.isdigit():
                    bat_txt = f"Batería {pct}%"
                    break
            except Exception:
                pass
        if not bat_txt:
            ok_bat, bat_out, _ = run_cmd(["upower", "-i", "/org/freedesktop/UPower/devices/DisplayDevice"], timeout=2.0)
            if ok_bat:
                pm = re.search(r"percentage:\s*([^\n]+)", bat_out)
                if pm:
                    bat_txt = f"Batería {pm.group(1).strip()}"

        wifi_on: bool | None = None
        bt_on: bool | None = query_bluez_powered()
        for rf_dir in sorted(Path("/sys/class/rfkill").glob("rfkill*")):
            try:
                rtype = (rf_dir / "type").read_text(encoding="utf-8").strip()
                soft = (rf_dir / "soft").read_text(encoding="utf-8").strip()
                hard = (rf_dir / "hard").read_text(encoding="utf-8").strip()
                unblocked = soft == "0" and hard == "0"
                if rtype == "wlan":
                    wifi_on = bool(wifi_on) or unblocked
                elif rtype == "bluetooth" and bt_on is None:
                    bt_on = unblocked
            except Exception:
                pass

        if wifi_on is None:
            ok_w, w_out, _ = run_cmd(["nmcli", "radio", "wifi"], timeout=2.0)
            wifi_on = ok_w and w_out.strip().lower() == "enabled"
        if bt_on is None:
            ok_bt, bt_out, _ = run_cmd(["bluetoothctl", "show"], timeout=2.0)
            bt_on = ok_bt and bool(re.search(r"Powered:\s*yes", bt_out, re.IGNORECASE))

        dark_on = read_colormode()[0] == "dark"
        glass_on = bool(parse_liquidglass_state().get("enabled", False))
        float_on = _is_global_float_enabled()

        bright: int | None = None
        bl_dirs = sorted(
            Path("/sys/class/backlight").glob("*"),
            key=lambda p: (0 if "intel" in p.name else 1, p.name),
        )
        for bl_dir in bl_dirs:
            try:
                cur_b = int((bl_dir / "brightness").read_text(encoding="utf-8").strip())
                max_b = int((bl_dir / "max_brightness").read_text(encoding="utf-8").strip())
                if max_b > 0:
                    bright = max(1, min(100, int(round((cur_b / max_b) * 100))))
                    break
            except Exception:
                pass
        if bright is None:
            bright = 75
            ok_b, out_b, _ = run_cmd(["brightnessctl", "-m"], timeout=2.0)
            if ok_b:
                for part in out_b.split(","):
                    if part.strip().endswith("%"):
                        try:
                            bright = int(part.strip().rstrip("%"))
                        except ValueError:
                            pass
                        break

        if self._cached_vol is not None:
            vol = self._cached_vol
        else:
            vol = 40
            ok_v, out_v, _ = run_cmd(["wpctl", "get-volume", "@DEFAULT_AUDIO_SINK@"], timeout=2.0)
            if ok_v:
                vm = re.search(r"Volume:\s*([0-9]+(?:\.[0-9]+)?)", out_v)
                if vm:
                    vol = max(0, min(100, int(round(float(vm.group(1)) * 100))))

        return {
            "meta": " · ".join(p for p in ("TURING LINUX 1.0.0 SIAN (BETA)", uptime_txt, bat_txt) if p),
            "tiles": {
                "wifi": bool(wifi_on),
                "bluetooth": bool(bt_on),
                "dark": dark_on,
                "glass": glass_on,
                "float": float_on,
            },
            "recording": self._recorder.is_recording(),
            "bright": bright,
            "vol": vol,
        }

    def _apply_overview(self, data: dict | None, err: Exception | None) -> None:
        self._overview_inflight = False
        self._last_overview_ts = time.monotonic()
        if err or not data:
            return
        self._meta_lbl.set_text(data["meta"])
        for k, active in data["tiles"].items():
            self._set_toggle_active(k, active)

        status = self._recorder.get_status()
        if status["state"] == "idle" and data.get("recording"):
            self._on_recorder_state_changed({
                "state": "recording",
                "recording": True,
                "elapsed_sec": 0,
                "mode_summary": "Grabación externa en curso",
                "countdown_remaining": 0,
            })
        elif status["state"] == "idle":
            self._on_recorder_state_changed(status)

        self._updating_sliders = True
        try:
            self._bright_adj.set_value(data["bright"])
            self._bright_lbl.set_text(f"{data['bright']}%")
            self._vol_adj.set_value(data["vol"])
            self._vol_lbl.set_text(f"{data['vol']}%")
        finally:
            self._updating_sliders = False

    def _set_toggle_active(self, key: str, active: bool) -> None:
        btn = self._toggle_buttons.get(key)
        if btn is None:
            return
        if active:
            btn.add_css_class("is-active")
        else:
            btn.remove_css_class("is-active")

    def _refresh_notifications_async(self) -> None:
        if NOTIF_CACHE_FILE.exists():
            try:
                raw = NOTIF_CACHE_FILE.read_text(encoding="utf-8")
                if raw:
                    self._apply_notifications(True, raw, "")
                    return
            except Exception:
                pass
        run_cmd_async(["ags", "-r", "globalThis.turingNotifications?.list()"], self._apply_notifications, timeout=3.0)

    @staticmethod
    def _format_notif_time(ts: object) -> str:
        try:
            unix_ts = int(ts or 0)
            if unix_ts <= 0:
                return "Ahora"
            dt = datetime.fromtimestamp(unix_ts)
            if (datetime.now() - dt).total_seconds() < 60:
                return "Ahora"
            return dt.strftime("%H:%M")
        except Exception:
            return ""

    @staticmethod
    def _resolve_notification_icon_widget(n: dict) -> Gtk.Widget:
        raw_img = str(n.get("image") or "").strip()
        if raw_img.startswith("file://"):
            raw_img = raw_img[7:]
        if raw_img and Path(raw_img).is_file():
            pic = FixedCoverPicture(40, 40, "cc-notif-thumb")
            pic.set_texture_file(raw_img)
            return pic

        display = Gdk.Display.get_default()
        icon_theme = Gtk.IconTheme.get_for_display(display) if display is not None else None
        app_icon = str(n.get("appIcon") or "").strip()
        app_entry = str(n.get("appEntry") or "").strip()
        app_name = str(n.get("appName") or "").strip()

        if app_icon.startswith("/") and Path(app_icon).is_file():
            img = Gtk.Image.new_from_file(app_icon)
            img.set_pixel_size(36)
            img.set_valign(Gtk.Align.CENTER)
            return img

        candidates = []
        for c in (app_icon, app_entry, app_name.lower(), app_name.lower().replace(" ", "-")):
            if c and c not in candidates:
                candidates.append(c)

        for cand in candidates:
            if icon_theme is not None and icon_theme.has_icon(cand):
                img = Gtk.Image.new_from_icon_name(cand)
                img.set_pixel_size(36)
                img.set_valign(Gtk.Align.CENTER)
                return img
            desktop_id = cand if cand.endswith(".desktop") else f"{cand}.desktop"
            try:
                app_info = Gio.DesktopAppInfo.new(desktop_id)
                if app_info is not None and app_info.get_icon() is not None:
                    img = Gtk.Image.new_from_gicon(app_info.get_icon())
                    img.set_pixel_size(36)
                    img.set_valign(Gtk.Align.CENTER)
                    return img
            except Exception:
                pass

        return create_category_badge("preferences-system-notifications-symbolic", "primary", size=36)

    def _apply_notifications(self, ok: bool, out: str, _err: str) -> None:
        if not ok or not out:
            return
        if out == self._last_notif_raw:
            return
        try:
            parsed = json.loads(out)
            if isinstance(parsed, str):
                parsed = json.loads(parsed)
        except Exception:
            return
        self._last_notif_raw = out

        vol_val = parsed.get("volume")
        if isinstance(vol_val, (int, float)) and not isinstance(vol_val, bool):
            cached_v = max(0, min(100, int(round(float(vol_val)))))
            self._cached_vol = cached_v
            if (
                not self._updating_sliders
                and hasattr(self, "_vol_adj")
                and int(round(self._vol_adj.get_value())) != cached_v
            ):
                self._updating_sliders = True
                try:
                    self._vol_adj.set_value(cached_v)
                    self._vol_lbl.set_text(f"{cached_v}%")
                finally:
                    self._updating_sliders = False

        dnd = bool(parsed.get("dnd", False))
        self._set_toggle_active("dnd", dnd)
        items = parsed.get("items", []) or []
        items_key = json.dumps(items, sort_keys=True)
        if items_key == self._last_notif_items_key:
            return
        self._last_notif_items_key = items_key

        for r in self._notif_rows:
            self._notif_list_box.remove(r)
        self._notif_rows.clear()

        self._notif_header_lbl.set_text(f"Notificaciones ({len(items)})")
        if not items:
            empty = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8, valign=Gtk.Align.CENTER, vexpand=True)
            empty.set_margin_top(60)
            ic = Gtk.Image.new_from_icon_name("preferences-system-notifications-symbolic")
            ic.set_pixel_size(42)
            ic.set_opacity(0.45)
            lbl = Gtk.Label(label="Sin notificaciones")
            lbl.add_css_class("dim-label")
            empty.append(ic)
            empty.append(lbl)
            self._notif_list_box.append(empty)
            self._notif_rows.append(empty)
            return

        for n in items:
            nid = n.get("id")
            card = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=10)
            card.add_css_class("cc-notif-card")

            icon_widget = self._resolve_notification_icon_widget(n)
            card.append(icon_widget)

            text_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=2, hexpand=True)
            app_title = (n.get("appName") or n.get("appEntry") or "Sistema").strip() or "Sistema"
            time_str = self._format_notif_time(n.get("time"))
            meta_txt = f"{app_title} · {time_str}" if time_str else app_title
            app_lbl = Gtk.Label(label=meta_txt, xalign=0)
            app_lbl.add_css_class("caption")
            app_lbl.add_css_class("dim-label")
            app_lbl.add_css_class("cc-text-capsule-dim")
            app_lbl.set_halign(Gtk.Align.START)
            app_lbl.set_ellipsize(Pango.EllipsizeMode.END)
            text_box.append(app_lbl)

            sum_txt = (n.get("summary") or "").strip()
            if sum_txt:
                sum_lbl = Gtk.Label(label=sum_txt, xalign=0, wrap=True)
                sum_lbl.add_css_class("heading")
                sum_lbl.add_css_class("cc-text-capsule-multiline")
                sum_lbl.set_halign(Gtk.Align.START)
                text_box.append(sum_lbl)

            body_raw = (n.get("body") or "").strip()
            body_txt = re.sub(r"<[^>]+>", "", body_raw).strip()
            if body_txt:
                body_lbl = Gtk.Label(label=body_txt, xalign=0, wrap=True)
                body_lbl.add_css_class("dim-label")
                body_lbl.add_css_class("cc-text-capsule-multiline")
                body_lbl.set_halign(Gtk.Align.START)
                body_lbl.set_lines(3)
                body_lbl.set_ellipsize(Pango.EllipsizeMode.END)
                text_box.append(body_lbl)

            actions = n.get("actions") or []
            if actions and nid is not None:
                act_box = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=6)
                act_box.set_margin_top(4)
                for act in actions[:3]:
                    aid = str(act.get("id") or "")
                    albl = str(act.get("label") or aid or "Abrir")
                    abtn = Gtk.Button(label=albl)
                    abtn.add_css_class("cc-notif-action-btn")
                    abtn.connect(
                        "clicked",
                        lambda _b, i=nid, a=aid: ags_eval(
                            f"globalThis.turingNotifications?.invoke({int(i)}, {json.dumps(a)})"
                        ),
                    )
                    act_box.append(abtn)
                text_box.append(act_box)

            dismiss_btn = Gtk.Button(icon_name="window-close-symbolic", valign=Gtk.Align.START, tooltip_text="Descartar")
            dismiss_btn.add_css_class("flat")
            dismiss_btn.add_css_class("circular")
            dismiss_btn.connect("clicked", lambda _b, c=card, i=nid: self._slide_out_card(c, i, 420.0))

            card.append(text_box)
            card.append(dismiss_btn)
            self._attach_swipe_dismiss(card, nid)
            self._notif_list_box.append(card)
            self._notif_rows.append(card)

    def _set_card_swipe(self, card: Gtk.Widget, ox: float, opacity: float | None = None) -> None:
        """Translate a card horizontally at render time (never changes its allocated width)."""
        card._swipe_x = float(ox)
        if opacity is not None:
            card.set_opacity(max(0.0, min(1.0, float(opacity))))
        self._notif_list_box.queue_draw()

    def _cancel_card_anim(self, card: Gtk.Widget) -> None:
        aid = getattr(card, "_swipe_anim_id", None)
        if aid is not None:
            try:
                GLib.source_remove(aid)
            except Exception:
                pass
            card._swipe_anim_id = None

    def _animate_card_swipe(
        self,
        card: Gtk.Widget,
        target_x: float,
        target_opacity: float,
        duration_ms: int = 110,
        on_done: Callable[[], None] | None = None,
    ) -> None:
        self._cancel_card_anim(card)
        start_x = float(getattr(card, "_swipe_x", 0.0) or 0.0)
        start_op = float(card.get_opacity())
        t0 = time.monotonic()
        dur = max(0.016, duration_ms / 1000.0)

        def _tick() -> bool:
            t = min(1.0, (time.monotonic() - t0) / dur)
            e = 1.0 - (1.0 - t) ** 3
            self._set_card_swipe(card, start_x + (target_x - start_x) * e, start_op + (target_opacity - start_op) * e)
            if t >= 1.0:
                card._swipe_anim_id = None
                if on_done is not None:
                    on_done()
                return False
            return True

        card._swipe_anim_id = GLib.timeout_add(16, _tick)

    def _slide_out_card(self, card: Gtk.Widget, notif_id: object, target_x: float) -> None:
        if getattr(card, "_dismissing", False):
            return
        card._dismissing = True
        self._animate_card_swipe(
            card, target_x, 0.0, 120,
            lambda: self._remove_notification_card(card, notif_id),
        )

    def _show_notif_empty_state(self) -> None:
        empty = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8, valign=Gtk.Align.CENTER, vexpand=True)
        empty.set_margin_top(60)
        ic = Gtk.Image.new_from_icon_name("preferences-system-notifications-symbolic")
        ic.set_pixel_size(42)
        ic.set_opacity(0.45)
        lbl = Gtk.Label(label="Sin notificaciones")
        lbl.add_css_class("dim-label")
        empty.append(ic)
        empty.append(lbl)
        self._notif_list_box.append(empty)
        self._notif_rows.append(empty)

    def _remove_notification_card(self, card: Gtk.Widget, notif_id: object) -> None:
        if card.get_parent() is self._notif_list_box:
            self._notif_list_box.remove(card)
        if card in self._notif_rows:
            self._notif_rows.remove(card)
        remaining = len(self._notif_rows)
        self._notif_header_lbl.set_text(f"Notificaciones ({remaining})")
        self._last_notif_raw = ""
        self._last_notif_items_key = ""
        if remaining == 0:
            self._show_notif_empty_state()
        self._dismiss_notification(notif_id)

    def _attach_swipe_dismiss(self, card: Gtk.Widget, notif_id: object) -> None:
        card._swipe_x = 0.0
        drag = Gtk.GestureDrag()
        swiping = {"active": False}

        def _on_begin(_g: Gtk.GestureDrag, _x: float, _y: float) -> None:
            if not getattr(card, "_dismissing", False):
                self._cancel_card_anim(card)

        def _on_update(gesture: Gtk.GestureDrag, ox: float, oy: float) -> None:
            if getattr(card, "_dismissing", False):
                return
            if not swiping["active"]:
                if abs(ox) <= 10 and abs(oy) <= 10:
                    return
                if abs(ox) > abs(oy) * 1.25:
                    swiping["active"] = True
                    gesture.set_state(Gtk.EventSequenceState.CLAIMED)
                elif abs(oy) > abs(ox) * 1.25:
                    gesture.set_state(Gtk.EventSequenceState.DENIED)
                    return
            if swiping["active"]:
                shift = max(-380.0, min(380.0, ox))
                self._set_card_swipe(card, shift, max(0.15, 1.0 - abs(ox) / 220.0))

        def _on_end(_g: Gtk.GestureDrag, ox: float, _oy: float) -> None:
            was_swiping = swiping["active"]
            swiping["active"] = False
            if getattr(card, "_dismissing", False):
                return
            if was_swiping and abs(ox) >= 85:
                self._slide_out_card(card, notif_id, 420.0 if ox >= 0 else -420.0)
            elif was_swiping or getattr(card, "_swipe_x", 0.0):
                self._animate_card_swipe(card, 0.0, 1.0, 140)

        def _on_cancel(_g: Gtk.GestureDrag, _seq) -> None:
            swiping["active"] = False
            if not getattr(card, "_dismissing", False):
                self._animate_card_swipe(card, 0.0, 1.0, 140)

        drag.connect("drag-begin", _on_begin)
        drag.connect("drag-update", _on_update)
        drag.connect("drag-end", _on_end)
        drag.connect("cancel", _on_cancel)
        card.add_controller(drag)

    def _dismiss_notification(self, notif_id: object) -> None:
        if notif_id is None:
            return
        ags_eval(f"globalThis.turingNotifications?.dismiss({int(notif_id)})")
        GLib.timeout_add(150, lambda: (self._refresh_notifications_async(), False)[1])

    def _clear_notifications(self) -> None:
        ags_eval("globalThis.turingNotifications?.clear()")
        GLib.timeout_add(150, lambda: (self._refresh_notifications_async(), False)[1])

    def _toggle_wifi(self) -> None:
        cur = self._toggle_buttons["wifi"].has_css_class("is-active")
        run_cmd_async(["nmcli", "radio", "wifi", "off" if cur else "on"], lambda *_: self.refresh_overview(force=True), timeout=6.0)

    def _toggle_bt(self) -> None:
        cur = self._toggle_buttons["bluetooth"].has_css_class("is-active")
        run_cmd_async(["bluetoothctl", "power", "off" if cur else "on"], lambda *_: self.refresh_overview(force=True), timeout=6.0)

    def _toggle_dark(self) -> None:
        mode, transp, scheme = read_colormode()
        next_mode = "light" if mode == "dark" else "dark"
        write_colormode(next_mode, transp, scheme)
        if read_color_source_mode() == "auto_wallpaper":
            img = resolve_mpvpaper_image_path()
            if img:
                run_cmd_async([str(COLORGEN_SH), img, "--apply"], lambda *_: self.refresh_overview(force=True), timeout=20.0)
                return
        run_cmd_async([str(SWITCHCOLOR_SH)], lambda *_: self.refresh_overview(force=True), timeout=15.0)

    def _toggle_glass(self) -> None:
        lg = parse_liquidglass_state()
        if not lg.get("enabled") and int(lg.get("frost", 0)) == 0:
            run_cmd_async([str(FXSET_SH), "glass", "frosted"], lambda *_: self.refresh_overview(force=True), timeout=6.0)
        else:
            run_cmd_async([str(FXSET_SH), "glass", "toggle"], lambda *_: self.refresh_overview(force=True), timeout=6.0)

    def _toggle_float(self) -> None:
        run_cmd_async([str(FLOATSET_SH), "toggle"], lambda *_: self.refresh_overview(force=True), timeout=6.0)

    def _toggle_dnd(self) -> None:
        run_cmd_async(["ags", "-r", "globalThis.turingNotifications?.toggleDnd()"], lambda *_: self._refresh_notifications_async(), timeout=3.0)

    def _on_screenshot_toggle_clicked(self) -> None:
        self._open_screenshot_modal()

    def _open_screenshot_modal(self) -> None:
        settings = load_capture_settings()
        selected = {
            "area": settings.get("screenshot_area", "region"),
            "countdown": int(settings.get("screenshot_countdown", 0)),
        }

        card = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=0)

        header = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=10)
        header.add_css_class("inline-modal-header")
        header.append(create_category_badge("camera-photo-symbolic", "teal", size=34))

        htxt = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=1, valign=Gtk.Align.CENTER)
        htxt.set_hexpand(True)
        htitle = Gtk.Label(label="Tomar captura", xalign=0)
        htitle.add_css_class("heading")
        fmt_label = str(settings.get("screenshot_format", "png")).upper()
        dest_parts = []
        if settings.get("screenshot_copy", True):
            dest_parts.append("Portapapeles")
        if settings.get("screenshot_save", True):
            dest_parts.append("Archivo")
        dest_str = " + ".join(dest_parts) if dest_parts else "Portapapeles"
        hsub = Gtk.Label(label=f"{fmt_label} · {dest_str}", xalign=0)
        hsub.add_css_class("caption")
        hsub.add_css_class("dim-label")
        htxt.append(htitle)
        htxt.append(hsub)
        header.append(htxt)

        close_btn = Gtk.Button(icon_name="window-close-symbolic", valign=Gtk.Align.CENTER, tooltip_text="Cerrar")
        close_btn.add_css_class("flat")
        close_btn.add_css_class("circular")
        header.append(close_btn)
        card.append(header)

        body = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=12)
        body.add_css_class("inline-modal-body")

        def _make_option_group(title: str, key: str, items: list[tuple[object, str, str]]) -> Gtk.Box:
            sec = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6)
            lbl = Gtk.Label(label=title, xalign=0)
            lbl.add_css_class("caption")
            lbl.add_css_class("dim-label")
            sec.append(lbl)

            row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=6)
            row.set_homogeneous(True)
            btns: dict[object, Gtk.Button] = {}

            def _sync() -> None:
                cur = selected[key]
                for val, b in btns.items():
                    if val == cur:
                        b.add_css_class("is-selected")
                    else:
                        b.remove_css_class("is-selected")

            for val, icon_name, btn_label in items:
                btn = Gtk.Button()
                btn.add_css_class("cc-rec-option-btn")
                inner = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=4, halign=Gtk.Align.CENTER)
                ic = Gtk.Image.new_from_icon_name(icon_name)
                ic.set_pixel_size(18)
                tl = Gtk.Label(label=btn_label)
                tl.add_css_class("caption")
                inner.append(ic)
                inner.append(tl)
                btn.set_child(inner)
                btn.connect("clicked", lambda _b, v=val: (selected.__setitem__(key, v), _sync()))
                btns[val] = btn
                row.append(btn)

            _sync()
            sec.append(row)
            return sec

        body.append(
            _make_option_group(
                "Área",
                "area",
                [
                    ("region", "edit-select-all-symbolic", "Región"),
                    ("fullscreen", "video-display-symbolic", "Pantalla"),
                ],
            )
        )

        body.append(
            _make_option_group(
                "Temporizador",
                "countdown",
                [
                    (0, "camera-photo-symbolic", "Ahora"),
                    (3, "alarm-symbolic", "3 s"),
                    (5, "alarm-symbolic", "5 s"),
                ],
            )
        )
        card.append(body)

        footer = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=6)
        footer.add_css_class("inline-modal-footer")

        folder_btn = Gtk.Button(icon_name="folder-pictures-symbolic", tooltip_text="Abrir carpeta de capturas")
        folder_btn.add_css_class("flat")
        folder_btn.add_css_class("circular")

        settings_btn = Gtk.Button(icon_name="preferences-system-symbolic", tooltip_text="Abrir Grabaciones y capturas")
        settings_btn.add_css_class("flat")
        settings_btn.add_css_class("circular")

        spacer = Gtk.Box(hexpand=True)

        cancel_btn = Gtk.Button(label="Cancelar")
        cancel_btn.add_css_class("flat")

        shot_btn = Gtk.Button(label="Capturar")
        shot_btn.add_css_class("suggested-action")
        shot_btn.add_css_class("pill")

        footer.append(folder_btn)
        footer.append(settings_btn)
        footer.append(spacer)
        footer.append(cancel_btn)
        footer.append(shot_btn)
        card.append(footer)

        close_modal = self.present_inline_modal(card, max_width=392, compact=True)
        close_btn.connect("clicked", lambda *_: close_modal())
        cancel_btn.connect("clicked", lambda *_: close_modal())
        folder_btn.connect("clicked", lambda *_: (close_modal(), open_screenshots_folder(), self.close_panel()))
        settings_btn.connect("clicked", lambda *_: (close_modal(), self._open_full_settings("capture")))

        def _on_shoot(*_args) -> None:
            close_modal()
            take_screenshot(
                area=str(selected["area"]),
                countdown=int(selected["countdown"]),
                on_before_capture=self.close_panel,
            )

        shot_btn.connect("clicked", _on_shoot)

    def _on_record_toggle_clicked(self) -> None:
        status = self._recorder.get_status()
        if status["state"] in ("recording", "countdown", "selecting", "stopping") or self._recorder.is_recording():
            self._recorder.stop()
        else:
            self._open_record_modal()

    def _open_record_modal(self) -> None:
        prefs = load_recorder_prefs()
        adv = load_capture_settings()
        initial_profile = adv.get("quality_profile", "medio")
        selected = {
            "profile": initial_profile if initial_profile in QUALITY_PROFILES else "custom",
            "area": prefs.get("area", "fullscreen"),
            "audio": prefs.get("audio", "system"),
        }

        card = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=0)

        header = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=10)
        header.add_css_class("inline-modal-header")
        header.append(create_category_badge("media-record-symbolic", "rose", size=34))

        htxt = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=1, valign=Gtk.Align.CENTER)
        htxt.set_hexpand(True)
        htitle = Gtk.Label(label="Grabar pantalla", xalign=0)
        htitle.add_css_class("heading")
        hsub = Gtk.Label(label="", xalign=0)
        hsub.add_css_class("caption")
        hsub.add_css_class("dim-label")
        htxt.append(htitle)
        htxt.append(hsub)
        header.append(htxt)

        close_btn = Gtk.Button(icon_name="window-close-symbolic", valign=Gtk.Align.CENTER, tooltip_text="Cerrar")
        close_btn.add_css_class("flat")
        close_btn.add_css_class("circular")
        header.append(close_btn)
        card.append(header)

        def _update_estimate() -> None:
            preview_prefs = dict(prefs, area=selected["area"], audio=selected["audio"])
            preview_adv = (
                apply_quality_profile(adv, selected["profile"])
                if selected["profile"] in QUALITY_PROFILES
                else adv
            )
            est = estimate_mb_per_minute(preview_prefs, preview_adv)
            hsub.set_text(f"{est} · {preview_prefs['fps']} FPS")

        body = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=12)
        body.add_css_class("inline-modal-body")

        def _make_option_group(
            title: str,
            key: str,
            items: list[tuple[str, str | None, str]],
        ) -> Gtk.Box:
            sec = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6)
            lbl = Gtk.Label(label=title, xalign=0)
            lbl.add_css_class("caption")
            lbl.add_css_class("dim-label")
            sec.append(lbl)

            row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=6)
            row.set_homogeneous(True)
            btns: dict[str, Gtk.Button] = {}

            def _sync() -> None:
                cur = selected[key]
                for val, b in btns.items():
                    if val == cur:
                        b.add_css_class("is-selected")
                    else:
                        b.remove_css_class("is-selected")

            for val, icon_name, btn_label in items:
                btn = Gtk.Button()
                btn.add_css_class("cc-rec-option-btn")
                inner = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=4, halign=Gtk.Align.CENTER, valign=Gtk.Align.CENTER)
                if icon_name:
                    ic = Gtk.Image.new_from_icon_name(icon_name)
                    ic.set_pixel_size(18)
                    inner.append(ic)
                tl = Gtk.Label(label=btn_label)
                tl.add_css_class("caption")
                inner.append(tl)
                btn.set_child(inner)
                btn.connect("clicked", lambda _b, v=val: (selected.__setitem__(key, v), _sync(), _update_estimate()))
                btns[val] = btn
                row.append(btn)

            _sync()
            sec.append(row)
            return sec

        body.append(
            _make_option_group(
                "Calidad",
                "profile",
                [
                    ("rapido", None, "Rápido"),
                    ("medio", None, "Medio"),
                    ("calidad", None, "Calidad"),
                    ("placebo", None, "Placebo"),
                ],
            )
        )

        body.append(
            _make_option_group(
                "Área",
                "area",
                [
                    ("fullscreen", "video-display-symbolic", "Pantalla"),
                    ("region", "edit-select-all-symbolic", "Región"),
                ],
            )
        )

        body.append(
            _make_option_group(
                "Audio",
                "audio",
                [
                    ("system", "audio-speakers-symbolic", "Sistema"),
                    ("mic", "audio-input-microphone-symbolic", "Micrófono"),
                    ("none", "audio-volume-muted-symbolic", "Silencio"),
                ],
            )
        )
        card.append(body)
        _update_estimate()

        footer = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=6)
        footer.add_css_class("inline-modal-footer")

        folder_btn = Gtk.Button(icon_name="folder-videos-symbolic", tooltip_text="Abrir carpeta de grabaciones")
        folder_btn.add_css_class("flat")
        folder_btn.add_css_class("circular")

        settings_btn = Gtk.Button(icon_name="preferences-system-symbolic", tooltip_text="Opciones avanzadas en Grabaciones y capturas")
        settings_btn.add_css_class("flat")
        settings_btn.add_css_class("circular")

        spacer = Gtk.Box(hexpand=True)

        cancel_btn = Gtk.Button(label="Cancelar")
        cancel_btn.add_css_class("flat")

        start_btn = Gtk.Button(label="Iniciar")
        start_btn.add_css_class("destructive-action")
        start_btn.add_css_class("pill")

        footer.append(folder_btn)
        footer.append(settings_btn)
        footer.append(spacer)
        footer.append(cancel_btn)
        footer.append(start_btn)
        card.append(footer)

        close_modal = self.present_inline_modal(card, max_width=392, compact=True)
        close_btn.connect("clicked", lambda *_: close_modal())
        cancel_btn.connect("clicked", lambda *_: close_modal())
        folder_btn.connect("clicked", lambda *_: (close_modal(), self._recorder.open_recordings_folder(), self.close_panel()))
        settings_btn.connect("clicked", lambda *_: (close_modal(), self._open_full_settings("capture")))

        def _on_start(*_args) -> None:
            close_modal()
            if selected["profile"] in QUALITY_PROFILES:
                save_capture_settings(apply_quality_profile(adv, selected["profile"]))
            self._recorder.start(
                area=selected["area"],
                audio=selected["audio"],
                on_before_capture=self.close_panel,
            )

        start_btn.connect("clicked", _on_start)

    def _stop_rec_timer(self) -> None:
        if self._rec_timer_id is not None:
            try:
                GLib.source_remove(self._rec_timer_id)
            except Exception:
                pass
            self._rec_timer_id = None

    def _tick_recording_timer(self) -> bool:
        status = self._recorder.get_status()
        if status["state"] == "recording":
            dur = format_duration(status.get("elapsed_sec", 0))
            self._rec_banner_title.set_text(f"Grabando pantalla · {dur}")
            return True
        self._rec_timer_id = None
        return False

    def _on_recorder_state_changed(self, status: dict) -> None:
        state = status.get("state", "idle")
        active = state in ("selecting", "countdown", "recording", "stopping")

        btn = self._toggle_buttons.get("record")
        if btn is not None:
            if active:
                btn.add_css_class("is-recording")
                btn.set_icon_name("media-playback-stop-symbolic")
                btn.set_tooltip_text("Detener grabación")
            else:
                btn.remove_css_class("is-recording")
                btn.set_icon_name("media-record-symbolic")
                btn.set_tooltip_text("Grabar pantalla")

        if state == "recording":
            dur = format_duration(status.get("elapsed_sec", 0))
            self._rec_banner_title.set_text(f"Grabando pantalla · {dur}")
            self._rec_banner_sub.set_text(status.get("mode_summary") or "Grabación en curso")
            self._rec_banner.set_visible(True)
            if self._rec_timer_id is None:
                self._rec_timer_id = GLib.timeout_add(1000, self._tick_recording_timer)
        elif state == "countdown":
            rem = int(status.get("countdown_remaining") or 0)
            self._rec_banner_title.set_text(f"Iniciando grabación en {rem} s…")
            self._rec_banner_sub.set_text(status.get("mode_summary") or "")
            self._rec_banner.set_visible(True)
            self._stop_rec_timer()
        elif state == "selecting":
            self._rec_banner_title.set_text("Selecciona un área…")
            self._rec_banner_sub.set_text(status.get("mode_summary") or "")
            self._rec_banner.set_visible(True)
            self._stop_rec_timer()
        elif state == "stopping":
            self._rec_banner_title.set_text("Guardando grabación…")
            self._rec_banner_sub.set_text(status.get("mode_summary") or "")
            self._rec_banner.set_visible(True)
            self._stop_rec_timer()
        else:
            self._rec_banner.set_visible(False)
            self._stop_rec_timer()

    def _on_bright_changed(self, adj: Gtk.Adjustment) -> None:
        val = int(round(adj.get_value()))
        self._bright_lbl.set_text(f"{val}%")
        if self._updating_sliders:
            return
        self._bright_debouncer.call(lambda: run_cmd_async(["brightnessctl", "set", f"{val}%"]))

    def _on_vol_changed(self, adj: Gtk.Adjustment) -> None:
        val = int(round(adj.get_value()))
        self._cached_vol = val
        self._vol_lbl.set_text(f"{val}%")
        if self._updating_sliders:
            return
        self._vol_debouncer.call(lambda: run_cmd_async(["wpctl", "set-volume", "@DEFAULT_AUDIO_SINK@", f"{val}%"]))

    def _open_full_settings(self, tab_id: str | None = None) -> None:
        self.close_panel()
        cmd = saturno_settings_cmd()
        if tab_id and tab_id != "notifications":
            cmd.extend(["--tab", tab_id])
        subprocess.Popen(cmd, env=build_clean_env(), start_new_session=True)

        def _ensure_focus() -> bool:
            def _bring_to_front() -> None:
                ws = hyprctl_json("activeworkspace")
                ws_id = ws.get("id") if isinstance(ws, dict) else None
                cmds = []
                if ws_id is not None:
                    cmds.append(f"dispatch movetoworkspacesilent {ws_id},class:^dev\\.saturno\\.Settings$")
                cmds.append("dispatch focuswindow class:^dev\\.saturno\\.Settings$")
                hyprctl_batch(cmds)

            run_bg_async(_bring_to_front)
            return False

        GLib.timeout_add(180, _ensure_focus)

    def _on_close_request(self, *_args) -> bool:
        if self.resident:
            self.close_panel()
            return True
        self._clear_anim_timers()
        self._stop_rec_timer()
        for bwin in self._backdrop_wins:
            bwin.set_visible(False)
            bwin.destroy()
        self._backdrop_wins.clear()
        if self._prewarm_timer_id is not None:
            try:
                GLib.source_remove(self._prewarm_timer_id)
            except Exception:
                pass
            self._prewarm_timer_id = None
        for mon_attr in ("_pos_monitor", "_notif_monitor"):
            mon_obj = getattr(self, mon_attr, None)
            if mon_obj is not None:
                try:
                    mon_obj.cancel()
                except Exception:
                    pass
                setattr(self, mon_attr, None)
        self._stop_hypr_event_watch()
        self._stop_ipc_socket()
        return False
