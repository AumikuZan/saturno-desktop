"""Network & Internet Settings module (nmcli with LC_ALL=C)."""

from __future__ import annotations

import ipaddress
import re
from typing import Callable

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")
from gi.repository import Adw, Gtk, Pango

from ..core.module_base import ModuleMeta, SearchEntry, SettingsModule
from ..core.runner import run_bg_async, run_cmd, run_cmd_async
from ..core.widgets import ComingSoonRow, GuardedSwitchRow, present_inline_modal

_MAC_RE = re.compile(r"^[0-9A-Fa-f]{2}(:[0-9A-Fa-f]{2}){5}$")
_HEX64_RE = re.compile(r"^[0-9A-Fa-f]{64}$")
_UUID_RE = re.compile(r"([0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12})")

_METERED_OPTIONS: list[tuple[str, str]] = [
    ("unknown", "Automático (según red)"),
    ("no", "No medida (sin límite)"),
    ("yes", "Medida (ahorrar datos)"),
]

_MAC_OPTIONS: list[tuple[str, str]] = [
    ("", "Predeterminada del sistema"),
    ("random", "MAC aleatoria por conexión"),
    ("stable", "MAC aleatoria estable por red"),
    ("permanent", "MAC física del adaptador"),
    ("preserve", "Mantener MAC actual"),
]

_WIFI_SEC_OPTIONS: list[tuple[str, str]] = [
    ("", "Abierta (sin contraseña)"),
    ("wpa-psk", "WPA / WPA2 Personal"),
    ("sae", "WPA3 Personal (SAE)"),
]

_IPV4_OPTIONS: list[tuple[str, str]] = [
    ("auto", "Automático (DHCP)"),
    ("manual", "Manual (IP estática)"),
]

_IPV6_OPTIONS: list[tuple[str, str]] = [
    ("auto", "Automático"),
    ("link-local", "Solo enlace local"),
    ("disabled", "Desactivado"),
]

_DETAIL_FIELDS = ",".join([
    "connection.id",
    "connection.uuid",
    "connection.type",
    "connection.autoconnect",
    "connection.autoconnect-priority",
    "connection.metered",
    "802-11-wireless.ssid",
    "802-11-wireless.hidden",
    "802-11-wireless.cloned-mac-address",
    "802-3-ethernet.cloned-mac-address",
    "802-11-wireless-security.key-mgmt",
    "ipv4.method",
    "ipv4.addresses",
    "ipv4.gateway",
    "ipv4.dns",
    "ipv4.ignore-auto-dns",
    "ipv6.method",
    "GENERAL.DEVICES",
    "IP4.ADDRESS",
    "IP4.GATEWAY",
    "IP4.DNS",
])


def _unescape_nmcli(text: str) -> str:
    """Unescape nmcli -t backslash sequences (\\: and \\\\)."""
    out: list[str] = []
    i = 0
    n = len(text)
    while i < n:
        ch = text[i]
        if ch == "\\" and i + 1 < n and text[i + 1] in (":", "\\"):
            out.append(text[i + 1])
            i += 2
            continue
        out.append(ch)
        i += 1
    return "".join(out)


def split_nmcli_terse(line: str) -> list[str]:
    """Split a single `nmcli -t` line on unescaped `:` and unescape `\\:` / `\\\\`."""
    parts: list[str] = []
    buf: list[str] = []
    i = 0
    n = len(line)
    while i < n:
        ch = line[i]
        if ch == "\\" and i + 1 < n:
            nxt = line[i + 1]
            if nxt in (":", "\\"):
                buf.append(nxt)
                i += 2
                continue
        if ch == ":":
            parts.append("".join(buf))
            buf.clear()
            i += 1
            continue
        buf.append(ch)
        i += 1
    parts.append("".join(buf))
    return parts


def _split_first_nmcli_kv(line: str) -> tuple[str, str] | None:
    """Split `key:value` from `nmcli -t connection show` on the first unescaped `:`."""
    i = 0
    n = len(line)
    while i < n:
        ch = line[i]
        if ch == "\\" and i + 1 < n:
            i += 2
            continue
        if ch == ":":
            key = _unescape_nmcli(line[:i]).strip()
            val = _unescape_nmcli(line[i + 1:]).strip()
            return key, val
        i += 1
    return None


def parse_nmcli_kv(output: str) -> dict[str, list[str]]:
    """Parse `key:value` lines from `nmcli -t -f ... connection show`, stripping `[N]` indices."""
    result: dict[str, list[str]] = {}
    for raw in output.splitlines():
        if not raw.strip():
            continue
        parsed = _split_first_nmcli_kv(raw)
        if parsed is None:
            continue
        key, val = parsed
        key = re.sub(r"\[\d+\]$", "", key)
        if key:
            result.setdefault(key, []).append(val)
    return result


def parse_freq_band(freq_raw: str) -> str:
    """Convert an nmcli frequency string like '2437 MHz' into '2.4 GHz' / '5 GHz' / '6 GHz'."""
    m = re.search(r"(\d+)", freq_raw or "")
    if not m:
        return ""
    mhz = int(m.group(1))
    if 2400 <= mhz <= 2500:
        return "2.4 GHz"
    if 5000 <= mhz <= 5900:
        return "5 GHz"
    if 5925 <= mhz <= 7125:
        return "6 GHz"
    return ""


def parse_saved_connections(conn_out: str, ssid_out: str = "") -> list[dict]:
    """Parse `nmcli -t -f NAME,UUID,TYPE,DEVICE,AUTOCONNECT,ACTIVE connection show` output."""
    ssid_map: dict[str, str] = {}
    cur_uuid = ""
    cur_ssid = ""
    for raw in ssid_out.splitlines():
        if not raw.strip():
            if cur_uuid:
                ssid_map[cur_uuid] = cur_ssid
                cur_uuid = ""
                cur_ssid = ""
            continue
        kv = _split_first_nmcli_kv(raw)
        if kv is None:
            continue
        k, v = kv
        if k == "connection.uuid":
            if cur_uuid:
                ssid_map[cur_uuid] = cur_ssid
            cur_uuid = v
            cur_ssid = ""
        elif k == "802-11-wireless.ssid":
            cur_ssid = v
    if cur_uuid:
        ssid_map[cur_uuid] = cur_ssid

    conns: list[dict] = []
    for raw in conn_out.splitlines():
        if not raw.strip():
            continue
        parts = split_nmcli_terse(raw)
        if len(parts) < 6:
            continue
        name = parts[0].strip()
        uuid = parts[1].strip()
        ctype = parts[2].strip()
        device = parts[3].strip()
        autoconnect = parts[4].strip().lower() == "yes"
        active = parts[5].strip().lower() == "yes"
        if not uuid or ctype == "loopback":
            continue
        conns.append({
            "name": name or uuid,
            "uuid": uuid,
            "type": ctype,
            "device": device,
            "autoconnect": autoconnect,
            "active": active,
            "ssid": ssid_map.get(uuid, ""),
        })

    def _type_rank(ctype: str) -> int:
        if ctype == "802-11-wireless":
            return 0
        if ctype == "802-3-ethernet":
            return 1
        return 2

    conns.sort(key=lambda c: (not c["active"], _type_rank(c["type"]), c["name"].lower()))
    return conns


def match_saved_wifi(ssid: str, saved_conns: list[dict], active_uuid: str = "") -> dict | None:
    """Find the best matching saved Wi-Fi connection profile for a given SSID."""
    if not ssid:
        return None
    matches = [
        c for c in saved_conns
        if c.get("type") == "802-11-wireless" and (c.get("ssid") or c.get("name")) == ssid
    ]
    if not matches:
        return None
    if active_uuid:
        for c in matches:
            if c.get("uuid") == active_uuid:
                return c
    for c in matches:
        if c.get("active"):
            return c
    for c in matches:
        if c.get("name") == ssid:
            return c
    return matches[0]


def parse_connection_details(show_out: str, psk: str = "") -> dict:
    """Parse detailed `nmcli -t -f ... connection show` key-value output into a structured dict."""
    kv = parse_nmcli_kv(show_out)

    def _first(key: str, default: str = "") -> str:
        vals = kv.get(key)
        return vals[0] if vals else default

    ctype = _first("connection.type")
    autoconnect_raw = _first("connection.autoconnect", "yes").lower()
    autoconnect = autoconnect_raw != "no"

    prio_raw = _first("connection.autoconnect-priority", "0")
    try:
        prio = int(prio_raw)
    except ValueError:
        prio = 0

    metered_raw = _first("connection.metered", "unknown").lower()
    metered = metered_raw if metered_raw in ("unknown", "yes", "no") else "unknown"

    cloned_mac = _first("802-11-wireless.cloned-mac-address") or _first("802-3-ethernet.cloned-mac-address")

    ipv4_method_raw = _first("ipv4.method", "auto").lower()
    ipv4_method = "manual" if ipv4_method_raw == "manual" else "auto"

    dns_raw = _first("ipv4.dns")
    dns_tokens = [tok for tok in re.split(r"[\s,;]+", dns_raw) if tok]
    ipv4_dns = ", ".join(dns_tokens)

    ipv6_raw = _first("ipv6.method", "auto").lower()
    ipv6_method = ipv6_raw if ipv6_raw in ("auto", "link-local", "disabled") else "auto"

    return {
        "id": _first("connection.id"),
        "uuid": _first("connection.uuid"),
        "type": ctype,
        "autoconnect": autoconnect,
        "autoconnect_priority": max(-999, min(999, prio)),
        "metered": metered,
        "ssid": _first("802-11-wireless.ssid"),
        "hidden": _first("802-11-wireless.hidden", "no").lower() == "yes",
        "cloned_mac": cloned_mac,
        "key_mgmt": _first("802-11-wireless-security.key-mgmt").lower(),
        "psk": psk,
        "ipv4_method": ipv4_method,
        "ipv4_addresses": _first("ipv4.addresses"),
        "ipv4_gateway": _first("ipv4.gateway"),
        "ipv4_dns": ipv4_dns,
        "ipv4_ignore_auto_dns": _first("ipv4.ignore-auto-dns", "no").lower() == "yes",
        "ipv6_method": ipv6_method,
        "runtime_device": _first("GENERAL.DEVICES"),
        "runtime_ip4": [v for v in kv.get("IP4.ADDRESS", []) if v],
        "runtime_gw4": _first("IP4.GATEWAY"),
        "runtime_dns4": [v for v in kv.get("IP4.DNS", []) if v],
    }


def _validate_wifi_psk(key_mgmt: str, psk: str) -> str | None:
    if key_mgmt == "wpa-psk":
        if not ((8 <= len(psk) <= 63) or bool(_HEX64_RE.fullmatch(psk))):
            return "La contraseña WPA/WPA2 debe tener entre 8 y 63 caracteres (o 64 hex)."
    elif key_mgmt == "sae":
        if not psk:
            return "Ingresa una contraseña para WPA3 Personal."
    return None


def build_modify_commands(uuid: str, original: dict, updated: dict) -> tuple[list[list[str]], str | None]:
    """Validate modified fields and build ordered `nmcli` argv commands."""
    conn_id = str(updated.get("id") or "").strip()
    if not conn_id:
        return [], "El nombre del perfil no puede estar vacío."

    ctype = str(original.get("type") or updated.get("type") or "")
    is_wifi = ctype == "802-11-wireless"
    is_eth = ctype == "802-3-ethernet"

    orig_km = str(original.get("key_mgmt") or "").strip().lower()
    new_km = str(updated.get("key_mgmt") or "").strip().lower()
    psk = str(updated.get("psk") or "")

    cmds: list[list[str]] = []

    if is_wifi and orig_km != "wpa-eap":
        err = _validate_wifi_psk(new_km, psk)
        if err:
            return [], err
        if new_km == "" and orig_km:
            cmds.append(["nmcli", "connection", "modify", "uuid", uuid, "remove", "802-11-wireless-security"])

    ipv4_method = "manual" if updated.get("ipv4_method") == "manual" else "auto"
    ipv4_addr = str(updated.get("ipv4_addresses") or "").strip()
    ipv4_gw = str(updated.get("ipv4_gateway") or "").strip()
    if ipv4_method == "manual":
        if "/" not in ipv4_addr:
            return [], "La dirección IPv4 manual debe incluir prefijo CIDR (ej: 192.168.1.50/24)."
        try:
            ipaddress.IPv4Interface(ipv4_addr)
        except ValueError:
            return [], "Dirección IPv4 o prefijo inválido (ej: 192.168.1.50/24)."
        if ipv4_gw:
            try:
                ipaddress.IPv4Address(ipv4_gw)
            except ValueError:
                return [], "La puerta de enlace IPv4 no es válida."

    dns_raw = str(updated.get("ipv4_dns") or "").strip()
    dns_tokens = [tok for tok in re.split(r"[\s,;]+", dns_raw) if tok]
    for tok in dns_tokens:
        try:
            ipaddress.IPv4Address(tok)
        except ValueError:
            return [], f"Servidor DNS inválido: {tok}"
    dns_joined = ",".join(dns_tokens)
    ignore_auto_dns = bool(updated.get("ipv4_ignore_auto_dns", False)) and bool(dns_tokens)

    cloned_mac = str(updated.get("cloned_mac") or "").strip()
    if (is_wifi or is_eth) and cloned_mac:
        if cloned_mac not in ("random", "stable", "permanent", "preserve") and not _MAC_RE.fullmatch(cloned_mac):
            return [], "Dirección MAC inválida (usa formato AA:BB:CC:DD:EE:FF)."

    metered = str(updated.get("metered") or "unknown").lower()
    if metered not in ("unknown", "yes", "no"):
        metered = "unknown"

    ipv6_method = str(updated.get("ipv6_method") or "auto").lower()
    if ipv6_method not in ("auto", "link-local", "disabled"):
        ipv6_method = "auto"

    try:
        prio = max(-999, min(999, int(updated.get("autoconnect_priority", 0))))
    except (TypeError, ValueError):
        prio = 0

    mod_cmd = [
        "nmcli", "connection", "modify", "uuid", uuid,
        "connection.id", conn_id,
        "connection.autoconnect", "yes" if updated.get("autoconnect", True) else "no",
        "connection.autoconnect-priority", str(prio),
        "connection.metered", metered,
    ]

    if is_wifi:
        mod_cmd.extend([
            "802-11-wireless.hidden", "yes" if updated.get("hidden", False) else "no",
            "802-11-wireless.cloned-mac-address", cloned_mac,
        ])
        if orig_km != "wpa-eap" and new_km in ("wpa-psk", "sae"):
            mod_cmd.extend([
                "802-11-wireless-security.key-mgmt", new_km,
                "802-11-wireless-security.psk", psk,
            ])
    elif is_eth:
        mod_cmd.extend([
            "802-3-ethernet.cloned-mac-address", cloned_mac,
        ])

    if ipv4_method == "manual":
        mod_cmd.extend([
            "ipv4.method", "manual",
            "ipv4.addresses", ipv4_addr,
            "ipv4.gateway", ipv4_gw,
        ])
    else:
        mod_cmd.extend([
            "ipv4.method", "auto",
            "ipv4.addresses", "",
            "ipv4.gateway", "",
        ])

    mod_cmd.extend([
        "ipv4.dns", dns_joined,
        "ipv4.ignore-auto-dns", "yes" if ignore_auto_dns else "no",
        "ipv6.method", ipv6_method,
    ])
    cmds.append(mod_cmd)
    return cmds, None


def build_add_hidden_wifi_commands(
    ssid: str,
    security: str,
    password: str,
    hidden: bool = True,
    autoconnect: bool = True,
) -> tuple[list[str], str | None]:
    """Validate hidden Wi-Fi fields and build `nmcli connection add` command."""
    clean_ssid = (ssid or "").strip()
    if not clean_ssid:
        return [], "Ingresa el nombre (SSID) de la red."

    sec = (security or "").strip().lower()
    if sec not in ("", "wpa-psk", "sae"):
        return [], "Tipo de seguridad no soportado."

    err = _validate_wifi_psk(sec, password or "")
    if err:
        return [], err

    cmd = [
        "nmcli", "connection", "add",
        "type", "wifi",
        "ifname", "*",
        "con-name", clean_ssid,
        "ssid", clean_ssid,
        "connection.autoconnect", "yes" if autoconnect else "no",
        "wifi.hidden", "yes" if hidden else "no",
    ]
    if sec in ("wpa-psk", "sae"):
        cmd.extend(["wifi-sec.key-mgmt", sec, "wifi-sec.psk", password])
    return cmd, None


def _signal_icon(signal: int) -> str:
    if signal >= 75:
        return "network-wireless-signal-excellent-symbolic"
    if signal >= 50:
        return "network-wireless-signal-good-symbolic"
    if signal >= 25:
        return "network-wireless-signal-ok-symbolic"
    return "network-wireless-signal-weak-symbolic"


def _conn_type_icon(ctype: str) -> str:
    if ctype == "802-11-wireless":
        return "network-wireless-symbolic"
    if ctype == "802-3-ethernet":
        return "network-wired-symbolic"
    if ctype in ("vpn", "wireguard"):
        return "network-vpn-symbolic"
    return "preferences-system-network-symbolic"


def _conn_type_label(ctype: str) -> str:
    if ctype == "802-11-wireless":
        return "Wi-Fi"
    if ctype == "802-3-ethernet":
        return "Ethernet"
    if ctype in ("vpn", "wireguard"):
        return "VPN"
    return ctype or "Red"


class NetworkModule(SettingsModule):
    meta = ModuleMeta(
        id="network",
        title="Red e Internet",
        subtitle_default="Wi-Fi, redes guardadas y conexión",
        icon_name="network-wireless-symbolic",
        badge_style="blue",
        aliases=("wifi", "net", "internet", "wlan"),
        section="conectividad",
        order=10,
    )

    def __init__(self) -> None:
        super().__init__()
        self._wifi_switch: GuardedSwitchRow | None = None
        self._status_row: Adw.ActionRow | None = None
        self._active_edit_btn: Gtk.Button | None = None
        self._networks_group: Adw.PreferencesGroup | None = None
        self._saved_group: Adw.PreferencesGroup | None = None
        self._network_rows: list[Gtk.Widget] = []
        self._saved_rows: list[Gtk.Widget] = []
        self._active_ssid: str = ""
        self._active_uuid: str = ""
        self._wifi_enabled: bool = True

    def get_live_summary(self) -> str:
        if not self._wifi_enabled:
            return "Wi-Fi desactivado"
        if self._active_ssid:
            return f"Conectado a {self._active_ssid}"
        return self.meta.subtitle_default

    def get_search_entries(self) -> list[SearchEntry]:
        return [
            SearchEntry(
                self.meta.id,
                "Wi-Fi",
                "Activar o conectar a redes inalámbricas",
                ("wifi", "red", "wlan", "ssid"),
                "network-wireless-symbolic",
            ),
            SearchEntry(
                self.meta.id,
                "Redes guardadas y olvidar red",
                "Administrar perfiles guardados y eliminar redes conocidas",
                ("guardadas", "olvidar", "eliminar", "borrar", "saved", "forget", "perfiles"),
                "user-trash-symbolic",
            ),
            SearchEntry(
                self.meta.id,
                "Modificar red (IP, DNS y contraseña)",
                "Editar IP estática, DNS, puerta de enlace, MAC y autoconexión",
                ("modificar", "editar", "ip", "estatica", "manual", "dns", "mac", "gateway", "contraseña", "autoconectar"),
                "emblem-system-symbolic",
            ),
            SearchEntry(
                self.meta.id,
                "Añadir red oculta",
                "Conectar manualmente a una red Wi-Fi oculta",
                ("oculta", "hidden", "añadir", "agregar", "ssid"),
                "list-add-symbolic",
            ),
            SearchEntry(
                self.meta.id,
                "Zona Wi-Fi y compartir internet",
                "Hotspot portátil (Próximamente)",
                ("hotspot", "tethering", "compartir"),
                "network-wireless-hotspot-symbolic",
                True,
            ),
            SearchEntry(
                self.meta.id,
                "VPN avanzada",
                "Perfiles WireGuard y OpenVPN (Próximamente)",
                ("vpn", "wireguard", "openvpn"),
                "network-vpn-symbolic",
                True,
            ),
            SearchEntry(
                self.meta.id,
                "DNS privado",
                "DNS sobre TLS / DoH (Próximamente)",
                ("dns", "privado"),
                "network-server-symbolic",
                True,
            ),
        ]

    def build_page(self) -> Adw.PreferencesPage:
        page = Adw.PreferencesPage(
            title=self.meta.title,
            icon_name=self.meta.icon_name,
        )

        # Estado y radio Wi-Fi
        status_group = Adw.PreferencesGroup(title="Conexión")
        self._wifi_switch = GuardedSwitchRow(
            title="Wi-Fi",
            subtitle="Activar adaptador inalámbrico",
            icon_name="network-wireless-symbolic",
            active=True,
            on_toggle=self._on_wifi_toggled,
        )
        status_group.add(self._wifi_switch)

        self._status_row = Adw.ActionRow(
            title="Estado actual",
            subtitle="Consultando red...",
        )
        self._status_row.add_prefix(Gtk.Image.new_from_icon_name("network-workgroup-symbolic"))

        self._active_edit_btn = Gtk.Button(
            icon_name="emblem-system-symbolic",
            valign=Gtk.Align.CENTER,
            tooltip_text="Modificar red activa",
        )
        self._active_edit_btn.add_css_class("flat")
        self._active_edit_btn.set_visible(False)
        self._active_edit_btn.connect(
            "clicked",
            lambda *_: self._active_uuid and self._open_modify_dialog(self._active_uuid, self._active_ssid, True),
        )
        self._status_row.add_suffix(self._active_edit_btn)

        scan_btn = Gtk.Button(label="Buscar", valign=Gtk.Align.CENTER)
        scan_btn.add_css_class("pill")
        scan_btn.connect("clicked", lambda *_: self.rescan())
        self._status_row.add_suffix(scan_btn)
        status_group.add(self._status_row)

        add_hidden_row = Adw.ActionRow(
            title="Añadir red oculta",
            subtitle="Conectar a una red Wi-Fi que no publica su SSID",
        )
        add_hidden_row.add_prefix(Gtk.Image.new_from_icon_name("list-add-symbolic"))
        add_hidden_row.add_suffix(Gtk.Image.new_from_icon_name("go-next-symbolic"))
        add_hidden_row.set_activatable(True)
        add_hidden_row.connect("activated", lambda *_: self._open_add_hidden_dialog())
        status_group.add(add_hidden_row)
        page.add(status_group)

        # Redes disponibles
        self._networks_group = Adw.PreferencesGroup(
            title="Redes disponibles",
            description="Toca una red para conectarte o usa los botones para modificar u olvidar",
        )
        page.add(self._networks_group)

        # Redes guardadas (Wi-Fi, Ethernet, VPN)
        self._saved_group = Adw.PreferencesGroup(
            title="Redes guardadas",
            description="Perfiles conocidos para modificar configuración IP/DNS o olvidar",
        )
        page.add(self._saved_group)

        # Opciones futuras estilo Android
        future_group = Adw.PreferencesGroup(title="Más opciones de red")
        future_group.add(ComingSoonRow("Zona Wi-Fi y compartir internet", "Compartir conexión mediante Hotspot", "network-wireless-hotspot-symbolic"))
        future_group.add(ComingSoonRow("VPN", "WireGuard, OpenVPN y túneles activos", "network-vpn-symbolic"))
        future_group.add(ComingSoonRow("DNS privado", "Resolver DNS cifrado (DoT / DoH)", "network-server-symbolic"))
        future_group.add(ComingSoonRow("Uso de datos", "Estadísticas de tráfico mensual", "drive-harddisk-symbolic"))
        page.add(future_group)

        self.refresh()
        return page

    def _query_state(self) -> dict:
        ok_radio, radio_out, _ = run_cmd(["nmcli", "radio", "wifi"], timeout=3.0)
        wifi_on = radio_out.strip().lower() == "enabled" if ok_radio else False

        ok_dev, dev_out, _ = run_cmd(["nmcli", "-t", "-f", "DEVICE,TYPE,STATE,CONNECTION", "dev"], timeout=3.0)
        active_conn = ""
        wifi_dev = ""
        if ok_dev:
            for line in dev_out.splitlines():
                parts = split_nmcli_terse(line)
                if len(parts) >= 4 and parts[1] == "wifi":
                    wifi_dev = parts[0]
                    if parts[2] == "connected":
                        active_conn = parts[3]
                    break

        ip_addr = ""
        if wifi_dev and active_conn:
            ok_ip, ip_out, _ = run_cmd(["nmcli", "-g", "IP4.ADDRESS", "dev", "show", wifi_dev], timeout=3.0)
            if ok_ip and ip_out:
                ip_addr = ip_out.splitlines()[0].split("/")[0]

        networks: list[dict] = []
        if wifi_on:
            ok_list, list_out, _ = run_cmd(
                ["nmcli", "-t", "-f", "ACTIVE,SSID,SIGNAL,SECURITY,FREQ", "dev", "wifi", "list"],
                timeout=6.0,
            )
            if ok_list:
                seen_ssids: dict[str, dict] = {}
                for line in list_out.splitlines():
                    parts = split_nmcli_terse(line)
                    if len(parts) < 4:
                        continue
                    active = parts[0].strip().lower() == "yes"
                    ssid = parts[1].strip()
                    if not ssid:
                        continue
                    try:
                        sig = int(parts[2].strip() or "0")
                    except ValueError:
                        sig = 0
                    sec = parts[3].strip() or "Abierta"
                    band = parse_freq_band(parts[4].strip()) if len(parts) >= 5 else ""
                    prev = seen_ssids.get(ssid)
                    if prev is None or active or (not prev["active"] and sig > prev["signal"]):
                        seen_ssids[ssid] = {
                            "ssid": ssid,
                            "active": active,
                            "signal": sig,
                            "security": sec,
                            "band": band,
                        }
                networks = sorted(
                    seen_ssids.values(),
                    key=lambda n: (not n["active"], -n["signal"], n["ssid"].lower()),
                )

        ok_saved, saved_out, _ = run_cmd(
            ["nmcli", "-t", "-f", "NAME,UUID,TYPE,DEVICE,AUTOCONNECT,ACTIVE", "connection", "show"],
            timeout=3.0,
        )
        raw_conns = parse_saved_connections(saved_out) if ok_saved else []
        wifi_uuids = [c["uuid"] for c in raw_conns if c["type"] == "802-11-wireless"]
        ssid_out = ""
        if ok_saved and wifi_uuids:
            ok_ssids, ssid_res, _ = run_cmd(
                ["nmcli", "-t", "-f", "connection.uuid,802-11-wireless.ssid", "connection", "show", *wifi_uuids],
                timeout=4.0,
            )
            if ok_ssids:
                ssid_out = ssid_res
        saved_conns = parse_saved_connections(saved_out, ssid_out) if ok_saved else []

        active_uuid = ""
        if active_conn:
            for c in saved_conns:
                if c["active"] and c["type"] == "802-11-wireless" and (c["name"] == active_conn or c["ssid"] == active_conn):
                    active_uuid = c["uuid"]
                    break

        return {
            "wifi_on": wifi_on,
            "active_conn": active_conn,
            "active_uuid": active_uuid,
            "ip_addr": ip_addr,
            "networks": networks,
            "saved_conns": saved_conns,
        }

    def refresh(self) -> None:
        run_bg_async(self._query_state, self._apply_state)

    def rescan(self) -> None:
        if self._status_row:
            self._status_row.set_subtitle("Escaneando redes cercanas...")
        run_cmd_async(["nmcli", "device", "wifi", "rescan"], lambda *_: self.refresh(), timeout=10.0)

    def _apply_state(self, data: dict | None, err: Exception | None) -> None:
        if err or not data:
            return
        self._wifi_enabled = bool(data.get("wifi_on", False))
        self._active_ssid = str(data.get("active_conn") or "")
        self._active_uuid = str(data.get("active_uuid") or "")
        saved_conns: list[dict] = list(data.get("saved_conns") or [])

        if self._wifi_switch:
            self._wifi_switch.set_active_silent(self._wifi_enabled)

        if self._active_edit_btn:
            self._active_edit_btn.set_visible(bool(self._wifi_enabled and self._active_uuid))

        if self._status_row:
            if not self._wifi_enabled:
                self._status_row.set_title("Wi-Fi desactivado")
                self._status_row.set_subtitle("Activa el interruptor para ver redes disponibles")
            elif self._active_ssid:
                ip_part = f" · IP {data['ip_addr']}" if data.get("ip_addr") else ""
                self._status_row.set_title(f"Conectado a {self._active_ssid}")
                self._status_row.set_subtitle(f"Red inalámbrica activa{ip_part}")
            else:
                self._status_row.set_title("Sin conexión Wi-Fi")
                self._status_row.set_subtitle(f"{len(data.get('networks', []))} redes detectadas")

        self._rebuild_available_networks(data.get("networks", []), saved_conns)
        self._rebuild_saved_connections(saved_conns)

    def _rebuild_available_networks(self, networks: list[dict], saved_conns: list[dict]) -> None:
        if self._networks_group is None:
            return

        for row in self._network_rows:
            self._networks_group.remove(row)
        self._network_rows.clear()

        if not self._wifi_enabled:
            row = Adw.ActionRow(title="Wi-Fi apagado", subtitle="Enciende el Wi-Fi para buscar redes")
            self._networks_group.add(row)
            self._network_rows.append(row)
            return

        if not networks:
            row = Adw.ActionRow(title="No se encontraron redes", subtitle="Pulsa Buscar para volver a escanear")
            self._networks_group.add(row)
            self._network_rows.append(row)
            return

        for net in networks[:20]:
            ssid = net["ssid"]
            matched = match_saved_wifi(ssid, saved_conns, self._active_uuid)
            is_saved = matched is not None

            sub_parts = [f"Señal {net['signal']}%"]
            if net.get("band"):
                sub_parts.append(net["band"])
            sub_parts.append(net["security"])
            if net["active"]:
                sub_parts.insert(0, "Conectada")
            elif is_saved:
                sub_parts.append("Guardada")

            row = Adw.ActionRow(title=ssid, subtitle=" · ".join(sub_parts))
            row.add_prefix(Gtk.Image.new_from_icon_name(_signal_icon(net["signal"])))
            row.set_activatable(True)

            if net["active"]:
                check = Gtk.Image.new_from_icon_name("object-select-symbolic")
                row.add_suffix(check)
                if matched:
                    cuuid = matched["uuid"]
                    edit_btn = Gtk.Button(
                        icon_name="emblem-system-symbolic",
                        valign=Gtk.Align.CENTER,
                        tooltip_text="Modificar red",
                    )
                    edit_btn.add_css_class("flat")
                    edit_btn.connect("clicked", lambda _b, u=cuuid, n=ssid: self._open_modify_dialog(u, n, True))
                    row.add_suffix(edit_btn)
                    row.connect("activated", lambda _r, u=cuuid, n=ssid: self._open_modify_dialog(u, n, True))
                disc_btn = Gtk.Button(label="Desconectar", valign=Gtk.Align.CENTER)
                disc_btn.add_css_class("flat")
                disc_uuid = matched["uuid"] if matched else ""
                disc_btn.connect("clicked", lambda _b, s=ssid, u=disc_uuid: self._disconnect_conn(u, s))
                row.add_suffix(disc_btn)
            else:
                if matched:
                    cuuid = matched["uuid"]
                    edit_btn = Gtk.Button(
                        icon_name="emblem-system-symbolic",
                        valign=Gtk.Align.CENTER,
                        tooltip_text="Modificar red",
                    )
                    edit_btn.add_css_class("flat")
                    edit_btn.connect("clicked", lambda _b, u=cuuid, n=ssid: self._open_modify_dialog(u, n, False))
                    row.add_suffix(edit_btn)

                    forget_btn = Gtk.Button(
                        icon_name="user-trash-symbolic",
                        valign=Gtk.Align.CENTER,
                        tooltip_text="Olvidar red",
                    )
                    forget_btn.add_css_class("flat")
                    forget_btn.connect("clicked", lambda _b, u=cuuid, n=ssid: self._confirm_forget_network(u, n))
                    row.add_suffix(forget_btn)
                elif net["security"] != "Abierta":
                    row.add_suffix(Gtk.Image.new_from_icon_name("system-lock-screen-symbolic"))

                row.connect(
                    "activated",
                    lambda _r, n=net, sv_uuid=(matched["uuid"] if matched else ""): self._connect_network(n, sv_uuid),
                )

            self._networks_group.add(row)
            self._network_rows.append(row)

    def _rebuild_saved_connections(self, saved_conns: list[dict]) -> None:
        if self._saved_group is None:
            return

        for row in self._saved_rows:
            self._saved_group.remove(row)
        self._saved_rows.clear()

        if not saved_conns:
            row = Adw.ActionRow(
                title="Sin redes guardadas",
                subtitle="Las redes a las que te conectes aparecerán aquí",
            )
            self._saved_group.add(row)
            self._saved_rows.append(row)
            return

        for conn in saved_conns[:30]:
            cuuid = conn["uuid"]
            cname = conn["name"]
            ctype = conn["type"]
            is_active = bool(conn["active"])

            sub_parts: list[str] = []
            if is_active:
                dev_part = f" ({conn['device']})" if conn.get("device") else ""
                sub_parts.append(f"Conectada{dev_part}")
            sub_parts.append(_conn_type_label(ctype))
            if ctype == "802-11-wireless" and conn.get("ssid") and conn["ssid"] != cname:
                sub_parts.append(f"SSID {conn['ssid']}")
            sub_parts.append("Automática" if conn["autoconnect"] else "Manual")

            row = Adw.ActionRow(title=cname, subtitle=" · ".join(sub_parts))
            row.add_prefix(Gtk.Image.new_from_icon_name(_conn_type_icon(ctype)))
            row.set_activatable(True)
            row.connect("activated", lambda _r, u=cuuid, n=cname, act=is_active: self._open_modify_dialog(u, n, act))

            if is_active:
                disc_btn = Gtk.Button(label="Desconectar", valign=Gtk.Align.CENTER)
                disc_btn.add_css_class("flat")
                disc_btn.connect("clicked", lambda _b, u=cuuid, n=cname: self._disconnect_conn(u, n))
                row.add_suffix(disc_btn)

            edit_btn = Gtk.Button(
                icon_name="emblem-system-symbolic",
                valign=Gtk.Align.CENTER,
                tooltip_text="Modificar red",
            )
            edit_btn.add_css_class("flat")
            edit_btn.connect("clicked", lambda _b, u=cuuid, n=cname, act=is_active: self._open_modify_dialog(u, n, act))
            row.add_suffix(edit_btn)

            forget_btn = Gtk.Button(
                icon_name="user-trash-symbolic",
                valign=Gtk.Align.CENTER,
                tooltip_text="Olvidar red",
            )
            forget_btn.add_css_class("flat")
            forget_btn.connect("clicked", lambda _b, u=cuuid, n=cname: self._confirm_forget_network(u, n))
            row.add_suffix(forget_btn)

            self._saved_group.add(row)
            self._saved_rows.append(row)

    def _get_dialog_anchor(self) -> Gtk.Widget | None:
        return self._networks_group or self._saved_group or self._status_row

    @staticmethod
    def _build_modal_card(
        title: str,
        subtitle: str = "",
        *,
        start_widget: Gtk.Widget | None = None,
        end_widget: Gtk.Widget | None = None,
        prefix_icon: str | None = None,
    ) -> tuple[Gtk.Box, Gtk.Box]:
        card = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=0)

        header = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        header.add_css_class("inline-modal-header")
        if start_widget is not None:
            header.append(start_widget)
        if prefix_icon:
            header.append(Gtk.Image.new_from_icon_name(prefix_icon))

        centered = start_widget is not None
        tbox = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=1, valign=Gtk.Align.CENTER)
        tbox.set_hexpand(True)
        t_lbl = Gtk.Label(label=title, xalign=0.5 if centered else 0.0)
        t_lbl.add_css_class("heading")
        t_lbl.set_ellipsize(Pango.EllipsizeMode.END)
        tbox.append(t_lbl)
        if subtitle:
            s_lbl = Gtk.Label(label=subtitle, xalign=0.5 if centered else 0.0)
            s_lbl.add_css_class("caption")
            s_lbl.add_css_class("dim-label")
            s_lbl.set_ellipsize(Pango.EllipsizeMode.END)
            tbox.append(s_lbl)
        header.append(tbox)

        if end_widget is not None:
            header.append(end_widget)

        card.append(header)
        body = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=0)
        card.append(body)
        return card, body

    def _get_parent_height(self) -> int:
        anchor = self._get_dialog_anchor()
        root = anchor.get_root() if anchor is not None else None
        if isinstance(root, Gtk.Widget) and root.get_height() > 0:
            return root.get_height()
        return 680

    def _on_wifi_toggled(self, active: bool) -> None:
        state = "on" if active else "off"
        run_cmd_async(["nmcli", "radio", "wifi", state], lambda *_: self.refresh(), timeout=6.0)

    def _disconnect_conn(self, conn_uuid: str, name: str) -> None:
        if self._status_row:
            self._status_row.set_subtitle(f"Desconectando {name}...")
        target = ["uuid", conn_uuid] if conn_uuid else [name]
        run_cmd_async(["nmcli", "connection", "down", *target], lambda *_: self.refresh(), timeout=8.0)

    def _connect_uuid(self, conn_uuid: str, name: str) -> None:
        if self._status_row:
            self._status_row.set_subtitle(f"Conectando a {name}...")
        run_cmd_async(["nmcli", "connection", "up", "uuid", conn_uuid], self._on_connect_done, timeout=18.0)

    def _connect_network(self, net: dict, saved_uuid: str) -> None:
        ssid = net["ssid"]
        if saved_uuid:
            self._connect_uuid(saved_uuid, ssid)
            return
        if net["security"] == "Abierta":
            if self._status_row:
                self._status_row.set_subtitle(f"Conectando a {ssid}...")
            run_cmd_async(["nmcli", "device", "wifi", "connect", ssid], self._on_connect_done, timeout=18.0)
            return

        anchor = self._get_dialog_anchor()
        card, body = self._build_modal_card(
            f"Conectar a {ssid}",
            f"Seguridad: {net['security']}",
            prefix_icon="system-lock-screen-symbolic",
        )
        content = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=10)
        content.add_css_class("inline-modal-body")
        prompt_lbl = Gtk.Label(label="Ingresa la contraseña Wi-Fi:", xalign=0, wrap=True)
        content.append(prompt_lbl)

        entry = Gtk.PasswordEntry()
        entry.set_show_peek_icon(True)
        entry.set_hexpand(True)
        content.append(entry)
        body.append(content)

        footer = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8, halign=Gtk.Align.END)
        footer.add_css_class("inline-modal-footer")
        cancel_btn = Gtk.Button(label="Cancelar")
        cancel_btn.add_css_class("flat")
        connect_btn = Gtk.Button(label="Conectar")
        connect_btn.add_css_class("suggested-action")
        connect_btn.add_css_class("pill")
        footer.append(cancel_btn)
        footer.append(connect_btn)
        card.append(footer)

        close_modal = present_inline_modal(anchor, card, max_width=360, compact=True)
        cancel_btn.connect("clicked", lambda *_: close_modal())

        def _submit(*_args) -> None:
            pwd = entry.get_text()
            close_modal()
            if self._status_row:
                self._status_row.set_subtitle(f"Autenticando en {ssid}...")
            run_cmd_async(
                ["nmcli", "device", "wifi", "connect", ssid, "password", pwd],
                self._on_connect_done,
                timeout=20.0,
            )

        connect_btn.connect("clicked", _submit)
        entry.connect("activate", _submit)
        entry.grab_focus()

    def _on_connect_done(self, ok: bool, _out: str, err: str) -> None:
        if not ok and self._status_row:
            self._status_row.set_subtitle(f"Error al conectar: {err or 'verifica la contraseña'}")
        self.refresh()

    def _confirm_forget_network(
        self,
        conn_uuid: str,
        display_name: str,
        on_confirmed: Callable[[], None] | None = None,
    ) -> None:
        anchor = self._get_dialog_anchor()
        card, body = self._build_modal_card(
            f"¿Olvidar «{display_name}»?",
            prefix_icon="user-trash-symbolic",
        )
        content = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
        content.add_css_class("inline-modal-body")
        desc = Gtk.Label(
            label="Se eliminarán la contraseña y la configuración guardada de esta red. Tendrás que volver a autenticarte para conectarte.",
            xalign=0,
            wrap=True,
        )
        desc.add_css_class("dim-label")
        content.append(desc)
        body.append(content)

        footer = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8, halign=Gtk.Align.END)
        footer.add_css_class("inline-modal-footer")
        cancel_btn = Gtk.Button(label="Cancelar")
        cancel_btn.add_css_class("flat")
        forget_btn = Gtk.Button(label="Olvidar")
        forget_btn.add_css_class("destructive-action")
        forget_btn.add_css_class("pill")
        footer.append(cancel_btn)
        footer.append(forget_btn)
        card.append(footer)

        close_modal = present_inline_modal(anchor, card, max_width=360, compact=True)
        cancel_btn.connect("clicked", lambda *_: close_modal())

        def _on_confirm(*_args) -> None:
            close_modal()
            if on_confirmed is not None:
                on_confirmed()
            if self._status_row:
                self._status_row.set_subtitle(f"Olvidando {display_name}...")

            def _done(ok: bool, _out: str, err: str) -> None:
                if not ok and self._status_row:
                    self._status_row.set_subtitle(f"No se pudo olvidar la red: {err or 'error de NetworkManager'}")
                self.refresh()

            run_cmd_async(["nmcli", "connection", "delete", "uuid", conn_uuid], _done, timeout=8.0)

        forget_btn.connect("clicked", _on_confirm)

    def _load_connection_details(self, conn_uuid: str) -> tuple[dict | None, str | None]:
        ok, out, err = run_cmd(
            ["nmcli", "-t", "-f", _DETAIL_FIELDS, "connection", "show", "uuid", conn_uuid],
            timeout=5.0,
        )
        if not ok or not out:
            return None, err or "No se pudo leer la configuración de la red."

        psk = ""
        details_pre = parse_connection_details(out)
        if details_pre["type"] == "802-11-wireless" and details_pre["key_mgmt"] in ("wpa-psk", "sae"):
            ok_psk, psk_out, _ = run_cmd(
                ["nmcli", "-s", "-g", "802-11-wireless-security.psk", "connection", "show", "uuid", conn_uuid],
                timeout=4.0,
            )
            if ok_psk:
                psk = psk_out.splitlines()[0] if psk_out else ""

        return parse_connection_details(out, psk=psk), None

    def _open_modify_dialog(self, conn_uuid: str, display_name: str, is_active: bool) -> None:
        if self._status_row:
            self._status_row.set_subtitle(f"Cargando propiedades de {display_name}...")

        def _on_loaded(res: tuple[dict | None, str | None] | None, exc: Exception | None) -> None:
            if exc or res is None or res[0] is None:
                err_msg = str(exc) if exc else (res[1] if res else "Error al cargar propiedades")
                if self._status_row:
                    self._status_row.set_subtitle(err_msg)
                return
            self._present_modify_dialog(res[0], is_active)

        run_bg_async(lambda: self._load_connection_details(conn_uuid), _on_loaded)

    def _present_modify_dialog(self, details: dict, is_active: bool) -> None:
        anchor = self._get_dialog_anchor()
        if anchor is None or anchor.get_root() is None:
            return

        conn_uuid = details["uuid"]
        conn_name = details["id"] or conn_uuid
        ctype = details["type"]
        is_wifi = ctype == "802-11-wireless"
        is_eth = ctype == "802-3-ethernet"

        cancel_btn = Gtk.Button(label="Cancelar")
        cancel_btn.add_css_class("flat")
        save_btn = Gtk.Button(label="Guardar")
        save_btn.add_css_class("suggested-action")
        save_btn.add_css_class("pill")

        subtitle = details.get("ssid") or _conn_type_label(ctype)
        card, body = self._build_modal_card(
            conn_name,
            subtitle,
            start_widget=cancel_btn,
            end_widget=save_btn,
        )

        banner = Adw.Banner(title="")
        banner.set_revealed(False)
        body.append(banner)

        content_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=12)
        content_box.set_margin_start(12)
        content_box.set_margin_end(12)
        content_box.set_margin_top(12)
        content_box.set_margin_bottom(12)

        # Estado actual en vivo
        if is_active or details["runtime_ip4"]:
            live_group = Adw.PreferencesGroup(title="Estado actual")
            if details["runtime_device"]:
                dev_row = Adw.ActionRow(title="Interfaz", subtitle=details["runtime_device"])
                live_group.add(dev_row)
            if details["runtime_ip4"]:
                ip_row = Adw.ActionRow(title="Dirección IPv4", subtitle=", ".join(details["runtime_ip4"]))
                live_group.add(ip_row)
            if details["runtime_gw4"]:
                gw_row = Adw.ActionRow(title="Puerta de enlace", subtitle=details["runtime_gw4"])
                live_group.add(gw_row)
            if details["runtime_dns4"]:
                dns_live_row = Adw.ActionRow(title="DNS activo", subtitle=", ".join(details["runtime_dns4"]))
                live_group.add(dns_live_row)
            content_box.append(live_group)

        # General
        gen_group = Adw.PreferencesGroup(title="General")
        name_row = Adw.EntryRow(title="Nombre del perfil")
        name_row.set_text(conn_name)
        gen_group.add(name_row)

        autoconnect_row = Adw.SwitchRow(
            title="Conectar automáticamente",
            subtitle="Unirse al estar dentro del alcance",
        )
        autoconnect_row.set_active(bool(details["autoconnect"]))
        gen_group.add(autoconnect_row)

        prio_row = Adw.SpinRow.new_with_range(-999, 999, 1)
        prio_row.set_title("Prioridad de autoconexión")
        prio_row.set_subtitle("Mayor valor tiene preferencia")
        prio_row.set_value(float(details["autoconnect_priority"]))
        gen_group.add(prio_row)

        metered_row = Adw.ComboRow(title="Uso de datos medido")
        metered_row.set_model(Gtk.StringList.new([lbl for _, lbl in _METERED_OPTIONS]))
        metered_idx = next((i for i, (k, _) in enumerate(_METERED_OPTIONS) if k == details["metered"]), 0)
        metered_row.set_selected(metered_idx)
        gen_group.add(metered_row)

        hidden_row: Adw.SwitchRow | None = None
        if is_wifi:
            hidden_row = Adw.SwitchRow(
                title="Red oculta",
                subtitle="Sondear SSID aunque no se anuncie públicamente",
            )
            hidden_row.set_active(bool(details["hidden"]))
            gen_group.add(hidden_row)

        mac_row: Adw.ComboRow | None = None
        mac_options = list(_MAC_OPTIONS)
        if is_wifi or is_eth:
            cur_mac = details["cloned_mac"]
            if cur_mac and all(k != cur_mac for k, _ in mac_options):
                mac_options.append((cur_mac, f"Personalizada ({cur_mac})"))
            mac_row = Adw.ComboRow(title="Privacidad de dirección MAC")
            mac_row.set_model(Gtk.StringList.new([lbl for _, lbl in mac_options]))
            mac_idx = next((i for i, (k, _) in enumerate(mac_options) if k == cur_mac), 0)
            mac_row.set_selected(mac_idx)
            gen_group.add(mac_row)

        content_box.append(gen_group)

        # Seguridad Wi-Fi
        sec_combo: Adw.ComboRow | None = None
        psk_row: Adw.PasswordEntryRow | None = None
        if is_wifi:
            sec_group = Adw.PreferencesGroup(title="Seguridad Wi-Fi")
            if details["key_mgmt"] == "wpa-eap":
                eap_row = Adw.ActionRow(
                    title="Seguridad empresarial (802.1X)",
                    subtitle="Los ajustes EAP se conservan sin cambios",
                )
                sec_group.add(eap_row)
            else:
                sec_combo = Adw.ComboRow(title="Tipo de seguridad")
                sec_combo.set_model(Gtk.StringList.new([lbl for _, lbl in _WIFI_SEC_OPTIONS]))
                km = details["key_mgmt"]
                if km not in ("", "wpa-psk", "sae"):
                    km = "wpa-psk"
                sec_idx = next((i for i, (k, _) in enumerate(_WIFI_SEC_OPTIONS) if k == km), 1)
                sec_combo.set_selected(sec_idx)
                sec_group.add(sec_combo)

                psk_row = Adw.PasswordEntryRow(title="Contraseña")
                psk_row.set_text(details.get("psk") or "")
                psk_row.set_visible(km != "")
                sec_group.add(psk_row)

                def _on_sec_changed(combo: Adw.ComboRow, _pspec) -> None:
                    idx = combo.get_selected()
                    key = _WIFI_SEC_OPTIONS[idx][0] if 0 <= idx < len(_WIFI_SEC_OPTIONS) else ""
                    if psk_row is not None:
                        psk_row.set_visible(key != "")

                sec_combo.connect("notify::selected", _on_sec_changed)
            content_box.append(sec_group)

        # IP y DNS
        ip_group = Adw.PreferencesGroup(title="IP y DNS")
        ipv4_combo = Adw.ComboRow(title="Configuración IPv4")
        ipv4_combo.set_model(Gtk.StringList.new([lbl for _, lbl in _IPV4_OPTIONS]))
        ipv4_idx = next((i for i, (k, _) in enumerate(_IPV4_OPTIONS) if k == details["ipv4_method"]), 0)
        ipv4_combo.set_selected(ipv4_idx)
        ip_group.add(ipv4_combo)

        is_manual = details["ipv4_method"] == "manual"
        ip_addr_row = Adw.EntryRow(title="IPv4 / prefijo (ej: 192.168.1.50/24)")
        ip_addr_row.set_text(details["ipv4_addresses"])
        ip_addr_row.set_visible(is_manual)
        ip_group.add(ip_addr_row)

        gw_entry_row = Adw.EntryRow(title="Puerta de enlace (ej: 192.168.1.1)")
        gw_entry_row.set_text(details["ipv4_gateway"])
        gw_entry_row.set_visible(is_manual)
        ip_group.add(gw_entry_row)

        def _on_ipv4_changed(combo: Adw.ComboRow, _pspec) -> None:
            idx = combo.get_selected()
            manual = idx < len(_IPV4_OPTIONS) and _IPV4_OPTIONS[idx][0] == "manual"
            ip_addr_row.set_visible(manual)
            gw_entry_row.set_visible(manual)

        ipv4_combo.connect("notify::selected", _on_ipv4_changed)

        dns_row = Adw.EntryRow(title="Servidores DNS (ej: 1.1.1.1, 8.8.8.8)")
        dns_row.set_text(details["ipv4_dns"])
        ip_group.add(dns_row)

        ignore_dns_row = Adw.SwitchRow(
            title="Ignorar DNS automático",
            subtitle="Usar únicamente los servidores DNS indicados arriba",
        )
        ignore_dns_row.set_active(bool(details["ipv4_ignore_auto_dns"]))
        ip_group.add(ignore_dns_row)

        ipv6_combo = Adw.ComboRow(title="Configuración IPv6")
        ipv6_combo.set_model(Gtk.StringList.new([lbl for _, lbl in _IPV6_OPTIONS]))
        ipv6_idx = next((i for i, (k, _) in enumerate(_IPV6_OPTIONS) if k == details["ipv6_method"]), 0)
        ipv6_combo.set_selected(ipv6_idx)
        ip_group.add(ipv6_combo)
        content_box.append(ip_group)

        # Acciones
        act_group = Adw.PreferencesGroup(title="Acciones")
        conn_row = Adw.ActionRow(
            title="Desconectar ahora" if is_active else "Conectar ahora",
            subtitle="Aplicar estado de conexión inmediatamente",
        )
        conn_btn = Gtk.Button(
            label="Desconectar" if is_active else "Conectar",
            valign=Gtk.Align.CENTER,
        )
        conn_btn.add_css_class("pill" if not is_active else "flat")
        conn_row.add_suffix(conn_btn)
        act_group.add(conn_row)

        forget_row = Adw.ActionRow(
            title="Olvidar esta red",
            subtitle="Eliminar perfil guardado y credenciales",
        )
        forget_btn = Gtk.Button(label="Olvidar", valign=Gtk.Align.CENTER)
        forget_btn.add_css_class("destructive-action")
        forget_btn.add_css_class("pill")
        forget_row.add_suffix(forget_btn)
        act_group.add(forget_row)
        content_box.append(act_group)

        scroll = Gtk.ScrolledWindow()
        scroll.set_policy(Gtk.PolicyType.NEVER, Gtk.PolicyType.AUTOMATIC)
        scroll.set_overlay_scrolling(True)
        scroll.set_kinetic_scrolling(False)
        scroll.set_propagate_natural_height(True)
        scroll.set_max_content_height(min(480, max(280, self._get_parent_height() - 170)))
        scroll.set_child(content_box)
        body.append(scroll)

        close_modal = present_inline_modal(anchor, card, max_width=404)
        cancel_btn.connect("clicked", lambda *_: close_modal())

        def _on_conn_btn(*_args) -> None:
            close_modal()
            if is_active:
                self._disconnect_conn(conn_uuid, conn_name)
            else:
                self._connect_uuid(conn_uuid, conn_name)

        conn_btn.connect("clicked", _on_conn_btn)
        forget_btn.connect(
            "clicked",
            lambda *_: self._confirm_forget_network(conn_uuid, conn_name, on_confirmed=close_modal),
        )

        def _on_save(*_args) -> None:
            m_idx = metered_row.get_selected()
            metered_val = _METERED_OPTIONS[m_idx][0] if 0 <= m_idx < len(_METERED_OPTIONS) else "unknown"

            mac_val = ""
            if mac_row is not None:
                mc_idx = mac_row.get_selected()
                mac_val = mac_options[mc_idx][0] if 0 <= mc_idx < len(mac_options) else ""

            km_val = details["key_mgmt"]
            psk_val = details.get("psk") or ""
            if sec_combo is not None:
                sc_idx = sec_combo.get_selected()
                km_val = _WIFI_SEC_OPTIONS[sc_idx][0] if 0 <= sc_idx < len(_WIFI_SEC_OPTIONS) else ""
            if psk_row is not None:
                psk_val = psk_row.get_text()

            ip4_idx = ipv4_combo.get_selected()
            ip4_val = _IPV4_OPTIONS[ip4_idx][0] if 0 <= ip4_idx < len(_IPV4_OPTIONS) else "auto"

            ip6_idx = ipv6_combo.get_selected()
            ip6_val = _IPV6_OPTIONS[ip6_idx][0] if 0 <= ip6_idx < len(_IPV6_OPTIONS) else "auto"

            updated = {
                "id": name_row.get_text(),
                "type": ctype,
                "autoconnect": autoconnect_row.get_active(),
                "autoconnect_priority": int(round(prio_row.get_value())),
                "metered": metered_val,
                "hidden": hidden_row.get_active() if hidden_row is not None else False,
                "cloned_mac": mac_val,
                "key_mgmt": km_val,
                "psk": psk_val,
                "ipv4_method": ip4_val,
                "ipv4_addresses": ip_addr_row.get_text(),
                "ipv4_gateway": gw_entry_row.get_text(),
                "ipv4_dns": dns_row.get_text(),
                "ipv4_ignore_auto_dns": ignore_dns_row.get_active(),
                "ipv6_method": ip6_val,
            }

            cmds, err_msg = build_modify_commands(conn_uuid, details, updated)
            if err_msg:
                banner.set_title(err_msg)
                banner.set_revealed(True)
                return

            banner.set_revealed(False)
            save_btn.set_sensitive(False)
            cancel_btn.set_sensitive(False)

            def _apply_work() -> str | None:
                for cmd in cmds:
                    ok, _out, err_s = run_cmd(cmd, timeout=8.0)
                    if not ok:
                        return err_s or "Error al guardar la configuración."
                if is_active:
                    ok_up, _out_up, err_up = run_cmd(["nmcli", "connection", "up", "uuid", conn_uuid], timeout=18.0)
                    if not ok_up:
                        return err_up or "Cambios guardados, pero falló al reconectar."
                return None

            def _apply_done(err_res: str | None, exc: Exception | None) -> None:
                save_btn.set_sensitive(True)
                cancel_btn.set_sensitive(True)
                msg = str(exc) if exc else err_res
                if msg:
                    banner.set_title(msg)
                    banner.set_revealed(True)
                    self.refresh()
                    return
                close_modal()
                self.refresh()

            run_bg_async(_apply_work, _apply_done)

        save_btn.connect("clicked", _on_save)

    def _open_add_hidden_dialog(self) -> None:
        anchor = self._get_dialog_anchor()
        if anchor is None or anchor.get_root() is None:
            return

        cancel_btn = Gtk.Button(label="Cancelar")
        cancel_btn.add_css_class("flat")
        connect_btn = Gtk.Button(label="Conectar")
        connect_btn.add_css_class("suggested-action")
        connect_btn.add_css_class("pill")

        card, body = self._build_modal_card(
            "Añadir red oculta",
            "Wi-Fi sin difusión de SSID",
            start_widget=cancel_btn,
            end_widget=connect_btn,
        )

        banner = Adw.Banner(title="")
        banner.set_revealed(False)
        body.append(banner)

        content_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=12)
        content_box.set_margin_start(12)
        content_box.set_margin_end(12)
        content_box.set_margin_top(12)
        content_box.set_margin_bottom(12)

        group = Adw.PreferencesGroup(title="Datos de la red")

        ssid_row = Adw.EntryRow(title="Nombre de la red (SSID)")
        group.add(ssid_row)

        sec_row = Adw.ComboRow(title="Seguridad")
        sec_row.set_model(Gtk.StringList.new([lbl for _, lbl in _WIFI_SEC_OPTIONS]))
        sec_row.set_selected(1)
        group.add(sec_row)

        pwd_row = Adw.PasswordEntryRow(title="Contraseña")
        pwd_row.set_visible(True)
        group.add(pwd_row)

        def _on_sec_changed(combo: Adw.ComboRow, _pspec) -> None:
            idx = combo.get_selected()
            key = _WIFI_SEC_OPTIONS[idx][0] if 0 <= idx < len(_WIFI_SEC_OPTIONS) else ""
            pwd_row.set_visible(key != "")

        sec_row.connect("notify::selected", _on_sec_changed)

        hidden_sw = Adw.SwitchRow(
            title="Red oculta",
            subtitle="Enviar solicitud activa para este SSID",
        )
        hidden_sw.set_active(True)
        group.add(hidden_sw)

        auto_sw = Adw.SwitchRow(
            title="Conectar automáticamente",
            subtitle="Guardar y reconectar en futuras sesiones",
        )
        auto_sw.set_active(True)
        group.add(auto_sw)

        content_box.append(group)

        scroll = Gtk.ScrolledWindow()
        scroll.set_policy(Gtk.PolicyType.NEVER, Gtk.PolicyType.AUTOMATIC)
        scroll.set_overlay_scrolling(True)
        scroll.set_kinetic_scrolling(False)
        scroll.set_propagate_natural_height(True)
        scroll.set_max_content_height(min(420, max(260, self._get_parent_height() - 170)))
        scroll.set_child(content_box)
        body.append(scroll)

        close_modal = present_inline_modal(anchor, card, max_width=392)
        cancel_btn.connect("clicked", lambda *_: close_modal())

        def _on_connect(*_args) -> None:
            idx = sec_row.get_selected()
            sec_key = _WIFI_SEC_OPTIONS[idx][0] if 0 <= idx < len(_WIFI_SEC_OPTIONS) else ""
            ssid_val = ssid_row.get_text()
            pwd_val = pwd_row.get_text()

            add_cmd, err_msg = build_add_hidden_wifi_commands(
                ssid=ssid_val,
                security=sec_key,
                password=pwd_val,
                hidden=hidden_sw.get_active(),
                autoconnect=auto_sw.get_active(),
            )
            if err_msg:
                banner.set_title(err_msg)
                banner.set_revealed(True)
                return

            banner.set_revealed(False)
            connect_btn.set_sensitive(False)
            cancel_btn.set_sensitive(False)

            def _work() -> tuple[bool, str]:
                ok_add, out_add, err_add = run_cmd(add_cmd, timeout=8.0)
                if not ok_add:
                    return False, err_add or "No se pudo crear el perfil de red."
                m = _UUID_RE.search(out_add)
                up_target = ["uuid", m.group(1)] if m else [ssid_val.strip()]
                ok_up, _out_up, err_up = run_cmd(["nmcli", "connection", "up", *up_target], timeout=18.0)
                if not ok_up:
                    return True, err_up or "Perfil guardado, pero no se pudo conectar ahora."
                return True, ""

            def _done(res: tuple[bool, str] | None, exc: Exception | None) -> None:
                connect_btn.set_sensitive(True)
                cancel_btn.set_sensitive(True)
                if exc:
                    banner.set_title(str(exc))
                    banner.set_revealed(True)
                    return
                created, msg = res if res is not None else (False, "Error inesperado")
                if not created:
                    banner.set_title(msg)
                    banner.set_revealed(True)
                    return
                close_modal()
                if msg and self._status_row:
                    self._status_row.set_subtitle(msg)
                self.refresh()

            run_bg_async(_work, _done)

        connect_btn.connect("clicked", _on_connect)
