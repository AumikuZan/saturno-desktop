"""Unit and GTK4 integration tests for the Visual Shortcuts Editor, presets, and custom sets."""

from __future__ import annotations

import sys
import tempfile
import unittest
from pathlib import Path

PROJECT_DIR = Path(__file__).resolve().parents[1]
if str(PROJECT_DIR) not in sys.path:
    sys.path.insert(0, str(PROJECT_DIR))

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")
gi.require_version("Gdk", "4.0")
from gi.repository import Adw, Gdk, Gtk

from saturno_settings.app import build_default_registry
from saturno_settings.cli import parse_args
from saturno_settings.core.shortcuts_manager import (
    ShortcutsManager,
    build_turing_default_preset,
    build_windows_preset,
    ensure_hyprland_keybinds_source,
    format_shortcut_chips,
    gdk_event_to_shortcut,
    render_keybinds_conf,
)
from saturno_settings.core.theme_manager import ThemeManager
from saturno_settings.modules.shortcuts import ShortcutsModule


class ShortcutsTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        Adw.init()

    def test_builtin_presets_turing_default_and_windows(self) -> None:
        turing = build_turing_default_preset()
        windows = build_windows_preset()

        self.assertEqual(turing.id, "turing_default")
        self.assertTrue(turing.builtin)
        self.assertGreaterEqual(len(turing.bindings), 45)
        # Verify user's exact default keybinds are preserved
        by_id = {b.id: b for b in turing.bindings}
        self.assertEqual(by_id["app_terminal"].mods, ["SUPER"])
        self.assertEqual(by_id["app_terminal"].key, "Q")
        self.assertEqual(by_id["win_close"].mods, ["ALT"])
        self.assertEqual(by_id["win_close"].key, "F4")
        self.assertEqual(by_id["start_menu_l"].bind_type, "bindr")
        self.assertEqual(by_id["start_menu_l"].key, "Super_L")

        self.assertEqual(windows.id, "windows")
        self.assertTrue(windows.builtin)
        win_by_id = {b.id: b for b in windows.bindings}
        self.assertEqual(win_by_id["win_alt_tab"].mods, ["ALT"])
        self.assertEqual(win_by_id["win_alt_tab"].key, "Tab")
        self.assertEqual(win_by_id["open_settings"].mods, ["SUPER"])
        self.assertEqual(win_by_id["open_settings"].key, "I")
        self.assertEqual(win_by_id["lock_screen"].mods, ["SUPER"])
        self.assertEqual(win_by_id["lock_screen"].key, "L")
        self.assertEqual(win_by_id["ws_next_win"].mods, ["SUPER", "CTRL"])

    def test_manager_presets_custom_sets_and_conflicts(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            state_file = root / "shortcuts.json"
            kb_conf = root / "keybinds.conf"
            hypr_conf = root / "hyprland.conf"
            hypr_conf.write_text(
                "### KEYBINDINGS ###\n$mainMod = SUPER\nbind = $mainMod, Q, exec, $terminal\n"
                "##############################\n### WINDOWS AND WORKSPACES ###\n",
                encoding="utf-8",
            )

            mgr = ShortcutsManager(state_file=state_file, keybinds_conf=kb_conf, hypr_conf=hypr_conf)
            self.assertEqual(mgr.active_profile_id, "turing_default")

            # Add custom shortcut & detect conflict
            conflicts = mgr.find_conflicts(["SUPER"], "Q", "bind")
            self.assertEqual(len(conflicts), 1)
            self.assertEqual(conflicts[0].id, "app_terminal")

            added = mgr.add_binding(
                title="Abrir editor",
                mods=["SUPER", "ALT"],
                key="c",
                dispatcher="exec",
                arg="code",
                category="apps",
                reload_hypr=False,
            )
            self.assertEqual(added.key, "C")
            self.assertTrue(mgr.is_modified_from_active_profile())
            self.assertTrue(kb_conf.exists())
            self.assertIn("source = ~/.config/hypr/keybinds.conf", hypr_conf.read_text(encoding="utf-8"))
            self.assertTrue((root / "hyprland.conf.bak-pre-keybinds").exists())

            # Save as user custom set
            saved_set = mgr.save_custom_set("Mi Perfil Dev", "Atajos de desarrollo", reload_hypr=False)
            self.assertFalse(saved_set.builtin)
            self.assertEqual(mgr.active_profile_id, saved_set.id)
            self.assertFalse(mgr.is_modified_from_active_profile())

            # Switch to Windows preset
            self.assertTrue(mgr.apply_profile("windows", reload_hypr=False))
            self.assertEqual(mgr.active_profile_id, "windows")
            kb_text = kb_conf.read_text(encoding="utf-8")
            self.assertIn("cyclenext", kb_text)
            self.assertIn("submap = saturno-edit", kb_text)
            self.assertIn("submap = reset", kb_text)

            # Reload from disk and verify custom set persisted
            mgr2 = ShortcutsManager(state_file=state_file, keybinds_conf=kb_conf, hypr_conf=hypr_conf)
            self.assertEqual(mgr2.active_profile_id, "windows")
            self.assertIn(saved_set.id, mgr2.custom_sets)

            # Switch back to custom set and verify custom binding restored
            self.assertTrue(mgr2.apply_profile(saved_set.id, reload_hypr=False))
            self.assertTrue(any(b.title == "Abrir editor" for b in mgr2.bindings))

            # Delete custom set
            self.assertTrue(mgr2.delete_custom_set(saved_set.id))
            self.assertNotIn(saved_set.id, mgr2.custom_sets)

    def test_gdk_event_conversion_and_chips(self) -> None:
        # Super + Shift + S
        state = (1 << 26) | (1 << 0)
        res = gdk_event_to_shortcut("s", state)
        self.assertEqual(res, (["SUPER", "SHIFT"], "S"))
        self.assertEqual(format_shortcut_chips(["SUPER", "SHIFT"], "S"), ["Super", "Shift", "S"])

        # Modifier-only press returns None
        self.assertIsNone(gdk_event_to_shortcut("Super_L", 1 << 26))

        # Arrow normalization
        res_arrow = gdk_event_to_shortcut("Left", 1 << 26)
        self.assertEqual(res_arrow, (["SUPER"], "left"))
        self.assertEqual(format_shortcut_chips(["SUPER"], "left"), ["Super", "←"])

    def test_module_registration_cli_ui_and_icons(self) -> None:
        reg = build_default_registry()
        for alias in ("shortcuts", "atajos", "keybinds", "teclado"):
            mod = reg.resolve(alias)
            self.assertIsNotNone(mod, f"Alias {alias} failed to resolve")
            self.assertEqual(mod.meta.id, "shortcuts")

        a1 = parse_args(["--shortcuts"])
        self.assertEqual(a1.shorthand, "shortcuts")
        a2 = parse_args(["--atajos"])
        self.assertEqual(a2.shorthand, "shortcuts")

        search_res = reg.search("windows")
        self.assertTrue(any(r.module_id == "shortcuts" for r in search_res))

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            mgr = ShortcutsManager(
                state_file=root / "shortcuts.json",
                keybinds_conf=root / "keybinds.conf",
                hypr_conf=root / "hyprland.conf",
            )
            mod = ShortcutsModule(manager=mgr)
            page = mod.build_page()
            self.assertIsInstance(page, Adw.PreferencesPage)
            self.assertGreaterEqual(len(mod._preset_rows), 2)
            self.assertGreaterEqual(len(mod._category_groups), 4)

        # Verify ThemeManager CSS still parses cleanly with new keycap styles
        tm = ThemeManager()
        tm.reload_state()
        css = tm.build_css()
        self.assertIn(".keycap-badge", css)
        self.assertIn(".shortcut-capture-box", css)
        errors: list[str] = []
        provider = Gtk.CssProvider()
        provider.connect("parsing-error", lambda _p, _s, err: errors.append(err.message))
        provider.load_from_string(css)
        self.assertEqual(errors, [], f"CSS errors: {errors}")

        # Verify all symbolic icons used in shortcuts.py and shortcuts_manager.py exist in Adwaita
        import re

        display = Gdk.Display.get_default()
        self.assertIsNotNone(display)
        theme = Gtk.IconTheme.get_for_display(display)
        missing = []
        for rel in ("saturno_settings/modules/shortcuts.py", "saturno_settings/core/shortcuts_manager.py"):
            txt = (PROJECT_DIR / rel).read_text(encoding="utf-8")
            for m in re.finditer(r'"([a-z0-9-]+-symbolic)"', txt):
                icon = m.group(1)
                if not theme.has_icon(icon):
                    missing.append(icon)
        self.assertEqual(missing, [], f"Missing Adwaita icons: {missing}")


if __name__ == "__main__":
    unittest.main()
