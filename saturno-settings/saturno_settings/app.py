"""GTK4/Adw Application lifecycle & module registry assembly."""

from __future__ import annotations

import sys
import traceback

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")
gi.require_version("Gdk", "4.0")
gi.require_version("Gio", "2.0")
gi.require_version("GLib", "2.0")
from gi.repository import Adw, Gdk, Gio, GLib

from .core.registry import ModuleRegistry
from .core.runner import hyprctl_batch, hyprctl_json, run_bg_async
from .core.theme_manager import ThemeManager
from .modules.audio import AudioModule
from .modules.bluetooth import BluetoothModule
from .modules.capture import CaptureModule
from .modules.color_theme import ColorThemeModule
from .modules.datetime_settings import DateTimeModule
from .modules.display import DisplayModule
from .modules.hyprland_ring import HyprlandRingModule
from .modules.liquid_glass import LiquidGlassModule
from .modules.network import NetworkModule
from .modules.power import PowerModule
from .modules.saturno import SaturnoModule
from .modules.shortcuts import ShortcutsModule
from .modules.updates import UpdatesModule
from .modules.widgets_store import WidgetsStoreModule
from .modules.system_stubs import (
    AboutModule,
    AppsModule,
    NotificationsModule,
    SecurityModule,
)
from .windows.control_center import ControlCenterWindow
from .windows.main_window import AndroidMainWindow
from .windows.standalone_window import StandaloneModuleWindow
from .windows.turing_store import TuringStoreWindow
from .windows.welcome_guide import WelcomeGuideWindow


def build_default_registry(theme_manager: ThemeManager | None = None) -> ModuleRegistry:
    """Create and populate the ModuleRegistry with all Saturno Settings modules."""
    reg = ModuleRegistry()
    reg.register(NetworkModule)
    reg.register(BluetoothModule)
    reg.register(lambda: ColorThemeModule(theme_manager=theme_manager))
    reg.register(LiquidGlassModule)
    reg.register(WidgetsStoreModule)
    reg.register(SaturnoModule)
    reg.register(HyprlandRingModule)
    reg.register(ShortcutsModule)
    reg.register(PowerModule)
    reg.register(DisplayModule)
    reg.register(AudioModule)
    reg.register(CaptureModule)
    reg.register(NotificationsModule)
    reg.register(AppsModule)
    reg.register(SecurityModule)
    reg.register(UpdatesModule)
    reg.register(DateTimeModule)
    reg.register(AboutModule)
    return reg


class SaturnoSettingsApp(Adw.Application):
    """Main Adw.Application supporting full Android view, standalone popups, and Control Center shade."""

    def __init__(
        self,
        standalone_module: str | None = None,
        initial_tab: str | None = None,
        smoke_test: bool = False,
        panel_mode: bool = False,
        toggle_mode: bool = False,
        panel_daemon: bool = False,
        welcome_mode: bool = False,
        store_mode: bool = False,
        initial_monitor: str | None = None,
    ) -> None:
        self.theme_manager = ThemeManager()
        self.registry = build_default_registry(theme_manager=self.theme_manager)
        self.standalone_module = standalone_module
        self.initial_tab = initial_tab
        self.initial_monitor = initial_monitor
        self.smoke_test = smoke_test
        self.panel_mode = panel_mode or panel_daemon
        self.toggle_mode = toggle_mode
        self.panel_daemon = panel_daemon
        self.welcome_mode = welcome_mode
        self.store_mode = store_mode
        self._window = None
        self._held = False
        self._display_closed_hid: int | None = None

        if self.panel_mode:
            app_id = "dev.saturno.Settings.Panel"
            flags = (
                Gio.ApplicationFlags.NON_UNIQUE
                if smoke_test
                else (Gio.ApplicationFlags.HANDLES_COMMAND_LINE | Gio.ApplicationFlags.ALLOW_REPLACEMENT)
            )
        elif self.store_mode:
            app_id = "dev.turing.Store"
            flags = Gio.ApplicationFlags.NON_UNIQUE if smoke_test else Gio.ApplicationFlags.FLAGS_NONE
        elif self.welcome_mode:
            app_id = "dev.saturno.Settings.Welcome"
            flags = Gio.ApplicationFlags.NON_UNIQUE if smoke_test else Gio.ApplicationFlags.FLAGS_NONE
        elif standalone_module:
            resolved = self.registry.resolve(standalone_module)
            mod_id = (resolved.meta.id if resolved else standalone_module).replace("_", "-")
            app_id = f"dev.saturno.Settings.Standalone.{mod_id}"
            flags = Gio.ApplicationFlags.FLAGS_NONE
        else:
            app_id = "dev.saturno.Settings"
            flags = (
                Gio.ApplicationFlags.NON_UNIQUE
                if smoke_test
                else Gio.ApplicationFlags.HANDLES_COMMAND_LINE
            )

        super().__init__(
            application_id=app_id,
            flags=flags,
        )

    def do_startup(self) -> None:
        Adw.Application.do_startup(self)
        self.theme_manager.apply()
        self.theme_manager.start_watching()
        if self.panel_mode and not self.smoke_test:
            display = Gdk.Display.get_default()
            if display is None:
                print("saturno-settings: no Gdk.Display available for panel daemon; exiting.", file=sys.stderr)
                return
            self.hold()
            self._held = True
            try:
                self._display_closed_hid = display.connect("closed", self._on_display_closed)
            except Exception:
                self._display_closed_hid = None

    def _on_display_closed(self, *_args) -> None:
        self.quit_panel_daemon()

    def quit_panel_daemon(self) -> None:
        if self._window is not None:
            for cleanup in ("_stop_ipc_socket", "_stop_hypr_event_watch"):
                fn = getattr(self._window, cleanup, None)
                if callable(fn):
                    try:
                        fn()
                    except Exception:
                        pass
        if self._held:
            self._held = False
            try:
                self.release()
            except Exception:
                pass
        try:
            self.quit()
        except Exception:
            pass

    @staticmethod
    def _focus_main_window_on_hyprland() -> None:
        ws = hyprctl_json("activeworkspace")
        ws_id = ws.get("id") if isinstance(ws, dict) else None
        cmds = []
        if ws_id is not None:
            cmds.append(f"dispatch movetoworkspacesilent {ws_id},class:^dev\\.saturno\\.Settings$")
        cmds.append("dispatch focuswindow class:^dev\\.saturno\\.Settings$")
        hyprctl_batch(cmds)

    def do_command_line(self, cmd_line: Gio.ApplicationCommandLine) -> int:
        try:
            argv = list(cmd_line.get_arguments())[1:]
            want_toggle = "--toggle" in argv
            want_daemon = "--panel-daemon" in argv
            tab_arg: str | None = None
            if "--tab" in argv:
                idx = argv.index("--tab")
                if idx + 1 < len(argv):
                    tab_arg = argv[idx + 1]
            mon_arg: str | None = None
            if "--monitor" in argv:
                idx = argv.index("--monitor")
                if idx + 1 < len(argv):
                    mon_arg = argv[idx + 1]

            if self._window is not None:
                if self.panel_mode:
                    if want_daemon:
                        return 0
                    if want_toggle and hasattr(self._window, "toggle_panel"):
                        self._window.toggle_panel(tab_arg, mon_arg)
                        return 0
                    if hasattr(self._window, "open_panel"):
                        self._window.open_panel(tab_arg, mon_arg)
                        return 0
                    self._window.present()
                    return 0

                if tab_arg and hasattr(self._window, "select_module"):
                    self._window.select_module(tab_arg, push_nav=True)
                self._window.present()
                run_bg_async(self._focus_main_window_on_hyprland)
                return 0

            if tab_arg:
                self.initial_tab = tab_arg
            if mon_arg:
                self.initial_monitor = mon_arg
            if self.panel_mode:
                self.panel_daemon = want_daemon
            self.do_activate()
            return 0
        except Exception:
            traceback.print_exc(file=sys.stderr)
            return 1

    def do_activate(self) -> None:
        if self._window is not None:
            if hasattr(self._window, "open_panel"):
                self._window.open_panel(self.initial_tab, self.initial_monitor)
            else:
                self._window.present()
            return

        if self.panel_mode:
            try:
                self._window = ControlCenterWindow(
                    app=self,
                    registry=self.registry,
                    theme_manager=self.theme_manager,
                    initial_tab=self.initial_tab or "notifications",
                    resident=not self.smoke_test,
                    start_visible=not self.panel_daemon,
                    initial_monitor=self.initial_monitor,
                )
            except Exception:
                traceback.print_exc(file=sys.stderr)
                if not self.smoke_test:
                    self.quit_panel_daemon()
                return
            if not self.smoke_test and not getattr(self._window, "_ipc_running", False):
                print("saturno-settings: panel IPC socket failed to bind; exiting daemon.", file=sys.stderr)
                self.quit_panel_daemon()
                return
            if self.smoke_test:
                if self.theme_manager.css_errors:
                    raise RuntimeError(f"GTK4 CSS errors: {self.theme_manager.css_errors}")
                GLib.timeout_add(350, lambda: (self.quit(), False)[1])
            return
        elif self.store_mode:
            self._window = TuringStoreWindow(
                app=self,
                theme_manager=self.theme_manager,
            )
        elif self.welcome_mode:
            self._window = WelcomeGuideWindow(
                app=self,
                theme_manager=self.theme_manager,
            )
        elif self.standalone_module:
            mod = self.registry.resolve(self.standalone_module)
            if mod is None:
                mod = self.registry.list_modules()[0]
            self._window = StandaloneModuleWindow(
                app=self,
                module=mod,
                theme_manager=self.theme_manager,
            )
        else:
            self._window = AndroidMainWindow(
                app=self,
                registry=self.registry,
                theme_manager=self.theme_manager,
                initial_module_id=self.initial_tab,
            )

        self._window.present()

        if self.smoke_test:
            if self.theme_manager.css_errors:
                raise RuntimeError(f"GTK4 CSS errors: {self.theme_manager.css_errors}")
            GLib.timeout_add(350, lambda: (self.quit(), False)[1])

    def do_shutdown(self) -> None:
        if self._window is not None:
            for cleanup in ("_stop_ipc_socket", "_stop_hypr_event_watch"):
                fn = getattr(self._window, cleanup, None)
                if callable(fn):
                    try:
                        fn()
                    except Exception:
                        pass
        if self._held:
            self._held = False
            try:
                self.release()
            except Exception:
                pass
        self.theme_manager.stop_watching()
        Adw.Application.do_shutdown(self)
