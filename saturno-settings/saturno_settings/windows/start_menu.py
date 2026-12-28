"""Resident Windows 11-style GTK4 Start Menu DropdownMenu (namespace='saturno_startmenu')."""

from __future__ import annotations

import getpass
import json
import os
import re
import shlex
import subprocess
import time
import unicodedata
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Any, Callable

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")
from gi.repository import Adw, Gdk, GdkPixbuf, Gio, GLib, Gtk, Pango

from ..core.runner import ags_eval, launch_detached, run_bg_async, run_cmd_async
from ..core.theme_manager import ThemeManager
from ..core.widgets import FixedCoverPicture
from ..modules.color_theme import resolve_mpvpaper_image_path
from ..modules.saturno import read_positions
from .dropdown_menu import DropdownMenu

STATE_DIR = Path.home() / ".local" / "state" / "ags" / "user"
PINNED_JSON = STATE_DIR / "startmenu_pinned.json"
RECENT_JSON = STATE_DIR / "startmenu_recent.json"
STARTMENU_CONFIG_JSON = STATE_DIR / "startmenu_config.json"
NOTIF_CACHE_FILE = (
    Path(os.environ.get("XDG_CACHE_HOME", str(Path.home() / ".cache")))
    / "ags"
    / "user"
    / "turing_notifications.json"
)

STARTMENU_STYLES: tuple[str, ...] = ("win11", "win10", "ubuntu")


def resolve_bar_startmenu_style(bar_id: str | None = None) -> tuple[str, str]:
    """Return (resolved_bar_id, style) from positions.json per-bar startmenu module config."""
    data = read_positions()
    if bar_id and isinstance(data.get(bar_id), dict):
        for m in data[bar_id].get("modules") or []:
            if isinstance(m, dict) and m.get("id") == "startmenu":
                st = str(m.get("style") or "win11").strip().lower()
                return (bar_id, st if st in STARTMENU_STYLES else "win11")
        return (bar_id, read_startmenu_style())

    for bid in (["bar"] + [k for k in data.keys() if k != "bar"]):
        entry = data.get(bid)
        if not isinstance(entry, dict):
            continue
        for m in entry.get("modules") or []:
            if isinstance(m, dict) and m.get("id") == "startmenu":
                st = str(m.get("style") or "win11").strip().lower()
                return (bid, st if st in STARTMENU_STYLES else "win11")
    return ("bar", read_startmenu_style())


def _fetch_hypr_overview_data() -> tuple[int, list[dict[str, Any]], list[dict[str, Any]], dict[int, tuple[int, int, int, int]]]:
    """Fetch (active_ws_id, workspaces, clients, monitors_geom) from Hyprland for Ubuntu overview."""
    active_ws = 1
    workspaces: list[dict[str, Any]] = []
    clients: list[dict[str, Any]] = []
    mon_geom: dict[int, tuple[int, int, int, int]] = {}
    try:
        out = subprocess.check_output(["hyprctl", "activeworkspace", "-j"], timeout=0.5, text=True)
        d = json.loads(out)
        if isinstance(d, dict) and isinstance(d.get("id"), int):
            active_ws = d["id"]
    except Exception:
        pass
    try:
        out = subprocess.check_output(["hyprctl", "monitors", "-j"], timeout=0.5, text=True)
        mons = json.loads(out)
        if isinstance(mons, list):
            for m in mons:
                if not isinstance(m, dict):
                    continue
                mid = int(m.get("id", 0))
                scale = float(m.get("scale", 1.0) or 1.0)
                mw = max(1, int(round(int(m.get("width", 1920)) / scale)))
                mh = max(1, int(round(int(m.get("height", 1080)) / scale)))
                mon_geom[mid] = (int(m.get("x", 0)), int(m.get("y", 0)), mw, mh)
    except Exception:
        pass
    try:
        out = subprocess.check_output(["hyprctl", "workspaces", "-j"], timeout=0.5, text=True)
        ws = json.loads(out)
        if isinstance(ws, list):
            workspaces = [w for w in ws if isinstance(w, dict) and int(w.get("id", 0)) > 0]
            workspaces.sort(key=lambda w: int(w.get("id", 0)))
    except Exception:
        pass
    try:
        out = subprocess.check_output(["hyprctl", "clients", "-j"], timeout=0.6, text=True)
        cl = json.loads(out)
        if isinstance(cl, list):
            clients = [c for c in cl if isinstance(c, dict) and c.get("pid", -1) != -1]
    except Exception:
        pass
    return (active_ws, workspaces, clients, mon_geom)


def read_startmenu_style() -> str:
    try:
        if STARTMENU_CONFIG_JSON.exists():
            data = json.loads(STARTMENU_CONFIG_JSON.read_text(encoding="utf-8"))
            if isinstance(data, dict):
                st = str(data.get("style") or "").strip().lower()
                if st in STARTMENU_STYLES:
                    return st
    except Exception:
        pass
    return "win11"


def write_startmenu_style(style: str) -> str:
    clean = style if style in STARTMENU_STYLES else "win11"
    try:
        STARTMENU_CONFIG_JSON.parent.mkdir(parents=True, exist_ok=True)
        STARTMENU_CONFIG_JSON.write_text(
            json.dumps({"style": clean}, indent=2) + "\n",
            encoding="utf-8",
        )
    except Exception:
        pass
    return clean

DEFAULT_PIN_HINTS = [
    "firefox",
    "kitty",
    "dolphin",
    "code",
    "saturno",
    "packet",
    "steam",
    "heroic",
    "bottles",
    "mpv",
    "haruna",
    "spotify",
    "discord",
    "chrome",
    "chromium",
]

# Core system apps the user explicitly wants visible in Start Menu
CORE_ALLOWED_APP_IDS: set[str] = {
    "kitty.desktop",
    "code.desktop",
    "org.kde.dolphin.desktop",
    "saturno-settings.desktop",
}

# Built-in system/admin/CLI tools to hide from the user-facing Start Menu
HIDDEN_SYSTEM_APP_IDS: set[str] = {
    "foot.desktop",
    "footclient.desktop",
    "foot-server.desktop",
    "htop.desktop",
    "btop.desktop",
    "qt6ct.desktop",
    "qt5ct.desktop",
    "kvantummanager.desktop",
    "blueman-manager.desktop",
    "blueman-adapters.desktop",
    "org.pulseaudio.pavucontrol.desktop",
    "pavucontrol.desktop",
    "gammastep-indicator.desktop",
    "turing-installer.desktop",
    "nixos-manual.desktop",
    "nvidia-settings.desktop",
    "avahi-discover.desktop",
    "bssh.desktop",
    "bvnc.desktop",
    "qv4l2.desktop",
    "qvidcap.desktop",
    "lstopo.desktop",
    "xterm.desktop",
    "uxterm.desktop",
    "fish.desktop",
    "nvim.desktop",
    "vim.desktop",
    "rofi.desktop",
    "rofi-theme-selector.desktop",
    "wofi.desktop",
    "fuzzel.desktop",
    "nwg-look.desktop",
    "lxappearance.desktop",
    "yad-icon-browser.desktop",
}

_USER_FACING_CATEGORIES: set[str] = {
    "Network",
    "WebBrowser",
    "Game",
    "AudioVideo",
    "Audio",
    "Video",
    "Player",
    "Graphics",
    "Office",
    "Development",
    "IDE",
    "Education",
    "Science",
    "Chat",
    "InstantMessaging",
    "Email",
    "Emulator",
    "Photography",
    "Publishing",
    "VectorGraphics",
    "RasterGraphics",
    "3DGraphics",
}

_SYSTEM_ONLY_CATEGORIES: set[str] = {
    "ConsoleOnly",
    "Settings",
    "System",
    "DesktopSettings",
    "HardwareSettings",
    "Monitor",
    "PackageManager",
    "Screensaver",
    "TerminalEmulator",
}

_EXEC_FIELD_RE = re.compile(r"%[fFuUdDnNickvm]")


def _norm(text: str) -> str:
    s = unicodedata.normalize("NFKD", (text or "").lower())
    return "".join(ch for ch in s if not unicodedata.combining(ch))


@dataclass(frozen=True)
class DesktopAppEntry:
    app_id: str
    name: str
    description: str
    keywords: str
    executable: str
    gicon: Gio.Icon | None
    app_info: Gio.DesktopAppInfo | None
    custom_cmd: tuple[str, ...] | None = None
    is_setting: bool = False
    setting_module_id: str | None = None

    @property
    def search_blob(self) -> str:
        return _norm(f"{self.name} {self.description} {self.keywords} {self.executable} {self.app_id}")


def _read_str_list(path: Path) -> list[str]:
    try:
        if path.exists():
            data = json.loads(path.read_text(encoding="utf-8"))
            if isinstance(data, list):
                return [str(x) for x in data if isinstance(x, str) and x.strip()]
    except Exception:
        pass
    return []


def _write_str_list(path: Path, items: list[str]) -> None:
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(items, indent=2, ensure_ascii=False), encoding="utf-8")
    except Exception:
        pass


def _is_user_visible_app(app_id: str, info: Gio.DesktopAppInfo) -> bool:
    """Keep user-installed apps plus core apps (Terminal, VS Code, Dolphin, Ajustes); hide system bloat."""
    low_id = app_id.lower()
    if low_id in CORE_ALLOWED_APP_IDS:
        return True
    if low_id in HIDDEN_SYSTEM_APP_IDS:
        return False

    # Always allow Flatpak apps unless explicitly hidden
    exe = str(info.get_executable() or "").strip().lower()
    filename = str(info.get_filename() or "").lower()
    if exe == "flatpak" or "/flatpak/" in filename:
        return True

    # Hide console-only apps and pure system/settings/terminal utilities
    raw_cats = str(info.get_categories() or "")
    cats = {c.strip() for c in raw_cats.split(";") if c.strip()}
    if "ConsoleOnly" in cats or "DesktopSettings" in cats or "HardwareSettings" in cats:
        return False
    if "TerminalEmulator" in cats or "Screensaver" in cats or "Monitor" in cats:
        return False
    if cats and (cats & _SYSTEM_ONLY_CATEGORIES) and not (cats & _USER_FACING_CATEGORIES):
        return False
    return True


def _collect_desktop_apps() -> list[DesktopAppEntry]:
    """Collect user-installed desktop applications plus Terminal, VS Code, Dolphin and Ajustes."""
    entries: list[DesktopAppEntry] = []
    seen_ids: set[str] = set()
    seen_names: set[str] = set()

    # Always include Saturno Settings as a first-class app entry
    saturno_bin = str(Path.home() / ".local" / "bin" / "saturno-settings")
    entries.append(
        DesktopAppEntry(
            app_id="saturno-settings.desktop",
            name="Ajustes",
            description="Configuración del sistema Turing OS y Saturno",
            keywords="ajustes configuracion settings sistema wifi bluetooth pantalla liquid glass",
            executable="saturno-settings",
            gicon=Gio.ThemedIcon.new("preferences-system-symbolic"),
            app_info=None,
            custom_cmd=(saturno_bin,),
        )
    )
    seen_ids.add("saturno-settings.desktop")
    seen_names.add("ajustes")

    try:
        all_infos = Gio.AppInfo.get_all()
    except Exception:
        all_infos = []

    for info in all_infos:
        if not isinstance(info, Gio.DesktopAppInfo):
            continue
        try:
            if not info.should_show():
                continue
        except Exception:
            continue
        app_id = str(info.get_id() or "").strip()
        name = str(info.get_display_name() or info.get_name() or "").strip()
        if not app_id or not name:
            continue
        if not _is_user_visible_app(app_id, info):
            continue
        low_id = app_id.lower()
        low_name = name.lower()
        if low_id in seen_ids or low_name in seen_names:
            continue
        seen_ids.add(low_id)
        seen_names.add(low_name)

        desc = str(info.get_description() or info.get_generic_name() or "").strip()
        try:
            kw_list = info.get_keywords() or []
            kw = " ".join(str(k) for k in kw_list)
        except Exception:
            kw = ""
        exe = str(info.get_executable() or "").strip()
        try:
            gicon = info.get_icon()
        except Exception:
            gicon = None

        entries.append(
            DesktopAppEntry(
                app_id=app_id,
                name=name,
                description=desc,
                keywords=kw,
                executable=exe,
                gicon=gicon,
                app_info=info,
            )
        )

    entries.sort(key=lambda e: _norm(e.name))
    return entries


def _make_app_icon(gicon: Gio.Icon | None, size: int) -> Gtk.Image:
    if gicon is not None:
        img = Gtk.Image.new_from_gicon(gicon)
    else:
        img = Gtk.Image.new_from_icon_name("application-x-executable-symbolic")
    img.set_pixel_size(size)
    return img


def _launch_entry(entry: DesktopAppEntry) -> bool:
    if entry.custom_cmd:
        return launch_detached(list(entry.custom_cmd))
    if entry.app_info is not None:
        try:
            cmd_line = entry.app_info.get_commandline() or entry.executable
            cleaned = _EXEC_FIELD_RE.sub("", cmd_line).strip()
            parts = shlex.split(cleaned)
            if parts:
                if entry.app_info.get_boolean("Terminal"):
                    parts = ["kitty", "-e", *parts]
                wd = entry.app_info.get_string("Path")
                cwd = wd if (wd and os.path.isdir(wd)) else None
                if launch_detached(parts, cwd=cwd):
                    return True
        except Exception:
            pass
        try:
            disp = Gdk.Display.get_default()
            ctx = disp.get_app_launch_context() if disp else Gio.AppLaunchContext()
            for var in ("LD_PRELOAD", "ADW_DISABLE_PORTAL", "PYTHONPATH", "GI_TYPELIB_PATH"):
                ctx.unsetenv(var)
            entry.app_info.launch([], ctx)
            return True
        except Exception:
            pass
    return False


class StartMenuDropdownWindow(DropdownMenu):
    """Windows 11-style Start Menu resident dropdown with pinned grid, search & power menu."""

    def __init__(
        self,
        app: Adw.Application,
        theme_manager: ThemeManager,
        registry: Any | None = None,
        on_open_settings: Callable[[str | None], None] | None = None,
        layer_shell=None,
    ) -> None:
        self._active_bar_id, self._menu_style = resolve_bar_startmenu_style(None)
        init_align = (
            "fullscreen"
            if self._menu_style == "ubuntu"
            else ("start_corner" if self._menu_style == "win10" else "center")
        )
        super().__init__(
            app=app,
            theme_manager=theme_manager,
            namespace="saturno_startmenu",
            backdrop_namespace="backdrop_startmenu",
            align_mode=init_align,
            resident=True,
            layer_shell=layer_shell,
            unmap_when_closed=True,
        )
        self._registry = registry
        self._on_open_settings = on_open_settings
        self._apps: list[DesktopAppEntry] = []
        self._apps_by_id: dict[str, DesktopAppEntry] = {}
        self._pinned_ids: list[str] = []
        self._recent_ids: list[str] = []
        self._search_results: list[DesktopAppEntry] = []
        self._catalog_sig: tuple[tuple[str, str], ...] = ()
        self._catalog_inflight: bool = False
        self._last_catalog_refresh: float = time.monotonic()
        self._w11_built: bool = False
        self._w10_built: bool = False
        self._ubuntu_built: bool = False
        self._ws_inflight: bool = False
        self._last_ws_refresh: float = 0.0
        self._last_ws_sig: tuple | None = None
        self._wall_tex_cache: tuple[str, int, Gdk.Texture | None] = ("", 0, None)
        self._notif_stat_sig: tuple[int, int] | None = None
        self._notif_monitor: Gio.FileMonitor | None = None
        self._bar_style_overrides: dict[str, tuple[float, str]] = {}
        self._current_page: str = self._home_page_name()

        self.add_css_class("startmenu-dropdown-window")
        self._load_apps_catalog()
        self._build_ui()
        self._ensure_active_style_populated()
        self._apply_style_chrome()
        self.sync_dropdown_orientation(force=True)

        # Start unmapped while keeping widget tree warm in RAM (never leaks onto screen when closed!)
        if self._layer_shell is not None:
            self._apply_parked_geometry(True, hide_immediately=True)
        else:
            self.set_visible(False)

        self.connect("close-request", self._on_close_request)

    def _on_close_request(self, *_args) -> bool:
        if self.resident:
            self.close_start_menu()
            return True
        return False

    def _home_page_name(self) -> str:
        if self._menu_style == "win10":
            return "win10"
        if self._menu_style == "ubuntu":
            return "ubuntu"
        return "pinned"

    def _on_escape(self) -> None:
        if self._search_entry.get_text():
            self._search_entry.set_text("")
            self._search_entry.grab_focus()
            return
        if self._menu_style == "win11" and self._current_page == "all":
            self._switch_page("pinned")
            return
        self.close_start_menu()

    def get_host_bar_pos(self) -> str:
        data = read_positions()
        if self._active_bar_id and isinstance(data.get(self._active_bar_id), dict):
            pos = data[self._active_bar_id].get("pos", "bottom")
            return pos if pos in ("top", "bottom", "left", "right") else "bottom"
        for bid, entry in data.items():
            if not isinstance(entry, dict):
                continue
            for m in entry.get("modules") or []:
                mid = m.get("id") if isinstance(m, dict) else str(m)
                if mid == "startmenu":
                    pos = entry.get("pos", "bottom")
                    return pos if pos in ("top", "bottom", "left", "right") else "bottom"
        pos = data.get("bar", {}).get("pos", "bottom")
        return pos if pos in ("top", "bottom", "left", "right") else "bottom"

    def get_dropdown_size(self, pos: str, mon: Gdk.Monitor | None = None) -> tuple[int, int]:
        mon_w = 1920
        mon_h = 1080
        if mon is not None:
            try:
                geom = mon.get_geometry()
                if geom.width > 0:
                    mon_w = geom.width
                if geom.height > 0:
                    mon_h = geom.height
            except Exception:
                pass
        if self._menu_style == "ubuntu":
            return (mon_w, mon_h)
        if self._menu_style == "win10":
            w = min(710, max(560, mon_w - 100))
            h = min(580, max(460, mon_h - 120))
            return (w, h)
        w = min(640, max(500, mon_w - 120))
        h = min(640, max(480, mon_h - 120))
        return (w, h)

    # ── App catalog, pinned & recent persistence ──

    def _load_apps_catalog(self, precollected: list[DesktopAppEntry] | None = None) -> bool:
        apps = precollected if precollected is not None else _collect_desktop_apps()
        sig = tuple((e.app_id, e.name) for e in apps)
        changed = sig != self._catalog_sig
        self._catalog_sig = sig
        self._apps = apps
        self._apps_by_id = {e.app_id: e for e in self._apps}

        saved_pins = _read_str_list(PINNED_JSON)
        valid_pins = [pid for pid in saved_pins if pid in self._apps_by_id]
        if not valid_pins:
            valid_pins = self._seed_default_pins()
            if valid_pins:
                _write_str_list(PINNED_JSON, valid_pins)
        self._pinned_ids = valid_pins

        saved_recent = _read_str_list(RECENT_JSON)
        self._recent_ids = [rid for rid in saved_recent if rid in self._apps_by_id]
        return changed

    def _seed_default_pins(self) -> list[str]:
        pins: list[str] = []
        bar_pinned = read_positions().get("bar", {}).get("pinned") or []
        hints: list[str] = []
        for item in bar_pinned:
            if isinstance(item, str) and item.strip():
                hints.append(item.strip().lower())
        for h in DEFAULT_PIN_HINTS:
            if h not in hints:
                hints.append(h)

        for hint in hints:
            for entry in self._apps:
                if entry.app_id in pins:
                    continue
                hay = f"{entry.app_id} {entry.executable} {entry.name}".lower()
                if hint in hay:
                    pins.append(entry.app_id)
                    break
            if len(pins) >= 15:
                break

        for entry in self._apps:
            if len(pins) >= 15:
                break
            if entry.app_id not in pins:
                pins.append(entry.app_id)
        return pins

    def _toggle_pin(self, app_id: str) -> None:
        if app_id in self._pinned_ids:
            self._pinned_ids = [x for x in self._pinned_ids if x != app_id]
        else:
            self._pinned_ids.append(app_id)
        _write_str_list(PINNED_JSON, self._pinned_ids)
        self._w11_built = False
        self._w10_built = False
        self._ubuntu_built = False
        self._ensure_active_style_populated()

    def _record_recent(self, app_id: str) -> None:
        if app_id not in self._apps_by_id:
            return
        self._recent_ids = [app_id] + [x for x in self._recent_ids if x != app_id]
        self._recent_ids = self._recent_ids[:12]
        _write_str_list(RECENT_JSON, self._recent_ids)

    # ── UI Construction ──

    def _build_ui(self) -> None:
        self._surface = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=12)
        self._surface.add_css_class("cc-surface")
        self._surface.add_css_class("startmenu-surface")
        self._surface.set_hexpand(True)
        self._surface.set_vexpand(True)

        # 1. Top Search Bar (centered pill in Ubuntu fullscreen, full-width in Win11/Win10)
        self._search_box = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=10)
        self._search_box.add_css_class("startmenu-search-box")

        s_icon = Gtk.Image.new_from_icon_name("system-search-symbolic")
        s_icon.set_pixel_size(16)
        s_icon.add_css_class("dim-label")
        self._search_box.append(s_icon)

        self._search_entry = Gtk.Entry()
        self._search_entry.set_placeholder_text("Buscar aplicaciones y ajustes...")
        self._search_entry.set_hexpand(True)
        self._search_entry.add_css_class("startmenu-search-entry")
        self._search_entry.connect("changed", self._on_search_changed)
        self._search_entry.connect("activate", self._on_search_activate)
        self._search_box.append(self._search_entry)

        self._clear_search_btn = Gtk.Button(icon_name="edit-clear-symbolic", tooltip_text="Limpiar búsqueda")
        self._clear_search_btn.add_css_class("flat")
        self._clear_search_btn.add_css_class("circular")
        self._clear_search_btn.set_visible(False)
        self._clear_search_btn.connect("clicked", lambda *_: (self._search_entry.set_text(""), self._search_entry.grab_focus()))
        self._search_box.append(self._clear_search_btn)

        self._surface.append(self._search_box)

        # 2. Animated Stack: Pinned+Recent | All Apps | Win10 | Ubuntu | Search Results
        # IMPORTANT: non-homogeneous so Ubuntu fullscreen page never inflates Win11/Win10 window size!
        self._stack = Gtk.Stack()
        self._stack.set_transition_type(Gtk.StackTransitionType.SLIDE_LEFT)
        self._stack.set_transition_duration(200)
        self._stack.set_vexpand(True)
        self._stack.set_hexpand(True)
        self._stack.set_vhomogeneous(False)
        self._stack.set_hhomogeneous(False)

        self._stack.add_named(self._build_pinned_page(), "pinned")
        self._stack.add_named(self._build_all_apps_page(), "all")
        self._stack.add_named(self._build_win10_page(), "win10")
        self._stack.add_named(self._build_ubuntu_page(), "ubuntu")
        self._stack.add_named(self._build_search_page(), "search")
        self._surface.append(self._stack)

        # 3. Bottom Windows 11-style Footer Bar (hidden in Win10 & Ubuntu modes)
        self._win11_footer = self._build_footer()
        self._surface.append(self._win11_footer)

        self._dropdown_content_widget = self._surface
        self.set_content(self._surface)

    def _apply_style_chrome(self) -> None:
        is_w10 = self._menu_style == "win10"
        is_ubuntu = self._menu_style == "ubuntu"
        self._align_mode = "fullscreen" if is_ubuntu else ("start_corner" if is_w10 else "center")
        self._win11_footer.set_visible(self._menu_style == "win11")
        if is_w10:
            self._surface.add_css_class("is-win10")
        else:
            self._surface.remove_css_class("is-win10")
        if is_ubuntu:
            self._surface.add_css_class("is-ubuntu")
            self._search_box.set_halign(Gtk.Align.CENTER)
            self._search_box.set_size_request(460, -1)
        else:
            self._surface.remove_css_class("is-ubuntu")
            self._search_box.set_halign(Gtk.Align.FILL)
            self._search_box.set_size_request(-1, -1)
        target = self._home_page_name()
        self._current_page = target
        self._stack.set_transition_type(Gtk.StackTransitionType.NONE)
        self._stack.set_visible_child_name(target)
        self._stack.set_transition_type(Gtk.StackTransitionType.SLIDE_LEFT)

    def _build_ubuntu_page(self) -> Gtk.Box:
        """Fullscreen Ubuntu / GNOME Overview ('Sótano'): Workspaces strip + Paginated Swipeable App Grid."""
        root = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=22)
        root.set_vexpand(True)
        root.set_hexpand(True)
        self._ubuntu_root = root

        # Clicking empty backdrop space inside fullscreen Ubuntu overlay closes it
        bg_click = Gtk.GestureClick()
        bg_click.set_button(1)
        bg_click.connect("released", self._on_ubuntu_bg_clicked)
        root.add_controller(bg_click)

        # 1. Upper strip: Live used Hyprland Workspaces (GNOME Overview style)
        self._ubuntu_ws_row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=18, halign=Gtk.Align.CENTER)
        self._ubuntu_ws_row.add_css_class("startmenu-ubuntu-ws-row")

        ws_scroll = Gtk.ScrolledWindow()
        ws_scroll.set_policy(Gtk.PolicyType.AUTOMATIC, Gtk.PolicyType.NEVER)
        ws_scroll.set_min_content_height(216)
        ws_scroll.set_child(self._ubuntu_ws_row)
        root.append(ws_scroll)

        # 2. Lower 2-pane split: Enlarged Paginated Apps Carousel (LEFT) + Live Notifications Panel (RIGHT)
        body_split = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=28)
        body_split.set_hexpand(True)
        body_split.set_vexpand(True)

        # Left pane: Enlarged Paginated Fixed-Size App Grid
        apps_pane = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=12, hexpand=True, vexpand=True)
        apps_pane.add_css_class("startmenu-ubuntu-apps-pane")

        carousel_outer = Gtk.Box(
            orientation=Gtk.Orientation.HORIZONTAL,
            spacing=12,
            halign=Gtk.Align.FILL,
            valign=Gtk.Align.CENTER,
            hexpand=True,
            vexpand=True,
        )

        self._ubuntu_prev_btn = Gtk.Button(icon_name="go-previous-symbolic", valign=Gtk.Align.CENTER, tooltip_text="Página anterior")
        self._ubuntu_prev_btn.add_css_class("startmenu-ubuntu-nav-btn")
        self._ubuntu_prev_btn.connect("clicked", lambda *_: self._ubuntu_step_page(-1))
        carousel_outer.append(self._ubuntu_prev_btn)

        self._ubuntu_carousel = Adw.Carousel()
        self._ubuntu_carousel.set_interactive(True)
        self._ubuntu_carousel.set_allow_mouse_drag(True)
        self._ubuntu_carousel.set_allow_scroll_wheel(True)
        self._ubuntu_carousel.set_spacing(32)
        self._ubuntu_carousel.set_hexpand(True)
        self._ubuntu_carousel.set_vexpand(True)
        self._ubuntu_carousel.set_size_request(1040, 420)
        carousel_outer.append(self._ubuntu_carousel)

        self._ubuntu_next_btn = Gtk.Button(icon_name="go-next-symbolic", valign=Gtk.Align.CENTER, tooltip_text="Página siguiente")
        self._ubuntu_next_btn.add_css_class("startmenu-ubuntu-nav-btn")
        self._ubuntu_next_btn.connect("clicked", lambda *_: self._ubuntu_step_page(1))
        carousel_outer.append(self._ubuntu_next_btn)

        apps_pane.append(carousel_outer)

        self._ubuntu_dots = Adw.CarouselIndicatorDots(carousel=self._ubuntu_carousel)
        self._ubuntu_dots.add_css_class("startmenu-ubuntu-dots")
        self._ubuntu_dots.set_halign(Gtk.Align.CENTER)
        apps_pane.append(self._ubuntu_dots)

        body_split.append(apps_pane)

        # Right pane: Live Notifications Panel
        notif_panel = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=10)
        notif_panel.add_css_class("startmenu-ubuntu-notif-panel")
        notif_panel.set_size_request(410, -1)
        notif_panel.set_vexpand(True)

        n_hdr = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8, valign=Gtk.Align.CENTER)
        n_ic = Gtk.Image.new_from_icon_name("preferences-system-notifications-symbolic")
        n_ic.set_pixel_size(18)
        n_hdr.append(n_ic)

        n_title = Gtk.Label(label="Notificaciones", xalign=0, hexpand=True)
        n_title.add_css_class("startmenu-section-title")
        n_hdr.append(n_title)

        self._ubuntu_notif_count = Gtk.Label(label="0")
        self._ubuntu_notif_count.add_css_class("startmenu-enter-pill")
        n_hdr.append(self._ubuntu_notif_count)

        self._ubuntu_notif_clear_btn = Gtk.Button(label="Limpiar todo")
        self._ubuntu_notif_clear_btn.add_css_class("startmenu-pill-btn")
        self._ubuntu_notif_clear_btn.connect("clicked", lambda *_: self._clear_ubuntu_notifications())
        n_hdr.append(self._ubuntu_notif_clear_btn)
        notif_panel.append(n_hdr)

        self._ubuntu_notif_list = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
        self._ubuntu_notif_list.set_margin_end(4)

        n_scroll = Gtk.ScrolledWindow()
        n_scroll.set_policy(Gtk.PolicyType.NEVER, Gtk.PolicyType.AUTOMATIC)
        n_scroll.set_vexpand(True)
        n_scroll.set_child(self._ubuntu_notif_list)
        notif_panel.append(n_scroll)

        body_split.append(notif_panel)
        root.append(body_split)

        self._watch_ubuntu_notifications()
        return root

    def _on_ubuntu_bg_clicked(self, gesture: Gtk.GestureClick, _n: int, x: float, y: float) -> None:
        if not self._is_open or self._menu_style != "ubuntu":
            return
        if (time.monotonic() - self._last_open_ts) < 0.15:
            return
        picked = self._ubuntu_root.pick(x, y, Gtk.PickFlags.DEFAULT)
        w = picked
        while w is not None and w is not self._ubuntu_root:
            if isinstance(w, (Gtk.Button, Gtk.Entry, Adw.CarouselIndicatorDots)):
                return
            if (
                w.has_css_class("startmenu-ubuntu-ws-card")
                or w.has_css_class("startmenu-ubuntu-page-grid")
                or w.has_css_class("startmenu-ubuntu-notif-panel")
            ):
                return
            w = w.get_parent()
        self.close_start_menu()

    def _ubuntu_step_page(self, delta: int) -> None:
        n_pages = self._ubuntu_carousel.get_n_pages()
        if n_pages <= 1:
            return
        cur = int(round(self._ubuntu_carousel.get_position()))
        nxt = max(0, min(n_pages - 1, cur + delta))
        if nxt != cur:
            self._ubuntu_carousel.scroll_to(self._ubuntu_carousel.get_nth_page(nxt), True)

    def _build_win10_page(self) -> Gtk.Box:
        """Classic Windows 10 3-pane layout: left icon rail + A-Z app list + Live Tiles grid."""
        root = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=10)
        root.set_vexpand(True)
        root.set_hexpand(True)

        # 1. Left thin icon rail
        rail = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6)
        rail.add_css_class("startmenu-w10-rail")

        user_name = getpass.getuser() or "tur"
        u_btn = Gtk.Button(icon_name="avatar-default-symbolic", tooltip_text=f"{user_name} · Turing OS")
        u_btn.add_css_class("startmenu-w10-rail-btn")
        u_btn.connect("clicked", lambda *_: self._open_settings_module("about"))
        rail.append(u_btn)

        rail_spacer = Gtk.Box(vexpand=True)
        rail.append(rail_spacer)

        f_btn = Gtk.Button(icon_name="system-file-manager-symbolic", tooltip_text="Archivos (Dolphin)")
        f_btn.add_css_class("startmenu-w10-rail-btn")
        f_btn.connect("clicked", lambda *_: (launch_detached(["dolphin"]), self.close_start_menu()))
        rail.append(f_btn)

        s_btn = Gtk.Button(icon_name="preferences-system-symbolic", tooltip_text="Ajustes")
        s_btn.add_css_class("startmenu-w10-rail-btn")
        s_btn.connect("clicked", lambda *_: self._open_settings_module(None))
        rail.append(s_btn)

        root.append(rail)

        # 2. Middle column: Scrollable alphabetical apps list
        list_col = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6)
        list_col.add_css_class("startmenu-w10-list-col")
        list_col.set_size_request(242, -1)

        list_hdr = Gtk.Label(label="Aplicaciones", xalign=0)
        list_hdr.add_css_class("startmenu-section-title")
        list_col.append(list_hdr)

        self._w10_list_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=2)
        self._w10_list_box.set_margin_end(4)

        list_scroll = Gtk.ScrolledWindow()
        list_scroll.set_policy(Gtk.PolicyType.NEVER, Gtk.PolicyType.AUTOMATIC)
        list_scroll.set_vexpand(True)
        list_scroll.set_child(self._w10_list_box)
        list_col.append(list_scroll)
        root.append(list_col)

        # 3. Right column: Windows 10 Live Tiles grid
        tiles_col = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8, hexpand=True)
        tiles_col.add_css_class("startmenu-w10-tiles-col")

        tiles_hdr = Gtk.Label(label="Inicio rápido", xalign=0)
        tiles_hdr.add_css_class("startmenu-section-title")
        tiles_col.append(tiles_hdr)

        self._w10_tiles_flow = Gtk.FlowBox()
        self._w10_tiles_flow.set_selection_mode(Gtk.SelectionMode.NONE)
        self._w10_tiles_flow.set_homogeneous(True)
        self._w10_tiles_flow.set_min_children_per_line(3)
        self._w10_tiles_flow.set_max_children_per_line(3)
        self._w10_tiles_flow.set_row_spacing(8)
        self._w10_tiles_flow.set_column_spacing(8)
        self._w10_tiles_flow.set_valign(Gtk.Align.START)

        tiles_scroll = Gtk.ScrolledWindow()
        tiles_scroll.set_policy(Gtk.PolicyType.NEVER, Gtk.PolicyType.AUTOMATIC)
        tiles_scroll.set_vexpand(True)
        tiles_scroll.set_child(self._w10_tiles_flow)
        tiles_col.append(tiles_scroll)
        root.append(tiles_col)

        return root

    def _build_pinned_page(self) -> Gtk.Box:
        page = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=12)
        page.set_vexpand(True)

        # Pinned header
        pin_hdr = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        pin_lbl = Gtk.Label(label="Fijado", xalign=0, hexpand=True)
        pin_lbl.add_css_class("startmenu-section-title")
        pin_hdr.append(pin_lbl)

        all_btn = Gtk.Button()
        all_btn.add_css_class("startmenu-pill-btn")
        ab_box = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=4)
        ab_box.append(Gtk.Label(label="Todas las apps"))
        ab_box.append(Gtk.Image.new_from_icon_name("go-next-symbolic"))
        all_btn.set_child(ab_box)
        all_btn.connect("clicked", lambda *_: self._switch_page("all"))
        pin_hdr.append(all_btn)
        page.append(pin_hdr)

        # Pinned 5-column grid (scrollable if many pins)
        self._pinned_flow = Gtk.FlowBox()
        self._pinned_flow.set_selection_mode(Gtk.SelectionMode.NONE)
        self._pinned_flow.set_homogeneous(True)
        self._pinned_flow.set_min_children_per_line(5)
        self._pinned_flow.set_max_children_per_line(5)
        self._pinned_flow.set_row_spacing(6)
        self._pinned_flow.set_column_spacing(6)
        self._pinned_flow.set_valign(Gtk.Align.START)

        pin_scroll = Gtk.ScrolledWindow()
        pin_scroll.set_policy(Gtk.PolicyType.NEVER, Gtk.PolicyType.AUTOMATIC)
        pin_scroll.set_vexpand(True)
        pin_scroll.set_child(self._pinned_flow)
        page.append(pin_scroll)

        # Recommended / Recent header
        rec_hdr = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        rec_lbl = Gtk.Label(label="Recomendado", xalign=0, hexpand=True)
        rec_lbl.add_css_class("startmenu-section-title")
        rec_hdr.append(rec_lbl)
        page.append(rec_hdr)

        # 2-column grid for recent/recommended apps
        self._recent_grid = Gtk.Grid(row_spacing=6, column_spacing=8, column_homogeneous=True)
        page.append(self._recent_grid)

        return page

    def _build_all_apps_page(self) -> Gtk.Box:
        page = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=10)
        page.set_vexpand(True)

        hdr = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        lbl = Gtk.Label(label="Todas las aplicaciones", xalign=0, hexpand=True)
        lbl.add_css_class("startmenu-section-title")
        hdr.append(lbl)

        back_btn = Gtk.Button()
        back_btn.add_css_class("startmenu-pill-btn")
        bb_box = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=4)
        bb_box.append(Gtk.Image.new_from_icon_name("go-previous-symbolic"))
        bb_box.append(Gtk.Label(label="Atrás"))
        back_btn.set_child(bb_box)
        back_btn.connect("clicked", lambda *_: self._switch_page("pinned"))
        hdr.append(back_btn)
        page.append(hdr)

        self._all_list_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=3)
        self._all_list_box.set_margin_end(4)

        scroll = Gtk.ScrolledWindow()
        scroll.set_policy(Gtk.PolicyType.NEVER, Gtk.PolicyType.AUTOMATIC)
        scroll.set_vexpand(True)
        scroll.set_child(self._all_list_box)
        page.append(scroll)
        return page

    def _build_search_page(self) -> Gtk.Box:
        page = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
        page.set_vexpand(True)

        self._search_header_lbl = Gtk.Label(label="Resultados", xalign=0)
        self._search_header_lbl.add_css_class("startmenu-section-title")
        page.append(self._search_header_lbl)

        self._search_list_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=4)
        self._search_list_box.set_margin_end(4)

        scroll = Gtk.ScrolledWindow()
        scroll.set_policy(Gtk.PolicyType.NEVER, Gtk.PolicyType.AUTOMATIC)
        scroll.set_vexpand(True)
        scroll.set_child(self._search_list_box)
        page.append(scroll)
        return page

    def _build_footer(self) -> Gtk.Box:
        footer = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        footer.add_css_class("startmenu-footer")

        # User profile button
        user_name = getpass.getuser() or "tur"
        user_btn = Gtk.Button(tooltip_text="Información del sistema")
        user_btn.add_css_class("startmenu-user-btn")
        ub = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8, valign=Gtk.Align.CENTER)
        avatar = Gtk.Box(valign=Gtk.Align.CENTER, halign=Gtk.Align.CENTER)
        avatar.add_css_class("startmenu-avatar")
        av_ic = Gtk.Image.new_from_icon_name("avatar-default-symbolic")
        av_ic.set_pixel_size(16)
        avatar.append(av_ic)
        ub.append(avatar)
        u_lbl = Gtk.Label(label=f"{user_name} · Turing OS", xalign=0)
        u_lbl.add_css_class("startmenu-user-label")
        ub.append(u_lbl)
        user_btn.set_child(ub)
        user_btn.connect("clicked", lambda *_: self._open_settings_module("about"))
        footer.append(user_btn)

        spacer = Gtk.Box(hexpand=True)
        footer.append(spacer)

        # Quick folder & settings buttons
        files_btn = Gtk.Button(icon_name="system-file-manager-symbolic", tooltip_text="Archivos (Dolphin)")
        files_btn.add_css_class("startmenu-footer-icon-btn")
        files_btn.connect("clicked", lambda *_: (launch_detached(["dolphin"]), self.close_start_menu()))
        footer.append(files_btn)

        settings_btn = Gtk.Button(icon_name="preferences-system-symbolic", tooltip_text="Ajustes")
        settings_btn.add_css_class("startmenu-footer-icon-btn")
        settings_btn.connect("clicked", lambda *_: self._open_settings_module(None))
        footer.append(settings_btn)

        return footer

    # ── Widget builders ──

    def _clear_box(self, box: Gtk.Box) -> None:
        child = box.get_first_child()
        while child is not None:
            nxt = child.get_next_sibling()
            box.remove(child)
            child = nxt

    def _clear_flow(self, flow: Gtk.FlowBox) -> None:
        child = flow.get_first_child()
        while child is not None:
            nxt = child.get_next_sibling()
            flow.remove(child)
            child = nxt

    def _clear_grid(self, grid: Gtk.Grid) -> None:
        child = grid.get_first_child()
        while child is not None:
            nxt = child.get_next_sibling()
            grid.remove(child)
            child = nxt

    def _ensure_active_style_populated(self) -> None:
        if self._menu_style == "win10":
            if not self._w10_built:
                self._rebuild_win10_widgets()
                self._w10_built = True
        elif self._menu_style == "ubuntu":
            if not self._ubuntu_built:
                self._rebuild_ubuntu_apps()
                self._ubuntu_built = True
        else:
            if not self._w11_built:
                self._rebuild_win11_widgets()
                self._w11_built = True

    def _rebuild_ubuntu_apps(self) -> None:
        while self._ubuntu_carousel.get_n_pages() > 0:
            self._ubuntu_carousel.remove(self._ubuntu_carousel.get_nth_page(0))

        cols = 5
        rows = 2
        per_page = cols * rows
        total = max(1, len(self._apps))
        n_pages = (total + per_page - 1) // per_page

        for page_idx in range(n_pages):
            chunk = self._apps[page_idx * per_page : (page_idx + 1) * per_page]
            grid = Gtk.Grid(
                row_spacing=22,
                column_spacing=22,
                row_homogeneous=True,
                column_homogeneous=True,
                halign=Gtk.Align.CENTER,
                valign=Gtk.Align.CENTER,
            )
            grid.add_css_class("startmenu-ubuntu-page-grid")

            for slot in range(per_page):
                r, c = divmod(slot, cols)
                if slot < len(chunk):
                    entry = chunk[slot]
                    cell = Gtk.Button(tooltip_text=entry.description or entry.name)
                    cell.add_css_class("startmenu-ubuntu-app-tile")
                    cell.set_size_request(190, 170)
                    vbox = Gtk.Box(
                        orientation=Gtk.Orientation.VERTICAL,
                        spacing=12,
                        halign=Gtk.Align.CENTER,
                        valign=Gtk.Align.CENTER,
                    )
                    vbox.append(_make_app_icon(entry.gicon, 68))
                    lbl = Gtk.Label(label=entry.name)
                    lbl.add_css_class("startmenu-ubuntu-app-label")
                    lbl.set_justify(Gtk.Justification.CENTER)
                    lbl.set_lines(2)
                    lbl.set_wrap(True)
                    lbl.set_wrap_mode(Pango.WrapMode.WORD_CHAR)
                    lbl.set_ellipsize(Pango.EllipsizeMode.END)
                    lbl.set_max_width_chars(15)
                    vbox.append(lbl)
                    cell.set_child(vbox)
                    cell.connect("clicked", lambda _b, e=entry: self._activate_entry(e))
                    grid.attach(cell, c, r, 1, 1)
                else:
                    # Invisible fixed-size spacer so every cell keeps identical size across pages
                    spacer = Gtk.Box()
                    spacer.set_size_request(190, 170)
                    grid.attach(spacer, c, r, 1, 1)

            page_wrap = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, halign=Gtk.Align.CENTER, valign=Gtk.Align.CENTER)
            page_wrap.set_hexpand(True)
            page_wrap.set_vexpand(True)
            page_wrap.append(grid)
            self._ubuntu_carousel.append(page_wrap)

        multi = n_pages > 1
        self._ubuntu_prev_btn.set_visible(multi)
        self._ubuntu_next_btn.set_visible(multi)
        self._ubuntu_dots.set_visible(multi)

    def _get_wallpaper_thumb_texture(self) -> Gdk.Texture | None:
        try:
            path = resolve_mpvpaper_image_path()
            if not path or not os.path.isfile(path):
                return None
            mtime = os.stat(path).st_mtime_ns
            if self._wall_tex_cache[0] == path and self._wall_tex_cache[1] == mtime:
                return self._wall_tex_cache[2]
            pb = GdkPixbuf.Pixbuf.new_from_file_at_scale(path, 256, 144, False)
            tex = Gdk.Texture.new_for_pixbuf(pb) if pb is not None else None
            self._wall_tex_cache = (path, mtime, tex)
            return tex
        except Exception:
            return None

    def _resolve_client_icon(self, cls: str, initial_cls: str) -> Gtk.Image:
        low_c = (cls or "").strip().lower()
        low_i = (initial_cls or "").strip().lower()
        for entry in self._apps:
            eid = entry.app_id.lower()
            exe = entry.executable.lower()
            ename = entry.name.lower()
            if low_c and (low_c in eid or low_c == exe or low_c == ename):
                return _make_app_icon(entry.gicon, 20)
            if low_i and (low_i in eid or low_i == exe or low_i == ename):
                return _make_app_icon(entry.gicon, 20)
        icon_name = low_c or low_i or "application-x-executable-symbolic"
        img = Gtk.Image.new_from_icon_name(icon_name)
        img.set_pixel_size(20)
        return img

    def _refresh_ubuntu_workspaces_async(self, force: bool = False) -> None:
        if self._ws_inflight:
            return
        now = time.monotonic()
        if not force and self._last_ws_refresh > 0.0 and (now - self._last_ws_refresh) < 0.8:
            return
        self._ws_inflight = True
        self._last_ws_refresh = now

        def _done(res, err) -> None:
            self._ws_inflight = False
            if err or res is None:
                return
            active_ws, workspaces, clients, mon_geom = res
            wall_path = resolve_mpvpaper_image_path() or ""
            sig = (
                active_ws,
                wall_path,
                tuple(int(w.get("id", 0)) for w in workspaces),
                tuple(
                    (
                        str(c.get("address")),
                        int((c.get("workspace") or {}).get("id", 0)),
                        tuple(c.get("at") or (0, 0)),
                        tuple(c.get("size") or (0, 0)),
                        bool(c.get("floating", False)),
                        int(c.get("focusHistoryID", 99)),
                        str(c.get("class") or ""),
                    )
                    for c in clients
                ),
            )
            if sig == self._last_ws_sig:
                return
            self._last_ws_sig = sig
            self._rebuild_ubuntu_workspaces(active_ws, workspaces, clients, mon_geom)

        run_bg_async(_fetch_hypr_overview_data, _done)

    def _rebuild_ubuntu_workspaces(
        self,
        active_ws: int,
        workspaces: list[dict[str, Any]],
        clients: list[dict[str, Any]],
        mon_geom: dict[int, tuple[int, int, int, int]],
    ) -> None:
        self._clear_box(self._ubuntu_ws_row)
        wall_tex = self._get_wallpaper_thumb_texture()
        prev_w, prev_h = 256, 144

        by_ws: dict[int, list[dict[str, Any]]] = {}
        for c in clients:
            wid = int((c.get("workspace") or {}).get("id", 0))
            if wid > 0 and not c.get("hidden", False):
                by_ws.setdefault(wid, []).append(c)

        ws_ids = sorted({active_ws} | {int(w.get("id", 0)) for w in workspaces if int(w.get("id", 0)) > 0})
        for wid in ws_ids:
            ws_clients = by_ws.get(wid, [])
            # Draw tiled first, floating on top; older focus underneath, newest focus on top
            ws_clients.sort(key=lambda c: (1 if c.get("floating") else 0, -int(c.get("focusHistoryID", 99))))

            card_col = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6, valign=Gtk.Align.START)
            card_col.add_css_class("startmenu-ubuntu-ws-wrap")

            # Outer bordered container (keeps rounded border crisp and unclipped!)
            border_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
            border_box.add_css_class("startmenu-ubuntu-ws-card")
            if wid == active_ws:
                border_box.add_css_class("is-active")

            frame = Gtk.Overlay()
            frame.add_css_class("startmenu-ubuntu-ws-inner")
            frame.set_size_request(prev_w, prev_h)
            frame.set_overflow(Gtk.Overflow.HIDDEN)

            # 1. Miniature desktop canvas: wallpaper background + proportional live windows on top
            canvas = Gtk.Fixed()
            canvas.set_size_request(prev_w, prev_h)

            bg_btn = Gtk.Button(tooltip_text=f"Ir a Escritorio {wid}")
            bg_btn.add_css_class("startmenu-ubuntu-ws-bg-btn")
            bg_btn.set_size_request(prev_w, prev_h)
            if wall_tex is not None:
                pic = FixedCoverPicture(prev_w, prev_h)
                pic.set_texture(wall_tex)
                bg_btn.set_child(pic)
            bg_btn.connect(
                "clicked",
                lambda _b, target_ws=wid: (self.close_start_menu(), run_cmd_async(["hyprctl", "dispatch", "workspace", str(target_ws)])),
            )
            canvas.put(bg_btn, 0, 0)

            # 2. Proportional live miniature windows laid out at exact Hyprland coordinates
            for c in ws_clients:
                mid = int(c.get("monitor", 0))
                mx0, my0, mw0, mh0 = mon_geom.get(mid, (0, 0, 1920, 1080))
                at = c.get("at") or [0, 0]
                sz = c.get("size") or [640, 480]
                rx = (float(at[0]) - mx0) / float(max(1, mw0))
                ry = (float(at[1]) - my0) / float(max(1, mh0))
                rw = float(sz[0]) / float(max(1, mw0))
                rh = float(sz[1]) / float(max(1, mh0))

                wx = max(4, min(prev_w - 30, int(round(rx * prev_w)) + 3))
                wy = max(4, min(prev_h - 24, int(round(ry * prev_h)) + 3))
                ww = max(26, min(prev_w - wx - 4, int(round(rw * prev_w)) - 6))
                wh = max(20, min(prev_h - wy - 4, int(round(rh * prev_h)) - 6))

                addr = str(c.get("address") or "")
                cls = str(c.get("class") or "")
                icls = str(c.get("initialClass") or "")
                title = str(c.get("title") or cls or "Ventana").strip()

                mwin = Gtk.Button(tooltip_text=title)
                mwin.add_css_class("startmenu-ubuntu-mini-win")
                if c.get("floating"):
                    mwin.add_css_class("is-floating")
                mwin.set_size_request(ww, wh)

                mw_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, hexpand=True, vexpand=True)
                tbar = Gtk.Box()
                tbar.add_css_class("startmenu-ubuntu-mini-titlebar")
                mw_box.append(tbar)

                body = Gtk.Box(
                    orientation=Gtk.Orientation.VERTICAL,
                    spacing=2,
                    halign=Gtk.Align.CENTER,
                    valign=Gtk.Align.CENTER,
                    vexpand=True,
                    hexpand=True,
                )
                ic = self._resolve_client_icon(cls, icls)
                if ww < 44 or wh < 34:
                    ic.set_pixel_size(14)
                body.append(ic)
                if ww >= 86 and wh >= 54:
                    mlbl = Gtk.Label(label=cls or title)
                    mlbl.add_css_class("startmenu-ubuntu-mini-label")
                    mlbl.set_ellipsize(Pango.EllipsizeMode.END)
                    mlbl.set_max_width_chars(12)
                    body.append(mlbl)
                mw_box.append(body)
                mwin.set_child(mw_box)

                mwin.connect(
                    "clicked",
                    lambda _b, a=addr, tw=wid: (
                        self.close_start_menu(),
                        run_cmd_async(["hyprctl", "dispatch", "focuswindow", f"address:{a}"])
                        if a
                        else run_cmd_async(["hyprctl", "dispatch", "workspace", str(tw)]),
                    ),
                )
                canvas.put(mwin, wx, wy)

            frame.set_child(canvas)

            # 3. Subtle floating workspace number badge in bottom-left corner
            badge = Gtk.Label(label=f"Escritorio {wid}")
            badge.add_css_class("startmenu-ubuntu-ws-badge")
            if wid == active_ws:
                badge.add_css_class("is-active")
            badge.set_halign(Gtk.Align.START)
            badge.set_valign(Gtk.Align.END)
            badge.set_margin_start(8)
            badge.set_margin_bottom(7)
            badge.set_can_target(False)
            frame.add_overlay(badge)

            border_box.append(frame)
            card_col.append(border_box)

            # 4. Active / running apps strip directly beneath each workspace preview
            apps_strip = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=6, halign=Gtk.Align.CENTER)
            apps_strip.add_css_class("startmenu-ubuntu-ws-apps")
            if not ws_clients:
                empty_lbl = Gtk.Label(label="Sin apps abiertas")
                empty_lbl.add_css_class("startmenu-ubuntu-ws-apps-empty")
                apps_strip.append(empty_lbl)
            else:
                for c in ws_clients[:4]:
                    addr = str(c.get("address") or "")
                    cls = str(c.get("class") or "")
                    icls = str(c.get("initialClass") or "")
                    title = str(c.get("title") or cls or "App").strip()
                    pill = Gtk.Button(tooltip_text=title)
                    pill.add_css_class("startmenu-ubuntu-running-pill")
                    pb = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=5, valign=Gtk.Align.CENTER)
                    pic_ic = self._resolve_client_icon(cls, icls)
                    pic_ic.set_pixel_size(15)
                    pb.append(pic_ic)
                    if len(ws_clients) <= 2:
                        pl = Gtk.Label(label=(cls or title))
                        pl.set_ellipsize(Pango.EllipsizeMode.END)
                        pl.set_max_width_chars(10)
                        pb.append(pl)
                    pill.set_child(pb)
                    pill.connect(
                        "clicked",
                        lambda _b, a=addr, tw=wid: (
                            self.close_start_menu(),
                            run_cmd_async(["hyprctl", "dispatch", "focuswindow", f"address:{a}"])
                            if a
                            else run_cmd_async(["hyprctl", "dispatch", "workspace", str(tw)]),
                        ),
                    )
                    apps_strip.append(pill)
                if len(ws_clients) > 4:
                    more_lbl = Gtk.Label(label=f"+{len(ws_clients) - 4}")
                    more_lbl.add_css_class("startmenu-enter-pill")
                    apps_strip.append(more_lbl)
            card_col.append(apps_strip)

            self._ubuntu_ws_row.append(card_col)

        # "+ Nuevo" workspace preview card
        new_wrap = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6, valign=Gtk.Align.START)
        new_btn = Gtk.Button(tooltip_text="Abrir nuevo escritorio vacío")
        new_btn.add_css_class("startmenu-ubuntu-ws-new")
        new_btn.set_size_request(132, prev_h + 4)
        nb = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6, halign=Gtk.Align.CENTER, valign=Gtk.Align.CENTER)
        nic = Gtk.Image.new_from_icon_name("list-add-symbolic")
        nic.set_pixel_size(24)
        nb.append(nic)
        nb.append(Gtk.Label(label="Nuevo"))
        new_btn.set_child(nb)
        new_btn.connect(
            "clicked",
            lambda *_: (self.close_start_menu(), run_cmd_async(["hyprctl", "dispatch", "workspace", "empty"])),
        )
        new_wrap.append(new_btn)
        self._ubuntu_ws_row.append(new_wrap)

    def _rebuild_win11_widgets(self) -> None:
        self._clear_flow(self._pinned_flow)
        for app_id in self._pinned_ids:
            entry = self._apps_by_id.get(app_id)
            if entry is not None:
                self._pinned_flow.append(self._make_pinned_tile(entry))
        self._rebuild_recent_only()
        self._clear_box(self._all_list_box)
        current_letter = ""
        for entry in self._apps:
            ch = _norm(entry.name)[:1].upper()
            letter = ch if ch.isalpha() else "#"
            if letter != current_letter:
                current_letter = letter
                l_lbl = Gtk.Label(label=letter, xalign=0)
                l_lbl.add_css_class("startmenu-letter-hdr")
                self._all_list_box.append(l_lbl)
            self._all_list_box.append(self._make_list_row(entry, show_pin=True))

    def _rebuild_win10_widgets(self) -> None:
        self._clear_flow(self._w10_tiles_flow)
        for app_id in self._pinned_ids:
            entry = self._apps_by_id.get(app_id)
            if entry is not None:
                self._w10_tiles_flow.append(self._make_win10_tile(entry))
        self._clear_box(self._w10_list_box)
        current_letter = ""
        for entry in self._apps:
            ch = _norm(entry.name)[:1].upper()
            letter = ch if ch.isalpha() else "#"
            if letter != current_letter:
                current_letter = letter
                l_lbl_w10 = Gtk.Label(label=letter, xalign=0)
                l_lbl_w10.add_css_class("startmenu-letter-hdr")
                self._w10_list_box.append(l_lbl_w10)
            self._w10_list_box.append(self._make_list_row(entry, show_pin=True, compact=True))

    def _rebuild_recent_only(self) -> None:
        self._clear_grid(self._recent_grid)
        rec_entries: list[DesktopAppEntry] = []
        for rid in self._recent_ids:
            e = self._apps_by_id.get(rid)
            if e is not None:
                rec_entries.append(e)
            if len(rec_entries) >= 6:
                break

        if len(rec_entries) < 6:
            used = {e.app_id for e in rec_entries}
            for e in self._apps:
                if e.app_id not in used and e.app_id not in self._pinned_ids:
                    rec_entries.append(e)
                    used.add(e.app_id)
                if len(rec_entries) >= 6:
                    break
        if len(rec_entries) < 6:
            used = {e.app_id for e in rec_entries}
            for e in self._apps:
                if e.app_id not in used:
                    rec_entries.append(e)
                    used.add(e.app_id)
                if len(rec_entries) >= 6:
                    break

        for idx, entry in enumerate(rec_entries[:6]):
            card = self._make_recent_item(entry, is_recent=(entry.app_id in self._recent_ids))
            self._recent_grid.attach(card, idx % 2, idx // 2, 1, 1)

    def _make_pinned_tile(self, entry: DesktopAppEntry) -> Gtk.Button:
        btn = Gtk.Button(tooltip_text=entry.description or entry.name)
        btn.add_css_class("startmenu-app-tile")

        vbox = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6, halign=Gtk.Align.CENTER, valign=Gtk.Align.CENTER)
        vbox.append(_make_app_icon(entry.gicon, 36))

        lbl = Gtk.Label(label=entry.name)
        lbl.add_css_class("startmenu-app-label")
        lbl.set_justify(Gtk.Justification.CENTER)
        lbl.set_lines(2)
        lbl.set_wrap(True)
        lbl.set_wrap_mode(Pango.WrapMode.WORD_CHAR)
        lbl.set_ellipsize(Pango.EllipsizeMode.END)
        lbl.set_max_width_chars(12)
        vbox.append(lbl)
        btn.set_child(vbox)

        btn.connect("clicked", lambda _b, e=entry: self._activate_entry(e))

        # Right-click unpins from Start Menu
        rc = Gtk.GestureClick()
        rc.set_button(3)
        rc.connect("pressed", lambda _g, _n, _x, _y, aid=entry.app_id: self._toggle_pin(aid))
        btn.add_controller(rc)
        return btn

    def _make_recent_item(self, entry: DesktopAppEntry, is_recent: bool = False) -> Gtk.Button:
        btn = Gtk.Button(tooltip_text=entry.description or entry.name)
        btn.add_css_class("startmenu-recent-item")

        hbox = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=10, valign=Gtk.Align.CENTER)
        hbox.append(_make_app_icon(entry.gicon, 28))

        tcol = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=1, valign=Gtk.Align.CENTER, hexpand=True)
        t_lbl = Gtk.Label(label=entry.name, xalign=0)
        t_lbl.add_css_class("startmenu-row-title")
        t_lbl.set_ellipsize(Pango.EllipsizeMode.END)
        tcol.append(t_lbl)

        sub_txt = "Usada recientemente" if is_recent else (entry.description or "Aplicación instalada")
        s_lbl = Gtk.Label(label=sub_txt, xalign=0)
        s_lbl.add_css_class("startmenu-row-sub")
        s_lbl.set_ellipsize(Pango.EllipsizeMode.END)
        tcol.append(s_lbl)

        hbox.append(tcol)
        btn.set_child(hbox)
        btn.connect("clicked", lambda _b, e=entry: self._activate_entry(e))
        return btn

    def _make_win10_tile(self, entry: DesktopAppEntry) -> Gtk.Button:
        btn = Gtk.Button(tooltip_text=f"{entry.name} (clic derecho para desfijar)")
        btn.add_css_class("startmenu-w10-tile")

        vbox = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6, vexpand=True, hexpand=True)
        icon_wrap = Gtk.Box(halign=Gtk.Align.CENTER, valign=Gtk.Align.CENTER, vexpand=True)
        icon_wrap.append(_make_app_icon(entry.gicon, 34))
        vbox.append(icon_wrap)

        lbl = Gtk.Label(label=entry.name, xalign=0)
        lbl.add_css_class("startmenu-w10-tile-label")
        lbl.set_ellipsize(Pango.EllipsizeMode.END)
        lbl.set_max_width_chars(13)
        vbox.append(lbl)
        btn.set_child(vbox)

        btn.connect("clicked", lambda _b, e=entry: self._activate_entry(e))

        rc = Gtk.GestureClick()
        rc.set_button(3)
        rc.connect("pressed", lambda _g, _n, _x, _y, aid=entry.app_id: self._toggle_pin(aid))
        btn.add_controller(rc)
        return btn

    def _make_list_row(
        self,
        entry: DesktopAppEntry,
        show_pin: bool = False,
        is_first_result: bool = False,
        compact: bool = False,
    ) -> Gtk.Box:
        outer = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=4 if compact else 6)

        btn = Gtk.Button(hexpand=True)
        btn.add_css_class("startmenu-list-row")
        if compact:
            btn.add_css_class("is-compact")
        if is_first_result:
            btn.add_css_class("is-top-result")

        hbox = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8 if compact else 10, valign=Gtk.Align.CENTER)
        hbox.append(_make_app_icon(entry.gicon, 22 if compact else 26))

        tcol = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=1, valign=Gtk.Align.CENTER, hexpand=True)
        t_lbl = Gtk.Label(label=entry.name, xalign=0)
        t_lbl.add_css_class("startmenu-row-title")
        t_lbl.set_ellipsize(Pango.EllipsizeMode.END)
        tcol.append(t_lbl)

        if entry.description and not compact:
            s_lbl = Gtk.Label(label=entry.description, xalign=0)
            s_lbl.add_css_class("startmenu-row-sub")
            s_lbl.set_ellipsize(Pango.EllipsizeMode.END)
            tcol.append(s_lbl)

        hbox.append(tcol)

        if is_first_result:
            hint = Gtk.Label(label="Enter")
            hint.add_css_class("startmenu-enter-pill")
            hbox.append(hint)
        elif entry.is_setting:
            badge = Gtk.Label(label="Ajuste")
            badge.add_css_class("startmenu-enter-pill")
            hbox.append(badge)

        btn.set_child(hbox)
        btn.connect("clicked", lambda _b, e=entry: self._activate_entry(e))
        outer.append(btn)

        if show_pin and not entry.is_setting:
            pinned = entry.app_id in self._pinned_ids
            pbtn = Gtk.Button(
                icon_name="view-pin-symbolic",
                tooltip_text="Desfijar de Inicio" if pinned else "Fijar en Inicio",
                valign=Gtk.Align.CENTER,
            )
            pbtn.add_css_class("startmenu-pin-btn")
            if pinned:
                pbtn.add_css_class("is-pinned")
            pbtn.connect("clicked", lambda _b, aid=entry.app_id: self._toggle_pin(aid))
            outer.append(pbtn)

        return outer

    # ── Navigation, Search & Activation ──

    def _switch_page(self, page: str) -> None:
        if page == self._current_page:
            return
        if page == "all":
            self._stack.set_transition_type(Gtk.StackTransitionType.SLIDE_LEFT)
        elif page == "pinned":
            self._stack.set_transition_type(Gtk.StackTransitionType.SLIDE_RIGHT)
        else:
            self._stack.set_transition_type(Gtk.StackTransitionType.CROSSFADE)
        self._current_page = page
        self._stack.set_visible_child_name(page)

    def _on_search_changed(self, entry: Gtk.Entry) -> None:
        raw = entry.get_text().strip()
        self._clear_search_btn.set_visible(bool(raw))
        if not raw:
            self._search_results = []
            self._switch_page(self._home_page_name())
            return

        q = _norm(raw)
        scored: list[tuple[int, str, DesktopAppEntry]] = []

        for app_entry in self._apps:
            name_n = _norm(app_entry.name)
            exe_n = _norm(app_entry.executable)
            blob = app_entry.search_blob
            if name_n.startswith(q):
                score = 0
            elif exe_n.startswith(q):
                score = 1
            elif q in name_n:
                score = 2
            elif q in blob:
                score = 3
            else:
                continue
            if app_entry.app_id in self._pinned_ids:
                score -= 0
            scored.append((score, name_n, app_entry))

        # Also include Saturno Settings module matches (like Windows Start finding Settings!)
        if self._registry is not None:
            try:
                for mod in self._registry.list_modules():
                    m_title = str(mod.meta.title or "")
                    m_sub = str(mod.meta.subtitle or "")
                    m_aliases = " ".join(mod.meta.aliases or ())
                    m_blob = _norm(f"{m_title} {m_sub} {m_aliases} {mod.meta.id}")
                    if q in m_blob:
                        se = DesktopAppEntry(
                            app_id=f"saturno-module:{mod.meta.id}",
                            name=m_title,
                            description=m_sub or "Módulo de Saturno Settings",
                            keywords=m_aliases,
                            executable="saturno-settings",
                            gicon=Gio.ThemedIcon.new(mod.meta.icon or "preferences-system-symbolic"),
                            app_info=None,
                            is_setting=True,
                            setting_module_id=mod.meta.id,
                        )
                        scored.append((4, _norm(m_title), se))
            except Exception:
                pass

        scored.sort(key=lambda item: (item[0], item[1]))
        self._search_results = [item[2] for item in scored[:24]]

        self._clear_box(self._search_list_box)
        if not self._search_results:
            self._search_header_lbl.set_text(f"Sin resultados para «{raw}»")
            empty = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8, halign=Gtk.Align.CENTER, valign=Gtk.Align.CENTER)
            empty.set_margin_top(40)
            ic = Gtk.Image.new_from_icon_name("system-search-symbolic")
            ic.set_pixel_size(36)
            ic.set_opacity(0.45)
            empty.append(ic)
            lbl = Gtk.Label(label="No se encontraron aplicaciones ni ajustes")
            lbl.add_css_class("dim-label")
            empty.append(lbl)
            self._search_list_box.append(empty)
        else:
            self._search_header_lbl.set_text(f"Mejores resultados ({len(self._search_results)})")
            for idx, res in enumerate(self._search_results):
                self._search_list_box.append(self._make_list_row(res, show_pin=False, is_first_result=(idx == 0)))

        self._switch_page("search")

    def _on_search_activate(self, _entry: Gtk.Entry) -> None:
        if self._search_results:
            self._activate_entry(self._search_results[0])

    def _activate_entry(self, entry: DesktopAppEntry) -> None:
        self.close_start_menu()
        if entry.is_setting and entry.setting_module_id:
            self._open_settings_module(entry.setting_module_id)
            return
        if _launch_entry(entry):
            self._record_recent(entry.app_id)
            if self._w11_built:
                self._rebuild_recent_only()

    def _open_settings_module(self, module_id: str | None) -> None:
        self.close_start_menu()
        if self._on_open_settings is not None:
            self._on_open_settings(module_id)
            return
        cmd = [str(Path.home() / ".local" / "bin" / "saturno-settings")]
        if module_id:
            cmd.extend(["--tab", module_id])
        launch_detached(cmd)

    # ── Public API ──

    def _watch_ubuntu_notifications(self) -> None:
        try:
            NOTIF_CACHE_FILE.parent.mkdir(parents=True, exist_ok=True)
            gfile = Gio.File.new_for_path(str(NOTIF_CACHE_FILE))
            mon = gfile.monitor_file(Gio.FileMonitorFlags.NONE, None)
            mon.connect(
                "changed",
                lambda *_a: GLib.idle_add(
                    lambda: (
                        self._menu_style == "ubuntu" and self.is_dropdown_open and self._refresh_ubuntu_notifications(force=True),
                        False,
                    )[1]
                ),
            )
            self._notif_monitor = mon
        except Exception:
            pass

    def _format_notif_time(self, unix_ts: Any) -> str:
        try:
            ts = float(unix_ts)
            if ts <= 0:
                return ""
            dt = datetime.fromtimestamp(ts)
            if (datetime.now() - dt).total_seconds() < 60:
                return "Ahora"
            return dt.strftime("%H:%M")
        except Exception:
            return ""

    def _refresh_ubuntu_notifications(self, force: bool = False) -> None:
        try:
            st = NOTIF_CACHE_FILE.stat()
            sig = (st.st_mtime_ns, st.st_size)
            if not force and sig == self._notif_stat_sig:
                return
            self._notif_stat_sig = sig
            raw = NOTIF_CACHE_FILE.read_text(encoding="utf-8")
            items = json.loads(raw) if raw.strip() else []
            if not isinstance(items, list):
                items = []
        except Exception:
            if not force and self._notif_stat_sig == (0, 0):
                return
            self._notif_stat_sig = (0, 0)
            items = []
        self._rebuild_ubuntu_notifications(items)

    def _rebuild_ubuntu_notifications(self, items: list[dict[str, Any]]) -> None:
        self._clear_box(self._ubuntu_notif_list)
        valid = [n for n in items if isinstance(n, dict)]
        self._ubuntu_notif_count.set_text(str(len(valid)))
        self._ubuntu_notif_clear_btn.set_visible(len(valid) > 0)

        if not valid:
            empty = Gtk.Box(
                orientation=Gtk.Orientation.VERTICAL,
                spacing=8,
                halign=Gtk.Align.CENTER,
                valign=Gtk.Align.CENTER,
                vexpand=True,
            )
            empty.set_margin_top(60)
            ic = Gtk.Image.new_from_icon_name("preferences-system-notifications-symbolic")
            ic.set_pixel_size(34)
            ic.set_opacity(0.42)
            lbl = Gtk.Label(label="Sin notificaciones")
            lbl.add_css_class("dim-label")
            empty.append(ic)
            empty.append(lbl)
            self._ubuntu_notif_list.append(empty)
            return

        for n in valid[:30]:
            nid = n.get("id")
            card = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=10)
            card.add_css_class("cc-notif-card")

            app_name = str(n.get("appName") or n.get("appEntry") or "Sistema").strip() or "Sistema"
            ic = self._resolve_client_icon(app_name, str(n.get("appEntry") or ""))
            ic.set_pixel_size(24)
            ic.set_valign(Gtk.Align.START)
            ic.set_margin_top(2)
            card.append(ic)

            tbox = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=2, hexpand=True)
            t_str = self._format_notif_time(n.get("time"))
            meta = f"{app_name} · {t_str}" if t_str else app_name
            m_lbl = Gtk.Label(label=meta, xalign=0)
            m_lbl.add_css_class("caption")
            m_lbl.add_css_class("dim-label")
            m_lbl.set_ellipsize(Pango.EllipsizeMode.END)
            tbox.append(m_lbl)

            summary = str(n.get("summary") or "").strip()
            if summary:
                s_lbl = Gtk.Label(label=summary, xalign=0, wrap=True)
                s_lbl.add_css_class("heading")
                s_lbl.set_lines(2)
                s_lbl.set_ellipsize(Pango.EllipsizeMode.END)
                tbox.append(s_lbl)

            body_raw = str(n.get("body") or "").strip()
            body_txt = re.sub(r"<[^>]+>", "", body_raw).strip()
            if body_txt:
                b_lbl = Gtk.Label(label=body_txt, xalign=0, wrap=True)
                b_lbl.add_css_class("dim-label")
                b_lbl.set_lines(3)
                b_lbl.set_ellipsize(Pango.EllipsizeMode.END)
                tbox.append(b_lbl)

            card.append(tbox)

            if nid is not None:
                d_btn = Gtk.Button(icon_name="window-close-symbolic", valign=Gtk.Align.START, tooltip_text="Descartar")
                d_btn.add_css_class("flat")
                d_btn.add_css_class("circular")
                d_btn.connect("clicked", lambda _b, i=nid: self._dismiss_ubuntu_notification(int(i)))
                card.append(d_btn)

            self._ubuntu_notif_list.append(card)

    def _dismiss_ubuntu_notification(self, notif_id: int) -> None:
        ags_eval(f"globalThis.turingNotifications?.dismiss({int(notif_id)})")
        GLib.timeout_add(160, lambda: (self._refresh_ubuntu_notifications(force=True), False)[1])

    def _clear_ubuntu_notifications(self) -> None:
        ags_eval("globalThis.turingNotifications?.clear()")
        self._notif_stat_sig = None
        self._rebuild_ubuntu_notifications([])

    def set_menu_style(self, style: str, bar_id: str | None = None) -> None:
        clean = style if style in STARTMENU_STYLES else "win11"
        target_bar = bar_id or self._active_bar_id or "bar"
        self._bar_style_overrides[target_bar] = (time.monotonic(), clean)
        if bar_id is None or bar_id == self._active_bar_id:
            if clean == self._menu_style:
                return
            self._menu_style = clean
            self._ensure_active_style_populated()
            self._apply_style_chrome()
            if self._is_open and not self._is_parked:
                self.sync_dropdown_orientation(force=True)
                if self._menu_style == "ubuntu":
                    self._refresh_ubuntu_workspaces_async(force=True)
                    self._refresh_ubuntu_notifications(force=True)
            else:
                self._needs_orient_sync = True

    def on_positions_changed(self) -> None:
        _, latest_style = resolve_bar_startmenu_style(self._active_bar_id)
        if latest_style != self._menu_style:
            self._menu_style = latest_style
            self._ensure_active_style_populated()
            self._apply_style_chrome()
        if self._is_open and not self._is_parked:
            self.sync_dropdown_orientation(force=True)
        else:
            self._needs_orient_sync = True

    def _refresh_catalog_async(self) -> None:
        if self._catalog_inflight:
            return
        self._catalog_inflight = True
        self._last_catalog_refresh = time.monotonic()

        def _done(apps: list[DesktopAppEntry] | None, err: Exception | None) -> None:
            self._catalog_inflight = False
            if err or not apps:
                return
            if self._load_apps_catalog(precollected=apps):
                self._w11_built = False
                self._w10_built = False
                self._ubuntu_built = False
                self._ensure_active_style_populated()

        run_bg_async(_collect_desktop_apps, _done)

    def open_start_menu(self, monitor_name: str | None = None, bar_id: str | None = None) -> None:
        resolved_bar, resolved_style = resolve_bar_startmenu_style(bar_id)
        ov = self._bar_style_overrides.get(resolved_bar)
        if ov is not None and (time.monotonic() - ov[0]) < 2.0:
            resolved_style = ov[1]
        bar_or_style_changed = (resolved_bar != self._active_bar_id) or (resolved_style != self._menu_style)
        self._active_bar_id = resolved_bar
        if resolved_style != self._menu_style:
            self._menu_style = resolved_style
            self._ensure_active_style_populated()
            self._apply_style_chrome()
        elif not self._w11_built and self._menu_style == "win11":
            self._ensure_active_style_populated()
        if bar_or_style_changed:
            self._needs_orient_sync = True

        now = time.monotonic()
        if (now - self._last_catalog_refresh) > 180.0:
            self._refresh_catalog_async()

        if self._search_entry.get_text():
            self._search_entry.set_text("")
        home = self._home_page_name()
        if self._current_page != home:
            self._switch_page(home)
        if self._menu_style == "ubuntu":
            self._refresh_ubuntu_workspaces_async(force=False)
            self._refresh_ubuntu_notifications(force=False)
        self.open_dropdown(monitor_name=monitor_name)
        ags_eval(f"globalThis.setStartMenuOpen && globalThis.setStartMenuOpen(true, {resolved_bar!r})", async_call=True)
        GLib.idle_add(lambda: (self._is_open and self._search_entry.grab_focus(), False)[1])

    def close_dropdown(self) -> None:
        was_open = self.is_dropdown_open
        super().close_dropdown()
        if was_open:
            ags_eval("globalThis.setStartMenuOpen && globalThis.setStartMenuOpen(false)", async_call=True)

    def close_start_menu(self) -> None:
        self.close_dropdown()

    def toggle_start_menu(self, monitor_name: str | None = None, bar_id: str | None = None) -> None:
        now = time.monotonic()
        if (now - self._last_toggle_ts) < 0.075:
            return
        self._last_toggle_ts = now
        if self.is_dropdown_open and self.get_visible():
            if bar_id and bar_id != self._active_bar_id:
                self.open_start_menu(monitor_name=monitor_name, bar_id=bar_id)
                return
            self.close_start_menu()
        else:
            self.open_start_menu(monitor_name=monitor_name, bar_id=bar_id)
