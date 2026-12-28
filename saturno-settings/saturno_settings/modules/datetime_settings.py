"""Date, Time, Timezone, NTP & Dual-Boot RTC settings module for Saturno Settings."""

from __future__ import annotations

import datetime
import json
import os
import re
import shutil
import socket
import subprocess
import sys
import time
import urllib.request
from pathlib import Path
from typing import Callable

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")
gi.require_version("GLib", "2.0")
from gi.repository import Adw, GLib, Gtk

from ..core.module_base import ModuleMeta, SearchEntry, SettingsModule
from ..core.runner import build_clean_env, nix_which, run_bg_async, run_cmd

CLOCK_PREFS_FILE = Path.home() / ".local" / "state" / "saturno" / "clock_prefs.json"

POPULAR_TIMEZONES: tuple[str, ...] = (
    "America/Mexico_City",
    "America/Monterrey",
    "America/Tijuana",
    "America/Cancun",
    "America/Bogota",
    "America/Lima",
    "America/Santiago",
    "America/Argentina/Buenos_Aires",
    "America/Caracas",
    "Europe/Madrid",
    "America/New_York",
    "America/Chicago",
    "America/Los_Angeles",
    "UTC",
)

_DAYS_ES = ("Lunes", "Martes", "Miércoles", "Jueves", "Viernes", "Sábado", "Domingo")
_MONTHS_ES = (
    "",
    "enero",
    "febrero",
    "marzo",
    "abril",
    "mayo",
    "junio",
    "julio",
    "agosto",
    "septiembre",
    "octubre",
    "noviembre",
    "diciembre",
)


def _format_spanish_date(dt: datetime.datetime) -> str:
    day_name = _DAYS_ES[dt.weekday()]
    month_name = _MONTHS_ES[dt.month]
    return f"{day_name}, {dt.day} de {month_name} de {dt.year}"


def _read_timedate_props() -> dict[str, str]:
    props: dict[str, str] = {}
    ok, out, _ = run_cmd(["timedatectl", "show"], timeout=3.0)
    if ok and out:
        for line in out.splitlines():
            if "=" in line:
                k, v = line.split("=", 1)
                props[k.strip()] = v.strip()
    # On NixOS, systemd-timedated can report stale static 'UTC' even after /etc/localtime changes.
    # Always trust /etc/localtime symlink as the authoritative active timezone.
    try:
        target = os.readlink("/etc/localtime")
        if "/zoneinfo/" in target:
            tz = target.split("/zoneinfo/", 1)[1].strip()
            if tz:
                props["Timezone"] = tz
    except OSError:
        pass
    # Read /etc/adjtime directly as authoritative LocalRTC state on NixOS
    try:
        adj = Path("/etc/adjtime")
        if adj.is_file():
            lines = [ln.strip().upper() for ln in adj.read_text(encoding="utf-8", errors="ignore").splitlines()]
            if len(lines) >= 3 and lines[2] in ("LOCAL", "UTC"):
                props["LocalRTC"] = "yes" if lines[2] == "LOCAL" else "no"
    except OSError:
        pass
    return props


def _list_timezones() -> list[str]:
    ok, out, _ = run_cmd(["timedatectl", "list-timezones"], timeout=4.0)
    if ok and out.strip():
        return [ln.strip() for ln in out.splitlines() if ln.strip()]
    return list(POPULAR_TIMEZONES)


def _detect_timezone_online() -> str | None:
    headers = {"User-Agent": "SaturnoSettings/1.0"}
    for url, is_json in (
        ("https://ipapi.co/timezone/", False),
        ("http://ip-api.com/json/?fields=timezone", True),
    ):
        try:
            req = urllib.request.Request(url, headers=headers)
            with urllib.request.urlopen(req, timeout=6) as resp:
                raw = resp.read().decode("utf-8", errors="ignore").strip()
            if is_json:
                tz = str(json.loads(raw).get("timezone") or "").strip()
            else:
                tz = raw.splitlines()[0].strip() if raw else ""
            if tz and "/" in tz and re.match(r"^[A-Za-z0-9_+\-]+/[A-Za-z0-9_+\-/]+$", tz):
                return tz
        except Exception:
            continue
    return None


def _read_clock_format() -> tuple[bool, bool]:
    """Return (use_24h, show_seconds) from gsettings with local JSON fallback."""
    use_24h = True
    show_sec = False
    ok, out, _ = run_cmd(["gsettings", "get", "org.gnome.desktop.interface", "clock-format"], timeout=2.0)
    if ok and out.strip():
        use_24h = "12h" not in out.strip().lower()
    ok2, out2, _ = run_cmd(["gsettings", "get", "org.gnome.desktop.interface", "clock-show-seconds"], timeout=2.0)
    if ok2 and out2.strip():
        show_sec = out2.strip().lower() == "true"
    return (use_24h, show_sec)


def _write_clock_format(use_24h: bool, show_seconds: bool) -> None:
    fmt = "24h" if use_24h else "12h"
    run_cmd(["gsettings", "set", "org.gnome.desktop.interface", "clock-format", fmt], timeout=2.0)
    run_cmd(
        ["gsettings", "set", "org.gnome.desktop.interface", "clock-show-seconds", "true" if show_seconds else "false"],
        timeout=2.0,
    )
    try:
        CLOCK_PREFS_FILE.parent.mkdir(parents=True, exist_ok=True)
        CLOCK_PREFS_FILE.write_text(
            json.dumps({"format": fmt, "show_seconds": show_seconds}, indent=2) + "\n",
            encoding="utf-8",
        )
    except OSError:
        pass
    ags_bin = nix_which("agsv1") or nix_which("ags") or shutil.which("agsv1") or shutil.which("ags")
    if ags_bin:
        run_cmd(
            [
                ags_bin,
                "run-js",
                f"globalThis.setClockFormat?.({'true' if use_24h else 'false'}, {'true' if show_seconds else 'false'})",
            ],
            timeout=2.0,
        )


def _has_nopasswd_sudo() -> bool:
    try:
        proc = subprocess.run(
            ["sudo", "-n", "true"],
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            timeout=2.0,
            env=build_clean_env(),
            start_new_session=True,
            check=False,
        )
        return proc.returncode == 0
    except (OSError, subprocess.TimeoutExpired):
        return False


def _verify_sudo_pw(password: str) -> bool:
    try:
        proc = subprocess.run(
            ["sudo", "-S", "-v", "-p", ""],
            input=f"{password}\n",
            capture_output=True,
            text=True,
            timeout=10.0,
            env=build_clean_env(),
            check=False,
        )
        return proc.returncode == 0
    except (OSError, subprocess.TimeoutExpired):
        return False


def _run_sudo_cmd(cmd: list[str], password: str | None) -> tuple[bool, str]:
    full = ["sudo", "-S", "-k", "-p", "", *cmd] if password is not None else ["sudo", "-n", *cmd]
    try:
        proc = subprocess.run(
            full,
            input=f"{password}\n" if password is not None else None,
            capture_output=True,
            text=True,
            timeout=15.0,
            env=build_clean_env(),
            start_new_session=True,
            check=False,
        )
        out = (proc.stdout or "") + (proc.stderr or "")
        return (proc.returncode == 0, out.strip())
    except (OSError, subprocess.TimeoutExpired) as exc:
        return (False, str(exc))


def _persist_nixos_timezone(tz: str, password: str | None) -> None:
    """Persist time.timeZone in /etc/nixos/hosts/<host>/configuration.nix if present."""
    host = socket.gethostname().strip() or "turing"
    cfg_candidates = [
        Path(f"/etc/nixos/hosts/{host}/configuration.nix"),
        Path("/etc/nixos/hosts/turing/configuration.nix"),
        Path("/etc/nixos/configuration.nix"),
    ]
    cfg_file = next((p for p in cfg_candidates if p.is_file()), None)
    if cfg_file is None:
        return
    try:
        text = cfg_file.read_text(encoding="utf-8")
        new_text, count = re.subn(
            r'(time\.timeZone\s*=\s*)"[^"]+"',
            rf'\1"{tz}"',
            text,
            count=1,
        )
        if count == 0 or new_text == text:
            return
        try:
            cfg_file.write_text(new_text, encoding="utf-8")
            return
        except PermissionError:
            pass
        # Owned by root -> update safely via argv without shell interpolation
        py_bin = sys.executable or nix_which("python3") or "/run/current-system/sw/bin/python3"
        _run_sudo_cmd(
            [
                py_bin,
                "-c",
                "import re, sys; from pathlib import Path; p=Path(sys.argv[1]); "
                "t=p.read_text(encoding='utf-8'); "
                "nt,n=re.subn(r'(time\\.timeZone\\s*=\\s*)\"[^\"]+\"', r'\\1\"'+sys.argv[2]+'\"', t, count=1); "
                "p.write_text(nt, encoding='utf-8') if n else None",
                str(cfg_file),
                tz,
            ],
            password,
        )
    except Exception:
        pass


def _apply_timezone_system(tz: str, password: str | None) -> tuple[bool, str]:
    """Apply timezone immediately (/etc/localtime + timedatectl) and persist in NixOS configuration.nix."""
    if not re.match(r"^[A-Za-z0-9_+\-/]+$", tz):
        return (False, "Zona horaria inválida")

    zone_src = Path("/etc/zoneinfo") / tz
    if not zone_src.exists():
        zone_src = Path("/usr/share/zoneinfo") / tz
    if not zone_src.exists():
        return (False, f"No se encontró la zona {tz} en /etc/zoneinfo")

    ln_bin = nix_which("ln") or "/run/current-system/sw/bin/ln"
    ok, out = _run_sudo_cmd([ln_bin, "-sfn", str(zone_src), "/etc/localtime"], password)
    if not ok:
        return (False, out or "No se pudo actualizar /etc/localtime")

    # Inform systemd-timedated as well (ignore non-fatal errors on immutable NixOS /etc/static)
    td_bin = nix_which("timedatectl") or "/run/current-system/sw/bin/timedatectl"
    _run_sudo_cmd([td_bin, "set-timezone", tz], password)

    _persist_nixos_timezone(tz, password)

    os.environ.pop("TZ", None)
    try:
        time.tzset()
    except Exception:
        pass
    _reload_clock_consumers(tz)
    return (True, f"Zona horaria aplicada: {tz}")


def _persist_nixos_rtc(want_local: bool, password: str | None) -> None:
    """Persist time.hardwareClockInLocalTime in /etc/nixos/hosts/<host>/configuration.nix if present."""
    host = socket.gethostname().strip() or "turing"
    cfg_candidates = [
        Path(f"/etc/nixos/hosts/{host}/configuration.nix"),
        Path("/etc/nixos/hosts/turing/configuration.nix"),
        Path("/etc/nixos/configuration.nix"),
    ]
    cfg_file = next((p for p in cfg_candidates if p.is_file()), None)
    if cfg_file is None:
        return
    val_str = "true" if want_local else "false"
    try:
        text = cfg_file.read_text(encoding="utf-8")
        new_text, count = re.subn(
            r"(time\.hardwareClockInLocalTime\s*=\s*)(?:true|false)",
            rf"\1{val_str}",
            text,
            count=1,
        )
        if count == 0:
            # Insert right after time.timeZone line if present
            new_text, count = re.subn(
                r'(time\.timeZone\s*=\s*"[^"]+";)',
                rf'\1\n  time.hardwareClockInLocalTime = {val_str};',
                text,
                count=1,
            )
        if count == 0 or new_text == text:
            return
        try:
            cfg_file.write_text(new_text, encoding="utf-8")
            return
        except PermissionError:
            pass
        py_bin = sys.executable or nix_which("python3") or "/run/current-system/sw/bin/python3"
        _run_sudo_cmd(
            [
                py_bin,
                "-c",
                "import sys; from pathlib import Path; Path(sys.argv[1]).write_text(sys.argv[2], encoding='utf-8')",
                str(cfg_file),
                new_text,
            ],
            password,
        )
    except Exception:
        pass


def _apply_local_rtc_system(want_local: bool, password: str | None) -> tuple[bool, str]:
    """Write /etc/adjtime, sync hardware clock via hwclock, and persist in NixOS configuration.nix."""
    mode = "LOCAL" if want_local else "UTC"
    adj_content = f"0.0 0 0\n0\n{mode}\n"
    py_bin = sys.executable or nix_which("python3") or "/run/current-system/sw/bin/python3"
    ok, out = _run_sudo_cmd(
        [
            py_bin,
            "-c",
            "import sys; from pathlib import Path; Path('/etc/adjtime').write_text(sys.argv[1], encoding='utf-8')",
            adj_content,
        ],
        password,
    )
    if not ok:
        return (False, out or "No se pudo escribir /etc/adjtime")

    hw_bin = nix_which("hwclock") or "/run/current-system/sw/bin/hwclock"
    _run_sudo_cmd([hw_bin, "--systohc", "--localtime" if want_local else "--utc"], password)

    td_bin = nix_which("timedatectl") or "/run/current-system/sw/bin/timedatectl"
    _run_sudo_cmd([td_bin, "set-local-rtc", "1" if want_local else "0"], password)

    _persist_nixos_rtc(want_local, password)
    return (True, f"RTC configurado en {mode}")


def _reload_clock_consumers(tz: str) -> None:
    """Push new timezone to AGS bar in-place (zero restart/flicker) and refresh turing-widgets."""
    try:
        ags_bin = nix_which("agsv1") or nix_which("ags") or shutil.which("agsv1") or shutil.which("ags")
        if ags_bin:
            run_cmd([ags_bin, "run-js", f"globalThis.setClockTimezone?.({tz!r})"], timeout=2.0)
    except Exception:
        pass
    try:
        runtime = os.environ.get("XDG_RUNTIME_DIR", f"/tmp/runtime-{os.getuid()}")
        wsock = Path(runtime) / "turing-widgets.sock"
        if wsock.exists():
            with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as s:
                s.settimeout(0.25)
                s.connect(str(wsock))
                s.sendall(b'{"cmd":"reload"}\n')
    except OSError:
        pass


class DateTimeModule(SettingsModule):
    meta = ModuleMeta(
        id="datetime",
        title="Fecha y hora",
        subtitle_default="Reloj, zona horaria y NTP",
        icon_name="preferences-system-time-symbolic",
        badge_style="primary",
        aliases=(
            "fecha",
            "hora",
            "reloj",
            "clock",
            "time",
            "date",
            "timezone",
            "zona",
            "horaria",
            "ntp",
            "calendario",
        ),
        section="sistema",
        order=15,
    )

    def __init__(self) -> None:
        super().__init__()
        self._page: Adw.PreferencesPage | None = None
        self._clock_row: Adw.ActionRow | None = None
        self._fmt_24h_row: Adw.SwitchRow | None = None
        self._show_sec_row: Adw.SwitchRow | None = None
        self._ntp_row: Adw.SwitchRow | None = None
        self._date_row: Adw.ActionRow | None = None
        self._date_btn: Gtk.Button | None = None
        self._time_row: Adw.ActionRow | None = None
        self._time_btn: Gtk.Button | None = None
        self._tz_row: Adw.ActionRow | None = None
        self._tz_detect_btn: Gtk.Button | None = None
        self._tz_expander: Adw.ExpanderRow | None = None
        self._tz_region_rows: list[Gtk.Widget] = []
        self._rtc_row: Adw.SwitchRow | None = None

        self._guard: bool = False
        self._use_24h: bool = True
        self._show_seconds: bool = False
        self._ntp_enabled: bool = True
        self._local_rtc: bool = False
        self._timezone: str = "UTC"
        self._tick_id: int | None = None
        self._all_timezones: list[str] = []
        self._sudo_cache: tuple[float, str] | None = None
        self._summary: str = self.meta.subtitle_default

    def get_live_summary(self) -> str:
        return self._summary

    def get_search_entries(self) -> list[SearchEntry]:
        return [
            SearchEntry(
                self.meta.id,
                "Zona horaria y reloj",
                "Cambiar zona horaria, formato 12h/24h y sincronización NTP",
                ("fecha", "hora", "reloj", "zona", "horaria", "timezone", "ntp", "24h", "12h"),
                "preferences-system-time-symbolic",
            ),
            SearchEntry(
                self.meta.id,
                "Reloj de hardware (Dual-Boot Windows)",
                "Usar hora local en RTC para evitar desfase con Windows",
                ("rtc", "windows", "dual", "boot", "desfase", "reloj"),
                "preferences-system-time-symbolic",
            ),
        ]

    def _get_parent_window(self) -> Gtk.Widget | None:
        return self._page.get_root() if self._page is not None else None

    def build_page(self) -> Adw.PreferencesPage:
        page = Adw.PreferencesPage(title=self.meta.title, icon_name=self.meta.icon_name)
        self._page = page

        # 1. Reloj en vivo y formato
        clock_group = Adw.PreferencesGroup(title="Reloj")

        self._clock_row = Adw.ActionRow(title="--:--", subtitle="Cargando...")
        self._clock_row.add_prefix(Gtk.Image.new_from_icon_name("preferences-system-time-symbolic"))
        sync_btn = Gtk.Button(label="Sincronizar", valign=Gtk.Align.CENTER)
        sync_btn.add_css_class("pill")
        sync_btn.connect("clicked", lambda *_: self._sync_ntp_now())
        self._clock_row.add_suffix(sync_btn)
        clock_group.add(self._clock_row)

        self._fmt_24h_row = Adw.SwitchRow(
            title="Formato de 24 horas",
            subtitle="Mostrar 14:30 en lugar de 2:30 PM",
        )
        self._fmt_24h_row.connect("notify::active", self._on_clock_format_changed)
        clock_group.add(self._fmt_24h_row)

        self._show_sec_row = Adw.SwitchRow(
            title="Mostrar segundos",
            subtitle="Incluye segundos en el reloj",
        )
        self._show_sec_row.connect("notify::active", self._on_clock_format_changed)
        clock_group.add(self._show_sec_row)
        page.add(clock_group)

        # 2. Fecha y hora (NTP / Manual)
        sync_group = Adw.PreferencesGroup(title="Fecha y hora")

        self._ntp_row = Adw.SwitchRow(
            title="Fecha y hora automáticas",
            subtitle="Sincronización por red (NTP)",
        )
        self._ntp_row.connect("notify::active", self._on_ntp_toggled)
        sync_group.add(self._ntp_row)

        self._date_row = Adw.ActionRow(title="Fecha", subtitle="—")
        self._date_row.add_prefix(Gtk.Image.new_from_icon_name("x-office-calendar-symbolic"))
        self._date_btn = Gtk.Button(label="Cambiar", valign=Gtk.Align.CENTER)
        self._date_btn.add_css_class("pill")
        self._date_btn.connect("clicked", lambda *_: self._open_date_dialog())
        self._date_row.add_suffix(self._date_btn)
        sync_group.add(self._date_row)

        self._time_row = Adw.ActionRow(title="Hora", subtitle="—")
        self._time_row.add_prefix(Gtk.Image.new_from_icon_name("alarm-symbolic"))
        self._time_btn = Gtk.Button(label="Cambiar", valign=Gtk.Align.CENTER)
        self._time_btn.add_css_class("pill")
        self._time_btn.connect("clicked", lambda *_: self._open_time_dialog())
        self._time_row.add_suffix(self._time_btn)
        sync_group.add(self._time_row)
        page.add(sync_group)

        # 3. Zona horaria (con selección rápida por palomita + buscador de 598 zonas)
        tz_group = Adw.PreferencesGroup(title="Zona horaria")

        self._tz_row = Adw.ActionRow(title="Zona horaria actual", subtitle="Cargando...")
        self._tz_row.add_prefix(Gtk.Image.new_from_icon_name("globe-symbolic"))
        tz_btns = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=6, valign=Gtk.Align.CENTER)

        self._tz_detect_btn = Gtk.Button(label="Detectar")
        self._tz_detect_btn.add_css_class("pill")
        self._tz_detect_btn.connect("clicked", lambda *_: self._detect_and_apply_tz())

        tz_pick_btn = Gtk.Button(label="Otras...")
        tz_pick_btn.add_css_class("pill")
        tz_pick_btn.connect("clicked", lambda *_: self._open_timezone_dialog())

        tz_btns.append(self._tz_detect_btn)
        tz_btns.append(tz_pick_btn)
        self._tz_row.add_suffix(tz_btns)
        tz_group.add(self._tz_row)

        self._tz_expander = Adw.ExpanderRow(
            title="Seleccionar región",
            subtitle="Marca tu zona horaria para aplicarla",
        )
        self._tz_expander.add_prefix(Gtk.Image.new_from_icon_name("mark-location-symbolic"))
        self._tz_expander.set_expanded(True)
        tz_group.add(self._tz_expander)
        page.add(tz_group)

        # 4. Reloj de hardware (Dual-Boot Windows)
        hw_group = Adw.PreferencesGroup(title="Reloj de hardware (RTC)")
        self._rtc_row = Adw.SwitchRow(
            title="RTC en hora local (Dual-Boot Windows)",
            subtitle="Evita desfase horario al alternar con Windows",
        )
        self._rtc_row.connect("notify::active", self._on_rtc_toggled)
        hw_group.add(self._rtc_row)
        page.add(hw_group)

        page.connect("destroy", lambda *_: self._stop_clock_timer())
        self._start_clock_timer()
        self.refresh()
        return page

    # ── Live 1-second clock tick ──

    def _start_clock_timer(self) -> None:
        self._stop_clock_timer()
        self._update_clock_display()
        self._tick_id = GLib.timeout_add(1000, self._on_clock_tick)

    def _stop_clock_timer(self) -> None:
        if self._tick_id is not None:
            try:
                GLib.source_remove(self._tick_id)
            except Exception:
                pass
            self._tick_id = None

    def _on_clock_tick(self) -> bool:
        if self._clock_row is None:
            self._tick_id = None
            return False
        self._update_clock_display()
        return True

    def _update_clock_display(self) -> None:
        try:
            time.tzset()
        except Exception:
            pass
        now = datetime.datetime.now().astimezone()
        if self._use_24h:
            t_str = now.strftime("%H:%M:%S" if self._show_seconds else "%H:%M")
        else:
            t_str = now.strftime("%I:%M:%S %p" if self._show_seconds else "%I:%M %p").lstrip("0")

        offset = now.strftime("%z")
        off_fmt = f"UTC{offset[:3]}:{offset[3:]}" if len(offset) == 5 else "UTC"
        date_es = _format_spanish_date(now)

        if self._clock_row is not None:
            self._clock_row.set_title(t_str)
            self._clock_row.set_subtitle(f"{date_es} · {self._timezone} ({off_fmt})")
        if self._date_row is not None:
            self._date_row.set_subtitle(date_es)
        if self._time_row is not None:
            self._time_row.set_subtitle(t_str)
        self._summary = f"{t_str} · {self._timezone}"

    def refresh(self) -> None:
        def _query() -> dict:
            props = _read_timedate_props()
            use_24h, show_sec = _read_clock_format()
            return {"props": props, "use_24h": use_24h, "show_sec": show_sec}

        def _done(res: dict | None, _err: Exception | None) -> None:
            if not res:
                return
            props = res["props"]
            self._use_24h = bool(res["use_24h"])
            self._show_seconds = bool(res["show_sec"])
            self._timezone = props.get("Timezone") or "UTC"
            self._ntp_enabled = props.get("NTP", "yes").lower() == "yes"
            ntp_synced = props.get("NTPSynchronized", "no").lower() == "yes"
            self._local_rtc = props.get("LocalRTC", "no").lower() == "yes"

            self._guard = True
            if self._fmt_24h_row is not None:
                self._fmt_24h_row.set_active(self._use_24h)
            if self._show_sec_row is not None:
                self._show_sec_row.set_active(self._show_seconds)
            if self._ntp_row is not None:
                self._ntp_row.set_active(self._ntp_enabled)
                if self._ntp_enabled:
                    self._ntp_row.set_subtitle("Sincronizado por red" if ntp_synced else "Activado (sincronizando...)")
                else:
                    self._ntp_row.set_subtitle("Ajuste manual habilitado")
            if self._rtc_row is not None:
                self._rtc_row.set_active(self._local_rtc)
            self._guard = False

            manual_ok = not self._ntp_enabled
            if self._date_btn is not None:
                self._date_btn.set_sensitive(manual_ok)
                self._date_btn.set_tooltip_text("" if manual_ok else "Desactiva la hora automática para editar")
            if self._time_btn is not None:
                self._time_btn.set_sensitive(manual_ok)
                self._time_btn.set_tooltip_text("" if manual_ok else "Desactiva la hora automática para editar")
            if self._tz_row is not None:
                self._tz_row.set_subtitle(self._timezone.replace("_", " "))
            if self._rtc_row is not None:
                self._rtc_row.set_subtitle(
                    "Activo (LOCAL) · Compatible con dual-boot Windows"
                    if self._local_rtc
                    else "UTC (estándar Linux) · Actívalo si usas dual-boot Windows"
                )

            self._rebuild_region_checkrows()
            self._update_clock_display()

        run_bg_async(_query, _done)

    # ── Sudo authorization helper (reuses verified password for 5 min in RAM) ──

    def _with_sudo(self, title: str, action: Callable[[str | None], None], on_cancel: Callable[[], None] | None = None) -> None:
        now_s = GLib.get_monotonic_time() / 1_000_000.0
        if self._sudo_cache is not None and (now_s - self._sudo_cache[0]) < 300.0:
            action(self._sudo_cache[1])
            return

        def _after_probe(ok: bool | None, _e: Exception | None) -> None:
            if ok:
                action(None)
            else:
                self._prompt_password(title, action, on_cancel=on_cancel)

        run_bg_async(_has_nopasswd_sudo, _after_probe)

    def _prompt_password(
        self,
        title: str,
        on_ok: Callable[[str], None],
        error_msg: str | None = None,
        on_cancel: Callable[[], None] | None = None,
    ) -> None:
        parent = self._get_parent_window()
        body = f"{error_msg}\n\n{title}" if error_msg else f"Introduce tu contraseña para: {title}"
        dialog = Adw.AlertDialog(heading="Autorización requerida", body=body)
        dialog.add_response("cancel", "Cancelar")
        dialog.add_response("auth", "Reintentar" if error_msg else "Autorizar")
        dialog.set_default_response("auth")
        dialog.set_close_response("cancel")
        dialog.set_response_appearance("auth", Adw.ResponseAppearance.SUGGESTED)

        entry = Gtk.PasswordEntry()
        entry.set_show_peek_icon(True)
        entry.set_property("placeholder-text", "Contraseña de administrador")
        dialog.set_extra_child(entry)

        fired = {"done": False}

        def _submit(pw: str) -> None:
            if not pw:
                GLib.timeout_add(
                    120,
                    lambda: (self._prompt_password(title, on_ok, "Introduce tu contraseña.", on_cancel), False)[1],
                )
                return

            def _checked(ok: bool | None, _e: Exception | None) -> None:
                if ok:
                    self._sudo_cache = (GLib.get_monotonic_time() / 1_000_000.0, pw)
                    on_ok(pw)
                else:
                    self._sudo_cache = None
                    self._prompt_password(title, on_ok, "Contraseña incorrecta.", on_cancel)

            run_bg_async(lambda: _verify_sudo_pw(pw), _checked)

        def _on_enter(*_args) -> None:
            if fired["done"]:
                return
            fired["done"] = True
            pw = entry.get_text()
            dialog.force_close()
            GLib.timeout_add(120, lambda p=pw: (_submit(p), False)[1])

        def _on_resp(_dlg, response: str) -> None:
            if fired["done"]:
                return
            fired["done"] = True
            if response == "auth":
                pw = entry.get_text()
                GLib.timeout_add(120, lambda p=pw: (_submit(p), False)[1])
            elif on_cancel is not None:
                GLib.idle_add(lambda: (on_cancel(), False)[1])

        entry.connect("activate", _on_enter)
        dialog.connect("response", _on_resp)
        dialog.present(parent)
        entry.grab_focus()

    # ── Event handlers ──

    def _on_clock_format_changed(self, *_args) -> None:
        if self._guard:
            return
        self._use_24h = bool(self._fmt_24h_row.get_active()) if self._fmt_24h_row else True
        self._show_seconds = bool(self._show_sec_row.get_active()) if self._show_sec_row else False
        self._update_clock_display()
        run_bg_async(lambda: _write_clock_format(self._use_24h, self._show_seconds), lambda *_: None)

    def _on_ntp_toggled(self, switch_row: Adw.SwitchRow, _pspec: object) -> None:
        if self._guard:
            return
        want_ntp = bool(switch_row.get_active())

        def _revert() -> None:
            self._guard = True
            switch_row.set_active(not want_ntp)
            self._guard = False

        def _apply(pw: str | None) -> None:
            td = nix_which("timedatectl") or "/run/current-system/sw/bin/timedatectl"
            run_bg_async(
                lambda: _run_sudo_cmd([td, "set-ntp", "true" if want_ntp else "false"], pw),
                lambda res, _e: self.refresh() if (res and res[0]) else _revert(),
            )

        self._with_sudo("Cambiar sincronización NTP", _apply, on_cancel=_revert)

    def _sync_ntp_now(self) -> None:
        def _apply(pw: str | None) -> None:
            td = nix_which("timedatectl") or "/run/current-system/sw/bin/timedatectl"
            run_bg_async(
                lambda: _run_sudo_cmd(
                    ["bash", "-c", f"{td} set-ntp true && systemctl restart systemd-timesyncd 2>/dev/null || true"],
                    pw,
                ),
                lambda *_: self.refresh(),
            )

        self._with_sudo("Sincronizar reloj con servidor NTP", _apply)

    def _rebuild_region_checkrows(self) -> None:
        if self._tz_expander is None:
            return
        for row in self._tz_region_rows:
            self._tz_expander.remove(row)
        self._tz_region_rows.clear()

        regions: list[str] = []
        if self._timezone and self._timezone not in POPULAR_TIMEZONES:
            regions.append(self._timezone)
        regions.extend(POPULAR_TIMEZONES)

        group_btn: Gtk.CheckButton | None = None
        self._guard = True
        for tz in regions:
            row = Adw.ActionRow(title=tz.replace("_", " "))
            row.set_activatable(True)
            chk = Gtk.CheckButton()
            if group_btn is None:
                group_btn = chk
            else:
                chk.set_group(group_btn)
            chk.set_active(tz == self._timezone)
            chk.connect("toggled", self._on_region_check_toggled, tz)
            row.add_prefix(chk)
            row.set_activatable_widget(chk)
            self._tz_expander.add_row(row)
            self._tz_region_rows.append(row)
        self._guard = False

    def _on_region_check_toggled(self, chk: Gtk.CheckButton, tz: str) -> None:
        if self._guard or not chk.get_active() or tz == self._timezone:
            return
        self._apply_timezone(tz)

    def _on_rtc_toggled(self, switch_row: Adw.SwitchRow, _pspec: object) -> None:
        if self._guard:
            return
        want_local = bool(switch_row.get_active())

        def _revert(err_msg: str | None = None) -> None:
            self._guard = True
            switch_row.set_active(not want_local)
            self._guard = False
            if err_msg:
                switch_row.set_subtitle(f"Error: {err_msg[:80]}")

        def _apply(pw: str | None) -> None:
            def _done(res: tuple[bool, str] | None, err: Exception | None) -> None:
                if res and res[0]:
                    self.refresh()
                else:
                    _revert(res[1] if res else str(err or "No se pudo cambiar RTC"))

            run_bg_async(lambda: _apply_local_rtc_system(want_local, pw), _done)

        self._with_sudo("Cambiar modo del reloj de hardware (RTC)", _apply, on_cancel=lambda: _revert())

    def _open_date_dialog(self) -> None:
        parent = self._get_parent_window()
        dialog = Adw.AlertDialog(heading="Cambiar fecha", body="Selecciona la fecha del sistema")
        dialog.add_response("cancel", "Cancelar")
        dialog.add_response("apply", "Aplicar")
        dialog.set_default_response("apply")
        dialog.set_response_appearance("apply", Adw.ResponseAppearance.SUGGESTED)

        cal = Gtk.Calendar()
        dialog.set_extra_child(cal)

        def _on_resp(_d, resp: str) -> None:
            if resp != "apply":
                return
            sel = cal.get_date()
            now = datetime.datetime.now()
            target = f"{sel.get_year():04d}-{sel.get_month():02d}-{sel.get_day_of_month():02d} {now.hour:02d}:{now.minute:02d}:{now.second:02d}"

            def _do() -> None:
                def _apply(pw: str | None) -> None:
                    td = nix_which("timedatectl") or "/run/current-system/sw/bin/timedatectl"
                    run_bg_async(
                        lambda: _run_sudo_cmd([td, "set-time", target], pw),
                        lambda *_: self.refresh(),
                    )

                self._with_sudo("Establecer fecha manual", _apply)

            GLib.timeout_add(120, lambda: (_do(), False)[1])

        dialog.connect("response", _on_resp)
        dialog.present(parent)

    def _open_time_dialog(self) -> None:
        parent = self._get_parent_window()
        now = datetime.datetime.now()
        dialog = Adw.AlertDialog(heading="Cambiar hora", body="Ajusta hora, minutos y segundos (formato 24h)")
        dialog.add_response("cancel", "Cancelar")
        dialog.add_response("apply", "Aplicar")
        dialog.set_default_response("apply")
        dialog.set_response_appearance("apply", Adw.ResponseAppearance.SUGGESTED)

        row_box = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8, halign=Gtk.Align.CENTER)
        row_box.set_margin_top(6)
        row_box.set_margin_bottom(6)

        h_spin = Gtk.SpinButton.new_with_range(0, 23, 1)
        h_spin.set_value(now.hour)
        h_spin.set_wrap(True)
        h_spin.set_orientation(Gtk.Orientation.VERTICAL)

        m_spin = Gtk.SpinButton.new_with_range(0, 59, 1)
        m_spin.set_value(now.minute)
        m_spin.set_wrap(True)
        m_spin.set_orientation(Gtk.Orientation.VERTICAL)

        s_spin = Gtk.SpinButton.new_with_range(0, 59, 1)
        s_spin.set_value(now.second)
        s_spin.set_wrap(True)
        s_spin.set_orientation(Gtk.Orientation.VERTICAL)

        row_box.append(h_spin)
        row_box.append(Gtk.Label(label=":"))
        row_box.append(m_spin)
        row_box.append(Gtk.Label(label=":"))
        row_box.append(s_spin)
        dialog.set_extra_child(row_box)

        def _on_resp(_d, resp: str) -> None:
            if resp != "apply":
                return
            hh, mm, ss = int(h_spin.get_value()), int(m_spin.get_value()), int(s_spin.get_value())
            today = datetime.date.today()
            target = f"{today.year:04d}-{today.month:02d}-{today.day:02d} {hh:02d}:{mm:02d}:{ss:02d}"

            def _do() -> None:
                def _apply(pw: str | None) -> None:
                    td = nix_which("timedatectl") or "/run/current-system/sw/bin/timedatectl"
                    run_bg_async(
                        lambda: _run_sudo_cmd([td, "set-time", target], pw),
                        lambda *_: self.refresh(),
                    )

                self._with_sudo("Establecer hora manual", _apply)

            GLib.timeout_add(120, lambda: (_do(), False)[1])

        dialog.connect("response", _on_resp)
        dialog.present(parent)

    def _detect_and_apply_tz(self) -> None:
        if self._tz_detect_btn is not None:
            self._tz_detect_btn.set_sensitive(False)
            self._tz_detect_btn.set_label("Detectando...")

        def _done(tz: str | None, _e: Exception | None) -> None:
            if self._tz_detect_btn is not None:
                self._tz_detect_btn.set_sensitive(True)
                self._tz_detect_btn.set_label("Detectar")
            if not tz:
                if self._tz_row is not None:
                    self._tz_row.set_subtitle(f"{self._timezone} · No se pudo detectar por red")
                return
            self._apply_timezone(tz)

        run_bg_async(_detect_timezone_online, _done)

    def _apply_timezone(self, tz: str) -> None:
        def _apply(pw: str | None) -> None:
            if self._tz_row is not None:
                self._tz_row.set_subtitle(f"Aplicando {tz}...")

            def _done(res: tuple[bool, str] | None, err: Exception | None) -> None:
                if res and res[0]:
                    self._timezone = tz
                    self.refresh()
                else:
                    msg = (res[1] if res else str(err or "Error al aplicar"))[:90]
                    if self._tz_row is not None:
                        self._tz_row.set_subtitle(f"Error: {msg}")

            run_bg_async(lambda: _apply_timezone_system(tz, pw), _done)

        self._with_sudo(f"Cambiar zona horaria a {tz}", _apply)

    def _open_timezone_dialog(self) -> None:
        parent = self._get_parent_window()
        dialog = Adw.AlertDialog(heading="Zona horaria", body="Busca por ciudad o región (ej. Mexico, Madrid, Bogota)")
        dialog.add_response("cancel", "Cancelar")
        dialog.set_close_response("cancel")

        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
        box.set_size_request(360, 320)

        search = Gtk.SearchEntry(placeholder_text="Buscar zona horaria...")
        box.append(search)

        scrolled = Gtk.ScrolledWindow()
        scrolled.set_vexpand(True)
        scrolled.set_min_content_height(260)
        listbox = Gtk.ListBox()
        listbox.add_css_class("boxed-list")
        listbox.set_selection_mode(Gtk.SelectionMode.NONE)
        scrolled.set_child(listbox)
        box.append(scrolled)
        dialog.set_extra_child(box)

        def _populate(query: str) -> None:
            while (child := listbox.get_first_child()) is not None:
                listbox.remove(child)
            q = query.strip().lower()
            source = self._all_timezones or list(POPULAR_TIMEZONES)
            matches = [z for z in source if q in z.lower()][:40] if q else list(POPULAR_TIMEZONES)
            for tz in matches:
                row = Adw.ActionRow(title=tz.replace("_", " "))
                row.set_activatable(True)
                if tz == self._timezone:
                    row.add_suffix(Gtk.Image.new_from_icon_name("emblem-ok-symbolic"))
                row.connect("activated", lambda *_a, z=tz: _pick(z))
                listbox.append(row)

        def _pick(tz: str) -> None:
            dialog.force_close()
            GLib.timeout_add(120, lambda z=tz: (self._apply_timezone(z), False)[1])

        search.connect("search-changed", lambda s: _populate(s.get_text()))
        _populate("")

        if not self._all_timezones:
            def _loaded(tzs: list[str] | None, _e: Exception | None) -> None:
                if tzs:
                    self._all_timezones = tzs
                    if search.get_text().strip():
                        _populate(search.get_text())

            run_bg_async(_list_timezones, _loaded)

        dialog.present(parent)
        search.grab_focus()
