"""Resident horizontal GTK4 Carrier & Clipboard DropdownMenu (namespace='carrier')."""

from __future__ import annotations

import hashlib
import json
import os
import subprocess
import threading
import time
from pathlib import Path
from typing import Any

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")
from gi.repository import Adw, Gdk, GdkPixbuf, Gio, GLib, Gtk, Pango

from ..core.runner import (
    ags_eval,
    ags_is_running,
    hyprctl_batch,
    hyprctl_json,
    run_bg_async,
    run_cmd_async,
)
from ..core.theme_manager import ThemeManager
from ..modules.saturno import read_positions
from .dropdown_menu import DropdownMenu, set_surface_input_passthrough

CARRIER_ITEMS_JSON = Path.home() / ".local" / "state" / "ags" / "user" / "carrier_items.json"
CARRIER_CACHE_DIR = Path.home() / ".cache" / "ags" / "carrier"
CARRIER_THUMBS_DIR = CARRIER_CACHE_DIR / "thumbs"

_EXT_TO_IMAGE_MIME = {
    ".png": "image/png",
    ".jpg": "image/jpeg",
    ".jpeg": "image/jpeg",
    ".webp": "image/webp",
    ".gif": "image/gif",
    ".svg": "image/svg+xml",
    ".bmp": "image/bmp",
}


class _LazyImageProvider(Gdk.ContentProvider):
    """Non-blocking Gdk.ContentProvider that reads/converts image bytes only when requested."""

    def __init__(self, path: str) -> None:
        super().__init__()
        self._path = path
        ext = Path(path).suffix.lower()
        self._native_mime = _EXT_TO_IMAGE_MIME.get(ext, "image/png")
        mimes = [self._native_mime]
        if self._native_mime != "image/png":
            mimes.append("image/png")
        self._mimes = mimes

    def do_ref_formats(self) -> Gdk.ContentFormats:
        return Gdk.ContentFormats.new(self._mimes)

    def do_write_mime_type_async(self, mime_type, stream, io_priority, cancellable, callback, user_data=None):
        task = Gio.Task.new(self, cancellable, callback, user_data)
        path = self._path
        native_mime = self._native_mime

        def _load_bytes() -> bytes:
            if mime_type == native_mime:
                return Path(path).read_bytes()
            if mime_type == "image/png":
                pb = GdkPixbuf.Pixbuf.new_from_file(path)
                ok_buf, png_bytes = pb.save_to_bufferv("png", [], [])
                if ok_buf and png_bytes:
                    return bytes(png_bytes)
                raise RuntimeError("Failed to encode PNG bytes")
            return Path(path).read_bytes()

        def _worker() -> None:
            if cancellable is not None and cancellable.is_cancelled():
                GLib.idle_add(lambda: (task.return_boolean(False), False)[1])
                return
            try:
                raw = _load_bytes()
            except Exception as exc:
                msg = str(exc)
                GLib.idle_add(lambda: (task.return_error(GLib.Error(msg)), False)[1])
                return

            def _write_on_main() -> bool:
                if cancellable is not None and cancellable.is_cancelled():
                    task.return_boolean(False)
                    return False

                def _on_written(out_stream, res) -> None:
                    try:
                        out_stream.write_bytes_finish(res)
                        task.return_boolean(True)
                    except Exception as exc:
                        task.return_error(GLib.Error(str(exc)))

                stream.write_bytes_async(GLib.Bytes.new(raw), io_priority, cancellable, _on_written)
                return False

            GLib.idle_add(_write_on_main)

        threading.Thread(target=_worker, daemon=True).start()

    def do_write_mime_type_finish(self, result):
        return result.propagate_boolean()


def _cached_thumb_path(src_path: str) -> Path:
    st = Path(src_path).stat()
    key = hashlib.sha256(f"{src_path}_{st.st_size}_{st.st_mtime}".encode("utf-8")).hexdigest()[:16]
    return CARRIER_THUMBS_DIR / f"{key}.jpg"


def _read_carrier_items() -> list[dict[str, Any]]:
    try:
        if CARRIER_ITEMS_JSON.exists():
            data = json.loads(CARRIER_ITEMS_JSON.read_text(encoding="utf-8"))
            if isinstance(data, list):
                return [x for x in data if isinstance(x, dict)]
    except Exception:
        pass
    return []


def _write_carrier_items(items: list[dict[str, Any]]) -> None:
    try:
        CARRIER_ITEMS_JSON.parent.mkdir(parents=True, exist_ok=True)
        CARRIER_ITEMS_JSON.write_text(json.dumps(items[:30], indent=2), encoding="utf-8")
    except Exception:
        pass


def _fetch_stashed_clients() -> tuple[list[dict[str, Any]], int]:
    """Return (stashed_clients, active_workspace_id) from Hyprland."""
    active_ws = 1
    stashed: list[dict[str, Any]] = []
    try:
        ws_out = subprocess.check_output(["hyprctl", "activeworkspace", "-j"], timeout=0.5, text=True)
        ws_data = json.loads(ws_out)
        if isinstance(ws_data, dict) and isinstance(ws_data.get("id"), int):
            active_ws = ws_data["id"]
    except Exception:
        pass
    try:
        cl_out = subprocess.check_output(["hyprctl", "clients", "-j"], timeout=0.6, text=True)
        clients = json.loads(cl_out)
        if isinstance(clients, list):
            for c in clients:
                if not isinstance(c, dict) or c.get("pid") == -1:
                    continue
                ws_name = str((c.get("workspace") or {}).get("name") or "")
                if ws_name == "special:stash":
                    stashed.append(c)
    except Exception:
        pass
    return (stashed, active_ws)


def _find_host_bar_id(pos_data: dict[str, Any], preferred: str | None = None) -> str:
    if preferred and preferred in pos_data:
        return preferred
    for target_mod in ("carrier", "dockapps", "barapps"):
        for bid, entry in pos_data.items():
            if not isinstance(entry, dict):
                continue
            mods = entry.get("modules") or []
            for m in mods:
                mid = m.get("id") if isinstance(m, dict) else str(m)
                if mid == target_mod:
                    return bid
    return "bar" if "bar" in pos_data else next(iter(pos_data.keys()), "bar")


class CarrierDropdownWindow(DropdownMenu):
    """Horizontal preloaded Carrier & Clipboard dropdown panel using DropdownMenu."""

    def __init__(
        self,
        app: Adw.Application,
        theme_manager: ThemeManager,
        layer_shell=None,
    ) -> None:
        super().__init__(
            app=app,
            theme_manager=theme_manager,
            namespace="carrier",
            backdrop_namespace="backdrop_carrier",
            align_mode="center",
            resident=True,
            layer_shell=layer_shell,
        )
        self._host_bar_id: str | None = None
        self._items: list[dict[str, Any]] = _read_carrier_items()
        self._stashed: list[dict[str, Any]] = []
        self._active_ws: int = 1
        self._items_monitor: Gio.FileMonitor | None = None
        self._refresh_inflight: bool = False
        self._last_refresh_ts: float = 0.0
        self._last_render_sig: tuple | None = None
        self._dragging: bool = False
        self._pending_rebuild: bool = False

        self.add_css_class("carrier-dropdown-window")
        self._build_ui()
        self._watch_carrier_file()
        self.sync_dropdown_orientation(force=True)

        # Preload widget tree in RAM; keep Wayland/Vulkan surface unmapped while closed (0% idle GPU)
        if self._layer_shell is not None:
            self._apply_parked_geometry(True, hide_immediately=True)
            self.set_visible(not self._unmap_when_closed)
        else:
            self.set_visible(False)

        self.connect("close-request", self._on_close_request)

    def _on_close_request(self, *_args) -> bool:
        if self.resident:
            self.close_dropdown()
            return True
        return False

    def get_host_bar_pos(self) -> str:
        data = read_positions()
        bid = _find_host_bar_id(data, self._host_bar_id)
        pos = data.get(bid, {}).get("pos", "bottom")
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
        w = min(840, max(540, mon_w - 140))
        h = min(276, max(240, mon_h - 140))
        return (w, h)

    def _build_ui(self) -> None:
        self._surface = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=10)
        self._surface.add_css_class("cc-surface")
        self._surface.add_css_class("carrier-surface")
        self._surface.set_hexpand(True)
        self._surface.set_vexpand(True)

        # ── Header ──
        header = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=10)
        header.add_css_class("carrier-header")

        hero = Gtk.Box(halign=Gtk.Align.CENTER, valign=Gtk.Align.CENTER)
        hero.add_css_class("carrier-hero-icon")
        hero.append(Gtk.Image.new_from_icon_name("folder-download-symbolic"))

        title_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=1, valign=Gtk.Align.CENTER)
        title_box.set_hexpand(True)
        title_lbl = Gtk.Label(label="Carrier", xalign=0)
        title_lbl.add_css_class("carrier-title")
        self._sub_lbl = Gtk.Label(label="0 ventanas · 0 en portapapeles", xalign=0)
        self._sub_lbl.add_css_class("carrier-sub")
        title_box.append(title_lbl)
        title_box.append(self._sub_lbl)

        stash_btn = self._make_pill_btn("folder-download-symbolic", "Guardar ventana", "Guardar ventana activa en el Carrier", self._stash_active_window)
        self._pop_all_btn = self._make_pill_btn("go-down-symbolic", "Traer todas", "Traer todas las ventanas guardadas", self._pop_all_windows, accent=True)
        self._pop_all_btn.set_visible(False)
        paste_btn = self._make_pill_btn("edit-paste-symbolic", "Pegar", "Capturar portapapeles actual", self._paste_clipboard)

        self._clear_btn = Gtk.Button(icon_name="edit-clear-all-symbolic", valign=Gtk.Align.CENTER, tooltip_text="Limpiar portapapeles")
        self._clear_btn.add_css_class("cc-header-btn")
        self._clear_btn.connect("clicked", lambda *_: self._clear_clipboard())
        self._clear_btn.set_visible(False)

        close_btn = Gtk.Button(icon_name="window-close-symbolic", valign=Gtk.Align.CENTER, tooltip_text="Cerrar")
        close_btn.add_css_class("cc-header-btn")
        close_btn.connect("clicked", lambda *_: self.close_dropdown())

        for w in (hero, title_box, stash_btn, self._pop_all_btn, paste_btn, self._clear_btn, close_btn):
            header.append(w)

        # ── Horizontal cards carousel ──
        self._cards_row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=10)
        self._cards_row.set_valign(Gtk.Align.FILL)
        self._cards_row.add_css_class("carrier-cards-row")

        scroll = Gtk.ScrolledWindow()
        scroll.set_policy(Gtk.PolicyType.AUTOMATIC, Gtk.PolicyType.NEVER)
        scroll.set_hexpand(True)
        scroll.set_vexpand(True)
        scroll.add_css_class("carrier-hscroll")
        scroll.set_child(self._cards_row)

        self._surface.append(header)
        self._surface.append(scroll)

        # DropTarget directly on the open Carrier panel for files/text/images
        drop_files = Gtk.DropTarget.new(Gdk.FileList, Gdk.DragAction.COPY)
        drop_files.connect("drop", self._on_drop_files)
        self._surface.add_controller(drop_files)

        drop_text = Gtk.DropTarget.new(str, Gdk.DragAction.COPY)
        drop_text.connect("drop", self._on_drop_text)
        self._surface.add_controller(drop_text)

        self._dropdown_content_widget = self._surface
        self.set_content(self._surface)
        self._rebuild_cards()

    def _make_pill_btn(self, icon_name: str, text: str, tooltip: str, cb, accent: bool = False) -> Gtk.Button:
        btn = Gtk.Button(valign=Gtk.Align.CENTER, tooltip_text=tooltip)
        btn.add_css_class("carrier-pill-btn")
        if accent:
            btn.add_css_class("is-accent")
        box = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=5)
        box.append(Gtk.Image.new_from_icon_name(icon_name))
        box.append(Gtk.Label(label=text))
        btn.set_child(box)
        btn.connect("clicked", lambda *_: cb())
        return btn

    def _watch_carrier_file(self) -> None:
        try:
            CARRIER_ITEMS_JSON.parent.mkdir(parents=True, exist_ok=True)
            gfile = Gio.File.new_for_path(str(CARRIER_ITEMS_JSON))
            mon = gfile.monitor_file(Gio.FileMonitorFlags.NONE, None)
            mon.connect("changed", lambda *_a: GLib.idle_add(lambda: (self.refresh_data(force=True), False)[1]))
            self._items_monitor = mon
        except Exception:
            pass

    def on_positions_changed(self) -> None:
        self.sync_dropdown_orientation(force=True)

    def refresh_data(self, force: bool = False) -> None:
        if self._refresh_inflight:
            return
        now = time.monotonic()
        if not force and self._last_refresh_ts > 0.0 and (now - self._last_refresh_ts) < 1.2:
            return
        self._refresh_inflight = True
        self._last_refresh_ts = now

        def _work():
            items = _read_carrier_items()
            stashed, active_ws = _fetch_stashed_clients()
            return (items, stashed, active_ws)

        def _done(res, err) -> None:
            self._refresh_inflight = False
            if err or res is None:
                return
            items, stashed, active_ws = res
            sig = (
                active_ws,
                tuple((str(c.get("address")), str(c.get("title")), str(c.get("class"))) for c in stashed),
                tuple((str(x.get("id")), str(x.get("kind")), str(x.get("title") or x.get("text") or "")[:40]) for x in items),
            )
            self._items, self._stashed, self._active_ws = items, stashed, active_ws
            if sig != self._last_render_sig:
                self._last_render_sig = sig
                if self._dragging:
                    self._pending_rebuild = True
                else:
                    self._rebuild_cards()

        run_bg_async(_work, _done)

    def _rebuild_cards(self) -> None:
        while (child := self._cards_row.get_first_child()) is not None:
            self._cards_row.remove(child)

        w_len = len(self._stashed)
        c_len = len(self._items)
        self._sub_lbl.set_text(
            f"{w_len} {'ventana' if w_len == 1 else 'ventanas'} · {c_len} en portapapeles"
        )
        self._pop_all_btn.set_visible(w_len > 1)
        self._clear_btn.set_visible(c_len > 0)

        if w_len == 0 and c_len == 0:
            empty = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6, halign=Gtk.Align.CENTER, valign=Gtk.Align.CENTER)
            empty.set_hexpand(True)
            empty.set_vexpand(True)
            empty.add_css_class("carrier-empty-box")
            img = Gtk.Image.new_from_icon_name("image-x-generic-symbolic")
            img.set_pixel_size(28)
            img.add_css_class("dim-label")
            lbl = Gtk.Label(label="Arrastra fotos, archivos o ventanas al Carrier, o pulsa «Pegar»")
            lbl.add_css_class("dim-label")
            empty.append(img)
            empty.append(lbl)
            self._cards_row.append(empty)
            return

        # 1. Tarjetas horizontales de Portapapeles / Fotos / Archivos
        for item in self._items:
            self._cards_row.append(self._build_clipboard_card(item))

        # 2. Separador visual si hay ambos tipos
        if c_len > 0 and w_len > 0:
            sep = Gtk.Separator(orientation=Gtk.Orientation.VERTICAL)
            sep.set_margin_top(12)
            sep.set_margin_bottom(12)
            self._cards_row.append(sep)

        # 3. Tarjetas horizontales de Ventanas en tránsito
        for client in self._stashed:
            self._cards_row.append(self._build_window_card(client))

    def _build_clipboard_card(self, item: dict[str, Any]) -> Gtk.Widget:
        kind = str(item.get("kind") or "text")
        path = str(item.get("path") or "")
        text = str(item.get("text") or "")
        title = str(item.get("title") or "Elemento")
        subtitle = str(item.get("subtitle") or "")
        item_id = str(item.get("id") or "")

        card = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6)
        card.add_css_class("carrier-card")
        card.set_size_request(192, 178)

        # Vista previa superior (miniatura real para imagen, o ícono grande para archivo/enlace/texto)
        preview_box = Gtk.Box(halign=Gtk.Align.FILL, valign=Gtk.Align.CENTER)
        preview_box.add_css_class("carrier-card-preview")
        preview_box.set_size_request(174, 92)
        preview_box.set_vexpand(True)

        loaded_img = False
        if kind == "image" and path and Path(path).exists():
            try:
                p_obj = Path(path)
                file_size = p_obj.stat().st_size
                thumb_file = _cached_thumb_path(path) if file_size > 512 * 1024 else None
                load_from = str(thumb_file) if (thumb_file is not None and thumb_file.exists()) else (path if thumb_file is None else None)
                if load_from is not None:
                    pb = GdkPixbuf.Pixbuf.new_from_file_at_scale(load_from, 172, 90, True)
                    if pb is not None:
                        tex = Gdk.Texture.new_for_pixbuf(pb)
                        pic = Gtk.Picture.new_for_paintable(tex)
                        pic.set_can_shrink(True)
                        pic.set_content_fit(Gtk.ContentFit.CONTAIN)
                        pic.set_hexpand(True)
                        pic.set_vexpand(True)
                        preview_box.append(pic)
                        loaded_img = True
                elif thumb_file is not None:
                    def _gen_thumb(src=path, dst=thumb_file):
                        dst.parent.mkdir(parents=True, exist_ok=True)
                        pb_t = GdkPixbuf.Pixbuf.new_from_file_at_scale(src, 172, 90, True)
                        if pb_t is not None:
                            tmp = dst.with_suffix(".tmp.jpg")
                            pb_t.savev(str(tmp), "jpeg", ["quality"], ["85"])
                            tmp.replace(dst)
                            return str(dst)
                        return None

                    def _apply_thumb(tpath, err, box=preview_box):
                        if err or not tpath or not Path(tpath).exists():
                            return
                        try:
                            tex = Gdk.Texture.new_from_filename(tpath)
                            pic = Gtk.Picture.new_for_paintable(tex)
                            pic.set_can_shrink(True)
                            pic.set_content_fit(Gtk.ContentFit.CONTAIN)
                            pic.set_hexpand(True)
                            pic.set_vexpand(True)
                            while (ch := box.get_first_child()) is not None:
                                box.remove(ch)
                            box.append(pic)
                        except Exception:
                            pass

                    run_bg_async(_gen_thumb, _apply_thumb)
            except Exception:
                pass

        if not loaded_img:
            icon_name = {
                "image": "image-x-generic-symbolic",
                "video": "video-x-generic-symbolic",
                "audio": "audio-x-generic-symbolic",
                "pdf": "x-office-document-symbolic",
                "archive": "package-x-generic-symbolic",
                "link": "web-browser-symbolic",
            }.get(kind, "text-x-generic-symbolic" if path else "edit-copy-symbolic")
            ico = Gtk.Image.new_from_icon_name(icon_name)
            ico.set_pixel_size(32)
            ico.set_hexpand(True)
            ico.set_halign(Gtk.Align.CENTER)
            ico.set_valign(Gtk.Align.CENTER)
            preview_box.append(ico)

        badge = {
            "image": "IMAGEN",
            "video": "VIDEO",
            "audio": "AUDIO",
            "pdf": "PDF",
            "archive": "ARCHIVO",
            "link": "ENLACE",
        }.get(kind, "ARCHIVO" if path else "TEXTO")
        t_lbl = Gtk.Label(label=title, xalign=0)
        t_lbl.add_css_class("carrier-card-title")
        t_lbl.set_ellipsize(Pango.EllipsizeMode.END)
        t_lbl.set_max_width_chars(20)

        s_lbl = Gtk.Label(label=f"{badge}{(' · ' + subtitle) if subtitle else ''}", xalign=0)
        s_lbl.add_css_class("carrier-card-sub")
        s_lbl.set_ellipsize(Pango.EllipsizeMode.END)
        s_lbl.set_max_width_chars(24)

        actions = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=4)
        copy_btn = Gtk.Button(icon_name="edit-copy-symbolic", tooltip_text="Copiar al portapapeles")
        copy_btn.add_css_class("carrier-mini-btn")
        copy_btn.add_css_class("is-accent")
        copy_btn.connect("clicked", lambda _b, it=item: self._copy_item(it))
        actions.append(copy_btn)

        if path or kind == "link":
            open_btn = Gtk.Button(icon_name="document-open-symbolic", tooltip_text="Abrir")
            open_btn.add_css_class("carrier-mini-btn")
            open_btn.connect("clicked", lambda _b, tgt=(path or text): (run_cmd_async(["xdg-open", tgt]), self.close_dropdown()))
            actions.append(open_btn)

        spacer = Gtk.Box()
        spacer.set_hexpand(True)
        actions.append(spacer)

        del_btn = Gtk.Button(icon_name="user-trash-symbolic", tooltip_text="Quitar del Carrier")
        del_btn.add_css_class("carrier-mini-btn")
        del_btn.add_css_class("is-danger")
        del_btn.connect("clicked", lambda _b, iid=item_id: self._remove_item(iid))
        actions.append(del_btn)

        card.append(preview_box)
        card.append(t_lbl)
        card.append(s_lbl)
        card.append(actions)

        # DragSource nativo GTK4 multi-MIME (archivo + imagen PNG) sin text/plain para compatibilidad total con WhatsApp Web, navegadores y Dolphin
        drag_src = Gtk.DragSource()
        drag_src.set_actions(Gdk.DragAction.COPY | Gdk.DragAction.MOVE)

        def _prepare(_src, _x, _y, p=path, txt=text, k=kind):
            providers = []
            if p and Path(p).exists():
                gf = Gio.File.new_for_path(p)
                try:
                    uri_bytes = GLib.Bytes.new((gf.get_uri() + "\r\n").encode("utf-8"))
                    providers.append(Gdk.ContentProvider.new_for_bytes("text/uri-list", uri_bytes))
                except Exception:
                    pass
                providers.append(Gdk.ContentProvider.new_for_value(Gdk.FileList.new_from_list([gf])))
                if k == "image":
                    providers.append(_LazyImageProvider(p))
            elif txt:
                providers.append(Gdk.ContentProvider.new_for_value(txt))
            if not providers:
                return None
            return Gdk.ContentProvider.new_union(providers) if len(providers) > 1 else providers[0]

        def _finish_drag_state(close_after: bool, it=item) -> None:
            self._dragging = False
            self.set_opacity(1.0)
            if close_after:
                def _deferred_close() -> bool:
                    if not self._dragging:
                        self.close_dropdown()
                        GLib.timeout_add(60, lambda: (self._copy_item(it), False)[1])
                    return False
                GLib.timeout_add(30, _deferred_close)
            else:
                if self.is_dropdown_open:
                    self._set_backdrops_active(True)
                if self._pending_rebuild:
                    self._pending_rebuild = False
                    self._rebuild_cards()

        def _on_drag_begin(src, _drag, c=card):
            self._dragging = True
            try:
                src.set_icon(Gtk.WidgetPaintable.new(c), 92, 84)
            except Exception:
                pass
            # NO lanzar wl-copy aquí (roba el foco Wayland y cancela el drag); solo liberar el backdrop y atenuar
            self._set_backdrops_active(False)
            self.set_opacity(0.22)

        def _on_drag_cancel(_src, _drag, reason, it=item):
            # If user canceled over the carrier or hit Escape, restore panel instead of freezing/closing
            _finish_drag_state(close_after=False, it=it)
            return False

        def _on_drag_end(_src, _drag, _delete, it=item):
            if self._dragging:
                _finish_drag_state(close_after=True, it=it)

        drag_src.connect("prepare", _prepare)
        drag_src.connect("drag-begin", _on_drag_begin)
        drag_src.connect("drag-cancel", _on_drag_cancel)
        drag_src.connect("drag-end", _on_drag_end)
        card.add_controller(drag_src)
        return card

    def _build_window_card(self, client: dict[str, Any]) -> Gtk.Widget:
        title = str(client.get("title") or client.get("class") or "Ventana")
        cls = str(client.get("class") or "application-x-executable").lower()
        addr = str(client.get("address") or "")

        card = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6)
        card.add_css_class("carrier-card")
        card.add_css_class("is-window")
        card.set_size_request(184, 178)

        preview = Gtk.Box(halign=Gtk.Align.FILL, valign=Gtk.Align.CENTER)
        preview.add_css_class("carrier-card-preview")
        preview.set_size_request(164, 92)
        preview.set_vexpand(True)

        ico = Gtk.Image.new_from_icon_name(cls if cls else "application-x-executable")
        ico.set_pixel_size(36)
        ico.set_hexpand(True)
        ico.set_halign(Gtk.Align.CENTER)
        ico.set_valign(Gtk.Align.CENTER)
        preview.append(ico)

        t_lbl = Gtk.Label(label=title, xalign=0)
        t_lbl.add_css_class("carrier-card-title")
        t_lbl.set_ellipsize(Pango.EllipsizeMode.END)
        t_lbl.set_max_width_chars(20)

        s_lbl = Gtk.Label(label=f"VENTANA · WS {self._active_ws}", xalign=0)
        s_lbl.add_css_class("carrier-card-sub")

        pop_btn = self._make_pill_btn(
            "go-down-symbolic",
            "Traer aquí",
            f"Restaurar ventana al escritorio {self._active_ws}",
            lambda a=addr: self._pop_window(a),
            accent=True,
        )
        pop_btn.set_hexpand(True)

        card.append(preview)
        card.append(t_lbl)
        card.append(s_lbl)
        card.append(pop_btn)

        # Permitir sacar la ventana guardada arrastrando la tarjeta hacia afuera del Carrier
        win_drag = Gtk.DragSource()
        win_drag.set_actions(Gdk.DragAction.MOVE)

        def _win_prepare(_src, _x, _y, a=addr):
            return Gdk.ContentProvider.new_for_value(f"carrier-window:{a}")

        def _win_drag_begin(src, _drag, c=card):
            self._dragging = True
            try:
                src.set_icon(Gtk.WidgetPaintable.new(c), 92, 84)
            except Exception:
                pass
            self._set_backdrops_active(False)
            self.set_opacity(0.28)

        def _win_drag_cancel(_src, _drag, _reason):
            self._dragging = False
            self.set_opacity(1.0)
            if self.is_dropdown_open:
                self._set_backdrops_active(True)
            if self._pending_rebuild:
                self._pending_rebuild = False
                self._rebuild_cards()
            return False

        def _win_drag_end(_src, _drag, _delete, a=addr):
            if not self._dragging:
                return
            self._dragging = False
            self.set_opacity(1.0)
            # Defer pop/close one frame so GDK finishes the Wayland drag cleanly
            GLib.timeout_add(30, lambda: (self._pop_window(a), False)[1])

        win_drag.connect("prepare", _win_prepare)
        win_drag.connect("drag-begin", _win_drag_begin)
        win_drag.connect("drag-cancel", _win_drag_cancel)
        win_drag.connect("drag-end", _win_drag_end)
        card.add_controller(win_drag)
        return card

    # ── Actions ──

    def _copy_item(self, item: dict[str, Any]) -> None:
        kind = item.get("kind")
        path = item.get("path") or ""
        text = item.get("text") or ""
        if kind == "image" and path and Path(path).exists():
            ext = Path(path).suffix.lower().lstrip(".")
            mime = {
                "png": "image/png",
                "jpg": "image/jpeg",
                "jpeg": "image/jpeg",
                "webp": "image/webp",
                "gif": "image/gif",
                "svg": "image/svg+xml",
            }.get(ext, "image/png")
            safe = path.replace("'", "'\\''")
            run_cmd_async(["sh", "-c", f"wl-copy --type {mime} < '{safe}'"])
        elif path:
            uri = Gio.File.new_for_path(path).get_uri()
            safe = uri.replace("'", "'\\''")
            run_cmd_async(["sh", "-c", f"printf '%s\\n' '{safe}' | wl-copy --type text/uri-list"])
        elif text:
            run_cmd_async(["wl-copy", text])

    def _remove_item(self, item_id: str) -> None:
        if ags_is_running():
            ags_eval(f"import('file://' + App.configDir + '/services/carrier.js').then(m => m.removeCarrierItem({json.dumps(item_id)}))")
        else:
            _write_carrier_items([x for x in self._items if str(x.get("id")) != item_id])
        self._items = [x for x in self._items if str(x.get("id")) != item_id]
        self._rebuild_cards()

    def _clear_clipboard(self) -> None:
        if ags_is_running():
            ags_eval("import('file://' + App.configDir + '/services/carrier.js').then(m => m.clearCarrierItems())")
        else:
            _write_carrier_items([])
        self._items = []
        self._rebuild_cards()

    def _paste_clipboard(self) -> None:
        if ags_is_running():
            ags_eval("import('file://' + App.configDir + '/services/carrier.js').then(m => m.pasteFromSystemClipboard())")
            GLib.timeout_add(250, lambda: (self.refresh_data(), False)[1])

    def _stash_active_window(self) -> None:
        self._last_refresh_ts = 0.0
        self.close_dropdown()
        run_bg_async(lambda: hyprctl_batch(["dispatch movetoworkspacesilent special:stash"]))

    def _pop_window(self, address: str) -> None:
        if not address:
            return
        self._last_refresh_ts = 0.0
        fallback_ws = self._active_ws if isinstance(self._active_ws, int) and self._active_ws > 0 else 1

        def _do_pop() -> None:
            ws = fallback_ws
            ws_data = hyprctl_json("activeworkspace")
            if isinstance(ws_data, dict) and isinstance(ws_data.get("id"), int) and ws_data["id"] > 0:
                ws = ws_data["id"]
            hyprctl_batch([
                f"dispatch movetoworkspacesilent {ws},address:{address}",
                f"dispatch focuswindow address:{address}",
            ])

        self.close_dropdown()
        run_bg_async(_do_pop)

    def _pop_all_windows(self) -> None:
        self._last_refresh_ts = 0.0
        addrs = [str(c.get("address") or "") for c in list(self._stashed) if c.get("address")]
        if not addrs:
            self.close_dropdown()
            return
        fallback_ws = self._active_ws if isinstance(self._active_ws, int) and self._active_ws > 0 else 1

        def _do_pop_all() -> None:
            ws = fallback_ws
            ws_data = hyprctl_json("activeworkspace")
            if isinstance(ws_data, dict) and isinstance(ws_data.get("id"), int) and ws_data["id"] > 0:
                ws = ws_data["id"]
            cmds = [f"dispatch movetoworkspacesilent {ws},address:{addr}" for addr in addrs]
            cmds.append(f"dispatch focuswindow address:{addrs[-1]}")
            hyprctl_batch(cmds)

        self.close_dropdown()
        run_bg_async(_do_pop_all)

    def _on_drop_files(self, _target, value, _x, _y) -> bool:
        if self._dragging:
            return False
        try:
            files = value.get_files() if hasattr(value, "get_files") else []
            uris = [gf.get_uri() for gf in files if gf and gf.get_uri()]
            if uris and ags_is_running():
                ags_eval(f"globalThis.ingestCarrierDrop && globalThis.ingestCarrierDrop({json.dumps({'uris': uris})})")
                GLib.timeout_add(250, lambda: (self.refresh_data(), False)[1])
                return True
        except Exception:
            pass
        return False

    def _on_drop_text(self, _target, value, _x, _y) -> bool:
        if self._dragging:
            return False
        txt = str(value or "").strip()
        if not txt:
            return False
        if ags_is_running():
            ags_eval(f"globalThis.ingestCarrierDrop && globalThis.ingestCarrierDrop({json.dumps({'text': txt})})")
            GLib.timeout_add(250, lambda: (self.refresh_data(), False)[1])
        return True

    # ── Open / Close / Toggle ──

    def open_carrier(self, monitor_name: str | None = None, bar_id: str | None = None) -> None:
        if bar_id:
            self._host_bar_id = bar_id
        self._dragging = False
        self.set_opacity(1.0)
        if self._pending_rebuild:
            self._pending_rebuild = False
            self._rebuild_cards()
        self.refresh_data(force=False)
        self.open_dropdown(monitor_name=monitor_name)

    def close_carrier(self) -> None:
        self.close_dropdown()

    def toggle_carrier(self, monitor_name: str | None = None, bar_id: str | None = None) -> None:
        now = time.monotonic()
        if (now - self._last_toggle_ts) < 0.075:
            return
        self._last_toggle_ts = now
        if self.is_dropdown_open and self.get_visible():
            self.close_carrier()
        else:
            self.open_carrier(monitor_name=monitor_name, bar_id=bar_id)
