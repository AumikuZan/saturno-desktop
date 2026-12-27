"""Android-style main Settings window (NavigationSplitView + Search + Category Badges)."""

from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")
gi.require_version("GLib", "2.0")
from gi.repository import Adw, Gdk, GLib, Gtk, Pango

from ..core.module_base import SECTION_ORDER, SECTION_TITLES, SearchEntry, SettingsModule
from ..core.registry import ModuleRegistry
from ..core.runner import build_clean_env, saturno_settings_cmd
from ..core.theme_manager import ThemeManager
from ..core.widgets import InlineModalOverlay, create_category_badge, lock_preferences_page_scroll


class AndroidMainWindow(Adw.ApplicationWindow):
    """Full Android Material You Settings window hosting all registered modules."""

    def __init__(
        self,
        app: Adw.Application,
        registry: ModuleRegistry,
        theme_manager: ThemeManager,
        initial_module_id: str | None = None,
    ) -> None:
        super().__init__(application=app, title="Ajustes")
        self.registry = registry
        self.theme_manager = theme_manager
        self._current_module: SettingsModule | None = None
        self._category_rows: dict[str, Gtk.ListBoxRow] = {}
        self._subtitle_labels: dict[str, Gtk.Label] = {}
        self._module_pages: dict[str, Adw.PreferencesPage] = {}

        self.set_default_size(980, 680)
        self.set_size_request(360, 480)
        self.add_css_class("saturno-window")
        self.theme_manager.attach_window(self)

        # Responsive split view (Android tablet two-pane -> Android phone push navigation)
        self._split_view = Adw.NavigationSplitView()
        self._split_view.set_min_sidebar_width(300)
        self._split_view.set_max_sidebar_width(370)
        self._split_view.set_sidebar_width_fraction(0.36)

        bp_cond = Adw.BreakpointCondition.new_length(
            Adw.BreakpointConditionLengthType.MAX_WIDTH, 700, Adw.LengthUnit.SP
        )
        bp = Adw.Breakpoint.new(bp_cond)
        bp.add_setter(self._split_view, "collapsed", True)
        self.add_breakpoint(bp)

        # --- Sidebar Page ---
        sidebar_toolbar = Adw.ToolbarView()
        sidebar_toolbar.add_css_class("saturno-sidebar")

        sidebar_header = Adw.HeaderBar()
        sidebar_header.set_show_start_title_buttons(False)
        sidebar_header.set_show_end_title_buttons(False)
        sidebar_header.set_show_title(False)
        title_lbl = Gtk.Label(label="Ajustes", xalign=0)
        title_lbl.add_css_class("android-header-title")
        sidebar_header.set_title_widget(title_lbl)
        sidebar_toolbar.add_top_bar(sidebar_header)

        sidebar_body = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=10)
        sidebar_body.set_margin_start(12)
        sidebar_body.set_margin_end(12)
        sidebar_body.set_margin_bottom(12)

        self._search_entry = Gtk.SearchEntry()
        self._search_entry.set_placeholder_text("Buscar en Ajustes")
        self._search_entry.add_css_class("android-search-bar")
        self._search_entry.connect("search-changed", self._on_search_changed)
        sidebar_body.append(self._search_entry)

        self._sidebar_stack = Gtk.Stack()
        self._sidebar_stack.set_transition_type(Gtk.StackTransitionType.CROSSFADE)
        self._sidebar_stack.set_vexpand(True)

        # Category list
        cat_scroll = Gtk.ScrolledWindow(vexpand=True)
        cat_scroll.set_policy(Gtk.PolicyType.NEVER, Gtk.PolicyType.AUTOMATIC)
        cat_scroll.set_propagate_natural_width(False)
        cat_scroll.set_propagate_natural_height(False)
        self._cat_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=4)
        self._build_category_list()
        cat_scroll.set_child(self._cat_box)
        self._sidebar_stack.add_named(cat_scroll, "categories")

        # Search results list
        search_scroll = Gtk.ScrolledWindow(vexpand=True)
        search_scroll.set_policy(Gtk.PolicyType.NEVER, Gtk.PolicyType.AUTOMATIC)
        search_scroll.set_propagate_natural_width(False)
        search_scroll.set_propagate_natural_height(False)
        self._search_listbox = Gtk.ListBox()
        self._search_listbox.set_selection_mode(Gtk.SelectionMode.NONE)
        self._search_listbox.add_css_class("boxed-list")
        search_scroll.set_child(self._search_listbox)
        self._sidebar_stack.add_named(search_scroll, "search")

        sidebar_body.append(self._sidebar_stack)
        sidebar_toolbar.set_content(sidebar_body)

        sidebar_nav_page = Adw.NavigationPage.new(sidebar_toolbar, "Ajustes")
        self._split_view.set_sidebar(sidebar_nav_page)

        # --- Content / Detail Page ---
        detail_toolbar = Adw.ToolbarView()
        detail_toolbar.add_css_class("saturno-detail-pane")
        detail_header = Adw.HeaderBar()
        detail_header.set_show_start_title_buttons(False)
        detail_header.set_show_end_title_buttons(False)

        self._detail_title = Adw.WindowTitle(title="Ajustes", subtitle="")
        detail_header.set_title_widget(self._detail_title)

        refresh_btn = Gtk.Button(icon_name="view-refresh-symbolic", tooltip_text="Actualizar estado")
        refresh_btn.connect("clicked", lambda *_: self._refresh_current())
        detail_header.pack_end(refresh_btn)

        popout_btn = Gtk.Button(
            icon_name="window-new-symbolic",
            tooltip_text="Abrir este módulo en ventana independiente",
        )
        popout_btn.connect("clicked", lambda *_: self._popout_current_module())
        detail_header.pack_end(popout_btn)

        detail_toolbar.add_top_bar(detail_header)

        self._content_stack = Gtk.Stack()
        self._content_stack.set_transition_type(Gtk.StackTransitionType.SLIDE_LEFT_RIGHT)
        self._content_stack.set_vhomogeneous(True)
        self._content_stack.set_hhomogeneous(True)
        self._content_stack.set_vexpand(True)
        self._content_stack.set_hexpand(True)
        detail_toolbar.set_content(self._content_stack)

        self._detail_nav_page = Adw.NavigationPage.new(detail_toolbar, "Detalle")
        self._split_view.set_content(self._detail_nav_page)

        self._modal_overlay = InlineModalOverlay(self._split_view)
        self.set_content(self._modal_overlay)

        sc = Gtk.ShortcutController()
        sc.add_shortcut(
            Gtk.Shortcut.new(
                Gtk.KeyvalTrigger.new(Gdk.KEY_Escape, Gdk.ModifierType(0)),
                Gtk.CallbackAction.new(lambda *_: self._modal_overlay.close_top()),
            )
        )
        self.add_controller(sc)

        # Select initial module
        modules = self.registry.list_modules()
        target = self.registry.resolve(initial_module_id) if initial_module_id else (modules[0] if modules else None)
        if target is not None:
            self.select_module(target.meta.id, push_nav=False)

        # Refresh live summaries periodically once modules settle
        GLib.timeout_add(700, self._sync_summaries_once)

    def _build_category_list(self) -> None:
        modules = self.registry.list_modules()
        grouped: dict[str, list[SettingsModule]] = {}
        for mod in modules:
            grouped.setdefault(mod.meta.section, []).append(mod)

        for section_key in sorted(grouped.keys(), key=lambda s: SECTION_ORDER.get(s, 99)):
            sec_lbl = Gtk.Label(
                label=SECTION_TITLES.get(section_key, section_key.title()),
                xalign=0,
            )
            sec_lbl.add_css_class("android-section-label")
            self._cat_box.append(sec_lbl)

            lb = Gtk.ListBox()
            lb.set_selection_mode(Gtk.SelectionMode.NONE)
            lb.add_css_class("navigation-sidebar")
            lb.connect("row-activated", self._on_category_row_activated)

            for mod in grouped[section_key]:
                row = Gtk.ListBoxRow()
                row.set_name(mod.meta.id)
                row.add_css_class("android-category-row")

                hbox = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=12)
                badge = create_category_badge(mod.meta.icon_name, mod.meta.badge_style, size=40)
                hbox.append(badge)

                vbox = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=2, valign=Gtk.Align.CENTER)
                vbox.set_hexpand(True)
                t_lbl = Gtk.Label(label=mod.meta.title, xalign=0)
                t_lbl.add_css_class("android-category-title")
                t_lbl.set_ellipsize(Pango.EllipsizeMode.END)

                s_lbl = Gtk.Label(label=mod.get_live_summary(), xalign=0)
                s_lbl.add_css_class("android-category-subtitle")
                s_lbl.set_ellipsize(Pango.EllipsizeMode.END)

                vbox.append(t_lbl)
                vbox.append(s_lbl)
                hbox.append(vbox)
                row.set_child(hbox)

                lb.append(row)
                self._category_rows[mod.meta.id] = row
                self._subtitle_labels[mod.meta.id] = s_lbl

            self._cat_box.append(lb)

    def _on_category_row_activated(self, _listbox: Gtk.ListBox, row: Gtk.ListBoxRow) -> None:
        mod_id = row.get_name()
        if mod_id:
            self.select_module(mod_id, push_nav=True)

    def select_module(self, module_id: str, push_nav: bool = True) -> None:
        mod = self.registry.resolve(module_id)
        if mod is None:
            return

        if self._current_module is not None and self._current_module is not mod:
            self._current_module.on_deactivated()

        for mid, row in self._category_rows.items():
            if mid == mod.meta.id:
                row.add_css_class("is-selected")
            else:
                row.remove_css_class("is-selected")

        if mod.meta.id not in self._module_pages:
            page = mod.get_page()
            lock_preferences_page_scroll(page)
            self._module_pages[mod.meta.id] = page
            self._content_stack.add_named(page, mod.meta.id)

        self._content_stack.set_visible_child_name(mod.meta.id)
        self._current_module = mod
        self._detail_title.set_title(mod.meta.title)
        self._detail_title.set_subtitle(mod.get_live_summary())
        self._detail_nav_page.set_title(mod.meta.title)

        mod.on_activated()
        if push_nav:
            self._split_view.set_show_content(True)

        GLib.timeout_add(450, self._sync_summaries_once)

    def _refresh_current(self) -> None:
        if self._current_module is not None:
            self._current_module.refresh()
            GLib.timeout_add(450, self._sync_summaries_once)

    def _sync_summaries_once(self) -> bool:
        for mod in self.registry.list_modules():
            lbl = self._subtitle_labels.get(mod.meta.id)
            if lbl is not None:
                lbl.set_text(mod.get_live_summary())
        if self._current_module is not None:
            self._detail_title.set_subtitle(self._current_module.get_live_summary())
        return False

    def _on_search_changed(self, entry: Gtk.SearchEntry) -> None:
        query = entry.get_text().strip()
        if not query:
            self._sidebar_stack.set_visible_child_name("categories")
            return

        while True:
            child = self._search_listbox.get_first_child()
            if child is None:
                break
            self._search_listbox.remove(child)

        results: list[SearchEntry] = self.registry.search(query)
        if not results:
            empty = Adw.ActionRow(title="Sin coincidencias", subtitle="Prueba con Wi-Fi, color, glass, saturno o gaps")
            self._search_listbox.append(empty)
        else:
            for item in results[:25]:
                row = Adw.ActionRow(title=item.title, subtitle=item.subtitle)
                row.add_prefix(Gtk.Image.new_from_icon_name(item.icon_name))
                if item.is_coming_soon:
                    pill = Gtk.Label(label="Próximamente", valign=Gtk.Align.CENTER)
                    pill.add_css_class("coming-soon-pill")
                    row.add_suffix(pill)
                row.set_activatable(True)
                row.connect("activated", lambda _r, mid=item.module_id: self._open_search_result(mid))
                self._search_listbox.append(row)

        self._sidebar_stack.set_visible_child_name("search")

    def _open_search_result(self, module_id: str) -> None:
        self._search_entry.set_text("")
        self.select_module(module_id, push_nav=True)

    def present_inline_modal(self, card: Gtk.Widget, max_width: int = 420, compact: bool = False):
        return self._modal_overlay.present_modal(card, max_width=max_width, compact=compact)

    def _popout_current_module(self) -> None:
        if self._current_module is None:
            return
        cmd = saturno_settings_cmd("--module", self._current_module.meta.id)
        subprocess.Popen(cmd, env=build_clean_env(), start_new_session=True)
