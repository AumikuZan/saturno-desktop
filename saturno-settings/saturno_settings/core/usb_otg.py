"""USB & OTG peripheral discovery, UDisks2 storage control, and MTP phone integration."""

from __future__ import annotations

import json
import os
import re
from pathlib import Path

import gi

gi.require_version("Gio", "2.0")
gi.require_version("GLib", "2.0")
from gi.repository import Gio, GLib

from .runner import launch_detached, run_cmd

SATURNO_CONFIG_DIR = Path.home() / ".config" / "saturno-settings"
USB_OTG_PREFS_FILE = SATURNO_CONFIG_DIR / "usb_otg_prefs.json"

USB_OTG_MODES: list[tuple[str, str]] = [
    ("mtp", "Transferencia de archivos (MTP / OTG)"),
    ("storage", "Almacenamiento masivo (UDisks2)"),
    ("charge", "Solo carga (sin montaje automático)"),
]

DEFAULT_USB_OTG_PREFS: dict[str, object] = {
    "default_mode": "mtp",
    "auto_mount_otg": True,
    "show_internal": False,
}

KMTPD_BUS_NAME = "org.kde.kmtpd5"
KMTPD_ROOT_PATH = "/modules/kmtpd"
KMTPD_DAEMON_IFACE = "org.kde.kmtp.Daemon"
KMTPD_DEVICE_IFACE = "org.kde.kmtp.Device"
KMTPD_STORAGE_IFACE = "org.kde.kmtp.Storage"
DBUS_PROPS_IFACE = "org.freedesktop.DBus.Properties"

_MOUNTABLE_FSTYPES_SKIP = {"swap", "linux_raid_member", "LVM2_member", "crypto_LUKS", ""}

_MOBILE_VENDORS = {
    "04e8",  # Samsung
    "18d1",  # Google
    "2717",  # Xiaomi
    "2a70",  # OnePlus
    "05ac",  # Apple
    "22b8",  # Motorola
    "12d1",  # Huawei
    "0bb4",  # HTC
    "0fce",  # Sony Mobile
    "1004",  # LG
    "2b4c",  # Nothing / Oppo family
    "22d9",  # OPPO / Realme
    "2d95",  # vivo
    "0b05",  # ASUS
}

_NET_DRIVERS = {
    "rndis_host",
    "cdc_ether",
    "cdc_ncm",
    "cdc_mbim",
    "ipheth",
    "r8152",
    "ax88179_178a",
    "asix",
    "smsc95xx",
    "qmi_wwan",
}

_SERIAL_DRIVERS = {
    "cdc_acm",
    "ch341",
    "cp210x",
    "ftdi_sio",
    "pl2303",
    "option",
    "qcserial",
}


def _atomic_write_text(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(text, encoding="utf-8")
    os.replace(tmp, path)


def load_usb_otg_prefs(path: Path = USB_OTG_PREFS_FILE) -> dict:
    """Load saved USB/OTG preferences with safe defaults."""
    prefs = dict(DEFAULT_USB_OTG_PREFS)
    valid_modes = {k for k, _ in USB_OTG_MODES}
    try:
        if path.exists():
            raw = json.loads(path.read_text(encoding="utf-8"))
            if isinstance(raw, dict):
                if raw.get("default_mode") in valid_modes:
                    prefs["default_mode"] = raw["default_mode"]
                for bkey in ("auto_mount_otg", "show_internal"):
                    if bkey in raw:
                        prefs[bkey] = bool(raw[bkey])
    except Exception:
        pass
    return prefs


def save_usb_otg_prefs(prefs: dict, path: Path = USB_OTG_PREFS_FILE) -> dict:
    """Persist USB/OTG preferences atomically."""
    valid_modes = {k for k, _ in USB_OTG_MODES}
    mode = str(prefs.get("default_mode") or "mtp")
    if mode not in valid_modes:
        mode = "mtp"
    clean = {
        "default_mode": mode,
        "auto_mount_otg": bool(prefs.get("auto_mount_otg", True)),
        "show_internal": bool(prefs.get("show_internal", False)),
    }
    _atomic_write_text(path, json.dumps(clean, indent=2) + "\n")
    return clean


def apply_automount_gsettings(enabled: bool) -> None:
    """Best-effort sync of GNOME/GTK media-handling automount keys."""
    val = "true" if enabled else "false"
    run_cmd(["gsettings", "set", "org.gnome.desktop.media-handling", "automount", val], timeout=2.0)


def format_usb_speed(speed_raw: str) -> str:
    """Convert sysfs USB speed (Mbps) into a human-friendly USB generation string."""
    try:
        mbps = float(speed_raw)
    except (TypeError, ValueError):
        return "USB"
    if mbps >= 20000:
        return "USB 3.2 Gen 2x2 (20 Gbps)"
    if mbps >= 10000:
        return "USB 3.1 (10 Gbps)"
    if mbps >= 5000:
        return "USB 3.0 (5 Gbps)"
    if mbps >= 480:
        return "USB 2.0 (480 Mbps)"
    if mbps >= 12:
        return "USB 1.1 (12 Mbps)"
    if mbps > 0:
        return f"USB 1.0 ({mbps:g} Mbps)"
    return "USB"


def _read_sysfs_text(path: Path) -> str:
    try:
        return path.read_text(encoding="utf-8", errors="ignore").strip()
    except Exception:
        return ""


def _parse_lsusb_names() -> dict[tuple[int, int], str]:
    """Return {(bus, dev): description} from lsusb for human-readable USB IDs fallback."""
    ok, out, _ = run_cmd(["lsusb"], timeout=2.0)
    if not ok or not out:
        return {}
    mapping: dict[tuple[int, int], str] = {}
    pat = re.compile(r"^Bus\s+(\d+)\s+Device\s+(\d+):\s+ID\s+[0-9a-fA-F]{4}:[0-9a-fA-F]{4}\s*(.*)$")
    for line in out.splitlines():
        m = pat.match(line.strip())
        if not m:
            continue
        bus = int(m.group(1))
        dev = int(m.group(2))
        desc = m.group(3).strip()
        if desc:
            mapping[(bus, dev)] = desc
    return mapping


def _collect_usb_block_disks(sys_block_root: Path = Path("/sys/block")) -> dict[str, list[dict]]:
    """Map USB port id (e.g. '1-8') -> list of disk dicts with partitions."""
    ok, out, _ = run_cmd(
        [
            "lsblk",
            "-J",
            "-o",
            "NAME,PATH,SIZE,FSTYPE,LABEL,MOUNTPOINT,TRAN,RM,HOTPLUG,MODEL,VENDOR,TYPE",
        ],
        timeout=3.0,
    )
    if not ok or not out:
        return {}
    try:
        parsed = json.loads(out)
    except Exception:
        return {}

    disks_by_port: dict[str, list[dict]] = {}
    port_re = re.compile(r"/usb\d+/([^/]+?)(?:/\1:|$)")

    for blk in parsed.get("blockdevices") or []:
        if blk.get("type") != "disk":
            continue
        name = str(blk.get("name") or "")
        if not name:
            continue
        tran = str(blk.get("tran") or "").lower()
        sys_entry = sys_block_root / name
        resolved = ""
        try:
            resolved = str(sys_entry.resolve())
        except Exception:
            pass

        if tran != "usb" and "/usb" not in resolved:
            continue

        # Extract the deepest USB device port along the sysfs chain (handles hubs like 1-2/1-2.3)
        usb_port = ""
        usb_parts = [
            seg
            for seg in resolved.split("/")
            if re.match(r"^\d+-\d+(?:\.\d+)*$", seg)
        ]
        if usb_parts:
            usb_port = usb_parts[-1]
        else:
            m = port_re.search(resolved)
            if m:
                usb_port = m.group(1)
        if not usb_port:
            continue

        partitions: list[dict] = []
        raw_children = blk.get("children") or []
        if raw_children:
            for ch in raw_children:
                fstype = str(ch.get("fstype") or "")
                part_path = str(ch.get("path") or f"/dev/{ch.get('name', '')}")
                partitions.append(
                    {
                        "name": str(ch.get("name") or ""),
                        "path": part_path,
                        "size": str(ch.get("size") or ""),
                        "fstype": fstype,
                        "label": str(ch.get("label") or ""),
                        "mountpoint": str(ch.get("mountpoint") or ""),
                        "mountable": fstype not in _MOUNTABLE_FSTYPES_SKIP,
                    }
                )
        elif blk.get("fstype"):
            fstype = str(blk.get("fstype") or "")
            partitions.append(
                {
                    "name": name,
                    "path": str(blk.get("path") or f"/dev/{name}"),
                    "size": str(blk.get("size") or ""),
                    "fstype": fstype,
                    "label": str(blk.get("label") or ""),
                    "mountpoint": str(blk.get("mountpoint") or ""),
                    "mountable": fstype not in _MOUNTABLE_FSTYPES_SKIP,
                }
            )

        disks_by_port.setdefault(usb_port, []).append(
            {
                "name": name,
                "path": str(blk.get("path") or f"/dev/{name}"),
                "size": str(blk.get("size") or ""),
                "model": str(blk.get("model") or "").strip(),
                "vendor": str(blk.get("vendor") or "").strip(),
                "removable": bool(blk.get("rm") or blk.get("hotplug")),
                "partitions": partitions,
            }
        )
    return disks_by_port


def query_kmtpd_devices() -> tuple[bool, list[dict]]:
    """Query KDE kmtpd5 on session D-Bus for connected MTP phones/tablets."""
    try:
        bus = Gio.bus_get_sync(Gio.BusType.SESSION, None)
    except Exception:
        return False, []

    try:
        res = bus.call_sync(
            KMTPD_BUS_NAME,
            KMTPD_ROOT_PATH,
            KMTPD_DAEMON_IFACE,
            "listDevices",
            None,
            GLib.VariantType("(ao)"),
            Gio.DBusCallFlags.NONE,
            1500,
            None,
        )
    except Exception:
        return False, []

    obj_paths = list(res.unpack()[0])
    devices: list[dict] = []
    for obj_path in obj_paths:
        friendly = ""
        udi = ""
        try:
            props_res = bus.call_sync(
                KMTPD_BUS_NAME,
                obj_path,
                DBUS_PROPS_IFACE,
                "GetAll",
                GLib.Variant("(s)", (KMTPD_DEVICE_IFACE,)),
                GLib.VariantType("(a{sv})"),
                Gio.DBusCallFlags.NONE,
                1200,
                None,
            )
            props = props_res.unpack()[0]
            friendly = str(props.get("friendlyName") or "").strip()
            udi = str(props.get("udi") or "").strip()
        except Exception:
            pass

        storages: list[str] = []
        try:
            st_res = bus.call_sync(
                KMTPD_BUS_NAME,
                obj_path,
                KMTPD_DEVICE_IFACE,
                "listStorages",
                None,
                GLib.VariantType("(ao)"),
                Gio.DBusCallFlags.NONE,
                1500,
                None,
            )
            for st_path in st_res.unpack()[0]:
                try:
                    sp = bus.call_sync(
                        KMTPD_BUS_NAME,
                        st_path,
                        DBUS_PROPS_IFACE,
                        "Get",
                        GLib.Variant("(ss)", (KMTPD_STORAGE_IFACE, "description")),
                        GLib.VariantType("(v)"),
                        Gio.DBusCallFlags.NONE,
                        1000,
                        None,
                    )
                    desc = str(sp.unpack()[0] or "").strip()
                    if desc:
                        storages.append(desc)
                except Exception:
                    pass
        except Exception:
            pass

        uri = f"mtp:/{friendly}/" if friendly else "mtp:/"
        devices.append(
            {
                "object_path": obj_path,
                "friendly_name": friendly or "Dispositivo MTP",
                "udi": udi,
                "storages": storages,
                "uri": uri,
            }
        )
    return True, devices


def _extract_active_bracket_token(raw: str) -> str:
    """Extract active '[token]' from sysfs Type-C role strings like '[host] device'."""
    m = re.search(r"\[([^\]]+)\]", raw or "")
    if m:
        return m.group(1).strip()
    return (raw or "").strip()


def query_otg_controllers(
    typec_root: Path = Path("/sys/class/typec"),
    role_root: Path = Path("/sys/class/usb_role"),
) -> list[dict]:
    """Detect USB-C / OTG dual-role controllers if exposed by the kernel."""
    roles: list[dict] = []
    if role_root.exists():
        for entry in sorted(role_root.iterdir()):
            role_val = _extract_active_bracket_token(_read_sysfs_text(entry / "role"))
            if role_val:
                roles.append({"name": entry.name, "role": role_val, "kind": "usb_role"})
    if typec_root.exists():
        for entry in sorted(typec_root.iterdir()):
            if not re.match(r"^port\d+$", entry.name):
                continue
            data_role = _extract_active_bracket_token(_read_sysfs_text(entry / "data_role"))
            power_role = _extract_active_bracket_token(_read_sysfs_text(entry / "power_role"))
            if data_role or power_role:
                roles.append(
                    {
                        "name": entry.name,
                        "role": data_role or power_role,
                        "power_role": power_role,
                        "kind": "typec",
                    }
                )
    return roles


def classify_usb_device(
    *,
    vid: str,
    dev_class: str,
    product: str,
    manufacturer: str,
    interfaces: list[dict],
    disks: list[dict],
    mtp_info: dict | None,
) -> tuple[str, str, str, bool, int]:
    """Return (category_key, category_label, icon_name, is_internal, sort_priority)."""
    low_name = f"{manufacturer} {product}".lower()
    iface_classes = {i.get("cls", "") for i in interfaces}
    iface_drivers = {i.get("driver", "") for i in interfaces if i.get("driver")}
    iface_strings = " ".join(i.get("label", "") for i in interfaces).lower()

    if mtp_info is not None:
        return ("phone_mtp", "Teléfono / MTP (OTG)", "phone-symbolic", False, 0)

    if (
        "mtp" in iface_strings
        or "ptp" in iface_strings
        or "adb" in iface_strings
        or "android" in low_name
        or "galaxy" in low_name
        or "iphone" in low_name
        or "ipad" in low_name
        or ("06" in iface_classes and vid in _MOBILE_VENDORS)
    ):
        return ("phone_mtp", "Teléfono / MTP (OTG)", "phone-symbolic", False, 0)

    if disks or "08" in iface_classes or iface_drivers & {"usb-storage", "uas"}:
        return ("storage", "Almacenamiento USB / OTG", "drive-removable-media-symbolic", False, 1)

    if "01" in iface_classes or "snd-usb-audio" in iface_drivers:
        icon = "audio-headphones-symbolic" if any(k in low_name for k in ("head", "auric", "dac", "mic")) else "audio-card-symbolic"
        return ("audio", "Audio USB", icon, False, 2)

    if "0e" in iface_classes or "uvcvideo" in iface_drivers:
        is_int = "integrated" in low_name or "built-in" in low_name
        return ("camera", "Cámara USB", "camera-web-symbolic", is_int, 3)

    if iface_drivers & _NET_DRIVERS or ("02" in iface_classes and "0a" in iface_classes):
        return ("network", "Red / Tethering USB", "network-wired-symbolic", False, 3)

    if "03" in iface_classes or any(d.startswith("usbhid") or d.startswith("hid") for d in iface_drivers) or "xpad" in iface_drivers:
        protocols = {i.get("proto", "") for i in interfaces if i.get("cls") == "03"}
        if any(k in low_name for k in ("gamepad", "controller", "xbox", "dualsense", "dualshock", "joystick")) or "xpad" in iface_drivers:
            icon = "input-gaming-symbolic"
            label = "Control / Gamepad USB"
        elif "mouse" in low_name or "raton" in low_name or ("02" in protocols and "01" not in protocols):
            icon = "input-mouse-symbolic"
            label = "Ratón USB"
        elif "keyboard" in low_name or "teclado" in low_name or ("01" in protocols and "02" not in protocols):
            icon = "input-keyboard-symbolic"
            label = "Teclado USB"
        elif "dongle" in low_name or "receiver" in low_name or "unifying" in low_name or "2.4g" in low_name:
            icon = "input-mouse-symbolic"
            label = "Receptor inalámbrico USB"
        else:
            icon = "preferences-desktop-peripherals-symbolic"
            label = "Periférico HID"
        return ("input", label, icon, False, 4)

    if iface_drivers & _SERIAL_DRIVERS:
        return ("serial", "Puerto serie / OTG", "utilities-terminal-symbolic", False, 5)

    if "07" in iface_classes or "usblp" in iface_drivers:
        return ("printer", "Impresora USB", "printer-symbolic", False, 5)

    if "btusb" in iface_drivers or (dev_class == "e0" and "e0" in iface_classes):
        return ("bluetooth", "Controlador Bluetooth USB", "bluetooth-symbolic", True, 8)

    if dev_class == "09" or "09" in iface_classes or "hub" in iface_drivers:
        return ("hub", "Hub USB", "drive-multidisk-symbolic", True, 9)

    return ("other", "Dispositivo USB", "drive-removable-media-symbolic", False, 6)


def _match_mtp_to_usb(
    mtp_devices: list[dict],
    port: str,
    busnum: int,
    devnum: int,
    serial: str,
    product: str,
    vid: str,
    interfaces: list[dict],
    used_indices: set[int],
) -> dict | None:
    """Best-effort match between a sysfs USB device and a kmtpd5 MTP device."""
    bus_dev_tokens = (
        f"usb{busnum}/{busnum:03d}_{devnum:03d}",
        f"{busnum:03d}/{devnum:03d}",
        f"/{port}",
    )
    iface_text = " ".join(i.get("label", "") for i in interfaces).lower()
    looks_mtp = "mtp" in iface_text or "ptp" in iface_text or vid in _MOBILE_VENDORS

    for idx, mtp in enumerate(mtp_devices):
        if idx in used_indices:
            continue
        udi = str(mtp.get("udi") or "")
        friendly = str(mtp.get("friendly_name") or "").lower()
        if serial and len(serial) >= 6 and serial in udi:
            used_indices.add(idx)
            return mtp
        if any(tok in udi for tok in bus_dev_tokens):
            used_indices.add(idx)
            return mtp
        if product and friendly and (product.lower() in friendly or friendly in product.lower()):
            used_indices.add(idx)
            return mtp

    if looks_mtp:
        for idx, mtp in enumerate(mtp_devices):
            if idx in used_indices:
                used_indices.add(idx)
                return mtp
    return None


def scan_usb_otg_state(
    sys_usb_root: Path = Path("/sys/bus/usb/devices"),
    sys_block_root: Path = Path("/sys/block"),
) -> dict:
    """Scan all USB/OTG devices, correlated UDisks2/lsblk partitions, MTP phones, and preferences."""
    prefs = load_usb_otg_prefs()
    lsusb_names = _parse_lsusb_names()
    disks_by_port = _collect_usb_block_disks(sys_block_root=sys_block_root)
    kmtpd_ready, mtp_devices = query_kmtpd_devices()
    otg_roles = query_otg_controllers()

    devices: list[dict] = []
    used_mtp_indices: set[int] = set()

    if sys_usb_root.exists():
        for entry in sorted(sys_usb_root.iterdir(), key=lambda p: p.name):
            name = entry.name
            if ":" in name or name.startswith("usb"):
                continue
            vid = _read_sysfs_text(entry / "idVendor").lower()
            pid = _read_sysfs_text(entry / "idProduct").lower()
            if not vid or not pid:
                continue

            busnum = int(_read_sysfs_text(entry / "busnum") or "0")
            devnum = int(_read_sysfs_text(entry / "devnum") or "0")
            manufacturer = _read_sysfs_text(entry / "manufacturer")
            product = _read_sysfs_text(entry / "product")
            serial = _read_sysfs_text(entry / "serial")
            speed_raw = _read_sysfs_text(entry / "speed")
            max_power = _read_sysfs_text(entry / "bMaxPower")
            dev_class = _read_sysfs_text(entry / "bDeviceClass").lower()
            authorized = _read_sysfs_text(entry / "authorized") != "0"
            power_control = _read_sysfs_text(entry / "power" / "control") or "auto"
            runtime_status = _read_sysfs_text(entry / "power" / "runtime_status") or "active"

            interfaces: list[dict] = []
            for sub in sorted(entry.glob(f"{name}:*")):
                cls = _read_sysfs_text(sub / "bInterfaceClass").lower()
                subcls = _read_sysfs_text(sub / "bInterfaceSubClass").lower()
                proto = _read_sysfs_text(sub / "bInterfaceProtocol").lower()
                label = _read_sysfs_text(sub / "interface")
                drv = ""
                drv_link = sub / "driver"
                if drv_link.exists():
                    try:
                        drv = drv_link.resolve().name
                    except Exception:
                        drv = ""
                interfaces.append(
                    {
                        "cls": cls,
                        "subcls": subcls,
                        "proto": proto,
                        "driver": drv,
                        "label": label,
                    }
                )

            disks = disks_by_port.get(name, [])
            mtp_info = _match_mtp_to_usb(
                mtp_devices, name, busnum, devnum, serial, product, vid, interfaces, used_mtp_indices
            )

            cat_key, cat_label, icon_name, is_internal, priority = classify_usb_device(
                vid=vid,
                dev_class=dev_class,
                product=product,
                manufacturer=manufacturer,
                interfaces=interfaces,
                disks=disks,
                mtp_info=mtp_info,
            )

            lsusb_desc = lsusb_names.get((busnum, devnum), "")
            if mtp_info and mtp_info.get("friendly_name"):
                display_name = str(mtp_info["friendly_name"])
            elif disks and disks[0].get("model"):
                display_name = disks[0]["model"]
            elif product and manufacturer and manufacturer.lower() not in product.lower():
                display_name = f"{manufacturer} {product}"
            elif product:
                display_name = product
            elif lsusb_desc:
                display_name = lsusb_desc
            elif manufacturer:
                display_name = f"{manufacturer} ({vid}:{pid})"
            else:
                display_name = f"{cat_label} ({vid}:{pid})"

            drivers = sorted({i["driver"] for i in interfaces if i.get("driver")})
            devices.append(
                {
                    "id": f"usb:{name}",
                    "port": name,
                    "busnum": busnum,
                    "devnum": devnum,
                    "vid": vid,
                    "pid": pid,
                    "name": display_name,
                    "manufacturer": manufacturer,
                    "product": product,
                    "lsusb_desc": lsusb_desc,
                    "serial": serial,
                    "speed_raw": speed_raw,
                    "speed_label": format_usb_speed(speed_raw),
                    "max_power": max_power or "—",
                    "authorized": authorized,
                    "power_control": power_control,
                    "runtime_status": runtime_status,
                    "category": cat_key,
                    "category_label": cat_label,
                    "icon": icon_name,
                    "internal": is_internal,
                    "priority": priority,
                    "drivers": drivers,
                    "disks": disks,
                    "mtp": mtp_info,
                }
            )

    # Include any MTP device reported by kmtpd5 that wasn't matched to a sysfs node
    for idx, mtp in enumerate(mtp_devices):
        if idx in used_mtp_indices:
            continue
        devices.append(
            {
                "id": f"mtp:{idx}",
                "port": "MTP",
                "busnum": 0,
                "devnum": 0,
                "vid": "",
                "pid": "",
                "name": str(mtp.get("friendly_name") or "Dispositivo MTP"),
                "manufacturer": "",
                "product": str(mtp.get("friendly_name") or ""),
                "lsusb_desc": "",
                "serial": "",
                "speed_raw": "",
                "speed_label": "MTP / OTG",
                "max_power": "—",
                "authorized": True,
                "power_control": "auto",
                "runtime_status": "active",
                "category": "phone_mtp",
                "category_label": "Teléfono / MTP (OTG)",
                "icon": "phone-symbolic",
                "internal": False,
                "priority": 0,
                "drivers": ["kmtpd5"],
                "disks": [],
                "mtp": mtp,
            }
        )

    devices.sort(key=lambda d: (d["priority"], d["name"].lower(), d["port"]))
    return {
        "devices": devices,
        "prefs": prefs,
        "kmtpd_ready": kmtpd_ready,
        "otg_roles": otg_roles,
    }


def mount_partition(part_path: str) -> tuple[bool, str]:
    """Mount a USB block partition via UDisks2 without root prompt."""
    ok, out, err = run_cmd(["udisksctl", "mount", "-b", part_path, "--no-user-interaction"], timeout=12.0)
    if ok:
        m = re.search(r"at\s+(.+?)\.?\s*$", out.strip())
        return True, (m.group(1) if m else out.strip())
    return False, err or out or f"No se pudo montar {part_path}"


def unmount_partition(part_path: str) -> tuple[bool, str]:
    """Unmount a USB block partition via UDisks2."""
    ok, out, err = run_cmd(["udisksctl", "unmount", "-b", part_path, "--no-user-interaction"], timeout=12.0)
    if ok:
        return True, out.strip() or f"Desmontado {part_path}"
    return False, err or out or f"No se pudo desmontar {part_path}"


def safe_eject_disk(disk: dict) -> tuple[bool, str]:
    """Unmount all mounted partitions of a USB disk and safely power it off via UDisks2."""
    for part in disk.get("partitions") or []:
        if part.get("mountpoint"):
            ok, msg = unmount_partition(str(part["path"]))
            if not ok:
                return False, msg
    disk_path = str(disk.get("path") or "")
    if not disk_path:
        return False, "Ruta de disco inválida"
    ok, out, err = run_cmd(["udisksctl", "power-off", "-b", disk_path, "--no-user-interaction"], timeout=12.0)
    if ok:
        return True, f"Unidad {disk.get('model') or disk_path} expulsada con seguridad"
    return False, err or out or f"No se pudo expulsar {disk_path}"


def open_in_file_manager(target: str) -> bool:
    """Open a local mountpoint or MTP URI in Dolphin (fallback xdg-open)."""
    if not target:
        return False
    if launch_detached(["dolphin", target]):
        return True
    return launch_detached(["xdg-open", target])


def format_device_diagnostic(dev: dict) -> str:
    """Format a compact diagnostic summary for clipboard copy."""
    lines = [
        f"Dispositivo: {dev.get('name', 'USB')}",
        f"Tipo: {dev.get('category_label', 'USB')}",
    ]
    if dev.get("vid") and dev.get("pid"):
        lines.append(f"USB ID: {dev['vid']}:{dev['pid']} (puerto {dev.get('port', '—')})")
    if dev.get("speed_label"):
        lines.append(f"Velocidad: {dev['speed_label']}")
    if dev.get("max_power") and dev.get("max_power") != "—":
        lines.append(f"Consumo máx.: {dev['max_power']}")
    if dev.get("drivers"):
        lines.append(f"Driver(s): {', '.join(dev['drivers'])}")
    if dev.get("serial"):
        lines.append(f"Serie: {dev['serial']}")
    mtp = dev.get("mtp")
    if isinstance(mtp, dict) and mtp.get("uri"):
        lines.append(f"URI MTP: {mtp['uri']}")
    for disk in dev.get("disks") or []:
        lines.append(f"Disco: {disk.get('path')} ({disk.get('size')})")
        for p in disk.get("partitions") or []:
            mp = p.get("mountpoint") or "sin montar"
            lines.append(f"  - {p.get('path')} [{p.get('fstype') or '?'}] {p.get('size')} -> {mp}")
    return "\n".join(lines)
