"""System Updates module for Turing Linux (NixOS Flake + Flatpak + Generations).

Checks upstream NixOS Flake branches and Flatpak updates on demand, reveals
available updates directly below the status row, runs everything in-app without
opening a terminal, and automatically refreshes the UI on completion.
"""

from __future__ import annotations

import concurrent.futures
import datetime
import hashlib
import json
import os
import platform
import re
import shutil
import signal
import subprocess
import tarfile
import tempfile
import threading
import urllib.request
from dataclasses import dataclass
from pathlib import Path
from typing import Callable

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")
gi.require_version("GLib", "2.0")
from gi.repository import Adw, GLib, Gtk

from ..core.module_base import ModuleMeta, SearchEntry, SettingsModule
from ..core.runner import build_clean_env, nix_which, run_bg_async, run_cmd

FLAKE_DIR = Path("/etc/nixos")
FLAKE_LOCK_PATH = FLAKE_DIR / "flake.lock"
FLAKE_TARGET = "/etc/nixos#turing"
NIX_PROFILES_DIR = Path("/nix/var/nix/profiles")
MAX_GENERATIONS = 4

SATURNO_DEFAULT_GH_REPO = "AumikuZan/saturno-desktop"
SATURNO_REPO_CONFIG_FILE = Path.home() / ".config" / "saturno-settings" / "saturno_repo.json"
SATURNO_LOCAL_DIR = Path.home() / ".local" / "share" / "saturno-desktop"
SATURNO_BACKUPS_DIR = SATURNO_LOCAL_DIR / "backups"
SATURNO_STATE_FILE = SATURNO_LOCAL_DIR / "components.json"
SATURNO_VERSION_FILE = SATURNO_LOCAL_DIR / "VERSION"
SATURNO_DEFAULT_VERSION = "1.1.1"
UPDATE_POLICY_FILE = Path.home() / ".local" / "state" / "saturno" / "update_policy.json"
STABLE_GCROOTS_DIR = Path.home() / ".local" / "state" / "saturno" / "stable-gcroots"


def _parse_semver(ver: str) -> tuple[int, int, int]:
    """Parse 'v1.1.0' / '1.0.2' into (major, minor, patch)."""
    cleaned = str(ver or "").strip().lstrip("vV")
    nums = re.findall(r"\d+", cleaned)
    parts = [int(x) for x in nums[:3]]
    while len(parts) < 3:
        parts.append(0)
    return (parts[0], parts[1], parts[2])


def is_major_saturno_update(old_ver: str, new_ver: str) -> bool:
    """Return True for major or minor version jumps (e.g. 1.0.x -> 1.1.x, 1.x -> 2.x)."""
    o_maj, o_min, _ = _parse_semver(old_ver)
    n_maj, n_min, _ = _parse_semver(new_ver)
    return (n_maj, n_min) > (o_maj, o_min)


def normalize_github_repo(raw: str) -> str:
    """Normalize 'owner/repo' or 'https://github.com/owner/repo(.git)' into 'owner/repo'."""
    s = raw.strip().rstrip("/")
    for prefix in ("https://github.com/", "http://github.com/", "github.com/", "git@github.com:"):
        if s.lower().startswith(prefix):
            s = s[len(prefix):]
            break
    if s.endswith(".git"):
        s = s[:-4]
    parts = [p for p in s.split("/") if p]
    if len(parts) >= 2 and re.match(r"^[A-Za-z0-9_.-]+$", parts[0]) and re.match(r"^[A-Za-z0-9_.-]+$", parts[1]):
        return f"{parts[0]}/{parts[1]}"
    return ""


def get_saturno_gh_repo() -> str:
    try:
        if SATURNO_REPO_CONFIG_FILE.is_file():
            data = json.loads(SATURNO_REPO_CONFIG_FILE.read_text(encoding="utf-8"))
            repo = normalize_github_repo(str(data.get("repo") or ""))
            if repo:
                return repo
    except Exception:
        pass
    return SATURNO_DEFAULT_GH_REPO


def set_saturno_gh_repo(repo: str) -> str:
    norm = normalize_github_repo(repo) or SATURNO_DEFAULT_GH_REPO
    SATURNO_REPO_CONFIG_FILE.parent.mkdir(parents=True, exist_ok=True)
    SATURNO_REPO_CONFIG_FILE.write_text(json.dumps({"repo": norm}, indent=2) + "\n", encoding="utf-8")
    return norm

ASSETS_DIR = Path(__file__).resolve().parent.parent / "assets"
APP_LOGOS_DIR = ASSETS_DIR / "apps"

SYSTEM_APPS_CATALOG: list[tuple[str, str, str, str, str]] = [
    # (label, logo_file, fallback_icon, check_type, check_target)
    ("Kitty", "kitty.svg", "utilities-terminal-symbolic", "bin", "kitty"),
    ("Firefox", "firefox.svg", "web-browser-symbolic", "bin", "firefox"),
    ("Brave", "brave.svg", "web-browser-symbolic", "bin", "brave"),
    ("Chromium", "chromium.svg", "web-browser-symbolic", "bin", "chromium"),
    ("LibreWolf", "librewolf.svg", "web-browser-symbolic", "bin", "librewolf"),
    ("Dolphin", "dolphin.svg", "system-file-manager-symbolic", "bin", "dolphin"),
    ("Proton (.exe)", "proton.svg", "application-x-executable-symbolic", "bin", "proton-run"),
    ("Waydroid (.apk)", "waydroid.svg", "phone-symbolic", "bin", "waydroid"),
    ("Packet (Quick Share)", "packet.svg", "network-transmit-receive-symbolic", "flatpak", "io.github.nozwock.Packet"),
    ("Blender", "blender.svg", "applications-graphics-symbolic", "bin", "blender"),
    ("ArtCraft Launcher", "artcraft-launcher.png", "applications-multimedia-symbolic", "flatpak", "ai.storyteller.artcraft-launcher"),
    ("ArtCraft Studio", "artcraft-studio.png", "camera-photo-symbolic", "flatpak", "ai.artcraft.app"),
    ("FFmpeg", "ffmpeg.svg", "video-x-generic-symbolic", "bin", "ffmpeg"),
]


def _make_logo_image(logo_file: str, fallback_icon: str, size: int = 24) -> Gtk.Image:
    p = APP_LOGOS_DIR / logo_file
    if not p.is_file():
        p = ASSETS_DIR / logo_file
    if p.is_file():
        img = Gtk.Image.new_from_file(str(p))
        img.set_pixel_size(size)
        return img
    return Gtk.Image(icon_name=fallback_icon, pixel_size=size)


def detect_installed_system_apps() -> list[tuple[str, str, str, str]]:
    """Return list of (label, logo_file, fallback_icon, source_tag) for installed system & Flatpak apps."""
    flatpak_map: dict[str, str] = {}
    if nix_which("flatpak"):
        ok, out, _ = run_cmd(["flatpak", "list", "--app", "--columns=application,name"], timeout=4.0)
        if ok:
            for line in out.splitlines():
                parts = line.split("\t")
                app_id = parts[0].strip()
                if not app_id or " " in app_id or "." not in app_id:
                    continue
                app_name = parts[1].strip() if len(parts) > 1 and parts[1].strip() else app_id.rsplit(".", 1)[-1]
                flatpak_map[app_id] = app_name

    found: list[tuple[str, str, str, str]] = []
    seen_fp: set[str] = set()
    for label, logo, fallback, kind, target in SYSTEM_APPS_CATALOG:
        if kind == "bin" and (nix_which(target) is not None or shutil.which(target) is not None):
            found.append((label, logo, fallback, "Sistema"))
        elif kind == "flatpak" and target in flatpak_map:
            found.append((label, logo, fallback, "Flatpak"))
            seen_fp.add(target)

    # Añadir cualquier otra app Flatpak instalada por el usuario
    for app_id, app_name in sorted(flatpak_map.items(), key=lambda kv: kv[1].lower()):
        if app_id not in seen_fp:
            found.append((app_name, "", app_id, "Flatpak"))
    return found

SATURNO_COMPONENTS: list[tuple[str, str, str, str]] = [
    ("settings", "Ajustes y paneles", "saturno-settings (GTK4)", "preferences-system-symbolic"),
    ("ags", "Barras y Dock", "AGS v1 (conserva positions.json)", "view-grid-symbolic"),
    ("assets", "Fuentes e iconos", "Material Symbols + iconos de inicio", "font-x-generic-symbolic"),
    ("widgets", "Widgets de escritorio", "turing-widgets + menú contextual", "view-app-grid-symbolic"),
    ("wallpapers", "Motor de fondos y color", "mpvpaper-daemon + saturno-wall-gpu + turing-colorgen", "preferences-desktop-wallpaper-symbolic"),
    ("plugins", "Plugins Hyprland 0.52.2", "hyprbars, Liquid Glass y DockFX", "application-x-addon-symbolic"),
]


def _read_saturno_component_versions() -> dict[str, str]:
    try:
        if SATURNO_STATE_FILE.is_file():
            data = json.loads(SATURNO_STATE_FILE.read_text(encoding="utf-8"))
            if isinstance(data, dict):
                return {str(k): str(v) for k, v in data.items()}
    except Exception:
        pass
    base = read_saturno_local_version()
    return {cid: base for cid, _, _, _ in SATURNO_COMPONENTS}


def _write_saturno_component_version(comp_id: str, version: str) -> None:
    vers = _read_saturno_component_versions()
    vers[comp_id] = version
    SATURNO_LOCAL_DIR.mkdir(parents=True, exist_ok=True)
    SATURNO_STATE_FILE.write_text(json.dumps(vers, indent=2) + "\n", encoding="utf-8")


def list_component_backups(comp_id: str) -> list[Path]:
    d = SATURNO_BACKUPS_DIR / comp_id
    if not d.is_dir():
        return []
    return sorted([p for p in d.iterdir() if p.is_dir()], reverse=True)


def _rmtree_force(path: Path) -> None:
    """Remove a directory tree even when extracted files/dirs are read-only (0444/0555)."""
    if not path.exists() and not path.is_symlink():
        return
    if path.is_symlink() or path.is_file():
        try:
            path.unlink()
        except OSError:
            pass
        return

    def _onerror(func, p, _exc_info) -> None:
        try:
            os.chmod(p, 0o700)
            os.chmod(os.path.dirname(p), 0o700)
            func(p)
        except OSError:
            pass

    shutil.rmtree(path, onerror=_onerror)


def _merge_tree_safe(src: Path, dst: Path) -> None:
    dst.mkdir(parents=True, exist_ok=True)
    try:
        os.chmod(dst, dst.stat().st_mode | 0o700)
    except OSError:
        pass
    for root_s, _dirs_s, files_s in os.walk(src):
        rel = Path(root_s).relative_to(src)
        dst_dir = dst / rel
        dst_dir.mkdir(parents=True, exist_ok=True)
        try:
            os.chmod(dst_dir, dst_dir.stat().st_mode | 0o700)
        except OSError:
            pass
        for fname in files_s:
            src_f = Path(root_s) / fname
            dst_f = dst_dir / fname
            if dst_f.is_symlink() or dst_f.exists():
                try:
                    if not dst_f.is_symlink():
                        os.chmod(dst_f, 0o600)
                    dst_f.unlink()
                except IsADirectoryError:
                    _rmtree_force(dst_f)
            if src_f.is_symlink():
                dst_f.symlink_to(os.readlink(src_f))
            else:
                shutil.copy2(src_f, dst_f)
                try:
                    os.chmod(dst_f, dst_f.stat().st_mode | 0o200)
                except OSError:
                    pass


def _atomic_install_file(src: Path, dst: Path, executable: bool = True) -> None:
    dst.parent.mkdir(parents=True, exist_ok=True)
    tmp_dst = dst.parent / f".{dst.name}.new"
    shutil.copy2(src, tmp_dst)
    mode = tmp_dst.stat().st_mode | 0o200
    if executable:
        mode |= 0o111
    tmp_dst.chmod(mode)
    os.replace(tmp_dst, dst)


def _backup_component(comp_id: str) -> Path | None:
    """Create a timestamped snapshot of a single component (keep last 5) for instant rollback."""
    ts = datetime.datetime.now().strftime("%Y%m%d-%H%M%S")
    snap = SATURNO_BACKUPS_DIR / comp_id / ts
    local_bin = Path.home() / ".local" / "bin"
    created = False

    if comp_id == "settings":
        src = SATURNO_LOCAL_DIR / "saturno-settings"
        if src.is_dir():
            _merge_tree_safe(src, snap / "saturno-settings")
            created = True
    elif comp_id == "ags":
        src = Path.home() / ".config" / "ags"
        if src.is_dir():
            _merge_tree_safe(src, snap / "ags")
            created = True
    elif comp_id == "assets":
        fdir = Path.home() / ".local" / "share" / "fonts"
        idir = Path.home() / ".local" / "share" / "icons" / "hicolor" / "scalable" / "apps"
        if fdir.is_dir():
            for f in fdir.glob("MaterialSymbols*.ttf"):
                (snap / "fonts").mkdir(parents=True, exist_ok=True)
                shutil.copy2(f, snap / "fonts" / f.name)
                os.chmod(snap / "fonts" / f.name, (snap / "fonts" / f.name).stat().st_mode | 0o200)
                created = True
        if idir.is_dir():
            for ic in ("turing-start-symbolic.svg", "turing-symbolic.svg"):
                p = idir / ic
                if p.is_file():
                    (snap / "icons").mkdir(parents=True, exist_ok=True)
                    shutil.copy2(p, snap / "icons" / ic)
                    os.chmod(snap / "icons" / ic, (snap / "icons" / ic).stat().st_mode | 0o200)
                    created = True
    elif comp_id == "widgets":
        for bname in ("turing-widgets", "turing-desktop-menu"):
            p = local_bin / bname
            if p.is_file():
                snap.mkdir(parents=True, exist_ok=True)
                shutil.copy2(p, snap / bname)
                os.chmod(snap / bname, (snap / bname).stat().st_mode | 0o200)
                created = True
    elif comp_id == "wallpapers":
        for bname in ("mpvpaper-daemon", "mpvpaper-ctl", "saturno-wall-gpu", "turing-colorgen"):
            p = local_bin / bname
            if p.is_file():
                snap.mkdir(parents=True, exist_ok=True)
                shutil.copy2(p, snap / bname)
                os.chmod(snap / bname, (snap / bname).stat().st_mode | 0o200)
                created = True
    elif comp_id == "plugins":
        pdir = SATURNO_LOCAL_DIR / "plugins"
        src_dirs = [pdir, Path("/etc/turing-plugins")]
        for so_name in ("libhyprbars.so", "libliquidglass.so", "libdockfx.so"):
            for sd in src_dirs:
                p = sd / so_name
                if p.is_file():
                    snap.mkdir(parents=True, exist_ok=True)
                    shutil.copy2(p, snap / so_name)
                    os.chmod(snap / so_name, (snap / so_name).stat().st_mode | 0o200)
                    created = True
                    break

    if not created:
        if snap.exists():
            _rmtree_force(snap)
        return None

    # Save version metadata and prune older snapshots (keep last MAX_GENERATIONS = 4)
    cur_ver = _read_saturno_component_versions().get(comp_id, read_saturno_local_version())
    (snap / ".version").write_text(cur_ver + "\n", encoding="utf-8")
    all_snaps = list_component_backups(comp_id)
    for old in all_snaps[MAX_GENERATIONS:]:
        _rmtree_force(old)
    return snap


def _spawn_detached(cmd: list[str]) -> None:
    try:
        subprocess.Popen(
            cmd,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            start_new_session=True,
        )
    except OSError:
        pass


def _reload_component(comp_id: str) -> None:
    """Reload updated Saturno component live without touching the Hyprland compositor."""
    local_bin = Path.home() / ".local" / "bin"
    if comp_id == "settings":
        subprocess.run(["pkill", "-f", "--", "--panel-daemon"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, check=False)
        sat_bin = local_bin / "saturno-settings"
        cmd = [str(sat_bin) if sat_bin.is_file() else (shutil.which("saturno-settings") or "saturno-settings"), "--panel-daemon"]
        _spawn_detached(cmd)
    elif comp_id == "ags":
        subprocess.run(["pkill", "-x", "ags"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, check=False)
        subprocess.run(["pkill", "-x", "agsv1"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, check=False)
        ags_bin = shutil.which("ags") or shutil.which("agsv1")
        if ags_bin:
            _spawn_detached([ags_bin])
    elif comp_id == "assets":
        if shutil.which("fc-cache"):
            subprocess.run(["fc-cache", "-f"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, check=False)
    elif comp_id == "widgets":
        for bname in ("turing-widgets", "turing-desktop-menu"):
            subprocess.run(["pkill", "-x", bname], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, check=False)
            bpath = local_bin / bname
            if bpath.is_file():
                _spawn_detached([str(bpath)])
    elif comp_id == "wallpapers":
        cg_bin = local_bin / "turing-colorgen"
        if cg_bin.is_file():
            subprocess.run(["pkill", "-x", "turing-colorgen"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, check=False)
            _spawn_detached([str(cg_bin), "daemon"])
        mpv_bin = local_bin / "mpvpaper-daemon"
        if mpv_bin.is_file():
            subprocess.run(["pkill", "-x", "mpvpaper-daemon"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, check=False)
            _spawn_detached([str(mpv_bin), "daemon"])
    elif comp_id == "plugins":
        plugins_dst = SATURNO_LOCAL_DIR / "plugins"
        symlink_map = {
            "libhyprbars.so": Path.home() / "hyprbars-custom" / "build" / "libhyprbars.so",
            "libliquidglass.so": Path.home() / ".config" / "ags" / "plugins" / "liquidglass" / "build" / "libliquidglass.so",
            "libdockfx.so": Path.home() / ".config" / "ags" / "plugins" / "dockfx" / "build" / "libdockfx.so",
        }
        for so_name, link_path in symlink_map.items():
            dst_so = plugins_dst / so_name
            if not dst_so.is_file():
                continue
            try:
                link_path.parent.mkdir(parents=True, exist_ok=True)
                if link_path.is_symlink() or link_path.exists():
                    link_path.unlink()
                link_path.symlink_to(dst_so)
            except OSError:
                pass


def rollback_saturno_component(comp_id: str) -> tuple[bool, str]:
    """Restore the most recent snapshot of a single Saturno component."""
    snaps = list_component_backups(comp_id)
    if not snaps:
        return (False, "No hay respaldos previos para este componente.")
    latest = snaps[0]
    local_bin = Path.home() / ".local" / "bin"
    try:
        prev_ver = (latest / ".version").read_text(encoding="utf-8").strip() if (latest / ".version").is_file() else read_saturno_local_version()
        if comp_id == "settings" and (latest / "saturno-settings").is_dir():
            dst = SATURNO_LOCAL_DIR / "saturno-settings"
            if dst.exists():
                _rmtree_force(dst)
            _merge_tree_safe(latest / "saturno-settings", dst)
        elif comp_id == "ags" and (latest / "ags").is_dir():
            ags_dst = Path.home() / ".config" / "ags"
            pos_file = ags_dst / "positions.json"
            saved_pos = pos_file.read_bytes() if pos_file.is_file() else None
            _merge_tree_safe(latest / "ags", ags_dst)
            if saved_pos is not None:
                pos_file.write_bytes(saved_pos)
        elif comp_id == "assets":
            if (latest / "fonts").is_dir():
                _merge_tree_safe(latest / "fonts", Path.home() / ".local" / "share" / "fonts")
            if (latest / "icons").is_dir():
                _merge_tree_safe(latest / "icons", Path.home() / ".local" / "share" / "icons" / "hicolor" / "scalable" / "apps")
        elif comp_id in ("widgets", "wallpapers"):
            for f in latest.iterdir():
                if f.is_file() and f.name != ".version":
                    _atomic_install_file(f, local_bin / f.name, executable=True)
        elif comp_id == "plugins":
            plugins_dst = SATURNO_LOCAL_DIR / "plugins"
            plugins_dst.mkdir(parents=True, exist_ok=True)
            for f in latest.glob("*.so"):
                _atomic_install_file(f, plugins_dst / f.name, executable=False)

        _write_saturno_component_version(comp_id, prev_ver)
        _rmtree_force(latest)
        _reload_component(comp_id)
        return (True, f"Restaurado (v{prev_ver}).")
    except Exception as exc:
        return (False, f"Error en rollback: {exc}")


def apply_saturno_component_update(comp_id: str, info: dict[str, str], reload_live: bool = True) -> tuple[bool, str]:
    """Update a single Saturno component (or 'all') with automatic pre-update backup."""
    targets = [cid for cid, _, _, _ in SATURNO_COMPONENTS] if comp_id == "all" else [comp_id]
    needs_src = any(t in ("settings", "ags", "assets") for t in targets)
    needs_bin = any(t in ("widgets", "wallpapers", "plugins") for t in targets)
    repo = get_saturno_gh_repo()
    tarball_url = info.get("tarball_url") or f"https://github.com/{repo}/archive/refs/heads/main.tar.gz"
    bin_url = info.get("bin_url") or ""
    prev_ver = info.get("local") or read_saturno_local_version()
    remote_ver = info.get("remote") or prev_ver
    headers = {"User-Agent": "Turing-Saturno-Updater/1.0"}

    if needs_bin and not bin_url:
        return (False, "El release actual en GitHub no incluye binarios adjuntos.")

    try:
        for t in targets:
            _backup_component(t)

        with tempfile.TemporaryDirectory(prefix="saturno-upd-") as tmp:
            tmp_path = Path(tmp)
            if needs_src:
                src_tar = tmp_path / "saturno-src.tar.gz"
                req = urllib.request.Request(tarball_url, headers=headers)
                with urllib.request.urlopen(req, timeout=30) as resp, open(src_tar, "wb") as out_f:
                    shutil.copyfileobj(resp, out_f)
                extract_dir = tmp_path / "src"
                extract_dir.mkdir(parents=True, exist_ok=True)
                with tarfile.open(src_tar, "r:gz") as tf:
                    try:
                        tf.extractall(extract_dir, filter="fully_trusted")
                    except TypeError:
                        tf.extractall(extract_dir)
                roots = [p for p in extract_dir.iterdir() if p.is_dir()]
                repo_root = roots[0] if roots else extract_dir

                if "settings" in targets and (repo_root / "saturno-settings" / "saturno_settings").is_dir():
                    dst = SATURNO_LOCAL_DIR / "saturno-settings"
                    if dst.exists():
                        _rmtree_force(dst)
                    _merge_tree_safe(repo_root / "saturno-settings", dst)
                    _write_saturno_component_version("settings", remote_ver)

                if "ags" in targets and (repo_root / "ags").is_dir():
                    ags_dst = Path.home() / ".config" / "ags"
                    pos_file = ags_dst / "positions.json"
                    saved_pos = pos_file.read_bytes() if pos_file.is_file() else None
                    _merge_tree_safe(repo_root / "ags", ags_dst)
                    if saved_pos is not None:
                        pos_file.write_bytes(saved_pos)
                    _write_saturno_component_version("ags", remote_ver)

                if "assets" in targets:
                    if (repo_root / "fonts").is_dir():
                        _merge_tree_safe(repo_root / "fonts", Path.home() / ".local" / "share" / "fonts")
                    if (repo_root / "icons").is_dir():
                        _merge_tree_safe(repo_root / "icons", Path.home() / ".local" / "share" / "icons" / "hicolor" / "scalable" / "apps")
                    elif (repo_root / "ags" / "assets" / "icons").is_dir():
                        icons_dst = Path.home() / ".local" / "share" / "icons" / "hicolor" / "scalable" / "apps"
                        icons_dst.mkdir(parents=True, exist_ok=True)
                        for ic in ("turing-start-symbolic.svg", "turing-symbolic.svg"):
                            src_ic = repo_root / "ags" / "assets" / "icons" / ic
                            if src_ic.is_file():
                                _atomic_install_file(src_ic, icons_dst / ic, executable=False)
                    _write_saturno_component_version("assets", remote_ver)

            if needs_bin and bin_url:
                bin_tar = tmp_path / "saturno-bin.tar.gz"
                breq = urllib.request.Request(bin_url, headers=headers)
                with urllib.request.urlopen(breq, timeout=45) as resp, open(bin_tar, "wb") as out_f:
                    shutil.copyfileobj(resp, out_f)
                bin_stage = tmp_path / "bin_stage"
                bin_stage.mkdir(parents=True, exist_ok=True)
                with tarfile.open(bin_tar, "r:gz") as tf:
                    try:
                        tf.extractall(bin_stage, filter="fully_trusted")
                    except TypeError:
                        tf.extractall(bin_stage)

                local_bin = Path.home() / ".local" / "bin"
                if "widgets" in targets:
                    for bname in ("turing-widgets", "turing-desktop-menu"):
                        f = bin_stage / bname
                        if f.is_file():
                            _atomic_install_file(f, local_bin / bname, executable=True)
                    _write_saturno_component_version("widgets", remote_ver)

                if "wallpapers" in targets:
                    for bname in ("mpvpaper-daemon", "mpvpaper-ctl", "saturno-wall-gpu", "turing-colorgen"):
                        f = bin_stage / bname
                        if f.is_file():
                            _atomic_install_file(f, local_bin / bname, executable=True)
                    _write_saturno_component_version("wallpapers", remote_ver)

                if "plugins" in targets and (bin_stage / "plugins").is_dir():
                    plugins_dst = SATURNO_LOCAL_DIR / "plugins"
                    plugins_dst.mkdir(parents=True, exist_ok=True)
                    for so_f in (bin_stage / "plugins").glob("*.so"):
                        _atomic_install_file(so_f, plugins_dst / so_f.name, executable=False)
                    _write_saturno_component_version("plugins", remote_ver)

            SATURNO_LOCAL_DIR.mkdir(parents=True, exist_ok=True)
            SATURNO_VERSION_FILE.write_text(f"{remote_ver}\n", encoding="utf-8")

        if reload_live:
            for t in targets:
                _reload_component(t)
        else:
            # Solo actualizar symlinks de plugins + caché de fuentes antes de recargar el compositor
            if "assets" in targets:
                _reload_component("assets")
            if "plugins" in targets:
                _reload_component("plugins")
        return (True, f"Actualizado a v{remote_ver}.")
    except OSError as exc:
        where = f" ({exc.filename})" if getattr(exc, "filename", None) else ""
        return (False, f"Error{where}: {exc}")
    except Exception as exc:
        return (False, f"Error: {exc}")


def read_saturno_local_version() -> str:
    try:
        if SATURNO_VERSION_FILE.is_file():
            v = SATURNO_VERSION_FILE.read_text(encoding="utf-8").strip()
            if v:
                return v.lstrip("v")
    except OSError:
        pass
    return SATURNO_DEFAULT_VERSION


def check_saturno_github_latest() -> dict[str, str]:
    """Query GitHub releases/latest (fallback to main/VERSION) for the configured Saturno repo."""
    repo = get_saturno_gh_repo()
    local_ver = read_saturno_local_version()
    headers = {"User-Agent": "Turing-Saturno-Updater/1.0", "Accept": "application/vnd.github+json"}
    api_url = f"https://api.github.com/repos/{repo}/releases/latest"
    try:
        req = urllib.request.Request(api_url, headers=headers)
        with urllib.request.urlopen(req, timeout=8) as resp:
            data = json.loads(resp.read().decode("utf-8", errors="ignore"))
        tag = str(data.get("tag_name") or "").strip().lstrip("v")
        tarball = str(data.get("tarball_url") or "")
        bin_url = ""
        for asset in data.get("assets") or []:
            name = str(asset.get("name") or "")
            if "bin" in name and name.endswith(".tar.gz"):
                bin_url = str(asset.get("browser_download_url") or "")
                break
        if tag:
            return {
                "ok": "1",
                "repo": repo,
                "local": local_ver,
                "remote": tag,
                "tarball_url": tarball or f"https://github.com/{repo}/archive/refs/tags/v{tag}.tar.gz",
                "bin_url": bin_url,
                "source": "release",
            }
    except Exception:
        pass

    # Fallback: read main/VERSION directly
    raw_url = f"https://raw.githubusercontent.com/{repo}/main/VERSION"
    try:
        req = urllib.request.Request(raw_url, headers=headers)
        with urllib.request.urlopen(req, timeout=8) as resp:
            tag = resp.read().decode("utf-8", errors="ignore").strip().lstrip("v")
        if tag:
            return {
                "ok": "1",
                "repo": repo,
                "local": local_ver,
                "remote": tag,
                "tarball_url": f"https://github.com/{repo}/archive/refs/heads/main.tar.gz",
                "bin_url": "",
                "source": "main",
            }
    except Exception as exc:
        return {"ok": "0", "repo": repo, "local": local_ver, "remote": "", "error": str(exc)}

    return {"ok": "0", "repo": repo, "local": local_ver, "remote": "", "error": "Repositorio aún sin publicar"}


def apply_saturno_update(info: dict[str, str]) -> tuple[bool, str]:
    """Download and inject the latest Saturno Desktop without compiling or sudo."""
    tarball_url = info.get("tarball_url") or f"https://github.com/{get_saturno_gh_repo()}/archive/refs/heads/main.tar.gz"
    bin_url = info.get("bin_url") or ""
    remote_ver = info.get("remote") or read_saturno_local_version()
    headers = {"User-Agent": "Turing-Saturno-Updater/1.0"}

    try:
        with tempfile.TemporaryDirectory(prefix="saturno-upd-") as tmp:
            tmp_path = Path(tmp)
            src_tar = tmp_path / "saturno-src.tar.gz"
            req = urllib.request.Request(tarball_url, headers=headers)
            with urllib.request.urlopen(req, timeout=30) as resp, open(src_tar, "wb") as out_f:
                shutil.copyfileobj(resp, out_f)

            extract_dir = tmp_path / "src"
            extract_dir.mkdir(parents=True, exist_ok=True)
            with tarfile.open(src_tar, "r:gz") as tf:
                try:
                    tf.extractall(extract_dir, filter="fully_trusted")
                except TypeError:
                    tf.extractall(extract_dir)

            roots = [p for p in extract_dir.iterdir() if p.is_dir()]
            repo_root = roots[0] if roots else extract_dir

            # 1. Inject saturno-settings Python package into ~/.local/share/saturno-desktop/
            SATURNO_LOCAL_DIR.mkdir(parents=True, exist_ok=True)
            new_settings = repo_root / "saturno-settings"
            if (new_settings / "saturno_settings").is_dir():
                dst_settings = SATURNO_LOCAL_DIR / "saturno-settings"
                if dst_settings.exists():
                    shutil.rmtree(dst_settings)
                shutil.copytree(new_settings, dst_settings, symlinks=True)

            # 2. Update ~/.config/ags while preserving user's positions.json (symlink-safe merge)
            new_ags = repo_root / "ags"
            if new_ags.is_dir():
                ags_dst = Path.home() / ".config" / "ags"
                ags_dst.mkdir(parents=True, exist_ok=True)
                saved_pos = None
                pos_file = ags_dst / "positions.json"
                if pos_file.is_file():
                    saved_pos = pos_file.read_bytes()
                for root_s, dirs_s, files_s in os.walk(new_ags):
                    rel = Path(root_s).relative_to(new_ags)
                    dst_dir = ags_dst / rel
                    dst_dir.mkdir(parents=True, exist_ok=True)
                    for fname in files_s:
                        src_f = Path(root_s) / fname
                        dst_f = dst_dir / fname
                        if dst_f.is_symlink() or dst_f.exists():
                            try:
                                dst_f.unlink()
                            except IsADirectoryError:
                                shutil.rmtree(dst_f)
                        if src_f.is_symlink():
                            dst_f.symlink_to(os.readlink(src_f))
                        else:
                            shutil.copy2(src_f, dst_f)
                if saved_pos is not None:
                    pos_file.write_bytes(saved_pos)

            # 3. Optional precompiled native binaries & Hyprland 0.52.2 plugins from GitHub Release
            if bin_url:
                bin_tar = tmp_path / "saturno-bin.tar.gz"
                breq = urllib.request.Request(bin_url, headers=headers)
                with urllib.request.urlopen(breq, timeout=45) as resp, open(bin_tar, "wb") as out_f:
                    shutil.copyfileobj(resp, out_f)
                bin_stage = tmp_path / "bin_stage"
                bin_stage.mkdir(parents=True, exist_ok=True)
                with tarfile.open(bin_tar, "r:gz") as tf:
                    try:
                        tf.extractall(bin_stage, filter="fully_trusted")
                    except TypeError:
                        tf.extractall(bin_stage)

                local_bin = Path.home() / ".local" / "bin"
                local_bin.mkdir(parents=True, exist_ok=True)
                for item in bin_stage.iterdir():
                    if item.is_file():
                        dst = local_bin / item.name
                        tmp_dst = local_bin / f".{item.name}.new"
                        shutil.copy2(item, tmp_dst)
                        tmp_dst.chmod(tmp_dst.stat().st_mode | 0o111)
                        os.replace(tmp_dst, dst)

                plugins_src = bin_stage / "plugins"
                if plugins_src.is_dir():
                    plugins_dst = SATURNO_LOCAL_DIR / "plugins"
                    plugins_dst.mkdir(parents=True, exist_ok=True)
                    symlink_map = {
                        "libhyprbars.so": Path.home() / "hyprbars-custom" / "build" / "libhyprbars.so",
                        "libliquidglass.so": Path.home() / ".config" / "ags" / "plugins" / "liquidglass" / "build" / "libliquidglass.so",
                        "libdockfx.so": Path.home() / ".config" / "ags" / "plugins" / "dockfx" / "build" / "libdockfx.so",
                    }
                    for so_file in plugins_src.glob("*.so"):
                        dst_so = plugins_dst / so_file.name
                        tmp_so = plugins_dst / f".{so_file.name}.new"
                        shutil.copy2(so_file, tmp_so)
                        os.replace(tmp_so, dst_so)
                        link_path = symlink_map.get(so_file.name)
                        if link_path is not None:
                            link_path.parent.mkdir(parents=True, exist_ok=True)
                            if link_path.is_symlink() or link_path.exists():
                                link_path.unlink()
                            link_path.symlink_to(dst_so)
                        if shutil.which("hyprctl"):
                            subprocess.run(["hyprctl", "plugin", "unload", str(dst_so)], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, check=False)
                            subprocess.run(["hyprctl", "plugin", "load", str(dst_so)], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, check=False)

            SATURNO_VERSION_FILE.write_text(f"{remote_ver}\n", encoding="utf-8")

        # 4. Hot-reload turing-widgets, mpvpaper-daemon & AGS without rebooting
        subprocess.run(["pkill", "-x", "turing-widgets"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, check=False)
        tw_bin = Path.home() / ".local" / "bin" / "turing-widgets"
        if tw_bin.is_file():
            subprocess.Popen([str(tw_bin)], start_new_session=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        mpv_bin = Path.home() / ".local" / "bin" / "mpvpaper-daemon"
        if mpv_bin.is_file():
            subprocess.run(["pkill", "-x", "mpvpaper-daemon"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, check=False)
            subprocess.Popen([str(mpv_bin), "daemon"], start_new_session=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        subprocess.run(["pkill", "-x", "ags"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, check=False)
        if shutil.which("ags"):
            subprocess.Popen(["ags"], start_new_session=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)

        return (True, f"Saturno Desktop actualizado a v{remote_ver} (plugins + daemons recargados).")
    except Exception as exc:
        return (False, f"Error actualizando Saturno: {exc}")

INPUT_LABELS: dict[str, tuple[str, str]] = {
    "nixpkgs": ("Nixpkgs (paquetes base)", "package-x-generic-symbolic"),
    "nix-cachyos-kernel": ("Kernel CachyOS (BORE)", "computer-symbolic"),
    "home-manager": ("Home Manager", "user-home-symbolic"),
    "hyprland": ("Hyprland (compositor)", "focus-windows-symbolic"),
    "ags": ("AGS v1 (interfaz)", "view-grid-symbolic"),
}

_ANSI_RE = re.compile(r"\x1b\[[0-9;?]*[a-zA-Z]")


@dataclass(frozen=True)
class UpdateStep:
    """Single command step executed inside an in-app update job."""

    label: str
    cmd: list[str]
    needs_sudo: bool = False
    optional: bool = False


def parse_flake_lock(lock_path: Path = FLAKE_LOCK_PATH) -> list[dict[str, str]]:
    """Parse root inputs from /etc/nixos/flake.lock for display and remote checks."""
    if not lock_path.exists():
        return []
    try:
        data = json.loads(lock_path.read_text(encoding="utf-8", errors="ignore"))
    except Exception:
        return []

    nodes = data.get("nodes")
    if not isinstance(nodes, dict):
        return []
    root_name = data.get("root", "root")
    root_node = nodes.get(root_name)
    if not isinstance(root_node, dict):
        return []
    root_inputs = root_node.get("inputs")
    if not isinstance(root_inputs, dict):
        return []

    items: list[dict[str, str]] = []
    for input_name, node_ref in root_inputs.items():
        node_key = node_ref if isinstance(node_ref, str) else None
        if not node_key or node_key not in nodes:
            continue
        node = nodes[node_key]
        if not isinstance(node, dict):
            continue
        locked = node.get("locked") if isinstance(node.get("locked"), dict) else {}
        original = node.get("original") if isinstance(node.get("original"), dict) else {}

        full_rev = str(locked.get("rev") or "")
        rev = full_rev[:7]
        last_mod = locked.get("lastModified")
        date_str = ""
        if isinstance(last_mod, (int, float)) and last_mod > 0:
            try:
                date_str = datetime.datetime.fromtimestamp(
                    last_mod, tz=datetime.timezone.utc
                ).strftime("%Y-%m-%d")
            except (OSError, ValueError, OverflowError):
                date_str = ""

        orig_type = str(original.get("type") or locked.get("type") or "")
        ref = str(original.get("ref") or locked.get("ref") or "")
        owner = str(locked.get("owner") or original.get("owner") or "")
        repo = str(locked.get("repo") or original.get("repo") or "")
        source = f"{owner}/{repo}" if owner and repo else (orig_type or "flake")

        label, icon = INPUT_LABELS.get(input_name, (input_name, "software-update-available-symbolic"))
        items.append(
            {
                "id": input_name,
                "label": label,
                "icon": icon,
                "type": orig_type,
                "owner": owner,
                "repo": repo,
                "source": source,
                "ref": ref,
                "rev": rev,
                "full_rev": full_rev,
                "date": date_str,
            }
        )

    order_index = {k: i for i, k in enumerate(INPUT_LABELS.keys())}
    items.sort(key=lambda x: (order_index.get(x["id"], 99), x["id"]))
    return items


def check_remote_flake_updates(inputs: list[dict[str, str]]) -> tuple[bool, list[dict[str, str]]]:
    """Check GitHub branch heads for flake inputs without mutating flake.lock.

    Returns (any_remote_succeeded, list_of_outdated_inputs).
    Pinned tags (e.g. v0.52.2) do not match refs/heads/<ref> and are skipped cleanly.
    """
    candidates = [
        item for item in inputs
        if item.get("type") == "github"
        and item.get("owner")
        and item.get("repo")
        and item.get("ref")
        and item.get("full_rev")
    ]
    if not candidates or nix_which("git") is None:
        return (False, [])

    def _probe(item: dict[str, str]) -> tuple[bool, dict[str, str] | None]:
        url = f"https://github.com/{item['owner']}/{item['repo']}.git"
        ref = f"refs/heads/{item['ref']}"
        ok, out, _ = run_cmd(["git", "ls-remote", url, ref], timeout=6.0)
        if not ok:
            return (False, None)
        line = out.strip().splitlines()[0] if out.strip() else ""
        if not line:
            # Tag or non-branch ref — intentionally not flagged as outdated
            return (True, None)
        remote_rev = line.split()[0].strip()
        if remote_rev and remote_rev != item["full_rev"]:
            updated = dict(item)
            updated["remote_rev"] = remote_rev[:7]
            return (True, updated)
        return (True, None)

    any_ok = False
    outdated: list[dict[str, str]] = []
    with concurrent.futures.ThreadPoolExecutor(max_workers=min(5, len(candidates))) as pool:
        for ok, upd in pool.map(_probe, candidates):
            if ok:
                any_ok = True
            if upd is not None:
                outdated.append(upd)
    return (any_ok, outdated)


def read_update_policy() -> dict:
    """Read local update channel ('stable' | 'rolling') and stable-flagged NixOS generation IDs."""
    default = {
        "channel": "stable",
        "stable_generations": [],
    }
    try:
        if UPDATE_POLICY_FILE.is_file():
            data = json.loads(UPDATE_POLICY_FILE.read_text(encoding="utf-8"))
            if isinstance(data, dict):
                ch = str(data.get("channel") or "stable").strip().lower()
                default["channel"] = "rolling" if ch == "rolling" else "stable"
                gens = data.get("stable_generations")
                if isinstance(gens, list):
                    default["stable_generations"] = sorted(
                        {int(g) for g in gens if isinstance(g, (int, str)) and str(g).isdigit()},
                        reverse=True,
                    )
    except Exception:
        pass
    return default


def write_update_policy(policy: dict) -> dict:
    clean = {
        "channel": "rolling" if str(policy.get("channel") or "").lower() == "rolling" else "stable",
        "stable_generations": sorted(
            {int(g) for g in (policy.get("stable_generations") or []) if str(g).isdigit()},
            reverse=True,
        ),
    }
    try:
        UPDATE_POLICY_FILE.parent.mkdir(parents=True, exist_ok=True)
        tmp = UPDATE_POLICY_FILE.with_suffix(".tmp")
        tmp.write_text(json.dumps(clean, indent=2) + "\n", encoding="utf-8")
        os.replace(tmp, UPDATE_POLICY_FILE)
    except OSError:
        pass
    return clean


def get_update_channel() -> str:
    return str(read_update_policy().get("channel", "stable"))


def set_update_channel(channel: str) -> str:
    pol = read_update_policy()
    pol["channel"] = "rolling" if channel == "rolling" else "stable"
    return str(write_update_policy(pol)["channel"])


def _sync_stable_gcroot(gen_id: int, enabled: bool) -> None:
    """Create or remove a per-user Nix GC root so stable-flagged generations are never garbage-collected."""
    root_link = STABLE_GCROOTS_DIR / f"system-gen-{gen_id}"
    if enabled:
        profile_link = NIX_PROFILES_DIR / f"system-{gen_id}-link"
        if not profile_link.exists():
            return
        try:
            STABLE_GCROOTS_DIR.mkdir(parents=True, exist_ok=True)
            target = os.path.realpath(profile_link)
            if nix_which("nix-store"):
                subprocess.run(
                    ["nix-store", "--realise", target, "--add-root", str(root_link)],
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL,
                    timeout=10.0,
                    check=False,
                )
            else:
                if root_link.is_symlink() or root_link.exists():
                    root_link.unlink()
                root_link.symlink_to(target)
        except Exception:
            pass
    else:
        try:
            if root_link.is_symlink() or root_link.exists():
                root_link.unlink()
        except OSError:
            pass


def toggle_stable_generation(gen_id: int) -> tuple[bool, list[int]]:
    """Toggle the 'Estable' flag for a NixOS generation. Returns (is_now_stable, all_stable_ids)."""
    pol = read_update_policy()
    cur = set(pol.get("stable_generations") or [])
    if gen_id in cur:
        cur.remove(gen_id)
        now_stable = False
    else:
        cur.add(gen_id)
        now_stable = True
    pol["stable_generations"] = sorted(cur, reverse=True)
    saved = write_update_policy(pol)
    _sync_stable_gcroot(gen_id, now_stable)
    return (now_stable, list(saved["stable_generations"]))


def _read_gen_kernel_version(gen_path: Path) -> str:
    try:
        klink = gen_path / "kernel"
        if klink.exists():
            real = os.path.realpath(klink)
            m = re.search(r"linux-([0-9]+\.[0-9]+\.[0-9]+[^/]*)", real)
            if m:
                return m.group(1)
    except OSError:
        pass
    return ""


def list_system_generations(profiles_dir: Path = NIX_PROFILES_DIR) -> list[dict]:
    """Return installed NixOS system generations sorted newest-first with Stable flag metadata."""
    active_gen, _ = read_system_generation(profiles_dir)
    stable_ids = set(read_update_policy().get("stable_generations") or [])
    gens: list[dict] = []
    try:
        if profiles_dir.exists():
            for entry in profiles_dir.glob("system-*-link"):
                m = re.match(r"^system-(\d+)-link$", entry.name)
                if not m:
                    continue
                gid = int(m.group(1))
                try:
                    mtime = entry.lstat().st_mtime
                    date_str = datetime.datetime.fromtimestamp(mtime).strftime("%Y-%m-%d %H:%M")
                except OSError:
                    date_str = ""
                gens.append(
                    {
                        "id": gid,
                        "path": str(entry),
                        "date": date_str,
                        "kernel": _read_gen_kernel_version(entry),
                        "is_active": (gid == active_gen),
                        "is_stable": (gid in stable_ids),
                    }
                )
    except OSError:
        pass
    gens.sort(key=lambda g: g["id"], reverse=True)
    return gens


def build_prune_generations_step(max_keep: int = MAX_GENERATIONS) -> UpdateStep:
    """Keep at most max_keep recent generations (counting active as #1) plus all Stable-flagged generations."""
    pol = read_update_policy()
    stable_ids = set(pol.get("stable_generations") or [])
    gens = list_system_generations()
    recent_kept = 0
    to_delete: list[str] = []
    for g in gens:
        if g["is_active"]:
            recent_kept += 1
            continue
        if g["is_stable"] or g["id"] in stable_ids:
            continue
        if recent_kept < max_keep:
            recent_kept += 1
        else:
            to_delete.append(str(g["id"]))

    nix_env_bin = nix_which("nix-env") or "/run/current-system/sw/bin/nix-env"
    nix_gc_bin = nix_which("nix-collect-garbage") or "/run/current-system/sw/bin/nix-collect-garbage"

    if to_delete:
        ids_str = " ".join(to_delete)
        script = (
            f"{nix_env_bin} --profile /nix/var/nix/profiles/system --delete-generations {ids_str} && "
            f"{nix_gc_bin} && "
            "(/run/current-system/bin/switch-to-configuration boot || true)"
        )
    else:
        # Dynamic fallback (used when chained right after a nixos-rebuild switch that creates a new generation)
        script = (
            f"KEEP_STABLE=' {' '.join(str(x) for x in sorted(stable_ids))} '; "
            "ACTIVE=$(readlink /nix/var/nix/profiles/system 2>/dev/null | sed -n 's/.*system-\\([0-9]*\\)-link/\\1/p'); "
            "DEL=''; CNT=0; [ -n \"$ACTIVE\" ] && CNT=1; "
            "for p in $(ls -1 /nix/var/nix/profiles/system-*-link 2>/dev/null | sed -n 's/.*system-\\([0-9]*\\)-link/\\1/p' | sort -rn); do "
            "  if [ \"$p\" = \"$ACTIVE\" ] || echo \"$KEEP_STABLE\" | grep -q \" $p \"; then continue; fi; "
            f"  if [ \"$CNT\" -lt {max_keep} ]; then CNT=$((CNT+1)); else DEL=\"$DEL $p\"; fi; "
            "done; "
            f"if [ -n \"$DEL\" ]; then {nix_env_bin} --profile /nix/var/nix/profiles/system --delete-generations $DEL; fi; "
            f"{nix_gc_bin}; "
            "(/run/current-system/bin/switch-to-configuration boot || true)"
        )

    return UpdateStep(
        f"Conservando máx. {max_keep} generaciones (+ Estables)",
        ["bash", "-c", script],
        needs_sudo=True,
    )


def _sha256_file(path: Path) -> str:
    try:
        return hashlib.sha256(path.read_bytes()).hexdigest()
    except OSError:
        return ""


def check_authorized_stable_channel() -> dict:
    """Check GitHub authorized Stable channel manifest (channel/stable.json) without modifying local state."""
    repo = get_saturno_gh_repo()
    local_sha = _sha256_file(FLAKE_LOCK_PATH)
    manifest_url = f"https://raw.githubusercontent.com/{repo}/main/channel/stable.json"
    lock_url = f"https://raw.githubusercontent.com/{repo}/main/channel/flake.lock"
    headers = {"User-Agent": "SaturnoSettings/1.0"}
    try:
        req = urllib.request.Request(manifest_url, headers=headers)
        with urllib.request.urlopen(req, timeout=8) as resp:
            data = json.loads(resp.read().decode("utf-8", errors="ignore"))
        if not isinstance(data, dict):
            return {"ok": False, "authorized": False, "has_update": False, "local_sha": local_sha}
        remote_sha = str(data.get("flake_lock_sha256") or "").strip().lower()
        auth_id = str(data.get("authorized_id") or "").strip()
        label = str(data.get("label") or auth_id or "Actualización estable").strip()
        date_str = str(data.get("date") or "").strip()
        notes = str(data.get("notes") or "").strip()
        has_update = bool(remote_sha and local_sha and remote_sha != local_sha.lower())
        return {
            "ok": True,
            "authorized": True,
            "has_update": has_update,
            "id": auth_id,
            "label": label,
            "date": date_str,
            "notes": notes,
            "lock_url": lock_url,
            "lock_sha256": remote_sha,
            "local_sha": local_sha,
        }
    except Exception:
        # Sin autorización publicada aún en GitHub -> mantener congelado en Estable
        return {
            "ok": True,
            "authorized": False,
            "has_update": False,
            "id": "",
            "label": "",
            "date": "",
            "notes": "",
            "lock_url": lock_url,
            "lock_sha256": "",
            "local_sha": local_sha,
        }


def build_apply_authorized_stable_steps(chan_info: dict) -> list[UpdateStep]:
    """Download authorized channel/flake.lock from GitHub, verify SHA-256, rebuild, and prune (>4)."""
    lock_url = str(chan_info.get("lock_url") or "")
    expected_sha = str(chan_info.get("lock_sha256") or "").strip().lower()
    py_fetch = (
        "import hashlib, os, urllib.request, sys; "
        f"url={lock_url!r}; exp={expected_sha!r}; dst={str(FLAKE_LOCK_PATH)!r}; "
        "req=urllib.request.Request(url, headers={'User-Agent':'SaturnoSettings/1.0'}); "
        "data=urllib.request.urlopen(req, timeout=20).read(); "
        "got=hashlib.sha256(data).hexdigest().lower(); "
        "assert not exp or got==exp, f'SHA256 mismatch: {got} != {exp}'; "
        "tmp=dst+'.saturno.tmp'; open(tmp,'wb').write(data); os.replace(tmp, dst); "
        "print(f'flake.lock autorizado verificado ({got[:12]})')"
    )
    return [
        UpdateStep(
            "Descargando flake.lock autorizado",
            ["python3", "-c", py_fetch],
            needs_sudo=True,
        ),
        UpdateStep(
            "Aplicando generación estable autorizada",
            ["nixos-rebuild", "switch", "--flake", FLAKE_TARGET],
            needs_sudo=True,
        ),
        build_prune_generations_step(MAX_GENERATIONS),
    ]


def read_system_generation(profiles_dir: Path = NIX_PROFILES_DIR) -> tuple[int | None, int]:
    """Return (active_generation_number, total_generations_count)."""
    active_gen: int | None = None
    system_link = profiles_dir / "system"
    try:
        if system_link.is_symlink():
            target = os.readlink(system_link)
            m = re.search(r"system-(\d+)-link", target)
            if m:
                active_gen = int(m.group(1))
    except OSError:
        pass

    total = 0
    try:
        if profiles_dir.exists():
            total = sum(1 for _ in profiles_dir.glob("system-*-link"))
    except OSError:
        pass

    return active_gen, total


def needs_reboot_for_kernel() -> bool:
    """Return True if a newly switched generation has a different kernel than booted."""
    booted = Path("/run/booted-system/kernel")
    current = Path("/run/current-system/kernel")
    try:
        if booted.exists() and current.exists():
            return os.path.realpath(booted) != os.path.realpath(current)
    except OSError:
        pass
    return False


def read_root_disk_usage() -> tuple[float, float, float]:
    """Return (used_gb, free_gb, total_gb) for the root filesystem."""
    try:
        usage = shutil.disk_usage("/")
        gib = 1024 ** 3
        return (usage.used / gib, usage.free / gib, usage.total / gib)
    except OSError:
        return (0.0, 0.0, 0.0)


def _has_cached_sudo() -> bool:
    """Return True if sudo works without a password in the same detached session context as _execute_job."""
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


def _verify_sudo_password(password: str) -> bool:
    """Validate sudo password securely via stdin without touching disk or argv."""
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


class UpdatesModule(SettingsModule):
    meta = ModuleMeta(
        id="updates",
        title="Actualizaciones",
        subtitle_default="Sistema, kernel, Saturno y apps",
        icon_name="software-update-available-symbolic",
        badge_style="primary",
        aliases=("update", "updates", "actualizaciones", "actualizar", "upgrade", "nixos", "flatpak", "kernel"),
        section="sistema",
        order=10,
    )

    def __init__(self) -> None:
        super().__init__()
        self._page: Adw.PreferencesPage | None = None
        self._checking: bool = False
        self._busy: bool = False
        self._cancel_requested: bool = False
        self._active_proc: subprocess.Popen | None = None
        self._proc_lock = threading.Lock()
        self._pulse_source_id: int | None = None

        self._status_group: Adw.PreferencesGroup | None = None
        self._status_row: Adw.ActionRow | None = None
        self._check_btn: Gtk.Button | None = None
        self._sys_upd_btn: Gtk.Button | None = None
        self._kern_upd_btn: Gtk.Button | None = None
        self._rolling_switch: Adw.SwitchRow | None = None
        self._rolling_guard: bool = False
        self._stable_channel_info: dict = {}
        self._system_row: Adw.ActionRow | None = None
        self._reboot_row: Adw.ActionRow | None = None

        # Dynamic rows revealed directly under status_row only when updates exist
        self._available_rows: list[Gtk.Widget] = []
        self._available_buttons: list[Gtk.Button] = []

        self._gens_group: Adw.PreferencesGroup | None = None
        self._gen_rows: list[Gtk.Widget] = []
        self._gen_buttons: list[Gtk.Button] = []
        self._disk_row: Adw.ActionRow | None = None
        self._inputs_group: Adw.PreferencesGroup | None = None
        self._input_rows: list[Gtk.Widget] = []

        # Inline progress & live log widgets (zero terminal)
        self._progress_group: Adw.PreferencesGroup | None = None
        self._progress_row: Adw.ActionRow | None = None
        self._progress_spinner: Adw.Spinner | None = None
        self._progress_bar: Gtk.ProgressBar | None = None
        self._cancel_btn: Gtk.Button | None = None
        self._log_expander: Adw.ExpanderRow | None = None
        self._log_buffer: Gtk.TextBuffer | None = None
        self._log_view: Gtk.TextView | None = None

        self._static_action_buttons: list[Gtk.Button] = []
        self._summary: str = self.meta.subtitle_default
        # In-RAM sudo auth cache (5 min TTL) so deleting multiple generations asks password only once
        self._sudo_cache: tuple[float, str] | None = None

    def get_live_summary(self) -> str:
        return self._summary

    def get_search_entries(self) -> list[SearchEntry]:
        return [
            SearchEntry(
                self.meta.id,
                "Buscar actualizaciones del sistema",
                "Comprobar NixOS Flake, kernel y apps Flatpak",
                ("actualizaciones", "actualizar", "update", "upgrade", "nixos", "flake", "kernel", "flatpak"),
                "software-update-available-symbolic",
            ),
            SearchEntry(
                self.meta.id,
                "Generaciones, limpieza y rollback de NixOS",
                "Liberar espacio en /nix/store o volver a la generación anterior",
                ("rollback", "generaciones", "limpiar", "garbage", "espacio", "nix"),
                "edit-undo-symbolic",
            ),
        ]

    def build_page(self) -> Adw.PreferencesPage:
        page = Adw.PreferencesPage(title=self.meta.title, icon_name=self.meta.icon_name)
        self._page = page
        self._static_action_buttons = []
        self._available_rows = []
        self._available_buttons = []

        # 0. Inline progress banner (visible during/after an update job)
        self._progress_group = Adw.PreferencesGroup(title="Progreso de la actualización")
        self._progress_row = Adw.ActionRow(title="Preparando...", subtitle="Iniciando tarea")
        self._progress_spinner = Adw.Spinner()
        self._progress_row.add_prefix(self._progress_spinner)

        self._cancel_btn = Gtk.Button(label="Cancelar", valign=Gtk.Align.CENTER)
        self._cancel_btn.add_css_class("destructive-action")
        self._cancel_btn.add_css_class("pill")
        self._cancel_btn.connect("clicked", lambda *_: self._cancel_current_job())
        self._progress_row.add_suffix(self._cancel_btn)
        self._progress_group.add(self._progress_row)

        bar_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6)
        bar_box.set_margin_top(6)
        bar_box.set_margin_bottom(6)
        bar_box.set_margin_start(12)
        bar_box.set_margin_end(12)
        self._progress_bar = Gtk.ProgressBar()
        self._progress_bar.set_pulse_step(0.08)
        bar_box.append(self._progress_bar)
        bar_row = Adw.PreferencesRow(activatable=False, focusable=False)
        bar_row.set_child(bar_box)
        self._progress_group.add(bar_row)

        self._log_expander = Adw.ExpanderRow(
            title="Detalles de la operación",
            subtitle="Registro en vivo sin abrir terminal",
        )
        self._log_expander.add_prefix(Gtk.Image.new_from_icon_name("utilities-terminal-symbolic"))
        self._log_buffer = Gtk.TextBuffer()
        self._log_view = Gtk.TextView(buffer=self._log_buffer)
        self._log_view.set_editable(False)
        self._log_view.set_cursor_visible(False)
        self._log_view.set_monospace(True)
        self._log_view.set_wrap_mode(Gtk.WrapMode.WORD_CHAR)
        self._log_view.set_margin_top(8)
        self._log_view.set_margin_bottom(8)
        self._log_view.set_margin_start(10)
        self._log_view.set_margin_end(10)

        log_scroll = Gtk.ScrolledWindow()
        log_scroll.set_min_content_height(160)
        log_scroll.set_max_content_height(260)
        log_scroll.set_vexpand(True)
        log_scroll.set_child(self._log_view)
        log_holder = Adw.PreferencesRow(activatable=False, focusable=False)
        log_holder.set_child(log_scroll)
        self._log_expander.add_row(log_holder)
        self._progress_group.add(self._log_expander)

        self._progress_group.set_visible(False)
        page.add(self._progress_group)

        # 1. Sistema (Turing Linux + Kernel + Aplicaciones del sistema)
        self._status_group = Adw.PreferencesGroup(title="Sistema")

        self._status_row = Adw.ActionRow(
            title="Comprobando...",
            subtitle="Turing Linux · NixOS",
        )
        self._status_row.add_prefix(_make_logo_image("turing-linux.svg", "software-update-available-symbolic", 26))
        sys_btns = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8, valign=Gtk.Align.CENTER)
        self._check_btn = Gtk.Button(label="Buscar")
        self._check_btn.add_css_class("pill")
        self._check_btn.connect("clicked", lambda *_: self.refresh(check_remote=True))

        sys_upd_btn = Gtk.Button(label="Actualizar")
        sys_upd_btn.add_css_class("suggested-action")
        sys_upd_btn.add_css_class("pill")
        sys_upd_btn.connect("clicked", lambda *_: self._on_system_update_clicked())
        self._sys_upd_btn = sys_upd_btn
        self._static_action_buttons.append(sys_upd_btn)
        sys_btns.append(self._check_btn)
        sys_btns.append(sys_upd_btn)
        self._status_row.add_suffix(sys_btns)
        self._status_group.add(self._status_row)

        is_rolling = get_update_channel() == "rolling"
        self._rolling_switch = Adw.SwitchRow(
            title="Rolling / Experimental",
            subtitle=(
                "Activo · Actualiza directo desde Nixpkgs y kernel upstream"
                if is_rolling
                else "Congelado · Solo actualiza con autorización en GitHub"
            ),
        )
        self._rolling_switch.add_prefix(Gtk.Image.new_from_icon_name("preferences-system-symbolic"))
        self._rolling_guard = True
        self._rolling_switch.set_active(is_rolling)
        self._rolling_guard = False
        self._rolling_switch.connect("notify::active", self._on_rolling_toggled)
        self._status_group.add(self._rolling_switch)

        self._system_row = Adw.ActionRow(
            title=f"Kernel · Linux {platform.release()}",
            subtitle="CachyOS BORE",
        )
        self._system_row.add_prefix(Gtk.Image.new_from_icon_name("computer-symbolic"))
        kern_upd_btn = Gtk.Button(label="Actualizar", valign=Gtk.Align.CENTER)
        kern_upd_btn.add_css_class("pill")
        kern_upd_btn.set_sensitive(is_rolling)
        kern_upd_btn.connect("clicked", lambda *_: self._confirm_action(
            heading="¿Actualizar kernel?",
            body="Actualiza nix-cachyos-kernel y aplica la generación. Requiere reinicio.",
            confirm_label="Actualizar",
            destructive=False,
            on_confirm=lambda: self._start_job(
                "Actualizando kernel",
                [
                    UpdateStep(
                        "Actualizando nix-cachyos-kernel",
                        ["nix", "flake", "update", "nix-cachyos-kernel", "--flake", str(FLAKE_DIR)],
                        needs_sudo=True,
                    ),
                    UpdateStep(
                        "Aplicando kernel",
                        ["nixos-rebuild", "switch", "--flake", FLAKE_TARGET],
                        needs_sudo=True,
                    ),
                    build_prune_generations_step(MAX_GENERATIONS),
                ],
            ),
        ))
        self._kern_upd_btn = kern_upd_btn
        self._static_action_buttons.append(kern_upd_btn)
        self._system_row.add_suffix(kern_upd_btn)
        self._status_group.add(self._system_row)

        self._reboot_row = Adw.ActionRow(
            title="Reinicio pendiente",
            subtitle="Nuevo kernel listo",
        )
        self._reboot_row.add_prefix(Gtk.Image.new_from_icon_name("system-reboot-symbolic"))
        reboot_btn = Gtk.Button(label="Reiniciar", valign=Gtk.Align.CENTER)
        reboot_btn.add_css_class("suggested-action")
        reboot_btn.add_css_class("pill")
        reboot_btn.connect("clicked", lambda *_: self._confirm_and_reboot())
        self._reboot_row.add_suffix(reboot_btn)
        self._reboot_row.set_visible(False)
        self._static_action_buttons.append(reboot_btn)
        self._status_group.add(self._reboot_row)
        page.add(self._status_group)

        # 2. Saturno Desktop (componentes independientes con Rollback propio)
        sat_group = Adw.PreferencesGroup(title="Saturno · Hyprland 0.52.2")
        self._saturno_latest_info: dict[str, str] = {}
        self._saturno_row = Adw.ActionRow(
            title=f"Saturno Desktop v{read_saturno_local_version()}",
            subtitle="Comprobando...",
        )
        self._saturno_row.add_prefix(_make_logo_image("saturno.svg", "view-grid-symbolic", 24))

        sat_btns = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8, valign=Gtk.Align.CENTER)
        self._saturno_check_btn = Gtk.Button(label="Buscar")
        self._saturno_check_btn.add_css_class("pill")
        self._saturno_check_btn.connect("clicked", lambda *_: self._check_saturno_async())

        self._saturno_update_btn = Gtk.Button(label="Actualizar todo")
        self._saturno_update_btn.add_css_class("suggested-action")
        self._saturno_update_btn.add_css_class("pill")
        self._saturno_update_btn.set_sensitive(False)
        self._saturno_update_btn.connect("clicked", lambda *_: self._run_saturno_component_async("all"))

        sat_btns.append(self._saturno_check_btn)
        sat_btns.append(self._saturno_update_btn)
        self._saturno_row.add_suffix(sat_btns)
        sat_group.add(self._saturno_row)

        # Fuente personalizable de Saturno (permite usar tu propio fork/repositorio en GitHub)
        cur_repo = get_saturno_gh_repo()
        self._saturno_repo_row = Adw.ActionRow(
            title="Repositorio de Saturno",
            subtitle=f"{cur_repo} · Oficial" if cur_repo == SATURNO_DEFAULT_GH_REPO else f"{cur_repo} · Personalizado",
        )
        self._saturno_repo_row.add_prefix(Gtk.Image.new_from_icon_name("folder-remote-symbolic"))
        repo_btn = Gtk.Button(label="Cambiar", valign=Gtk.Align.CENTER)
        repo_btn.add_css_class("pill")
        repo_btn.connect("clicked", lambda *_: self._prompt_saturno_repo())
        self._saturno_repo_row.add_suffix(repo_btn)
        sat_group.add(self._saturno_repo_row)

        self._saturno_comp_rows: dict[str, Adw.ActionRow] = {}
        self._saturno_comp_upd_btns: dict[str, Gtk.Button] = {}
        self._saturno_comp_rb_btns: dict[str, Gtk.Button] = {}

        for cid, cname, cdesc, cicon in SATURNO_COMPONENTS:
            crow = Adw.ActionRow(title=cname, subtitle=cdesc)
            crow.add_prefix(Gtk.Image.new_from_icon_name(cicon))
            cbox = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=6, valign=Gtk.Align.CENTER)

            cupd = Gtk.Button(label="Actualizar")
            cupd.add_css_class("pill")
            cupd.set_sensitive(False)
            cupd.connect("clicked", lambda *_a, comp=cid: self._run_saturno_component_async(comp))

            crb = Gtk.Button(label="Rollback")
            crb.add_css_class("pill")
            crb.set_sensitive(bool(list_component_backups(cid)))
            crb.connect("clicked", lambda *_a, comp=cid, lbl=cname: self._confirm_saturno_rollback(comp, lbl))

            cbox.append(cupd)
            cbox.append(crb)
            crow.add_suffix(cbox)
            sat_group.add(crow)
            self._saturno_comp_rows[cid] = crow
            self._saturno_comp_upd_btns[cid] = cupd
            self._saturno_comp_rb_btns[cid] = crb

        self._refresh_saturno_component_rows()
        page.add(sat_group)

        # 3. Aplicaciones (sección separada con logos reales)
        self._apps_group = Adw.PreferencesGroup(title="Aplicaciones")
        self._apps_hdr_row = Adw.ActionRow(
            title="Aplicaciones instaladas",
            subtitle="Detectando...",
        )
        self._apps_hdr_row.add_prefix(Gtk.Image.new_from_icon_name("view-app-grid-symbolic"))
        apps_upd_btn = Gtk.Button(label="Actualizar Flatpak", valign=Gtk.Align.CENTER)
        apps_upd_btn.add_css_class("pill")
        apps_upd_btn.connect("clicked", lambda *_: self._start_job(
            "Actualizando aplicaciones Flatpak",
            [
                UpdateStep(
                    "Actualizando Flatpak",
                    ["flatpak", "update", "-y", "--noninteractive"],
                    needs_sudo=False,
                ),
            ],
        ))
        self._static_action_buttons.append(apps_upd_btn)
        self._apps_hdr_row.add_suffix(apps_upd_btn)
        self._apps_group.add(self._apps_hdr_row)
        self._sys_app_rows: list[Gtk.Widget] = []
        page.add(self._apps_group)

        # 4. Generaciones del sistema (máx. 4 + protección Estable + rollback directo)
        self._gens_group = Adw.PreferencesGroup(
            title="Generaciones del sistema",
            description=f"Máximo {MAX_GENERATIONS} generaciones · Las marcadas como Estable quedan protegidas",
        )
        self._gen_rows = []
        self._gen_buttons = []
        page.add(self._gens_group)

        # 5. Flake
        self._inputs_group = Adw.PreferencesGroup(title="Flake")
        page.add(self._inputs_group)

        # 6. Mantenimiento
        maint_group = Adw.PreferencesGroup(title="Mantenimiento")

        self._disk_row = Adw.ActionRow(
            title="Almacenamiento (/)",
            subtitle="Calculando...",
        )
        self._disk_row.add_prefix(Gtk.Image.new_from_icon_name("drive-harddisk-symbolic"))
        gc_btn = Gtk.Button(label=f"Limpiar (>{MAX_GENERATIONS} gen)", valign=Gtk.Align.CENTER)
        gc_btn.add_css_class("pill")
        gc_btn.connect("clicked", lambda *_: self._start_job(
            f"Limpiando generaciones (>{MAX_GENERATIONS})",
            [build_prune_generations_step(MAX_GENERATIONS)],
        ))
        self._disk_row.add_suffix(gc_btn)
        self._static_action_buttons.append(gc_btn)
        maint_group.add(self._disk_row)
        page.add(maint_group)

        self._check_saturno_async()
        self.refresh(check_remote=True)
        return page

    def _prompt_saturno_repo(self) -> None:
        parent = self._get_parent_window()
        cur_repo = get_saturno_gh_repo()
        dialog = Adw.AlertDialog(
            heading="Repositorio de Saturno",
            body="Introduce un repositorio de GitHub (usuario/repo o URL) para usar tu propio fork o pack personalizado.",
        )
        dialog.add_response("reset", "Oficial")
        dialog.add_response("cancel", "Cancelar")
        dialog.add_response("save", "Guardar")
        dialog.set_default_response("save")
        dialog.set_response_appearance("save", Adw.ResponseAppearance.SUGGESTED)

        entry = Gtk.Entry(text=cur_repo, placeholder_text="usuario/saturno-desktop")
        dialog.set_extra_child(entry)
        entry.connect("activate", lambda *_: dialog.response("save"))

        def _on_resp(_d, resp: str) -> None:
            if resp == "reset":
                new_repo = set_saturno_gh_repo(SATURNO_DEFAULT_GH_REPO)
            elif resp == "save":
                norm = normalize_github_repo(entry.get_text())
                if not norm:
                    if self._saturno_repo_row is not None:
                        self._saturno_repo_row.set_subtitle("Formato inválido — usa usuario/repositorio")
                    return
                new_repo = set_saturno_gh_repo(norm)
            else:
                return
            if self._saturno_repo_row is not None:
                tag = "Oficial" if new_repo == SATURNO_DEFAULT_GH_REPO else "Personalizado"
                self._saturno_repo_row.set_subtitle(f"{new_repo} · {tag}")
            self._check_saturno_async()

        dialog.connect("response", _on_resp)
        dialog.present(parent)

    def _refresh_saturno_component_rows(self) -> None:
        vers = _read_saturno_component_versions()
        remote_v = self._saturno_latest_info.get("remote") or ""
        ok_remote = self._saturno_latest_info.get("ok") == "1" and bool(remote_v)
        for cid, _cname, cdesc, _cicon in SATURNO_COMPONENTS:
            cur = vers.get(cid, read_saturno_local_version())
            snaps = len(list_component_backups(cid))
            snap_txt = f" · {snaps} respaldo{'s' if snaps != 1 else ''}" if snaps else ""
            row = self._saturno_comp_rows.get(cid)
            if row is not None:
                row.set_subtitle(f"{cdesc} · v{cur}{snap_txt}")
            ubtn = self._saturno_comp_upd_btns.get(cid)
            if ubtn is not None:
                ubtn.set_sensitive(ok_remote)
                ubtn.set_label(f"v{remote_v}" if (ok_remote and remote_v != cur) else "Actualizar")
            rbtn = self._saturno_comp_rb_btns.get(cid)
            if rbtn is not None:
                rbtn.set_sensitive(snaps > 0)

    def _check_saturno_async(self) -> None:
        if self._saturno_row is not None:
            self._saturno_row.set_subtitle("Consultando GitHub...")
        if self._saturno_check_btn is not None:
            self._saturno_check_btn.set_sensitive(False)

        def _done(res: dict[str, str] | None, _err: Exception | None) -> None:
            if self._saturno_check_btn is not None:
                self._saturno_check_btn.set_sensitive(True)
            info = res or {"ok": "0", "local": read_saturno_local_version(), "remote": ""}
            self._saturno_latest_info = info
            local_v = info.get("local") or read_saturno_local_version()
            if info.get("ok") == "1" and info.get("remote"):
                rem_v = info["remote"]
                if self._saturno_row is not None:
                    self._saturno_row.set_title(f"Saturno Desktop v{local_v}")
                    if rem_v != local_v:
                        suffix = " · Recarga compositor" if is_major_saturno_update(local_v, rem_v) else ""
                        self._saturno_row.set_subtitle(f"Disponible v{rem_v}{suffix}")
                    else:
                        self._saturno_row.set_subtitle(f"Al día (v{rem_v})")
                if self._saturno_update_btn is not None:
                    self._saturno_update_btn.set_sensitive(True)
                    self._saturno_update_btn.set_label(
                        f"Actualizar todo (v{rem_v})" if rem_v != local_v else "Reinstalar todo"
                    )
            else:
                if self._saturno_row is not None:
                    self._saturno_row.set_subtitle("Sin conexión o repositorio no disponible")
                if self._saturno_update_btn is not None:
                    self._saturno_update_btn.set_sensitive(False)
            self._refresh_saturno_component_rows()

        run_bg_async(check_saturno_github_latest, _done)

    def _set_saturno_buttons_sensitive(self, enabled: bool) -> None:
        if self._saturno_check_btn is not None:
            self._saturno_check_btn.set_sensitive(enabled)
        if self._saturno_update_btn is not None:
            self._saturno_update_btn.set_sensitive(enabled)
        for btn in self._saturno_comp_upd_btns.values():
            btn.set_sensitive(enabled)
        for cid, btn in self._saturno_comp_rb_btns.items():
            btn.set_sensitive(enabled and bool(list_component_backups(cid)))

    def _run_saturno_component_async(self, comp_id: str) -> None:
        info = dict(self._saturno_latest_info)
        local_v = info.get("local") or read_saturno_local_version()
        rem_v = info.get("remote") or local_v
        needs_compositor_reload = (
            comp_id in ("all", "plugins") and is_major_saturno_update(local_v, rem_v)
        )

        if needs_compositor_reload:
            self._confirm_action(
                heading=f"Actualización mayor a v{rem_v}",
                body="Al terminar se recargará el compositor (Hyprland) para aplicar los cambios completos. Guarda tu trabajo antes de continuar.",
                confirm_label="Actualizar y recargar",
                destructive=False,
                on_confirm=lambda: self._execute_saturno_component_async(comp_id, info, reload_compositor=True),
            )
            return

        self._execute_saturno_component_async(comp_id, info, reload_compositor=False)

    def _execute_saturno_component_async(
        self,
        comp_id: str,
        info: dict[str, str],
        reload_compositor: bool = False,
    ) -> None:
        self._set_saturno_buttons_sensitive(False)
        target_row = self._saturno_row if comp_id == "all" else self._saturno_comp_rows.get(comp_id)
        if target_row is not None:
            target_row.set_subtitle("Respaldando y actualizando...")

        def _done(res: tuple[bool, str] | None, err: Exception | None) -> None:
            ok, msg = res if res else (False, str(err or "Error desconocido"))
            if ok and reload_compositor and (nix_which("hyprctl") or shutil.which("hyprctl")):
                if target_row is not None:
                    target_row.set_subtitle(f"{msg} Recargando compositor...")

                def _trigger_compositor_reload() -> bool:
                    hyprctl_bin = nix_which("hyprctl") or shutil.which("hyprctl") or "hyprctl"
                    _spawn_detached([hyprctl_bin, "dispatch", "exit"])
                    return False

                GLib.timeout_add(1200, _trigger_compositor_reload)
                return

            self._set_saturno_buttons_sensitive(True)
            self._refresh_saturno_component_rows()
            if target_row is not None:
                target_row.set_subtitle(msg)
            if ok and comp_id == "all":
                self._check_saturno_async()

        run_bg_async(
            lambda: apply_saturno_component_update(comp_id, info, reload_live=not reload_compositor),
            _done,
        )

    def _confirm_saturno_rollback(self, comp_id: str, label: str) -> None:
        self._confirm_action(
            heading=f"¿Revertir {label}?",
            body=f"Se restaurará el respaldo anterior de {label} sin modificar el resto de Saturno ni NixOS.",
            confirm_label="Revertir",
            destructive=True,
            on_confirm=lambda: self._run_saturno_rollback_async(comp_id),
        )

    def _run_saturno_rollback_async(self, comp_id: str) -> None:
        self._set_saturno_buttons_sensitive(False)
        row = self._saturno_comp_rows.get(comp_id)
        if row is not None:
            row.set_subtitle("Restaurando respaldo...")

        def _done(res: tuple[bool, str] | None, err: Exception | None) -> None:
            ok, msg = res if res else (False, str(err or "Error"))
            self._set_saturno_buttons_sensitive(True)
            self._refresh_saturno_component_rows()
            if row is not None:
                row.set_subtitle(msg)

        run_bg_async(lambda: rollback_saturno_component(comp_id), _done)

    # ── Native Adwaita dialogs & in-app execution ─────────────────────────

    def _get_parent_window(self) -> Gtk.Widget | None:
        if self._page is None:
            return None
        return self._page.get_root()

    def _confirm_action(
        self,
        heading: str,
        body: str,
        confirm_label: str,
        on_confirm: Callable[[], None],
        destructive: bool = False,
    ) -> None:
        parent = self._get_parent_window()
        dialog = Adw.AlertDialog(heading=heading, body=body)
        dialog.add_response("cancel", "Cancelar")
        dialog.add_response("confirm", confirm_label)
        dialog.set_default_response("cancel")
        dialog.set_close_response("cancel")
        if destructive:
            dialog.set_response_appearance("confirm", Adw.ResponseAppearance.DESTRUCTIVE)
        else:
            dialog.set_response_appearance("confirm", Adw.ResponseAppearance.SUGGESTED)

        fired = {"done": False}

        def _on_response(_dlg, response: str) -> None:
            if response == "confirm" and not fired["done"]:
                fired["done"] = True
                # Defer 120ms so Adw.AlertDialog finishes dismissing before any chained dialog opens
                GLib.timeout_add(120, lambda: (on_confirm(), False)[1])

        dialog.connect("response", _on_response)
        dialog.present(parent)

    def _confirm_and_reboot(self) -> None:
        self._confirm_action(
            heading="¿Reiniciar el equipo ahora?",
            body="Se reiniciará el sistema para arrancar con el nuevo kernel instalado.",
            confirm_label="Reiniciar",
            destructive=False,
            on_confirm=lambda: run_bg_async(
                lambda: run_cmd(["systemctl", "reboot"], timeout=5.0),
                lambda res, err: None,
            ),
        )

    def _prompt_sudo_password(
        self,
        job_title: str,
        on_authenticated: Callable[[str], None],
        error_msg: str | None = None,
    ) -> None:
        parent = self._get_parent_window()
        body = (
            f"{error_msg}\n\nOperación: {job_title}"
            if error_msg
            else f"Introduce tu contraseña para iniciar: {job_title}"
        )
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

        def _handle_password(password: str) -> None:
            if not password:
                GLib.timeout_add(
                    120,
                    lambda: (
                        self._prompt_sudo_password(job_title, on_authenticated, "Introduce tu contraseña para continuar."),
                        False,
                    )[1],
                )
                return

            def _after_verify(ok: bool | None, _e: Exception | None) -> None:
                if ok:
                    self._sudo_cache = (GLib.get_monotonic_time() / 1_000_000.0, password)
                    on_authenticated(password)
                else:
                    self._sudo_cache = None
                    self._prompt_sudo_password(job_title, on_authenticated, "Contraseña incorrecta. Intenta de nuevo.")

            run_bg_async(lambda: _verify_sudo_password(password), _after_verify)

        def _trigger_enter(*_args) -> None:
            if fired["done"]:
                return
            fired["done"] = True
            pw = entry.get_text()
            dialog.force_close()
            GLib.timeout_add(120, lambda p=pw: (_handle_password(p), False)[1])

        def _on_response(_dlg, response: str) -> None:
            if response == "auth" and not fired["done"]:
                fired["done"] = True
                pw = entry.get_text()
                GLib.timeout_add(120, lambda p=pw: (_handle_password(p), False)[1])

        entry.connect("activate", _trigger_enter)
        dialog.connect("response", _on_response)
        dialog.present(parent)
        entry.grab_focus()

    def _on_rolling_toggled(self, switch_row: Adw.SwitchRow, _pspec: object) -> None:
        if self._rolling_guard:
            return
        is_rolling = bool(switch_row.get_active())
        set_update_channel("rolling" if is_rolling else "stable")
        switch_row.set_subtitle(
            "Activo · Actualiza directo desde Nixpkgs y kernel upstream"
            if is_rolling
            else "Congelado · Solo actualiza con autorización en GitHub"
        )
        self._sync_channel_button_states()
        self.refresh(check_remote=True, force=True)

    def _sync_channel_button_states(self) -> None:
        is_rolling = get_update_channel() == "rolling"
        has_auth = bool(self._stable_channel_info.get("has_update", False))
        if self._sys_upd_btn is not None:
            can_sys = (not self._busy) and (is_rolling or has_auth)
            self._sys_upd_btn.set_sensitive(can_sys)
            self._sys_upd_btn.set_label("Actualizar" if (is_rolling or has_auth) else "Congelado")
        if self._kern_upd_btn is not None:
            self._kern_upd_btn.set_sensitive((not self._busy) and is_rolling)

    def _on_system_update_clicked(self) -> None:
        if get_update_channel() == "rolling":
            self._start_job(
                "Actualizando sistema (Rolling)",
                [
                    UpdateStep(
                        "Actualizando Nixpkgs y Home Manager",
                        ["nix", "flake", "update", "nixpkgs", "home-manager", "--flake", str(FLAKE_DIR)],
                        needs_sudo=True,
                    ),
                    UpdateStep(
                        "Aplicando nueva generación",
                        ["nixos-rebuild", "switch", "--flake", FLAKE_TARGET],
                        needs_sudo=True,
                    ),
                    build_prune_generations_step(MAX_GENERATIONS),
                ],
            )
            return
        if self._stable_channel_info.get("has_update"):
            label = str(self._stable_channel_info.get("label") or "Estable autorizada")
            self._start_job(
                f"Instalando {label}",
                build_apply_authorized_stable_steps(self._stable_channel_info),
            )

    def _on_toggle_stable_gen(self, gen_id: int) -> None:
        def _work() -> list[dict]:
            toggle_stable_generation(gen_id)
            return list_system_generations()

        run_bg_async(_work, lambda gens, _e: self._rebuild_generations_rows(gens or []))

    def _confirm_delete_generation(self, gen_id: int, date_str: str, is_stable: bool) -> None:
        warn = (
            f"La generación #{gen_id} está marcada como Estable; al eliminarla se quitará su protección y no podrás volver a ella."
            if is_stable
            else f"Se eliminará la generación #{gen_id} ({date_str or 'sin fecha'}) y se liberará espacio en /nix/store."
        )

        def _do_delete() -> None:
            nix_env_bin = nix_which("nix-env") or "/run/current-system/sw/bin/nix-env"
            nix_gc_bin = nix_which("nix-collect-garbage") or "/run/current-system/sw/bin/nix-collect-garbage"
            steps: list[UpdateStep] = []
            if is_stable:
                root_link = STABLE_GCROOTS_DIR / f"system-gen-{gen_id}"
                steps.append(
                    UpdateStep(
                        f"Quitando protección Estable de #{gen_id}",
                        [
                            "python3",
                            "-c",
                            (
                                f"import json, os; from pathlib import Path; "
                                f"p=Path({str(UPDATE_POLICY_FILE)!r}); "
                                f"d=json.loads(p.read_text()) if p.is_file() else {{}}; "
                                f"d['stable_generations']=[g for g in d.get('stable_generations',[]) if int(g)!={gen_id}]; "
                                f"p.write_text(json.dumps(d, indent=2)+'\\n'); "
                                f"r=Path({str(root_link)!r}); r.unlink(missing_ok=True)"
                            ),
                        ],
                        needs_sudo=False,
                    )
                )
            steps.append(
                UpdateStep(
                    f"Borrando generación #{gen_id}",
                    [nix_env_bin, "--profile", "/nix/var/nix/profiles/system", "--delete-generations", str(gen_id)],
                    needs_sudo=True,
                )
            )
            steps.append(
                UpdateStep(
                    "Liberando espacio en /nix/store",
                    ["bash", "-c", f"{nix_gc_bin} && (/run/current-system/bin/switch-to-configuration boot || true)"],
                    needs_sudo=True,
                )
            )
            self._start_job(f"Eliminando Generación #{gen_id}", steps)

        self._confirm_action(
            heading=f"¿Eliminar Generación #{gen_id}?",
            body=warn,
            confirm_label="Eliminar",
            destructive=True,
            on_confirm=_do_delete,
        )

    def _confirm_rollback_generation(self, gen_id: int, date_str: str, is_stable: bool) -> None:
        tag = " (Estable)" if is_stable else ""
        self._confirm_action(
            heading=f"¿Volver a Generación #{gen_id}{tag}?",
            body=f"Se activará la generación #{gen_id} ({date_str or 'sin fecha'}) sin borrar tus archivos.",
            confirm_label="Activar",
            destructive=False,
            on_confirm=lambda: self._start_job(
                f"Activando Generación #{gen_id}{tag}",
                [
                    UpdateStep(
                        f"Cambiando perfil a generación #{gen_id}",
                        ["nix-env", "--profile", "/nix/var/nix/profiles/system", "--switch-generation", str(gen_id)],
                        needs_sudo=True,
                    ),
                    UpdateStep(
                        f"Aplicando generación #{gen_id}",
                        [f"/nix/var/nix/profiles/system-{gen_id}-link/bin/switch-to-configuration", "switch"],
                        needs_sudo=True,
                    ),
                ],
            ),
        )

    def _rebuild_generations_rows(self, generations: list[dict]) -> None:
        if self._gens_group is None:
            return
        for row in self._gen_rows:
            self._gens_group.remove(row)
        self._gen_rows.clear()
        self._gen_buttons.clear()

        if not generations:
            empty = Adw.ActionRow(title="Sin generaciones detectadas", subtitle="/nix/var/nix/profiles")
            self._gens_group.add(empty)
            self._gen_rows.append(empty)
            return

        # Quick shortcut to the newest Stable-flagged generation when not currently active
        stable_inactive = [g for g in generations if g["is_stable"] and not g["is_active"]]
        if stable_inactive:
            top_st = stable_inactive[0]
            qrow = Adw.ActionRow(
                title=f"Volver a Estable (#{top_st['id']})",
                subtitle=f"{top_st['date']}{' · Linux ' + top_st['kernel'] if top_st['kernel'] else ''}",
            )
            qrow.add_prefix(Gtk.Image.new_from_icon_name("starred-symbolic"))
            qbtn = Gtk.Button(label="Rollback Estable", valign=Gtk.Align.CENTER)
            qbtn.add_css_class("suggested-action")
            qbtn.add_css_class("pill")
            qbtn.set_sensitive(not self._busy)
            qbtn.connect("clicked", lambda *_, g=top_st: self._confirm_rollback_generation(g["id"], g["date"], True))
            qrow.add_suffix(qbtn)
            self._gens_group.add(qrow)
            self._gen_rows.append(qrow)
            self._gen_buttons.append(qbtn)

        for g in generations:
            gid = g["id"]
            is_act = g["is_active"]
            is_st = g["is_stable"]
            badges = []
            if is_act:
                badges.append("Activa")
            if is_st:
                badges.append("Estable")
            title = f"Generación #{gid}" + (f" · {' · '.join(badges)}" if badges else "")
            sub_bits = [b for b in (g["date"], f"Linux {g['kernel']}" if g["kernel"] else "") if b]
            row = Adw.ActionRow(title=title, subtitle=" · ".join(sub_bits) or g["path"])
            icon_name = "emblem-ok-symbolic" if is_act else ("starred-symbolic" if is_st else "document-open-recent-symbolic")
            row.add_prefix(Gtk.Image.new_from_icon_name(icon_name))

            box = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=6, valign=Gtk.Align.CENTER)

            # Flag / Stable toggle button
            flag_btn = Gtk.Button()
            flag_btn.add_css_class("pill")
            if is_st:
                flag_btn.add_css_class("suggested-action")
                flag_box = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=4)
                flag_box.append(Gtk.Image.new_from_icon_name("starred-symbolic"))
                flag_box.append(Gtk.Label(label="Estable"))
                flag_btn.set_child(flag_box)
                flag_btn.set_tooltip_text("Quitar etiqueta Estable (dejará de estar protegida)")
            else:
                flag_btn.set_icon_name("non-starred-symbolic")
                flag_btn.set_tooltip_text("Marcar como Estable (protegida contra limpieza)")
            flag_btn.connect("clicked", lambda *_, n=gid: self._on_toggle_stable_gen(n))
            box.append(flag_btn)

            if not is_act:
                rb = Gtk.Button(label="Rollback")
                rb.add_css_class("pill")
                rb.set_sensitive(not self._busy)
                rb.connect("clicked", lambda *_, n=gid, d=g["date"], s=is_st: self._confirm_rollback_generation(n, d, s))
                box.append(rb)
                self._gen_buttons.append(rb)

                del_btn = Gtk.Button(icon_name="user-trash-symbolic")
                del_btn.add_css_class("circular")
                del_btn.add_css_class("flat")
                del_btn.set_tooltip_text(f"Eliminar Generación #{gid}")
                del_btn.set_sensitive(not self._busy)
                del_btn.connect("clicked", lambda *_, n=gid, d=g["date"], s=is_st: self._confirm_delete_generation(n, d, s))
                box.append(del_btn)
                self._gen_buttons.append(del_btn)

            row.add_suffix(box)
            self._gens_group.add(row)
            self._gen_rows.append(row)

    def _set_actions_sensitive(self, sensitive: bool) -> None:
        for btn in (*self._static_action_buttons, *self._available_buttons, *self._gen_buttons):
            btn.set_sensitive(sensitive)
        if self._check_btn and not self._checking:
            self._check_btn.set_sensitive(sensitive)
        if self._rolling_switch is not None:
            self._rolling_switch.set_sensitive(sensitive)
        if sensitive:
            self._sync_channel_button_states()

    def _start_pulse(self) -> None:
        self._stop_pulse()

        def _tick() -> bool:
            if not self._busy or self._progress_bar is None:
                self._pulse_source_id = None
                return False
            self._progress_bar.pulse()
            return True

        self._pulse_source_id = GLib.timeout_add(120, _tick)

    def _stop_pulse(self) -> None:
        if self._pulse_source_id is not None:
            try:
                GLib.source_remove(self._pulse_source_id)
            except Exception:
                pass
            self._pulse_source_id = None

    def _append_log(self, text: str) -> None:
        if self._log_buffer is None:
            return
        clean = _ANSI_RE.sub("", text)
        end_iter = self._log_buffer.get_end_iter()
        self._log_buffer.insert(end_iter, clean)
        if self._log_view is not None:
            mark = self._log_buffer.create_mark(None, self._log_buffer.get_end_iter(), False)
            self._log_view.scroll_mark_onscreen(mark)
            self._log_buffer.delete_mark(mark)

    def _start_job(self, title: str, steps: list[UpdateStep]) -> None:
        if self._busy:
            return

        needs_sudo = any(step.needs_sudo for step in steps)
        if needs_sudo:
            now_s = GLib.get_monotonic_time() / 1_000_000.0
            if self._sudo_cache is not None and (now_s - self._sudo_cache[0]) < 300.0:
                self._execute_job(title, steps, password=self._sudo_cache[1])
                return
            run_bg_async(
                _has_cached_sudo,
                lambda cached, _e: self._execute_job(title, steps, password=None)
                if cached
                else self._prompt_sudo_password(title, lambda pw: self._execute_job(title, steps, password=pw)),
            )
        else:
            self._execute_job(title, steps, password=None)

    def _execute_job(self, title: str, steps: list[UpdateStep], password: str | None) -> None:
        if self._busy:
            return
        self._busy = True
        self._cancel_requested = False
        self._set_actions_sensitive(False)

        if self._progress_group:
            self._progress_group.set_visible(True)
            # Scroll to top so the user always sees live progress when triggering actions below
            if self._page is not None and hasattr(self._page, "scroll_to_top"):
                try:
                    self._page.scroll_to_top()
                except Exception:
                    pass
        if self._progress_row:
            self._progress_row.set_title(title)
            self._progress_row.set_subtitle("Iniciando...")
        if self._progress_spinner:
            self._progress_spinner.set_visible(True)
        if self._cancel_btn:
            self._cancel_btn.set_visible(True)
            self._cancel_btn.set_sensitive(True)
        if self._progress_bar:
            self._progress_bar.set_fraction(0.0)
        if self._log_buffer:
            self._log_buffer.set_text(f"=== {title} ===\n")
        if self._log_expander:
            self._log_expander.set_expanded(False)

        self._start_pulse()
        self._summary = f"Actualizando… {title}"
        self._notify_window_summaries()

        def _worker() -> None:
            total = len(steps)
            env = build_clean_env()
            ok_all = True
            last_error = ""
            pw_local = password

            try:
                log_fh = None
                try:
                    log_fh = open("/tmp/saturno-updates.log", "a", encoding="utf-8")
                    log_fh.write(f"\n=== {title} ({datetime.datetime.now().isoformat(timespec='seconds')}) ===\n")
                except OSError:
                    log_fh = None

                for idx, step in enumerate(steps, start=1):
                    if self._cancel_requested:
                        ok_all = False
                        last_error = "Operación cancelada por el usuario"
                        break

                    if step.optional and nix_which(step.cmd[0]) is None:
                        GLib.idle_add(self._append_log, f"\n[{idx}/{total}] Omitido ({step.cmd[0]} no instalado)\n")
                        continue

                    step_header = f"Paso {idx}/{total} · {step.label}"
                    GLib.idle_add(self._on_step_progress, step_header, None)
                    GLib.idle_add(self._append_log, f"\n--- {step_header} ---\n")

                    if step.needs_sudo:
                        if pw_local is not None:
                            cmd = ["sudo", "-S", "-k", "-p", "", *step.cmd]
                        else:
                            cmd = ["sudo", "-n", *step.cmd]
                    else:
                        cmd = list(step.cmd)

                    try:
                        proc = subprocess.Popen(
                            cmd,
                            stdin=subprocess.PIPE if (step.needs_sudo and pw_local is not None) else subprocess.DEVNULL,
                            stdout=subprocess.PIPE,
                            stderr=subprocess.STDOUT,
                            text=True,
                            bufsize=1,
                            env=env,
                            start_new_session=True,
                        )
                    except OSError as exc:
                        ok_all = False
                        last_error = str(exc)
                        GLib.idle_add(self._append_log, f"Error lanzando comando: {exc}\n")
                        break

                    with self._proc_lock:
                        self._active_proc = proc

                    if step.needs_sudo and pw_local is not None and proc.stdin is not None:
                        try:
                            proc.stdin.write(f"{pw_local}\n")
                            proc.stdin.flush()
                            proc.stdin.close()
                        except OSError:
                            pass

                    last_line = ""
                    if proc.stdout is not None:
                        for raw_line in proc.stdout:
                            clean_line = _ANSI_RE.sub("", raw_line).strip()
                            if log_fh is not None:
                                try:
                                    log_fh.write(raw_line)
                                except OSError:
                                    pass
                            GLib.idle_add(self._append_log, raw_line)
                            if clean_line:
                                last_line = clean_line
                                preview = clean_line if len(clean_line) <= 88 else f"{clean_line[:85]}..."
                                GLib.idle_add(self._on_step_progress, f"{step_header} — {preview}", None)

                    rc = proc.wait()
                    if log_fh is not None:
                        try:
                            log_fh.write(f"[step {idx} rc={rc}]\n")
                            log_fh.flush()
                        except OSError:
                            pass
                    with self._proc_lock:
                        self._active_proc = None

                    if self._cancel_requested:
                        ok_all = False
                        last_error = "Operación cancelada por el usuario"
                        break

                    if rc != 0:
                        ok_all = False
                        last_error = last_line or f"El comando terminó con código {rc}"
                        GLib.idle_add(self._append_log, f"\n✗ Paso {idx} falló (código {rc})\n")
                        break

                    GLib.idle_add(self._append_log, f"✓ Paso {idx} completado\n")
            finally:
                pw_local = None
                if log_fh is not None:
                    try:
                        log_fh.close()
                    except OSError:
                        pass
                with self._proc_lock:
                    self._active_proc = None

            GLib.idle_add(self._on_job_finished, title, ok_all, last_error, self._cancel_requested)

        threading.Thread(target=_worker, daemon=True).start()

    def _on_step_progress(self, subtitle: str, fraction: float | None) -> bool:
        if self._progress_row:
            self._progress_row.set_subtitle(subtitle)
        if fraction is not None and self._progress_bar:
            self._progress_bar.set_fraction(fraction)
        return False

    def _cancel_current_job(self) -> None:
        if not self._busy:
            return
        self._cancel_requested = True
        if self._cancel_btn:
            self._cancel_btn.set_sensitive(False)
        if self._progress_row:
            self._progress_row.set_subtitle("Cancelando operación...")
        with self._proc_lock:
            proc = self._active_proc
        if proc is not None and proc.poll() is None:
            try:
                os.killpg(proc.pid, signal.SIGTERM)
            except OSError:
                try:
                    proc.terminate()
                except OSError:
                    pass

    def _on_job_finished(self, title: str, ok: bool, error_msg: str, cancelled: bool) -> bool:
        self._busy = False
        self._stop_pulse()
        self._set_actions_sensitive(True)

        if self._progress_spinner:
            self._progress_spinner.set_visible(False)
        if self._cancel_btn:
            self._cancel_btn.set_visible(False)
        if self._progress_bar:
            self._progress_bar.set_fraction(1.0 if ok else 0.0)

        if self._progress_row:
            if cancelled:
                self._progress_row.set_title(f"Cancelado: {title}")
                self._progress_row.set_subtitle("Operación detenida antes de finalizar")
            elif ok:
                self._progress_row.set_title(f"Completado: {title}")
                self._progress_row.set_subtitle("Actualizando información del sistema...")
            else:
                self._progress_row.set_title(f"Error: {title}")
                self._progress_row.set_subtitle(error_msg or "Revisa los detalles abajo")
                if self._log_expander:
                    self._log_expander.set_expanded(True)

        self.refresh(check_remote=True, force=True)
        return False

    def _notify_window_summaries(self) -> None:
        root = self._get_parent_window()
        if root is not None and hasattr(root, "_sync_summaries_once"):
            try:
                root._sync_summaries_once()
            except Exception:
                pass

    # ── Live status queries & dynamic available-updates list ──────────────

    def _query_state(self, check_remote: bool = True) -> dict:
        kernel = platform.release()
        channel = get_update_channel()
        generations = list_system_generations()
        active_gen, total_gens = read_system_generation()
        reboot_needed = needs_reboot_for_kernel()
        used_gb, free_gb, total_gb = read_root_disk_usage()
        inputs = parse_flake_lock()

        lock_date = ""
        try:
            if FLAKE_LOCK_PATH.exists():
                mtime = FLAKE_LOCK_PATH.stat().st_mtime
                lock_date = datetime.datetime.fromtimestamp(mtime).strftime("%Y-%m-%d %H:%M")
        except OSError:
            pass

        flake_checked = False
        flake_updates: list[dict[str, str]] = []
        stable_channel: dict = {"ok": True, "authorized": False, "has_update": False}
        if check_remote:
            if channel == "rolling":
                if inputs:
                    flake_checked, flake_updates = check_remote_flake_updates(inputs)
            else:
                stable_channel = check_authorized_stable_channel()
                flake_checked = bool(stable_channel.get("ok"))

        flatpak_installed = nix_which("flatpak") is not None
        flatpak_updates: list[tuple[str, str]] = []
        flatpak_checked = False
        if flatpak_installed and check_remote:
            ok_f, f_out, _ = run_cmd(
                ["flatpak", "remote-ls", "--updates", "--columns=application,version"],
                timeout=12.0,
            )
            if ok_f:
                flatpak_checked = True
                for line in f_out.splitlines():
                    line = line.strip()
                    if not line:
                        continue
                    parts = line.split("\t")
                    app_id = parts[0].strip()
                    ver = parts[1].strip() if len(parts) > 1 else ""
                    if app_id:
                        flatpak_updates.append((app_id, ver))

        return {
            "kernel": kernel,
            "channel": channel,
            "generations": generations,
            "active_gen": active_gen,
            "total_gens": total_gens,
            "reboot_needed": reboot_needed,
            "disk": (used_gb, free_gb, total_gb),
            "inputs": inputs,
            "lock_date": lock_date,
            "flake_checked": flake_checked,
            "flake_updates": flake_updates,
            "stable_channel": stable_channel,
            "flatpak_installed": flatpak_installed,
            "flatpak_checked": flatpak_checked,
            "flatpak_updates": flatpak_updates,
            "system_apps": detect_installed_system_apps(),
        }

    def refresh(self, check_remote: bool = True, force: bool = False) -> None:
        if self._checking and not force:
            return
        self._checking = True
        if self._check_btn:
            self._check_btn.set_sensitive(False)
            self._check_btn.set_label("Buscando...")
        if self._status_row and not self._busy:
            self._status_row.set_subtitle("Comprobando NixOS Flake y Flatpak...")
        run_bg_async(lambda: self._query_state(check_remote=check_remote), self._apply_state)

    def _clear_available_rows(self) -> None:
        if self._status_group is not None:
            for row in self._available_rows:
                self._status_group.remove(row)
        self._available_rows.clear()
        self._available_buttons.clear()

    def _rebuild_available_rows(
        self,
        flake_updates: list[dict[str, str]],
        flatpak_updates: list[tuple[str, str]],
        stable_channel: dict | None = None,
    ) -> None:
        self._clear_available_rows()
        if self._status_group is None:
            return

        has_auth_stable = bool(stable_channel and stable_channel.get("has_update"))
        total_items = (1 if has_auth_stable else 0) + len(flake_updates) + (1 if flatpak_updates else 0)
        if total_items == 0:
            return

        # Re-order so available updates appear right below _status_row (above Rolling switch & Kernel)
        pinned_tail = [w for w in (self._rolling_switch, self._system_row, self._reboot_row) if w is not None]
        for w in pinned_tail:
            self._status_group.remove(w)

        if has_auth_stable and stable_channel is not None:
            lbl = str(stable_channel.get("label") or "Actualización estable autorizada")
            dt = str(stable_channel.get("date") or "")
            notes = str(stable_channel.get("notes") or "")
            sub = " · ".join(x for x in (dt, notes) if x) or "Autorizada en GitHub"
            srow = Adw.ActionRow(title=lbl, subtitle=sub)
            srow.add_prefix(Gtk.Image.new_from_icon_name("starred-symbolic"))
            sbtn = Gtk.Button(label="Instalar", valign=Gtk.Align.CENTER)
            sbtn.add_css_class("suggested-action")
            sbtn.add_css_class("pill")
            sbtn.set_sensitive(not self._busy)
            s_steps = build_apply_authorized_stable_steps(stable_channel)
            sbtn.connect("clicked", lambda *_, t=f"Instalando {lbl}", s=s_steps: self._start_job(t, s))
            srow.add_suffix(sbtn)
            self._status_group.add(srow)
            self._available_rows.append(srow)
            self._available_buttons.append(sbtn)

        if total_items > 1 and not has_auth_stable:
            all_steps: list[UpdateStep] = []
            if flake_updates:
                input_ids = [u["id"] for u in flake_updates]
                all_steps.append(
                    UpdateStep(
                        f"Actualizando {', '.join(input_ids)}",
                        ["nix", "flake", "update", *input_ids, "--flake", str(FLAKE_DIR)],
                        needs_sudo=True,
                    )
                )
                all_steps.append(
                    UpdateStep(
                        "Aplicando nueva generación de NixOS",
                        ["nixos-rebuild", "switch", "--flake", FLAKE_TARGET],
                        needs_sudo=True,
                    )
                )
                all_steps.append(build_prune_generations_step(MAX_GENERATIONS))
            if flatpak_updates:
                all_steps.append(
                    UpdateStep(
                        "Actualizando aplicaciones Flatpak",
                        ["flatpak", "update", "-y", "--noninteractive"],
                    )
                )

            all_row = Adw.ActionRow(
                title="Instalar todas las actualizaciones",
                subtitle=f"{len(flake_updates)} de NixOS Flake · {len(flatpak_updates)} de Flatpak",
            )
            all_row.add_prefix(Gtk.Image.new_from_icon_name("software-update-available-symbolic"))
            all_btn = Gtk.Button(label="Instalar todo", valign=Gtk.Align.CENTER)
            all_btn.add_css_class("suggested-action")
            all_btn.add_css_class("pill")
            all_btn.set_sensitive(not self._busy)
            all_btn.connect("clicked", lambda *_, s=all_steps: self._start_job("Instalando todas las actualizaciones", s))
            all_row.add_suffix(all_btn)
            self._status_group.add(all_row)
            self._available_rows.append(all_row)
            self._available_buttons.append(all_btn)

        for upd in flake_updates:
            input_id = upd["id"]
            label = upd["label"]
            old_rev = upd.get("rev") or "?"
            new_rev = upd.get("remote_rev") or "nueva"
            row = Adw.ActionRow(
                title=label,
                subtitle=f"Nueva versión disponible ({old_rev} → {new_rev})",
            )
            row.add_prefix(Gtk.Image.new_from_icon_name(upd.get("icon") or "software-update-available-symbolic"))
            btn = Gtk.Button(label="Instalar", valign=Gtk.Align.CENTER)
            btn.add_css_class("suggested-action" if total_items == 1 else "pill")
            btn.add_css_class("pill")
            btn.set_sensitive(not self._busy)
            steps = [
                UpdateStep(f"Actualizando {input_id}", ["nix", "flake", "update", input_id, "--flake", str(FLAKE_DIR)], needs_sudo=True),
                UpdateStep("Aplicando nueva generación de NixOS", ["nixos-rebuild", "switch", "--flake", FLAKE_TARGET], needs_sudo=True),
                build_prune_generations_step(MAX_GENERATIONS),
            ]
            btn.connect("clicked", lambda *_, t=f"Actualizando {label}", s=steps: self._start_job(t, s))
            row.add_suffix(btn)
            self._status_group.add(row)
            self._available_rows.append(row)
            self._available_buttons.append(btn)

        if flatpak_updates:
            n_fp = len(flatpak_updates)
            preview = ", ".join(app.rsplit(".", 1)[-1] for app, _ in flatpak_updates[:4])
            extra = f" (+{n_fp - 4} más)" if n_fp > 4 else ""
            fp_row = Adw.ActionRow(
                title=f"Aplicaciones Flatpak ({n_fp})",
                subtitle=f"{preview}{extra}",
            )
            fp_row.add_prefix(Gtk.Image.new_from_icon_name("system-software-install-symbolic"))
            fp_btn = Gtk.Button(label="Instalar", valign=Gtk.Align.CENTER)
            fp_btn.add_css_class("suggested-action" if total_items == 1 else "pill")
            fp_btn.add_css_class("pill")
            fp_btn.set_sensitive(not self._busy)
            fp_steps = [
                UpdateStep("Actualizando aplicaciones Flatpak", ["flatpak", "update", "-y", "--noninteractive"]),
            ]
            fp_btn.connect("clicked", lambda *_, s=fp_steps: self._start_job("Actualizando aplicaciones Flatpak", s))
            fp_row.add_suffix(fp_btn)
            self._status_group.add(fp_row)
            self._available_rows.append(fp_row)
            self._available_buttons.append(fp_btn)

        for w in pinned_tail:
            self._status_group.add(w)

    def _apply_state(self, data: dict | None, err: Exception | None) -> None:
        self._checking = False
        if self._check_btn:
            self._check_btn.set_sensitive(not self._busy)
            self._check_btn.set_label("Buscar")
        if err or not data:
            if self._status_row:
                self._status_row.set_title("No se pudo comprobar el estado")
                self._status_row.set_subtitle(str(err) if err else "Intenta nuevamente")
            return

        kernel = str(data.get("kernel") or platform.release())
        channel = str(data.get("channel") or get_update_channel())
        generations: list[dict] = data.get("generations") or []
        active_gen = data.get("active_gen")
        total_gens = int(data.get("total_gens") or 0)
        reboot_needed = bool(data.get("reboot_needed", False))
        used_gb, free_gb, total_gb = data.get("disk") or (0.0, 0.0, 0.0)
        inputs = data.get("inputs") or []
        lock_date = str(data.get("lock_date") or "")
        flake_updates: list[dict[str, str]] = data.get("flake_updates") or []
        stable_channel: dict = data.get("stable_channel") or {}
        self._stable_channel_info = stable_channel
        fp_updates: list[tuple[str, str]] = data.get("flatpak_updates") or []

        gen_txt = f"Generación #{active_gen}" if active_gen is not None else "NixOS Flake"
        has_auth_stable = bool(channel == "stable" and stable_channel.get("has_update"))
        pending_count = (1 if has_auth_stable else 0) + len(flake_updates) + len(fp_updates)

        if reboot_needed:
            status_title = "Reinicio pendiente para aplicar kernel"
            status_sub = f"{gen_txt} · Kernel en uso: {kernel}"
            self._summary = f"Reinicio pendiente · {gen_txt}"
        elif has_auth_stable:
            status_title = "Actualización estable autorizada"
            status_sub = f"{stable_channel.get('label') or 'Estable'} · {gen_txt}"
            self._summary = f"Estable disponible · {gen_txt}"
        elif pending_count > 0:
            plural = "actualización disponible" if pending_count == 1 else "actualizaciones disponibles"
            status_title = f"{pending_count} {plural}"
            status_sub = f"{gen_txt} · Canal Rolling · flake.lock: {lock_date or 'desconocido'}"
            self._summary = f"{pending_count} {plural}"
        elif channel == "stable":
            status_title = "Sistema congelado (Estable)"
            status_sub = f"Esperando autorización en GitHub · {gen_txt}"
            self._summary = f"Estable · {gen_txt}"
        else:
            status_title = "Sistema al día (Rolling)"
            status_sub = f"{gen_txt} · Último flake.lock: {lock_date or 'desconocido'}"
            self._summary = f"Al día · {gen_txt}"

        if self._status_row:
            self._status_row.set_title(status_title)
            self._status_row.set_subtitle(status_sub)

        if self._reboot_row:
            self._reboot_row.set_visible(reboot_needed)

        self._sync_channel_button_states()

        # Dynamically deploy or hide available updates right below _status_row
        self._rebuild_available_rows(flake_updates, fp_updates, stable_channel=stable_channel if channel == "stable" else None)

        # Populate Generations section with Stable flag & direct rollback
        self._rebuild_generations_rows(generations)

        if self._progress_row and not self._busy and self._progress_group and self._progress_group.get_visible():
            if self._progress_row.get_title().startswith("Completado:"):
                self._progress_row.set_subtitle(
                    "Reinicia para aplicar el nuevo kernel" if reboot_needed else f"Menú actualizado · {gen_txt}"
                )

        if self._system_row:
            self._system_row.set_title(f"Kernel · Linux {kernel}")
            sub_parts = [gen_txt]
            if total_gens > 0:
                sub_parts.append(f"{total_gens} generaciones")
            self._system_row.set_subtitle(" · ".join(sub_parts))

        if hasattr(self, "_apps_group") and self._apps_group is not None:
            for r in self._sys_app_rows:
                self._apps_group.remove(r)
            self._sys_app_rows.clear()
            sys_apps = data.get("system_apps") or []
            if hasattr(self, "_apps_hdr_row") and self._apps_hdr_row is not None:
                self._apps_hdr_row.set_subtitle(f"{len(sys_apps)} detectadas · Sistema y Flatpak")
            for label, logo_file, fallback_icon, src_tag in sys_apps:
                arow = Adw.ActionRow(title=label, subtitle=src_tag)
                if logo_file:
                    arow.add_prefix(_make_logo_image(logo_file, fallback_icon, 24))
                else:
                    arow.add_prefix(Gtk.Image(icon_name=fallback_icon, pixel_size=22))
                self._apps_group.add(arow)
                self._sys_app_rows.append(arow)

        if self._disk_row:
            if total_gb > 0:
                self._disk_row.set_title(f"Raíz (/): {free_gb:.1f} GB libres de {total_gb:.1f} GB")
                self._disk_row.set_subtitle(f"Usado: {used_gb:.1f} GB · {total_gens} generaciones")
            else:
                self._disk_row.set_subtitle(f"{total_gens} generaciones")

        if self._inputs_group:
            for r in self._input_rows:
                self._inputs_group.remove(r)
            self._input_rows.clear()
            if not inputs:
                row = Adw.ActionRow(title="No se encontró /etc/nixos/flake.lock")
                self._inputs_group.add(row)
                self._input_rows.append(row)
            else:
                for item in inputs:
                    meta_bits = [b for b in (item["source"], item["ref"], item["rev"], item["date"]) if b]
                    row = Adw.ActionRow(
                        title=item["label"],
                        subtitle=" · ".join(meta_bits),
                    )
                    row.add_prefix(Gtk.Image.new_from_icon_name(item["icon"]))
                    self._inputs_group.add(row)
                    self._input_rows.append(row)

        self._notify_window_summaries()
