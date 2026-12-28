"""Command-line entry point supporting direct standalone module flags."""

from __future__ import annotations

import argparse
import json
import os
if os.environ.get("GSK_RENDERER") is None:
    os.environ["GSK_RENDERER"] = "ngl"
import signal
import socket
import subprocess
import sys
import time
from pathlib import Path

PANEL_SOCKET_PATH = Path(os.environ.get("XDG_RUNTIME_DIR", f"/tmp/runtime-{os.getuid()}")) / "saturno-panel.sock"


SHORTHAND_FLAGS = [
    ("--wifi", "network", "Abrir módulo Wi-Fi / Red en ventana independiente"),
    ("--network", "network", "Abrir módulo Red e Internet"),
    ("--bluetooth", "bluetooth", "Abrir módulo Bluetooth en ventana independiente"),
    ("--bt", "bluetooth", "Alias de --bluetooth"),
    ("--audio", "audio", "Abrir módulo Sonido y audio"),
    ("--volume", "audio", "Alias de --audio"),
    ("--display", "display", "Abrir módulo Pantalla y brillo"),
    ("--screen", "display", "Alias de --display"),
    ("--color", "color_theme", "Abrir módulo Fondo y paleta Material You"),
    ("--wallpaper", "color_theme", "Alias de --color"),
    ("--theme", "color_theme", "Alias de --color"),
    ("--glass", "liquid_glass", "Abrir módulo Liquid Glass y Efectos"),
    ("--fx", "liquid_glass", "Alias de --glass"),
    ("--saturno", "saturno", "Abrir módulo Saturno (Barras, Dock y Edición)"),
    ("--bars", "saturno", "Alias de --saturno"),
    ("--dock", "saturno", "Alias de --saturno"),
    ("--hyprland", "hyprland_ring", "Abrir módulo Hyprland y Ventanas (Anillo 0)"),
    ("--windows", "hyprland_ring", "Alias de --hyprland"),
    ("--shortcuts", "shortcuts", "Abrir editor visual de atajos de teclado"),
    ("--atajos", "shortcuts", "Alias de --shortcuts"),
    ("--keybinds", "shortcuts", "Alias de --shortcuts"),
    ("--power", "power", "Abrir módulo Batería y energía"),
    ("--battery", "power", "Alias de --power"),
    ("--notifications", "notifications", "Abrir módulo Notificaciones"),
    ("--apps", "apps", "Abrir módulo Aplicaciones"),
    ("--security", "security", "Abrir módulo Seguridad y privacidad"),
    ("--about", "about", "Abrir módulo Información del sistema"),
]


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="saturno-settings",
        description="Saturno Settings — Ajustes modulares estilo Android para Hyprland / Saturno",
    )
    parser.add_argument(
        "positional_module",
        nargs="?",
        help="Nombre o alias del módulo a abrir de forma independiente (ej: wifi, glass, saturno)",
    )
    parser.add_argument(
        "-m",
        "--module",
        dest="module",
        help="Abrir solo el módulo especificado en ventana compacta independiente",
    )
    parser.add_argument(
        "--tab",
        dest="tab",
        help="Abrir la app completa enfocada en una sección inicial",
    )
    parser.add_argument(
        "--store",
        action="store_true",
        help="Abrir la app independiente Tienda de Turing (Temas y Widgets Eww)",
    )
    parser.add_argument(
        "--list-modules",
        action="store_true",
        help="Listar todos los módulos y alias CLI disponibles y salir",
    )
    parser.add_argument(
        "--panel",
        "--control-center",
        dest="panel",
        action="store_true",
        help="Abrir el Centro de Control y Notificaciones GTK4 con módulos embebidos",
    )
    parser.add_argument(
        "--panel-daemon",
        dest="panel_daemon",
        action="store_true",
        help="Iniciar el Centro de Control residente en segundo plano (apertura instantánea)",
    )
    parser.add_argument(
        "--start-menu",
        "--launcher",
        dest="start_menu",
        action="store_true",
        help="Abrir o alternar el menú Inicio estilo Windows (desplegable residente)",
    )
    parser.add_argument(
        "--toggle",
        action="store_true",
        help="Alternar apertura/cierre al usar --panel",
    )
    parser.add_argument(
        "--monitor",
        dest="monitor",
        help="Monitor objetivo al abrir el panel",
    )
    parser.add_argument(
        "--welcome",
        "--guide",
        "--guia",
        dest="welcome",
        action="store_true",
        help="Abrir la guía rápida de bienvenida y selector de perfil (Windows / Ubuntu)",
    )
    parser.add_argument(
        "--screenshot",
        dest="screenshot",
        action="store_true",
        help="Tomar una captura usando el sistema y ajustes de Grabaciones y capturas",
    )
    parser.add_argument(
        "--area",
        dest="area",
        choices=("region", "fullscreen"),
        help="Área opcional al usar --screenshot (region o fullscreen)",
    )
    parser.add_argument(
        "--smoke-test",
        action="store_true",
        help="Inicializar la ventana, verificar CSS y cerrar automáticamente",
    )
    for flag, target, help_txt in SHORTHAND_FLAGS:
        parser.add_argument(flag, dest="shorthand", action="store_const", const=target, help=help_txt)
    return parser


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    return build_parser().parse_args(argv)


def _try_panel_socket_ipc(toggle: bool, tab: str | None, monitor: str | None = None) -> bool:
    """Fast-path IPC toggle/open using pure stdlib sockets without importing GTK."""
    if not PANEL_SOCKET_PATH.exists():
        return False
    sock = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    sock.settimeout(0.35)
    try:
        sock.connect(str(PANEL_SOCKET_PATH))
        payload = json.dumps({"toggle": toggle, "tab": tab, "monitor": monitor}) + "\n"
        sock.sendall(payload.encode("utf-8"))
        resp = sock.recv(64).decode("utf-8", errors="ignore").strip()
        return resp == "ok"
    except OSError:
        return False
    finally:
        sock.close()


def _try_start_menu_socket_ipc(action: str, monitor: str | None = None) -> bool:
    """Fast-path IPC command for StartMenuDropdownWindow without importing GTK."""
    if not PANEL_SOCKET_PATH.exists():
        return False
    sock = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    sock.settimeout(0.35)
    try:
        sock.connect(str(PANEL_SOCKET_PATH))
        payload = json.dumps({"start_menu": action, "monitor": monitor}) + "\n"
        sock.sendall(payload.encode("utf-8"))
        resp = sock.recv(64).decode("utf-8", errors="ignore").strip()
        return resp == "ok"
    except OSError:
        return False
    finally:
        sock.close()


def _ping_panel_socket(timeout: float = 0.25) -> dict | None:
    """Query the resident panel socket for health and session identity."""
    if not PANEL_SOCKET_PATH.exists():
        return None
    sock = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    sock.settimeout(timeout)
    try:
        sock.connect(str(PANEL_SOCKET_PATH))
        sock.sendall(b'{"ping": true}\n')
        raw = sock.recv(512).decode("utf-8", errors="ignore").strip()
        if not raw:
            return None
        data = json.loads(raw.splitlines()[0])
        if isinstance(data, dict) and data.get("ok") is True:
            return data
        return None
    except (OSError, ValueError):
        return None
    finally:
        sock.close()


def _is_current_session_daemon(info: dict | None) -> bool:
    """Return True if ping payload matches the active Hyprland + Wayland session."""
    if not isinstance(info, dict) or info.get("ok") is not True:
        return False
    cur_sig = os.environ.get("HYPRLAND_INSTANCE_SIGNATURE", "")
    cur_wl = os.environ.get("WAYLAND_DISPLAY", "")
    return (
        info.get("hypr_sig", "") == cur_sig
        and info.get("wayland", "") == cur_wl
    )


def _read_proc_uptime() -> float | None:
    try:
        return float(Path("/proc/uptime").read_text(encoding="utf-8").split()[0])
    except Exception:
        return None


def _list_other_panel_procs() -> list[dict]:
    """Enumerate other saturno-settings panel processes owned by current UID."""
    my_pid = os.getpid()
    my_uid = os.getuid()
    uptime = _read_proc_uptime()
    clk_tck = os.sysconf("SC_CLK_TCK") if hasattr(os, "sysconf") else 100
    results: list[dict] = []
    proc_root = Path("/proc")
    if not proc_root.is_dir():
        return results

    for entry in proc_root.iterdir():
        name = entry.name
        if not name.isdigit():
            continue
        pid = int(name)
        if pid == my_pid:
            continue
        try:
            if entry.stat().st_uid != my_uid:
                continue
            raw_cmd = (entry / "cmdline").read_bytes()
        except (OSError, ProcessLookupError, PermissionError):
            continue
        if not raw_cmd:
            continue
        args = [p.decode("utf-8", errors="ignore") for p in raw_cmd.split(b"\x00") if p]
        cmd_joined = " ".join(args)
        if "saturno_settings.cli" not in cmd_joined:
            continue
        if "--smoke-test" in args:
            continue
        is_daemon = "--panel-daemon" in args
        is_panel = "--panel" in args or "--control-center" in args
        if not (is_daemon or is_panel):
            continue

        hypr_sig = ""
        wayland = ""
        try:
            raw_env = (entry / "environ").read_bytes()
            for item in raw_env.split(b"\x00"):
                if item.startswith(b"HYPRLAND_INSTANCE_SIGNATURE="):
                    hypr_sig = item.split(b"=", 1)[1].decode("utf-8", errors="ignore")
                elif item.startswith(b"WAYLAND_DISPLAY="):
                    wayland = item.split(b"=", 1)[1].decode("utf-8", errors="ignore")
        except (OSError, ProcessLookupError, PermissionError):
            pass

        age_sec = 999.0
        if uptime is not None and clk_tck > 0:
            try:
                stat_txt = (entry / "stat").read_text(encoding="utf-8", errors="ignore")
                rparen = stat_txt.rfind(")")
                if rparen != -1:
                    fields = stat_txt[rparen + 2 :].split()
                    if len(fields) > 19:
                        start_ticks = int(fields[19])
                        age_sec = max(0.0, uptime - (start_ticks / float(clk_tck)))
            except (OSError, ValueError, ProcessLookupError, PermissionError):
                pass

        results.append({
            "pid": pid,
            "is_daemon": is_daemon,
            "hypr_sig": hypr_sig,
            "wayland": wayland,
            "age_sec": age_sec,
        })
    return results


def _terminate_pids(pids: list[int], timeout: float = 0.6) -> None:
    """Send SIGTERM then SIGKILL to unresponsive panel PIDs."""
    alive: list[int] = []
    for pid in pids:
        try:
            os.kill(pid, signal.SIGTERM)
            alive.append(pid)
        except (ProcessLookupError, PermissionError, OSError):
            pass

    deadline = time.monotonic() + timeout
    while alive and time.monotonic() < deadline:
        still: list[int] = []
        for pid in alive:
            try:
                os.kill(pid, 0)
                still.append(pid)
            except ProcessLookupError:
                pass
            except (PermissionError, OSError):
                pass
        alive = still
        if not alive:
            break
        time.sleep(0.05)

    for pid in alive:
        try:
            os.kill(pid, signal.SIGKILL)
        except (ProcessLookupError, PermissionError, OSError):
            pass

    if pids:
        try:
            PANEL_SOCKET_PATH.unlink(missing_ok=True)
        except OSError:
            pass


def _recover_or_wait_panel_daemon(
    want_daemon: bool,
    toggle: bool,
    tab: str | None,
    monitor: str | None,
) -> bool:
    """Ensure panel IPC is healthy or reap stale/zombie daemons before launching."""
    cur_sig = os.environ.get("HYPRLAND_INSTANCE_SIGNATURE", "")
    cur_wl = os.environ.get("WAYLAND_DISPLAY", "")

    if want_daemon:
        if _is_current_session_daemon(_ping_panel_socket()):
            return True

        procs = _list_other_panel_procs()
        bad_pids = [
            p["pid"]
            for p in procs
            if (p["hypr_sig"] != cur_sig or p["wayland"] != cur_wl or not p["is_daemon"])
        ]
        if bad_pids:
            _terminate_pids(bad_pids)

        same_daemons = [
            p
            for p in procs
            if p["pid"] not in bad_pids and p["is_daemon"]
        ]
        if any(p["age_sec"] < 3.5 for p in same_daemons):
            deadline = time.monotonic() + 2.0
            while time.monotonic() < deadline:
                if _is_current_session_daemon(_ping_panel_socket(timeout=0.15)):
                    return True
                time.sleep(0.05)

        if same_daemons:
            _terminate_pids([p["pid"] for p in same_daemons])
        try:
            PANEL_SOCKET_PATH.unlink(missing_ok=True)
        except OSError:
            pass
        return False

    if _try_panel_socket_ipc(toggle, tab, monitor):
        return True

    procs = _list_other_panel_procs()
    bad_pids = [
        p["pid"]
        for p in procs
        if (
            p["hypr_sig"] != cur_sig
            or p["wayland"] != cur_wl
            or (not p["is_daemon"] and p["age_sec"] > 1.5)
        )
    ]
    if bad_pids:
        _terminate_pids(bad_pids)

    remaining = [p for p in procs if p["pid"] not in bad_pids]
    if any(p["is_daemon"] and p["age_sec"] < 4.0 for p in remaining):
        deadline = time.monotonic() + 2.0
        while time.monotonic() < deadline:
            if _try_panel_socket_ipc(toggle, tab, monitor):
                return True
            time.sleep(0.05)

    if remaining:
        _terminate_pids([p["pid"] for p in remaining])
    try:
        PANEL_SOCKET_PATH.unlink(missing_ok=True)
    except OSError:
        pass
    return False


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)

    if args.start_menu:
        action = "toggle" if args.toggle else "open"
        if _try_start_menu_socket_ipc(action, args.monitor):
            return 0
        # Ensure resident panel-daemon is running, then send start_menu IPC
        launcher = Path.home() / ".local" / "bin" / "saturno-settings"
        daemon_cmd = (
            [str(launcher), "--panel-daemon"]
            if launcher.exists()
            else [sys.executable, "-m", "saturno_settings.cli", "--panel-daemon"]
        )
        try:
            subprocess.Popen(
                daemon_cmd,
                stdin=subprocess.DEVNULL,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                start_new_session=True,
            )
        except OSError:
            pass
        deadline = time.monotonic() + 3.5
        while time.monotonic() < deadline:
            if _try_start_menu_socket_ipc(action, args.monitor):
                return 0
            time.sleep(0.08)
        return 1

    if (args.panel or args.panel_daemon) and not args.smoke_test:
        if _recover_or_wait_panel_daemon(
            want_daemon=args.panel_daemon,
            toggle=args.toggle,
            tab=args.tab,
            monitor=args.monitor,
        ):
            return 0

    from .app import SaturnoSettingsApp, build_default_registry

    reg = build_default_registry()

    if args.list_modules:
        print("Módulos disponibles en saturno-settings:")
        for mod in reg.list_modules():
            aliases = ", ".join(mod.meta.aliases)
            print(f"  {mod.meta.id:<16} | {mod.meta.title:<26} | aliases: {aliases}")
        return 0

    if args.screenshot:
        from .core.screen_recorder import take_screenshot

        ok = take_screenshot(area=args.area, blocking=True)
        return 0 if ok else 1

    if args.store:
        app = SaturnoSettingsApp(
            store_mode=True,
            smoke_test=args.smoke_test,
        )
        return app.run([])

    if args.welcome:
        app = SaturnoSettingsApp(
            welcome_mode=True,
            smoke_test=args.smoke_test,
        )
        return app.run([])

    if args.panel or args.panel_daemon:
        app = SaturnoSettingsApp(
            initial_tab=args.tab or "notifications",
            smoke_test=args.smoke_test,
            panel_mode=True,
            toggle_mode=args.toggle,
            panel_daemon=args.panel_daemon,
            initial_monitor=args.monitor,
        )
        if args.smoke_test:
            return app.run([])
        raw = [sys.argv[0], *(argv if argv is not None else sys.argv[1:])]
        return app.run(raw)

    standalone = args.module or args.shorthand or args.positional_module
    if standalone:
        resolved = reg.resolve(standalone)
        if resolved is None:
            print(f"Error: módulo '{standalone}' no encontrado. Usa --list-modules.", file=sys.stderr)
            return 2
        standalone = resolved.meta.id

    app = SaturnoSettingsApp(
        standalone_module=standalone,
        initial_tab=args.tab,
        smoke_test=args.smoke_test,
    )
    if not standalone and not args.smoke_test:
        raw = [sys.argv[0], *(argv if argv is not None else sys.argv[1:])]
        return app.run(raw)
    return app.run([])


if __name__ == "__main__":
    raise SystemExit(main())
