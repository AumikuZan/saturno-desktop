const { GLib, Gtk, Gdk, Gio } = imports.gi;
import Widget from 'resource:///com/github/Aylur/ags/widget.js';
import Hyprland from 'resource:///com/github/Aylur/ags/service/hyprland.js';
import { editMode } from '../../variables.js';
import { BarOrientation } from './orientation.js';
import { isClientStashed } from './windowutils.js';
import { computeDockSizing } from './dock/dockapps.js';
import {
    carrierItems,
    ingestCarrierPayload,
} from '../../services/carrier.js';

const _getWidgetLocalRect = (widget) => {
    try {
        if (!widget || typeof widget.get_toplevel !== 'function' ||
            typeof widget.translate_coordinates !== 'function' ||
            typeof widget.get_allocation !== 'function') {
            return null;
        }
        const toplevel = widget.get_toplevel();
        if (!toplevel) return null;
        const alloc = widget.get_allocation();
        if (!alloc || alloc.width <= 0 || alloc.height <= 0) return null;
        const res = widget.translate_coordinates(toplevel, 0, 0);
        if (!Array.isArray(res) || !res[0]) return null;
        return {
            x: Math.round(res[1]),
            y: Math.round(res[2]),
            w: Math.round(alloc.width),
            h: Math.round(alloc.height),
        };
    } catch (_) {
        return null;
    }
};

/**
 * CarrierWidget (módulo independiente)
 * Botón dedicado del Carrier: acepta fotos/archivos/texto arrastrados (con animación de apertura y absorción),
 * recibe ventanas arrastradas vía hypr-dockfx, y reporta su propia geometría `dockfx stash`
 * para que las animaciones de guardado/restaurado entren y salgan exactamente desde él.
 */
export class CarrierWidget {
    constructor({ monitor = 0, stateVar = null, panelId = 'bar', orientation = null } = {}) {
        this.monitor = monitor;
        this.state = stateVar;
        this.panelId = panelId || 'bar';
        this.orientation = orientation instanceof BarOrientation ? orientation : new BarOrientation(stateVar);
        this._stashedCount = 0;
        this._syncTimer = 0;
        this._lastDockFxSig = null;
        this._lastSizing = computeDockSizing(this.state?.value?.thickness || 44);
        this._lastSizingKey = null;

        this._buildUI();
        this._bindSignals();
        this._applySizing(this._lastSizing);
        this._updateStashedCount();
    }

    _buildUI() {
        this.iconWidget = Widget.Icon({
            className: 'app-dock-stash-icon',
            icon: 'folder-download-symbolic',
            size: this._lastSizing.stashIconSize,
            hpack: 'center',
            vpack: 'center',
        });

        this.iconBox = Widget.Box({
            className: 'app-dock-icon-box',
            hpack: 'center',
            vpack: 'center',
            child: this.iconWidget,
        });

        this.badgeLabel = Widget.Label({
            className: 'app-dock-stash-badge txt-smaller txt-bold',
            label: '',
            visible: false,
            setup: (self) => {
                if (typeof self.set_no_show_all === 'function') self.set_no_show_all(true);
            },
        });

        const badgeOverlay = Widget.Box({
            hpack: 'end',
            vpack: 'start',
            children: [this.badgeLabel],
        });

        const overlay = Widget.Overlay({
            hexpand: true,
            vexpand: true,
            child: this.iconBox,
            overlays: [badgeOverlay],
        });

        this.btn = Widget.Button({
            className: 'app-dock-btn app-dock-stash-btn',
            hpack: 'center',
            vpack: 'center',
            tooltipText: 'Carrier — Arrastra fotos, archivos o ventanas',
            child: overlay,
            onClicked: () => {
                if (editMode.value) return;
                if (typeof globalThis.toggleCarrierMenu === 'function') {
                    globalThis.toggleCarrierMenu(this.panelId);
                }
            },
        });
        this.btn._isStash = true;
        this.btn._carrierInstance = this;

        this._setupDropHandlers();
    }

    _setupDropHandlers() {
        const btn = this.btn;
        const iconWidget = this.iconWidget;
        try {
            btn.drag_dest_set(0, [], Gdk.DragAction.COPY | Gdk.DragAction.MOVE);
            let dragOpen = false;
            let animTimer = 0;
            let pendingTargets = [];
            let activeTargetName = '';

            const atomName = (a) => {
                if (!a) return '';
                if (typeof a === 'string') return a;
                if (typeof a.name === 'function') return a.name();
                try { return String(a); } catch (_) { return ''; }
            };

            const animateIcon = (toScale, durMs = 130, onDone = null) => {
                if (animTimer) {
                    try { GLib.source_remove(animTimer); } catch (_) {}
                    animTimer = 0;
                }
                const base = this._lastSizing?.stashIconSize || 24;
                const startPx = iconWidget.size || base;
                const targetPx = Math.max(12, Math.round(base * toScale));
                const startUs = GLib.get_monotonic_time();
                animTimer = GLib.timeout_add(GLib.PRIORITY_DEFAULT, 16, () => {
                    const raw = Math.min(1, (GLib.get_monotonic_time() - startUs) / 1000 / durMs);
                    const t = 1 - Math.pow(1 - raw, 3);
                    iconWidget.size = Math.round(startPx + (targetPx - startPx) * t);
                    if (raw >= 1) {
                        animTimer = 0;
                        if (onDone) onDone();
                        return GLib.SOURCE_REMOVE;
                    }
                    return GLib.SOURCE_CONTINUE;
                });
            };

            const finishAbsorb = () => {
                iconWidget.icon = 'folder-download-symbolic';
                btn.toggleClassName('is-absorbed', true);
                animateIcon(0.76, 110, () => {
                    animateIcon(1.0, 160, () => {
                        btn.toggleClassName('is-absorbed', false);
                    });
                });
            };

            // Exponer control de animación para cuando hypr-dockfx detecta una ventana arrastrada encima
            this._setExternalHover = (stateCode) => {
                if (stateCode === '1') {
                    if (!dragOpen) {
                        dragOpen = true;
                        btn.toggleClassName('is-drag-target', true);
                        iconWidget.icon = 'folder-open-symbolic';
                        animateIcon(1.32, 130);
                    }
                } else if (stateCode === '2') {
                    dragOpen = false;
                    btn.toggleClassName('is-drag-target', false);
                    finishAbsorb();
                } else if (dragOpen) {
                    dragOpen = false;
                    btn.toggleClassName('is-drag-target', false);
                    iconWidget.icon = 'folder-download-symbolic';
                    animateIcon(1.0, 140);
                }
            };

            const decodeRawBytes = (raw) => {
                if (!raw || raw.length === 0) return '';
                try {
                    if (raw.length >= 2 && raw[0] === 0xff && raw[1] === 0xfe) {
                        return new TextDecoder('utf-16le').decode(raw.slice(2));
                    }
                    if (raw.length >= 2 && raw[0] === 0xfe && raw[1] === 0xff) {
                        return new TextDecoder('utf-16be').decode(raw.slice(2));
                    }
                    let zeros = 0;
                    const sample = Math.min(raw.length, 40);
                    for (let i = 1; i < sample; i += 2) if (raw[i] === 0) zeros++;
                    if (sample >= 8 && zeros >= sample / 4) {
                        return new TextDecoder('utf-16le').decode(raw);
                    }
                    return new TextDecoder('utf-8').decode(raw);
                } catch (_) {
                    return '';
                }
            };

            btn.connect('drag-motion', (_w, context, _x, _y, time) => {
                if (!dragOpen) {
                    dragOpen = true;
                    btn.toggleClassName('is-drag-target', true);
                    iconWidget.icon = 'folder-open-symbolic';
                    animateIcon(1.32, 130);
                }
                Gdk.drag_status(context, Gdk.DragAction.COPY, time);
                return true;
            });

            btn.connect('drag-leave', () => {
                if (dragOpen) {
                    dragOpen = false;
                    btn.toggleClassName('is-drag-target', false);
                    iconWidget.icon = 'folder-download-symbolic';
                    animateIcon(1.0, 140);
                }
            });

            let collected = null;

            btn.connect('drag-drop', (w, context, _x, _y, time) => {
                const offered = (context.list_targets?.() || []).map(atomName).filter(Boolean);
                const imgTarget = offered.find(t => /^image\/(png|jpeg|jpg|webp|gif|bmp)$/i.test(t));
                const hasHtml = offered.includes('text/html');
                const hasUri = offered.includes('text/uri-list');
                const hasMozUrl = offered.includes('text/x-moz-url');
                const textTarget = offered.find(t => t === 'UTF8_STRING' || t === 'text/plain;charset=utf-8' || t === 'text/plain');

                const order = [];
                if (imgTarget) order.push(imgTarget);
                if (hasHtml) order.push('text/html');
                if (hasUri) order.push('text/uri-list');
                if (!hasUri && hasMozUrl) order.push('text/x-moz-url');
                if (!hasUri && textTarget) order.push(textTarget);
                if (order.length === 0 && textTarget) order.push(textTarget);

                if (order.length === 0) {
                    Gtk.drag_finish(context, false, false, time);
                    return false;
                }
                collected = { imageBytes: null, imageMime: '', pixbuf: null, html: '', uris: [], text: '' };
                pendingTargets = order.slice(1);
                activeTargetName = order[0];
                w.drag_get_data(context, Gdk.Atom.intern(order[0], false), time);
                return true;
            });

            btn.connect('drag-data-received', (w, context, _x, _y, data, _info, time) => {
                dragOpen = false;
                btn.toggleClassName('is-drag-target', false);
                if (!collected) {
                    collected = { imageBytes: null, imageMime: '', pixbuf: null, html: '', uris: [], text: '' };
                }
                try {
                    const mime = atomName(data?.get_data_type?.()) || atomName(data?.get_target?.()) || activeTargetName || '';
                    const rawBytes = typeof data?.get_data === 'function' ? data.get_data() : null;

                    if (/^image\//i.test(mime)) {
                        if (rawBytes && rawBytes.length > 32) {
                            collected.imageBytes = rawBytes;
                            collected.imageMime = mime;
                            // Ya tenemos los bytes exactos de la imagen: no hace falta pedir más targets
                            pendingTargets = [];
                        } else if (typeof data?.get_pixbuf === 'function') {
                            const pb = data.get_pixbuf();
                            if (pb) {
                                collected.pixbuf = pb;
                                pendingTargets = [];
                            }
                        }
                    } else if (mime === 'text/html') {
                        collected.html = decodeRawBytes(rawBytes) || (typeof data?.get_text === 'function' ? data.get_text() : '') || '';
                    } else if (mime === 'text/uri-list') {
                        const uris = typeof data?.get_uris === 'function' ? data.get_uris() : null;
                        if (Array.isArray(uris) && uris.length > 0) collected.uris.push(...uris);
                    } else if (mime === 'text/x-moz-url') {
                        const firstUrl = decodeRawBytes(rawBytes).split(/\r?\n/)[0]?.trim();
                        if (firstUrl) collected.uris.push(firstUrl);
                    } else {
                        const txt = (typeof data?.get_text === 'function' ? data.get_text() : '') || decodeRawBytes(rawBytes);
                        if (txt) collected.text = String(txt);
                    }
                } catch (e) {
                    print(`[carrier_widget] Drop error: ${e}`);
                }

                if (pendingTargets.length > 0) {
                    const nextTarget = pendingTargets.shift();
                    activeTargetName = nextTarget;
                    w.drag_get_data(context, Gdk.Atom.intern(nextTarget, false), time);
                    return;
                }

                const ok = ingestCarrierPayload(collected);
                collected = null;
                pendingTargets = [];
                activeTargetName = '';
                finishAbsorb();
                Gtk.drag_finish(context, ok, false, time);
            });
        } catch (e) {
            print(`[carrier_widget] Error drop setup: ${e}`);
        }
    }

    _applySizing(sizing) {
        if (!sizing || !this.btn) return;
        const pos = this.state?.value?.pos || 'bottom';
        const isVertical = pos === 'left' || pos === 'right';
        const longSide = Math.round(sizing.btnSize * 1.55);
        const btnW = isVertical ? sizing.btnSize : longSide;
        const btnH = isVertical ? longSide : sizing.btnSize;
        const iconPx = Math.min(sizing.btnSize - 6, Math.round(sizing.stashIconSize * 1.12));

        this._lastSizing = { ...sizing, stashIconSize: iconPx };
        const key = `${btnW}|${btnH}|${iconPx}|${sizing.radius}`;
        if (this._lastSizingKey === key) return;
        this._lastSizingKey = key;
        if (typeof this.btn.set_size_request === 'function') {
            this.btn.set_size_request(btnW, btnH);
        }
        if (this.iconBox && typeof this.iconBox.set_size_request === 'function') {
            this.iconBox.set_size_request(iconPx, iconPx);
        }
        if (typeof this.btn.setCss === 'function') {
            this.btn.setCss(
                `min-width: ${btnW}px; min-height: ${btnH}px; ` +
                `padding: 0px; border-radius: 99px;`
            );
        }
        this.iconWidget.size = iconPx;
    }

    _refreshBadge() {
        const winCount = Number(this._stashedCount) || 0;
        const clipCount = Array.isArray(carrierItems.value) ? carrierItems.value.length : 0;
        const total = winCount + clipCount;
        if (total > 0) {
            this.badgeLabel.label = `${total}`;
            this.badgeLabel.visible = true;
            this.btn.toggleClassName('has-items', true);
            this.btn.tooltipText = `Carrier (${winCount} apps · ${clipCount} portapapeles)`;
        } else {
            this.badgeLabel.visible = false;
            this.btn.toggleClassName('has-items', false);
            this.btn.tooltipText = 'Carrier — Arrastra fotos, archivos o ventanas';
        }
    }

    _updateStashedCount() {
        const allClients = (Hyprland.clients || []).filter(c => c && c.pid !== -1 && c.class);
        this._stashedCount = allClients.filter(c => isClientStashed(c)).length;
        this._refreshBadge();
    }

    _bindSignals() {
        const onClients = () => this._updateStashedCount();
        this.btn.hook(Hyprland, onClients, 'notify::clients');
        this.btn.hook(Hyprland, onClients, 'client-added');
        this.btn.hook(Hyprland, onClients, 'client-removed');
        this.btn.hook(Hyprland, onClients, 'notify::workspaces');
        this.btn.hook(carrierItems, () => this._refreshBadge());

        if (this.state) {
            this.btn.hook(this.state, () => {
                const thick = this.state?.value?.thickness || 44;
                this._applySizing(computeDockSizing(thick));
                this.scheduleDockFxStashSync();
            });
        }
        this.btn.connect('size-allocate', () => this.scheduleDockFxStashSync());

        // Monitorear señal ligera de hypr-dockfx cuando se arrastra una ventana sobre el botón del Carrier
        try {
            const hoverPath = `${GLib.get_user_runtime_dir()}/carrier-drag-hover`;
            const gfile = Gio.File.new_for_path(hoverPath);
            this._hoverMonitor = gfile.monitor_file(Gio.FileMonitorFlags.NONE, null);
            this._hoverMonitor.connect('changed', () => {
                try {
                    const [ok, bytes] = GLib.file_get_contents(hoverPath);
                    if (ok && bytes) {
                        const code = new TextDecoder('utf-8').decode(bytes).trim();
                        this._setExternalHover?.(code);
                    }
                } catch (_) {}
            });
        } catch (_) {}

        this.btn.connect('destroy', () => {
            if (this._hoverMonitor) {
                try { this._hoverMonitor.cancel(); } catch (_) {}
                this._hoverMonitor = null;
            }
            if (this._syncTimer) {
                try { GLib.source_remove(this._syncTimer); } catch (_) {}
                this._syncTimer = 0;
            }
        });
    }

    scheduleDockFxStashSync(force = false) {
        if (force) {
            if (this._syncTimer) {
                try { GLib.source_remove(this._syncTimer); } catch (_) {}
                this._syncTimer = 0;
            }
            this.syncDockFxStashGeometry(true);
            return;
        }
        if (this._syncTimer || typeof GLib?.timeout_add !== 'function') return;
        this._syncTimer = GLib.timeout_add(GLib.PRIORITY_DEFAULT_IDLE, 80, () => {
            this._syncTimer = 0;
            this.syncDockFxStashGeometry(false);
            return GLib.SOURCE_REMOVE;
        });
    }

    syncDockFxStashGeometry(force = false) {
        if (typeof Hyprland?.messageAsync !== 'function') return;
        const rect = _getWidgetLocalRect(this.btn);
        if (!rect) return;
        const pos = this.state?.value?.pos || 'bottom';
        const hostNs = this.btn?.get_toplevel?.()?.name || `${this.panelId}${this.monitor}`;
        const payload = `${this.monitor} ${pos} ${hostNs} ${rect.x} ${rect.y} ${rect.w} ${rect.h}`;
        if (!force && payload === this._lastDockFxSig) return;
        this._lastDockFxSig = payload;
        Hyprland.messageAsync(`dockfx stash ${payload}`).catch(() => {});
    }

    getWidget() {
        return this.btn;
    }
}

export const CarrierModule = ({ bar, monitor, orientation }) => {
    const instance = new CarrierWidget({
        monitor,
        stateVar: bar?.state,
        panelId: bar?.id || 'bar',
        orientation,
    });
    const w = instance.getWidget();
    w._carrierInstance = instance;
    return w;
};
