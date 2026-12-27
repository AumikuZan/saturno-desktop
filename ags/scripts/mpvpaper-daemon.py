#!/usr/bin/env python3
import os
import sys
import json
import time
import fcntl
import shutil
import signal
import socket
import hashlib
import logging
import argparse
import tempfile
import threading
import subprocess
from pathlib import Path

# Ensure ~/.local/bin and ~/.nix-profile/bin are always in PATH for awww, hyprctl, etc.
_path_parts = os.environ.get("PATH", "").split(":")
for _prefix in (str(Path.home() / ".local" / "bin"), str(Path.home() / ".nix-profile" / "bin")):
    if _prefix not in _path_parts:
        _path_parts.insert(0, _prefix)
os.environ["PATH"] = ":".join(p for p in _path_parts if p)

# Paths & Directories
def get_safe_dir(primary_path: Path, fallback_path: Path) -> Path:
    try:
        primary_path.mkdir(parents=True, exist_ok=True)
        test_file = primary_path / ".perm_check"
        test_file.touch()
        test_file.unlink()
        return primary_path
    except (OSError, PermissionError):
        fallback_path.mkdir(parents=True, exist_ok=True)
        return fallback_path

XDG_CONFIG_HOME = Path(os.environ.get("XDG_CONFIG_HOME", Path.home() / ".config"))
XDG_CACHE_HOME = Path(os.environ.get("XDG_CACHE_HOME", Path.home() / ".cache"))
XDG_RUNTIME_DIR = Path(os.environ.get("XDG_RUNTIME_DIR", f"/tmp/runtime-{os.getuid()}"))

CONFIG_DIR = get_safe_dir(XDG_CONFIG_HOME / "mpvpaper-daemon", Path("/tmp") / f"mpvpaper-daemon-{os.getuid()}" / "config")
CACHE_DIR = get_safe_dir(XDG_CACHE_HOME / "mpvpaper-daemon" / "scaled", Path("/tmp") / f"mpvpaper-daemon-{os.getuid()}" / "scaled")
THUMBNAIL_DIR = get_safe_dir(XDG_CACHE_HOME / "mpvpaper-daemon" / "thumbnails", Path("/tmp") / f"mpvpaper-daemon-{os.getuid()}" / "thumbnails")

STATE_FILE = CONFIG_DIR / "state.json"
CONFIG_FILE = CONFIG_DIR / "config.json"
SOCKET_FILE = XDG_RUNTIME_DIR / "mpvpaper-daemon.sock"
PID_FILE = XDG_RUNTIME_DIR / "mpvpaper-daemon.pid"
LOCK_FILE = XDG_RUNTIME_DIR / "mpvpaper-daemon.lock"

DEFAULT_COLORGEN_SCRIPT = str(Path.home() / ".config" / "ags" / "scripts" / "color_generation" / "colorgen.sh")

DEFAULT_CONFIG = {
    "max_width": 1920,
    "max_height": 1080,
    "auto_pause": True,
    "auto_mode": "full",
    "mpv_options": "no-audio loop hwdec=auto scale=bilinear interpolation=no video-sync=display-resample panscan=1.0",
    "ffmpeg_preset": "veryfast",
    "ffmpeg_crf": 20,
    "notifications": True,
    "enable_colorgen": True,
    "colorgen_script": DEFAULT_COLORGEN_SCRIPT,
    "static_backend": "gpu",
    "static_mode": "fill",
    "transition_type": "grow",
    "transition_duration": 0.65,
    "transition_fps": 60,
    "transition_step": 90,
    "awww_filter": "Bilinear",
    "transition_angle": 30,
    "transition_bezier": ".54,0,.34,.99",
    "transition_from_cursor": True,
}

VIDEO_EXTS = {".mp4", ".mkv", ".webm", ".mov", ".avi", ".flv"}
STATIC_IMAGE_EXTS = {".jpg", ".jpeg", ".png", ".webp", ".bmp"}
IMAGE_EXTS = STATIC_IMAGE_EXTS | {".gif"}

def sync_hyprland_env():
    """Detects active Hyprland instance signature and sets it in os.environ."""
    hypr_dir = XDG_RUNTIME_DIR / "hypr"
    if not hypr_dir.exists():
        return None

    # Check current env signature first
    current_sig = os.environ.get("HYPRLAND_INSTANCE_SIGNATURE")
    if current_sig:
        sock = hypr_dir / current_sig / ".socket.sock"
        if sock.exists():
            try:
                s = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
                s.settimeout(0.2)
                s.connect(str(sock))
                s.close()
                return current_sig
            except Exception:
                pass

    # Find live active socket by probing all subdirectories sorted by newest
    try:
        subdirs = sorted([d for d in hypr_dir.iterdir() if d.is_dir()], key=lambda d: d.stat().st_mtime, reverse=True)
        for d in subdirs:
            sock = d / ".socket.sock"
            if sock.exists():
                try:
                    s = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
                    s.settimeout(0.2)
                    s.connect(str(sock))
                    s.close()
                    os.environ["HYPRLAND_INSTANCE_SIGNATURE"] = d.name
                    return d.name
                except Exception:
                    pass
    except Exception:
        pass
    return None

def _hypr_socket_json(subcmd: str):
    sig = sync_hyprland_env()
    if not sig:
        return None
    sock_path = XDG_RUNTIME_DIR / "hypr" / sig / ".socket.sock"
    if not sock_path.exists():
        return None
    try:
        s = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        s.settimeout(0.5)
        s.connect(str(sock_path))
        s.sendall(f"j/{subcmd}".encode("utf-8"))
        chunks = []
        while True:
            chunk = s.recv(65536)
            if not chunk:
                break
            chunks.append(chunk)
        s.close()
        raw = b"".join(chunks).decode("utf-8", errors="replace").strip()
        if raw:
            return json.loads(raw)
    except Exception:
        pass
    return None

def load_config() -> dict:
    if CONFIG_FILE.exists():
        try:
            with open(CONFIG_FILE, "r", encoding="utf-8") as f:
                data = json.load(f)
                cfg = DEFAULT_CONFIG.copy()
                cfg.update(data)
                return cfg
        except Exception as e:
            logging.warning(f"Error loading config, using defaults: {e}")
    try:
        with open(CONFIG_FILE, "w", encoding="utf-8") as f:
            json.dump(DEFAULT_CONFIG, f, indent=4)
    except Exception:
        pass
    return DEFAULT_CONFIG.copy()

def notify(title: str, message: str, urgency: str = "normal", icon: str = "video-x-generic"):
    config = load_config()
    if not config.get("notifications", True):
        return
    try:
        subprocess.run(
            ["notify-send", title, message, "-u", urgency, "-i", icon, "-a", "mpvpaper-daemon"],
            timeout=2,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            check=False
        )
    except Exception:
        pass

def probe_dimensions(file_path: Path):
    try:
        cmd = [
            "ffprobe", "-v", "error",
            "-select_streams", "v:0",
            "-show_entries", "stream=width,height",
            "-of", "json",
            str(file_path)
        ]
        res = subprocess.run(cmd, capture_output=True, text=True, timeout=3)
        if res.returncode == 0:
            data = json.loads(res.stdout)
            streams = data.get("streams", [])
            if streams:
                w = int(streams[0].get("width", 0))
                h = int(streams[0].get("height", 0))
                return w, h, True
    except Exception:
        pass
    return 0, 0, False

def _atomic_copy_file(src: Path, dst: Path) -> None:
    dst.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(prefix=f".{dst.name}.", suffix=".tmp", dir=str(dst.parent))
    os.close(fd)
    try:
        shutil.copyfile(src, tmp_name)
        os.replace(tmp_name, dst)
    except Exception:
        try:
            os.unlink(tmp_name)
        except OSError:
            pass
        raise


def extract_thumbnail(source_path: Path, dest_thumbnail: Path) -> bool:
    try:
        dest_thumbnail.parent.mkdir(parents=True, exist_ok=True)
        ext = source_path.suffix.lower()
        if ext in IMAGE_EXTS:
            if dest_thumbnail != source_path:
                try:
                    tmp_link = dest_thumbnail.parent / f".{dest_thumbnail.name}.{os.getpid()}.{threading.get_ident()}.tmp"
                    if tmp_link.exists() or tmp_link.is_symlink():
                        tmp_link.unlink()
                    tmp_link.symlink_to(source_path)
                    os.replace(tmp_link, dest_thumbnail)
                except Exception:
                    _atomic_copy_file(source_path, dest_thumbnail)
            return True

        fd, tmp_thumb_name = tempfile.mkstemp(
            prefix=f".{dest_thumbnail.name}.", suffix=".jpg", dir=str(dest_thumbnail.parent)
        )
        os.close(fd)
        tmp_thumb = Path(tmp_thumb_name)
        cmd = [
            "ffmpeg", "-y",
            "-i", str(source_path),
            "-vframes", "1",
            "-q:v", "2",
            str(tmp_thumb)
        ]
        res = subprocess.run(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=5)
        if res.returncode == 0 and tmp_thumb.exists() and tmp_thumb.stat().st_size > 0:
            os.replace(tmp_thumb, dest_thumbnail)
            ags_thumb = XDG_CACHE_HOME / "ags" / "user" / "generated" / "mpvpaper_thumbnail.jpg"
            try:
                _atomic_copy_file(dest_thumbnail, ags_thumb)
            except Exception:
                pass
            return True
        tmp_thumb.unlink(missing_ok=True)
    except Exception as e:
        logging.error(f"Error extracting thumbnail from {source_path}: {e}")
    return False


_colorgen_cond = threading.Condition()
_colorgen_pending = None
_colorgen_gen = 0
_colorgen_worker_started = False
_lock_wall_lock = threading.Lock()
_lock_wall_gen = 0


def _colorgen_worker_loop():
    global _colorgen_pending
    while True:
        with _colorgen_cond:
            while _colorgen_pending is None:
                _colorgen_cond.wait()
            gen, image_path, script_path, run_at = _colorgen_pending
            remaining = run_at - time.monotonic()
            if remaining > 0:
                _colorgen_cond.wait(timeout=remaining)
                continue
            _colorgen_pending = None

        try:
            logging.info(f"Triggering colorgen for {image_path} (gen={gen})...")
            res = subprocess.run(
                ["bash", str(script_path), str(image_path), "--apply", "--smart"],
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                timeout=15
            )
            if res.returncode == 0:
                logging.info("Colorgen successfully updated system colors.")
            else:
                logging.warning(f"Colorgen exited with code {res.returncode}")
        except Exception as e:
            logging.error(f"Error running colorgen: {e}")


def trigger_colorgen(image_path: Path, config: dict, delay_sec: float = 0.0):
    global _colorgen_gen, _colorgen_pending, _colorgen_worker_started
    if not config.get("enable_colorgen", True):
        return

    script_path = Path(os.path.expanduser(config.get("colorgen_script", DEFAULT_COLORGEN_SCRIPT)))
    if not script_path.exists():
        fallback = Path.home() / ".config" / "ags" / "scripts" / "color_generation" / "colorgen.sh"
        if fallback.exists():
            script_path = fallback
        else:
            logging.warning(f"Colorgen script not found at {script_path}")
            return

    run_at = time.monotonic() + max(0.0, float(delay_sec))
    with _colorgen_cond:
        _colorgen_gen += 1
        _colorgen_pending = (_colorgen_gen, image_path, script_path, run_at)
        if not _colorgen_worker_started:
            _colorgen_worker_started = True
            threading.Thread(target=_colorgen_worker_loop, daemon=True).start()
        _colorgen_cond.notify_all()

def get_scaled_wallpaper(file_path: Path, max_w: int, max_h: int, preset: str = "veryfast", crf: int = 20) -> tuple:
    file_path = file_path.resolve()
    if not file_path.exists():
        raise FileNotFoundError(f"File not found: {file_path}")

    ext = file_path.suffix.lower()
    is_vid = ext in VIDEO_EXTS
    is_img = ext in IMAGE_EXTS

    orig_w, orig_h, _ = probe_dimensions(file_path)
    if orig_w == 0 or orig_h == 0:
        return str(file_path), False, (orig_w, orig_h), (orig_w, orig_h)

    # If within limits, no need to scale
    if orig_w <= max_w and orig_h <= max_h:
        return str(file_path), False, (orig_w, orig_h), (orig_w, orig_h)

    stat = file_path.stat()
    hash_str = hashlib.sha256(f"{file_path}_{stat.st_size}_{stat.st_mtime}_{max_w}x{max_h}".encode()).hexdigest()[:16]

    if is_vid:
        cached_output = CACHE_DIR / f"{file_path.stem}_{hash_str}_{max_w}x{max_h}.mp4"
        if cached_output.exists() and cached_output.stat().st_size > 0:
            cw, ch, _ = probe_dimensions(cached_output)
            return str(cached_output), True, (orig_w, orig_h), (cw, ch)

        notify("Fondo de Pantalla", f"Video {orig_w}x{orig_h}. Optimizando a 1080p...", urgency="normal")
        scale_filter = f"scale=w={max_w}:h={max_h}:force_original_aspect_ratio=decrease:force_divisible_by=2"
        tmp_output = cached_output.with_suffix(".tmp.mp4")
        cmd = [
            "ffmpeg", "-y", "-i", str(file_path),
            "-vf", scale_filter,
            "-c:v", "libx264", "-preset", preset, "-crf", str(crf),
            "-pix_fmt", "yuv420p", "-an", "-movflags", "+faststart",
            str(tmp_output)
        ]
        res = subprocess.run(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE, text=True)
        if res.returncode != 0:
            if tmp_output.exists():
                tmp_output.unlink()
            return str(file_path), False, (orig_w, orig_h), (orig_w, orig_h)
        tmp_output.rename(cached_output)
        cw, ch, _ = probe_dimensions(cached_output)
        return str(cached_output), True, (orig_w, orig_h), (cw, ch)

    elif is_img:
        target_ext = ".jpg" if ext in (".jpg", ".jpeg") else ".png"
        cached_output = CACHE_DIR / f"{file_path.stem}_{hash_str}_{max_w}x{max_h}{target_ext}"
        if cached_output.exists() and cached_output.stat().st_size > 0:
            cw, ch, _ = probe_dimensions(cached_output)
            return str(cached_output), True, (orig_w, orig_h), (cw, ch)

        scale_filter = f"scale=w={max_w}:h={max_h}:force_original_aspect_ratio=decrease"
        tmp_output = cached_output.with_suffix(f".tmp{target_ext}")
        cmd = [
            "ffmpeg", "-y", "-i", str(file_path),
            "-vf", scale_filter,
            "-q:v", "2",
            str(tmp_output)
        ]
        res = subprocess.run(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE, text=True)
        if res.returncode != 0 or not tmp_output.exists():
            return str(file_path), False, (orig_w, orig_h), (orig_w, orig_h)
        tmp_output.rename(cached_output)
        cw, ch, _ = probe_dimensions(cached_output)
        return str(cached_output), True, (orig_w, orig_h), (cw, ch)

    return str(file_path), False, (orig_w, orig_h), (orig_w, orig_h)

def get_hyprland_monitors() -> list:
    data = _hypr_socket_json("monitors")
    if isinstance(data, list):
        names = [m["name"] for m in data if "name" in m]
        if names:
            return names
    sync_hyprland_env()
    try:
        res = subprocess.run(["hyprctl", "monitors", "-j"], capture_output=True, text=True, timeout=2)
        if res.returncode == 0 and res.stdout.strip():
            data = json.loads(res.stdout)
            names = [m["name"] for m in data if "name" in m]
            if names:
                return names
    except Exception:
        pass
    return []

def wait_for_monitors(timeout=2) -> list:
    start = time.time()
    while time.time() - start < timeout:
        monitors = get_hyprland_monitors()
        if monitors:
            return monitors
        time.sleep(0.3)
    return []

def _is_daemon_lock_held() -> bool:
    """Return True if a live mpvpaper-daemon holds the exclusive instance lock."""
    if not LOCK_FILE.exists():
        return False
    try:
        with open(LOCK_FILE, "a+") as f:
            try:
                fcntl.flock(f.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
            except BlockingIOError:
                return True
            else:
                fcntl.flock(f.fileno(), fcntl.LOCK_UN)
                return False
    except OSError:
        return False


def is_daemon_alive() -> bool:
    lock_held = _is_daemon_lock_held()
    if not SOCKET_FILE.exists():
        if not lock_held:
            PID_FILE.unlink(missing_ok=True)
        return lock_held
    try:
        s = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        s.settimeout(1.0)
        s.connect(str(SOCKET_FILE))
        s.sendall(json.dumps({"command": "ping"}).encode("utf-8"))
        resp = s.recv(1024).decode("utf-8")
        s.close()
        data = json.loads(resp)
        return data.get("status") == "ok"
    except (socket.timeout, TimeoutError):
        # Never unlink a live daemon's socket/PID just because it was briefly busy
        return lock_held
    except Exception:
        if lock_held:
            return True
        SOCKET_FILE.unlink(missing_ok=True)
        PID_FILE.unlink(missing_ok=True)
        return False

class MpvpaperDaemon:
    def __init__(self):
        self.config = load_config()
        self.running_processes = {} # monitor -> Popen
        self.static_process = None
        self.current_backend = None
        self.current_state = {}
        self.is_paused = False
        self.is_stopped = False
        self.lock = threading.RLock()
        self._set_lock = threading.Lock()
        self.running = True
        self.load_state()

    def get_backend_for_path(self, wallpaper_path: str) -> str:
        ext = Path(wallpaper_path).suffix.lower()
        t_type = str(self.config.get("transition_type", "grow") or "grow")
        pref = self.config.get("static_backend", "gpu")
        if ext in STATIC_IMAGE_EXTS:
            if pref not in ("swaybg", "awww") and shutil.which("saturno-wall-gpu"):
                return "gpu"
            if (t_type == "gpu_fade" or pref == "swaybg") and shutil.which("swaybg"):
                return "swaybg"
            if shutil.which("awww") and shutil.which("awww-daemon"):
                return "awww"
            if shutil.which("saturno-wall-gpu"):
                return "gpu"
            if shutil.which("swaybg"):
                return "swaybg"
            return "mpvpaper"
        if ext == ".gif" and shutil.which("awww") and shutil.which("awww-daemon"):
            return "awww"
        return "mpvpaper"

    def get_active_monitors(self) -> list:
        with self.lock:
            if self.current_backend == "gpu" and self.is_gpu_wall_alive():
                return get_hyprland_monitors() or ["*"]
            if self.current_backend == "awww" and self.is_awww_alive():
                return get_hyprland_monitors() or ["*"]
            if (
                self.current_backend == "swaybg"
                and self.static_process is not None
                and self.static_process.poll() is None
            ):
                return get_hyprland_monitors() or ["*"]
            return [m for m, p in self.running_processes.items() if p.poll() is None]

    def load_state(self):
        if STATE_FILE.exists():
            try:
                with open(STATE_FILE, "r", encoding="utf-8") as f:
                    self.current_state = json.load(f)
            except Exception as e:
                logging.error(f"Error loading state: {e}")
                self.current_state = {}

    def save_state(self, original_path: str, effective_path: str, is_scaled: bool, orig_res: tuple, eff_res: tuple, thumbnail_path: str):
        self.current_state = {
            "original_path": original_path,
            "effective_path": effective_path,
            "thumbnail_path": thumbnail_path,
            "is_scaled": is_scaled,
            "original_resolution": f"{orig_res[0]}x{orig_res[1]}",
            "effective_resolution": f"{eff_res[0]}x{eff_res[1]}",
            "updated_at": time.strftime("%Y-%m-%d %H:%M:%S")
        }
        try:
            tmp_state = STATE_FILE.with_suffix(".tmp")
            with open(tmp_state, "w", encoding="utf-8") as f:
                json.dump(self.current_state, f, indent=4)
            tmp_state.rename(STATE_FILE)

            # Sincronizar fondo actual para hyprlock en segundo plano de forma atómica (latest-wins)
            global _lock_wall_gen
            cache_wall = Path.home() / ".cache" / "current_wallpaper.jpg"
            wall_source = thumbnail_path if (thumbnail_path and os.path.exists(thumbnail_path)) else effective_path
            if wall_source and os.path.exists(wall_source) and not wall_source.lower().endswith((".mp4", ".mkv", ".webm")):
                with _lock_wall_lock:
                    _lock_wall_gen += 1
                    my_gen = _lock_wall_gen

                def _copy_lock_wall(src=wall_source, dst=cache_wall, gen=my_gen):
                    try:
                        with _lock_wall_lock:
                            if gen != _lock_wall_gen:
                                return
                        dst.parent.mkdir(parents=True, exist_ok=True)
                        fd, tmp_name = tempfile.mkstemp(prefix=".current_wallpaper.", suffix=".tmp", dir=str(dst.parent))
                        os.close(fd)
                        try:
                            shutil.copyfile(src, tmp_name)
                            with _lock_wall_lock:
                                if gen == _lock_wall_gen:
                                    os.replace(tmp_name, dst)
                                else:
                                    os.unlink(tmp_name)
                        except Exception:
                            try:
                                os.unlink(tmp_name)
                            except OSError:
                                pass
                    except Exception:
                        pass
                threading.Thread(target=_copy_lock_wall, daemon=True).start()
        except Exception as e:
            logging.error(f"Error saving state: {e}")

    def _terminate_process(self, proc):
        if not proc:
            return
        try:
            proc.terminate()
            proc.wait(timeout=0.3)
        except Exception:
            try:
                proc.kill()
            except Exception:
                pass

    def stop_monitor(self, monitor: str):
        with self.lock:
            p = self.running_processes.pop(monitor, None)
            self._terminate_process(p)

    def stop_static(self):
        with self.lock:
            p = self.static_process
            self.static_process = None
            self._terminate_process(p)

    def stop_mpvpaper_all(self):
        with self.lock:
            for p in list(self.running_processes.values()):
                self._terminate_process(p)
            self.running_processes.clear()

    def stop_awww(self):
        has_awww_sock = any(XDG_RUNTIME_DIR.glob("wayland-*-awww-daemon*.sock"))
        if has_awww_sock and shutil.which("awww"):
            try:
                subprocess.run(["awww", "kill"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=1.5)
            except Exception:
                pass

    def stop_gpu_wall(self):
        if shutil.which("saturno-wall-gpu"):
            try:
                subprocess.run(["saturno-wall-gpu", "kill"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=1.5)
            except Exception:
                pass

    def stop_all(self, user_requested: bool = False):
        with self.lock:
            self.stop_mpvpaper_all()
            self.stop_static()
            if user_requested:
                self.stop_awww()
                self.stop_gpu_wall()
            self.current_backend = None
            self.is_paused = False
            if user_requested:
                self.is_stopped = True

    def pause_all(self):
        with self.lock:
            if self.current_backend != "mpvpaper":
                return
            for p in self.running_processes.values():
                try:
                    p.send_signal(signal.SIGSTOP)
                except Exception:
                    pass
            self.is_paused = True

    def resume_all(self):
        with self.lock:
            if self.current_backend != "mpvpaper":
                self.is_paused = False
                return
            for p in self.running_processes.values():
                try:
                    p.send_signal(signal.SIGCONT)
                except Exception:
                    pass
            self.is_paused = False

    def toggle_pause(self):
        if self.current_backend != "mpvpaper":
            self.is_paused = False
            return "not_applicable"
        if self.is_paused:
            self.resume_all()
            return "resumed"
        else:
            self.pause_all()
            return "paused"

    def is_awww_alive(self) -> bool:
        if not shutil.which("awww"):
            return False
        try:
            res = subprocess.run(
                ["awww", "query"],
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                timeout=1.5,
                check=False,
            )
            return res.returncode == 0
        except Exception:
            return False

    def ensure_awww_daemon(self) -> bool:
        if self.is_awww_alive():
            return True
        if not shutil.which("awww-daemon"):
            return False
        try:
            sync_hyprland_env()
            subprocess.Popen(
                ["awww-daemon", "--format", "argb", "--quiet"],
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                start_new_session=True,
                env=os.environ.copy(),
            )
            for _ in range(25):
                time.sleep(0.1)
                if self.is_awww_alive():
                    return True
        except Exception as e:
            logging.error(f"Failed to start awww-daemon: {e}")
        return False

    def is_gpu_wall_alive(self) -> bool:
        sock_path = XDG_RUNTIME_DIR / "saturno-wall-gpu.sock"
        if not sock_path.exists():
            return False
        try:
            s = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
            s.settimeout(0.4)
            s.connect(str(sock_path))
            s.sendall(b"PING\n")
            resp = s.recv(64).decode("utf-8", errors="ignore")
            s.close()
            return resp.startswith("OK")
        except Exception:
            return False

    def ensure_gpu_wall_daemon(self) -> bool:
        with self.lock:
            if self.is_gpu_wall_alive():
                return True
            bin_path = shutil.which("saturno-wall-gpu")
            if not bin_path:
                return False
            try:
                sync_hyprland_env()
                subprocess.Popen(
                    [bin_path, "daemon"],
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL,
                    start_new_session=True,
                    env=os.environ.copy(),
                )
                for _ in range(30):
                    time.sleep(0.05)
                    if self.is_gpu_wall_alive():
                        return True
            except Exception as e:
                logging.error(f"Failed to start saturno-wall-gpu: {e}")
            return False

    def spawn_gpu(self, wallpaper_path: str, animate: bool = True) -> bool:
        if not self.ensure_gpu_wall_daemon():
            return False
        t_type = str(self.config.get("transition_type", "grow") or "grow") if animate else "none"
        dur = float(self.config.get("transition_duration", 0.65) or 0.65)
        angle = int(self.config.get("transition_angle", 30) or 30)
        pos = "center"
        if t_type in ("grow", "outer"):
            pos = self.get_cursor_transition_pos() if self.config.get("transition_from_cursor", True) else "center"
        try:
            abs_path = str(Path(wallpaper_path).resolve())
            sock_path = XDG_RUNTIME_DIR / "saturno-wall-gpu.sock"
            cmd_line = f"SET\t{t_type}\t{max(0.1, min(5.0, dur)):.2f}\t{pos}\t{angle}\t{abs_path}\n"
            resp = ""
            if sock_path.exists():
                s = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
                s.settimeout(4.0)
                s.connect(str(sock_path))
                s.sendall(cmd_line.encode("utf-8"))
                resp = s.recv(4096).decode("utf-8", errors="ignore").strip()
                s.close()
            else:
                res = subprocess.run(
                    [
                        "saturno-wall-gpu", "set", abs_path,
                        "--transition", t_type,
                        "--duration", f"{max(0.1, min(5.0, dur)):.2f}",
                        "--pos", pos,
                        "--angle", str(angle),
                    ],
                    capture_output=True,
                    text=True,
                    timeout=6,
                    env=os.environ.copy(),
                )
                resp = (res.stdout or res.stderr).strip() if res.returncode == 0 else f"ERR {res.stderr.strip()}"
            if not resp.startswith("OK"):
                logging.warning(f"saturno-wall-gpu set failed: {resp}")
                return False
            with self.lock:
                self.current_backend = "gpu"
                self.is_paused = False
            self.stop_static()
            self.stop_awww()
            self.stop_mpvpaper_all()
            logging.info(f"Applied wallpaper via saturno-wall-gpu (transition={t_type}, {resp})")
            return True
        except Exception as e:
            logging.error(f"Failed to apply wallpaper via saturno-wall-gpu: {e}")
            return False

    def get_cursor_transition_pos(self) -> str:
        try:
            cur = _hypr_socket_json("cursorpos")
            mons = _hypr_socket_json("monitors")
            if isinstance(cur, dict) and isinstance(mons, list) and "x" in cur and "y" in cur:
                focused = next((m for m in mons if m.get("focused")), mons[0] if mons else None)
                if focused:
                    scale = float(focused.get("scale") or 1.0) or 1.0
                    mx = float(focused.get("x", 0))
                    my = float(focused.get("y", 0))
                    mw = max(1.0, float(focused.get("width", 1920)) / scale)
                    mh = max(1.0, float(focused.get("height", 1080)) / scale)
                    rx = max(0.0, min(1.0, (float(cur["x"]) - mx) / mw))
                    ry = max(0.0, min(1.0, (float(cur["y"]) - my) / mh))
                    return f"{rx:.3f},{ry:.3f}"
        except Exception:
            pass
        return "center"

    def spawn_awww(self, wallpaper_path: str, animate: bool = True) -> bool:
        if not self.ensure_awww_daemon():
            return False
        t_type = str(self.config.get("transition_type", "gpu_fade") or "gpu_fade") if animate else "none"
        if t_type == "gpu_fade":
            t_type = "fade"
        cmd = [
            "awww", "img", str(wallpaper_path),
            "--resize", "crop",
            "--filter", str(self.config.get("awww_filter", "Bilinear") or "Bilinear"),
            "--transition-type", t_type,
        ]
        if t_type != "none":
            dur = float(self.config.get("transition_duration", 0.65) or 0.65)
            fps = int(self.config.get("transition_fps", 60) or 60)
            step = int(self.config.get("transition_step", 90) or 90)
            bezier = str(self.config.get("transition_bezier", ".54,0,.34,.99") or ".54,0,.34,.99")
            cmd.extend([
                "--transition-duration", f"{max(0.1, min(5.0, dur)):.2f}",
                "--transition-fps", str(max(15, min(240, fps))),
                "--transition-step", str(max(1, min(255, step))),
                "--transition-bezier", bezier,
            ])
            if t_type in ("wipe", "wave"):
                angle = int(self.config.get("transition_angle", 30) or 30)
                cmd.extend(["--transition-angle", str(angle)])
            elif t_type in ("grow", "outer"):
                pos = self.get_cursor_transition_pos() if self.config.get("transition_from_cursor", True) else "center"
                cmd.extend(["--transition-pos", pos, "--invert-y"])
        try:
            sync_hyprland_env()
            res = subprocess.run(cmd, capture_output=True, text=True, timeout=12, env=os.environ.copy())
            if res.returncode != 0:
                logging.warning(f"awww img failed ({res.returncode}): {res.stderr.strip()}")
                return False
            with self.lock:
                self.current_backend = "awww"
                self.is_paused = False
            self.stop_static()
            self.stop_gpu_wall()
            self.stop_mpvpaper_all()
            logging.info(f"Applied wallpaper via awww (transition={t_type})")
            return True
        except Exception as e:
            logging.error(f"Failed to apply wallpaper via awww: {e}")
            return False

    def spawn_swaybg(self, wallpaper_path: str, animate: bool = True) -> bool:
        mode = self.config.get("static_mode", "fill")
        cmd = ["swaybg", "-o", "*", "-i", wallpaper_path, "-m", mode]
        try:
            sync_hyprland_env()
            new_proc = subprocess.Popen(
                cmd,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                start_new_session=True,
                env=os.environ.copy()
            )
            time.sleep(0.08)
            if new_proc.poll() is not None:
                logging.warning(f"swaybg exited early with code {new_proc.returncode}, falling back to mpvpaper")
                return False

            with self.lock:
                old_static = self.static_process
                self.static_process = new_proc
                self.current_backend = "swaybg"
                self.is_paused = False

            def _cleanup_old() -> None:
                # Let Hyprland's GPU layersIn fade (~350ms) finish cleanly over the old wallpaper
                if animate:
                    time.sleep(0.5)
                self._terminate_process(old_static)
                self.stop_awww()
                self.stop_gpu_wall()
                self.stop_mpvpaper_all()

            threading.Thread(target=_cleanup_old, daemon=True).start()
            logging.info(f"Started swaybg on all outputs (PID: {new_proc.pid})")
            return True
        except Exception as e:
            logging.error(f"Failed to start swaybg: {e}")
            return False

    def spawn_mpvpaper(self, monitor: str, wallpaper_path: str):
        self.stop_monitor(monitor)

        cmd = ["mpvpaper"]
        if self.config.get("auto_pause", True):
            cmd.append("-p")
            auto_mode = self.config.get("auto_mode", "full")
            if auto_mode:
                cmd.extend(["-a", auto_mode])

        mpv_opts = self.config.get("mpv_options", "no-audio loop hwdec=auto scale=bilinear panscan=1.0")
        cmd.extend(["-o", mpv_opts, monitor, wallpaper_path])

        try:
            sync_hyprland_env()
            p = subprocess.Popen(
                cmd,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                start_new_session=True,
                env=os.environ.copy()
            )
            with self.lock:
                self.running_processes[monitor] = p
                self.current_backend = "mpvpaper"
            logging.info(f"Started mpvpaper on monitor {monitor} (PID: {p.pid})")
        except Exception as e:
            logging.error(f"Failed to start mpvpaper on {monitor}: {e}")

    def apply_wallpaper(self, wallpaper_path: str, wait_timeout=2, animate: bool = True, thumbnail_path: str | None = None) -> bool:
        self.is_stopped = False
        monitors = wait_for_monitors(timeout=wait_timeout)
        if not monitors:
            logging.error("Could not find any active Hyprland monitors.")
            return False

        backend = self.get_backend_for_path(wallpaper_path)
        if backend == "gpu":
            if self.spawn_gpu(wallpaper_path, animate=animate):
                return True
            logging.warning("Falling back from saturno-wall-gpu to awww/swaybg/mpvpaper.")
            if shutil.which("awww") and self.spawn_awww(wallpaper_path, animate=animate):
                return True
            if Path(wallpaper_path).suffix.lower() in STATIC_IMAGE_EXTS and shutil.which("swaybg"):
                if self.spawn_swaybg(wallpaper_path, animate=animate):
                    return True
        elif backend == "awww":
            if self.spawn_awww(wallpaper_path, animate=animate):
                return True
            logging.warning("Falling back from awww to swaybg/mpvpaper.")
            if Path(wallpaper_path).suffix.lower() in STATIC_IMAGE_EXTS and shutil.which("swaybg"):
                if self.spawn_swaybg(wallpaper_path, animate=animate):
                    return True
        elif backend == "swaybg":
            if self.spawn_swaybg(wallpaper_path, animate=animate):
                return True
            logging.warning("Falling back to mpvpaper after swaybg failure.")
        elif animate and thumbnail_path and Path(thumbnail_path).exists() and shutil.which("awww"):
            # Animate nicely into the video's first frame before starting mpvpaper
            self.spawn_awww(thumbnail_path, animate=True)

        for mon in monitors:
            self.spawn_mpvpaper(mon, wallpaper_path)
        self.stop_static()
        self.stop_awww()
        self.stop_gpu_wall()
        with self.lock:
            self.current_backend = "mpvpaper"
        return True

    def set_wallpaper(self, input_path: str) -> dict:
        self.config = load_config()
        path = Path(input_path).resolve()
        if not path.exists():
            return {"status": "error", "message": f"File does not exist: {path}"}

        backend = self.get_backend_for_path(str(path))
        if path.suffix.lower() in VIDEO_EXTS or backend == "mpvpaper":
            max_w = self.config.get("max_width", 1920)
            max_h = self.config.get("max_height", 1080)
            preset = self.config.get("ffmpeg_preset", "veryfast")
            crf = self.config.get("ffmpeg_crf", 20)
            try:
                effective_path, is_scaled, orig_res, eff_res = get_scaled_wallpaper(
                    path, max_w, max_h, preset, crf
                )
            except Exception as e:
                return {"status": "error", "message": f"Processing failed: {e}"}
        else:
            effective_path, is_scaled, orig_res, eff_res = str(path), False, (0, 0), (0, 0)

        stat = path.stat()
        thumb_hash = hashlib.sha256(f"{path}_{stat.st_size}_{stat.st_mtime}".encode()).hexdigest()[:16]
        thumbnail_file = THUMBNAIL_DIR / f"{path.stem}_{thumb_hash}.jpg"
        extract_thumbnail(Path(effective_path), thumbnail_file)

        success = self.apply_wallpaper(effective_path, wait_timeout=2, animate=True, thumbnail_path=str(thumbnail_file))
        if success:
            self.save_state(str(path), effective_path, is_scaled, orig_res, eff_res, str(thumbnail_file))
            if thumbnail_file.exists():
                t_type = str(self.config.get("transition_type", "gpu_fade") or "gpu_fade")
                if t_type == "gpu_fade":
                    colorgen_delay = 0.5
                elif t_type == "none":
                    colorgen_delay = 0.1
                else:
                    colorgen_delay = float(self.config.get("transition_duration", 0.65) or 0.65) + 0.15
                trigger_colorgen(thumbnail_file, self.config, delay_sec=colorgen_delay)
            return {
                "status": "ok",
                "original": str(path),
                "effective": effective_path,
                "thumbnail": str(thumbnail_file),
                "is_scaled": is_scaled,
                "original_resolution": f"{orig_res[0]}x{orig_res[1]}",
                "effective_resolution": f"{eff_res[0]}x{eff_res[1]}",
                "colorgen_triggered": self.config.get("enable_colorgen", True),
                "backend": self.current_backend,
                "monitors": self.get_active_monitors()
            }
        else:
            return {"status": "error", "message": "Failed to apply wallpaper to monitors (no active monitors found)."}

    def restore_wallpaper(self, wait_timeout=30) -> dict:
        self.load_state()
        if not self.current_state:
            return {"status": "error", "message": "No wallpaper state found to restore."}

        effective_path = self.current_state.get("effective_path")
        if not effective_path or not Path(effective_path).exists():
            original_path = self.current_state.get("original_path")
            if original_path and Path(original_path).exists():
                return self.set_wallpaper(original_path)
            return {"status": "error", "message": "Saved wallpaper files no longer exist."}

        success = self.apply_wallpaper(effective_path, wait_timeout=wait_timeout, animate=False)
        return {
            "status": "ok" if success else "error",
            "wallpaper": effective_path,
            "backend": self.current_backend,
            "monitors": self.get_active_monitors()
        }

    def rerun_colorgen(self) -> dict:
        self.load_state()
        thumb = self.current_state.get("thumbnail_path")
        if thumb and Path(thumb).exists():
            trigger_colorgen(Path(thumb), self.config)
            return {"status": "ok", "message": f"Colors generated from {thumb}"}
        eff = self.current_state.get("effective_path")
        if eff and Path(eff).exists():
            thumb_path = THUMBNAIL_DIR / f"{Path(eff).stem}_current.jpg"
            extract_thumbnail(Path(eff), thumb_path)
            trigger_colorgen(thumb_path, self.config)
            return {"status": "ok", "message": "Thumbnail created and colors generated."}
        return {"status": "error", "message": "No active wallpaper to generate colors from."}

    def start_watchdog(self):
        def watchdog_loop():
            while self.running:
                time.sleep(3)
                if self.is_paused or self.is_stopped:
                    continue
                effective_path = self.current_state.get("effective_path")
                if not effective_path or not Path(effective_path).exists():
                    continue

                monitors = get_hyprland_monitors()
                if not monitors:
                    continue

                backend = self.get_backend_for_path(effective_path)
                if backend == "gpu":
                    if not self.is_gpu_wall_alive():
                        logging.info("Watchdog restoring saturno-wall-gpu wallpaper...")
                        self.spawn_gpu(effective_path, animate=False)
                elif backend == "awww":
                    if not self.is_awww_alive():
                        logging.info("Watchdog restoring awww wallpaper...")
                        self.spawn_awww(effective_path, animate=False)
                elif backend == "swaybg":
                    with self.lock:
                        sp = self.static_process
                        has_mpv = bool(self.running_processes)
                    if sp is None or sp.poll() is not None:
                        logging.info("Watchdog restoring swaybg wallpaper...")
                        if not self.spawn_swaybg(effective_path):
                            self.apply_wallpaper(effective_path, wait_timeout=2, animate=False)
                    elif has_mpv:
                        self.stop_mpvpaper_all()
                else:
                    with self.lock:
                        has_static = self.static_process is not None
                    if has_static:
                        self.stop_static()
                    for mon in monitors:
                        with self.lock:
                            p = self.running_processes.get(mon)
                        if p is None or p.poll() is not None:
                            logging.info(f"Watchdog restoring mpvpaper on monitor {mon}...")
                            self.spawn_mpvpaper(mon, effective_path)

        t = threading.Thread(target=watchdog_loop, daemon=True)
        t.start()

    def start_hyprland_listener(self):
        def listener_thread():
            while self.running:
                sig = sync_hyprland_env()
                if not sig:
                    time.sleep(1)
                    continue

                sock_path = XDG_RUNTIME_DIR / "hypr" / sig / ".socket2.sock"
                if not sock_path.exists():
                    time.sleep(1)
                    continue

                try:
                    s = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
                    s.connect(str(sock_path))
                    with s, s.makefile("r", encoding="utf-8") as sock_file:
                        logging.info("Connected to Hyprland socket2 for events.")
                        for line in sock_file:
                            if not self.running:
                                break
                            line = line.strip()
                            if line.startswith("monitoradded>>"):
                                mon = line.split(">>")[1].strip()
                                time.sleep(0.5)
                                eff = self.current_state.get("effective_path")
                                if not self.is_stopped and eff and Path(eff).exists():
                                    b = self.get_backend_for_path(eff)
                                    if b == "gpu":
                                        self.spawn_gpu(eff, animate=False)
                                    elif b == "awww":
                                        self.spawn_awww(eff, animate=False)
                                    elif b == "swaybg":
                                        with self.lock:
                                            sp = self.static_process
                                        if sp is None or sp.poll() is not None:
                                            self.spawn_swaybg(eff)
                                    else:
                                        self.spawn_mpvpaper(mon, eff)
                            elif line.startswith("monitorremoved>>"):
                                mon = line.split(">>")[1].strip()
                                if self.current_backend == "mpvpaper":
                                    self.stop_monitor(mon)
                except Exception as e:
                    logging.debug(f"Hyprland socket2 disconnected: {e}")
                    time.sleep(1)

        t = threading.Thread(target=listener_thread, daemon=True)
        t.start()

    def run_ipc_server(self):
        # Acquire exclusive singleton lock so multiple daemons can never run concurrently
        LOCK_FILE.parent.mkdir(parents=True, exist_ok=True)
        instance_lock_fh = open(LOCK_FILE, "a+")
        try:
            fcntl.flock(instance_lock_fh.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            instance_lock_fh.close()
            print("An instance of mpvpaper-daemon is already running.")
            sys.exit(0)
        instance_lock_fh.seek(0)
        instance_lock_fh.truncate()
        instance_lock_fh.write(f"{os.getpid()}\n")
        instance_lock_fh.flush()

        SOCKET_FILE.unlink(missing_ok=True)
        PID_FILE.unlink(missing_ok=True)

        try:
            with open(PID_FILE, "w") as f:
                f.write(str(os.getpid()))
        except Exception:
            pass

        server_sock = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        server_sock.bind(str(SOCKET_FILE))
        server_sock.listen(16)

        self.start_hyprland_listener()
        self.start_watchdog()

        threading.Thread(target=lambda: self.restore_wallpaper(wait_timeout=30), daemon=True).start()

        def cleanup_handler(signum, frame):
            logging.info("Shutting down daemon...")
            self.running = False
            self.stop_all()
            try:
                server_sock.close()
            except Exception:
                pass
            SOCKET_FILE.unlink(missing_ok=True)
            PID_FILE.unlink(missing_ok=True)
            try:
                fcntl.flock(instance_lock_fh.fileno(), fcntl.LOCK_UN)
                instance_lock_fh.close()
            except Exception:
                pass
            sys.exit(0)

        signal.signal(signal.SIGINT, cleanup_handler)
        signal.signal(signal.SIGTERM, cleanup_handler)

        logging.info("mpvpaper-daemon started successfully.")

        def handle_client(conn):
            with conn:
                try:
                    data = conn.recv(4096).decode("utf-8").strip()
                    if not data:
                        return
                    req = json.loads(data)
                    cmd = req.get("command")
                    resp = {}

                    if cmd == "ping":
                        resp = {"status": "ok", "message": "pong"}
                    elif cmd == "set":
                        with self._set_lock:
                            resp = self.set_wallpaper(req.get("path", ""))
                    elif cmd == "restore":
                        with self._set_lock:
                            resp = self.restore_wallpaper(wait_timeout=2)
                    elif cmd == "colorgen":
                        resp = self.rerun_colorgen()
                    elif cmd == "stop":
                        self.stop_all(user_requested=True)
                        resp = {"status": "ok", "message": "Wallpaper stopped."}
                    elif cmd == "pause":
                        self.pause_all()
                        resp = {"status": "ok", "message": "Wallpaper paused."}
                    elif cmd == "resume":
                        self.resume_all()
                        resp = {"status": "ok", "message": "Wallpaper resumed."}
                    elif cmd == "toggle":
                        new_st = self.toggle_pause()
                        resp = {"status": "ok", "state": new_st}
                    elif cmd == "status":
                        resp = {
                            "status": "ok",
                            "pid": os.getpid(),
                            "backend": self.current_backend,
                            "is_paused": self.is_paused,
                            "active_monitors": self.get_active_monitors(),
                            "state": self.current_state
                        }
                    elif cmd == "kill":
                        conn.sendall(json.dumps({"status": "ok", "message": "Daemon shutting down."}).encode("utf-8"))
                        os.kill(os.getpid(), signal.SIGTERM)
                        return
                    else:
                        resp = {"status": "error", "message": f"Unknown command: {cmd}"}

                    conn.sendall(json.dumps(resp).encode("utf-8"))
                except Exception as e:
                    try:
                        conn.sendall(json.dumps({"status": "error", "message": str(e)}).encode("utf-8"))
                    except Exception:
                        pass

        while self.running:
            try:
                conn, _ = server_sock.accept()
                threading.Thread(target=handle_client, args=(conn,), daemon=True).start()
            except Exception as e:
                if self.running:
                    logging.error(f"Socket error: {e}")

# Client CLI
def send_command(cmd_dict: dict, autostart: bool = True) -> dict:
    if not is_daemon_alive() and autostart:
        sync_hyprland_env()
        subprocess.Popen(
            [sys.executable, str(Path(__file__).resolve()), "daemon"],
            start_new_session=True,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            env=os.environ.copy()
        )
        for _ in range(30):
            time.sleep(0.1)
            if is_daemon_alive():
                break

    if not is_daemon_alive():
        return {"status": "error", "message": "Daemon is not running and failed to start."}

    try:
        s = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        s.settimeout(60)
        s.connect(str(SOCKET_FILE))
        with s:
            s.sendall(json.dumps(cmd_dict).encode("utf-8"))
            data = s.recv(8192).decode("utf-8")
            if data:
                return json.loads(data)
    except Exception as e:
        return {"status": "error", "message": f"Could not communicate with daemon: {e}"}
    return {"status": "error", "message": "No response from daemon."}

def main():
    parser = argparse.ArgumentParser(
        description="mpvpaper-daemon: Control video & image wallpapers with automatic 4K->1080p downscaling, colorgen integration, and boot persistence."
    )
    subparsers = parser.add_subparsers(dest="command")

    subparsers.add_parser("daemon", help="Run the daemon process (foreground).")
    subparsers.add_parser("start", help="Start the daemon in the background.")

    set_parser = subparsers.add_parser("set", help="Set wallpaper (scales down if needed and updates colorgen).")
    set_parser.add_argument("path", help="Path to the video or image wallpaper.")

    subparsers.add_parser("colorgen", help="Re-generate and apply system colors from current wallpaper.")
    subparsers.add_parser("restore", help="Restore the saved wallpaper on all monitors.")
    subparsers.add_parser("status", help="Get current daemon and wallpaper status.")
    subparsers.add_parser("stop", help="Stop mpvpaper wallpaper.")
    subparsers.add_parser("pause", help="Pause wallpaper video.")
    subparsers.add_parser("resume", help="Resume wallpaper video.")
    subparsers.add_parser("toggle", help="Toggle pause/resume.")
    subparsers.add_parser("kill", help="Terminate the daemon.")

    args = parser.parse_args()

    logging.basicConfig(level=logging.INFO, format="[mpvpaper-daemon] %(levelname)s: %(message)s")

    if args.command == "daemon":
        daemon = MpvpaperDaemon()
        daemon.run_ipc_server()
    elif args.command == "start":
        res = send_command({"command": "status"}, autostart=True)
        if res.get("status") == "ok":
            print("mpvpaper-daemon is running.")
        else:
            print(f"Failed to start: {res.get('message')}")
    elif args.command == "set":
        file_path = Path(args.path).resolve()
        if not file_path.exists():
            print(f"Error: File '{args.path}' not found.")
            sys.exit(1)
        print(f"Applying wallpaper: {file_path}")
        res = send_command({"command": "set", "path": str(file_path)})
        if res.get("status") == "ok":
            if res.get("is_scaled"):
                print(f"✓ Scaled to 1080p: {res.get('effective')}")
                print(f"  (Original: {res.get('original_resolution')} -> Optimized: {res.get('effective_resolution')})")
            else:
                print(f"✓ Applied directly: {res.get('original')}")
            if res.get("colorgen_triggered"):
                print(f"✓ Colorgen triggered (Thumbnail: {res.get('thumbnail')})")
            if res.get("backend"):
                print(f"✓ Backend: {res.get('backend')}")
            print(f"✓ Active on monitors: {', '.join(res.get('monitors', []))}")
        else:
            print(f"✗ Failed: {res.get('message')}")
            sys.exit(1)
    elif args.command == "colorgen":
        res = send_command({"command": "colorgen"})
        print(res.get("message", res.get("status", "Done")))
    elif args.command == "restore":
        res = send_command({"command": "restore"})
        print(res.get("message", "Wallpaper restored."))
    elif args.command == "status":
        res = send_command({"command": "status"}, autostart=False)
        if res.get("status") == "ok":
            print("mpvpaper-daemon Status: ACTIVE")
            print(f"PID: {res.get('pid')}")
            print(f"Backend: {res.get('backend') or 'none'}")
            print(f"Paused: {res.get('is_paused')}")
            print(f"Monitors: {', '.join(res.get('active_monitors', []))}")
            state = res.get("state", {})
            if state:
                print("\nCurrent Wallpaper State:")
                print(f"  Original Path: {state.get('original_path')}")
                print(f"  Active Path:   {state.get('effective_path')}")
                print(f"  Thumbnail:     {state.get('thumbnail_path')}")
                print(f"  Scaled:        {state.get('is_scaled')} ({state.get('original_resolution')} -> {state.get('effective_resolution')})")
                print(f"  Last updated:  {state.get('updated_at')}")
            else:
                print("\nNo wallpaper currently saved in state.")
        else:
            print("mpvpaper-daemon Status: INACTIVE")
    elif args.command in ("stop", "pause", "resume", "toggle", "kill"):
        res = send_command({"command": args.command})
        print(res.get("message", res.get("status", "Done")))
    else:
        parser.print_help()

if __name__ == "__main__":
    main()
