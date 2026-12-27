#!/usr/bin/env python3
"""
Zero-root Wayland Virtual Pointer & LATAM Keyboard Daemon for Yoga Book 9i.
Connects natively to Hyprland's zwlr_virtual_pointer_manager_v1 over $WAYLAND_DISPLAY
for sub-millisecond 120Hz trackpad motion/clicks/scroll, and dispatches wtype for
full Unicode/LATAM keystrokes without requiring /dev/uinput or root.
"""
import os
import select
import signal
import socket
import struct
import subprocess
import sys
import time

RUNTIME_DIR = os.environ.get("XDG_RUNTIME_DIR", f"/run/user/{os.getuid()}")
WAYLAND_DISPLAY = os.environ.get("WAYLAND_DISPLAY", "wayland-1")
SOCK_PATH = os.path.join(RUNTIME_DIR, "yogabook-input.sock")
PID_PATH = os.path.join(RUNTIME_DIR, "yogabook-input.pid")

WTYPE_BIN = "/home/tur/.nix-profile/bin/wtype"
if not os.path.exists(WTYPE_BIN):
    WTYPE_BIN = "wtype"


def wl_pad(b: bytes) -> bytes:
    rem = len(b) % 4
    return b + (b"\x00" * (4 - rem) if rem else b"")


def wl_str(s: str) -> bytes:
    raw = s.encode("utf-8") + b"\x00"
    return struct.pack("<I", len(raw)) + wl_pad(raw)


def wl_msg(oid: int, opcode: int, payload: bytes = b"") -> bytes:
    total = 8 + len(payload)
    return struct.pack("<II", oid, (total << 16) | (opcode & 0xFFFF)) + payload


def wl_fixed(val: float) -> int:
    return int(round(max(-8388600.0, min(8388600.0, val)) * 256.0))


class WaylandVirtualPointer:
    def __init__(self):
        self.sock = None
        self.vptr_id = 0
        self.t0 = time.monotonic()
        self.connect()

    def now_ms(self) -> int:
        return int((time.monotonic() - self.t0) * 1000.0) & 0xFFFFFFFF

    def connect(self):
        wl_path = os.path.join(RUNTIME_DIR, WAYLAND_DISPLAY)
        s = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        s.connect(wl_path)

        # 1=wl_display, 2=wl_registry, 3=wl_callback(sync)
        s.sendall(wl_msg(1, 1, struct.pack("<I", 2)) + wl_msg(1, 0, struct.pack("<I", 3)))

        seat_global = None
        vpm_global = None
        buf = b""
        synced = False
        while not synced:
            chunk = s.recv(4096)
            if not chunk:
                raise RuntimeError("Wayland socket closed during handshake")
            buf += chunk
            while len(buf) >= 8:
                oid, sz_op = struct.unpack("<II", buf[:8])
                sz, op = sz_op >> 16, sz_op & 0xFFFF
                if len(buf) < sz:
                    break
                body = buf[8:sz]
                buf = buf[sz:]
                if oid == 2 and op == 0:
                    gname, slen = struct.unpack("<II", body[:8])
                    iface = body[8 : 8 + slen - 1].decode("utf-8", errors="replace")
                    ver_off = 8 + ((slen + 3) & ~3)
                    gver = struct.unpack("<I", body[ver_off : ver_off + 4])[0]
                    if iface == "wl_seat" and seat_global is None:
                        seat_global = (gname, min(gver, 7))
                    elif iface == "zwlr_virtual_pointer_manager_v1":
                        vpm_global = (gname, min(gver, 2))
                elif oid == 3 and op == 0:
                    synced = True

        if not vpm_global:
            raise RuntimeError("zwlr_virtual_pointer_manager_v1 not advertised by compositor")

        # Bind wl_seat -> oid 4 (optional), zwlr_virtual_pointer_manager_v1 -> oid 5, create vptr -> oid 6
        msgs = b""
        seat_oid = 0
        if seat_global:
            seat_oid = 4
            msgs += wl_msg(2, 0, struct.pack("<I", seat_global[0]) + wl_str("wl_seat") + struct.pack("<II", seat_global[1], seat_oid))

        vpm_oid = 5
        vptr_oid = 6
        msgs += wl_msg(
            2,
            0,
            struct.pack("<I", vpm_global[0])
            + wl_str("zwlr_virtual_pointer_manager_v1")
            + struct.pack("<II", vpm_global[1], vpm_oid),
        )
        # create_virtual_pointer(seat, new_id)
        msgs += wl_msg(vpm_oid, 0, struct.pack("<II", seat_oid, vptr_oid))
        # sync callback -> oid 7
        msgs += wl_msg(1, 0, struct.pack("<I", 7))
        s.sendall(msgs)

        synced2 = False
        while not synced2:
            chunk = s.recv(4096)
            if not chunk:
                raise RuntimeError("Wayland socket closed creating virtual pointer")
            buf += chunk
            while len(buf) >= 8:
                oid, sz_op = struct.unpack("<II", buf[:8])
                sz, op = sz_op >> 16, sz_op & 0xFFFF
                if len(buf) < sz:
                    break
                body = buf[8:sz]
                buf = buf[sz:]
                if oid == 1 and op == 0:
                    obj_id, code = struct.unpack("<II", body[:8])
                    raise RuntimeError(f"Wayland protocol error on obj {obj_id} code {code}")
                if oid == 7 and op == 0:
                    synced2 = True

        s.setblocking(False)
        self.sock = s
        self.vptr_id = vptr_oid

    def drain(self):
        if not self.sock:
            return
        try:
            while self.sock.recv(4096):
                pass
        except BlockingIOError:
            pass
        except OSError:
            self.connect()

    def send_raw(self, data: bytes):
        try:
            self.sock.sendall(data)
        except OSError:
            self.connect()
            self.sock.sendall(data)

    def move(self, dx: float, dy: float):
        ms = self.now_ms()
        pkt = wl_msg(self.vptr_id, 0, struct.pack("<Iii", ms, wl_fixed(dx), wl_fixed(dy)))
        pkt += wl_msg(self.vptr_id, 4)  # frame
        self.send_raw(pkt)

    def button(self, btn: int, state: int):
        ms = self.now_ms()
        pkt = wl_msg(self.vptr_id, 2, struct.pack("<III", ms, btn, state))
        pkt += wl_msg(self.vptr_id, 4)
        self.send_raw(pkt)

    def click(self, btn: int):
        ms = self.now_ms()
        pkt = wl_msg(self.vptr_id, 2, struct.pack("<III", ms, btn, 1))
        pkt += wl_msg(self.vptr_id, 4)
        pkt += wl_msg(self.vptr_id, 2, struct.pack("<III", (ms + 2) & 0xFFFFFFFF, btn, 0))
        pkt += wl_msg(self.vptr_id, 4)
        self.send_raw(pkt)

    def scroll(self, dx: float, dy: float):
        ms = self.now_ms()
        pkt = wl_msg(self.vptr_id, 5, struct.pack("<I", 1))  # axis_source = finger
        if abs(dy) > 0.001:
            pkt += wl_msg(self.vptr_id, 3, struct.pack("<IIi", ms, 0, wl_fixed(dy)))
        if abs(dx) > 0.001:
            pkt += wl_msg(self.vptr_id, 3, struct.pack("<IIi", ms, 1, wl_fixed(dx)))
        pkt += wl_msg(self.vptr_id, 4)
        self.send_raw(pkt)


def run_wtype(mods_csv: str, mode: str, value: str):
    args = [WTYPE_BIN]
    mods = [m for m in mods_csv.split(",") if m in ("shift", "ctrl", "alt", "logo", "altgr") and m != "none"]
    active_mods = []
    for m in mods:
        wmod = "alt" if m == "altgr" else m
        args.extend(["-M", wmod])
        active_mods.append(wmod)

    if mode == "KEY":
        args.extend(["-k", value])
    else:
        args.extend(["--", value])

    for wmod in reversed(active_mods):
        args.extend(["-m", wmod])

    subprocess.Popen(args, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)


def handle_line(vptr: WaylandVirtualPointer, line: str):
    parts = line.rstrip("\r\n").split(" ", 2)
    if not parts:
        return
    cmd = parts[0]
    if cmd == "MOVE" and len(parts) >= 3:
        sub = parts[2].split()
        dx = float(parts[1])
        dy = float(sub[0]) if sub else 0.0
        vptr.move(dx, dy)
    elif cmd == "BTN" and len(parts) >= 3:
        vptr.button(int(parts[1]), int(parts[2]))
    elif cmd == "CLICK" and len(parts) >= 2:
        vptr.click(int(parts[1]))
    elif cmd == "SCROLL" and len(parts) >= 3:
        vptr.scroll(float(parts[1]), float(parts[2]))
    elif cmd == "TEXT" and len(parts) >= 3:
        run_wtype(parts[1], "TEXT", parts[2])
    elif cmd == "KEY" and len(parts) >= 3:
        run_wtype(parts[1], "KEY", parts[2])


def main():
    if os.path.exists(PID_PATH):
        try:
            old = int(open(PID_PATH).read().strip())
            if old != os.getpid():
                os.kill(old, signal.SIGTERM)
                time.sleep(0.1)
        except Exception:
            pass

    with open(PID_PATH, "w") as f:
        f.write(str(os.getpid()))

    if os.path.exists(SOCK_PATH):
        try:
            os.unlink(SOCK_PATH)
        except OSError:
            pass

    vptr = WaylandVirtualPointer()

    srv = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    srv.bind(SOCK_PATH)
    os.chmod(SOCK_PATH, 0o600)
    srv.listen(8)
    srv.setblocking(False)

    clients = {}

    def cleanup(*_a):
        for c in list(clients.keys()):
            try:
                c.close()
            except Exception:
                pass
        try:
            srv.close()
        except Exception:
            pass
        for p in (SOCK_PATH, PID_PATH):
            try:
                os.unlink(p)
            except Exception:
                pass
        sys.exit(0)

    signal.signal(signal.SIGTERM, cleanup)
    signal.signal(signal.SIGINT, cleanup)

    while True:
        rlist = [srv, vptr.sock] + list(clients.keys())
        readable, _, _ = select.select(rlist, [], [], 5.0)
        for fd in readable:
            if fd is srv:
                conn, _ = srv.accept()
                conn.setblocking(False)
                clients[conn] = b""
            elif fd is vptr.sock:
                vptr.drain()
            else:
                try:
                    data = fd.recv(4096)
                except OSError:
                    data = b""
                if not data:
                    clients.pop(fd, None)
                    try:
                        fd.close()
                    except Exception:
                        pass
                    continue
                buf = clients[fd] + data
                while b"\n" in buf:
                    raw_line, buf = buf.split(b"\n", 1)
                    try:
                        handle_line(vptr, raw_line.decode("utf-8", errors="replace"))
                    except Exception as exc:
                        sys.stderr.write(f"yogabook-input err: {exc}\n")
                clients[fd] = buf


if __name__ == "__main__":
    main()
