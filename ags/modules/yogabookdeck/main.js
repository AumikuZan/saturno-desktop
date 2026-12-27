const { Gdk, Gio, GLib } = imports.gi;
import App from 'resource:///com/github/Aylur/ags/app.js';
import Hyprland from 'resource:///com/github/Aylur/ags/service/hyprland.js';
import Widget from 'resource:///com/github/Aylur/ags/widget.js';
import * as Utils from 'resource:///com/github/Aylur/ags/utils.js';
import { MaterialIcon } from '../.commonwidgets/materialicon.js';

export const KEYBOARD_WORKSPACE_ID = 20;

const ACCENT_ACUTE = { a: 'á', e: 'é', i: 'í', o: 'ó', u: 'ú', A: 'Á', E: 'É', I: 'Í', O: 'Ó', U: 'Ú' };
const ACCENT_DIAERESIS = { u: 'ü', U: 'Ü', a: 'ä', e: 'ë', i: 'ï', o: 'ö', A: 'Ä', E: 'Ë', I: 'Ï', O: 'Ö' };

// Spanish LATAM layout rows
const FN_ROW = [
    { type: 'key', label: 'Esc', code: 'Escape', cls: 'yb-key-fn' },
    { type: 'key', label: 'F1', code: 'F1', cls: 'yb-key-fn' },
    { type: 'key', label: 'F2', code: 'F2', cls: 'yb-key-fn' },
    { type: 'key', label: 'F3', code: 'F3', cls: 'yb-key-fn' },
    { type: 'key', label: 'F4', code: 'F4', cls: 'yb-key-fn' },
    { type: 'key', label: 'F5', code: 'F5', cls: 'yb-key-fn' },
    { type: 'key', label: 'F6', code: 'F6', cls: 'yb-key-fn' },
    { type: 'key', label: 'F7', code: 'F7', cls: 'yb-key-fn' },
    { type: 'key', label: 'F8', code: 'F8', cls: 'yb-key-fn' },
    { type: 'key', label: 'F9', code: 'F9', cls: 'yb-key-fn' },
    { type: 'key', label: 'F10', code: 'F10', cls: 'yb-key-fn' },
    { type: 'key', label: 'F11', code: 'F11', cls: 'yb-key-fn' },
    { type: 'key', label: 'F12', code: 'F12', cls: 'yb-key-fn' },
    { type: 'key', label: 'Impr', code: 'Print', cls: 'yb-key-fn' },
    { type: 'key', label: 'Supr', code: 'Delete', cls: 'yb-key-fn', repeat: true },
];

const MAIN_ROWS = [
    [
        { type: 'char', n: '|', s: '°', a: '¬' },
        { type: 'char', n: '1', s: '!' },
        { type: 'char', n: '2', s: '"' },
        { type: 'char', n: '3', s: '#' },
        { type: 'char', n: '4', s: '$' },
        { type: 'char', n: '5', s: '%' },
        { type: 'char', n: '6', s: '&' },
        { type: 'char', n: '7', s: '/' },
        { type: 'char', n: '8', s: '(' },
        { type: 'char', n: '9', s: ')' },
        { type: 'char', n: '0', s: '=' },
        { type: 'char', n: "'", s: '?', a: '\\' },
        { type: 'char', n: '¿', s: '¡' },
        { type: 'key', label: '⌫', code: 'BackSpace', cls: 'yb-key-wide', repeat: true },
    ],
    [
        { type: 'key', label: 'Tab ⇥', code: 'Tab', cls: 'yb-key-tab' },
        { type: 'char', n: 'q', s: 'Q', a: '@' },
        { type: 'char', n: 'w', s: 'W' },
        { type: 'char', n: 'e', s: 'E' },
        { type: 'char', n: 'r', s: 'R' },
        { type: 'char', n: 't', s: 'T' },
        { type: 'char', n: 'y', s: 'Y' },
        { type: 'char', n: 'u', s: 'U' },
        { type: 'char', n: 'i', s: 'I' },
        { type: 'char', n: 'o', s: 'O' },
        { type: 'char', n: 'p', s: 'P' },
        { type: 'dead', n: '´', s: '¨' },
        { type: 'char', n: '+', s: '*', a: '~' },
        { type: 'char', n: '}', s: ']', a: '`' },
    ],
    [
        { type: 'caps', label: 'Mayús', cls: 'yb-key-caps' },
        { type: 'char', n: 'a', s: 'A' },
        { type: 'char', n: 's', s: 'S' },
        { type: 'char', n: 'd', s: 'D' },
        { type: 'char', n: 'f', s: 'F' },
        { type: 'char', n: 'g', s: 'G' },
        { type: 'char', n: 'h', s: 'H' },
        { type: 'char', n: 'j', s: 'J' },
        { type: 'char', n: 'k', s: 'K' },
        { type: 'char', n: 'l', s: 'L' },
        { type: 'char', n: 'ñ', s: 'Ñ' },
        { type: 'char', n: '{', s: '[', a: '^' },
        { type: 'key', label: '↵ Enter', code: 'Return', cls: 'yb-key-enter' },
    ],
    [
        { type: 'mod', mod: 'shift', label: '⇧ Shift', cls: 'yb-key-shift' },
        { type: 'char', n: '<', s: '>' },
        { type: 'char', n: 'z', s: 'Z' },
        { type: 'char', n: 'x', s: 'X' },
        { type: 'char', n: 'c', s: 'C' },
        { type: 'char', n: 'v', s: 'V' },
        { type: 'char', n: 'b', s: 'B' },
        { type: 'char', n: 'n', s: 'N' },
        { type: 'char', n: 'm', s: 'M' },
        { type: 'char', n: ',', s: ';' },
        { type: 'char', n: '.', s: ':' },
        { type: 'char', n: '-', s: '_' },
        { type: 'key', label: '↑', code: 'Up', cls: 'yb-key-arrow', repeat: true },
        { type: 'mod', mod: 'shift', label: '⇧', cls: 'yb-key-shift-r' },
    ],
    [
        { type: 'mod', mod: 'ctrl', label: 'Ctrl', cls: 'yb-key-ctrl' },
        { type: 'mod', mod: 'logo', label: 'Super', cls: 'yb-key-ctrl' },
        { type: 'mod', mod: 'alt', label: 'Alt', cls: 'yb-key-ctrl' },
        { type: 'altgr', label: 'AltGr', cls: 'yb-key-ctrl' },
        { type: 'char', n: ' ', s: ' ', label: 'Espacio', cls: 'yb-key-space', hexpand: true, repeat: true },
        { type: 'key', label: '←', code: 'Left', cls: 'yb-key-arrow', repeat: true },
        { type: 'key', label: '↓', code: 'Down', cls: 'yb-key-arrow', repeat: true },
        { type: 'key', label: '→', code: 'Right', cls: 'yb-key-arrow', repeat: true },
    ],
];

class InputDaemonClient {
    constructor() {
        this._conn = null;
        this._out = null;
        this._starting = false;
        this._sockPath = `${GLib.getenv('XDG_RUNTIME_DIR') || '/run/user/1000'}/yogabook-input.sock`;
    }

    ensureDaemon() {
        if (this._out) return true;
        try {
            if (GLib.file_test(this._sockPath, GLib.FileTest.EXISTS)) {
                const client = new Gio.SocketClient();
                const addr = Gio.UnixSocketAddress.new(this._sockPath);
                this._conn = client.connect(addr, null);
                this._out = this._conn.get_output_stream();
                return true;
            }
        } catch (_e) {
            this._conn = null;
            this._out = null;
        }

        if (!this._starting) {
            this._starting = true;
            const daemonScript = `${App.configDir}/scripts/wayland_input_daemon.py`;
            Utils.execAsync(['python3', daemonScript]).catch(() => {});
            Utils.timeout(250, () => { this._starting = false; });
        }
        return false;
    }

    send(line) {
        if (!this.ensureDaemon() || !this._out) return;
        try {
            const bytes = new TextEncoder().encode(`${line}\n`);
            this._out.write_all(bytes, null);
        } catch (_e) {
            this._conn = null;
            this._out = null;
        }
    }
}

export default (monitor = 1) => {
    const ipc = new InputDaemonClient();
    ipc.ensureDaemon();

    let lastNormalWs = 11;
    let capsLock = false;
    let altGrActive = false;
    let deadKey = null; // 'acute' | 'diaeresis' | null
    let sideBySideLayout = false;
    let dragLocked = false;
    const mods = { shift: false, ctrl: false, alt: false, logo: false };

    const keyUpdaters = [];
    const modUpdaters = [];

    const refreshKeyLabels = () => {
        for (const fn of keyUpdaters) fn();
        for (const fn of modUpdaters) fn();
    };

    const activeModsCsv = (includeShift = false) => {
        const list = [];
        if (mods.ctrl) list.push('ctrl');
        if (mods.alt) list.push('alt');
        if (mods.logo) list.push('logo');
        if (includeShift && mods.shift) list.push('shift');
        return list.length > 0 ? list.join(',') : 'none';
    };

    const clearOneShotMods = () => {
        let changed = false;
        for (const k of ['shift', 'ctrl', 'alt', 'logo']) {
            if (mods[k]) {
                mods[k] = false;
                changed = true;
            }
        }
        if (altGrActive) {
            altGrActive = false;
            changed = true;
        }
        if (changed) refreshKeyLabels();
    };

    const focusUpperMonitorIfNeeded = () => {
        const focused = (Hyprland.monitors || []).find(m => m.focused);
        if (focused && focused.id === monitor) {
            const other = (Hyprland.monitors || []).find(m => m.id !== monitor);
            if (other?.name) {
                Hyprland.messageAsync(`dispatch focusmonitor ${other.name}`).catch(() => {});
            }
        }
    };

    const emitChar = (spec) => {
        focusUpperMonitorIfNeeded();
        const isShifted = Boolean(mods.shift) !== Boolean(capsLock && spec.n.toLowerCase() !== spec.n.toUpperCase());
        let ch = spec.n;
        if (altGrActive && spec.a) {
            ch = spec.a;
        } else if (mods.shift) {
            ch = spec.s ?? spec.n.toUpperCase();
        } else if (isShifted) {
            ch = spec.s ?? spec.n.toUpperCase();
        }

        if (deadKey) {
            const map = deadKey === 'acute' ? ACCENT_ACUTE : ACCENT_DIAERESIS;
            deadKey = null;
            if (map[ch]) {
                ch = map[ch];
            } else if (ch === ' ') {
                ch = deadKey === 'acute' ? '´' : '¨';
            }
        }

        // If Ctrl/Alt/Super are active (e.g. Ctrl+C), send base lowercase letter with modifiers
        if (mods.ctrl || mods.alt || mods.logo) {
            ipc.send(`TEXT ${activeModsCsv(true)} ${spec.n}`);
        } else {
            ipc.send(`TEXT none ${ch}`);
        }
        clearOneShotMods();
    };

    const emitSpecialKey = (code) => {
        focusUpperMonitorIfNeeded();
        deadKey = null;
        ipc.send(`KEY ${activeModsCsv(true)} ${code}`);
        clearOneShotMods();
    };

    const buildKeyButton = (spec) => {
        let repeatDelayId = 0;
        let repeatTickId = 0;

        const stopRepeat = () => {
            if (repeatDelayId) { try { GLib.source_remove(repeatDelayId); } catch {} repeatDelayId = 0; }
            if (repeatTickId) { try { GLib.source_remove(repeatTickId); } catch {} repeatTickId = 0; }
        };

        const mainLbl = Widget.Label({
            className: 'yb-key-main',
            label: spec.label || spec.n || '',
        });

        const subLbl = Widget.Label({
            className: 'yb-key-sub',
            label: spec.a ? `${spec.s || ''} ${spec.a}`.trim() : (spec.s && spec.s.toUpperCase() !== (spec.n || '').toUpperCase() ? spec.s : ''),
            visible: Boolean(spec.a || (spec.s && spec.s.toUpperCase() !== (spec.n || '').toUpperCase())),
        });

        const content = spec.type === 'char' && !spec.label
            ? Widget.Overlay({
                child: Widget.Box({ hpack: 'center', vpack: 'center', hexpand: true, vexpand: true, children: [mainLbl] }),
                overlays: [Widget.Box({ hpack: 'end', vpack: 'start', className: 'yb-key-sub-box', children: [subLbl] })],
            })
            : Widget.Box({ hpack: 'center', vpack: 'center', children: [mainLbl] });

        const fireAction = () => {
            if (spec.type === 'char') {
                emitChar(spec);
            } else if (spec.type === 'dead') {
                deadKey = mods.shift ? 'diaeresis' : 'acute';
                clearOneShotMods();
                refreshKeyLabels();
            } else if (spec.type === 'key') {
                emitSpecialKey(spec.code);
            } else if (spec.type === 'caps') {
                capsLock = !capsLock;
                refreshKeyLabels();
            } else if (spec.type === 'altgr') {
                altGrActive = !altGrActive;
                refreshKeyLabels();
            } else if (spec.type === 'mod') {
                mods[spec.mod] = !mods[spec.mod];
                refreshKeyLabels();
            }
        };

        const btn = Widget.Button({
            className: `yb-key ${spec.cls || 'yb-key-std'}`,
            hexpand: spec.hexpand !== undefined ? spec.hexpand : !spec.cls,
            vexpand: true,
            canFocus: false,
            child: content,
            setup: (self) => {
                self._customTouch = true;
                self.add_events(Gdk.EventMask.TOUCH_MASK | Gdk.EventMask.BUTTON_PRESS_MASK | Gdk.EventMask.BUTTON_RELEASE_MASK);

                const onDown = () => {
                    stopRepeat();
                    self.toggleClassName('yb-key-pressed', true);
                    fireAction();
                    if (spec.repeat) {
                        repeatDelayId = GLib.timeout_add(GLib.PRIORITY_DEFAULT, 340, () => {
                            repeatDelayId = 0;
                            repeatTickId = GLib.timeout_add(GLib.PRIORITY_DEFAULT, 55, () => {
                                fireAction();
                                return GLib.SOURCE_CONTINUE;
                            });
                            return GLib.SOURCE_REMOVE;
                        });
                    }
                };

                const onUp = () => {
                    stopRepeat();
                    self.toggleClassName('yb-key-pressed', false);
                };

                self.on('touch-event', (_w, event) => {
                    const t = event.get_event_type();
                    if (t === Gdk.EventType.TOUCH_BEGIN) { onDown(); return true; }
                    if (t === Gdk.EventType.TOUCH_END || t === Gdk.EventType.TOUCH_CANCEL) { onUp(); return true; }
                    return true;
                });

                self.on('button-press-event', (_w, event) => {
                    const [, b] = event.get_button();
                    if (b === 1) { onDown(); return true; }
                    return false;
                });

                self.on('button-release-event', () => { onUp(); return true; });
                self.on('leave-notify-event', () => { onUp(); return false; });
            },
        });

        if (spec.type === 'char' && !spec.label) {
            keyUpdaters.push(() => {
                if (altGrActive && spec.a) {
                    mainLbl.label = spec.a;
                } else if (mods.shift) {
                    mainLbl.label = spec.s ?? spec.n.toUpperCase();
                } else if (capsLock && spec.n.toLowerCase() !== spec.n.toUpperCase()) {
                    mainLbl.label = spec.s ?? spec.n.toUpperCase();
                } else {
                    mainLbl.label = spec.n;
                }
            });
        } else if (spec.type === 'dead') {
            modUpdaters.push(() => {
                mainLbl.label = mods.shift ? spec.s : spec.n;
                btn.toggleClassName('yb-key-latched', Boolean(deadKey));
            });
        } else if (spec.type === 'caps') {
            modUpdaters.push(() => btn.toggleClassName('yb-key-latched', capsLock));
        } else if (spec.type === 'altgr') {
            modUpdaters.push(() => btn.toggleClassName('yb-key-latched', altGrActive));
        } else if (spec.type === 'mod') {
            modUpdaters.push(() => btn.toggleClassName('yb-key-latched', Boolean(mods[spec.mod])));
        }

        return btn;
    };

    const fnRowBox = Widget.Box({
        className: 'yb-row yb-fn-row spacing-h-4',
        hexpand: true,
        children: FN_ROW.map(buildKeyButton),
    });

    const mainRowsBox = Widget.Box({
        vertical: true,
        hexpand: true,
        vexpand: true,
        className: 'yb-rows-container spacing-v-5',
        children: [
            fnRowBox,
            ...MAIN_ROWS.map(row => Widget.Box({
                className: 'yb-row spacing-h-5',
                hexpand: true,
                vexpand: true,
                children: row.map(buildKeyButton),
            })),
        ],
    });

    // === VIRTUAL TRACKPAD + SCROLL STRIP ===
    const dragLockBtn = Widget.Button({
        className: 'yb-pad-btn',
        canFocus: false,
        label: 'Arrastrar',
        onClicked: () => {
            dragLocked = !dragLocked;
            dragLockBtn.toggleClassName('yb-key-latched', dragLocked);
            ipc.send(`BTN 272 ${dragLocked ? 1 : 0}`);
        },
    });

    const makePadClickBtn = (label, btnCode) => Widget.Button({
        className: 'yb-pad-btn',
        hexpand: true,
        canFocus: false,
        label,
        setup: (self) => {
            self._customTouch = true;
            self.add_events(Gdk.EventMask.TOUCH_MASK | Gdk.EventMask.BUTTON_PRESS_MASK | Gdk.EventMask.BUTTON_RELEASE_MASK);
            const down = () => {
                if (dragLocked && btnCode === 272) {
                    dragLocked = false;
                    dragLockBtn.toggleClassName('yb-key-latched', false);
                }
                self.toggleClassName('yb-key-pressed', true);
                ipc.send(`BTN ${btnCode} 1`);
            };
            const up = () => {
                self.toggleClassName('yb-key-pressed', false);
                ipc.send(`BTN ${btnCode} 0`);
            };
            self.on('touch-event', (_w, ev) => {
                const t = ev.get_event_type();
                if (t === Gdk.EventType.TOUCH_BEGIN) { down(); return true; }
                if (t === Gdk.EventType.TOUCH_END || t === Gdk.EventType.TOUCH_CANCEL) { up(); return true; }
                return true;
            });
            self.on('button-press-event', (_w, ev) => {
                if (ev.get_button()[1] === 1) { down(); return true; }
                return false;
            });
            self.on('button-release-event', () => { up(); return true; });
        },
    });

    const trackpadSurface = Widget.EventBox({
        aboveChild: true,
        visibleWindow: true,
        hexpand: true,
        vexpand: true,
        className: 'yb-trackpad-surface',
        child: Widget.Box({
            hpack: 'center',
            vpack: 'center',
            vertical: true,
            children: [
                MaterialIcon('touch_app', 'large', { className: 'icon-material txt-large yb-trackpad-watermark' }),
                Widget.Label({ className: 'yb-trackpad-hint', label: 'Trackpad · Toca para clic' }),
            ],
        }),
        setup: (self) => {
            let active = false;
            let lastX = 0, lastY = 0;
            let startX = 0, startY = 0;
            let startUs = 0;

            self.add_events(
                Gdk.EventMask.TOUCH_MASK |
                Gdk.EventMask.BUTTON_PRESS_MASK |
                Gdk.EventMask.BUTTON_RELEASE_MASK |
                Gdk.EventMask.POINTER_MOTION_MASK
            );

            const beginAt = (x, y) => {
                active = true;
                lastX = startX = x;
                lastY = startY = y;
                startUs = GLib.get_monotonic_time();
            };

            const moveAt = (x, y) => {
                if (!active) return;
                const rawDx = x - lastX;
                const rawDy = y - lastY;
                lastX = x;
                lastY = y;
                const speed = Math.hypot(rawDx, rawDy);
                if (speed < 0.05) return;
                const gain = 1.45 + Math.min(1.35, speed * 0.075);
                ipc.send(`MOVE ${(rawDx * gain).toFixed(2)} ${(rawDy * gain).toFixed(2)}`);
            };

            const endAt = (x, y, cancelled = false) => {
                if (!active) return;
                active = false;
                if (!cancelled) {
                    const dtMs = (GLib.get_monotonic_time() - startUs) / 1000.0;
                    const dist = Math.hypot(x - startX, y - startY);
                    if (dtMs < 210 && dist < 9.0) {
                        if (dragLocked) {
                            dragLocked = false;
                            dragLockBtn.toggleClassName('yb-key-latched', false);
                            ipc.send('BTN 272 0');
                        } else {
                            ipc.send('CLICK 272');
                        }
                    }
                }
            };

            self.on('touch-event', (_w, ev) => {
                const t = ev.get_event_type();
                const [ok, x, y] = ev.get_coords();
                if (!ok) return true;
                if (t === Gdk.EventType.TOUCH_BEGIN) beginAt(x, y);
                else if (t === Gdk.EventType.TOUCH_UPDATE) moveAt(x, y);
                else if (t === Gdk.EventType.TOUCH_END) endAt(x, y, false);
                else if (t === Gdk.EventType.TOUCH_CANCEL) endAt(x, y, true);
                return true;
            });

            self.on('button-press-event', (_w, ev) => {
                if (ev.get_button()[1] === 1) {
                    const [ok, x, y] = ev.get_coords();
                    if (ok) beginAt(x, y);
                    return true;
                }
                return false;
            });
            self.on('motion-notify-event', (_w, ev) => {
                if (active) {
                    const [ok, x, y] = ev.get_coords();
                    if (ok) moveAt(x, y);
                }
                return true;
            });
            self.on('button-release-event', (_w, ev) => {
                if (ev.get_button()[1] === 1) {
                    const [ok, x, y] = ev.get_coords();
                    endAt(ok ? x : lastX, ok ? y : lastY, false);
                    return true;
                }
                return false;
            });
        },
    });

    const scrollStrip = Widget.EventBox({
        aboveChild: true,
        visibleWindow: true,
        vexpand: true,
        className: 'yb-scroll-strip',
        child: Widget.Box({
            vertical: true,
            hpack: 'center',
            vpack: 'center',
            children: [
                Widget.Label({ className: 'yb-scroll-label', label: '▲' }),
                Widget.Label({ className: 'yb-scroll-label', label: '↕' }),
                Widget.Label({ className: 'yb-scroll-label', label: '▼' }),
            ],
        }),
        setup: (self) => {
            let scrolling = false;
            let lastY = 0;
            self.add_events(
                Gdk.EventMask.TOUCH_MASK |
                Gdk.EventMask.BUTTON_PRESS_MASK |
                Gdk.EventMask.BUTTON_RELEASE_MASK |
                Gdk.EventMask.POINTER_MOTION_MASK
            );
            self.on('touch-event', (_w, ev) => {
                const t = ev.get_event_type();
                const [ok, , y] = ev.get_coords();
                if (!ok) return true;
                if (t === Gdk.EventType.TOUCH_BEGIN) { scrolling = true; lastY = y; }
                else if (t === Gdk.EventType.TOUCH_UPDATE && scrolling) {
                    const dy = y - lastY;
                    lastY = y;
                    if (Math.abs(dy) > 0.3) ipc.send(`SCROLL 0 ${(dy * 0.65).toFixed(2)}`);
                } else if (t === Gdk.EventType.TOUCH_END || t === Gdk.EventType.TOUCH_CANCEL) {
                    scrolling = false;
                }
                return true;
            });
            self.on('button-press-event', (_w, ev) => {
                if (ev.get_button()[1] === 1) {
                    scrolling = true;
                    lastY = ev.get_coords()[2];
                    return true;
                }
                return false;
            });
            self.on('motion-notify-event', (_w, ev) => {
                if (scrolling) {
                    const dy = ev.get_coords()[2] - lastY;
                    lastY = ev.get_coords()[2];
                    if (Math.abs(dy) > 0.3) ipc.send(`SCROLL 0 ${(dy * 0.65).toFixed(2)}`);
                }
                return true;
            });
            self.on('button-release-event', () => { scrolling = false; return true; });
        },
    });

    const trackpadModule = Widget.Box({
        vertical: true,
        hexpand: true,
        vexpand: true,
        className: 'yb-trackpad-module spacing-v-5',
        children: [
            Widget.Box({
                hexpand: true,
                vexpand: true,
                className: 'spacing-h-5',
                children: [trackpadSurface, scrollStrip],
            }),
            Widget.Box({
                hexpand: true,
                className: 'spacing-h-5 yb-pad-buttons',
                children: [
                    makePadClickBtn('Clic Izq', 272),
                    dragLockBtn,
                    makePadClickBtn('Clic Der', 273),
                ],
            }),
        ],
    });

    const makeShortcutChip = (label, comboChar) => Widget.Button({
        className: 'yb-chip-btn',
        canFocus: false,
        label,
        onClicked: () => {
            focusUpperMonitorIfNeeded();
            ipc.send(`TEXT ctrl ${comboChar}`);
        },
    });

    const layoutToggleBtn = Widget.Button({
        className: 'yb-chip-btn',
        canFocus: false,
        label: 'Trackpad: Abajo',
        onClicked: () => {
            sideBySideLayout = !sideBySideLayout;
            layoutToggleBtn.label = sideBySideLayout ? 'Trackpad: Lado' : 'Trackpad: Abajo';
            applyDeckLayout();
        },
    });

    const exitDeckBtn = Widget.Button({
        className: 'yb-chip-btn yb-exit-btn',
        canFocus: false,
        label: 'Pantalla 2 ↗',
        onClicked: () => {
            const targetWs = (lastNormalWs && lastNormalWs !== KEYBOARD_WORKSPACE_ID) ? lastNormalWs : 11;
            const monObj = (Hyprland.monitors || []).find(m => m.id === monitor);
            const monRef = monObj?.name ?? monitor;
            Hyprland.messageAsync(`dispatch focusmonitor ${monRef}`)
                .then(() => Hyprland.messageAsync(`dispatch workspace ${targetWs}`))
                .catch(() => {});
        },
    });

    const topToolbar = Widget.Box({
        hexpand: true,
        className: 'yb-toolbar spacing-h-6',
        children: [
            Widget.Box({
                className: 'yb-brand spacing-h-5',
                children: [
                    MaterialIcon('keyboard', 'norm', { className: 'icon-material txt-norm yb-brand-icon' }),
                    Widget.Label({ className: 'yb-brand-title', label: 'Yoga Book Deck · LATAM' }),
                ],
            }),
            makeShortcutChip('Copiar', 'c'),
            makeShortcutChip('Pegar', 'v'),
            makeShortcutChip('Cortar', 'x'),
            makeShortcutChip('Deshacer', 'z'),
            Widget.Box({ hexpand: true }),
            layoutToggleBtn,
            exitDeckBtn,
        ],
    });

    const deckBody = Widget.Box({
        vertical: true,
        hexpand: true,
        vexpand: true,
        className: 'yb-deck-split spacing-v-8',
        children: [mainRowsBox, trackpadModule],
    });

    const applyDeckLayout = () => {
        deckBody.vertical = !sideBySideLayout;
        deckBody.toggleClassName('spacing-v-8', !sideBySideLayout);
        deckBody.toggleClassName('spacing-h-8', sideBySideLayout);
        deckBody.toggleClassName('yb-side-by-side', sideBySideLayout);
        trackpadModule.hexpand = true;
        trackpadModule.vexpand = true;
    };

    const rootContainer = Widget.Box({
        vertical: true,
        hexpand: true,
        vexpand: true,
        className: 'yb-deck-root spacing-v-6',
        children: [topToolbar, deckBody],
    });

    const win = Widget.Window({
        name: 'yogabookdeck',
        monitor,
        anchor: ['top', 'bottom', 'left', 'right'],
        layer: 'top',
        exclusivity: 'normal',
        keymode: 'none',
        visible: false,
        className: 'yb-deck-window',
        child: rootContainer,
    });

    const syncVisibilityWithWorkspace = () => {
        const monitors = Hyprland.monitors || [];
        const monObj = monitors.find(m => m.id === monitor) || monitors[monitor];
        const wsId = monObj?.activeWorkspace?.id || 11;

        if (wsId === KEYBOARD_WORKSPACE_ID) {
            if (!win.visible) {
                ipc.ensureDaemon();
                win.visible = true;
                // Return focus to upper monitor once when entering workspace 20 so keystrokes go directly there
                const upper = monitors.find(m => m.id !== monitor);
                if (monObj?.focused && upper?.name) {
                    Hyprland.messageAsync(`dispatch focusmonitor ${upper.name}`).catch(() => {});
                }
            }
        } else {
            lastNormalWs = wsId;
            if (win.visible) {
                if (dragLocked) {
                    dragLocked = false;
                    dragLockBtn.toggleClassName('yb-key-latched', false);
                    ipc.send('BTN 272 0');
                }
                win.visible = false;
            }
        }
    };

    win.hook(Hyprland, syncVisibilityWithWorkspace, 'notify::monitors');
    win.hook(Hyprland.active.workspace, syncVisibilityWithWorkspace);
    Utils.timeout(150, syncVisibilityWithWorkspace);

    globalThis.toggleYogaBookDeck = () => {
        const monitors = Hyprland.monitors || [];
        const monObj = monitors.find(m => m.id === monitor) || monitors[monitor];
        const monRef = monObj?.name ?? monitor;
        const curWs = monObj?.activeWorkspace?.id || 11;

        if (curWs === KEYBOARD_WORKSPACE_ID) {
            const backWs = (lastNormalWs && lastNormalWs !== KEYBOARD_WORKSPACE_ID) ? lastNormalWs : 11;
            Hyprland.messageAsync(`dispatch focusmonitor ${monRef}`)
                .then(() => Hyprland.messageAsync(`dispatch workspace ${backWs}`))
                .catch(() => {});
        } else {
            lastNormalWs = curWs;
            Hyprland.messageAsync(`dispatch focusmonitor ${monRef}`)
                .then(() => Hyprland.messageAsync(`dispatch workspace ${KEYBOARD_WORKSPACE_ID}`))
                .catch(() => {});
        }
    };

    return win;
};
