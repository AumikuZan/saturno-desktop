"""Unit and integration tests for Saturno Settings OOP architecture, theme, modules & CLI."""

from __future__ import annotations

import json
import sys
import unittest
from pathlib import Path

PROJECT_DIR = Path(__file__).resolve().parents[1]
if str(PROJECT_DIR) not in sys.path:
    sys.path.insert(0, str(PROJECT_DIR))

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")
from gi.repository import Adw, Gtk

from saturno_settings.app import build_default_registry
from saturno_settings.cli import parse_args
from saturno_settings.core.module_base import SettingsModule
from saturno_settings.core.theme_manager import (
    ThemeManager,
    parse_liquidglass_state,
    parse_material_scss,
)
from saturno_settings.core.widgets import ComingSoonRow
from saturno_settings.modules.color_theme import (
    read_mpvpaper_state,
    resolve_mpvpaper_image_path,
)


class ArchitectureTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        Adw.init()
        cls.registry = build_default_registry()

    def test_oop_contract_all_modules(self) -> None:
        mods = self.registry.list_modules()
        self.assertGreaterEqual(len(mods), 12)
        seen_ids: set[str] = set()
        for mod in mods:
            self.assertIsInstance(mod, SettingsModule)
            self.assertTrue(mod.meta.id)
            self.assertNotIn(mod.meta.id, seen_ids)
            seen_ids.add(mod.meta.id)
            self.assertTrue(mod.meta.title)
            self.assertTrue(mod.meta.icon_name)
            entries = mod.get_search_entries()
            self.assertGreaterEqual(len(entries), 1)
            for e in entries:
                self.assertEqual(e.module_id, mod.meta.id)

    def test_alias_resolution(self) -> None:
        cases = {
            "wifi": "network",
            "bt": "bluetooth",
            "volume": "audio",
            "screen": "display",
            "color": "color_theme",
            "wallpaper": "color_theme",
            "glass": "liquid_glass",
            "fx": "liquid_glass",
            "saturno": "saturno",
            "dock": "saturno",
            "hyprland": "hyprland_ring",
            "hyprbars": "hyprland_ring",
            "battery": "power",
            "about": "about",
        }
        for alias, expected_id in cases.items():
            mod = self.registry.resolve(alias)
            self.assertIsNotNone(mod, f"Failed to resolve alias '{alias}'")
            self.assertEqual(mod.meta.id, expected_id)

    def test_accent_insensitive_search(self) -> None:
        res1 = self.registry.search("bateria")
        self.assertTrue(any(r.module_id == "power" for r in res1))
        res2 = self.registry.search("refraccion")
        self.assertTrue(any(r.module_id == "liquid_glass" for r in res2))
        res3 = self.registry.search("mpvpaper")
        self.assertTrue(any(r.module_id == "color_theme" for r in res3))

    def test_theme_manager_css_is_valid_gtk4(self) -> None:
        tokens = parse_material_scss()
        self.assertIn("primary", tokens)
        self.assertIn("surface", tokens)

        glass = parse_liquidglass_state()
        self.assertIn("enabled", glass)

        tm = ThemeManager()
        tm.reload_state()
        css = tm.build_css()
        self.assertIn("@define-color", css)
        self.assertIn(".android-search-bar", css)
        self.assertIn(".coming-soon-pill", css)
        self.assertIn(".mode-liquid-glass", css)

        errors: list[str] = []
        provider = Gtk.CssProvider()
        provider.connect("parsing-error", lambda _p, _s, err: errors.append(err.message))
        provider.load_from_string(css)
        self.assertEqual(errors, [], f"GTK4 CSS parsing errors: {errors}")

    def test_all_module_pages_build_cleanly_with_coming_soon(self) -> None:
        tm = ThemeManager()
        reg = build_default_registry(theme_manager=tm)
        coming_soon_count = 0

        def _count_coming_soon(widget: Gtk.Widget) -> int:
            total = 1 if isinstance(widget, ComingSoonRow) else 0
            child = widget.get_first_child()
            while child is not None:
                total += _count_coming_soon(child)
                child = child.get_next_sibling()
            return total

        for mod in reg.list_modules():
            page = mod.build_page()
            self.assertIsInstance(page, Adw.PreferencesPage)
            coming_soon_count += _count_coming_soon(page)

        self.assertGreaterEqual(coming_soon_count, 20)

    def test_mpvpaper_state_resolution(self) -> None:
        st = read_mpvpaper_state()
        if st:
            path = resolve_mpvpaper_image_path(st)
            if path:
                self.assertTrue(Path(path).exists())

    def test_cli_parsing(self) -> None:
        a1 = parse_args(["--wifi"])
        self.assertEqual(a1.shorthand, "network")

        a2 = parse_args(["--module", "liquid_glass"])
        self.assertEqual(a2.module, "liquid_glass")

        a3 = parse_args(["--list-modules"])
        self.assertTrue(a3.list_modules)

        a4 = parse_args(["saturno"])
        self.assertEqual(a4.positional_module, "saturno")

        a5 = parse_args([])
        self.assertIsNone(a5.module)
        self.assertIsNone(a5.shorthand)
        self.assertIsNone(a5.positional_module)

    def test_user_options_jsonc_valid(self) -> None:
        p = Path.home() / ".config" / "ags" / "user_options.jsonc"
        lines = [l for l in p.read_text(encoding="utf-8").splitlines() if not l.lstrip().startswith("//")]
        data = json.loads("\n".join(lines))
        self.assertEqual(data["apps"]["network"], "/home/tur/.local/bin/saturno-settings --wifi")
        self.assertEqual(data["apps"]["bluetooth"], "/home/tur/.local/bin/saturno-settings --bluetooth")
        self.assertEqual(data["apps"]["settings"], "/home/tur/.local/bin/saturno-settings")

    def test_all_symbolic_icons_exist_in_theme(self) -> None:
        import re
        from gi.repository import Gdk

        display = Gdk.Display.get_default()
        self.assertIsNotNone(display)
        theme = Gtk.IconTheme.get_for_display(display)
        src_root = PROJECT_DIR / "saturno_settings"
        missing: list[str] = []
        seen: set[str] = set()
        for py_file in src_root.rglob("*.py"):
            for m in re.finditer(r'"([a-z0-9-]+-symbolic)"', py_file.read_text(encoding="utf-8")):
                icon = m.group(1)
                if icon not in seen:
                    seen.add(icon)
                    if not theme.has_icon(icon):
                        missing.append(icon)
        self.assertEqual(missing, [], f"Missing symbolic icons in Adwaita theme: {missing}")

    def test_sidebar_badges_aligned_and_icons_centered(self) -> None:
        from gi.repository import Gio, GLib
        from saturno_settings.windows.main_window import AndroidMainWindow

        tm = ThemeManager()
        reg = build_default_registry(theme_manager=tm)
        app = Adw.Application(application_id="dev.saturno.TestGeometry", flags=Gio.ApplicationFlags.NON_UNIQUE)
        results: dict[str, object] = {}

        def _measure(win: AndroidMainWindow) -> bool:
            badges: list[tuple[float, float, float, float, float, float, float]] = []

            def _walk(w: Gtk.Widget) -> None:
                if "android-badge" in w.get_css_classes():
                    ok, rect = w.compute_bounds(win)
                    child = w.get_first_child()
                    if ok and child is not None:
                        ok_c, crect = child.compute_bounds(w)
                        if ok_c:
                            badges.append((
                                rect.origin.x,
                                rect.size.width,
                                rect.size.height,
                                crect.origin.x,
                                crect.origin.y,
                                crect.size.width,
                                crect.size.height,
                            ))
                c = w.get_first_child()
                while c is not None:
                    _walk(c)
                    c = c.get_next_sibling()

            _walk(win)
            results["badges"] = badges
            app.quit()
            return False

        def _on_activate(a: Adw.Application) -> None:
            tm.apply()
            win = AndroidMainWindow(a, reg, tm)
            results["win"] = win
            win.present()
            GLib.timeout_add(300, lambda: _measure(win))

        app.connect("activate", _on_activate)
        app.run([])

        badges = results.get("badges", [])
        self.assertGreaterEqual(len(badges), 12)
        xs = {round(b[0]) for b in badges}
        self.assertEqual(len(xs), 1, f"Sidebar badges drifted horizontally: x={xs}")
        for bx, bw, bh, cx, cy, cw, ch in badges:
            self.assertLessEqual(abs((bw - cw) / 2.0 - cx), 1.0, f"Icon X not centered: badge={bw}, child={cw}@{cx}")
            self.assertLessEqual(abs((bh - ch) / 2.0 - cy), 1.0, f"Icon Y not centered: badge={bh}, child={ch}@{cy}")

    def test_turing_conf_consolidation_and_rings_scripts(self) -> None:
        import os
        import subprocess
        import tempfile

        rings_dir = Path.home() / ".config" / "ags" / "scripts" / "rings"
        for name in ("barset", "dockset", "editmode", "floatset", "fxset", "hyprset", "saturno", "wallset"):
            script = rings_dir / name
            self.assertTrue(script.exists(), f"Missing script {script}")
            proc = subprocess.run(["bash", "-n", str(script)], capture_output=True, text=True, check=False)
            self.assertEqual(proc.returncode, 0, f"{name} bash syntax error: {proc.stderr}")
            text = script.read_text(encoding="utf-8")
            self.assertNotIn("pgrep -x Hyprland", text, f"{name} still uses broken pgrep -x Hyprland")
            self.assertNotIn("decoration:drop_shadow", text, f"{name} still uses removed decoration:drop_shadow")

        hypr_conf = (Path.home() / ".config" / "hypr" / "hyprland.conf").read_text(encoding="utf-8")
        non_comment_lines = [l.strip() for l in hypr_conf.splitlines() if l.strip() and not l.strip().startswith("#")]
        self.assertNotIn("windowrulev2 = float, class:.*", non_comment_lines)
        self.assertIn("source = ~/.config/hypr/Turing.conf", non_comment_lines)
        for legacy in ("rings.conf", "rings_rules.conf", "liquidglass.conf"):
            self.assertFalse(any(legacy in l for l in non_comment_lines), f"Legacy source {legacy} still in hyprland.conf")

        turing_conf = (Path.home() / ".config" / "hypr" / "Turing.conf").read_text(encoding="utf-8")
        for sec in ("GEOMETRY", "WINDOWS", "HYPRBARS", "FX", "LIQUIDGLASS"):
            self.assertIn(f"# >>> TURING:{sec}", turing_conf)
            self.assertIn(f"# <<< TURING:{sec}", turing_conf)

        # Test turing-conf atomic section operations in a temporary file
        turing_ctl = rings_dir / "turing-conf"
        with tempfile.TemporaryDirectory() as tmpdir:
            tmp_conf = Path(tmpdir) / "Turing.conf"
            env = {**os.environ, "TURING_CONF": str(tmp_conf)}
            subprocess.run([str(turing_ctl), "init"], env=env, check=True)
            subprocess.run([str(turing_ctl), "set-kv", "GEOMETRY", "general:gaps_in", "6"], env=env, check=True)
            subprocess.run([str(turing_ctl), "set-kv", "FX", "decoration:blur:enabled", "1"], env=env, check=True)
            subprocess.run(
                [str(turing_ctl), "set-section", "HYPRBARS"],
                input="plugin:hyprbars:enabled = 1\n",
                text=True,
                env=env,
                check=True,
            )
            geo = subprocess.run([str(turing_ctl), "get-section", "GEOMETRY"], env=env, capture_output=True, text=True, check=True).stdout
            fx = subprocess.run([str(turing_ctl), "get-section", "FX"], env=env, capture_output=True, text=True, check=True).stdout
            hb = subprocess.run([str(turing_ctl), "get-section", "HYPRBARS"], env=env, capture_output=True, text=True, check=True).stdout
            self.assertIn("general:gaps_in = 6", geo)
            self.assertIn("decoration:blur:enabled = 1", fx)
            self.assertIn("plugin:hyprbars:enabled = 1", hb)

    def test_about_turing_linux_branding(self) -> None:
        from saturno_settings.modules.system_stubs import AboutModule

        mod = AboutModule()
        info = dict((k, v) for k, v, _ in mod._query_info())
        self.assertEqual(info.get("Sistema operativo"), "TURING LINUX")
        self.assertEqual(info.get("Versión"), "1.0.0 SIAN (BETA)")

    def test_colorgen_bash_syntax_and_pywal_guard(self) -> None:
        import subprocess
        from saturno_settings.modules.color_theme import (
            ColorThemeModule,
            get_available_backends,
            is_pywal_available,
        )

        colorgen = Path.home() / ".config" / "ags" / "scripts" / "color_generation" / "colorgen.sh"
        proc = subprocess.run(["bash", "-n", str(colorgen)], capture_output=True, text=True, check=False)
        self.assertEqual(proc.returncode, 0, f"colorgen.sh bash syntax error: {proc.stderr}")

        avail = get_available_backends()
        self.assertTrue(any(k == "material" for k, _ in avail))
        if not is_pywal_available():
            self.assertFalse(any(k == "pywal" for k, _ in avail))
            mod = ColorThemeModule()
            mod.build_page()
            self.assertEqual(mod._backend_combo.get_model().get_n_items(), 1)

    def test_ags_sideright_native_android16(self) -> None:
        import subprocess

        ags_dir = Path.home() / ".config" / "ags"
        sr = ags_dir / "modules" / "sideright" / "sideright.js"
        sr_main = ags_dir / "modules" / "sideright" / "main.js"
        qa = ags_dir / "modules" / "sideright" / "centermodules" / "quickappearance.js"
        qt = ags_dir / "modules" / "sideright" / "quicktoggles.js"
        notif = ags_dir / "modules" / ".commonwidgets" / "notification.js"
        proc = subprocess.run(
            ["node", "--check", str(sr), str(sr_main), str(qa), str(qt), str(notif)],
            capture_output=True,
            text=True,
            check=False,
        )
        self.assertEqual(proc.returncode, 0, f"JS syntax error: {proc.stderr}")

        text = sr.read_text(encoding="utf-8")
        for mod in ("notificationlist.js", "audiocontrols.js", "bluetooth.js", "wifinetworks.js", "quickappearance.js"):
            self.assertIn(mod, text, f"Expected native centermodule {mod} in sideright.js")
        self.assertNotIn("= await ", text, "sideright.js must not block startup with top-level await")
        self.assertIn("Turing Linux", text)
        self.assertIn("a16-qs-tile", text)
        self.assertIn("a16-sliders-card", text)

        main_text = sr_main.read_text(encoding="utf-8")
        self.assertIn("backdrop_sr_", main_text)
        self.assertIn("exclusivity: 'ignore'", main_text)

    def test_panel_cli_parsing(self) -> None:
        a1 = parse_args(["--panel"])
        self.assertTrue(a1.panel)
        self.assertFalse(a1.toggle)

        a2 = parse_args(["--panel", "--toggle", "--tab", "wifi"])
        self.assertTrue(a2.panel)
        self.assertTrue(a2.toggle)
        self.assertEqual(a2.tab, "wifi")

        a3 = parse_args(["--panel-daemon"])
        self.assertTrue(a3.panel_daemon)

    def test_ags_integration_files(self) -> None:
        import py_compile
        import subprocess

        ags_dir = Path.home() / ".config" / "ags"
        files = [
            ags_dir / "variables.js",
            ags_dir / "config.js",
            ags_dir / "init.js",
            ags_dir / "services" / "brightness.js",
            ags_dir / "modules" / "bar" / "normal" / "spaceright.js",
            ags_dir / "modules" / "bar" / "normal" / "system.js",
        ]
        proc = subprocess.run(["node", "--check", *[str(f) for f in files]], capture_output=True, text=True, check=False)
        self.assertEqual(proc.returncode, 0, f"AGS JS syntax error: {proc.stderr}")

        vars_text = (ags_dir / "variables.js").read_text(encoding="utf-8")
        self.assertIn("turingNotifications", vars_text)
        for field in ("appIcon", "appEntry", "image", "actions", "volume", "toggleControlCenter", "turing_notifications.json"):
            self.assertIn(field, vars_text, f"Missing {field} in variables.js")

        cfg_lines = [
            l.strip()
            for l in (ags_dir / "config.js").read_text(encoding="utf-8").splitlines()
            if l.strip() and not l.strip().startswith("//")
        ]
        self.assertNotIn("SideRight(),", cfg_lines)

        spaceright_text = (ags_dir / "modules" / "bar" / "normal" / "spaceright.js").read_text(encoding="utf-8")
        system_text = (ags_dir / "modules" / "bar" / "normal" / "system.js").read_text(encoding="utf-8")
        self.assertIn("toggleControlCenter", spaceright_text)
        self.assertIn("--panel --toggle", spaceright_text)
        self.assertIn("toggleControlCenter", system_text)
        self.assertIn("--panel --toggle", system_text)

        init_session = (Path.home() / ".config" / "hypr" / "scripts" / "init_session.sh").read_text(encoding="utf-8")
        self.assertIn("--panel-daemon", init_session)

        compile_css_py = ags_dir / "scripts" / "compile_css.py"
        py_compile.compile(str(compile_css_py), doraise=True)
        cc_src = compile_css_py.read_text(encoding="utf-8")
        self.assertIn("--force", cc_src)
        self.assertIn("is_cache_up_to_date", cc_src)

        hypr_conf = (Path.home() / ".config" / "hypr" / "hyprland.conf").read_text(encoding="utf-8")
        self.assertIn("layerrule = noanim, backdrop_sr", hypr_conf)
        self.assertIn("layerrule = animation slide top, sideright.*", hypr_conf)

        runner_src = (PROJECT_DIR / "saturno_settings" / "core" / "runner.py").read_text(encoding="utf-8")
        self.assertIn("_hypr_socket_request", runner_src)

        cc_py_src = (PROJECT_DIR / "saturno_settings" / "windows" / "control_center.py").read_text(encoding="utf-8")
        self.assertIn("_overview_inflight", cc_py_src)
        for token in (
            "OFFSCREEN_MARGIN",
            "_apply_parked_geometry",
            "_on_is_active_changed",
            "_start_hypr_event_watch",
            "_ipc_watch_id",
            "_set_surface_input_passthrough",
            "_schedule_tab_prewarm",
            "_ensure_tab_loaded",
        ):
            self.assertIn(token, cc_py_src)

    def test_control_center_embeds_oop_modules(self) -> None:
        from gi.repository import Gio, GLib
        from saturno_settings.windows.control_center import ControlCenterWindow

        tm = ThemeManager()
        reg = build_default_registry(theme_manager=tm)
        app = Adw.Application(application_id="dev.saturno.TestCC", flags=Gio.ApplicationFlags.NON_UNIQUE)
        state: dict[str, object] = {}

        def _on_act(a: Adw.Application) -> None:
            tm.apply()
            cc = ControlCenterWindow(a, reg, tm, initial_tab="notifications", resident=False, start_visible=True)
            state["cc"] = cc
            state["pos"] = cc._current_pos
            state["lsh"] = cc._layer_shell is not None
            if cc._layer_shell is not None:
                state["ns"] = cc._layer_shell.get_namespace(cc)
                state["open_layer"] = cc._layer_shell.get_layer(cc)
                state["is_parked_open"] = cc._is_parked

            def _verify() -> bool:
                for tab_id in ("network", "bluetooth", "audio", "liquid_glass", "saturno", "color_theme"):
                    cc.select_tab(tab_id)
                state["embedded"] = sorted(cc._embedded_modules.keys())
                state["css_errors"] = list(tm.css_errors)

                def _check_layout() -> bool:
                    page = cc._stack.get_visible_child()
                    inner = page.get_first_child() if page is not None else None
                    state["scroll_h"] = inner.get_height() if inner is not None else 0
                    state["stack_h"] = cc._stack.get_height()
                    cc.close_panel()
                    state["hidden_after_close"] = not cc.get_visible()
                    a.quit()
                    return False

                GLib.timeout_add(150, _check_layout)
                return False

            GLib.timeout_add(250, _verify)

        app.connect("activate", _on_act)
        app.run([])

        self.assertEqual(state.get("css_errors"), [])
        self.assertIn(state.get("pos"), ("top", "bottom", "left", "right"))
        if state.get("lsh"):
            self.assertEqual(state.get("ns"), "sideright")
            self.assertFalse(state.get("is_parked_open"))
        self.assertTrue(state.get("hidden_after_close"))
        self.assertGreaterEqual(state.get("scroll_h", 0), 200, f"Embedded ScrolledWindow collapsed: {state}")
        self.assertEqual(
            state.get("embedded"),
            ["audio", "bluetooth", "color_theme", "liquid_glass", "network", "saturno"],
        )

    def test_color_theme_palette_sensitivity_and_wallpaper_scripts(self) -> None:
        import os
        import subprocess
        import tempfile
        from unittest.mock import patch
        from saturno_settings.core.runner import build_clean_env
        from saturno_settings.modules import color_theme as ct

        # build_clean_env must strip LD_PRELOAD so child processes don't inherit libgtk4-layer-shell
        with patch.dict(os.environ, {"LD_PRELOAD": "/tmp/fake.so"}):
            cleaned = build_clean_env()
            self.assertNotIn("LD_PRELOAD", cleaned)
            self.assertEqual(cleaned.get("LC_ALL"), "C")

        # write_color_hex always terminates with newline
        with tempfile.TemporaryDirectory() as tmpdir:
            tmp_color = Path(tmpdir) / "color.txt"
            with patch.object(ct, "COLOR_FILE", tmp_color):
                ct.write_color_hex("#4285F4")
                self.assertEqual(tmp_color.read_text(encoding="utf-8"), "#4285F4\n")

        # Palette group stays sensitive even when auto_wallpaper mode is active
        mod = ct.ColorThemeModule()
        mod.build_page()
        mod._source_mode = "auto_wallpaper"
        mod._sync_source_visibility()
        self.assertTrue(mod._palette_group.get_sensitive())
        for btn in mod._preset_buttons.values():
            self.assertTrue(btn.get_sensitive())

        # Bash syntax check on wallpaper & color scripts
        scripts = [
            Path.home() / ".config" / "ags" / "scripts" / "rings" / "wallset",
            Path.home() / ".config" / "ags" / "scripts" / "color_generation" / "switchwall.sh",
            Path.home() / ".config" / "ags" / "scripts" / "color_generation" / "randomwall.sh",
            Path.home() / ".config" / "ags" / "scripts" / "color_generation" / "switchcolor.sh",
            Path.home() / ".config" / "ags" / "scripts" / "color_generation" / "colorgen.sh",
            Path.home() / ".config" / "ags" / "scripts" / "color_generation" / "applycolor.sh",
        ]
        for script in scripts:
            self.assertTrue(script.exists(), f"Missing script {script}")
            self.assertTrue(os.access(script, os.X_OK), f"Script not executable: {script}")
            proc = subprocess.run(["bash", "-n", str(script)], capture_output=True, text=True, check=False)
            self.assertEqual(proc.returncode, 0, f"{script.name} syntax error: {proc.stderr}")
            if script.name in ("wallset", "switchwall.sh"):
                self.assertNotIn("swww", script.read_text(encoding="utf-8"))
                self.assertNotIn("pkill -f -9 mpvpaper", script.read_text(encoding="utf-8"))

        # mpvpaper-daemon.py syntax + saturno-wall-gpu 60fps & fixed argb awww transition support
        import py_compile
        mpv_daemon_py = Path.home() / ".config" / "ags" / "scripts" / "mpvpaper-daemon.py"
        py_compile.compile(str(mpv_daemon_py), doraise=True)
        mpv_src = mpv_daemon_py.read_text(encoding="utf-8")
        self.assertIn("spawn_awww", mpv_src)
        self.assertIn("--transition-type", mpv_src)
        for token in ("--format", "argb", "--filter", "delay_sec", "spawn_gpu", "saturno-wall-gpu", "_hypr_socket_json"):
            self.assertIn(token, mpv_src, f"Missing {token} in mpvpaper-daemon.py")
        wall_gpu_bin = Path.home() / ".local" / "bin" / "saturno-wall-gpu"
        self.assertTrue(wall_gpu_bin.exists(), f"Missing binary {wall_gpu_bin}")
        self.assertTrue(os.access(wall_gpu_bin, os.X_OK), f"Binary not executable: {wall_gpu_bin}")
        self.assertEqual(ct.WALLPAPER_TRANSITIONS[0][0], "gpu_fade")

        # ColorThemeModule exposes transition controls in both compact & full pages
        self.assertIsNotNone(mod._wall_trans_combo)
        self.assertIsNotNone(mod._wall_trans_dur)
        self.assertIsNotNone(mod._wall_trans_cursor)
        self.assertEqual(mod._wall_trans_combo.get_model().get_n_items(), len(ct.WALLPAPER_TRANSITIONS))
        mod_compact = ct.ColorThemeModule()
        mod_compact.build_compact_page()
        self.assertIsNotNone(mod_compact._wall_trans_combo)

    def test_compact_panel_views_swipe_dismiss_and_settings_focus(self) -> None:
        import json
        from gi.repository import Gio, GLib
        from saturno_settings.app import SaturnoSettingsApp
        from saturno_settings.modules.color_theme import ColorThemeModule
        from saturno_settings.modules.liquid_glass import LiquidGlassModule
        from saturno_settings.modules.saturno import SaturnoModule
        from saturno_settings.windows.control_center import ControlCenterWindow

        # 1. Main app supports HANDLES_COMMAND_LINE so re-launching focuses & switches tabs
        main_app = SaturnoSettingsApp()
        self.assertTrue(bool(main_app.get_flags() & Gio.ApplicationFlags.HANDLES_COMMAND_LINE))

        # 2. Compact pages exist and are slimmer for ColorTheme, LiquidGlass, and Saturno
        ct_mod = ColorThemeModule()
        ct_compact = ct_mod.get_compact_page()
        self.assertIsNot(ct_compact, ct_mod.get_page())

        lg_mod = LiquidGlassModule()
        lg_compact = lg_mod.get_compact_page()
        self.assertEqual(sorted(lg_mod._sliders.keys()), ["frost", "rim", "tint_alpha"])
        lg_full = lg_mod.get_page()
        self.assertIsNot(lg_compact, lg_full)
        self.assertGreater(len(lg_mod._sliders), 3)

        sat_mod = SaturnoModule()
        sat_compact = sat_mod.get_compact_page()
        self.assertIsNone(sat_mod._pinned_group)
        sat_full = sat_mod.get_page()
        self.assertIsNot(sat_compact, sat_full)
        self.assertIsNotNone(sat_mod._pinned_group)

        # Network, Bluetooth, and Audio reuse full get_page() as compact page
        reg = build_default_registry()
        for full_id in ("network", "bluetooth", "audio"):
            m = reg.create_fresh(full_id)
            self.assertIs(m.get_compact_page(), m.get_page())

        # 3. Notification cards render app icon, app name, actions, and Gtk.GestureDrag
        tm = ThemeManager()
        cc_app = Adw.Application(application_id="dev.saturno.TestSwipe", flags=Gio.ApplicationFlags.NON_UNIQUE)
        res_state: dict[str, object] = {}

        def _on_act(a: Adw.Application) -> None:
            tm.apply()
            cc = ControlCenterWindow(a, build_default_registry(tm), tm, resident=False, start_visible=False)
            payload = json.dumps({
                "dnd": False,
                "items": [{
                    "id": 99,
                    "appName": "Firefox",
                    "appEntry": "firefox",
                    "appIcon": "firefox",
                    "image": "",
                    "summary": "Descarga completa",
                    "body": "<b>archivo.zip</b> listo",
                    "time": 1700000000,
                    "actions": [{"id": "open", "label": "Abrir"}],
                }],
            })
            cc._apply_notifications(True, payload, "")
            has_drag = False
            has_icon = False
            has_app_name = False
            has_action_btn = False
            if cc._notif_rows:
                card = cc._notif_rows[0]
                ctrls = card.observe_controllers()
                for i in range(ctrls.get_n_items()):
                    if isinstance(ctrls.get_item(i), Gtk.GestureDrag):
                        has_drag = True
                first_child = card.get_first_child()
                has_icon = first_child is not None and (
                    isinstance(first_child, (Gtk.Image, Gtk.Picture, Adw.Bin))
                )

                def _scan(w: Gtk.Widget) -> None:
                    nonlocal has_app_name, has_action_btn
                    if isinstance(w, Gtk.Label) and "Firefox" in (w.get_text() or ""):
                        has_app_name = True
                    if isinstance(w, Gtk.Button) and w.has_css_class("cc-notif-action-btn"):
                        has_action_btn = True
                    ch = w.get_first_child()
                    while ch is not None:
                        _scan(ch)
                        ch = ch.get_next_sibling()

                _scan(card)

            res_state["has_drag"] = has_drag
            res_state["has_icon"] = has_icon
            res_state["has_app_name"] = has_app_name
            res_state["has_action_btn"] = has_action_btn
            res_state["notif_count"] = len(cc._notif_rows)
            cc.close_panel()
            GLib.idle_add(lambda: (a.quit(), False)[1])

        cc_app.connect("activate", _on_act)
        cc_app.run([])
        self.assertTrue(res_state.get("has_drag"))
        self.assertTrue(res_state.get("has_icon"))
        self.assertTrue(res_state.get("has_app_name"))
        self.assertTrue(res_state.get("has_action_btn"))
        self.assertEqual(res_state.get("notif_count"), 1)

        # 4. cli.py stays free of heavy GTK/gi imports at import time for fast socket toggle
        import subprocess, sys
        proc = subprocess.run(
            [sys.executable, "-c", "import saturno_settings.cli, sys; assert 'gi' not in sys.modules"],
            cwd=str(PROJECT_DIR),
            capture_output=True,
            text=True,
            check=False,
        )
        self.assertEqual(proc.returncode, 0, f"cli.py imported gi eagerly: {proc.stderr}")

    def test_power_module_battery_and_energy_only(self) -> None:
        from saturno_settings.modules.power import PowerModule

        mod = PowerModule()
        self.assertEqual(mod.meta.title, "Batería y energía")
        page = mod.build_page()
        self.assertIsInstance(page, Adw.PreferencesPage)
        self.assertIsNotNone(mod._bat_row)
        self.assertIsNotNone(mod._profile_combo)
        self.assertFalse(hasattr(mod, "_bore_switch"))
        self.assertFalse(hasattr(mod, "_on_bore_toggled"))

        mod._apply_state(
            {"main": {"pct": "88%", "state": "charging", "time": ""}, "extras": [], "profile": "balanced"},
            None,
        )
        self.assertEqual(mod.get_live_summary(), "88% · Cargando")

    def test_updates_module_registry_and_state(self) -> None:
        from saturno_settings.modules.updates import UpdatesModule, parse_flake_lock

        resolved = self.registry.resolve("actualizaciones")
        self.assertIsNotNone(resolved)
        self.assertEqual(resolved.meta.id, "updates")
        self.assertIsNotNone(self.registry.resolve("updates"))

        res = self.registry.search("actualizaciones")
        self.assertTrue(any(r.module_id == "updates" for r in res))

        mod = UpdatesModule()
        self.assertEqual(mod.meta.title, "Actualizaciones del sistema")
        self.assertFalse(hasattr(mod, "_launch_terminal_action"))
        page = mod.build_page()
        self.assertIsInstance(page, Adw.PreferencesPage)
        self.assertIsNotNone(mod._status_row)
        self.assertIsNotNone(mod._reboot_row)
        self.assertIsNotNone(mod._inputs_group)
        self.assertIsNotNone(mod._progress_group)
        self.assertFalse(mod._progress_group.get_visible())
        self.assertIsNotNone(mod._progress_bar)
        self.assertIsNotNone(mod._log_expander)

        inputs = parse_flake_lock()
        self.assertIsInstance(inputs, list)

        mod._apply_state(
            {
                "kernel": "7.3.8-cachyos",
                "active_gen": 8,
                "total_gens": 5,
                "reboot_needed": False,
                "disk": (30.0, 65.0, 95.0),
                "inputs": [
                    {
                        "id": "nixpkgs",
                        "label": "Nixpkgs (paquetes base)",
                        "icon": "package-x-generic-symbolic",
                        "source": "NixOS/nixpkgs",
                        "ref": "nixos-26.11",
                        "rev": "abcdef1",
                        "date": "2026-12-13",
                    }
                ],
                "lock_date": "2026-12-13 20:00",
                "flake_checked": True,
                "flake_updates": [
                    {
                        "id": "nix-cachyos-kernel",
                        "label": "Kernel CachyOS (BORE)",
                        "icon": "computer-symbolic",
                        "rev": "6ee6809",
                        "remote_rev": "999aaaa",
                    }
                ],
                "flatpak_installed": True,
                "flatpak_checked": True,
                "flatpak_updates": [("com.usebottles.bottles", "67.7")],
            },
            None,
        )
        self.assertIn("2 actualizaciones disponibles", mod.get_live_summary())
        self.assertEqual(len(mod._available_rows), 3)  # Instalar todo + kernel + Flatpak
        self.assertFalse(mod._reboot_row.get_visible())

        mod._apply_state(
            {
                "kernel": "7.3.8-cachyos",
                "active_gen": 9,
                "total_gens": 6,
                "reboot_needed": False,
                "disk": (31.0, 64.0, 95.0),
                "inputs": [],
                "lock_date": "2026-12-13 20:05",
                "flake_checked": True,
                "flake_updates": [],
                "flatpak_installed": True,
                "flatpak_checked": True,
                "flatpak_updates": [],
            },
            None,
        )
        self.assertEqual(mod._status_row.get_title(), "Sistema al día")
        self.assertEqual(len(mod._available_rows), 0)

        mod._apply_state(
            {
                "kernel": "7.3.8-cachyos",
                "active_gen": 9,
                "total_gens": 6,
                "reboot_needed": True,
                "disk": (31.0, 64.0, 95.0),
                "inputs": [],
                "lock_date": "2026-12-13 20:05",
                "flake_checked": True,
                "flake_updates": [],
                "flatpak_installed": True,
                "flatpak_checked": True,
                "flatpak_updates": [],
            },
            None,
        )
        self.assertIn("Reinicio pendiente", mod.get_live_summary())
        self.assertTrue(mod._reboot_row.get_visible())

    def test_bluetooth_module_dbus_state_and_discovery_cache(self) -> None:
        from saturno_settings.modules.bluetooth import BluetoothModule, _get_system_bus

        bus1 = _get_system_bus()
        bus2 = _get_system_bus()
        if bus1 is not None:
            self.assertIs(bus1, bus2)
            self.assertFalse(bus1.is_closed())

        mod = BluetoothModule()
        page = mod.build_page()
        self.assertIsInstance(page, Adw.PreferencesPage)
        self.assertIsNotNone(mod._scan_btn)
        self.assertIsNotNone(mod._power_switch)
        self.assertFalse(mod._scan_active)

        # 1. Missing adapter disables switch and scan button
        mod._apply_state(
            {
                "adapter_present": False,
                "adapter_path": None,
                "adapter_alias": "",
                "powered": False,
                "discovering": False,
                "paired": [],
                "available": [],
            },
            None,
        )
        self.assertFalse(mod._power_switch.get_sensitive())
        self.assertFalse(mod._scan_btn.get_sensitive())

        # 2. Powered adapter caches discovered devices across BlueZ StopDiscovery purge
        unnamed = {
            "path": "/org/bluez/hci0/dev_2C_5D_05_97_FD_D3",
            "mac": "2C:5D:05:97:FD:D3",
            "name": "2C-5D-05-97-FD-D3",
            "has_name": False,
            "identifiable": False,
            "connected": False,
            "paired": False,
            "trusted": False,
            "rssi": -55,
            "icon": "bluetooth-symbolic",
        }
        named = {
            "path": "/org/bluez/hci0/dev_AA_BB_CC_DD_EE_FF",
            "mac": "AA:BB:CC:DD:EE:FF",
            "name": "Galaxy Buds",
            "has_name": True,
            "identifiable": True,
            "connected": False,
            "paired": False,
            "trusted": False,
            "rssi": -70,
            "icon": "audio-headphones-symbolic",
        }
        mod._apply_state(
            {
                "adapter_present": True,
                "adapter_path": "/org/bluez/hci0",
                "adapter_alias": "tur",
                "powered": True,
                "discovering": True,
                "paired": [],
                "available": [unnamed, named],
            },
            None,
        )
        self.assertTrue(mod._power_switch.get_sensitive())
        self.assertTrue(mod._scan_btn.get_sensitive())
        self.assertEqual(len(mod._discovered_cache), 2)
        self.assertEqual(mod._hidden_unnamed_count, 1)
        self.assertEqual(len(mod._avail_rows), 1)
        self.assertEqual(mod._avail_rows[0].get_title(), "Galaxy Buds")

        # Subsequent refresh after StopDiscovery returns empty available list -> cache retained
        mod._apply_state(
            {
                "adapter_present": True,
                "adapter_path": "/org/bluez/hci0",
                "adapter_alias": "tur",
                "powered": True,
                "discovering": False,
                "paired": [],
                "available": [],
            },
            None,
        )
        self.assertEqual(len(mod._discovered_cache), 2)
        self.assertEqual(len(mod._avail_rows), 1)
        self.assertEqual(mod._avail_rows[0].get_title(), "Galaxy Buds")

        # Enabling show_unnamed reveals cached unnamed BLE beacons sorted after named ones
        mod._show_unnamed = True
        mod._apply_state(
            {
                "adapter_present": True,
                "adapter_path": "/org/bluez/hci0",
                "adapter_alias": "tur",
                "powered": True,
                "discovering": False,
                "paired": [],
                "available": [],
            },
            None,
        )
        self.assertEqual(mod._hidden_unnamed_count, 0)
        self.assertEqual(len(mod._avail_rows), 2)
        self.assertEqual(mod._avail_rows[0].get_title(), "Galaxy Buds")

        # 3. Powering off clears cache and disables scan button
        mod._apply_state(
            {
                "adapter_present": True,
                "adapter_path": "/org/bluez/hci0",
                "adapter_alias": "tur",
                "powered": False,
                "discovering": False,
                "paired": [],
                "available": [],
            },
            None,
        )
        self.assertEqual(len(mod._discovered_cache), 0)
        self.assertFalse(mod._scan_btn.get_sensitive())

    def test_bluetooth_module_quickshare_and_airdrop_sync(self) -> None:
        from saturno_settings.modules.bluetooth import BluetoothModule

        mod = BluetoothModule()
        entries = {e.title: e for e in mod.get_search_entries()}
        self.assertIn("Quick Share", entries)
        self.assertFalse(entries["Quick Share"].is_coming_soon)
        self.assertIn("AirDrop", entries)
        self.assertFalse(entries["AirDrop"].is_coming_soon)

        page = mod.build_page()
        self.assertIsInstance(page, Adw.PreferencesPage)
        self.assertIsNotNone(mod._qs_switch)
        self.assertIsNotNone(mod._qs_open_btn)
        self.assertIsNotNone(mod._ad_switch)
        self.assertIsNotNone(mod._ad_action_btn)

        # Missing Owly setup shows Instalar button and disables AirDrop switch
        mod._apply_state(
            {
                "adapter_present": True,
                "adapter_path": "/org/bluez/hci0",
                "adapter_alias": "tur",
                "powered": True,
                "discovering": False,
                "paired": [],
                "available": [],
                "quick_share": {
                    "installed": True,
                    "running": True,
                    "visible": True,
                    "device_name": "tur",
                },
                "airdrop": {
                    "installed": False,
                    "daemon_active": False,
                    "active": False,
                    "state": "not_installed",
                    "detail": "",
                },
            },
            None,
        )
        self.assertTrue(mod._qs_switch.get_sensitive())
        self.assertTrue(mod._qs_switch.get_active())
        self.assertIn("tur", mod._qs_switch.get_subtitle())
        self.assertFalse(mod._ad_switch.get_sensitive())
        self.assertFalse(mod._ad_switch.get_active())
        self.assertEqual(mod._ad_action_btn.get_label(), "Instalar")

        # Ready Owly state switches button to Enviar and enables AirDrop switch
        mod._apply_state(
            {
                "adapter_present": True,
                "adapter_path": "/org/bluez/hci0",
                "adapter_alias": "tur",
                "powered": False,
                "discovering": False,
                "paired": [],
                "available": [],
                "quick_share": {
                    "installed": True,
                    "running": True,
                    "visible": False,
                    "device_name": "tur",
                },
                "airdrop": {
                    "installed": True,
                    "daemon_active": True,
                    "active": True,
                    "state": "ready",
                    "detail": "Visible (sin Wi-Fi)",
                },
            },
            None,
        )
        self.assertFalse(mod._qs_switch.get_active())
        self.assertIn("Oculto", mod._qs_switch.get_subtitle())
        self.assertTrue(mod._ad_switch.get_sensitive())
        self.assertTrue(mod._ad_switch.get_active())
        self.assertEqual(mod._ad_action_btn.get_label(), "Enviar")
        self.assertIn("Intel AX211", mod._ad_switch.get_subtitle())

    def test_bluetooth_codecs_and_audio_multi_output_latency(self) -> None:
        from saturno_settings.modules.audio import (
            AudioModule,
            format_latency_label,
            parse_pw_dump_audio,
            parse_pw_top_latencies,
            render_multi_output_conf,
        )
        from saturno_settings.modules.bluetooth import (
            parse_bluez_audio_cards,
            render_wireplumber_bt_conf,
        )

        # 1. WirePlumber BT codec config generation (LE Audio + LDAC + SBC-XQ)
        conf_le = render_wireplumber_bt_conf(
            {"ldac_quality": "hq", "enable_sbc_xq": True, "enable_msbc": True, "enable_le_audio": True}
        )
        self.assertIn("bap_sink", conf_le)
        self.assertIn("bap_source", conf_le)
        self.assertIn('bluez5.a2dp.ldac.quality = "hq"', conf_le)
        self.assertIn("bluez5.enable-sbc-xq = true", conf_le)

        conf_no_le = render_wireplumber_bt_conf(
            {"ldac_quality": "sq", "enable_sbc_xq": False, "enable_msbc": False, "enable_le_audio": False}
        )
        self.assertNotIn("bap_sink", conf_no_le)
        self.assertIn("bluez5.enable-sbc-xq = false", conf_no_le)
        self.assertIn('bluez5.a2dp.ldac.quality = "sq"', conf_no_le)

        # 2. pw-top latency parser (handles both comma and dot decimal formats, keeps last snapshot)
        pw_top_sample = (
            "S   ID  QUANT   RATE    WAIT    BUSY   W/Q   B/Q  ERR FORMAT           NAME\n"
            "S   48      0      0    ---     ---   ---   ---     0                  bluez_output.F0\n"
            "S   ID  QUANT   RATE    WAIT    BUSY   W/Q   B/Q  ERR FORMAT           NAME\n"
            "R   48   2048  48000  77,7us  28,0us  0,00  0,00    0    S16LE 2 48000 bluez_output.F0\n"
            "R   57   1024  48000  1.50ms  0.25ms  0.01  0.00    0    S32LE 2 48000 alsa_output.hdmi\n"
        )
        top_map = parse_pw_top_latencies(pw_top_sample)
        self.assertIn(48, top_map)
        self.assertEqual(top_map[48]["state"], "R")
        self.assertAlmostEqual(top_map[48]["quantum_ms"], 42.67, places=2)
        self.assertAlmostEqual(top_map[57]["wait_ms"], 1.5, places=2)

        # 3. pw-dump audio + bluez card parsers
        pw_dump_sample = [
            {
                "id": 42,
                "type": "PipeWire:Interface:Metadata",
                "props": {"metadata.name": "default"},
                "metadata": [
                    {"subject": 0, "key": "default.audio.sink", "value": {"name": "bluez_output.F0"}},
                    {"subject": 0, "key": "default.audio.source", "value": {"name": "alsa_input.mic"}},
                ],
            },
            {
                "id": 61,
                "type": "PipeWire:Interface:Device",
                "info": {
                    "props": {"device.api": "bluez5", "device.description": "Sala de estar"},
                    "params": {
                        "EnumProfile": [
                            {"index": 131073, "name": "a2dp-sink", "description": "A2DP Sink (SBC)"},
                            {"index": 131074, "name": "a2dp-sink-sbc_xq", "description": "A2DP Sink (SBC-XQ)"},
                            {"index": 131075, "name": "a2dp-sink-ldac", "description": "A2DP Sink (LDAC)"},
                        ],
                        "Profile": [{"index": 131073, "name": "a2dp-sink", "description": "A2DP Sink (SBC)"}],
                    },
                },
            },
            {
                "id": 48,
                "type": "PipeWire:Interface:Node",
                "info": {
                    "state": "running",
                    "props": {
                        "media.class": "Audio/Sink",
                        "node.name": "bluez_output.F0",
                        "node.description": "Sala de estar",
                        "device.id": 61,
                        "api.bluez5.codec": "sbc",
                    },
                    "params": {
                        "Latency": [{"direction": "Input", "minNs": 322854166}],
                        "ProcessLatency": [{"ns": 0}],
                    },
                },
            },
            {
                "id": 57,
                "type": "PipeWire:Interface:Node",
                "info": {
                    "state": "suspended",
                    "props": {
                        "media.class": "Audio/Sink",
                        "node.name": "alsa_output.hdmi",
                        "node.description": "HDMI Stereo",
                        "device.id": 49,
                    },
                    "params": {
                        "Latency": [{"direction": "Input", "minNs": 0}],
                        "ProcessLatency": [{"ns": 150000000}],
                    },
                },
            },
        ]
        cards = parse_bluez_audio_cards(pw_dump_sample)
        self.assertEqual(len(cards), 1)
        self.assertEqual(cards[0]["name"], "Sala de estar")
        self.assertEqual(len(cards[0]["profiles"]), 3)
        self.assertAlmostEqual(cards[0]["latency_ms"], 322.9, places=1)

        sinks, _sources = parse_pw_dump_audio(pw_dump_sample, top_map)
        self.assertEqual(len(sinks), 2)
        bt_sink = next(s for s in sinks if s["id"] == "48")
        hdmi_sink = next(s for s in sinks if s["id"] == "57")
        self.assertTrue(bt_sink["default"])
        self.assertAlmostEqual(bt_sink["reported_ms"], 322.9, places=1)
        self.assertGreater(bt_sink["quantum_ms"], 40.0)
        self.assertGreater(bt_sink["total_ms"], 360.0)
        self.assertIn("365.", format_latency_label(bt_sink))
        self.assertAlmostEqual(hdmi_sink["offset_ms"], 150.0, places=1)

        # 4. Multi-output PipeWire config generation
        multi_conf = render_multi_output_conf(["alsa_output.hdmi", "bluez_output.F0"], auto_compensate=True)
        self.assertIn("libpipewire-module-combine-stream", multi_conf)
        self.assertIn("combine.latency-compensate = true", multi_conf)
        self.assertIn('node.name = "saturno_multi_output"', multi_conf)
        self.assertIn('node.name = "alsa_output.hdmi"', multi_conf)
        self.assertIn('node.name = "bluez_output.F0"', multi_conf)

        # 5. AudioModule renders multi-output rows with ms readout
        audio_mod = AudioModule()
        page = audio_mod.build_page()
        self.assertIsInstance(page, Adw.PreferencesPage)
        audio_mod._apply_state(
            {
                "out_pct": 55,
                "out_muted": False,
                "in_pct": 100,
                "in_muted": False,
                "sinks": sinks,
                "sources": [],
                "multi_prefs": {
                    "enabled": False,
                    "selected_sinks": ["alsa_output.hdmi", "bluez_output.F0"],
                    "auto_compensate": True,
                    "offsets_ms": {"alsa_output.hdmi": 150},
                },
                "multi_service_active": False,
            },
            None,
        )
        self.assertEqual(len(audio_mod._multi_sink_rows), 2)
        self.assertIn("ms", audio_mod._multi_sink_rows[0].get_subtitle())

    def test_network_module_saved_modify_and_forget(self) -> None:
        from saturno_settings.modules.network import (
            NetworkModule,
            build_add_hidden_wifi_commands,
            build_modify_commands,
            match_saved_wifi,
            parse_connection_details,
            parse_freq_band,
            parse_saved_connections,
            split_nmcli_terse,
        )

        # 1. split_nmcli_terse handles escaped colons and backslashes
        parts = split_nmcli_terse(r"yes:My\:Net\\Home:72:WPA2:5540 MHz")
        self.assertEqual(parts, ["yes", r"My:Net\Home", "72", "WPA2", "5540 MHz"])
        self.assertEqual(parse_freq_band("2437 MHz"), "2.4 GHz")
        self.assertEqual(parse_freq_band("5540 MHz"), "5 GHz")
        self.assertEqual(parse_freq_band("6115 MHz"), "6 GHz")

        # 2. parse_saved_connections & match_saved_wifi
        conn_out = (
            "lo:uuid-lo:loopback:lo:yes:yes\n"
            "MiRedCasa:uuid-w1:802-11-wireless:wlo1:yes:yes\n"
            "MiRedCasa 1:uuid-w2:802-11-wireless::no:no\n"
            "Cafe\\:WiFi:uuid-w3:802-11-wireless::yes:no\n"
            "Wired connection 1:uuid-eth:802-3-ethernet::yes:no\n"
        )
        ssid_out = (
            "connection.uuid:uuid-w1\n"
            "802-11-wireless.ssid:MiRed\n\n"
            "connection.uuid:uuid-w2\n"
            "802-11-wireless.ssid:MiRed\n\n"
            "connection.uuid:uuid-w3\n"
            "802-11-wireless.ssid:Cafe\\:WiFi\n"
        )
        saved = parse_saved_connections(conn_out, ssid_out)
        self.assertEqual(len(saved), 4)
        self.assertTrue(all(c["type"] != "loopback" for c in saved))
        self.assertEqual(saved[0]["uuid"], "uuid-w1")
        self.assertEqual(saved[0]["ssid"], "MiRed")

        m1 = match_saved_wifi("MiRed", saved, active_uuid="uuid-w2")
        self.assertIsNotNone(m1)
        self.assertEqual(m1["uuid"], "uuid-w2")
        m2 = match_saved_wifi("MiRed", saved)
        self.assertIsNotNone(m2)
        self.assertEqual(m2["uuid"], "uuid-w1")
        m3 = match_saved_wifi("Cafe:WiFi", saved)
        self.assertIsNotNone(m3)
        self.assertEqual(m3["uuid"], "uuid-w3")
        self.assertIsNone(match_saved_wifi("UnknownSSID", saved))

        # 3. parse_connection_details (Wi-Fi + runtime IP4)
        show_wifi = (
            "connection.id:MiRedCasa\n"
            "connection.uuid:uuid-w1\n"
            "connection.type:802-11-wireless\n"
            "connection.autoconnect:yes\n"
            "connection.autoconnect-priority:5\n"
            "connection.metered:no\n"
            "802-11-wireless.ssid:MiRed\n"
            "802-11-wireless.hidden:yes\n"
            "802-11-wireless.cloned-mac-address:random\n"
            "802-11-wireless-security.key-mgmt:wpa-psk\n"
            "ipv4.method:manual\n"
            "ipv4.addresses:192.168.1.50/24\n"
            "ipv4.gateway:192.168.1.1\n"
            "ipv4.dns:1.1.1.1,8.8.8.8\n"
            "ipv4.ignore-auto-dns:yes\n"
            "ipv6.method:disabled\n"
            "GENERAL.DEVICES:wlo1\n"
            "IP4.ADDRESS[1]:192.168.1.50/24\n"
            "IP4.GATEWAY:192.168.1.1\n"
            "IP4.DNS[1]:1.1.1.1\n"
        )
        det = parse_connection_details(show_wifi, psk="secreto123")
        self.assertEqual(det["id"], "MiRedCasa")
        self.assertTrue(det["autoconnect"])
        self.assertEqual(det["autoconnect_priority"], 5)
        self.assertEqual(det["metered"], "no")
        self.assertTrue(det["hidden"])
        self.assertEqual(det["cloned_mac"], "random")
        self.assertEqual(det["key_mgmt"], "wpa-psk")
        self.assertEqual(det["psk"], "secreto123")
        self.assertEqual(det["ipv4_method"], "manual")
        self.assertEqual(det["ipv4_addresses"], "192.168.1.50/24")
        self.assertEqual(det["ipv4_dns"], "1.1.1.1, 8.8.8.8")
        self.assertTrue(det["ipv4_ignore_auto_dns"])
        self.assertEqual(det["ipv6_method"], "disabled")
        self.assertEqual(det["runtime_device"], "wlo1")
        self.assertEqual(det["runtime_ip4"], ["192.168.1.50/24"])

        # 4. build_modify_commands: valid static IPv4 + DNS + PSK + MAC
        cmds, err = build_modify_commands("uuid-w1", det, dict(det))
        self.assertIsNone(err)
        self.assertEqual(len(cmds), 1)
        flat = cmds[0]
        self.assertIn("ipv4.method", flat)
        self.assertEqual(flat[flat.index("ipv4.method") + 1], "manual")
        self.assertEqual(flat[flat.index("ipv4.dns") + 1], "1.1.1.1,8.8.8.8")
        self.assertEqual(flat[flat.index("802-11-wireless-security.psk") + 1], "secreto123")

        # Switching back to DHCP + Open removes security section and clears static IP
        to_open_dhcp = dict(det, key_mgmt="", psk="", ipv4_method="auto", ipv4_dns="", ipv4_ignore_auto_dns=True)
        cmds_open, err_open = build_modify_commands("uuid-w1", det, to_open_dhcp)
        self.assertIsNone(err_open)
        self.assertEqual(len(cmds_open), 2)
        self.assertEqual(cmds_open[0][-2:], ["remove", "802-11-wireless-security"])
        self.assertEqual(cmds_open[1][cmds_open[1].index("ipv4.addresses") + 1], "")
        self.assertEqual(cmds_open[1][cmds_open[1].index("ipv4.ignore-auto-dns") + 1], "no")

        # Enterprise wpa-eap is preserved untouched
        det_eap = dict(det, key_mgmt="wpa-eap", psk="")
        cmds_eap, err_eap = build_modify_commands("uuid-w1", det_eap, dict(det_eap, key_mgmt=""))
        self.assertIsNone(err_eap)
        self.assertEqual(len(cmds_eap), 1)
        self.assertNotIn("802-11-wireless-security.key-mgmt", cmds_eap[0])

        # Validation errors
        _, err_id = build_modify_commands("uuid-w1", det, dict(det, id="  "))
        self.assertIsNotNone(err_id)
        _, err_psk = build_modify_commands("uuid-w1", det, dict(det, psk="1234"))
        self.assertIsNotNone(err_psk)
        _, err_cidr = build_modify_commands("uuid-w1", det, dict(det, ipv4_addresses="192.168.1.50"))
        self.assertIsNotNone(err_cidr)
        _, err_dns = build_modify_commands("uuid-w1", det, dict(det, ipv4_dns="999.999.1.1"))
        self.assertIsNotNone(err_dns)
        _, err_mac = build_modify_commands("uuid-w1", det, dict(det, cloned_mac="bad-mac"))
        self.assertIsNotNone(err_mac)

        # 5. build_add_hidden_wifi_commands
        add_cmd, add_err = build_add_hidden_wifi_commands("OcultaLab", "sae", "claveSegura", hidden=True, autoconnect=True)
        self.assertIsNone(add_err)
        self.assertIn("wifi.hidden", add_cmd)
        self.assertEqual(add_cmd[add_cmd.index("wifi-sec.key-mgmt") + 1], "sae")
        _, add_empty = build_add_hidden_wifi_commands("", "", "")
        self.assertIsNotNone(add_empty)
        _, add_short = build_add_hidden_wifi_commands("Test", "wpa-psk", "123")
        self.assertIsNotNone(add_short)

        # 6. NetworkModule UI renders saved connections, active edit button & search hits
        mod = NetworkModule()
        page = mod.build_page()
        self.assertIsInstance(page, Adw.PreferencesPage)
        mod._apply_state(
            {
                "wifi_on": True,
                "active_conn": "MiRedCasa",
                "active_uuid": "uuid-w1",
                "ip_addr": "192.168.1.50",
                "networks": [
                    {"ssid": "MiRed", "active": True, "signal": 84, "security": "WPA2", "band": "5 GHz"},
                    {"ssid": "Cafe:WiFi", "active": False, "signal": 62, "security": "WPA2", "band": "2.4 GHz"},
                ],
                "saved_conns": saved,
            },
            None,
        )
        self.assertTrue(mod._active_edit_btn.get_visible())
        self.assertEqual(len(mod._network_rows), 2)
        self.assertEqual(len(mod._saved_rows), 4)
        self.assertIn("Guardada", mod._network_rows[1].get_subtitle())

        res_forget = self.registry.search("olvidar")
        self.assertTrue(any(r.module_id == "network" for r in res_forget))
        res_mod = self.registry.search("modificar")
        self.assertTrue(any(r.module_id == "network" for r in res_mod))

    def test_about_hardware_diagnostics_shortcut(self) -> None:
        import os
        from saturno_settings.core.runner import build_gui_env
        from saturno_settings.modules.system_stubs import (
            AboutModule,
            resolve_task_manager_command,
        )

        old_preload = os.environ.get("LD_PRELOAD")
        try:
            os.environ["LD_PRELOAD"] = "/tmp/libgtk4-layer-shell.so.0"
            gui_env = build_gui_env()
            self.assertNotIn("LD_PRELOAD", gui_env)
            self.assertNotEqual(gui_env.get("LC_ALL"), "C")
        finally:
            if old_preload is None:
                os.environ.pop("LD_PRELOAD", None)
            else:
                os.environ["LD_PRELOAD"] = old_preload

        resolved = resolve_task_manager_command()
        self.assertIsNotNone(resolved)
        assert resolved is not None
        name, cmd = resolved
        self.assertEqual(name, "Mission Center")
        self.assertTrue(len(cmd) >= 1)

        mod = AboutModule()
        page = mod.build_page()
        self.assertIsInstance(page, Adw.PreferencesPage)
        self.assertIsNotNone(mod._diag_row)
        self.assertNotIsInstance(mod._diag_row, ComingSoonRow)
        self.assertEqual(mod._diag_row.get_title(), "Diagnóstico de hardware y sensores")
        self.assertTrue(mod._diag_btn.get_sensitive())

        for query in ("administrador de tareas", "sensores"):
            hits = self.registry.search(query)
            self.assertTrue(
                any(r.module_id == "about" and not r.is_coming_soon for r in hits),
                f"Expected non-coming-soon about hit for '{query}'",
            )

    def test_network_modals_render_inline_without_spawning_windows(self) -> None:
        from gi.repository import Gio, GLib
        from saturno_settings.windows.control_center import ControlCenterWindow
        from saturno_settings.windows.main_window import AndroidMainWindow

        sample_details = {
            "id": "MiRedCasa",
            "uuid": "uuid-w1",
            "type": "802-11-wireless",
            "autoconnect": True,
            "autoconnect_priority": 0,
            "metered": "unknown",
            "ssid": "MiRed",
            "hidden": False,
            "cloned_mac": "",
            "key_mgmt": "wpa-psk",
            "psk": "secreto123",
            "ipv4_method": "auto",
            "ipv4_addresses": "",
            "ipv4_gateway": "",
            "ipv4_dns": "",
            "ipv4_ignore_auto_dns": False,
            "ipv6_method": "auto",
            "runtime_device": "wlo1",
            "runtime_ip4": ["192.168.1.50/24"],
            "runtime_gw4": "192.168.1.1",
            "runtime_dns4": ["1.1.1.1"],
        }

        # 1. AndroidMainWindow
        tm = ThemeManager()
        main_app = Adw.Application(application_id="dev.saturno.TestInlineMain", flags=Gio.ApplicationFlags.NON_UNIQUE)
        main_res: dict[str, object] = {}

        def _on_main(a: Adw.Application) -> None:
            tm.apply()
            reg = build_default_registry(tm)
            win = AndroidMainWindow(a, reg, tm, initial_module_id="network")
            win.present()

            def _check() -> bool:
                before = Gtk.Window.get_toplevels().get_n_items()
                net_mod = win._current_module
                net_mod._present_modify_dialog(sample_details, True)
                main_res["has_mod"] = win._modal_overlay.has_modals()
                main_res["tl_mod"] = Gtk.Window.get_toplevels().get_n_items() - before

                net_mod._confirm_forget_network("uuid-w1", "MiRedCasa")
                main_res["tl_forget"] = Gtk.Window.get_toplevels().get_n_items() - before

                win._modal_overlay.close_top()
                main_res["after_close_one"] = win._modal_overlay.has_modals()
                win._modal_overlay.close_top()
                main_res["after_close_all"] = win._modal_overlay.has_modals()

                net_mod._open_add_hidden_dialog()
                main_res["has_hidden"] = win._modal_overlay.has_modals()
                main_res["tl_hidden"] = Gtk.Window.get_toplevels().get_n_items() - before
                win._modal_overlay.close_all()
                main_res["after_clear"] = win._modal_overlay.has_modals()
                a.quit()
                return False

            GLib.timeout_add(150, _check)

        main_app.connect("activate", _on_main)
        main_app.run([])
        self.assertTrue(main_res.get("has_mod"))
        self.assertEqual(main_res.get("tl_mod"), 0)
        self.assertEqual(main_res.get("tl_forget"), 0)
        self.assertTrue(main_res.get("after_close_one"))
        self.assertFalse(main_res.get("after_close_all"))
        self.assertTrue(main_res.get("has_hidden"))
        self.assertEqual(main_res.get("tl_hidden"), 0)
        self.assertFalse(main_res.get("after_clear"))

        # 2. ControlCenterWindow (non-resizable)
        cc_app = Adw.Application(application_id="dev.saturno.TestInlineCC", flags=Gio.ApplicationFlags.NON_UNIQUE)
        cc_res: dict[str, object] = {}

        def _on_cc(a: Adw.Application) -> None:
            tm.apply()
            cc = ControlCenterWindow(a, build_default_registry(tm), tm, initial_tab="network", resident=False, start_visible=True)

            def _check_cc() -> bool:
                before = Gtk.Window.get_toplevels().get_n_items()
                net_mod = cc._embedded_modules["network"]
                net_mod._present_modify_dialog(sample_details, True)
                cc_res["has_mod"] = cc._modal_overlay.has_modals()
                cc_res["tl_mod"] = Gtk.Window.get_toplevels().get_n_items() - before

                net_mod._confirm_forget_network("uuid-w1", "MiRedCasa")
                cc_res["tl_forget"] = Gtk.Window.get_toplevels().get_n_items() - before

                net_mod._open_add_hidden_dialog()
                cc_res["tl_hidden"] = Gtk.Window.get_toplevels().get_n_items() - before

                # Escape closes top modal without closing the panel
                cc._on_escape()
                cc_res["panel_still_open"] = cc._is_open
                cc_res["still_has_modals"] = cc._modal_overlay.has_modals()

                cc.close_panel()
                cc_res["cleared_on_close"] = not cc._modal_overlay.has_modals()
                GLib.idle_add(lambda: (a.quit(), False)[1])
                return False

            GLib.timeout_add(200, _check_cc)

        cc_app.connect("activate", _on_cc)
        cc_app.run([])
        self.assertTrue(cc_res.get("has_mod"))
        self.assertEqual(cc_res.get("tl_mod"), 0)
        self.assertEqual(cc_res.get("tl_forget"), 0)
        self.assertEqual(cc_res.get("tl_hidden"), 0)
        self.assertTrue(cc_res.get("panel_still_open"))
        self.assertTrue(cc_res.get("still_has_modals"))
        self.assertTrue(cc_res.get("cleared_on_close"))

    def test_notification_bar_counter_and_swipe_no_squish(self) -> None:
        from gi.repository import Gio, GLib
        from saturno_settings.windows.control_center import ControlCenterWindow, _SwipeListBox

        # 1. AGS bar badge syncs from live Notifications list (decreases on close/clear)
        js = (Path.home() / ".config" / "ags" / "modules" / ".commonwidgets" / "statusicons.js").read_text(encoding="utf-8")
        start = js.index("export const NotificationIndicator")
        end = js.index("export const BluetoothIndicator")
        block = js[start:end]
        self.assertIn("Notifications.notifications", block)
        self.assertIn("'closed'", block)
        self.assertIn("'changed'", block)
        self.assertNotIn("unreadCount++", block)

        # 2. Swiping translates the card instead of squishing it with margins
        tm = ThemeManager()
        app = Adw.Application(application_id="dev.saturno.TestSwipeNoSquish", flags=Gio.ApplicationFlags.NON_UNIQUE)
        res: dict[str, object] = {}

        def _on_act(a: Adw.Application) -> None:
            tm.apply()
            cc = ControlCenterWindow(a, build_default_registry(tm), tm, resident=False, start_visible=False)
            payload = json.dumps({"dnd": False, "items": [{
                "id": 7, "appName": "Test", "summary": "Hola", "body": "x", "time": 0, "actions": [],
            }]})
            cc._apply_notifications(True, payload, "")
            card = cc._notif_rows[0]
            res["is_swipe_box"] = isinstance(cc._notif_list_box, _SwipeListBox)
            res["overflow_hidden"] = cc._notif_list_box.get_overflow() == Gtk.Overflow.HIDDEN
            cc._set_card_swipe(card, 140.0, 0.4)
            res["swipe_x"] = card._swipe_x
            res["margins"] = (card.get_margin_start(), card.get_margin_end())
            cc._remove_notification_card(card, None)
            res["empty_after"] = len(cc._notif_rows) == 1 and cc._notif_rows[0] is not card
            GLib.idle_add(lambda: (a.quit(), False)[1])

        app.connect("activate", _on_act)
        app.run([])
        self.assertTrue(res.get("is_swipe_box"))
        self.assertTrue(res.get("overflow_hidden"))
        self.assertEqual(res.get("swipe_x"), 140.0)
        self.assertEqual(res.get("margins"), (0, 0))
        self.assertTrue(res.get("empty_after"))

    def test_screen_recorder_core_and_control_center_ui(self) -> None:
        import tempfile
        from gi.repository import Gio, GLib
        from saturno_settings.core.screen_recorder import (
            DEFAULT_RECORDER_PREFS,
            build_wf_recorder_cmd,
            format_duration,
            load_recorder_prefs,
            parse_wpctl_node_name,
            save_recorder_prefs,
        )
        from saturno_settings.windows.control_center import ControlCenterWindow

        # 1. Prefs persistence & sanitization
        with tempfile.TemporaryDirectory() as tmpdir:
            prefs_path = Path(tmpdir) / "screen_recorder.json"
            self.assertEqual(load_recorder_prefs(prefs_path), DEFAULT_RECORDER_PREFS)
            saved = save_recorder_prefs(
                {"area": "region", "audio": "mic", "fps": 30, "countdown": 3},
                prefs_path,
            )
            self.assertEqual(saved, {"area": "region", "audio": "mic", "fps": 30, "countdown": 3})
            self.assertEqual(load_recorder_prefs(prefs_path), saved)

            invalid = save_recorder_prefs(
                {"area": "bogus", "audio": "invalid", "fps": 999, "countdown": 42},
                prefs_path,
            )
            self.assertEqual(invalid, DEFAULT_RECORDER_PREFS)

        # 2. Pure helpers
        self.assertEqual(format_duration(0), "00:00")
        self.assertEqual(format_duration(72), "01:12")
        self.assertEqual(format_duration(3661), "1:01:01")
        self.assertEqual(
            parse_wpctl_node_name('  * node.name = "bluez_output.F0_EF_86_8C_52_20.1"\n'),
            "bluez_output.F0_EF_86_8C_52_20.1",
        )
        self.assertIsNone(parse_wpctl_node_name("no node here"))

        cmd_fs = build_wf_recorder_cmd(
            Path("/tmp/out.mp4"),
            output_name="HDMI-A-1",
            audio_device="bluez_output.F0.monitor",
            fps=60,
        )
        self.assertIn("-o", cmd_fs)
        self.assertIn("HDMI-A-1", cmd_fs)
        self.assertNotIn("-g", cmd_fs)
        self.assertIn("--audio=bluez_output.F0.monitor", cmd_fs)
        self.assertEqual(cmd_fs[-2:], ["-f", "/tmp/out.mp4"])

        cmd_reg = build_wf_recorder_cmd(
            Path("/tmp/reg.mp4"),
            geometry="10,20 800x600",
            output_name="HDMI-A-1",
            audio_device="alsa_input.mic",
            fps=30,
        )
        self.assertIn("-g", cmd_reg)
        self.assertIn("10,20 800x600", cmd_reg)
        self.assertNotIn("-o", cmd_reg)
        self.assertIn("-r", cmd_reg)
        self.assertIn("30", cmd_reg)
        self.assertIn("--audio=alsa_input.mic", cmd_reg)

        # 3. ControlCenterWindow quick toggle, inline modal & live recording banner
        tm = ThemeManager()
        app = Adw.Application(application_id="dev.saturno.TestScreenRec", flags=Gio.ApplicationFlags.NON_UNIQUE)
        ui_res: dict[str, object] = {}

        def _on_act(a: Adw.Application) -> None:
            tm.apply()
            cc = ControlCenterWindow(a, build_default_registry(tm), tm, resident=False, start_visible=True)

            def _check() -> bool:
                ui_res["css_errors"] = list(tm.css_errors)
                ui_res["has_record_btn"] = "record" in cc._toggle_buttons
                ui_res["banner_initially_hidden"] = not cc._rec_banner.get_visible()

                before_tls = Gtk.Window.get_toplevels().get_n_items()
                cc._open_record_modal()
                ui_res["modal_open"] = cc._modal_overlay.has_modals()
                ui_res["extra_toplevels"] = Gtk.Window.get_toplevels().get_n_items() - before_tls
                cc._modal_overlay.close_all()

                cc._on_recorder_state_changed({
                    "state": "recording",
                    "recording": True,
                    "elapsed_sec": 12,
                    "mode_summary": "Pantalla completa · Audio del sistema",
                    "countdown_remaining": 0,
                })
                rec_btn = cc._toggle_buttons["record"]
                ui_res["banner_visible_rec"] = cc._rec_banner.get_visible()
                ui_res["btn_has_rec_cls"] = rec_btn.has_css_class("is-recording")
                ui_res["btn_icon_rec"] = rec_btn.get_icon_name()
                ui_res["banner_text"] = cc._rec_banner_title.get_text()

                cc._on_recorder_state_changed({
                    "state": "idle",
                    "recording": False,
                    "elapsed_sec": 0,
                    "mode_summary": "",
                    "countdown_remaining": 0,
                })
                ui_res["banner_hidden_idle"] = not cc._rec_banner.get_visible()
                ui_res["btn_no_rec_cls"] = not rec_btn.has_css_class("is-recording")
                ui_res["btn_icon_idle"] = rec_btn.get_icon_name()

                cc.close_panel()
                GLib.idle_add(lambda: (a.quit(), False)[1])
                return False

            GLib.timeout_add(150, _check)

        app.connect("activate", _on_act)
        app.run([])

        self.assertEqual(ui_res.get("css_errors"), [])
        self.assertTrue(ui_res.get("has_record_btn"))
        self.assertTrue(ui_res.get("banner_initially_hidden"))
        self.assertTrue(ui_res.get("modal_open"))
        self.assertEqual(ui_res.get("extra_toplevels"), 0)
        self.assertTrue(ui_res.get("banner_visible_rec"))
        self.assertTrue(ui_res.get("btn_has_rec_cls"))
        self.assertEqual(ui_res.get("btn_icon_rec"), "media-playback-stop-symbolic")
        self.assertIn("00:12", str(ui_res.get("banner_text")))
        self.assertTrue(ui_res.get("banner_hidden_idle"))
        self.assertTrue(ui_res.get("btn_no_rec_cls"))
        self.assertEqual(ui_res.get("btn_icon_idle"), "media-record-symbolic")

    def test_control_center_backdrop_and_rapid_click_guards(self) -> None:
        import subprocess

        cc_src = (PROJECT_DIR / "saturno_settings" / "windows" / "control_center.py").read_text(encoding="utf-8")
        self.assertIn("L.set_exclusive_zone(backdrop, 0)", cc_src)
        self.assertIn("(L.Edge.TOP, L.Edge.BOTTOM, L.Edge.LEFT, L.Edge.RIGHT)", cc_src)
        self.assertIn("bwin.set_visible(False)", cc_src)
        self.assertNotIn("L.set_exclusive_zone(backdrop, -1)", cc_src)

        ags_bar_dir = Path.home() / ".config" / "ags" / "modules" / "bar" / "normal"
        spaceright_js = ags_bar_dir / "spaceright.js"
        system_js = ags_bar_dir / "system.js"

        proc = subprocess.run(
            ["node", "--check", str(spaceright_js), str(system_js)],
            capture_output=True,
            text=True,
            check=False,
        )
        self.assertEqual(proc.returncode, 0, f"AGS bar JS syntax error: {proc.stderr}")

        for path in (spaceright_js, system_js):
            txt = path.read_text(encoding="utf-8")
            self.assertIn("Gdk.EventType.BUTTON_PRESS", txt)
            self.assertIn("Gdk.EventType.TOUCH_END", txt)
            self.assertNotIn("_2BUTTON_PRESS", txt)

    def test_panel_daemon_boot_recovery_and_ipc_ping(self) -> None:
        import json
        import os
        import socket
        import subprocess
        import tempfile
        import threading
        from unittest.mock import MagicMock, patch

        from saturno_settings import cli
        from saturno_settings.app import SaturnoSettingsApp
        from saturno_settings.core.runner import build_clean_env, build_gui_env

        # 1. --monitor CLI flag parsing
        args = parse_args(["--panel", "--toggle", "--monitor", "HDMI-A-1"])
        self.assertTrue(args.panel)
        self.assertTrue(args.toggle)
        self.assertEqual(args.monitor, "HDMI-A-1")

        # 2. _is_current_session_daemon validates active Hyprland + Wayland identity
        with patch.dict(
            os.environ,
            {"HYPRLAND_INSTANCE_SIGNATURE": "sig_cur", "WAYLAND_DISPLAY": "wayland-1"},
        ):
            self.assertTrue(
                cli._is_current_session_daemon(
                    {"ok": True, "pid": 123, "hypr_sig": "sig_cur", "wayland": "wayland-1"}
                )
            )
            self.assertFalse(
                cli._is_current_session_daemon(
                    {"ok": True, "pid": 123, "hypr_sig": "sig_old", "wayland": "wayland-1"}
                )
            )
            self.assertFalse(
                cli._is_current_session_daemon(
                    {"ok": True, "pid": 123, "hypr_sig": "sig_cur", "wayland": "wayland-9"}
                )
            )
            self.assertFalse(cli._is_current_session_daemon(None))

        # 3. _ping_panel_socket & _try_panel_socket_ipc against live vs closed temp UNIX socket
        with tempfile.TemporaryDirectory() as tmpdir:
            sock_path = Path(tmpdir) / "saturno-panel.sock"
            with patch.object(cli, "PANEL_SOCKET_PATH", sock_path):
                self.assertIsNone(cli._ping_panel_socket())
                self.assertFalse(cli._try_panel_socket_ipc(True, None, "HDMI-A-1"))

                srv = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
                srv.bind(str(sock_path))
                srv.listen(4)
                received: list[dict] = []

                def _serve() -> None:
                    for _ in range(2):
                        conn, _ = srv.accept()
                        with conn:
                            raw = conn.recv(1024).decode("utf-8").strip()
                            msg = json.loads(raw)
                            received.append(msg)
                            if msg.get("ping"):
                                conn.sendall(
                                    (
                                        json.dumps(
                                            {
                                                "ok": True,
                                                "pid": os.getpid(),
                                                "hypr_sig": "sig_cur",
                                                "wayland": "wayland-1",
                                                "open": False,
                                            }
                                        )
                                        + "\n"
                                    ).encode("utf-8")
                                )
                            else:
                                conn.sendall(b"ok\n")

                t = threading.Thread(target=_serve, daemon=True)
                t.start()
                try:
                    ping = cli._ping_panel_socket(timeout=1.0)
                    self.assertIsNotNone(ping)
                    self.assertTrue(ping.get("ok"))
                    self.assertTrue(cli._try_panel_socket_ipc(True, "wifi", "HDMI-A-1"))
                finally:
                    t.join(timeout=2.0)
                    srv.close()

                self.assertEqual(len(received), 2)
                self.assertEqual(received[1], {"toggle": True, "tab": "wifi", "monitor": "HDMI-A-1"})

                # Closed socket (connection refused) must cleanly fail without hanging
                self.assertIsNone(cli._ping_panel_socket(timeout=0.3))
                self.assertFalse(cli._try_panel_socket_ipc(True, None))

        # 4. Boot race: do_command_line with --panel --toggle before _window exists clears panel_daemon
        app = SaturnoSettingsApp(panel_mode=True, panel_daemon=True, smoke_test=True)
        self.assertTrue(app.panel_daemon)
        fake_cmd = MagicMock()
        fake_cmd.get_arguments.return_value = ["saturno-settings", "--panel", "--toggle", "--monitor", "HDMI-A-1"]
        with patch.object(app, "do_activate") as mock_activate:
            rc = app.do_command_line(fake_cmd)
        self.assertEqual(rc, 0)
        self.assertFalse(app.panel_daemon)
        self.assertEqual(app.initial_monitor, "HDMI-A-1")
        mock_activate.assert_called_once()

        # 5. bin/saturno-settings sets ADW_DISABLE_PORTAL=1 for panel flags, runner strips it
        launcher_src = (PROJECT_DIR / "bin" / "saturno-settings").read_text(encoding="utf-8")
        self.assertIn("export ADW_DISABLE_PORTAL=1", launcher_src)
        with patch.dict(os.environ, {"ADW_DISABLE_PORTAL": "1", "LD_PRELOAD": "/tmp/fake.so"}):
            cleaned = build_clean_env()
            gui_env = build_gui_env()
            self.assertNotIn("ADW_DISABLE_PORTAL", cleaned)
            self.assertNotIn("ADW_DISABLE_PORTAL", gui_env)

        # 6. init_session.sh syntax + dbus-update-activation-environment + panel-daemon.log
        init_sh = Path.home() / ".config" / "hypr" / "scripts" / "init_session.sh"
        proc_sh = subprocess.run(["bash", "-n", str(init_sh)], capture_output=True, text=True, check=False)
        self.assertEqual(proc_sh.returncode, 0, f"init_session.sh syntax error: {proc_sh.stderr}")
        init_txt = init_sh.read_text(encoding="utf-8")
        self.assertIn("dbus-update-activation-environment", init_txt)
        self.assertIn("panel-daemon.log", init_txt)

        # 7. variables.js syntax + verifies 'ok' reply on toggleControlCenter
        vars_js = Path.home() / ".config" / "ags" / "variables.js"
        proc_js = subprocess.run(["node", "--check", str(vars_js)], capture_output=True, text=True, check=False)
        self.assertEqual(proc_js.returncode, 0, f"variables.js syntax error: {proc_js.stderr}")
        vars_txt = vars_js.read_text(encoding="utf-8")
        self.assertIn("read_line_utf8", vars_txt)
        self.assertIn("=== 'ok'", vars_txt)


if __name__ == "__main__":
    unittest.main()
