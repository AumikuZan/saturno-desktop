"""Battery and Power Profiles module (upower + powerprofilesctl)."""

from __future__ import annotations

import re

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")
from gi.repository import Adw, Gtk

from ..core.hardware import has_battery, has_power_profiles
from ..core.module_base import ModuleMeta, SearchEntry, SettingsModule
from ..core.runner import run_bg_async, run_cmd, run_cmd_async
from ..core.widgets import ComingSoonRow

PROFILES = [
    ("performance", "Máximo rendimiento (Performance)", "Prioriza velocidad y frecuencia de CPU"),
    ("balanced", "Equilibrado (Balanced)", "Balance inteligente entre potencia y autonomía"),
    ("power-saver", "Ahorro de energía (Power Saver)", "Extiende la duración de batería"),
]


class PowerModule(SettingsModule):
    meta = ModuleMeta(
        id="power",
        title="Batería y energía" if has_battery() else "Energía",
        subtitle_default="Nivel de batería y perfiles de rendimiento" if has_battery() else "Perfiles de rendimiento",
        icon_name="battery-good-symbolic" if has_battery() else "power-profile-balanced-symbolic",
        badge_style="teal",
        aliases=("battery", "energy", "bateria", "energia", "rendimiento", "performance"),
        section="hardware",
        order=30,
    )

    def is_available(self) -> bool:
        return has_battery() or has_power_profiles()

    def __init__(self) -> None:
        super().__init__()
        self._updating: bool = False
        self._bat_row: Adw.ActionRow | None = None
        self._profile_combo: Adw.ComboRow | None = None
        self._extra_group: Adw.PreferencesGroup | None = None
        self._extra_rows: list[Gtk.Widget] = []
        self._summary: str = self.meta.subtitle_default

    def get_live_summary(self) -> str:
        return self._summary

    def get_search_entries(self) -> list[SearchEntry]:
        entries: list[SearchEntry] = []
        if has_battery():
            entries.append(
                SearchEntry(self.meta.id, "Porcentaje y estado de batería", "Nivel actual, tiempo restante y periféricos", ("bateria", "carga", "upower"), "battery-good-symbolic")
            )
        if has_power_profiles():
            entries.append(
                SearchEntry(self.meta.id, "Perfil de energía", "Performance, Balanced o Power Saver", ("perfil", "rendimiento", "ahorro", "powerprofilesctl"), "power-profile-balanced-symbolic")
            )
        if has_battery():
            entries.append(
                SearchEntry(self.meta.id, "Límite de carga saludable (80%)", "Proteger vida útil de batería (Próximamente)", ("limite", "carga", "80%"), "battery-level-80-symbolic", True)
            )
        entries.append(
            SearchEntry(self.meta.id, "Control RAPL / TurboBattery", "Ajuste térmico y TDP del procesador (Próximamente)", ("rapl", "tdp", "turbobattery"), "computer-symbolic", True)
        )
        return entries

    def build_page(self) -> Adw.PreferencesPage:
        page = Adw.PreferencesPage(title=self.meta.title, icon_name=self.meta.icon_name)

        bat_group = Adw.PreferencesGroup(title="Batería principal" if has_battery() else "Perfiles de energía")
        if has_battery():
            self._bat_row = Adw.ActionRow(title="Consultando batería...", subtitle="upower")
            self._bat_row.add_prefix(Gtk.Image.new_from_icon_name("battery-good-symbolic"))
            bat_group.add(self._bat_row)
        else:
            self._bat_row = None

        if has_power_profiles():
            self._profile_combo = Adw.ComboRow(
                title="Modo de energía",
                subtitle="powerprofilesctl",
                model=Gtk.StringList.new([lbl for _, lbl, _ in PROFILES]),
            )
            self._profile_combo.add_prefix(Gtk.Image.new_from_icon_name("power-profile-balanced-symbolic"))
            self._profile_combo.connect("notify::selected", self._on_profile_changed)
            bat_group.add(self._profile_combo)
        else:
            self._profile_combo = None
        page.add(bat_group)

        self._extra_group = Adw.PreferencesGroup(title="Accesorios con batería")
        self._extra_group.set_visible(False)
        page.add(self._extra_group)

        future_group = Adw.PreferencesGroup(title="Optimización de energía")
        if has_battery():
            future_group.add(ComingSoonRow("Límite de carga saludable (80%)", "Detener carga máxima para cuidar celdas", "battery-level-80-symbolic"))
        future_group.add(ComingSoonRow("Gráfica de uso por aplicación", "Consumo energético por proceso y pantalla", "computer-symbolic"))
        future_group.add(ComingSoonRow("Control RAPL / TurboBattery", "Gestión avanzada de vatios CPU/GPU", "preferences-system-symbolic"))
        page.add(future_group)

        self.refresh()
        return page

    def _query_state(self) -> dict:
        ok_list, list_out, _ = run_cmd(["upower", "-e"], timeout=3.0)
        devices = list_out.splitlines() if ok_list else []

        main_info = {"pct": "?", "state": "Desconocido", "time": ""}
        extras: list[dict] = []

        for dev in devices:
            if "line_power" in dev:
                continue
            ok_i, info_out, _ = run_cmd(["upower", "-i", dev], timeout=2.5)
            if not ok_i:
                continue
            pct_m = re.search(r"percentage:\s*([^\n]+)", info_out)
            st_m = re.search(r"state:\s*([^\n]+)", info_out)
            model_m = re.search(r"model:\s*([^\n]+)", info_out)
            time_m = re.search(r"time to (?:empty|full):\s*([^\n]+)", info_out)

            pct = pct_m.group(1).strip() if pct_m else "?"
            st = st_m.group(1).strip() if st_m else "Desconocido"
            t_str = time_m.group(1).strip() if time_m else ""

            if dev.endswith("DisplayDevice") or dev.endswith("battery_BAT0"):
                if dev.endswith("DisplayDevice") or main_info["pct"] == "?":
                    main_info = {"pct": pct, "state": st, "time": t_str}
            else:
                name = model_m.group(1).strip() if model_m else dev.rsplit("/", 1)[-1]
                extras.append({"name": name, "pct": pct, "state": st})

        ok_p, prof_out, _ = run_cmd(["powerprofilesctl", "get"], timeout=2.5)
        active_prof = prof_out.strip() if ok_p else "balanced"

        return {"main": main_info, "extras": extras, "profile": active_prof}

    def refresh(self) -> None:
        run_bg_async(self._query_state, self._apply_state)

    def _apply_state(self, data: dict | None, err: Exception | None) -> None:
        if err or not data:
            return
        self._updating = True
        try:
            m = data["main"]
            st_es = {
                "charging": "Cargando",
                "discharging": "En batería",
                "fully-charged": "Cargada al 100%",
                "pending-charge": "En espera de carga",
            }.get(m["state"].lower(), m["state"])
            time_txt = f" · {m['time']}" if m["time"] else ""
            if has_battery():
                self._summary = f"{m['pct']} · {st_es}"
            else:
                self._summary = f"Perfil: {data['profile']}"

            if self._bat_row:
                self._bat_row.set_title(f"{m['pct']} — {st_es}")
                self._bat_row.set_subtitle(f"Perfil: {data['profile']}{time_txt}")

            if self._profile_combo:
                idx = next((i for i, (pid, _, _) in enumerate(PROFILES) if pid == data["profile"]), 1)
                self._profile_combo.set_selected(idx)

            if self._extra_group:
                for r in self._extra_rows:
                    self._extra_group.remove(r)
                self._extra_rows.clear()
                self._extra_group.set_visible(bool(data["extras"]))
                for ex in data["extras"]:
                    row = Adw.ActionRow(title=ex["name"], subtitle=f"{ex['pct']} · {ex['state']}")
                    row.add_prefix(Gtk.Image.new_from_icon_name("input-mouse-symbolic"))
                    self._extra_group.add(row)
                    self._extra_rows.append(row)
        finally:
            self._updating = False

    def _on_profile_changed(self, combo: Adw.ComboRow, _param) -> None:
        if self._updating:
            return
        idx = combo.get_selected()
        if 0 <= idx < len(PROFILES):
            prof = PROFILES[idx][0]
            run_cmd_async(["powerprofilesctl", "set", prof], lambda *_: self.refresh())
