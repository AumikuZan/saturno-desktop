"""Administración de widgets ya instalados en Ajustes (sin tienda ni chrome propio)."""

from __future__ import annotations

import json
import os
import shutil
import socket
import subprocess
from pathlib import Path

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")
from gi.repository import Adw, Gtk

from ..core.module_base import ModuleMeta, SearchEntry, SettingsModule
from ..core.runner import AGS_STATE_DIR, build_clean_env, saturno_settings_cmd

WIDGETS_DIR = Path.home() / ".local" / "share" / "turing" / "widgets"
STATE_JSON = AGS_STATE_DIR / "user" / "desktop_widgets.json"
RUST_SOCK = Path(os.environ.get("XDG_RUNTIME_DIR", f"/tmp/runtime-{os.getuid()}")) / "turing-widgets.sock"


def _notify_rust(cmd: str = "reload") -> None:
    try:
        with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as s:
            s.settimeout(0.4)
            s.connect(str(RUST_SOCK))
            s.sendall((json.dumps({"cmd": cmd}) + "\n").encode("utf-8"))
            s.recv(128)
    except OSError:
        pass


def _load_state() -> dict:
    try:
        return json.loads(STATE_JSON.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return {"enabled": True, "cols": 24, "rows": 12, "widgets": []}


def _save_state(data: dict) -> None:
    STATE_JSON.parent.mkdir(parents=True, exist_ok=True)
    tmp = STATE_JSON.with_suffix(".json.tmp")
    tmp.write_text(json.dumps(data, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    tmp.replace(STATE_JSON)
    _notify_rust("reload")


def _list_installed_folders() -> list[tuple[str, Path, int]]:
    if not WIDGETS_DIR.is_dir():
        return []
    out: list[tuple[str, Path, int]] = []
    for p in sorted(WIDGETS_DIR.iterdir()):
        if not p.is_dir():
            continue
        if (p / "manifest.json").is_file():
            out.append((p.name, p, 1))
        else:
            cnt = sum(1 for sub in p.iterdir() if sub.is_dir() and (sub / "manifest.json").is_file())
            if cnt > 0:
                out.append((p.name, p, cnt))
    return out


class WidgetsStoreModule(SettingsModule):
    meta = ModuleMeta(
        id="widgets_store",
        title="Widgets",
        subtitle_default="Administra los widgets y carpetas ya instalados",
        icon_name="preferences-desktop-apps-symbolic",
        badge_style="primary",
        aliases=("widgets", "eww", "escritorio", "desktop"),
        section="escritorio",
        order=25,
    )

    def __init__(self) -> None:
        super().__init__()
        self._active_group: Adw.PreferencesGroup | None = None
        self._active_rows: list[Gtk.Widget] = []
        self._folders_group: Adw.PreferencesGroup | None = None
        self._folder_rows: list[Gtk.Widget] = []

    def build_page(self) -> Adw.PreferencesPage:
        page = Adw.PreferencesPage()
        page.set_title("Widgets")

        # Quick link to the separate Turing Store app
        store_group = Adw.PreferencesGroup()
        store_row = Adw.ActionRow()
        store_row.set_use_markup(False)
        store_row.set_title("Tienda de Turing")
        store_row.set_subtitle("Descarga carpetas de widgets Eww y temas en la app independiente")
        open_btn = Gtk.Button(label="Abrir Tienda")
        open_btn.add_css_class("suggested-action")
        open_btn.add_css_class("pill")
        open_btn.set_valign(Gtk.Align.CENTER)
        open_btn.connect("clicked", lambda _b: self._open_store_app())
        store_row.add_suffix(open_btn)
        store_group.add(store_row)
        page.add(store_group)

        # Installed folders
        folders_group = Adw.PreferencesGroup()
        folders_group.set_title("Carpetas instaladas")
        folders_group.set_description("Carpetas de widgets externos instaladas en ~/.local/share/turing/widgets/.")
        self._folders_group = folders_group
        page.add(folders_group)

        # Active widgets on desktop
        act_group = Adw.PreferencesGroup()
        act_group.set_title("Widgets en tu escritorio")
        act_group.set_description("Cambia el fondo entre Original, Sistema o Liquid Glass, o quita widgets.")
        self._active_group = act_group
        page.add(act_group)

        self._rebuild_folders()
        self._rebuild_active()
        return page

    def refresh(self) -> None:
        self._rebuild_folders()
        self._rebuild_active()

    def _open_store_app(self) -> None:
        subprocess.Popen(
            saturno_settings_cmd("--store"),
            env=build_clean_env(),
            start_new_session=True,
        )

    def _rebuild_folders(self) -> None:
        if self._folders_group is None:
            return
        for r in self._folder_rows:
            self._folders_group.remove(r)
        self._folder_rows.clear()

        folders = _list_installed_folders()
        if not folders:
            empty = Adw.ActionRow()
            empty.set_use_markup(False)
            empty.set_title("Solo widgets nativos de Turing")
            empty.set_subtitle("No hay carpetas externas instaladas. Descárgalas desde la Tienda de Turing.")
            self._folders_group.add(empty)
            self._folder_rows.append(empty)
            return

        for name, path, count in folders:
            cnt_txt = "1 widget" if count == 1 else f"{count} widgets"
            row = Adw.ActionRow()
            row.set_use_markup(False)
            row.set_title(name)
            row.set_subtitle(f"{cnt_txt} · {path}")

            rm = Gtk.Button.new_from_icon_name("user-trash-symbolic")
            rm.add_css_class("flat")
            rm.add_css_class("error")
            rm.set_valign(Gtk.Align.CENTER)
            rm.set_tooltip_text("Desinstalar carpeta")
            rm.connect("clicked", lambda _b, p=path: self._remove_folder(p))
            row.add_suffix(rm)
            self._folders_group.add(row)
            self._folder_rows.append(row)

    def _remove_folder(self, folder: Path) -> None:
        from ..core.store_backend import uninstall_widget_folder

        uninstall_widget_folder(folder)
        self._rebuild_folders()
        self._rebuild_active()

    def _rebuild_active(self) -> None:
        if self._active_group is None:
            return
        for r in self._active_rows:
            self._active_group.remove(r)
        self._active_rows.clear()

        state = _load_state()
        widgets = state.get("widgets", [])
        if not widgets:
            empty = Adw.ActionRow()
            empty.set_use_markup(False)
            empty.set_title("No hay widgets activos")
            empty.set_subtitle("Pulsa SUPER+K y haz clic en el escritorio para añadir widgets.")
            self._active_group.add(empty)
            self._active_rows.append(empty)
            return

        modes = ["original", "system", "liquid_glass"]
        mode_labels = Gtk.StringList.new(["Original", "Sistema", "Liquid Glass"])

        for w in widgets:
            wid = str(w.get("id", ""))
            wtype = str(w.get("type", ""))
            cfg = w.get("config") if isinstance(w.get("config"), dict) else {}
            cur_mode = str(cfg.get("style_mode", "system"))
            idx = modes.index(cur_mode) if cur_mode in modes else 1

            row = Adw.ActionRow()
            row.set_use_markup(False)
            row.set_title(wid)
            row.set_subtitle(f"{wtype} · {w.get('colSpan', 4)}×{w.get('rowSpan', 3)}")

            dd = Gtk.DropDown(model=mode_labels)
            dd.set_selected(idx)
            dd.set_valign(Gtk.Align.CENTER)
            dd.connect("notify::selected", lambda d, _p, target=wid: self._set_mode(target, modes[d.get_selected()]))
            row.add_suffix(dd)

            rm = Gtk.Button.new_from_icon_name("user-trash-symbolic")
            rm.add_css_class("flat")
            rm.add_css_class("error")
            rm.set_valign(Gtk.Align.CENTER)
            rm.set_tooltip_text("Quitar widget")
            rm.connect("clicked", lambda _b, target=wid: self._remove_widget(target))
            row.add_suffix(rm)

            self._active_group.add(row)
            self._active_rows.append(row)

    def _set_mode(self, wid: str, mode: str) -> None:
        state = _load_state()
        for w in state.get("widgets", []):
            if w.get("id") == wid:
                cfg = w.setdefault("config", {})
                if not isinstance(cfg, dict):
                    cfg = {}
                    w["config"] = cfg
                cfg["style_mode"] = mode
                break
        _save_state(state)

    def _remove_widget(self, wid: str) -> None:
        state = _load_state()
        state["widgets"] = [w for w in state.get("widgets", []) if w.get("id") != wid]
        _save_state(state)
        self._rebuild_active()

    def search_entries(self) -> list[SearchEntry]:
        return [
            SearchEntry("widgets_store", "Widgets instalados", "Administrar carpetas y widgets del escritorio"),
            SearchEntry("widgets_store", "Tienda de Turing", "Abrir la app independiente de Temas y Widgets Eww"),
        ]
