"""Shared DockFX state manager and reusable GTK4/Adw settings section."""

from __future__ import annotations

import json
import threading
from typing import Callable

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")
from gi.repository import Adw, Gtk

from .runner import (
    AGS_CONFIG_DIR,
    HYPR_CONFIG_DIR,
    ags_eval,
    ags_is_running,
    hyprctl_keyword,
    run_bg_async,
    run_cmd,
)
from .widgets import GuardedSwitchRow, SliderRow

TURING_CTL = AGS_CONFIG_DIR / "scripts" / "rings" / "turing-conf"
TURING_CONF = HYPR_CONFIG_DIR / "Turing.conf"
DOCKFX_SO = AGS_CONFIG_DIR / "plugins" / "dockfx" / "build" / "libdockfx.so"

DEFAULT_DOCKFX_STYLES: list[dict[str, str]] = [
    {"id": "genie", "label": "Genie (Lámpara mágica)", "description": "Embudo curvado suave hacia el icono del dock"},
    {"id": "scale", "label": "Scale (Zoom elástico)", "description": "Escalado proporcional con rebote suave al abrir"},
    {"id": "suction", "label": "Suction (Succión)", "description": "Arrastre asimétrico desde la esquina más cercana"},
    {"id": "fold", "label": "Fold (Pliegue 3D)", "description": "Inclinación en perspectiva 3D con arco parabólico"},
    {"id": "elastic", "label": "Elástico (Cinta fluida)", "description": "Estiramiento y compresión elástica hacia el dock"},
    {"id": "beam", "label": "Haz de luz (Beam / TV)", "description": "Compresión luminosa tipo haz hacia el icono"},
]


def _normalize_styles(raw_styles: object) -> list[dict[str, str]]:
    if not isinstance(raw_styles, list):
        return list(DEFAULT_DOCKFX_STYLES)
    out: list[dict[str, str]] = []
    for item in raw_styles:
        if not isinstance(item, dict):
            continue
        sid = str(item.get("id", "")).strip()
        if not sid:
            continue
        out.append({
            "id": sid,
            "label": str(item.get("label") or sid),
            "description": str(item.get("description") or ""),
        })
    return out if out else list(DEFAULT_DOCKFX_STYLES)


def fetch_dockfx_state() -> dict:
    """Query live DockFX plugin state & registered animation classes, falling back to Turing.conf."""
    state: dict = {
        "enabled": True,
        "style": "genie",
        "open_style": "",
        "available_styles": list(DEFAULT_DOCKFX_STYLES),
        "duration_ms": 340,
        "open_duration_ms": 380,
        "open_anim": True,
        "minimize_anim": True,
        "restore_anim": True,
        "stash_anim": True,
        "sheen": 35,
        "curve_strength": 85,
    }
    ok, out, _ = run_cmd(["hyprctl", "dockfx", "-j"], timeout=2.0)
    if ok and out:
        try:
            data = json.loads(out)
            if isinstance(data, dict) and "style" in data:
                for key in (
                    "enabled",
                    "style",
                    "open_style",
                    "duration_ms",
                    "open_duration_ms",
                    "open_anim",
                    "minimize_anim",
                    "restore_anim",
                    "stash_anim",
                    "sheen",
                    "curve_strength",
                ):
                    if key in data:
                        state[key] = data[key]
                if "available_styles" in data:
                    state["available_styles"] = _normalize_styles(data["available_styles"])
                return state
        except Exception:
            pass

    if TURING_CONF.exists():
        in_dockfx = False
        for line in TURING_CONF.read_text(encoding="utf-8", errors="ignore").splitlines():
            s = line.strip()
            if s == "# >>> TURING:DOCKFX":
                in_dockfx = True
                continue
            if s == "# <<< TURING:DOCKFX":
                break
            if not in_dockfx or "=" not in s or s.startswith("#"):
                continue
            k, _, v = s.partition("=")
            k = k.strip()
            v = v.strip()
            if k in ("enabled", "open_anim", "minimize_anim", "restore_anim", "stash_anim"):
                state[k] = v in ("1", "true", "yes", "on")
            elif k in ("duration_ms", "open_duration_ms", "sheen", "curve_strength"):
                try:
                    state[k] = int(v)
                except ValueError:
                    pass
            elif k in ("style", "open_style"):
                state[k] = v
    return state


_DOCKFX_LOCK = threading.Lock()
_DOCKFX_PENDING: dict[str, object] = {}
_DOCKFX_WORKER_ACTIVE = False


def set_dockfx_param(key: str, value: object) -> None:
    """Apply DockFX parameter live in Hyprland and persist in Turing.conf."""
    if key == "enabled" and str(value) in ("1", "true", "True") and DOCKFX_SO.exists():
        ok, plist, _ = run_cmd(["hyprctl", "plugin", "list"], timeout=2.0)
        if not ok or "hypr-dockfx" not in plist:
            run_cmd(["hyprctl", "plugin", "load", str(DOCKFX_SO)], timeout=3.0)
            if ags_is_running():
                ags_eval("globalThis.syncDockFxGeometry?.()")
    hyprctl_keyword(f"plugin:dockfx:{key}", value)
    run_cmd([str(TURING_CTL), "set-kv", "DOCKFX", key, str(value)], timeout=3.0)


def queue_dockfx_param(key: str, value: object) -> None:
    """Serialize DockFX slider/toggle writes with latest-wins semantics so drags never race."""
    global _DOCKFX_WORKER_ACTIVE
    with _DOCKFX_LOCK:
        _DOCKFX_PENDING[key] = value
        if _DOCKFX_WORKER_ACTIVE:
            return
        _DOCKFX_WORKER_ACTIVE = True

    def _drain() -> None:
        global _DOCKFX_WORKER_ACTIVE
        while True:
            with _DOCKFX_LOCK:
                if not _DOCKFX_PENDING:
                    _DOCKFX_WORKER_ACTIVE = False
                    return
                batch = list(_DOCKFX_PENDING.items())
                _DOCKFX_PENDING.clear()
            for k, v in batch:
                set_dockfx_param(k, v)

    threading.Thread(target=_drain, daemon=True).start()


class DockFxSettingsSection:
    """Reusable OOP UI section for DockFX animation classes & parameters."""

    def __init__(self, on_changed: Callable[[], None] | None = None) -> None:
        self._on_changed = on_changed
        self._updating: bool = False
        self._styles: list[dict[str, str]] = list(DEFAULT_DOCKFX_STYLES)
        self._styles_sig: tuple[tuple[str, str], ...] = ()

        self.enabled_sw: GuardedSwitchRow | None = None
        self.style_combo: Adw.ComboRow | None = None
        self.open_style_combo: Adw.ComboRow | None = None
        self.open_sw: GuardedSwitchRow | None = None
        self.minimize_sw: GuardedSwitchRow | None = None
        self.restore_sw: GuardedSwitchRow | None = None
        self.stash_sw: GuardedSwitchRow | None = None
        self.sliders: dict[str, SliderRow] = {}

    def build_group(self, state: dict | None = None) -> Adw.PreferencesGroup:
        """Build the full PreferencesGroup for Settings modules."""
        dfx = state or fetch_dockfx_state()
        self._styles = _normalize_styles(dfx.get("available_styles"))

        group = Adw.PreferencesGroup(
            title="Animaciones de ventanas y Dock (DockFX)",
            description="Apertura, minimización, restauración y caja animadas desde/hacia el dock",
        )

        self.enabled_sw = GuardedSwitchRow(
            title="Activar animaciones del Dock",
            subtitle="plugin:dockfx:enabled (Turing.conf)",
            icon_name="view-reveal-symbolic",
            active=bool(dfx.get("enabled", True)),
            on_toggle=self._on_enabled_toggled,
        )

        self.style_combo = Adw.ComboRow(
            title="Estilo de animación",
            subtitle=self._style_description(str(dfx.get("style", "genie"))),
        )
        self.open_style_combo = Adw.ComboRow(
            title="Estilo al abrir apps",
            subtitle="Opcional: animación distinta al lanzar una ventana nueva",
        )
        self._rebuild_style_models()
        self.style_combo.connect("notify::selected", self._on_style_changed)
        self.open_style_combo.connect("notify::selected", self._on_open_style_changed)

        self.open_sw = GuardedSwitchRow(
            title="Animar apertura de apps",
            subtitle="plugin:dockfx:open_anim",
            active=bool(dfx.get("open_anim", True)),
            on_toggle=lambda on: run_bg_async(lambda: set_dockfx_param("open_anim", 1 if on else 0)),
        )
        self.minimize_sw = GuardedSwitchRow(
            title="Animar minimización",
            subtitle="plugin:dockfx:minimize_anim",
            active=bool(dfx.get("minimize_anim", True)),
            on_toggle=lambda on: run_bg_async(lambda: set_dockfx_param("minimize_anim", 1 if on else 0)),
        )
        self.restore_sw = GuardedSwitchRow(
            title="Animar restauración",
            subtitle="plugin:dockfx:restore_anim",
            active=bool(dfx.get("restore_anim", True)),
            on_toggle=lambda on: run_bg_async(lambda: set_dockfx_param("restore_anim", 1 if on else 0)),
        )
        self.stash_sw = GuardedSwitchRow(
            title="Animar Caja de transferencia (Stash)",
            subtitle="plugin:dockfx:stash_anim",
            active=bool(dfx.get("stash_anim", True)),
            on_toggle=lambda on: run_bg_async(lambda: set_dockfx_param("stash_anim", 1 if on else 0)),
        )

        for w in (
            self.enabled_sw,
            self.style_combo,
            self.open_style_combo,
            self.open_sw,
            self.minimize_sw,
            self.restore_sw,
            self.stash_sw,
        ):
            group.add(w)

        self.sliders.clear()
        slider_specs = [
            ("duration_ms", "Duración minimización / restauración", "Tiempo de transición hacia y desde el dock", 120, 800, 20, " ms"),
            ("open_duration_ms", "Duración apertura de apps", "Tiempo de despliegue al abrir una ventana", 120, 800, 20, " ms"),
            ("curve_strength", "Intensidad de curva", "Curvatura del embudo / estiramiento", 0, 100, 5, "%"),
            ("sheen", "Brillo especular de animación", "Reflejo óptico durante el movimiento", 0, 100, 5, "%"),
        ]
        for key, title, sub, mn, mx, st, unit in slider_specs:
            sr = SliderRow(
                title=title,
                subtitle=sub,
                min_val=mn,
                max_val=mx,
                step=st,
                value=float(dfx.get(key, mn)),
                unit=unit,
                on_change=lambda v, k=key: queue_dockfx_param(k, int(round(v))),
                debounce_ms=45,
            )
            self.sliders[key] = sr
            group.add(sr)

        self.apply_state(dfx)
        return group

    def attach_compact_rows(self, group: Adw.PreferencesGroup, state: dict | None = None) -> None:
        """Attach compact toggle + style selector into an existing Control Center group."""
        dfx = state or fetch_dockfx_state()
        self._styles = _normalize_styles(dfx.get("available_styles"))
        self.open_style_combo = None
        self.open_sw = None
        self.minimize_sw = None
        self.restore_sw = None
        self.stash_sw = None
        self.sliders.clear()

        self.enabled_sw = GuardedSwitchRow(
            title="Animaciones DockFX",
            active=bool(dfx.get("enabled", True)),
            on_toggle=self._on_enabled_toggled,
        )
        self.style_combo = Adw.ComboRow(title="Estilo DockFX")
        self._rebuild_style_models()
        self.style_combo.connect("notify::selected", self._on_style_changed)

        group.add(self.enabled_sw)
        group.add(self.style_combo)
        self.apply_state(dfx)

    def _style_description(self, style_id: str) -> str:
        for s in self._styles:
            if s["id"] == style_id and s.get("description"):
                return s["description"]
        return "Efecto GPU al abrir, minimizar y restaurar"

    def _rebuild_style_models(self) -> None:
        sig = tuple((s["id"], s["label"]) for s in self._styles)
        if sig == self._styles_sig:
            return
        self._styles_sig = sig
        if self.style_combo is not None:
            self.style_combo.set_model(Gtk.StringList.new([s["label"] for s in self._styles]))
        if self.open_style_combo is not None:
            open_labels = ["Igual que el estilo principal", *[s["label"] for s in self._styles]]
            self.open_style_combo.set_model(Gtk.StringList.new(open_labels))

    def apply_state(self, dfx: dict | None) -> None:
        if not dfx:
            return
        self._updating = True
        try:
            if "available_styles" in dfx:
                self._styles = _normalize_styles(dfx.get("available_styles"))
                self._rebuild_style_models()

            if self.enabled_sw is not None and "enabled" in dfx:
                self.enabled_sw.set_active_silent(bool(dfx.get("enabled", True)))

            cur_style = str(dfx.get("style", "genie"))
            if self.style_combo is not None:
                idx = next((i for i, s in enumerate(self._styles) if s["id"] == cur_style), 0)
                self.style_combo.set_selected(idx)
                if self.open_style_combo is not None:
                    self.style_combo.set_subtitle(self._style_description(cur_style))

            if self.open_style_combo is not None:
                cur_open = str(dfx.get("open_style", "") or "").strip()
                if not cur_open or cur_open in ("inherit", "default"):
                    self.open_style_combo.set_selected(0)
                else:
                    o_idx = next((i + 1 for i, s in enumerate(self._styles) if s["id"] == cur_open), 0)
                    self.open_style_combo.set_selected(o_idx)

            if self.open_sw is not None and "open_anim" in dfx:
                self.open_sw.set_active_silent(bool(dfx.get("open_anim", True)))
            if self.minimize_sw is not None and "minimize_anim" in dfx:
                self.minimize_sw.set_active_silent(bool(dfx.get("minimize_anim", True)))
            if self.restore_sw is not None and "restore_anim" in dfx:
                self.restore_sw.set_active_silent(bool(dfx.get("restore_anim", True)))
            if self.stash_sw is not None and "stash_anim" in dfx:
                self.stash_sw.set_active_silent(bool(dfx.get("stash_anim", True)))

            for key, sr in self.sliders.items():
                if key in dfx:
                    sr.set_value_silent(float(dfx[key]))
        finally:
            self._updating = False

    def _on_enabled_toggled(self, on: bool) -> None:
        if self._updating:
            return
        run_bg_async(
            lambda: set_dockfx_param("enabled", 1 if on else 0),
            (lambda *_: self._on_changed()) if self._on_changed else None,
        )

    def _on_style_changed(self, combo: Adw.ComboRow, _param) -> None:
        if self._updating:
            return
        idx = combo.get_selected()
        if 0 <= idx < len(self._styles):
            style_id = self._styles[idx]["id"]
            if self.open_style_combo is not None:
                combo.set_subtitle(self._style_description(style_id))
            run_bg_async(
                lambda: set_dockfx_param("style", style_id),
                (lambda *_: self._on_changed()) if self._on_changed else None,
            )

    def _on_open_style_changed(self, combo: Adw.ComboRow, _param) -> None:
        if self._updating:
            return
        idx = combo.get_selected()
        val = "" if idx == 0 else (self._styles[idx - 1]["id"] if 0 < idx <= len(self._styles) else "")
        run_bg_async(
            lambda: set_dockfx_param("open_style", val),
            (lambda *_: self._on_changed()) if self._on_changed else None,
        )
