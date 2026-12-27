"""Grid-based GTK4 desktop widgets layer (`Layer.BOTTOM`) for Turing OS.

Features:
- Single resident layer-shell window anchored to Layer.BOTTOM (between mpvpaper & apps).
- Fine 24x12 snap-to-grid layout (~70x75 px cells at 1080p) respecting the active bar edge.
- Zero-jitter drag & 4-corner resize driven by a single parent `Gtk.GestureDrag` on the
  stationary overlay (no feedback loop from moving child widgets under the pointer).
- Per-widget size bounds (min/max col & row spans) with responsive inner scaling.
- Click-through input region on empty cells via `set_surface_input_rects()`.
- Full edit mode integrated with `SUPER + K`.
- Built-in widgets: Clock/Date, Universal MPRIS Music (Spotify/browsers/VLC/MPV),
  and lightweight CPU/RAM/GPU System Monitor.
"""

from __future__ import annotations

import hashlib
import json
import math
import os
import shutil
import subprocess
import urllib.request
from datetime import datetime
from pathlib import Path
from typing import Any, Callable

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")
gi.require_version("Gdk", "4.0")
from gi.repository import Adw, Gdk, GLib, Gtk, Pango

from ..core.runner import AGS_STATE_DIR, run_bg_async
from ..core.theme_manager import ThemeManager
from ..core.widget_packs import WidgetPack, get_widget_pack, list_widget_packs, render_widget_css, run_widget_pack
from ..core.widget_store import install_store_widget, list_store_catalog, uninstall_widget_pack
from ..core.widgets import FixedCoverPicture
from ..core.yuck_loader import YuckWidgetHost
from ..modules.saturno import read_positions
from .dropdown_menu import damage_liquidglass_bg, set_surface_input_rects

WIDGETS_STATE_FILE = AGS_STATE_DIR / "user" / "desktop_widgets.json"
ART_CACHE_DIR = Path(os.environ.get("XDG_CACHE_HOME", str(Path.home() / ".cache"))) / "turing" / "dw-art"

GRID_COLS = 24
GRID_ROWS = 12
GRID_MARGIN = 18
GRID_GAP = 8
CORNER_HIT_PX = 32

# type -> {label, default, min, max}
WIDGET_SPECS: dict[str, dict[str, Any]] = {
    "clock": {
        "label": "Reloj",
        "default": (6, 4),
        "min": (3, 2),
        "max": (12, 6),
    },
    "music": {
        "label": "Música",
        "default": (6, 4),
        "min": (4, 2),
        "max": (12, 6),
    },
    "sysmon": {
        "label": "Monitor",
        "default": (5, 4),
        "min": (3, 2),
        "max": (10, 6),
    },
}

_DAYS_ES = ["Lunes", "Martes", "Miércoles", "Jueves", "Viernes", "Sábado", "Domingo"]
_MONTHS_ES = [
    "enero", "febrero", "marzo", "abril", "mayo", "junio",
    "julio", "agosto", "septiembre", "octubre", "noviembre", "diciembre",
]


def _default_layout() -> dict[str, Any]:
    return {
        "enabled": True,
        "cols": GRID_COLS,
        "rows": GRID_ROWS,
        "widgets": [
            {"id": "clock-1", "type": "clock", "col": 0, "row": 0, "colSpan": 6, "rowSpan": 4, "config": {}},
            {"id": "music-1", "type": "music", "col": 0, "row": 4, "colSpan": 6, "rowSpan": 4, "config": {}},
            {"id": "sysmon-1", "type": "sysmon", "col": 19, "row": 0, "colSpan": 5, "rowSpan": 4, "config": {}},
        ],
    }


def _get_widget_meta(wtype: str) -> dict[str, Any] | None:
    if wtype in WIDGET_SPECS:
        return WIDGET_SPECS[wtype]
    if wtype.startswith("pack:"):
        pk = get_widget_pack(wtype[5:])
        if pk is None:
            return None
        return {
            "label": pk.name,
            "default": pk.default_span,
            "min": pk.min_span,
            "max": pk.max_span,
            "pack": pk,
        }
    return None


def _clamp_span(wtype: str, cs: int, rs: int, cols: int, rows: int) -> tuple[int, int]:
    meta = _get_widget_meta(wtype) or WIDGET_SPECS["clock"]
    min_c, min_r = meta["min"]
    max_c, max_r = meta["max"]
    return (
        max(min_c, min(min(max_c, cols), int(cs))),
        max(min_r, min(min(max_r, rows), int(rs))),
    )


def load_widgets_state() -> dict[str, Any]:
    if not WIDGETS_STATE_FILE.exists():
        state = _default_layout()
        save_widgets_state(state)
        return state
    try:
        raw = json.loads(WIDGETS_STATE_FILE.read_text(encoding="utf-8"))
        if not isinstance(raw, dict):
            return _default_layout()
        old_cols = max(4, int(raw.get("cols", GRID_COLS)))
        old_rows = max(3, int(raw.get("rows", GRID_ROWS)))
        scale_x = GRID_COLS / old_cols if old_cols != GRID_COLS else 1.0
        scale_y = GRID_ROWS / old_rows if old_rows != GRID_ROWS else 1.0
        migrated = (old_cols != GRID_COLS or old_rows != GRID_ROWS)

        items: list[dict[str, Any]] = []
        seen: set[str] = set()
        for w in raw.get("widgets", []):
            if not isinstance(w, dict):
                continue
            wtype = str(w.get("type", "")).lower()
            meta = _get_widget_meta(wtype)
            if meta is None:
                continue
            wid = str(w.get("id") or f"{wtype.replace(':', '-')}-{len(items) + 1}")
            if wid in seen:
                continue
            seen.add(wid)
            dc, dr = meta["default"]
            raw_cs = int(round(int(w.get("colSpan", dc)) * scale_x))
            raw_rs = int(round(int(w.get("rowSpan", dr)) * scale_y))
            cs, rs = _clamp_span(wtype, raw_cs, raw_rs, GRID_COLS, GRID_ROWS)
            raw_c = int(round(int(w.get("col", 0)) * scale_x))
            raw_r = int(round(int(w.get("row", 0)) * scale_y))
            col = max(0, min(GRID_COLS - cs, raw_c))
            row = max(0, min(GRID_ROWS - rs, raw_r))
            items.append({
                "id": wid,
                "type": wtype,
                "col": col,
                "row": row,
                "colSpan": cs,
                "rowSpan": rs,
                "config": dict(w.get("config") or {}),
            })
        state = {"enabled": bool(raw.get("enabled", True)), "cols": GRID_COLS, "rows": GRID_ROWS, "widgets": items}
        if migrated:
            save_widgets_state(state)
        return state
    except Exception:
        return _default_layout()


def save_widgets_state(state: dict[str, Any]) -> None:
    try:
        WIDGETS_STATE_FILE.parent.mkdir(parents=True, exist_ok=True)
        tmp = WIDGETS_STATE_FILE.with_suffix(".tmp")
        tmp.write_text(json.dumps(state, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
        os.replace(tmp, WIDGETS_STATE_FILE)
    except OSError:
        pass


def _rects_overlap(a: dict[str, Any], b: dict[str, Any]) -> bool:
    return not (
        a["col"] + a["colSpan"] <= b["col"]
        or b["col"] + b["colSpan"] <= a["col"]
        or a["row"] + a["rowSpan"] <= b["row"]
        or b["row"] + b["rowSpan"] <= a["row"]
    )


def _compute_bar_insets() -> tuple[int, int, int, int]:
    """Return `(top, right, bottom, left)` padding reserved for the primary bar."""
    try:
        pos_data = read_positions()
        bar = pos_data.get("bar", {}) if isinstance(pos_data, dict) else {}
        pos = str(bar.get("pos", "bottom"))
        thickness = int(bar.get("thickness", 52))
        gap = int(bar.get("gap", 8))
        pad = max(0, thickness + gap)
        if pos == "top":
            return (pad, 0, 0, 0)
        if pos == "bottom":
            return (0, 0, pad, 0)
        if pos == "left":
            return (0, 0, 0, pad)
        if pos == "right":
            return (0, pad, 0, 0)
    except Exception:
        pass
    return (0, 0, 60, 0)


# ---------------------------------------------------------------------------
# Exact fixed-cell container (prevents GTK4 children from inflating cells)
# ---------------------------------------------------------------------------


class _ExactBox(Gtk.Widget):
    """Fixed-size container enforcing exact `(width, height)` cell allocation in GTK4."""

    __gtype_name__ = "SaturnoExactCellBox"

    def __init__(self, width: int, height: int, child: Gtk.Widget) -> None:
        super().__init__()
        self._fw = max(1, int(width))
        self._fh = max(1, int(height))
        self._child = child
        self._child.set_parent(self)
        self.set_overflow(Gtk.Overflow.HIDDEN)

    def set_exact_size(self, width: int, height: int) -> None:
        nw = max(1, int(width))
        nh = max(1, int(height))
        if nw != self._fw or nh != self._fh:
            self._fw = nw
            self._fh = nh
            self.queue_resize()

    def do_measure(self, orientation: Gtk.Orientation, for_size: int) -> tuple[int, int, int, int]:
        size = self._fw if orientation == Gtk.Orientation.HORIZONTAL else self._fh
        return size, size, -1, -1

    def do_size_allocate(self, width: int, height: int, baseline: int) -> None:
        if self._child is not None and self._child.get_visible():
            self._child.measure(Gtk.Orientation.HORIZONTAL, -1)
            self._child.measure(Gtk.Orientation.VERTICAL, width)
            self._child.allocate(width, height, baseline, None)

    def do_dispose(self) -> None:
        if self._child is not None:
            self._child.unparent()
            self._child = None
        Gtk.Widget.do_dispose(self)


# ---------------------------------------------------------------------------
# Individual Desktop Widgets (responsive to their cell size)
# ---------------------------------------------------------------------------


class _BaseDesktopWidget(Gtk.Box):
    def __init__(self, spec: dict[str, Any]) -> None:
        super().__init__(orientation=Gtk.Orientation.VERTICAL, spacing=6)
        self.spec = spec
        self.set_hexpand(True)
        self.set_vexpand(True)
        self.add_css_class("dw-content")

    def apply_size_class(self) -> None:
        cs = int(self.spec.get("colSpan", 6))
        rs = int(self.spec.get("rowSpan", 4))
        compact = rs <= 2 or cs <= 4
        wide = cs >= 8
        if compact:
            self.add_css_class("dw-compact")
        else:
            self.remove_css_class("dw-compact")
        if wide:
            self.add_css_class("dw-wide")
        else:
            self.remove_css_class("dw-wide")

    def tick(self) -> None:
        """Periodic update called by the grid controller."""

    def on_destroy(self) -> None:
        """Cleanup hook when removed or rebuilt."""


class _ClockWidget(_BaseDesktopWidget):
    def __init__(self, spec: dict[str, Any]) -> None:
        super().__init__(spec)
        self.set_valign(Gtk.Align.CENTER)
        self.set_halign(Gtk.Align.FILL)

        self._time_lbl = Gtk.Label(xalign=0.0)
        self._time_lbl.add_css_class("dw-clock-time")
        self._date_lbl = Gtk.Label(xalign=0.0, ellipsize=Pango.EllipsizeMode.END)
        self._date_lbl.add_css_class("dw-clock-date")
        self._sub_lbl = Gtk.Label(xalign=0.0, ellipsize=Pango.EllipsizeMode.END)
        self._sub_lbl.add_css_class("dw-clock-sub")

        self.append(self._time_lbl)
        self.append(self._date_lbl)
        self.append(self._sub_lbl)
        self.apply_size_class()
        self.tick()

    def apply_size_class(self) -> None:
        super().apply_size_class()
        rs = int(self.spec.get("rowSpan", 4))
        cs = int(self.spec.get("colSpan", 6))
        self._sub_lbl.set_visible(rs >= 3 and cs >= 5)

    def tick(self) -> None:
        now = datetime.now()
        self._time_lbl.set_label(now.strftime("%H:%M"))
        day_name = _DAYS_ES[now.weekday()]
        month_name = _MONTHS_ES[now.month - 1]
        if int(self.spec.get("colSpan", 6)) <= 4:
            self._date_lbl.set_label(f"{day_name[:3]} {now.day} {month_name[:3]}")
        else:
            self._date_lbl.set_label(f"{day_name}, {now.day} de {month_name}")
        self._sub_lbl.set_label(now.strftime("Turing OS · %Y"))


class _MusicWidget(_BaseDesktopWidget):
    """Universal MPRIS widget (Spotify, Chrome, Firefox, YouTube Music, VLC, MPV)."""

    def __init__(self, spec: dict[str, Any]) -> None:
        super().__init__(spec)
        self.set_valign(Gtk.Align.FILL)
        self._last_art_url: str = ""
        self._polling: bool = False

        top = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=12, vexpand=True)
        top.set_valign(Gtk.Align.CENTER)

        self._art = FixedCoverPicture(72, 72, css_class="dw-album-art")
        self._art_fallback = Gtk.Image.new_from_icon_name("audio-x-generic-symbolic")
        self._art_fallback.set_pixel_size(28)
        self._art_fallback.add_css_class("dw-album-fallback")

        self._art_stack = Gtk.Stack()
        self._art_stack.set_size_request(72, 72)
        self._art_stack.set_valign(Gtk.Align.CENTER)
        self._art_stack.add_named(self._art_fallback, "empty")
        self._art_stack.add_named(self._art, "art")
        self._art_stack.set_visible_child_name("empty")
        top.append(self._art_stack)

        meta = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=2, hexpand=True)
        meta.set_valign(Gtk.Align.CENTER)
        self._source_lbl = Gtk.Label(label="MPRIS", xalign=0.0, ellipsize=Pango.EllipsizeMode.END)
        self._source_lbl.add_css_class("dw-music-source")
        self._title_lbl = Gtk.Label(label="Sin reproducción", xalign=0.0, ellipsize=Pango.EllipsizeMode.END)
        self._title_lbl.add_css_class("dw-music-title")
        self._artist_lbl = Gtk.Label(label="Abre Spotify o un reproductor", xalign=0.0, ellipsize=Pango.EllipsizeMode.END)
        self._artist_lbl.add_css_class("dw-music-artist")
        meta.append(self._source_lbl)
        meta.append(self._title_lbl)
        meta.append(self._artist_lbl)
        top.append(meta)
        self.append(top)

        self._progress = Gtk.ProgressBar()
        self._progress.add_css_class("dw-progress")
        self._progress.set_fraction(0.0)
        self.append(self._progress)

        self._controls = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8, halign=Gtk.Align.CENTER)
        prev_btn = Gtk.Button.new_from_icon_name("media-skip-backward-symbolic")
        self._play_btn = Gtk.Button.new_from_icon_name("media-playback-start-symbolic")
        next_btn = Gtk.Button.new_from_icon_name("media-skip-forward-symbolic")
        for b in (prev_btn, self._play_btn, next_btn):
            b.add_css_class("dw-media-btn")
            b.set_can_focus(False)
        self._play_btn.add_css_class("dw-media-play")

        prev_btn.connect("clicked", lambda *_: self._cmd("previous"))
        self._play_btn.connect("clicked", lambda *_: self._cmd("play-pause"))
        next_btn.connect("clicked", lambda *_: self._cmd("next"))
        self._controls.append(prev_btn)
        self._controls.append(self._play_btn)
        self._controls.append(next_btn)
        self.append(self._controls)

        self.apply_size_class()
        self.tick()

    def apply_size_class(self) -> None:
        super().apply_size_class()
        rs = int(self.spec.get("rowSpan", 4))
        cs = int(self.spec.get("colSpan", 6))
        art_sz = 46 if rs <= 2 else (72 if rs <= 4 else 92)
        if hasattr(self._art, "set_fixed_size"):
            self._art.set_fixed_size(art_sz, art_sz)
        else:
            self._art.set_size_request(art_sz, art_sz)
        self._art_stack.set_size_request(art_sz, art_sz)
        self._progress.set_visible(rs >= 3)
        self._controls.set_visible(rs >= 3 or cs >= 6)

    def _cmd(self, action: str) -> None:
        if not shutil.which("playerctl"):
            return
        run_bg_async(
            lambda: subprocess.run(["playerctl", action], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, check=False),
            lambda *_: GLib.timeout_add(160, lambda: (self.tick(), False)[1]),
        )

    @staticmethod
    def _fetch_mpris() -> dict[str, Any]:
        if not shutil.which("playerctl"):
            return {"ok": False}
        fmt = "{{playerName}}\t{{status}}\t{{title}}\t{{artist}}\t{{position}}\t{{mpris:length}}\t{{mpris:artUrl}}"
        try:
            res = subprocess.run(
                ["playerctl", "metadata", "--format", fmt],
                capture_output=True,
                text=True,
                timeout=1.5,
                check=False,
            )
        except Exception:
            return {"ok": False}
        if res.returncode != 0 or not res.stdout.strip():
            return {"ok": False}
        parts = res.stdout.strip().split("\t")
        while len(parts) < 7:
            parts.append("")
        player, status, title, artist, pos_s, len_s, art_url = parts[:7]
        frac = 0.0
        try:
            pos_v = float(pos_s)
            len_v = float(len_s)
            if len_v > 0:
                frac = max(0.0, min(1.0, pos_v / len_v))
        except ValueError:
            pass
        return {
            "ok": True,
            "player": player.capitalize() or "Reproductor",
            "status": status.lower(),
            "title": title or "Sin título",
            "artist": artist or "",
            "fraction": frac,
            "art_url": art_url.strip(),
        }

    @staticmethod
    def _resolve_art_file(art_url: str) -> str | None:
        if not art_url:
            return None
        if art_url.startswith("file://"):
            p = art_url[7:]
            return p if Path(p).is_file() else None
        if art_url.startswith(("http://", "https://")):
            try:
                ART_CACHE_DIR.mkdir(parents=True, exist_ok=True)
                digest = hashlib.sha1(art_url.encode("utf-8")).hexdigest()[:16]
                dst = ART_CACHE_DIR / f"{digest}.img"
                if not dst.is_file():
                    req = urllib.request.Request(art_url, headers={"User-Agent": "TuringOS-Widget/1.0"})
                    with urllib.request.urlopen(req, timeout=3.0) as resp:
                        data = resp.read(2 * 1024 * 1024)
                    if data:
                        dst.write_bytes(data)
                return str(dst) if dst.is_file() else None
            except Exception:
                return None
        return None

    def tick(self) -> None:
        if self._polling:
            return
        self._polling = True
        run_bg_async(self._fetch_mpris, self._apply_mpris)

    def _apply_mpris(self, data: dict[str, Any] | None, err: Exception | None) -> None:
        self._polling = False
        if err or not data or not data.get("ok"):
            self._source_lbl.set_label("MPRIS · En espera")
            self._title_lbl.set_label("Sin reproducción")
            self._artist_lbl.set_label("Compatible con Spotify, navegador y VLC")
            self._play_btn.set_icon_name("media-playback-start-symbolic")
            self._progress.set_fraction(0.0)
            self._art_stack.set_visible_child_name("empty")
            self._last_art_url = ""
            return

        self._source_lbl.set_label(str(data["player"]))
        self._title_lbl.set_label(str(data["title"]))
        self._artist_lbl.set_label(str(data["artist"] or data["player"]))
        icon = "media-playback-pause-symbolic" if data["status"] == "playing" else "media-playback-start-symbolic"
        self._play_btn.set_icon_name(icon)
        self._progress.set_fraction(float(data["fraction"]))

        art_url = str(data.get("art_url") or "")
        if art_url != self._last_art_url:
            self._last_art_url = art_url
            if not art_url:
                self._art_stack.set_visible_child_name("empty")
            else:
                def _dl() -> str | None:
                    return self._resolve_art_file(art_url)

                def _set(path: str | None, _e: Exception | None) -> None:
                    if path and art_url == self._last_art_url:
                        self._art.set_texture_file(path)
                        self._art_stack.set_visible_child_name("art")
                    elif art_url == self._last_art_url:
                        self._art_stack.set_visible_child_name("empty")

                run_bg_async(_dl, _set)


class _SysMonWidget(_BaseDesktopWidget):
    """Lightweight CPU/RAM/GPU monitor reading /proc directly (+ nvidia-smi if present)."""

    def __init__(self, spec: dict[str, Any]) -> None:
        super().__init__(spec)
        self.set_valign(Gtk.Align.CENTER)
        self._prev_cpu: tuple[int, int] | None = None
        self._has_nvidia = shutil.which("nvidia-smi") is not None
        self._polling = False

        self._hdr = Gtk.Label(label="SISTEMA", xalign=0.0)
        self._hdr.add_css_class("dw-sys-header")
        self.append(self._hdr)

        self._cpu_box, self._cpu_val, self._cpu_bar = self._make_meter_box("CPU")
        self._ram_box, self._ram_val, self._ram_bar = self._make_meter_box("RAM")
        self._gpu_box, self._gpu_val, self._gpu_bar = self._make_meter_box("GPU")
        if not self._has_nvidia:
            self._gpu_box.set_visible(False)
        self.apply_size_class()
        self.tick()

    def apply_size_class(self) -> None:
        super().apply_size_class()
        rs = int(self.spec.get("rowSpan", 4))
        self.set_spacing(3 if rs <= 2 else 6)
        self._hdr.set_visible(rs >= 3)
        self._gpu_box.set_visible(self._has_nvidia)

    def _make_meter_box(self, label: str) -> tuple[Gtk.Box, Gtk.Label, Gtk.ProgressBar]:
        wrap = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=3)
        top = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL)
        lbl = Gtk.Label(label=label, xalign=0.0, hexpand=True)
        lbl.add_css_class("dw-sys-label")
        val = Gtk.Label(label="0%", xalign=1.0)
        val.add_css_class("dw-sys-value")
        top.append(lbl)
        top.append(val)
        bar = Gtk.ProgressBar()
        bar.add_css_class("dw-progress")
        wrap.append(top)
        wrap.append(bar)
        self.append(wrap)
        return wrap, val, bar

    def _sample(self) -> dict[str, Any]:
        cpu_pct = 0.0
        try:
            line = Path("/proc/stat").read_text(encoding="utf-8").splitlines()[0]
            nums = [int(x) for x in line.split()[1:9]]
            idle = nums[3] + (nums[4] if len(nums) > 4 else 0)
            total = sum(nums)
            if self._prev_cpu is not None:
                dt = max(1, total - self._prev_cpu[1])
                di = idle - self._prev_cpu[0]
                cpu_pct = max(0.0, min(100.0, (1.0 - di / dt) * 100.0))
            self._prev_cpu = (idle, total)
        except Exception:
            pass

        ram_pct = 0.0
        ram_text = "0%"
        try:
            info: dict[str, int] = {}
            for row in Path("/proc/meminfo").read_text(encoding="utf-8").splitlines():
                k, _, rest = row.partition(":")
                if k in ("MemTotal", "MemAvailable"):
                    info[k] = int(rest.strip().split()[0])
            tot = info.get("MemTotal", 0)
            avail = info.get("MemAvailable", 0)
            if tot > 0:
                used = tot - avail
                ram_pct = (used / tot) * 100.0
                ram_text = f"{used / 1048576:.1f}/{tot / 1048576:.0f}G"
        except Exception:
            pass

        gpu_pct: float | None = None
        if self._has_nvidia:
            try:
                res = subprocess.run(
                    ["nvidia-smi", "--query-gpu=utilization.gpu", "--format=csv,noheader,nounits"],
                    capture_output=True,
                    text=True,
                    timeout=1.5,
                    check=False,
                )
                if res.returncode == 0 and res.stdout.strip():
                    gpu_pct = max(0.0, min(100.0, float(res.stdout.strip().splitlines()[0])))
            except Exception:
                pass

        return {"cpu": cpu_pct, "ram": ram_pct, "ram_text": ram_text, "gpu": gpu_pct}

    def tick(self) -> None:
        if self._polling:
            return
        self._polling = True
        run_bg_async(self._sample, self._apply)

    def _apply(self, data: dict[str, Any] | None, err: Exception | None) -> None:
        self._polling = False
        if err or not data:
            return
        self._cpu_val.set_label(f"{data['cpu']:.0f}%")
        self._cpu_bar.set_fraction(data["cpu"] / 100.0)
        self._ram_val.set_label(str(data["ram_text"]))
        self._ram_bar.set_fraction(data["ram"] / 100.0)
        if data["gpu"] is not None:
            self._gpu_val.set_label(f"{data['gpu']:.0f}%")
            self._gpu_bar.set_fraction(data["gpu"] / 100.0)


class _CommunityJsonWidget(_BaseDesktopWidget):
    """Generic Waybar/Polybar JSON `.turing-widget` renderer."""

    def __init__(self, spec: dict[str, Any], pack: WidgetPack) -> None:
        super().__init__(spec)
        self._pack = pack
        self._polling = False
        self._last_run_ts: float = 0.0
        self.set_valign(Gtk.Align.CENTER)
        self.add_css_class(f"dw-pack-{pack.id}")

        self._title_lbl = Gtk.Label(label=pack.name.upper(), xalign=0.0, ellipsize=Pango.EllipsizeMode.END)
        self._title_lbl.add_css_class("dw-pack-title")
        self._value_lbl = Gtk.Label(label="…", xalign=0.0, ellipsize=Pango.EllipsizeMode.END)
        self._value_lbl.add_css_class("dw-pack-value")
        self._sub_lbl = Gtk.Label(label=pack.description or pack.author, xalign=0.0, wrap=True, max_width_chars=28)
        self._sub_lbl.add_css_class("dw-pack-sub")
        self._bar = Gtk.ProgressBar()
        self._bar.add_css_class("dw-progress")
        self._bar.set_visible(False)

        self.append(self._title_lbl)
        self.append(self._value_lbl)
        self.append(self._sub_lbl)
        self.append(self._bar)
        self.apply_size_class()
        self.tick(force=True)

    def apply_size_class(self) -> None:
        super().apply_size_class()
        rs = int(self.spec.get("rowSpan", 3))
        self._sub_lbl.set_visible(rs >= 3)

    def tick(self, force: bool = False) -> None:
        import time

        if self._polling:
            return
        now = time.monotonic()
        if not force and self._last_run_ts > 0 and (now - self._last_run_ts) < self._pack.interval_sec:
            return
        self._polling = True
        self._last_run_ts = now
        run_bg_async(lambda: run_widget_pack(self._pack), self._apply)

    def _apply(self, data: dict[str, Any] | None, err: Exception | None) -> None:
        import time

        self._polling = False
        if err or not data:
            self._last_run_ts = max(0.0, time.monotonic() - max(0, self._pack.interval_sec - 30))
            return
        if data.get("css_class") == "error":
            self._last_run_ts = max(0.0, time.monotonic() - max(0, self._pack.interval_sec - 30))
        alt = str(data.get("alt") or "").strip()
        hdr = f"{self._pack.name.upper()} · {alt.upper()}" if alt and alt.lower() != self._pack.name.lower() else self._pack.name.upper()
        self._title_lbl.set_label(hdr)
        self._value_lbl.set_label(str(data.get("text") or "—"))
        tip = str(data.get("tooltip") or "").strip()
        if tip:
            self._sub_lbl.set_label(tip)
        pct = data.get("percentage")
        if pct is not None:
            self._bar.set_visible(True)
            self._bar.set_fraction(max(0.0, min(1.0, float(pct) / 100.0)))
        else:
            self._bar.set_visible(False)


class _EwwYuckWidget(_BaseDesktopWidget):
    """Native GTK4 renderer for Eww `.yuck` community widgets."""

    def __init__(self, spec: dict[str, Any], pack: WidgetPack) -> None:
        super().__init__(spec)
        self._pack = pack
        self.add_css_class(f"dw-pack-{pack.id}")
        self._host: YuckWidgetHost | None = None
        if pack.yuck_path is not None and pack.yuck_path.is_file():
            self._host = YuckWidgetHost(pack.yuck_path, entry_widget=pack.entry_widget, pack_dir=pack.path)
            self.append(self._host)
        else:
            self.append(Gtk.Label(label=f"{pack.name}: falta archivo .yuck"))

    def on_destroy(self) -> None:
        if self._host is not None:
            self._host.destroy_host()
            self._host = None


def _build_widget_content(spec: dict[str, Any]) -> _BaseDesktopWidget:
    wtype = spec["type"]
    if wtype == "clock":
        return _ClockWidget(spec)
    if wtype == "music":
        return _MusicWidget(spec)
    if wtype.startswith("pack:"):
        pk = get_widget_pack(wtype[5:])
        if pk is not None:
            if pk.kind == "eww_yuck":
                return _EwwYuckWidget(spec, pk)
            return _CommunityJsonWidget(spec, pk)
    return _SysMonWidget(spec)


# ---------------------------------------------------------------------------
# Desktop Widgets Grid Window (Layer.BOTTOM)
# ---------------------------------------------------------------------------


class DesktopWidgetsWindow(Gtk.ApplicationWindow):
    """Full-screen Layer.BOTTOM grid host with zero-jitter drag & 4-corner resize."""

    def __init__(
        self,
        app: Adw.Application,
        theme_manager: ThemeManager,
        layer_shell,
        on_exit_edit: Callable[[], None] | None = None,
    ) -> None:
        super().__init__(application=app, title="desktopwidgets")
        self.theme_manager = theme_manager
        self._layer_shell = layer_shell
        self._on_exit_edit = on_exit_edit

        self._state: dict[str, Any] = load_widgets_state()
        self._edit_mode: bool = False
        self._cards: dict[str, _ExactBox] = {}
        self._contents: dict[str, _BaseDesktopWidget] = {}
        self._screen_w: int = 1920
        self._screen_h: int = 1080
        self._preview: tuple[int, int, int, int, bool] | None = None
        self._drag_ctx: dict[str, Any] | None = None
        self._tick_count: int = 0
        self._timer_id: int | None = None
        self._input_idle_id: int | None = None

        self.set_decorated(False)
        self.set_resizable(False)
        self.add_css_class("desktop-widgets-window")
        self.add_css_class("saturno-window")
        self._refresh_screen_size()
        self._pack_css_providers: dict[str, Gtk.CssProvider] = {}
        self.theme_manager.attach_window(self)
        self.theme_manager.on_theme_changed(lambda *_: (self._sync_pack_css(), self._queue_grid_draw()))
        self._sync_pack_css()

        if self._layer_shell is not None:
            self._layer_shell.init_for_window(self)
            self._layer_shell.set_namespace(self, "desktopwidgets")
            self._layer_shell.set_layer(self, self._layer_shell.Layer.BOTTOM)
            self._layer_shell.set_keyboard_mode(self, self._layer_shell.KeyboardMode.NONE)
            self._layer_shell.set_exclusive_zone(self, -1)
            for edge in (
                self._layer_shell.Edge.TOP,
                self._layer_shell.Edge.BOTTOM,
                self._layer_shell.Edge.LEFT,
                self._layer_shell.Edge.RIGHT,
            ):
                self._layer_shell.set_anchor(self, edge, True)
                self._layer_shell.set_margin(self, edge, 0)

        self._overlay = Gtk.Overlay()
        self._grid_canvas = Gtk.DrawingArea()
        self._grid_canvas.set_draw_func(self._draw_grid_overlay)
        self._grid_canvas.set_content_width(self._screen_w)
        self._grid_canvas.set_content_height(self._screen_h)
        self._grid_canvas.set_hexpand(True)
        self._grid_canvas.set_vexpand(True)
        self._overlay.set_child(self._grid_canvas)

        self._fixed = Gtk.Fixed()
        self._fixed.set_hexpand(True)
        self._fixed.set_vexpand(True)
        self._overlay.add_overlay(self._fixed)

        self._toolbar = self._build_edit_toolbar()
        self._toolbar.set_halign(Gtk.Align.CENTER)
        self._toolbar.set_valign(Gtk.Align.START)
        self._toolbar.set_visible(False)
        self._overlay.add_overlay(self._toolbar)

        self._store_card = self._build_store_modal()
        self._store_card.set_halign(Gtk.Align.CENTER)
        self._store_card.set_valign(Gtk.Align.CENTER)
        self._store_card.set_visible(False)
        self._overlay.add_overlay(self._store_card)

        # Single stationary GestureDrag on overlay -> ZERO feedback jitter!
        drag = Gtk.GestureDrag()
        drag.set_propagation_phase(Gtk.PropagationPhase.CAPTURE)
        drag.connect("drag-begin", self._on_overlay_drag_begin)
        drag.connect("drag-update", self._on_overlay_drag_update)
        drag.connect("drag-end", self._on_overlay_drag_end)
        self._overlay.add_controller(drag)

        # Hover cursor feedback for corner resize handles in edit mode
        motion = Gtk.EventControllerMotion()
        motion.connect("motion", self._on_overlay_motion)
        self._overlay.add_controller(motion)

        self.set_default_size(self._screen_w, self._screen_h)
        self.set_child(self._overlay)
        self.connect("map", self._on_mapped)
        self.connect("destroy", self._on_destroy)

        self._rebuild_widgets()
        self._start_timer()
        if self._state.get("enabled", True):
            self.set_visible(True)

    def _build_edit_toolbar(self) -> Gtk.Box:
        bar = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=6)
        bar.add_css_class("dw-edit-toolbar")
        bar.set_margin_top(14)
        self._populate_edit_toolbar(bar)
        return bar

    def _populate_edit_toolbar(self, bar: Gtk.Box) -> None:
        while (ch := bar.get_first_child()) is not None:
            bar.remove(ch)

        lbl = Gtk.Label(label="Widgets")
        lbl.add_css_class("dw-toolbar-title")
        bar.append(lbl)

        for wtype, meta in WIDGET_SPECS.items():
            btn = Gtk.Button(label=f"+ {meta['label']}")
            btn.add_css_class("pill")
            btn.add_css_class("dw-toolbar-btn")
            btn.set_can_focus(False)
            btn.connect("clicked", lambda _b, wt=wtype: self.add_widget(wt))
            bar.append(btn)

        for pk in list_widget_packs():
            wt = f"pack:{pk.id}"
            btn = Gtk.Button(label=f"+ {pk.name}")
            tag = "Eww .yuck" if pk.kind == "eww_yuck" else "Waybar JSON"
            btn.set_tooltip_text(f"{pk.author} · {tag}")
            btn.add_css_class("pill")
            btn.add_css_class("dw-toolbar-btn")
            btn.set_can_focus(False)
            btn.connect("clicked", lambda _b, w_id=wt: self.add_widget(w_id))
            bar.append(btn)

        store_btn = Gtk.Button(label="Tienda")
        store_btn.add_css_class("pill")
        store_btn.add_css_class("dw-toolbar-btn")
        store_btn.set_can_focus(False)
        store_btn.connect("clicked", lambda *_: self._toggle_store_modal())
        bar.append(store_btn)

        done_btn = Gtk.Button(label="Listo")
        done_btn.add_css_class("pill")
        done_btn.add_css_class("suggested-action")
        done_btn.set_can_focus(False)
        done_btn.connect("clicked", lambda *_: self._finish_edit_clicked())
        bar.append(done_btn)

    def _build_store_modal(self) -> Gtk.Box:
        card = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=10)
        card.add_css_class("dw-store-card")
        card.set_size_request(520, -1)

        hdr = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        title_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=2, hexpand=True)
        t = Gtk.Label(label="Tienda de Widgets (Eww + Waybar)", xalign=0.0)
        t.add_css_class("dw-store-title")
        s = Gtk.Label(label="Widgets .yuck ejecutados nativamente en GTK4 dentro de tu malla 24×12", xalign=0.0)
        s.add_css_class("dw-store-sub")
        title_box.append(t)
        title_box.append(s)
        close_btn = Gtk.Button.new_from_icon_name("window-close-symbolic")
        close_btn.add_css_class("dw-ctrl-btn")
        close_btn.set_can_focus(False)
        close_btn.connect("clicked", lambda *_: self._store_card.set_visible(False))
        hdr.append(title_box)
        hdr.append(close_btn)
        card.append(hdr)

        self._store_list = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
        card.append(self._store_list)
        self._refresh_store_list()
        return card

    def _refresh_store_list(self) -> None:
        while (ch := self._store_list.get_first_child()) is not None:
            self._store_list.remove(ch)

        for item in list_store_catalog():
            row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=10)
            row.add_css_class("dw-store-row")

            info = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=2, hexpand=True)
            name_line = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=6)
            nl = Gtk.Label(label=item["name"], xalign=0.0)
            nl.add_css_class("dw-sys-label")
            badge_txt = "EWW .yuck" if item.get("kind") == "eww_yuck" else "WAYBAR"
            badge = Gtk.Label(label=badge_txt)
            badge.add_css_class("dw-store-badge")
            name_line.append(nl)
            name_line.append(badge)
            desc = Gtk.Label(label=item.get("description") or item.get("author", ""), xalign=0.0, wrap=True, max_width_chars=42)
            desc.add_css_class("dw-pack-sub")
            info.append(name_line)
            info.append(desc)
            row.append(info)

            actions = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=6, valign=Gtk.Align.CENTER)
            pid = item["id"]
            if item.get("installed"):
                add_btn = Gtk.Button(label="Añadir")
                add_btn.add_css_class("pill")
                add_btn.add_css_class("suggested-action")
                add_btn.add_css_class("dw-toolbar-btn")
                add_btn.set_can_focus(False)
                add_btn.connect("clicked", lambda _b, w=pid: (self.add_widget(f"pack:{w}"), self._store_card.set_visible(False)))
                actions.append(add_btn)
                if not item.get("external"):
                    rem_btn = Gtk.Button(label="Quitar")
                    rem_btn.add_css_class("pill")
                    rem_btn.add_css_class("dw-toolbar-btn")
                    rem_btn.set_can_focus(False)
                    rem_btn.connect("clicked", lambda _b, w=pid: self._on_store_uninstall(w))
                    actions.append(rem_btn)
            else:
                inst_btn = Gtk.Button(label="Instalar")
                inst_btn.add_css_class("pill")
                inst_btn.add_css_class("suggested-action")
                inst_btn.add_css_class("dw-toolbar-btn")
                inst_btn.set_can_focus(False)
                inst_btn.connect("clicked", lambda _b, w=pid: self._on_store_install(w))
                actions.append(inst_btn)

            row.append(actions)
            self._store_list.append(row)

    def _toggle_store_modal(self) -> None:
        show = not self._store_card.get_visible()
        if show:
            self._refresh_store_list()
        self._store_card.set_visible(show)

    def _on_store_install(self, pack_id: str) -> None:
        if install_store_widget(pack_id):
            self._sync_pack_css()
            self._populate_edit_toolbar(self._toolbar)
            self._refresh_store_list()

    def _on_store_uninstall(self, pack_id: str) -> None:
        wtype = f"pack:{pack_id}"
        self._state["widgets"] = [w for w in self._state["widgets"] if w.get("type") != wtype]
        save_widgets_state(self._state)
        uninstall_widget_pack(pack_id)
        self._populate_edit_toolbar(self._toolbar)
        self._refresh_store_list()
        self._rebuild_widgets()

    def _finish_edit_clicked(self) -> None:
        self.set_edit_mode(False)
        if self._on_exit_edit is not None:
            self._on_exit_edit()

    def _refresh_screen_size(self) -> None:
        display = Gdk.Display.get_default()
        if display is None:
            return
        monitors = display.get_monitors()
        if monitors.get_n_items() > 0:
            mon = monitors.get_item(0)
            geom = mon.get_geometry()
            if geom.width > 0 and geom.height > 0:
                self._screen_w = int(geom.width)
                self._screen_h = int(geom.height)

    def _grid_metrics(self) -> tuple[float, float, float, float]:
        w = self._screen_w
        h = self._screen_h
        top_b, right_b, bottom_b, left_b = _compute_bar_insets()
        cols = self._state["cols"]
        rows = self._state["rows"]
        ox = float(left_b + GRID_MARGIN)
        oy = float(top_b + GRID_MARGIN)
        usable_w = max(200.0, float(w - left_b - right_b - GRID_MARGIN * 2))
        usable_h = max(200.0, float(h - top_b - bottom_b - GRID_MARGIN * 2))
        cell_w = (usable_w - GRID_GAP * (cols - 1)) / cols
        cell_h = (usable_h - GRID_GAP * (rows - 1)) / rows
        return ox, oy, cell_w, cell_h

    def _cell_rect(self, col: int, row: int, col_span: int, row_span: int) -> tuple[int, int, int, int]:
        ox, oy, cw, ch = self._grid_metrics()
        x = ox + col * (cw + GRID_GAP)
        y = oy + row * (ch + GRID_GAP)
        w = col_span * cw + (col_span - 1) * GRID_GAP
        h = row_span * ch + (row_span - 1) * GRID_GAP
        return int(round(x)), int(round(y)), int(round(w)), int(round(h))

    def _can_place(self, cand: dict[str, Any], ignore_id: str | None = None) -> bool:
        cols = self._state["cols"]
        rows = self._state["rows"]
        if cand["col"] < 0 or cand["row"] < 0:
            return False
        if cand["col"] + cand["colSpan"] > cols or cand["row"] + cand["rowSpan"] > rows:
            return False
        for other in self._state["widgets"]:
            if other["id"] == ignore_id:
                continue
            if _rects_overlap(cand, other):
                return False
        return True

    def _find_free_slot(self, col_span: int, row_span: int) -> tuple[int, int] | None:
        cols = self._state["cols"]
        rows = self._state["rows"]
        for r in range(rows - row_span + 1):
            for c in range(cols - col_span + 1):
                if self._can_place({"col": c, "row": r, "colSpan": col_span, "rowSpan": row_span}):
                    return c, r
        return None

    # ------------------------------------------------------------------
    # Stationary hit-testing: move vs 4-corner resize vs toolbar/remove
    # ------------------------------------------------------------------

    def _point_in_widget_bounds(self, px: float, py: float, widget: Gtk.Widget) -> bool:
        alloc = widget.get_allocation()
        if not widget.get_visible() or alloc.width <= 0 or alloc.height <= 0:
            return False
        res = widget.translate_coordinates(self._overlay, 0, 0)
        if res is None:
            return False
        if len(res) == 3:
            ok, wx, wy = res
            if not ok:
                return False
        elif len(res) == 2:
            wx, wy = res
        else:
            return False
        return wx <= px <= wx + alloc.width and wy <= py <= wy + alloc.height

    def _hit_test(self, px: float, py: float) -> tuple[dict[str, Any], str] | None:
        """Return `(spec, mode)` where mode is `'move' | 'nw' | 'ne' | 'sw' | 'se'`."""
        for spec in reversed(self._state["widgets"]):
            rx, ry, rw, rh = self._cell_rect(spec["col"], spec["row"], spec["colSpan"], spec["rowSpan"])
            if not (rx - 10 <= px <= rx + rw + 10 and ry - 10 <= py <= ry + rh + 10):
                continue
            corners = (
                ("nw", rx + 10, ry + 10),
                ("ne", rx + rw - 10, ry + 10),
                ("sw", rx + 10, ry + rh - 10),
                ("se", rx + rw - 10, ry + rh - 10),
            )
            best_mode = None
            best_d2 = float(CORNER_HIT_PX * CORNER_HIT_PX)
            for cname, cx, cy in corners:
                d2 = (px - cx) * (px - cx) + (py - cy) * (py - cy)
                if d2 <= best_d2:
                    best_d2 = d2
                    best_mode = cname
            if best_mode is not None:
                return spec, best_mode
            if rx <= px <= rx + rw and ry <= py <= ry + rh:
                return spec, "move"
        return None

    def _on_overlay_motion(self, _ctrl, px: float, py: float) -> None:
        if not self._edit_mode or self._drag_ctx is not None:
            return
        hit = self._hit_test(px, py)
        cursor_name = "default"
        if hit is not None:
            _spec, mode = hit
            cursor_name = {
                "nw": "nw-resize",
                "ne": "ne-resize",
                "sw": "sw-resize",
                "se": "se-resize",
                "move": "grab",
            }.get(mode, "default")
        self._overlay.set_cursor_from_name(cursor_name)

    def _on_overlay_drag_begin(self, gesture: Gtk.GestureDrag, sx: float, sy: float) -> None:
        if not self._edit_mode:
            gesture.set_state(Gtk.EventSequenceState.DENIED)
            return
        # Let toolbar & store modal clicks pass straight through
        if self._store_card.get_visible() or self._point_in_widget_bounds(sx, sy, self._toolbar):
            gesture.set_state(Gtk.EventSequenceState.DENIED)
            return
        # Let remove buttons pass straight through
        for box in self._cards.values():
            card = getattr(box, "_card", None)
            del_btn = getattr(card, "_del_btn", None)
            if del_btn is not None and self._point_in_widget_bounds(sx, sy, del_btn):
                gesture.set_state(Gtk.EventSequenceState.DENIED)
                return

        hit = self._hit_test(sx, sy)
        if hit is None:
            gesture.set_state(Gtk.EventSequenceState.DENIED)
            return
        spec, mode = hit
        box = self._cards.get(spec["id"])
        if box is None:
            return
        card = getattr(box, "_card", None)
        if card is not None:
            card.add_css_class("is-dragging")
        ox, oy, ow, oh = self._cell_rect(spec["col"], spec["row"], spec["colSpan"], spec["rowSpan"])
        self._drag_ctx = {
            "spec": spec,
            "mode": mode,
            "orig_rect": (ox, oy, ow, oh),
            "orig_cell": (spec["col"], spec["row"], spec["colSpan"], spec["rowSpan"]),
            "target": (spec["col"], spec["row"], spec["colSpan"], spec["rowSpan"]),
            "valid": True,
        }
        gesture.set_state(Gtk.EventSequenceState.CLAIMED)
        self._overlay.set_cursor_from_name("grabbing" if mode == "move" else f"{mode}-resize")
        self._preview = (spec["col"], spec["row"], spec["colSpan"], spec["rowSpan"], True)
        self._grid_canvas.queue_draw()

    def _compute_resize_target(
        self,
        spec: dict[str, Any],
        mode: str,
        off_x: float,
        off_y: float,
    ) -> tuple[int, int, int, int]:
        ox, oy, cw, ch = self._grid_metrics()
        step_x = cw + GRID_GAP
        step_y = ch + GRID_GAP
        c0, r0, cs0, rs0 = self._drag_ctx["orig_cell"]
        meta = _get_widget_meta(spec["type"]) or WIDGET_SPECS["clock"]
        min_c, min_r = meta["min"]
        max_c, max_r = meta["max"]
        cols = self._state["cols"]
        rows = self._state["rows"]

        left, top, right, bottom = c0, r0, c0 + cs0, r0 + rs0
        dcol = int(round(off_x / step_x))
        drow = int(round(off_y / step_y))

        if "e" in mode:
            right = max(left + min_c, min(cols, min(left + max_c, right + dcol)))
        if "w" in mode:
            left = min(right - min_c, max(0, max(right - max_c, left + dcol)))
        if "s" in mode:
            bottom = max(top + min_r, min(rows, min(top + max_r, bottom + drow)))
        if "n" in mode:
            top = min(bottom - min_r, max(0, max(bottom - max_r, top + drow)))
        return left, top, right - left, bottom - top

    def _on_overlay_drag_update(self, _gesture: Gtk.GestureDrag, off_x: float, off_y: float) -> None:
        if self._drag_ctx is None:
            return
        ctx = self._drag_ctx
        spec = ctx["spec"]
        mode = ctx["mode"]
        ox, oy, cw, ch = self._grid_metrics()
        step_x = cw + GRID_GAP
        step_y = ch + GRID_GAP
        cols = self._state["cols"]
        rows = self._state["rows"]
        box = self._cards.get(spec["id"])
        if box is None:
            return

        if mode == "move":
            orig_x, orig_y, _ow, _oh = ctx["orig_rect"]
            nx = orig_x + off_x
            ny = orig_y + off_y
            self._fixed.move(box, nx, ny)
            tc = max(0, min(cols - spec["colSpan"], int(round((nx - ox) / step_x))))
            tr = max(0, min(rows - spec["rowSpan"], int(round((ny - oy) / step_y))))
            tcs, trs = spec["colSpan"], spec["rowSpan"]
        else:
            tc, tr, tcs, trs = self._compute_resize_target(spec, mode, off_x, off_y)
            # Only change widget frame when cell target changes (zero GTK thrashing/jitter!)
            if (tc, tr, tcs, trs) != ctx["target"]:
                px, py, pw, ph = self._cell_rect(tc, tr, tcs, trs)
                box.set_exact_size(pw, ph)
                self._fixed.move(box, px, py)
                card = getattr(box, "_card", None)
                size_lbl = getattr(card, "_size_lbl", None) if card is not None else None
                if size_lbl is not None:
                    meta = _get_widget_meta(spec["type"]) or WIDGET_SPECS["clock"]
                    min_c, min_r = meta["min"]
                    max_c, max_r = meta["max"]
                    size_lbl.set_label(f"{tcs}×{trs} ({min_c}×{min_r}–{max_c}×{max_r})")

        cand = {"col": tc, "row": tr, "colSpan": tcs, "rowSpan": trs}
        valid = self._can_place(cand, ignore_id=spec["id"])
        new_preview = (tc, tr, tcs, trs, valid)
        ctx["target"] = (tc, tr, tcs, trs)
        ctx["valid"] = valid
        if new_preview != self._preview:
            self._preview = new_preview
            self._grid_canvas.queue_draw()

    def _on_overlay_drag_end(self, _gesture: Gtk.GestureDrag, _off_x: float, _off_y: float) -> None:
        if self._drag_ctx is None:
            return
        ctx = self._drag_ctx
        self._drag_ctx = None
        spec = ctx["spec"]
        box = self._cards.get(spec["id"])
        card = getattr(box, "_card", None) if box is not None else None
        if card is not None:
            card.remove_css_class("is-dragging")

        if ctx["valid"]:
            tc, tr, tcs, trs = ctx["target"]
            spec["col"] = tc
            spec["row"] = tr
            spec["colSpan"] = tcs
            spec["rowSpan"] = trs
            save_widgets_state(self._state)

        self._preview = None
        self._overlay.set_cursor_from_name("default")
        self._relayout()

    # ------------------------------------------------------------------
    # Grid rendering
    # ------------------------------------------------------------------

    def _draw_grid_overlay(self, _area, cr, _w: int, _h: int) -> None:
        if not self._edit_mode:
            return
        ox, oy, cw, ch = self._grid_metrics()
        cols = self._state["cols"]
        rows = self._state["rows"]
        dark = self.theme_manager.is_dark

        cr.set_source_rgba(0.0, 0.0, 0.0, 0.22 if dark else 0.08)
        cr.paint()

        for r in range(rows):
            for c in range(cols):
                x = ox + c * (cw + GRID_GAP)
                y = oy + r * (ch + GRID_GAP)
                self._round_rect(cr, x, y, cw, ch, 10.0)
                if dark:
                    cr.set_source_rgba(1.0, 1.0, 1.0, 0.04)
                else:
                    cr.set_source_rgba(0.0, 0.0, 0.0, 0.03)
                cr.fill_preserve()
                if dark:
                    cr.set_source_rgba(1.0, 1.0, 1.0, 0.14)
                else:
                    cr.set_source_rgba(0.0, 0.0, 0.0, 0.10)
                cr.set_line_width(1.0)
                cr.stroke()

        if self._preview is not None:
            dc, dr, dcs, drs, valid = self._preview
            px, py, pw, ph = self._cell_rect(dc, dr, dcs, drs)
            self._round_rect(cr, px, py, pw, ph, 18.0)
            if valid:
                cr.set_source_rgba(0.22, 0.78, 0.56, 0.22)
                cr.fill_preserve()
                cr.set_source_rgba(0.22, 0.78, 0.56, 0.92)
            else:
                cr.set_source_rgba(0.95, 0.30, 0.30, 0.22)
                cr.fill_preserve()
                cr.set_source_rgba(0.95, 0.30, 0.30, 0.92)
            cr.set_line_width(2.0)
            cr.stroke()

    @staticmethod
    def _round_rect(cr, x: float, y: float, w: float, h: float, r: float) -> None:
        r = min(r, w * 0.5, h * 0.5)
        cr.new_sub_path()
        cr.arc(x + w - r, y + r, r, -math.pi * 0.5, 0.0)
        cr.arc(x + w - r, y + h - r, r, 0.0, math.pi * 0.5)
        cr.arc(x + r, y + h - r, r, math.pi * 0.5, math.pi)
        cr.arc(x + r, y + r, r, math.pi, math.pi * 1.5)
        cr.close_path()

    def _build_card(self, spec: dict[str, Any]) -> Gtk.Widget:
        ov = Gtk.Overlay()
        ov.add_css_class("dw-card")
        if self._edit_mode:
            ov.add_css_class("is-editing")

        content = _build_widget_content(spec)
        ov.set_child(content)
        self._contents[spec["id"]] = content

        # 4 corner resize grip dots (visual cue; hit-tested cleanly in _hit_test)
        grips: list[Gtk.Widget] = []
        for halign, valign in (
            (Gtk.Align.START, Gtk.Align.START),
            (Gtk.Align.END, Gtk.Align.START),
            (Gtk.Align.START, Gtk.Align.END),
            (Gtk.Align.END, Gtk.Align.END),
        ):
            dot = Gtk.Box()
            dot.add_css_class("dw-corner-grip")
            dot.set_halign(halign)
            dot.set_valign(valign)
            dot.set_can_target(False)
            dot.set_visible(self._edit_mode)
            ov.add_overlay(dot)
            grips.append(dot)

        # Compact header pill in edit mode (size/bounds + remove), never covers media controls
        top_pill = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=4)
        top_pill.set_halign(Gtk.Align.CENTER)
        top_pill.set_valign(Gtk.Align.START)
        top_pill.set_margin_top(6)
        top_pill.set_visible(self._edit_mode)

        meta = _get_widget_meta(spec["type"]) or WIDGET_SPECS["clock"]
        min_c, min_r = meta["min"]
        max_c, max_r = meta["max"]
        size_lbl = Gtk.Label(label=f"{spec['colSpan']}×{spec['rowSpan']} ({min_c}×{min_r}–{max_c}×{max_r})")
        size_lbl.add_css_class("dw-size-badge")
        size_lbl.set_can_target(False)
        size_lbl.set_valign(Gtk.Align.CENTER)

        del_btn = Gtk.Button.new_from_icon_name("window-close-symbolic")
        del_btn.set_tooltip_text("Quitar widget")
        del_btn.add_css_class("dw-ctrl-btn")
        del_btn.add_css_class("dw-remove-btn")
        del_btn.set_valign(Gtk.Align.CENTER)
        del_btn.set_can_focus(False)
        del_btn.connect("clicked", lambda _b, wid=spec["id"]: self.remove_widget(wid))

        top_pill.append(size_lbl)
        top_pill.append(del_btn)
        ov.add_overlay(top_pill)

        ov._del_btn = del_btn  # type: ignore[attr-defined]
        ov._grips = grips  # type: ignore[attr-defined]
        ov._size_lbl = size_lbl  # type: ignore[attr-defined]
        ov._top_pill = top_pill  # type: ignore[attr-defined]
        return ov

    def _rebuild_widgets(self) -> None:
        for box in list(self._cards.values()):
            self._fixed.remove(box)
        for content in list(self._contents.values()):
            content.on_destroy()
        self._cards.clear()
        self._contents.clear()

        for spec in self._state["widgets"]:
            x, y, w, h = self._cell_rect(spec["col"], spec["row"], spec["colSpan"], spec["rowSpan"])
            card = self._build_card(spec)
            box = _ExactBox(w, h, card)
            box._card = card  # type: ignore[attr-defined]
            self._fixed.put(box, x, y)
            self._cards[spec["id"]] = box

        self._schedule_input_region_sync()
        damage_liquidglass_bg()

    def _relayout(self) -> None:
        self._refresh_screen_size()
        self._grid_canvas.set_content_width(self._screen_w)
        self._grid_canvas.set_content_height(self._screen_h)
        for spec in self._state["widgets"]:
            box = self._cards.get(spec["id"])
            if box is None:
                continue
            x, y, w, h = self._cell_rect(spec["col"], spec["row"], spec["colSpan"], spec["rowSpan"])
            box.set_exact_size(w, h)
            self._fixed.move(box, x, y)
            card = getattr(box, "_card", None)
            size_lbl = getattr(card, "_size_lbl", None) if card is not None else None
            if size_lbl is not None:
                meta = _get_widget_meta(spec["type"]) or WIDGET_SPECS["clock"]
                min_c, min_r = meta["min"]
                max_c, max_r = meta["max"]
                size_lbl.set_label(f"{spec['colSpan']}×{spec['rowSpan']} ({min_c}×{min_r}–{max_c}×{max_r})")
            content = self._contents.get(spec["id"])
            if content is not None:
                content.apply_size_class()
                content.tick()
        self._grid_canvas.queue_draw()
        self._schedule_input_region_sync()

    def on_positions_changed(self) -> None:
        self._relayout()

    def _schedule_input_region_sync(self) -> None:
        if self._input_idle_id is not None:
            return

        def _apply() -> bool:
            self._input_idle_id = None
            if self._edit_mode:
                set_surface_input_rects(self, None)
            elif not self._state.get("enabled", True):
                set_surface_input_rects(self, [])
            else:
                rects = [
                    self._cell_rect(s["col"], s["row"], s["colSpan"], s["rowSpan"])
                    for s in self._state["widgets"]
                ]
                set_surface_input_rects(self, rects)
            return False

        self._input_idle_id = GLib.idle_add(_apply)

    def _on_mapped(self, *_args: Any) -> None:
        GLib.timeout_add(120, lambda: (self._relayout(), False)[1])

    def _sync_pack_css(self) -> None:
        display = Gdk.Display.get_default()
        if display is None:
            return
        for pk in list_widget_packs():
            css = render_widget_css(pk, self.theme_manager.tokens)
            if not css:
                continue
            prov = self._pack_css_providers.get(pk.id)
            if prov is None:
                prov = Gtk.CssProvider()
                Gtk.StyleContext.add_provider_for_display(display, prov, Gtk.STYLE_PROVIDER_PRIORITY_USER + 2)
                self._pack_css_providers[pk.id] = prov
            try:
                prov.load_from_string(css)
            except Exception:
                pass

    def _queue_grid_draw(self) -> None:
        self._grid_canvas.queue_draw()

    # ------------------------------------------------------------------
    # Public API (IPC & SUPER + K)
    # ------------------------------------------------------------------

    def set_edit_mode(self, enabled: bool) -> None:
        next_mode = bool(enabled)
        if next_mode == self._edit_mode:
            return
        self._edit_mode = next_mode
        self._preview = None
        self._drag_ctx = None
        self._overlay.set_cursor_from_name("default")
        self._toolbar.set_visible(next_mode)
        if not next_mode:
            self._store_card.set_visible(False)
        for box in self._cards.values():
            card = getattr(box, "_card", box)
            if next_mode:
                card.add_css_class("is-editing")
            else:
                card.remove_css_class("is-editing")
            top_pill = getattr(card, "_top_pill", None)
            if top_pill is not None:
                top_pill.set_visible(next_mode)
            for grip in getattr(card, "_grips", ()):
                grip.set_visible(next_mode)
        self._grid_canvas.queue_draw()
        self._schedule_input_region_sync()
        damage_liquidglass_bg()

    def add_widget(self, wtype: str) -> bool:
        meta = _get_widget_meta(wtype)
        if meta is None:
            return False
        dc, dr = meta["default"]
        mc, mr = meta["min"]
        slot = self._find_free_slot(dc, dr) or self._find_free_slot(mc, mr)
        if slot is None:
            return False
        cs, rs = (dc, dr) if self._can_place({"col": slot[0], "row": slot[1], "colSpan": dc, "rowSpan": dr}) else (mc, mr)
        used = {w["id"] for w in self._state["widgets"]}
        prefix = wtype.replace(":", "-")
        n = 1
        while f"{prefix}-{n}" in used:
            n += 1
        spec = {
            "id": f"{prefix}-{n}",
            "type": wtype,
            "col": slot[0],
            "row": slot[1],
            "colSpan": cs,
            "rowSpan": rs,
            "config": {},
        }
        self._state["widgets"].append(spec)
        save_widgets_state(self._state)
        self._rebuild_widgets()
        return True

    def remove_widget(self, widget_id: str) -> bool:
        before = len(self._state["widgets"])
        self._state["widgets"] = [w for w in self._state["widgets"] if w["id"] != widget_id]
        if len(self._state["widgets"]) == before:
            return False
        save_widgets_state(self._state)
        self._rebuild_widgets()
        return True

    def reload_from_disk(self) -> None:
        self._state = load_widgets_state()
        self.set_visible(bool(self._state.get("enabled", True)))
        self._rebuild_widgets()

    def _start_timer(self) -> None:
        if self._timer_id is not None:
            return
        self._timer_id = GLib.timeout_add(1500, self._on_tick)

    def _on_tick(self) -> bool:
        if not self.get_visible() or not self._state.get("enabled", True) or self._drag_ctx is not None:
            return True
        self._tick_count += 1
        for spec in self._state["widgets"]:
            content = self._contents.get(spec["id"])
            if content is None:
                continue
            wtype = spec["type"]
            if wtype == "music":
                content.tick()
            elif wtype == "sysmon" and self._tick_count % 2 == 0:
                content.tick()
            elif wtype == "clock" and self._tick_count % 4 == 0:
                content.tick()
            elif wtype.startswith("pack:") and self._tick_count % 4 == 0:
                if not isinstance(content, _EwwYuckWidget):
                    content.tick()
        return True

    def _on_destroy(self, *_args: Any) -> None:
        if self._timer_id is not None:
            try:
                GLib.source_remove(self._timer_id)
            except Exception:
                pass
            self._timer_id = None
        if self._input_idle_id is not None:
            try:
                GLib.source_remove(self._input_idle_id)
            except Exception:
                pass
            self._input_idle_id = None
        for content in self._contents.values():
            content.on_destroy()
