"""Safe subprocess execution, debouncing, Hyprland & AGS helpers."""

from __future__ import annotations

import json
import os
import shutil
import socket
import subprocess
import threading
from pathlib import Path
from typing import Any, Callable

import gi

gi.require_version("GLib", "2.0")
gi.require_version("Gio", "2.0")
from gi.repository import Gio, GLib


HOME_DIR = Path.home()
AGS_CONFIG_DIR = HOME_DIR / ".config" / "ags"
AGS_STATE_DIR = Path(os.environ.get("XDG_STATE_HOME", str(HOME_DIR / ".local" / "state"))) / "ags"
AGS_CACHE_DIR = Path(os.environ.get("XDG_CACHE_HOME", str(HOME_DIR / ".cache"))) / "ags"
HYPR_CONFIG_DIR = HOME_DIR / ".config" / "hypr"
MPVPAPER_CONFIG_DIR = HOME_DIR / ".config" / "mpvpaper-daemon"

_USER = os.environ.get("USER") or HOME_DIR.name

# NixOS profile chain (highest priority first). No FHS (/usr/bin, /bin, /snap) on NixOS:
#   /run/wrappers/bin           -> setuid wrappers (sudo, pkexec, ...)
#   ~/.local/bin                -> user helpers
#   ~/.nix-profile, ~/.local/state/nix/profile, /etc/profiles/per-user/$USER -> nix profile / home-manager
#   /nix/var/nix/profiles/default -> default profile
#   /run/current-system/sw/bin  -> environment.systemPackages
DEFAULT_PATH_PREFIXES = [
    "/run/wrappers/bin",
    str(HOME_DIR / ".local" / "bin"),
    str(HOME_DIR / ".nix-profile" / "bin"),
    str(HOME_DIR / ".local" / "state" / "nix" / "profile" / "bin"),
    f"/etc/profiles/per-user/{_USER}/bin",
    "/nix/var/nix/profiles/default/bin",
    "/run/current-system/sw/bin",
]

SYSTEM_SW_BIN = Path("/run/current-system/sw/bin")


def _merge_path(path_value: str, extra_prefixes: list[str]) -> str:
    """Prepend extra directories to PATH while preserving order and uniqueness."""
    parts = [p for p in extra_prefixes + path_value.split(":") if p]
    seen: set[str] = set()
    ordered: list[str] = []
    for p in parts:
        if p not in seen:
            seen.add(p)
            ordered.append(p)
    return ":".join(ordered)


def build_clean_env(extra_env: dict[str, str] | None = None) -> dict[str, str]:
    """Build subprocess environment with LC_ALL=C and full system PATH."""
    env = os.environ.copy()
    env.pop("LD_PRELOAD", None)
    env.pop("ADW_DISABLE_PORTAL", None)
    env["LC_ALL"] = "C"
    env["LANG"] = "C.UTF-8"
    env["PATH"] = _merge_path(env.get("PATH", ""), DEFAULT_PATH_PREFIXES)
    if extra_env:
        env.update(extra_env)
    return env


def nix_which(binary: str) -> str | None:
    """Resolve `binary` through the NixOS profile chain, returning a stable profile path.

    The returned path is intentionally NOT realpath'd: /run/current-system/sw/bin/x
    survives `nixos-rebuild` + garbage collection, whereas a /nix/store/... path does not.
    """
    return shutil.which(binary, path=_merge_path(os.environ.get("PATH", ""), DEFAULT_PATH_PREFIXES))


def saturno_settings_cmd(*args: str) -> list[str]:
    """Command line for launching another saturno-settings instance via the Nix wrapper.

    The wrapper generated in /etc/nixos/modules/turing-desktop.nix sets PYTHONPATH,
    GI_TYPELIB_PATH, XDG_DATA_DIRS and (for --panel) LD_PRELOAD of gtk4-layer-shell.
    """
    exe = nix_which("saturno-settings") or str(SYSTEM_SW_BIN / "saturno-settings")
    return [exe, *args]


def build_gui_env(extra_env: dict[str, str] | None = None) -> dict[str, str]:
    """Build GUI subprocess environment preserving locale while stripping panel-daemon overrides."""
    env = os.environ.copy()
    for var in ("LD_PRELOAD", "ADW_DISABLE_PORTAL", "PYTHONPATH", "GI_TYPELIB_PATH"):
        env.pop(var, None)
    env["PATH"] = _merge_path(env.get("PATH", ""), DEFAULT_PATH_PREFIXES)
    if extra_env:
        env.update(extra_env)
    return env


def launch_detached(
    args: list[str],
    extra_env: dict[str, str] | None = None,
    cwd: str | None = None,
) -> bool:
    """Launch an external GUI process detached in its own session without timeout."""
    try:
        subprocess.Popen(
            args,
            env=build_gui_env(extra_env),
            cwd=cwd if (cwd and os.path.isdir(cwd)) else None,
            start_new_session=True,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
        return True
    except OSError:
        return False


def run_cmd(
    args: list[str] | str,
    timeout: float = 5.0,
    shell: bool = False,
    extra_env: dict[str, str] | None = None,
) -> tuple[bool, str, str]:
    """Execute a command synchronously with LC_ALL=C and return (ok, stdout, stderr)."""
    try:
        proc = subprocess.run(
            args,
            shell=shell,
            env=build_clean_env(extra_env),
            capture_output=True,
            text=True,
            timeout=timeout,
            check=False,
        )
        return (proc.returncode == 0, proc.stdout.strip(), proc.stderr.strip())
    except Exception as exc:
        return (False, "", str(exc))


def run_cmd_async(
    args: list[str] | str,
    callback: Callable[[bool, str, str], Any] | None = None,
    timeout: float = 15.0,
    shell: bool = False,
    extra_env: dict[str, str] | None = None,
) -> threading.Thread:
    """Run a command in a background thread and invoke callback on the GLib main loop."""

    def _worker() -> None:
        ok, out, err = run_cmd(args, timeout=timeout, shell=shell, extra_env=extra_env)
        if callback is not None:
            GLib.idle_add(lambda: (callback(ok, out, err), False)[1])

    t = threading.Thread(target=_worker, daemon=True)
    t.start()
    return t


def run_bg_async(
    fn: Callable[[], Any],
    callback: Callable[[Any, Exception | None], Any] | None = None,
) -> threading.Thread:
    """Run any blocking Python function in a worker thread and deliver result on GLib main loop."""

    def _worker() -> None:
        try:
            res = fn()
            err = None
        except Exception as exc:
            res = None
            err = exc
        if callback is not None:
            GLib.idle_add(lambda: (callback(res, err), False)[1])

    t = threading.Thread(target=_worker, daemon=True)
    t.start()
    return t


class Debouncer:
    """Coalesce rapid UI events (e.g. slider drags) using GLib.timeout_add."""

    def __init__(self, delay_ms: int = 60) -> None:
        self.delay_ms = max(1, int(delay_ms))
        self._source_id: int | None = None

    def call(self, fn: Callable[[], Any]) -> None:
        self.cancel()

        def _fire() -> bool:
            self._source_id = None
            fn()
            return False

        self._source_id = GLib.timeout_add(self.delay_ms, _fire)

    def cancel(self) -> None:
        if self._source_id is not None:
            try:
                GLib.source_remove(self._source_id)
            except Exception:
                pass
            self._source_id = None


def _get_hypr_socket_path() -> str | None:
    """Return path to Hyprland primary IPC UNIX socket if available."""
    sig = os.environ.get("HYPRLAND_INSTANCE_SIGNATURE")
    if not sig:
        return None
    xdg = os.environ.get("XDG_RUNTIME_DIR") or f"/run/user/{os.getuid()}"
    sock_path = os.path.join(xdg, "hypr", sig, ".socket.sock")
    return sock_path if os.path.exists(sock_path) else None


def _hypr_socket_request(command: str, timeout: float = 0.5) -> str | None:
    """Send a single IPC request directly over Hyprland's UNIX socket without forking."""
    sock_path = _get_hypr_socket_path()
    if not sock_path:
        return None
    sock: socket.socket | None = None
    try:
        sock = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        sock.settimeout(timeout)
        sock.connect(sock_path)
        sock.sendall(command.encode("utf-8"))
        chunks: list[bytes] = []
        while True:
            chunk = sock.recv(65536)
            if not chunk:
                break
            chunks.append(chunk)
        return b"".join(chunks).decode("utf-8", errors="replace")
    except OSError:
        return None
    finally:
        if sock is not None:
            try:
                sock.close()
            except OSError:
                pass


def hyprctl_keyword(key: str, value: Any) -> tuple[bool, str, str]:
    """Set a Hyprland option in real time."""
    out = _hypr_socket_request(f"keyword {key} {value}")
    if out is not None:
        stripped = out.strip()
        return (stripped == "ok", stripped, "")
    return run_cmd(["hyprctl", "keyword", str(key), str(value)], timeout=3.0)


def hyprctl_batch(commands: list[str]) -> tuple[bool, str, str]:
    """Execute multiple Hyprland commands in one batch."""
    if not commands:
        return (True, "", "")
    joined = " ; ".join(commands)
    out = _hypr_socket_request(f"[[BATCH]]{joined}")
    if out is not None:
        stripped = out.strip()
        return ("err" not in stripped.lower(), stripped, "")
    return run_cmd(["hyprctl", "--batch", joined], timeout=4.0)


def hyprctl_getoption(key: str) -> dict[str, Any] | None:
    """Read a Hyprland option via `hyprctl -j getoption`."""
    out = _hypr_socket_request(f"j/getoption {key}")
    if out:
        try:
            return json.loads(out)
        except Exception:
            pass
    ok, out, _ = run_cmd(["hyprctl", "-j", "getoption", key], timeout=3.0)
    if not ok or not out:
        return None
    try:
        return json.loads(out)
    except Exception:
        return None


def hyprctl_json(subcmd: str) -> Any:
    """Execute `hyprctl -j <subcmd>` and parse JSON output."""
    out = _hypr_socket_request(f"j/{subcmd}")
    if out:
        try:
            return json.loads(out)
        except Exception:
            pass
    ok, out, _ = run_cmd(["hyprctl", "-j", subcmd], timeout=3.0)
    if not ok or not out:
        return None
    try:
        return json.loads(out)
    except Exception:
        return None


def ags_is_running() -> bool:
    """Return True if AGS process is currently running."""
    ok, _, _ = run_cmd(["pgrep", "-x", r"(\.ags-wrapped|ags)"], timeout=2.0)
    return ok


_AGS_DBUS_CONN: Gio.DBusConnection | None = None


def _get_session_bus() -> Gio.DBusConnection | None:
    global _AGS_DBUS_CONN
    if _AGS_DBUS_CONN is not None and not _AGS_DBUS_CONN.is_closed():
        return _AGS_DBUS_CONN
    try:
        _AGS_DBUS_CONN = Gio.bus_get_sync(Gio.BusType.SESSION, None)
        return _AGS_DBUS_CONN
    except Exception:
        return None


def ags_eval(js_expr: str, async_call: bool = True) -> None:
    """Evaluate a JS expression inside running AGS directly over Session D-Bus (~1ms) with CLI fallback."""
    bus = _get_session_bus()
    if bus is not None:
        params = GLib.Variant("(sss)", (js_expr, "com.github.Aylur.ags.ags", "/com/github/Aylur/ags/noop"))
        try:
            if async_call:
                def _on_dbus_done(conn: Gio.DBusConnection, res: Gio.AsyncResult) -> None:
                    try:
                        conn.call_finish(res)
                    except Exception:
                        run_cmd_async(["ags", "-r", js_expr], timeout=4.0)

                bus.call(
                    "com.github.Aylur.ags.ags",
                    "/com/github/Aylur/ags/ags",
                    "com.github.Aylur.ags.ags",
                    "RunJs",
                    params,
                    None,
                    Gio.DBusCallFlags.NO_AUTO_START,
                    800,
                    None,
                    _on_dbus_done,
                )
            else:
                bus.call_sync(
                    "com.github.Aylur.ags.ags",
                    "/com/github/Aylur/ags/ags",
                    "com.github.Aylur.ags.ags",
                    "RunJs",
                    params,
                    None,
                    Gio.DBusCallFlags.NO_AUTO_START,
                    800,
                    None,
                )
            return
        except Exception:
            pass
    if async_call:
        run_cmd_async(["ags", "-r", js_expr], timeout=4.0)
    else:
        run_cmd(["ags", "-r", js_expr], timeout=4.0)
