"""Android completeness modules: Notifications, Apps, Security & About System."""

from __future__ import annotations

import json
import math
import os
import platform
import re
import shutil
import time
from pathlib import Path

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")
from gi.repository import Adw, GLib, Gtk

from ..core.hardware import has_camera, has_face_unlock, has_fingerprint
from ..core.module_base import ModuleMeta, SearchEntry, SettingsModule
from ..core.runner import (
    AGS_CONFIG_DIR,
    DEFAULT_PATH_PREFIXES,
    launch_detached,
    run_bg_async,
    run_cmd,
    run_cmd_async,
)
from ..core.widgets import ComingSoonRow


def _strip_jsonc(text: str) -> str:
    out_lines = []
    for line in text.splitlines():
        s = line.lstrip()
        if s.startswith("//"):
            continue
        out_lines.append(line)
    return "\n".join(out_lines)


class NotificationsModule(SettingsModule):
    meta = ModuleMeta(
        id="notifications",
        title="Notificaciones",
        subtitle_default="Alertas, historial y No molestar",
        icon_name="preferences-system-notifications-symbolic",
        badge_style="rose",
        aliases=("notif", "notificaciones", "dnd"),
        section="privacidad",
        order=20,
    )

    def get_search_entries(self) -> list[SearchEntry]:
        return [
            SearchEntry(self.meta.id, "Notificaciones y No molestar", "Control de avisos del shell AGS (Próximamente)", ("notificaciones", "no molestar", "dnd", "burbujas"), "preferences-system-notifications-symbolic", True),
        ]

    def build_page(self) -> Adw.PreferencesPage:
        page = Adw.PreferencesPage(title=self.meta.title, icon_name=self.meta.icon_name)
        grp = Adw.PreferencesGroup(
            title="Gestión de notificaciones",
            description="El centro rápido de AGS ya abre Wi-Fi y Bluetooth directo en Saturno Settings",
        )
        grp.add(ComingSoonRow("Modo No molestar programado", "Silenciar popups automáticamente por horario", "notifications-disabled-symbolic"))
        grp.add(ComingSoonRow("Historial persistente", "Consultar avisos recientes y filtrarlos por app", "document-open-recent-symbolic"))
        grp.add(ComingSoonRow("Reglas por aplicación", "Prioridad y sonido independiente por programa", "application-x-executable-symbolic"))
        grp.add(ComingSoonRow("Burbujas flotantes", "Respuestas rápidas estilo Android", "user-available-symbolic"))
        page.add(grp)
        return page


class AppsModule(SettingsModule):
    meta = ModuleMeta(
        id="apps",
        title="Aplicaciones",
        subtitle_default="Apps predeterminadas e inicio",
        icon_name="view-app-grid-symbolic",
        badge_style="blue",
        aliases=("applications", "aplicaciones", "default-apps"),
        section="privacidad",
        order=10,
    )

    def __init__(self) -> None:
        super().__init__()
        self._apps_group: Adw.PreferencesGroup | None = None
        self._rows: list[Gtk.Widget] = []

    def get_search_entries(self) -> list[SearchEntry]:
        return [
            SearchEntry(self.meta.id, "Aplicaciones predeterminadas", "Comandos configurados para red, bluetooth, terminal y ajustes", ("apps", "predeterminadas", "terminal", "red"), "view-app-grid-symbolic"),
            SearchEntry(self.meta.id, "Inicio automático y permisos", "Servicios al arranque y portales XDG (Próximamente)", ("inicio", "autostart", "flatpak", "permisos"), "system-run-symbolic", True),
        ]

    def build_page(self) -> Adw.PreferencesPage:
        page = Adw.PreferencesPage(title=self.meta.title, icon_name=self.meta.icon_name)
        self._apps_group = Adw.PreferencesGroup(
            title="Accesos directos configurados (AGS user_options.jsonc)",
            description="Rutas directas invocadas desde notificaciones y botones rápidos",
        )
        page.add(self._apps_group)

        future = Adw.PreferencesGroup(title="Gestión de aplicaciones")
        future.add(ComingSoonRow("Editor de apps predeterminadas", "Navegador, archivos, visor de imágenes y terminal", "preferences-desktop-apps-symbolic"))
        future.add(ComingSoonRow("Aplicaciones de inicio (execs.lua)", "Activar o pausar daemons al iniciar Hyprland", "system-run-symbolic"))
        future.add(ComingSoonRow("Permisos XDG Portal / Flatpak", "Control de cámara, micrófono y carpeta personal", "security-medium-symbolic"))
        page.add(future)

        self.refresh()
        return page

    def refresh(self) -> None:
        if self._apps_group is None:
            return
        for r in self._rows:
            self._apps_group.remove(r)
        self._rows.clear()

        merged: dict[str, str] = {}
        for path in (
            AGS_CONFIG_DIR / "modules" / ".configuration" / "default_options.jsonc",
            AGS_CONFIG_DIR / "user_options.jsonc",
        ):
            if path.exists():
                try:
                    data = json.loads(_strip_jsonc(path.read_text(encoding="utf-8", errors="ignore")))
                    if isinstance(data.get("apps"), dict):
                        merged.update({k: str(v) for k, v in data["apps"].items()})
                except Exception:
                    pass

        if not merged:
            row = Adw.ActionRow(title="No se encontró configuración de apps")
            self._apps_group.add(row)
            self._rows.append(row)
            return

        for key, cmd in sorted(merged.items()):
            row = Adw.ActionRow(title=key, subtitle=cmd)
            row.add_prefix(Gtk.Image.new_from_icon_name("application-x-executable-symbolic"))
            self._apps_group.add(row)
            self._rows.append(row)


class SecurityModule(SettingsModule):
    meta = ModuleMeta(
        id="security",
        title="Seguridad y privacidad",
        subtitle_default="Bloqueo de pantalla y permisos",
        icon_name="security-high-symbolic",
        badge_style="rose",
        aliases=("privacy", "seguridad", "privacidad", "lock"),
        section="privacidad",
        order=30,
    )

    def get_search_entries(self) -> list[SearchEntry]:
        entries = [
            SearchEntry(self.meta.id, "Bloquear pantalla (hyprlock)", "Activar pantalla de bloqueo al instante", ("bloquear", "hyprlock", "seguridad"), "system-lock-screen-symbolic"),
        ]
        if has_fingerprint():
            entries.append(
                SearchEntry(self.meta.id, "Huella digital (fprintd)", "Registro de huellas para hyprlock y sudo", ("huella", "biometria", "fprintd"), "security-high-symbolic", True)
            )
        if has_face_unlock():
            entries.append(
                SearchEntry(self.meta.id, "Desbloqueo facial", "Autenticación con cámara IR / Howdy", ("facial", "rostro", "biometria", "howdy"), "camera-web-symbolic", True)
            )
        return entries

    def build_page(self) -> Adw.PreferencesPage:
        page = Adw.PreferencesPage(title=self.meta.title, icon_name=self.meta.icon_name)

        grp = Adw.PreferencesGroup(title="Bloqueo del dispositivo")
        lock_row = Adw.ActionRow(
            title="Pantalla de bloqueo (hyprlock)",
            subtitle="Bloquea la sesión actual inmediatamente",
        )
        lock_row.add_prefix(Gtk.Image.new_from_icon_name("system-lock-screen-symbolic"))
        btn = Gtk.Button(label="Bloquear ahora", valign=Gtk.Align.CENTER)
        btn.add_css_class("pill")
        btn.connect("clicked", lambda *_: run_cmd_async(["hyprlock"]))
        lock_row.add_suffix(btn)
        grp.add(lock_row)
        page.add(grp)

        future = Adw.PreferencesGroup(title="Privacidad y protección")
        if has_fingerprint():
            future.add(ComingSoonRow("Huella digital y desbloqueo (fprintd)", "Registro de huellas para hyprlock y sudo", "security-high-symbolic"))
        if has_face_unlock():
            future.add(ComingSoonRow("Desbloqueo facial (Howdy)", "Reconocimiento facial para hyprlock y sudo", "camera-web-symbolic"))
        if has_camera():
            future.add(ComingSoonRow("Indicadores de cámara y micrófono", "Bloqueo por software e historial de acceso", "camera-web-symbolic"))
        else:
            future.add(ComingSoonRow("Indicador de micrófono", "Bloqueo por software e historial de acceso", "audio-input-microphone-symbolic"))
        future.add(ComingSoonRow("Cortafuegos del sistema (UFW / nftables)", "Perfiles de red pública y doméstica", "security-medium-symbolic"))
        page.add(future)
        return page


OS_BRAND_NAME = "TURING LINUX"
OS_BRAND_VERSION = "1.0.0 SIAN (BETA)"
OS_LOGO_PATH = Path(__file__).resolve().parent.parent / "assets" / "turing-linux.svg"


def _has_flatpak_app(app_id: str) -> bool:
    """Return True if a Flatpak app directory exists in user or system installations."""
    return any(
        root.exists()
        for root in (
            Path.home() / ".local" / "share" / "flatpak" / "app" / app_id,
            Path("/var/lib/flatpak/app") / app_id,
        )
    )


def resolve_task_manager_command() -> tuple[str, list[str]] | None:
    """Resolve the preferred external task manager / hardware monitor command."""
    search_parts = [*DEFAULT_PATH_PREFIXES, os.environ.get("PATH", "")]
    search_path = ":".join(p for p in search_parts if p)
    flatpak_bin = shutil.which("flatpak", path=search_path)

    candidates: list[tuple[str, str, str | None]] = [
        ("Mission Center", "missioncenter", "io.missioncenter.MissionCenter"),
        ("Resources", "resources", "net.nokyan.Resources"),
        ("Monitor del sistema", "gnome-system-monitor", None),
    ]
    for display_name, binary_name, flatpak_id in candidates:
        bin_path = shutil.which(binary_name, path=search_path)
        if bin_path:
            return (display_name, [bin_path])
        if flatpak_id and flatpak_bin and _has_flatpak_app(flatpak_id):
            return (display_name, [flatpak_bin, "run", flatpak_id])
    return None


def _bezier_sample(t: float, p1: float, p2: float) -> float:
    c = 3.0 * p1
    b = 3.0 * (p2 - p1) - c
    a = 1.0 - c - b
    return ((a * t + b) * t + c) * t


def _bezier_deriv(t: float, p1: float, p2: float) -> float:
    c = 3.0 * p1
    b = 3.0 * (p2 - p1) - c
    a = 1.0 - c - b
    return (3.0 * a * t + 2.0 * b) * t + c


def _cubic_bezier(x: float, x1: float, y1: float, x2: float, y2: float) -> float:
    if x <= 0.0:
        return 0.0
    if x >= 1.0:
        return 1.0
    t = x
    for _ in range(6):
        err = _bezier_sample(t, x1, x2) - x
        d = _bezier_deriv(t, x1, x2)
        if abs(err) < 1e-4 or abs(d) < 1e-5:
            break
        t = max(0.0, min(1.0, t - err / d))
    return _bezier_sample(t, y1, y2)


def _rounded_rect_path(cr, x: float, y: float, w: float, h: float, r: float) -> None:
    r = min(r, w * 0.5, h * 0.5)
    cr.new_sub_path()
    cr.arc(x + w - r, y + r, r, -math.pi * 0.5, 0.0)
    cr.arc(x + w - r, y + h - r, r, 0.0, math.pi * 0.5)
    cr.arc(x + r, y + h - r, r, math.pi * 0.5, math.pi)
    cr.arc(x + r, y + r, r, math.pi, math.pi * 1.5)
    cr.close_path()


class _TuringAnimatedBadge(Gtk.DrawingArea):
    """Animated 72x72 Turing glass badge (staggered interlocking corners + diagonal sheen sweep)."""

    _TOTAL_DURATION = 1.80  # 0.34s delay + 1.40s sheen + settle margin

    def __init__(self) -> None:
        super().__init__()
        self.set_content_width(72)
        self.set_content_height(72)
        self.set_halign(Gtk.Align.CENTER)
        self.set_valign(Gtk.Align.CENTER)
        self.set_tooltip_text("Turing Linux (clic para repetir animación)")
        self._start_ts: float = time.monotonic()
        self._elapsed: float = self._TOTAL_DURATION
        self._timer_id: int | None = None
        self.set_draw_func(self._on_draw)

        click = Gtk.GestureClick()
        click.connect("released", lambda *_: self.replay())
        self.add_controller(click)
        self.connect("destroy", lambda *_: self._stop())

    def _stop(self) -> None:
        if self._timer_id is not None:
            try:
                GLib.source_remove(self._timer_id)
            except Exception:
                pass
            self._timer_id = None

    def replay(self) -> None:
        self._stop()
        self._start_ts = time.monotonic()
        self._elapsed = 0.0
        self.queue_draw()
        self._timer_id = GLib.timeout_add(16, self._tick)

    def _tick(self) -> bool:
        self._elapsed = time.monotonic() - self._start_ts
        self.queue_draw()
        if self._elapsed >= self._TOTAL_DURATION:
            self._elapsed = self._TOTAL_DURATION
            self._timer_id = None
            return False
        return True

    @staticmethod
    def _eval_piece(t: float, delay: float, dur: float, sign: float) -> tuple[float, float, float]:
        """Return (translate, scale, opacity) matching glassOuter/glassInner keyframes."""
        raw = max(0.0, min(1.0, (t - delay) / dur))
        p = _cubic_bezier(raw, 0.16, 1.0, 0.3, 1.0)
        if p <= 0.60:
            u = p / 0.60
            tr = sign * (10.0 + (-2.0 - 10.0) * u)
            sc = 0.72 + (1.0 - 0.72) * u
            op = u
        else:
            u = (p - 0.60) / 0.40
            tr = sign * (-2.0 + (0.0 - (-2.0)) * u)
            sc = 1.0
            op = 1.0
        if t < delay:
            return (sign * 10.0, 0.72, 0.0)
        return (tr, sc, op)

    def _on_draw(self, _area, cr, w: int, h: int) -> None:
        if w <= 0 or h <= 0:
            return
        import cairo

        t = self._elapsed
        sx = (w - 1.0) / 72.0
        sy = (h - 1.0) / 72.0
        s = min(sx, sy)
        ox = (w - 72.0 * s) * 0.5
        oy = (h - 72.0 * s) * 0.5

        cr.save()
        cr.translate(ox, oy)
        cr.scale(s, s)

        # Clip inside 72x72 rounded badge (radius 16px)
        _rounded_rect_path(cr, 0.5, 0.5, 71.0, 71.0, 16.0)
        cr.set_source_rgb(0x0C / 255.0, 0x10 / 255.0, 0x18 / 255.0)
        cr.fill_preserve()
        cr.save()
        cr.clip()

        # 44x44 centered Turing vector logo (viewBox 0 0 100 100, origin 50,50)
        logo_scale = 44.0 / 100.0
        logo_x = (72.0 - 44.0) * 0.5
        logo_y = (72.0 - 44.0) * 0.5

        # Piece 1: outer-l (delay 0.08s, dur 1.20s)
        tr_o, sc_o, op_o = self._eval_piece(t, 0.08, 1.20, 1.0)
        if op_o > 0.005:
            cr.save()
            cr.translate(logo_x, logo_y)
            cr.scale(logo_scale, logo_scale)
            cr.translate(50.0 + tr_o, 50.0 + tr_o)
            cr.scale(sc_o, sc_o)
            cr.translate(-50.0, -50.0)
            cr.set_source_rgba(1.0, 1.0, 1.0, op_o)
            cr.move_to(0, 0)
            cr.line_to(100, 0)
            cr.line_to(100, 29.1)
            cr.line_to(29.1, 29.1)
            cr.line_to(29.1, 100)
            cr.line_to(0, 100)
            cr.close_path()
            cr.fill()
            cr.restore()

        # Piece 2: inner-l (delay 0.18s, dur 1.20s)
        tr_i, sc_i, op_i = self._eval_piece(t, 0.18, 1.20, -1.0)
        if op_i > 0.005:
            cr.save()
            cr.translate(logo_x, logo_y)
            cr.scale(logo_scale, logo_scale)
            cr.translate(50.0 + tr_i, 50.0 + tr_i)
            cr.scale(sc_i, sc_i)
            cr.translate(-50.0, -50.0)
            cr.set_source_rgba(1.0, 1.0, 1.0, op_i)
            cr.move_to(71.3, 40.5)
            cr.line_to(100, 40.5)
            cr.line_to(100, 100)
            cr.line_to(40.5, 100)
            cr.line_to(40.5, 71.3)
            cr.line_to(71.3, 71.3)
            cr.close_path()
            cr.fill()
            cr.restore()

        # Diagonal glass sheen sweep (delay 0.34s, dur 1.40s, cubic-bezier(0.4, 0, 0.2, 1))
        if 0.34 <= t <= 1.74:
            sr = (t - 0.34) / 1.40
            se = _cubic_bezier(sr, 0.4, 0.0, 0.2, 1.0)
            sx_shift = (-0.85 + 1.70 * se) * 129.6
            if sr < 0.20:
                sh_op = sr / 0.20
            elif sr < 0.85:
                sh_op = 1.0 - 0.10 * ((sr - 0.20) / 0.65)
            else:
                sh_op = 0.90 * (1.0 - (sr - 0.85) / 0.15)
            cr.save()
            cr.translate(sx_shift, 0.0)
            # 125deg diagonal gradient over inset -40% box
            pat = cairo.LinearGradient(-28.8, -14.0, 100.8, 86.0)
            pat.add_color_stop_rgba(0.38, 1.0, 1.0, 1.0, 0.0)
            pat.add_color_stop_rgba(0.50, 1.0, 1.0, 1.0, 0.16 * sh_op)
            pat.add_color_stop_rgba(0.62, 1.0, 1.0, 1.0, 0.0)
            cr.set_source(pat)
            cr.rectangle(-28.8, -28.8, 129.6, 129.6)
            cr.fill()
            cr.restore()

        cr.restore()  # unclip

        # Crisp 1px border: rgba(255, 255, 255, 0.08)
        _rounded_rect_path(cr, 0.5, 0.5, 71.0, 71.0, 16.0)
        cr.set_source_rgba(1.0, 1.0, 1.0, 0.08)
        cr.set_line_width(1.0)
        cr.stroke()
        cr.restore()


class AboutModule(SettingsModule):
    meta = ModuleMeta(
        id="about",
        title="Información del sistema",
        subtitle_default=f"{OS_BRAND_NAME} {OS_BRAND_VERSION}",
        icon_name="help-about-symbolic",
        badge_style="neutral",
        aliases=("system", "info", "acerca", "hardware", "sistema", "turing", "monitor", "sensores", "diagnostico"),
        section="sistema",
        order=20,
    )

    def __init__(self) -> None:
        super().__init__()
        self._info_group: Adw.PreferencesGroup | None = None
        self._rows: list[Gtk.Widget] = []
        self._badge: _TuringAnimatedBadge | None = None
        self._diag_row: Adw.ActionRow | None = None
        self._diag_btn: Gtk.Button | None = None
        self._summary: str = f"{OS_BRAND_NAME} {OS_BRAND_VERSION}"

    def on_activated(self) -> None:
        super().on_activated()
        if self._badge is not None:
            self._badge.replay()

    def get_live_summary(self) -> str:
        return self._summary

    def get_search_entries(self) -> list[SearchEntry]:
        return [
            SearchEntry(self.meta.id, "Versión del sistema y Hyprland", f"{OS_BRAND_NAME} {OS_BRAND_VERSION}, kernel, CPU y RAM", ("turing", "turing linux", "1.0.0", "sian", "beta", "version", "kernel", "cpu", "ram", "hyprland", "gpu", "hardware"), "turing-linux-symbolic"),
            SearchEntry(
                self.meta.id,
                "Diagnóstico de hardware y sensores",
                "Abrir Administrador de tareas (Mission Center): CPU, RAM, GPU, discos y sensores",
                ("diagnostico", "hardware", "sensores", "temperaturas", "administrador de tareas", "task manager", "mission center", "monitor", "procesos", "gpu", "cpu", "ram"),
                "computer-symbolic",
                False,
            ),
            SearchEntry(self.meta.id, "Copia de seguridad de configuración", "Respaldar ~/.config/hypr, ags y saturno-settings (Próximamente)", ("backup", "copia", "respaldo"), "document-save-symbolic", True),
        ]

    def build_page(self) -> Adw.PreferencesPage:
        page = Adw.PreferencesPage(title=self.meta.title, icon_name=self.meta.icon_name)

        brand_group = Adw.PreferencesGroup()
        brand_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8, halign=Gtk.Align.CENTER)
        brand_box.set_margin_top(12)
        brand_box.set_margin_bottom(12)
        self._badge = _TuringAnimatedBadge()
        brand_box.append(self._badge)
        self._badge.replay()
        brand_title = Gtk.Label(label=OS_BRAND_NAME)
        brand_title.add_css_class("title-1")
        brand_ver = Gtk.Label(label=OS_BRAND_VERSION)
        brand_ver.add_css_class("dim-label")
        brand_box.append(brand_title)
        brand_box.append(brand_ver)
        brand_row = Adw.PreferencesRow(activatable=False, focusable=False)
        brand_row.set_child(brand_box)
        brand_group.add(brand_row)
        page.add(brand_group)

        self._info_group = Adw.PreferencesGroup(title="Especificaciones del dispositivo")
        page.add(self._info_group)

        future = Adw.PreferencesGroup(title="Mantenimiento")
        diag_row = Adw.ActionRow(
            title="Diagnóstico de hardware y sensores",
            activatable=True,
        )
        diag_row.add_prefix(Gtk.Image.new_from_icon_name("computer-symbolic"))
        diag_btn = Gtk.Button(label="Abrir", valign=Gtk.Align.CENTER)
        diag_btn.add_css_class("pill")
        diag_row.add_suffix(diag_btn)
        diag_row.connect("activated", lambda *_: self._open_task_manager())
        diag_btn.connect("clicked", lambda *_: self._open_task_manager())
        self._diag_row = diag_row
        self._diag_btn = diag_btn
        self._sync_task_manager_row()
        future.add(diag_row)

        guide_row = Adw.ActionRow(
            title="Guía rápida y perfil de escritorio (Windows / Ubuntu)",
            subtitle="Reabrir el asistente de bienvenida, atajos y distribución de barras",
            activatable=True,
        )
        guide_row.add_prefix(Gtk.Image.new_from_icon_name("help-about-symbolic"))
        guide_btn = Gtk.Button(label="Abrir guía", valign=Gtk.Align.CENTER)
        guide_btn.add_css_class("pill")
        guide_row.add_suffix(guide_btn)

        def _open_guide(*_args) -> None:
            import subprocess
            from ..core.runner import build_clean_env, saturno_settings_cmd
            subprocess.Popen(saturno_settings_cmd("--welcome"), env=build_clean_env(), start_new_session=True)

        guide_row.connect("activated", _open_guide)
        guide_btn.connect("clicked", _open_guide)
        future.add(guide_row)

        future.add(ComingSoonRow("Copia de seguridad de configuración", "Exportar ~/.config/hypr, ags y saturno-settings", "document-save-symbolic"))
        page.add(future)

        self.refresh()
        return page

    def _sync_task_manager_row(self) -> None:
        if self._diag_row is None or self._diag_btn is None:
            return
        resolved = resolve_task_manager_command()
        if resolved is None:
            self._diag_row.set_subtitle("No se encontró Mission Center ni un monitor del sistema instalado")
            self._diag_row.set_activatable(False)
            self._diag_btn.set_sensitive(False)
        else:
            name, _ = resolved
            self._diag_row.set_subtitle(f"Abrir {name} (CPU, RAM, GPU, discos, red y sensores)")
            self._diag_row.set_activatable(True)
            self._diag_btn.set_sensitive(True)

    def _open_task_manager(self) -> None:
        resolved = resolve_task_manager_command()
        if resolved is None:
            self._sync_task_manager_row()
            return
        name, cmd = resolved
        if not launch_detached(cmd) and self._diag_row is not None:
            self._diag_row.set_subtitle(f"No se pudo abrir {name}")

    def _query_info(self) -> list[tuple[str, str, str]]:
        base_os = "Linux"
        os_release = Path("/etc/os-release")
        if os_release.exists():
            m = re.search(r'PRETTY_NAME="([^"]+)"', os_release.read_text(encoding="utf-8", errors="ignore"))
            if m:
                base_os = m.group(1)

        kernel = platform.release()
        ok_h, hypr_out, _ = run_cmd(["hyprctl", "version"], timeout=2.5)
        hypr_ver = hypr_out.splitlines()[0] if ok_h and hypr_out else "Hyprland"

        cpu_model = platform.processor() or "x86_64"
        cpuinfo = Path("/proc/cpuinfo")
        if cpuinfo.exists():
            m = re.search(r"model name\s*:\s*(.+)", cpuinfo.read_text(encoding="utf-8", errors="ignore"))
            if m:
                cpu_model = m.group(1).strip()

        ram_str = "?"
        meminfo = Path("/proc/meminfo")
        if meminfo.exists():
            m = re.search(r"MemTotal:\s*(\d+)\s*kB", meminfo.read_text(encoding="utf-8", errors="ignore"))
            if m:
                gb = int(m.group(1)) / (1024 * 1024)
                ram_str = f"{gb:.1f} GB"

        self._summary = f"{OS_BRAND_NAME} {OS_BRAND_VERSION} · {ram_str} RAM"
        return [
            ("Sistema operativo", OS_BRAND_NAME, "turing-linux-symbolic"),
            ("Versión", OS_BRAND_VERSION, "software-update-available-symbolic"),
            ("Base", base_os, "utilities-terminal-symbolic"),
            ("Kernel Linux", kernel, "utilities-terminal-symbolic"),
            ("Compositor", hypr_ver, "focus-windows-symbolic"),
            ("Procesador", cpu_model, "application-x-firmware-symbolic"),
            ("Memoria RAM", ram_str, "drive-harddisk-symbolic"),
            ("Arquitectura UI", "Saturno Rings (0: Hyprland · 1: Saturno · 2: Liquid Glass)", "view-grid-symbolic"),
        ]

    def refresh(self) -> None:
        self._sync_task_manager_row()
        run_bg_async(self._query_info, self._apply_info)

    def _apply_info(self, items: list[tuple[str, str, str]] | None, err: Exception | None) -> None:
        if err or not items or self._info_group is None:
            return
        for r in self._rows:
            self._info_group.remove(r)
        self._rows.clear()
        for title, sub, icon in items:
            row = Adw.ActionRow(title=title, subtitle=sub)
            row.add_prefix(Gtk.Image.new_from_icon_name(icon))
            self._info_group.add(row)
            self._rows.append(row)
