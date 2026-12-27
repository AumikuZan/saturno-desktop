"""Unit tests for USB & OTG peripheral discovery and BluetoothModule UI integration."""

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from saturno_settings.core.usb_otg import (
    _extract_active_bracket_token,
    classify_usb_device,
    format_device_diagnostic,
    format_usb_speed,
    load_usb_otg_prefs,
    save_usb_otg_prefs,
)
from saturno_settings.core.widgets import ComingSoonRow


def _count_coming_soon(widget) -> int:
    total = 1 if isinstance(widget, ComingSoonRow) else 0
    child = widget.get_first_child()
    while child is not None:
        total += _count_coming_soon(child)
        child = child.get_next_sibling()
    return total


class UsbOtgTests(unittest.TestCase):
    def test_speed_and_typec_role_formatting(self) -> None:
        self.assertEqual(format_usb_speed("20000"), "USB 3.2 Gen 2x2 (20 Gbps)")
        self.assertEqual(format_usb_speed("10000"), "USB 3.1 (10 Gbps)")
        self.assertEqual(format_usb_speed("5000"), "USB 3.0 (5 Gbps)")
        self.assertEqual(format_usb_speed("480"), "USB 2.0 (480 Mbps)")
        self.assertEqual(format_usb_speed("12"), "USB 1.1 (12 Mbps)")
        self.assertEqual(format_usb_speed("1.5"), "USB 1.0 (1.5 Mbps)")
        self.assertEqual(_extract_active_bracket_token("[host] device"), "host")
        self.assertEqual(_extract_active_bracket_token("sink [source]"), "source")

    def test_prefs_roundtrip(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            p = Path(td) / "usb_otg_prefs.json"
            defaults = load_usb_otg_prefs(p)
            self.assertEqual(defaults["default_mode"], "mtp")
            self.assertTrue(defaults["auto_mount_otg"])
            self.assertFalse(defaults["show_internal"])

            saved = save_usb_otg_prefs(
                {"default_mode": "storage", "auto_mount_otg": False, "show_internal": True},
                path=p,
            )
            self.assertEqual(saved["default_mode"], "storage")
            reloaded = load_usb_otg_prefs(p)
            self.assertEqual(reloaded, saved)

    def test_device_classification(self) -> None:
        cat, _, icon, internal, prio = classify_usb_device(
            vid="04e8",
            dev_class="00",
            product="SAMSUNG_Android",
            manufacturer="SAMSUNG",
            interfaces=[{"cls": "06", "subcls": "01", "proto": "01", "driver": "", "label": "MTP"}],
            disks=[],
            mtp_info={"friendly_name": "S21 Ultra", "uri": "mtp:/S21 Ultra/", "storages": ["Almacenamiento interno"]},
        )
        self.assertEqual(cat, "phone_mtp")
        self.assertEqual(icon, "phone-symbolic")
        self.assertFalse(internal)
        self.assertEqual(prio, 0)

        cat, _, icon, internal, prio = classify_usb_device(
            vid="0bda",
            dev_class="00",
            product="USB3.1 USB Device",
            manufacturer="Realtek",
            interfaces=[{"cls": "08", "subcls": "06", "proto": "50", "driver": "usb-storage", "label": ""}],
            disks=[{"path": "/dev/sda", "size": "119.2G", "model": "TOSHIBA 128GB", "partitions": []}],
            mtp_info=None,
        )
        self.assertEqual(cat, "storage")
        self.assertEqual(icon, "drive-removable-media-symbolic")
        self.assertFalse(internal)
        self.assertEqual(prio, 1)

        cat, _, _, internal, _ = classify_usb_device(
            vid="8087",
            dev_class="e0",
            product="",
            manufacturer="",
            interfaces=[{"cls": "e0", "subcls": "01", "proto": "01", "driver": "btusb", "label": ""}],
            disks=[],
            mtp_info=None,
        )
        self.assertEqual(cat, "bluetooth")
        self.assertTrue(internal)

        cat, _, icon, internal, _ = classify_usb_device(
            vid="0000",
            dev_class="00",
            product="USB OPTICAL MOUSE",
            manufacturer="",
            interfaces=[{"cls": "03", "subcls": "01", "proto": "02", "driver": "usbhid", "label": ""}],
            disks=[],
            mtp_info=None,
        )
        self.assertEqual(cat, "input")
        self.assertEqual(icon, "input-mouse-symbolic")
        self.assertFalse(internal)

    def test_bluetooth_module_usb_otg_ui(self) -> None:
        from saturno_settings.modules.bluetooth import BluetoothModule

        mod = BluetoothModule()
        entries = {e.title: e for e in mod.get_search_entries()}
        self.assertIn("Periféricos USB y OTG", entries)
        self.assertFalse(entries["Periféricos USB y OTG"].is_coming_soon)

        page = mod.build_page()
        self.assertEqual(_count_coming_soon(page), 0)

        sample_state = {
            "kmtpd_ready": True,
            "otg_roles": [{"name": "port0", "role": "host", "power_role": "source", "kind": "typec"}],
            "prefs": {"default_mode": "mtp", "auto_mount_otg": True, "show_internal": False},
            "devices": [
                {
                    "id": "usb:1-7",
                    "port": "1-7",
                    "vid": "04e8",
                    "pid": "6860",
                    "name": "S21 Ultra",
                    "manufacturer": "SAMSUNG",
                    "product": "SAMSUNG_Android",
                    "serial": "ABC123",
                    "speed_label": "USB 2.0 (480 Mbps)",
                    "max_power": "500mA",
                    "power_control": "auto",
                    "runtime_status": "active",
                    "category": "phone_mtp",
                    "category_label": "Teléfono / MTP (OTG)",
                    "icon": "phone-symbolic",
                    "internal": False,
                    "priority": 0,
                    "drivers": ["kmtpd5"],
                    "disks": [],
                    "mtp": {
                        "friendly_name": "S21 Ultra",
                        "uri": "mtp:/S21 Ultra/",
                        "storages": ["Almacenamiento interno"],
                    },
                },
                {
                    "id": "usb:1-8",
                    "port": "1-8",
                    "vid": "0bda",
                    "pid": "9210",
                    "name": "TOSHIBA 128GB",
                    "manufacturer": "Realtek",
                    "product": "USB3.1",
                    "serial": "",
                    "speed_label": "USB 2.0 (480 Mbps)",
                    "max_power": "500mA",
                    "power_control": "auto",
                    "runtime_status": "active",
                    "category": "storage",
                    "category_label": "Almacenamiento USB / OTG",
                    "icon": "drive-removable-media-symbolic",
                    "internal": False,
                    "priority": 1,
                    "drivers": ["usb-storage"],
                    "disks": [
                        {
                            "name": "sda",
                            "path": "/dev/sda",
                            "size": "119.2G",
                            "model": "TOSHIBA 128GB",
                            "partitions": [
                                {
                                    "name": "sda2",
                                    "path": "/dev/sda2",
                                    "size": "118.2G",
                                    "fstype": "ext4",
                                    "label": "TURING_ROOT",
                                    "mountpoint": "",
                                    "mountable": True,
                                }
                            ],
                        }
                    ],
                    "mtp": None,
                },
                {
                    "id": "usb:1-14",
                    "port": "1-14",
                    "vid": "8087",
                    "pid": "0033",
                    "name": "Intel AX211 Bluetooth",
                    "manufacturer": "",
                    "product": "",
                    "serial": "",
                    "speed_label": "USB 1.1 (12 Mbps)",
                    "max_power": "100mA",
                    "power_control": "auto",
                    "runtime_status": "active",
                    "category": "bluetooth",
                    "category_label": "Controlador Bluetooth USB",
                    "icon": "bluetooth-symbolic",
                    "internal": True,
                    "priority": 8,
                    "drivers": ["btusb"],
                    "disks": [],
                    "mtp": None,
                },
            ],
        }

        mod._apply_usb_otg_state(sample_state)
        self.assertEqual(len(mod._usb_device_rows), 2)
        self.assertIn("2 dispositivo(s)", mod._usb_status_row.get_title())
        self.assertIn("1 interno(s) oculto(s)", mod._usb_status_row.get_subtitle())

        sample_state["prefs"]["show_internal"] = True
        mod._apply_usb_otg_state(sample_state)
        self.assertEqual(len(mod._usb_device_rows), 3)

        diag = format_device_diagnostic(sample_state["devices"][0])
        self.assertIn("S21 Ultra", diag)
        self.assertIn("mtp:/S21 Ultra/", diag)

        mod.on_deactivated()
        self.assertIsNone(mod._vol_monitor)


if __name__ == "__main__":
    unittest.main()
