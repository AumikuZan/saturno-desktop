"""Standalone compact popup window hosting a single SettingsModule directly."""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")
gi.require_version("Gdk", "4.0")
from gi.repository import Adw, Gdk, Gtk

from ..core.module_base import SettingsModule
from ..core.runner import build_clean_env, saturno_settings_cmd
from ..core.theme_manager import ThemeManager
from ..core.widgets import InlineModalOverlay, create_category_badge, lock_preferences_page_scroll


class StandaloneModuleWindow(Adw.ApplicationWindow):
    """Lightweight standalone window for direct invocation (e.g. Wi-Fi from notifications)."""

    def __init__(
        self,
        app: Adw.Application,
        module: SettingsModule,
        theme_manager: ThemeManager,
    ) -> None:
        super().__init__(application=app, title=module.meta.title)
        self.module = module
        self.theme_manager = theme_manager

        self.set_default_size(490, 640)
        self.set_size_request(360, 420)
        self.add_css_class("saturno-window")
        self.add_css_class("standalone-module-window")
        self.theme_manager.attach_window(self)

        # Escape closes active inline modal first, otherwise closes standalone popup
        shortcut_ctrl = Gtk.ShortcutController()
        shortcut = Gtk.Shortcut.new(
            Gtk.KeyvalTrigger.new(Gdk.KEY_Escape, Gdk.ModifierType(0)),
            Gtk.CallbackAction.new(lambda *_: (self._on_escape(), True)[1]),
        )
        shortcut_ctrl.add_shortcut(shortcut)
        self.add_controller(shortcut_ctrl)

        toolbar = Adw.ToolbarView()
        header = Adw.HeaderBar()

        title_box = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=10)
        title_box.append(create_category_badge(module.meta.icon_name, module.meta.badge_style, size=32))
        lbl = Gtk.Label(label=module.meta.title)
        lbl.add_css_class("heading")
        title_box.append(lbl)
        header.set_title_widget(title_box)

        all_btn = Gtk.Button(
            icon_name="view-app-grid-symbolic",
            tooltip_text="Abrir todos los ajustes de Saturno",
        )
        all_btn.connect("clicked", lambda *_: self._open_full_settings())
        header.pack_start(all_btn)

        refresh_btn = Gtk.Button(icon_name="view-refresh-symbolic", tooltip_text="Actualizar")
        refresh_btn.connect("clicked", lambda *_: self.module.refresh())
        header.pack_end(refresh_btn)

        toolbar.add_top_bar(header)
        mod_page = self.module.get_page()
        lock_preferences_page_scroll(mod_page)
        toolbar.set_content(mod_page)
        self._modal_overlay = InlineModalOverlay(toolbar)
        self.set_content(self._modal_overlay)

        self.module.on_activated()

    def present_inline_modal(self, card: Gtk.Widget, max_width: int = 400, compact: bool = False):
        return self._modal_overlay.present_modal(card, max_width=max_width, compact=compact)

    def _on_escape(self) -> None:
        if self._modal_overlay.close_top():
            return
        self.close()

    def _open_full_settings(self) -> None:
        cmd = saturno_settings_cmd("--tab", self.module.meta.id)
        subprocess.Popen(cmd, env=build_clean_env(), start_new_session=True)
