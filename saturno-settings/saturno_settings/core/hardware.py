"""Fast, cached hardware capability detection for Turing / Saturno Settings.

Reads `/sys`, `/dev`, `/proc`, and `PATH` directly (no slow subprocesses) so each
Settings module only displays options supported by the current computer.
"""

from __future__ import annotations

import os
import re
import shutil
from functools import lru_cache
from pathlib import Path

# Common USB vendor IDs for dedicated fingerprint readers (match only known IDs).
_FINGERPRINT_USB_VENDORS = frozenset({
    "06cb",  # Synaptics
    "08ff",  # AuthenTec
    "10a5",  # Fingerprint Cards
    "138a",  # Validity Sensors
    "147e",  # Upek
    "1c7a",  # LighTuning
    "27c6",  # Goodix
    "2808",  # FocalTech
})


@lru_cache(maxsize=1)
def has_battery() -> bool:
    """Return True if at least one real system Battery exists in /sys/class/power_supply."""
    root = Path("/sys/class/power_supply")
    if not root.is_dir():
        return False
    for entry in root.iterdir():
        tfile = entry / "type"
        try:
            if tfile.is_file() and tfile.read_text(encoding="utf-8", errors="ignore").strip().lower() == "battery":
                return True
        except OSError:
            continue
    return False


@lru_cache(maxsize=1)
def has_backlight() -> bool:
    """Return True if an internal backlight interface exists in /sys/class/backlight."""
    root = Path("/sys/class/backlight")
    if not root.is_dir():
        return False
    try:
        return any(root.iterdir())
    except OSError:
        return False


@lru_cache(maxsize=1)
def has_power_profiles() -> bool:
    """Return True if powerprofilesctl is installed."""
    return shutil.which("powerprofilesctl") is not None


@lru_cache(maxsize=1)
def has_bluetooth() -> bool:
    """Return True if at least one Bluetooth controller (hci*) is present."""
    root = Path("/sys/class/bluetooth")
    if not root.is_dir():
        return False
    try:
        return any(p.name.startswith("hci") for p in root.iterdir())
    except OSError:
        return False


@lru_cache(maxsize=1)
def has_wifi() -> bool:
    """Return True if at least one wireless network interface is present."""
    root = Path("/sys/class/net")
    if not root.is_dir():
        return False
    try:
        return any((p / "wireless").exists() for p in root.iterdir())
    except OSError:
        return False


@lru_cache(maxsize=1)
def has_camera() -> bool:
    """Return True if a V4L2 camera device (/dev/video*) exists."""
    dev = Path("/dev")
    try:
        return any(dev.glob("video*"))
    except OSError:
        return False


@lru_cache(maxsize=1)
def has_fingerprint() -> bool:
    """Return True if a fingerprint reader or fprintd daemon is available."""
    if shutil.which("fprintd-list") is not None:
        return True
    usb_root = Path("/sys/bus/usb/devices")
    if not usb_root.is_dir():
        return False
    for dev in usb_root.iterdir():
        vf = dev / "idVendor"
        if not vf.is_file():
            continue
        try:
            vid = vf.read_text(encoding="utf-8", errors="ignore").strip().lower()
            if vid in _FINGERPRINT_USB_VENDORS:
                return True
        except OSError:
            continue
    return False


@lru_cache(maxsize=1)
def has_face_unlock() -> bool:
    """Return True only when a camera AND Howdy face unlock are present."""
    if not has_camera():
        return False
    return shutil.which("howdy") is not None or Path("/etc/howdy").is_dir()


@lru_cache(maxsize=1)
def has_accelerometer() -> bool:
    """Return True if an IIO accelerometer sensor is present (auto-rotation)."""
    root = Path("/sys/bus/iio/devices")
    if not root.is_dir():
        return False
    try:
        for dev in root.iterdir():
            if any(dev.glob("in_accel_*")):
                return True
    except OSError:
        pass
    return False


@lru_cache(maxsize=1)
def has_yogabook_deck() -> bool:
    """Return True on Lenovo Yoga Book dual-screen laptops (or env override)."""
    env_flag = os.environ.get("TURING_HAS_YOGABOOK_DECK")
    if env_flag == "1":
        return True
    if env_flag == "0":
        return False
    prod = Path("/sys/class/dmi/id/product_name")
    try:
        if prod.is_file():
            name = prod.read_text(encoding="utf-8", errors="ignore")
            return bool(re.search(r"yoga.*book|82yq|83ff", name, re.IGNORECASE))
    except OSError:
        pass
    return False


@lru_cache(maxsize=1)
def has_touchscreen() -> bool:
    """Return True if a touchscreen input device is exposed by the kernel."""
    p = Path("/proc/bus/input/devices")
    try:
        if not p.is_file():
            return False
        text = p.read_text(encoding="utf-8", errors="ignore").lower()
        return "touchscreen" in text or "elan" in text and "touch" in text
    except OSError:
        return False


def detect_hardware() -> dict[str, bool]:
    """Return a summary dictionary of all detected hardware capabilities."""
    return {
        "battery": has_battery(),
        "backlight": has_backlight(),
        "power_profiles": has_power_profiles(),
        "bluetooth": has_bluetooth(),
        "wifi": has_wifi(),
        "camera": has_camera(),
        "fingerprint": has_fingerprint(),
        "face_unlock": has_face_unlock(),
        "accelerometer": has_accelerometer(),
        "yogabook_deck": has_yogabook_deck(),
        "touchscreen": has_touchscreen(),
    }
