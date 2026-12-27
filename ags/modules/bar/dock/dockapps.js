const { GLib, Gtk, Gdk, GdkPixbuf } = imports.gi;
import Widget from 'resource:///com/github/Aylur/ags/widget.js';
import * as Utils from 'resource:///com/github/Aylur/ags/utils.js';
import Applications from 'resource:///com/github/Aylur/ags/service/applications.js';
import Hyprland from 'resource:///com/github/Aylur/ags/service/hyprland.js';
import { editMode } from '../../../variables.js';
import { savePositions } from '../positions.js';
import { BarOrientation } from '../orientation.js';
import { barAnimationsEnabled } from '../bar_animations.js';
import {
    updateClientOrigins,
    isClientMinimized,
    isClientStashed,
    getClientWorkspaceId,
    restoreClient,
    toggleClient,
    getClientIcon,
} from '../windowutils.js';

export const PINNED_APPS = [
    { id: 'firefox', name: 'Firefox', fallback: 'firefox', match: ['firefox'] },
    { id: 'code', name: 'Visual Studio Code', fallback: 'visual-studio-code', match: ['code', 'vscode', 'com.microsoft.vscode'] },
    { id: 'kitty', name: 'Kitty', fallback: 'utilities-terminal', match: ['kitty'] },
    { id: 'dolphin', name: 'Dolphin', fallback: 'system-file-manager', match: ['dolphin', 'org.kde.dolphin'] },
];

export const ICON_SIZE = 32;
const DOCK_SLOT_GAP = 4;
const DRAG_THRESHOLD_PX = 7;
const DRAG_HYSTERESIS = 0.56;
const DRAG_LIFT_SCALE = 1.12;
const DROP_ANIM_MS = 145;
const LONG_PRESS_MS = 450;

export const computeDockSizing = (thickness = 44) => {
    const t = Math.max(24, Math.min(120, Math.round(Number(thickness) || 44)));
    // Aire constante dentro del grosor de la barra para evitar recortes de bordes
    const btnSize = Math.max(20, t - 10);
    const pad = 0;
    const gap = DOCK_SLOT_GAP;
    const step = btnSize + gap;
    const iconSize = Math.max(14, Math.min(48, Math.round(btnSize * 0.64)));
    const radius = Math.max(6, Math.round(btnSize * 0.25));
    const stashIconSize = iconSize;
    return { t, btnSize, pad, gap, step, iconSize, radius, stashIconSize };
};

// Cache HiDPI de pixbufs escalados exactamente a <= size*scale x size*scale.
// Garantiza que ningún icono PNG/SVG grande o no-cuadrado altere jamás la geometría de la celda.
const _pixbufCache = new Map();

const _loadScaledIconPixbuf = (iconName, logicalSize, scaleFactor = 1) => {
    const scale = Math.max(1, Math.round(Number(scaleFactor) || 1));
    const px = Math.max(12, Math.round((Number(logicalSize) || 28) * scale));
    const name = String(iconName || 'application-x-executable');
    const key = `${name}@${px}`;
    if (_pixbufCache.has(key)) return _pixbufCache.get(key);

    let pb = null;
    try {
        if (name.startsWith('/') && GLib.file_test(name, GLib.FileTest.EXISTS)) {
            pb = GdkPixbuf.Pixbuf.new_from_file_at_scale(name, px, px, true);
        }
    } catch (_) {
        pb = null;
    }

    if (!pb) {
        try {
            const theme = Gtk.IconTheme.get_default();
            if (theme) {
                const candidates = [name, 'application-x-executable'];
                for (const candidate of candidates) {
                    try {
                        let loaded = null;
                        if (typeof theme.load_icon_for_scale === 'function') {
                            loaded = theme.load_icon_for_scale(
                                candidate,
                                Math.max(12, Math.round(Number(logicalSize) || 28)),
                                scale,
                                Gtk.IconLookupFlags.FORCE_SIZE
                            );
                        } else {
                            loaded = theme.load_icon(candidate, px, Gtk.IconLookupFlags.FORCE_SIZE);
                        }
                        if (loaded) {
                            pb = loaded;
                            break;
                        }
                    } catch (_) {}
                }
            }
        } catch (_) {
            pb = null;
        }
    }

    if (pb) {
        try {
            const w = pb.get_width();
            const h = pb.get_height();
            if (w > px || h > px) {
                const ratio = Math.min(px / w, px / h);
                const nw = Math.max(1, Math.round(w * ratio));
                const nh = Math.max(1, Math.round(h * ratio));
                pb = pb.scale_simple(nw, nh, GdkPixbuf.InterpType.BILINEAR) || pb;
            }
        } catch (_) {}
    }

    if (_pixbufCache.size > 256) _pixbufCache.clear();
    _pixbufCache.set(key, pb);
    return pb;
};

const _applyIconToImage = (imageWidget, iconName, logicalSize) => {
    if (!imageWidget) return null;
    const size = Math.max(12, Math.round(Number(logicalSize) || 28));
    const scale = typeof imageWidget.get_scale_factor === 'function'
        ? Math.max(1, imageWidget.get_scale_factor() || 1)
        : 1;
    const pb = _loadScaledIconPixbuf(iconName, size, scale);
    if (pb && typeof Gdk.cairo_surface_create_from_pixbuf === 'function' && typeof imageWidget.set_from_surface === 'function') {
        try {
            const surface = Gdk.cairo_surface_create_from_pixbuf(pb, scale, null);
            imageWidget.set_from_surface(surface);
            return pb;
        } catch (_) {}
    }
    if (pb && typeof imageWidget.set_from_pixbuf === 'function') {
        try {
            imageWidget.set_from_pixbuf(pb);
            return pb;
        } catch (_) {}
    }
    const safeName = iconName && Utils.lookUpIcon(iconName) ? iconName : 'application-x-executable';
    if (typeof imageWidget.set_from_icon_name === 'function') {
        imageWidget.set_from_icon_name(safeName, Gtk.IconSize.BUTTON);
        imageWidget.set_pixel_size(size);
    } else {
        imageWidget.icon = safeName;
        imageWidget.size = size;
    }
    return pb;
};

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

const _sanitizeDockKey = (raw) => String(raw || '').toLowerCase().replace(/[=,;\s]+/g, '').trim();

const _drawRoundedRect = (cr, x, y, w, h, r) => {
    const rad = Math.max(0, Math.min(r, w / 2, h / 2));
    cr.newSubPath();
    cr.arc(x + w - rad, y + rad, rad, -Math.PI / 2, 0);
    cr.arc(x + w - rad, y + h - rad, rad, 0, Math.PI / 2);
    cr.arc(x + rad, y + h - rad, rad, Math.PI / 2, Math.PI);
    cr.arc(x + rad, y + rad, rad, Math.PI, (3 * Math.PI) / 2);
    cr.closePath();
};

export const resolvePinnedApp = (item) => {
    if (typeof item === 'object' && item !== null) return item;
    const id = String(item).toLowerCase();
    const app = Applications.query(id)?.[0];
    return {
        id,
        name: app?.name || id,
        fallback: app?.icon_name || id,
        match: [id],
    };
};

export const matchesPinned = (client, pinned) => {
    const cls = (client.class || '').toLowerCase();
    const initCls = (client.initialClass || '').toLowerCase();
    return pinned.match.some(m => cls.includes(m.toLowerCase()) || initCls.includes(m.toLowerCase()));
};

const SEG_CLASSES = ['seg-active', 'seg-running', 'seg-other-ws', 'seg-minimized'];
const IND_COUNT_CLASSES = ['indicator-empty', 'indicator-seg-1', 'indicator-seg-2', 'indicator-seg-3'];

/**
 * DockAppItem
 * Celda individual de app con geometría estrictamente fija, indicadores pre-asignados
 * (cero creación/destrucción de widgets en cambios de foco) y eventos de arrastre
 * referenciados al escenario estacionario (inmune al bug de get_root_coords en Wayland).
 */
export class DockAppItem {
    constructor({
        group,
        pos = 'bottom',
        panelId = 'dock',
        moduleId = 'dockapps',
        monitor = 0,
        popoverManager = null,
        dockStateVar = null,
        sizing = null,
        getPointerAxis = null,
        onDragStart = null,
        onDragMove = null,
        onDragEnd = null,
        onDragCancel = null,
    }) {
        this.group = group;
        this.pos = pos;
        this.panelId = panelId || 'dock';
        this.moduleId = moduleId || 'dockapps';
        this.monitor = monitor;
        this.popoverManager = popoverManager;
        this.dockStateVar = dockStateVar;
        this.sizing = sizing || computeDockSizing(44);
        this.getPointerAxis = getPointerAxis;
        this.onDragStart = onDragStart;
        this.onDragMove = onDragMove;
        this.onDragEnd = onDragEnd;
        this.onDragCancel = onDragCancel;

        this.pressTimer = null;
        this.isLongPress = false;
        this._justDragged = false;
        this._dragging = false;
        this._pressAxis = null;
        this._sizingKey = null;
        this._iconName = null;
        this._lastIconSig = null;
        this._lastSegSig = null;
        this._lastIndicatorPos = null;
        this._lastBadgeCount = -1;
        this._lastStateFlags = '';
        this._lastPlacedX = null;
        this._lastPlacedY = null;
        this._destroyed = false;

        this._buildUI();
        this._bindEvents();
        this.applySizing(this.sizing);
        this.update(group, pos);
    }

    _getIndicatorPack(pos) {
        if (pos === 'top') return { hpack: 'center', vpack: 'start', v: false };
        if (pos === 'left') return { hpack: 'start', vpack: 'center', v: true };
        if (pos === 'right') return { hpack: 'end', vpack: 'center', v: true };
        return { hpack: 'center', vpack: 'end', v: false };
    }

    _buildUI() {
        const pack = this._getIndicatorPack(this.pos);

        this.iconImage = new Gtk.Image({
            halign: Gtk.Align.CENTER,
            valign: Gtk.Align.CENTER,
        });
        this.iconImage.get_style_context().add_class('app-dock-icon');
        this.iconWidget = this.iconImage;

        this.iconBox = Widget.Box({
            className: 'app-dock-icon-box',
            hpack: 'center',
            vpack: 'center',
            child: this.iconImage,
        });

        // 3 segmentos pre-asignados: nunca se destruyen ni recrean al cambiar de foco
        this._segments = [0, 1, 2].map(() => {
            const seg = Widget.Box({
                className: 'app-dock-segment',
                visible: false,
            });
            if (typeof seg.set_no_show_all === 'function') seg.set_no_show_all(true);
            return seg;
        });

        this.indicatorBox = Widget.Box({
            className: 'app-dock-indicator indicator-empty',
            vertical: pack.v,
            hpack: pack.hpack,
            vpack: pack.vpack,
            children: this._segments,
        });

        this.indicatorHolder = Widget.Box({
            hpack: pack.hpack,
            vpack: pack.vpack,
            child: this.indicatorBox,
        });

        this.badgeLabel = Widget.Label({
            className: 'app-dock-badge txt-smaller txt-bold',
            label: '',
            visible: false,
            setup: (self) => {
                if (typeof self.set_no_show_all === 'function') self.set_no_show_all(true);
            },
        });

        this.badgeOverlay = Widget.Box({
            hpack: 'end',
            vpack: 'start',
            children: [this.badgeLabel],
        });

        this.overlay = Widget.Overlay({
            hexpand: true,
            vexpand: true,
            child: this.iconBox,
            overlays: [this.indicatorHolder, this.badgeOverlay],
        });

        if (typeof this.overlay.set_overlay_pass_through === 'function') {
            try {
                this.overlay.set_overlay_pass_through(this.indicatorHolder, true);
                this.overlay.set_overlay_pass_through(this.badgeOverlay, true);
            } catch (_) {}
        }

        this.widget = Widget.Button({
            className: 'app-dock-btn',
            hpack: 'center',
            vpack: 'center',
            child: this.overlay,
            onClicked: () => this.handlePrimaryClick(),
            onSecondaryClick: () => this.handleSecondaryClick(),
            onMiddleClick: () => this.handleMiddleClick(),
        });

        this.widget._dockAppItem = this;
        this.widget._iconWidget = this.iconWidget;
        this.widget._indicatorHolder = this.indicatorHolder;
        this.widget._badgeLabel = this.badgeLabel;
    }

    applySizing(sizing) {
        if (!sizing || this._destroyed || !this.widget || !this.iconImage) return;
        const key = `${sizing.btnSize}|${sizing.iconSize}|${sizing.radius}`;
        if (this._sizingKey === key) return;
        this._sizingKey = key;
        this.sizing = sizing;

        if (typeof this.widget.set_size_request === 'function') {
            this.widget.set_size_request(sizing.btnSize, sizing.btnSize);
        }
        if (this.iconBox && typeof this.iconBox.set_size_request === 'function') {
            this.iconBox.set_size_request(sizing.iconSize, sizing.iconSize);
        }
        if (typeof this.widget.setCss === 'function') {
            const inner = Math.max(16, sizing.btnSize - 2);
            this.widget.setCss(
                `min-width: ${inner}px; min-height: ${inner}px; ` +
                `padding: 0px; margin: 0px; border-radius: ${sizing.radius}px;`
            );
        }
        if (this._iconName) {
            _applyIconToImage(this.iconImage, this._iconName, sizing.iconSize);
            this._lastIconSig = `${this._iconName}@${sizing.iconSize}`;
        }
    }

    _readPointerAxis(event) {
        if (typeof this.getPointerAxis === 'function') {
            const val = this.getPointerAxis(event);
            if (typeof val === 'number' && Number.isFinite(val)) return val;
        }
        const v = this.pos === 'left' || this.pos === 'right';
        try {
            const [, rx, ry] = event.get_root_coords();
            return v ? ry : rx;
        } catch (_) {
            return 0;
        }
    }

    _clearPressTimer() {
        if (this.pressTimer) {
            try { GLib.source_remove(this.pressTimer); } catch (_) {}
            this.pressTimer = null;
        }
    }

    _finishDrag(cancelled = false) {
        if (!this._dragging) return;
        this._dragging = false;
        this._pressAxis = null;
        try {
            this.widget.unset_state_flags(
                Gtk.StateFlags.ACTIVE | Gtk.StateFlags.PRELIGHT | Gtk.StateFlags.FOCUSED
            );
        } catch (_) {}
        this._justDragged = true;
        GLib.timeout_add(GLib.PRIORITY_DEFAULT, 160, () => {
            this._justDragged = false;
            return GLib.SOURCE_REMOVE;
        });
        if (cancelled) {
            if (this.onDragCancel) this.onDragCancel(this);
        } else if (this.onDragEnd) {
            this.onDragEnd(this);
        }
    }

    _bindEvents() {
        this.widget.add_events(
            Gdk.EventMask.BUTTON1_MOTION_MASK |
            Gdk.EventMask.BUTTON_PRESS_MASK |
            Gdk.EventMask.BUTTON_RELEASE_MASK |
            Gdk.EventMask.KEY_PRESS_MASK
        );

        this.widget.connect('button-press-event', (_w, event) => {
            if (editMode.value) return true;
            let button = 1;
            if (event && typeof event.get_button === 'function') {
                const [, btn] = event.get_button();
                button = btn;
            }
            if (button === 1) {
                this.isLongPress = false;
                this._justDragged = false;
                this._pressAxis = this._readPointerAxis(event);
                this._dragging = false;
                this._clearPressTimer();
                this.pressTimer = GLib.timeout_add(GLib.PRIORITY_DEFAULT, LONG_PRESS_MS, () => {
                    this.pressTimer = null;
                    if (this._dragging || this._destroyed) return GLib.SOURCE_REMOVE;
                    this.isLongPress = true;
                    if (this.group?.clients?.length > 0 && this.popoverManager) {
                        this.popoverManager.setActiveState?.(this.dockStateVar);
                        const isVertical = this.pos === 'left' || this.pos === 'right';
                        this.popoverManager.openWindowPicker(this.group, isVertical);
                    }
                    return GLib.SOURCE_REMOVE;
                });
            }
            return false;
        });

        this.widget.connect('motion-notify-event', (_w, event) => {
            if (editMode.value || this._pressAxis === null) return false;
            const curAxis = this._readPointerAxis(event);
            const delta = curAxis - this._pressAxis;
            if (!this._dragging) {
                if (Math.abs(delta) < DRAG_THRESHOLD_PX) return false;
                this._dragging = true;
                this._clearPressTimer();
                if (this.onDragStart) this.onDragStart(this, this._pressAxis, curAxis);
            }
            if (this.onDragMove) this.onDragMove(this, delta, curAxis);
            return true;
        });

        this.widget.connect('key-press-event', (_w, event) => {
            if (!this._dragging) return false;
            try {
                const [, keyval] = event.get_keyval();
                if (keyval === Gdk.KEY_Escape) {
                    this._clearPressTimer();
                    this._finishDrag(true);
                    return true;
                }
            } catch (_) {}
            return false;
        });

        this.widget.connect('grab-broken-event', () => {
            this._clearPressTimer();
            this._pressAxis = null;
            if (this._dragging) this._finishDrag(true);
            return false;
        });

        this.widget.connect('button-release-event', () => {
            this._clearPressTimer();
            this._pressAxis = null;
            if (editMode.value) return true;
            if (this._dragging) {
                this._finishDrag(false);
                return true;
            }
            return false;
        });
    }

    handlePrimaryClick() {
        if (editMode.value) return;
        this._clearPressTimer();
        if (this.isLongPress || this._justDragged) {
            this.isLongPress = false;
            this._justDragged = false;
            return;
        }

        const clients = this.group?.clients || [];
        const activeAddress = Hyprland?.active?.client?.address;
        const monitors = Hyprland.monitors || [];
        const monObj = monitors.find(m => m.id === this.monitor) || monitors[this.monitor];
        const activeWs = monObj?.activeWorkspace?.id || Hyprland?.active?.workspace?.id || 1;

        if (!clients || clients.length === 0) {
            this.launchNew();
        } else if (clients.length === 1) {
            const client = clients[0];
            if (isClientMinimized(client)) restoreClient(client, Hyprland, activeWs);
            else if (activeAddress === client.address) this.launchNew();
            else Hyprland.messageAsync(`dispatch focuswindow address:${client.address}`).catch(print);
        } else {
            const wsClients = clients.filter(c => getClientWorkspaceId(c) === activeWs);
            const isOneActive = clients.some(c => activeAddress && activeAddress === c.address);

            if (isOneActive) {
                this.launchNew();
            } else if (wsClients.length > 0) {
                toggleClient(wsClients.find(c => !isClientMinimized(c)) || wsClients[0], Hyprland, activeWs);
            } else {
                const targetClient = clients.find(c => !isClientMinimized(c)) || clients[0];
                Hyprland.messageAsync(`dispatch focuswindow address:${targetClient.address}`).catch(print);
            }
        }
    }

    handleSecondaryClick() {
        if (editMode.value) return;
        if (this.group?.clients?.length > 0 && this.popoverManager) {
            this.popoverManager.setActiveState?.(this.dockStateVar);
            const isVertical = this.pos === 'left' || this.pos === 'right';
            this.popoverManager.openWindowPicker(this.group, isVertical);
        }
    }

    handleMiddleClick() {
        if (editMode.value) return;
        this.launchNew();
    }

    launchNew() {
        const id = (
            this.group?.pinned?.id ||
            (typeof this.group?.pinned === 'string' ? this.group.pinned : '') ||
            this.group?.clients?.[0]?.class ||
            ''
        ).toLowerCase();
        const rect = _getWidgetLocalRect(this.widget);
        if (rect && rect.w > 0 && rect.h > 0 && typeof Hyprland?.messageAsync === 'function') {
            const safeId = _sanitizeDockKey(id) || 'app';
            const hostNs = this.widget?.get_toplevel?.()?.name || `${this.panelId}${this.monitor}`;
            Hyprland.messageAsync(
                `dockfx launch ${this.monitor} ${this.pos || 'bottom'} ${safeId} ${rect.x} ${rect.y} ${rect.w} ${rect.h} ${hostNs}`
            ).catch(() => {});
        }
        const doLaunch = () => {
            if (id.includes('code')) {
                Utils.execAsync(['code', '--new-window']).catch(() => Applications.query('code')?.[0]?.launch());
            } else if (id.includes('firefox')) {
                Utils.execAsync(['firefox', '--new-window']).catch(() => Applications.query('firefox')?.[0]?.launch());
            } else {
                const app = id ? Applications.query(id)?.[0] : null;
                if (app) app.launch();
                else if (id) Utils.execAsync(['gtk-launch', id]).catch(print);
            }
        };

        const monitors = Hyprland.monitors || [];
        const monObj = monitors.find(m => m.id === this.monitor) || monitors[this.monitor];
        const monRef = monObj?.name ?? this.monitor;
        Hyprland.messageAsync(`dispatch focusmonitor ${monRef}`)
            .then(doLaunch)
            .catch(doLaunch);
    }

    _updateIndicatorInPlace(clients, activeWs, activeAddress, pos) {
        if (this._lastIndicatorPos !== pos) {
            this._lastIndicatorPos = pos;
            const pack = this._getIndicatorPack(pos);
            this.indicatorHolder.hpack = pack.hpack;
            this.indicatorHolder.vpack = pack.vpack;
            this.indicatorBox.vertical = pack.v;
            this.indicatorBox.hpack = pack.hpack;
            this.indicatorBox.vpack = pack.vpack;
        }

        const count = Math.min(clients.length, 3);
        const countClass = count === 0 ? 'indicator-empty' : `indicator-seg-${count}`;
        for (const cls of IND_COUNT_CLASSES) {
            this.indicatorBox.toggleClassName(cls, cls === countClass);
        }

        if (count === 0) {
            for (let i = 0; i < 3; i++) {
                this._segments[i].visible = false;
            }
            return;
        }

        const sorted = [...clients].sort((a, b) => {
            if (a.address === activeAddress) return -1;
            if (b.address === activeAddress) return 1;
            const aWs = getClientWorkspaceId(a) === activeWs ? 0 : 1;
            const bWs = getClientWorkspaceId(b) === activeWs ? 0 : 1;
            return aWs - bWs;
        });

        for (let i = 0; i < 3; i++) {
            const seg = this._segments[i];
            if (i < count) {
                const c = sorted[i];
                const isActive = activeAddress && c.address === activeAddress;
                const isMin = isClientMinimized(c);
                const isSameWs = getClientWorkspaceId(c) === activeWs;
                let segClass = 'seg-other-ws';
                if (isMin) segClass = 'seg-minimized';
                else if (isActive) segClass = 'seg-active';
                else if (isSameWs) segClass = 'seg-running';

                for (const cls of SEG_CLASSES) {
                    seg.toggleClassName(cls, cls === segClass);
                }
                seg.visible = true;
            } else {
                seg.visible = false;
            }
        }
    }

    update(group, pos = 'bottom', activeWs = null, activeAddress = null) {
        if (this._destroyed || !this.widget) return;
        this.group = group;
        this.pos = pos;
        this.widget._group = group;

        const { clients = [], appName = '', iconName = '' } = group || {};
        this._iconName = iconName || 'application-x-executable';
        const iconPx = this.sizing?.iconSize || ICON_SIZE;
        const iconSig = `${this._iconName}@${iconPx}`;
        if (this._lastIconSig !== iconSig) {
            this._lastIconSig = iconSig;
            _applyIconToImage(this.iconImage, this._iconName, iconPx);
        }

        if (activeWs === null) {
            const monitors = Hyprland.monitors || [];
            const monObj = monitors.find(m => m.id === this.monitor) || monitors[this.monitor];
            activeWs = monObj?.activeWorkspace?.id || Hyprland?.active?.workspace?.id || 1;
        }
        if (activeAddress === null) {
            activeAddress = Hyprland?.active?.client?.address;
        }

        const isActive = clients.some(c => activeAddress && c.address === activeAddress);
        const allMin = clients.length > 0 && clients.every(c => isClientMinimized(c));
        const running = clients.length > 0;
        const stateFlags = `${isActive ? 1 : 0}${allMin ? 1 : 0}${running ? 1 : 0}`;
        if (this._lastStateFlags !== stateFlags) {
            this._lastStateFlags = stateFlags;
            this.widget.toggleClassName('is-active', isActive);
            this.widget.toggleClassName('is-minimized', allMin);
            this.widget.toggleClassName('is-running', running);
        }

        if (clients.length > 1) {
            if (this._lastBadgeCount !== clients.length) {
                this._lastBadgeCount = clients.length;
                this.badgeLabel.label = `${clients.length}`;
                this.badgeLabel.visible = true;
            }
        } else if (this._lastBadgeCount !== 0) {
            this._lastBadgeCount = 0;
            this.badgeLabel.visible = false;
        }

        const segSig = `${pos}|` + clients.slice(0, 3).map(c => {
            const a = activeAddress && c.address === activeAddress ? '1' : '0';
            const m = isClientMinimized(c) ? '1' : '0';
            const w = getClientWorkspaceId(c) === activeWs ? '1' : '0';
            return `${a}${m}${w}`;
        }).join(',');

        if (this._lastSegSig !== segSig) {
            this._lastSegSig = segSig;
            this._updateIndicatorInPlace(clients, activeWs, activeAddress, pos);
        }

        const wsSet = new Set(clients.map(c => getClientWorkspaceId(c)).filter(w => w !== null));
        const wsStr = wsSet.size > 0 ? ` [WS ${Array.from(wsSet).join(',')}]` : '';
        const nextTip = clients.length > 0 ? `${appName} (${clients.length})${wsStr}` : appName;
        if (this.widget.tooltipText !== nextTip) {
            this.widget.tooltipText = nextTip;
        }
    }

    getWidget() {
        return this.widget;
    }

    destroy() {
        this._destroyed = true;
        this._clearPressTimer();
        if (this.widget) {
            try { this.widget.destroy(); } catch (_) {}
        }
    }
}

export const AppItemWidget = DockAppItem;

/**
 * DockApps
 * Escenario determinista basado en Gtk.Fixed + overlay Cairo para arrastre.
 * - Tamaño exacto precalculado (cero temblores de cápsula/barra).
 * - Coordenadas del puntero leídas sobre el GdkWindow estacionario (Wayland-safe).
 * - Deslizamiento fluido de vecinos en tiempo real durante el arrastre (sin spacers).
 * - Ghost flotante dibujado en Cairo sin llamadas a setCss() ni relayout por frame.
 */
export class DockApps {
    constructor(monitor = 0, popoverManager, stateVar, panelId = 'dock', orientation = null, options = {}) {
        this.monitor = monitor;
        this.popoverManager = popoverManager;
        this.state = stateVar;
        this.panelId = panelId || 'dock';
        this.orientation = orientation instanceof BarOrientation ? orientation : new BarOrientation(stateVar);
        this.mode = options?.mode === 'pinned-only' ? 'pinned-only' : 'full';
        this.moduleId = options?.moduleId || (this.mode === 'pinned-only' ? 'barapps' : 'dockapps');

        this.buttonPool = new Map();
        this._orderedItems = [];
        this._liveOrder = [];
        this._appQueryCache = new Map();
        this._dragging = false;
        this._dragSession = null;
        this._pendingUpdate = false;
        this._updateSource = 0;
        this._dockFxSource = 0;
        this._lastStageDimsKey = '';
        this._lastOrientationKey = '';
        this._lastDockFxSig = '';

        this._buildUI();
        this._bindSignals();
        this.update();
    }

    getPinnedApps() {
        const custom = this.state?.value?.pinned;
        if (Array.isArray(custom)) {
            return custom.map(resolvePinnedApp);
        }
        return this.mode === 'full' ? PINNED_APPS : [];
    }

    _queryAppCached(id) {
        if (!id) return null;
        if (this._appQueryCache.has(id)) return this._appQueryCache.get(id);
        const app = Applications.query(id)?.[0] || null;
        if (this._appQueryCache.size > 128) this._appQueryCache.clear();
        this._appQueryCache.set(id, app);
        return app;
    }

    _isVertical() {
        const pos = this.state?.value?.pos || 'bottom';
        return pos === 'left' || pos === 'right';
    }

    _getStagePointerAxis(event) {
        const v = this._isVertical();
        try {
            const win = this.pillBox?.get_window?.() || this.stage?.get_window?.();
            const device = event?.get_device?.();
            if (win && device) {
                if (typeof win.get_device_position_double === 'function') {
                    const [, sx, sy] = win.get_device_position_double(device);
                    return v ? sy : sx;
                }
                if (typeof win.get_device_position === 'function') {
                    const [, sx, sy] = win.get_device_position(device);
                    return v ? sy : sx;
                }
            }
        } catch (_) {}
        try {
            const [, rx, ry] = event.get_root_coords();
            return v ? ry : rx;
        } catch (_) {
            return 0;
        }
    }

    _buildUI() {
        this.stage = new Gtk.Fixed();
        this.stage.get_style_context().add_class('app-dock-stage');

        this.dragCanvas = new Gtk.DrawingArea();
        this.dragCanvas.get_style_context().add_class('app-dock-drag-canvas');
        this.dragCanvas.set_no_show_all(true);
        this.dragCanvas.visible = false;
        this.dragCanvas.connect('draw', (_widget, cr) => this._drawDragGhost(cr));

        this.dragOverlay = Widget.Overlay({
            className: 'app-dock-overlay',
            hpack: 'center',
            vpack: 'center',
            child: this.stage,
            overlays: [this.dragCanvas],
        });

        if (typeof this.dragOverlay.set_overlay_pass_through === 'function') {
            try {
                this.dragOverlay.set_overlay_pass_through(this.dragCanvas, true);
            } catch (_) {}
        }

        this.pillBox = Widget.Box({
            className: 'app-dock-apps',
            hpack: 'center',
            vpack: 'center',
            child: this.dragOverlay,
        });
    }

    _bindSignals() {
        const schedule = () => this.scheduleUpdate();
        this.pillBox.hook(Hyprland, schedule, 'notify::clients');
        this.pillBox.hook(Hyprland, schedule, 'notify::monitors');
        this.pillBox.hook(Hyprland, schedule, 'notify::workspaces');
        this.pillBox.hook(Hyprland, schedule, 'client-removed');
        this.pillBox.hook(Hyprland, schedule, 'client-added');
        this.pillBox.hook(Hyprland, schedule, 'workspace-removed');
        this.pillBox.hook(Hyprland, schedule, 'workspace-added');
        this.pillBox.hook(Hyprland.active.client, schedule);
        this.pillBox.hook(Hyprland.active.workspace, schedule);
        this.pillBox.connect('destroy', () => {
            this._cleanupDragSession(false);
            if (this._updateSource) {
                try { GLib.source_remove(this._updateSource); } catch (_) {}
                this._updateSource = 0;
            }
            if (this._dockFxSource) {
                try { GLib.source_remove(this._dockFxSource); } catch (_) {}
                this._dockFxSource = 0;
            }
        });
        if (typeof this.pillBox.connect === 'function') {
            this.pillBox.connect('size-allocate', () => this.scheduleDockFxSync());
        }
    }

    _placeItem(item, x, y, force = false) {
        if (!item?.widget || item._destroyed) return;
        const ix = Math.round(x);
        const iy = Math.round(y);
        if (!force && item._lastPlacedX === ix && item._lastPlacedY === iy) return;
        item._lastPlacedX = ix;
        item._lastPlacedY = iy;
        try {
            if (item.widget.get_parent() !== this.stage) {
                this.stage.put(item.widget, ix, iy);
                item.widget.show_all();
            } else {
                this.stage.move(item.widget, ix, iy);
            }
        } catch (_) {}
    }

    _updateStageSize(count, sizing, vertical) {
        const n = Math.max(0, count);
        const mainPx = n > 0 ? n * sizing.btnSize + (n - 1) * sizing.gap : 0;
        const crossPx = n > 0 ? sizing.btnSize : 0;
        const w = vertical ? crossPx : mainPx;
        const h = vertical ? mainPx : crossPx;
        const key = `${w}x${h}`;
        if (this._lastStageDimsKey === key) return;
        this._lastStageDimsKey = key;
        this.stage.set_size_request(w, h);
        this.dragCanvas.set_size_request(w, h);
    }

    _layoutStaticItems(sizing, vertical) {
        const count = this._orderedItems.length;
        this._updateStageSize(count, sizing, vertical);
        for (let i = 0; i < count; i++) {
            const item = this._orderedItems[i];
            const pos = i * sizing.step;
            this._placeItem(item, vertical ? 0 : pos, vertical ? pos : 0);
        }
    }

    _drawDragGhost(cr) {
        const s = this._dragSession;
        if (!s) return false;

        const { v, sizing, dragAxis, ghostScale, pixbuf, scaleFactor } = s;
        const btnSize = sizing.btnSize;
        const x = v ? 0 : dragAxis;
        const y = v ? dragAxis : 0;
        const cx = x + btnSize / 2;
        const cy = y + btnSize / 2;

        cr.save();

        // Fondo translúcido sutil que acompaña al icono levantado
        _drawRoundedRect(cr, x + 1, y + 1, btnSize - 2, btnSize - 2, sizing.radius);
        cr.setSourceRGBA(1, 1, 1, 0.14);
        cr.fillPreserve();
        cr.setSourceRGBA(1, 1, 1, 0.28);
        cr.setLineWidth(1.0);
        cr.stroke();

        if (pixbuf) {
            const pw = pixbuf.get_width();
            const ph = pixbuf.get_height();
            const logicalW = pw / scaleFactor;
            const logicalH = ph / scaleFactor;
            const drawScale = ghostScale / scaleFactor;

            cr.translate(cx, cy);
            cr.scale(drawScale, drawScale);
            Gdk.cairo_set_source_pixbuf(cr, pixbuf, -pw / 2, -ph / 2);
            try {
                const pat = cr.getSource();
                if (pat && typeof pat.setFilter === 'function') {
                    pat.setFilter(1); // CAIRO_FILTER_GOOD / BILINEAR
                }
            } catch (_) {}
            cr.paint();
            // Evitar advertencia si logicalW/H no se usan
            void logicalW;
            void logicalH;
        }

        cr.restore();
        return false;
    }

    _startAppDrag(item) {
        if (this._dragSession) this._cleanupDragSession(false);

        const originIndex = this._orderedItems.indexOf(item);
        if (originIndex < 0 || this._orderedItems.length <= 1) return;

        const v = this._isVertical();
        const thickness = this.state?.value?.thickness || 44;
        const sizing = item.sizing || computeDockSizing(thickness);
        const count = this._orderedItems.length;
        const step = sizing.step;
        const originPos = originIndex * step;
        const scaleFactor = typeof this.dragCanvas.get_scale_factor === 'function'
            ? Math.max(1, this.dragCanvas.get_scale_factor() || 1)
            : 1;
        const iconName = item._iconName || item.group?.iconName || 'application-x-executable';
        const pixbuf = _loadScaledIconPixbuf(iconName, sizing.iconSize, scaleFactor);

        this._dragging = true;
        item.widget.toggleClassName('app-dock-btn-ghost', true);
        item.widget.toggleClassName('app-dock-btn-dragging', true);

        const siblingStates = this._orderedItems.map((it, idx) => ({
            item: it,
            originIndex: idx,
            curPos: idx * step,
            goalPos: idx * step,
        }));

        const session = {
            item,
            v,
            sizing,
            step,
            count,
            originIndex,
            targetIndex: originIndex,
            originPos,
            minAxis: 0,
            maxAxis: (count - 1) * step,
            dragAxis: originPos,
            ghostScale: barAnimationsEnabled.value ? 1.0 : 1.0,
            targetGhostScale: barAnimationsEnabled.value ? DRAG_LIFT_SCALE : 1.0,
            pixbuf,
            scaleFactor,
            siblingStates,
            dropping: false,
            cancelled: false,
            dropStartAxis: originPos,
            dropStartScale: 1.0,
            dropStartUs: 0,
            lastTickUs: GLib.get_monotonic_time(),
            animTimer: 0,
        };
        this._dragSession = session;

        this.dragCanvas.visible = true;
        this.dragCanvas.queue_draw();

        session.animTimer = GLib.timeout_add(GLib.PRIORITY_DEFAULT, 16, () => this._tickDragAnim(session));
    }

    _moveAppDrag(item, delta) {
        const s = this._dragSession;
        if (!s || s.item !== item || s.dropping) return;

        const nextAxis = Math.max(s.minAxis, Math.min(s.maxAxis, s.originPos + delta));
        if (Math.abs(nextAxis - s.dragAxis) < 0.1) return;
        s.dragAxis = nextAxis;

        // Cálculo de índice destino con histéresis para eliminar oscilaciones en el punto medio
        let nextTarget = s.targetIndex;
        const slotFloat = s.dragAxis / s.step;
        while (nextTarget < s.count - 1 && slotFloat > nextTarget + DRAG_HYSTERESIS) {
            nextTarget++;
        }
        while (nextTarget > 0 && slotFloat < nextTarget - DRAG_HYSTERESIS) {
            nextTarget--;
        }

        if (nextTarget !== s.targetIndex) {
            s.targetIndex = nextTarget;
            this._recomputeSiblingGoals(s);
        }

        this.dragCanvas.queue_draw();
    }

    _recomputeSiblingGoals(s) {
        const { originIndex, targetIndex, step, siblingStates } = s;
        for (const st of siblingStates) {
            if (st.originIndex === originIndex) continue;
            let visualSlot = st.originIndex;
            if (originIndex < targetIndex && st.originIndex > originIndex && st.originIndex <= targetIndex) {
                visualSlot = st.originIndex - 1;
            } else if (originIndex > targetIndex && st.originIndex >= targetIndex && st.originIndex < originIndex) {
                visualSlot = st.originIndex + 1;
            }
            st.goalPos = visualSlot * step;
        }
    }

    _finishAppDrag(item, cancelled = false) {
        const s = this._dragSession;
        if (!s || s.item !== item) {
            this._dragging = false;
            return;
        }
        if (s.dropping) return;

        s.dropping = true;
        s.cancelled = Boolean(cancelled);
        if (s.cancelled) {
            s.targetIndex = s.originIndex;
            this._recomputeSiblingGoals(s);
        }

        if (!barAnimationsEnabled.value) {
            this._completeDrop(s);
            return;
        }

        s.dropStartAxis = s.dragAxis;
        s.dropStartScale = s.ghostScale;
        s.dropStartUs = GLib.get_monotonic_time();
        s.targetGhostScale = 1.0;

        if (!s.animTimer) {
            s.lastTickUs = s.dropStartUs;
            s.animTimer = GLib.timeout_add(GLib.PRIORITY_DEFAULT, 16, () => this._tickDragAnim(s));
        }
    }

    _tickDragAnim(s) {
        if (this._dragSession !== s) return GLib.SOURCE_REMOVE;

        const nowUs = GLib.get_monotonic_time();
        const dt = Math.min(0.05, Math.max(0.001, (nowUs - s.lastTickUs) / 1e6));
        s.lastTickUs = nowUs;

        const animate = barAnimationsEnabled.value;
        const alpha = animate ? (1 - Math.exp(-dt * 24)) : 1.0;

        let siblingsSettled = true;
        for (const st of s.siblingStates) {
            if (st.originIndex === s.originIndex) continue;
            const diff = st.goalPos - st.curPos;
            if (Math.abs(diff) <= 0.4 || !animate) {
                st.curPos = st.goalPos;
            } else {
                st.curPos += diff * alpha;
                siblingsSettled = false;
            }
            this._placeItem(st.item, s.v ? 0 : st.curPos, s.v ? st.curPos : 0);
        }

        let needDraw = false;
        if (!s.dropping) {
            const scaleDiff = s.targetGhostScale - s.ghostScale;
            if (Math.abs(scaleDiff) > 0.002) {
                s.ghostScale += scaleDiff * alpha;
                needDraw = true;
            } else if (s.ghostScale !== s.targetGhostScale) {
                s.ghostScale = s.targetGhostScale;
                needDraw = true;
            }
            if (needDraw) this.dragCanvas.queue_draw();
            return GLib.SOURCE_CONTINUE;
        }

        // Fase de aterrizaje suave hacia la celda final
        const raw = Math.min(1, (nowUs - s.dropStartUs) / 1000 / DROP_ANIM_MS);
        const eased = 1 - Math.pow(1 - raw, 3);
        const finalAxis = s.targetIndex * s.step;
        s.dragAxis = s.dropStartAxis + (finalAxis - s.dropStartAxis) * eased;
        s.ghostScale = s.dropStartScale + (1.0 - s.dropStartScale) * eased;
        this.dragCanvas.queue_draw();

        if (raw >= 1 && siblingsSettled) {
            this._completeDrop(s);
            return GLib.SOURCE_REMOVE;
        }
        return GLib.SOURCE_CONTINUE;
    }

    _completeDrop(s) {
        const finalIndex = s.cancelled ? s.originIndex : s.targetIndex;
        const originIndex = s.originIndex;
        const movedItem = s.item;
        const v = s.v;
        const sizing = s.sizing;

        // Actualizar orden lógico si cambió
        if (!s.cancelled && finalIndex !== originIndex) {
            const nextOrder = [...this._orderedItems];
            const [extracted] = nextOrder.splice(originIndex, 1);
            nextOrder.splice(finalIndex, 0, extracted);
            this._orderedItems = nextOrder;
        }

        this._cleanupDragSession(false);
        this._layoutStaticItems(sizing, v);

        if (movedItem?.widget && !movedItem._destroyed) {
            movedItem.widget.toggleClassName('app-dock-btn-ghost', false);
            movedItem.widget.toggleClassName('app-dock-btn-dragging', false);
        }

        if (!s.cancelled && finalIndex !== originIndex) {
            this._liveOrder = this._orderedItems
                .map(it => it?.group?.key)
                .filter(Boolean);
            const pinnedOrder = this._orderedItems
                .filter(it => it?.group?.pinned)
                .map(it => {
                    const p = it.group.pinned;
                    return typeof p === 'string' ? p : p.id;
                });
            if (pinnedOrder.length > 0) {
                this.commitOrder(pinnedOrder);
            }
            if (this.mode === 'full') this.scheduleDockFxSync();
        }

        if (this._pendingUpdate) {
            this._pendingUpdate = false;
            this.update();
        }
    }

    _cleanupDragSession(restoreLayout = true) {
        const s = this._dragSession;
        if (s) {
            if (s.animTimer) {
                try { GLib.source_remove(s.animTimer); } catch (_) {}
                s.animTimer = 0;
            }
            if (s.item?.widget && !s.item._destroyed) {
                s.item.widget.toggleClassName('app-dock-btn-ghost', false);
                s.item.widget.toggleClassName('app-dock-btn-dragging', false);
                try {
                    s.item.widget.unset_state_flags(
                        Gtk.StateFlags.ACTIVE | Gtk.StateFlags.PRELIGHT | Gtk.StateFlags.FOCUSED
                    );
                } catch (_) {}
            }
        }
        this._dragSession = null;
        this._dragging = false;
        if (this.dragCanvas) {
            this.dragCanvas.visible = false;
        }
        if (restoreLayout && this._orderedItems.length > 0) {
            const sizing = computeDockSizing(this.state?.value?.thickness || 44);
            this._layoutStaticItems(sizing, this._isVertical());
        }
    }

    scheduleDockFxSync(force = false) {
        if (force) {
            if (this._dockFxSource) {
                try { GLib.source_remove(this._dockFxSource); } catch (_) {}
                this._dockFxSource = 0;
            }
            this.syncDockFxGeometry(true);
            return;
        }
        if (this._dockFxSource || typeof GLib?.timeout_add !== 'function') return;
        this._dockFxSource = GLib.timeout_add(GLib.PRIORITY_DEFAULT_IDLE, 80, () => {
            this._dockFxSource = 0;
            this.syncDockFxGeometry(false);
            return GLib.SOURCE_REMOVE;
        });
    }

    syncDockFxGeometry(force = false) {
        if (this.mode !== 'full' || typeof Hyprland?.messageAsync !== 'function') return;
        const pos = this.state?.value?.pos || 'bottom';
        const hostNs = this.pillBox?.get_toplevel?.()?.name || `${this.panelId}${this.monitor}`;
        const entries = [`_ns=${hostNs}`];
        const seenKeys = new Set();

        for (const item of this.buttonPool.values()) {
            const rect = _getWidgetLocalRect(item?.widget);
            if (!rect) continue;
            const keys = new Set();
            const group = item.group;
            if (group?.pinned) {
                const pid = typeof group.pinned === 'string' ? group.pinned : group.pinned.id;
                if (pid) keys.add(_sanitizeDockKey(pid));
                if (Array.isArray(group.pinned.match)) {
                    for (const m of group.pinned.match) {
                        const k = _sanitizeDockKey(m);
                        if (k) keys.add(k);
                    }
                }
            }
            if (Array.isArray(group?.clients)) {
                for (const c of group.clients) {
                    const c1 = _sanitizeDockKey(c?.class);
                    const c2 = _sanitizeDockKey(c?.initialClass);
                    if (c1) keys.add(c1);
                    if (c2) keys.add(c2);
                }
            }
            if (keys.size === 0 && group?.key) {
                const gk = _sanitizeDockKey(group.key.replace(/^[^:]+:/, ''));
                if (gk) keys.add(gk);
            }
            for (const k of keys) {
                if (!k || seenKeys.has(k)) continue;
                seenKeys.add(k);
                entries.push(`${k}=${rect.x},${rect.y},${rect.w},${rect.h}`);
            }
        }

        if (entries.length === 0) return;
        const payload = `${this.monitor} ${pos} ${entries.join(';')}`;
        if (!force && payload === this._lastDockFxSig) return;
        this._lastDockFxSig = payload;
        Hyprland.messageAsync(`dockfx icons ${payload}`).catch(() => {});
    }

    scheduleUpdate() {
        if (this._updateSource) return;
        this._updateSource = GLib.timeout_add(GLib.PRIORITY_DEFAULT_IDLE, 40, () => {
            this._updateSource = 0;
            this.update();
            return GLib.SOURCE_REMOVE;
        });
    }

    commitOrder(order) {
        if (!Array.isArray(order) || order.length === 0 || !this.state?.value) return;
        const current = Array.isArray(this.state.value?.pinned) ? this.state.value.pinned : [];
        const known = new Set(order.map(x => String(x).toLowerCase()));
        const rest = current.filter(id => !known.has(String(id).toLowerCase()));
        const next = [...order, ...rest];
        // Mutar in-place + persistir para no disparar un relayout completo de toda la barra
        this.state.value.pinned = next;
        savePositions(this.panelId, this.state.value);
    }

    reorderApp(appIdOrPayload, targetIndexOrGroup, isAfter = false) {
        const current = Array.isArray(this.state?.value?.pinned)
            ? [...this.state.value.pinned]
            : PINNED_APPS.map(p => p.id);
        const id = String(appIdOrPayload || '').toLowerCase();
        const fromIdx = current.findIndex(x => String(x).toLowerCase() === id);
        if (fromIdx === -1) return false;
        const [moved] = current.splice(fromIdx, 1);
        let toIdx = typeof targetIndexOrGroup === 'number' ? targetIndexOrGroup : current.length;
        if (isAfter) toIdx += 1;
        toIdx = Math.max(0, Math.min(current.length, toIdx));
        current.splice(toIdx, 0, moved);
        this.commitOrder(current);
        this._liveOrder = [];
        this.update();
        return true;
    }

    update() {
        if (this._dragging || this._dragSession) {
            this._pendingUpdate = true;
            return;
        }
        const pos = this.state?.value?.pos || 'bottom';
        const thickness = this.state?.value?.thickness || 44;
        const sizing = computeDockSizing(thickness);
        const isVertical = pos === 'left' || pos === 'right';
        this.applyOrientation({
            pos,
            fill: this.state?.value?.fill,
            align: this.state?.value?.align,
            v: isVertical,
            thickness,
        });

        const monitors = Hyprland.monitors || [];
        const monObj = monitors.find(m => m.id === this.monitor) || monitors[this.monitor];
        const activeWs = monObj?.activeWorkspace?.id || Hyprland.active?.workspace?.id || 1;
        const activeAddress = Hyprland.active?.client?.address;
        const allClients = (Hyprland.clients || []).filter(c => c && c.pid !== -1 && c.class);

        if (this.mode === 'full') {
            updateClientOrigins(allClients);
        }

        const currentWsClients = allClients.filter(c => {
            if (isClientStashed(c)) return false;
            return getClientWorkspaceId(c) === activeWs;
        });
        const claimedAddresses = new Set();
        const appGroups = [];

        const pinnedList = this.getPinnedApps();
        for (const pinned of pinnedList) {
            const matching = currentWsClients.filter(c => !claimedAddresses.has(c.address) && matchesPinned(c, pinned));
            const app = pinned?.id ? this._queryAppCached(pinned.id) : null;
            const iconName = app?.icon_name || pinned.fallback || pinned.id;
            const appName = app?.name || pinned.name || pinned.id;
            matching.forEach(c => claimedAddresses.add(c.address));

            appGroups.push({
                key: `pinned:${pinned.id}`,
                pinned,
                clients: matching,
                iconName,
                appName,
            });
        }

        if (this.mode === 'full') {
            const nonPinnedMap = new Map();
            for (const client of currentWsClients) {
                if (!claimedAddresses.has(client.address)) {
                    claimedAddresses.add(client.address);
                    const cls = client.class;
                    if (!nonPinnedMap.has(cls)) nonPinnedMap.set(cls, []);
                    nonPinnedMap.get(cls).push(client);
                }
            }

            for (const [cls, clients] of nonPinnedMap.entries()) {
                appGroups.push({
                    key: `app:${cls}`,
                    pinned: null,
                    clients,
                    iconName: getClientIcon(clients[0]),
                    appName: clients[0].title || cls,
                });
            }
        }

        if (Array.isArray(this._liveOrder) && this._liveOrder.length > 0) {
            const rank = new Map();
            this._liveOrder.forEach((k, idx) => rank.set(k, idx));
            const baseIdx = new Map();
            appGroups.forEach((g, idx) => baseIdx.set(g.key, idx));
            appGroups.sort((a, b) => {
                const ra = rank.has(a.key) ? rank.get(a.key) : Number.MAX_SAFE_INTEGER;
                const rb = rank.has(b.key) ? rank.get(b.key) : Number.MAX_SAFE_INTEGER;
                if (ra !== rb) return ra - rb;
                return (baseIdx.get(a.key) || 0) - (baseIdx.get(b.key) || 0);
            });
            const alive = new Set(appGroups.map(g => g.key));
            this._liveOrder = this._liveOrder.filter(k => alive.has(k));
        }

        const activeKeys = new Set();
        const nextItems = [];

        for (const group of appGroups) {
            activeKeys.add(group.key);
            let item = this.buttonPool.get(group.key);
            if (!item) {
                item = new DockAppItem({
                    group,
                    pos,
                    panelId: this.panelId,
                    moduleId: this.moduleId,
                    monitor: this.monitor,
                    popoverManager: this.popoverManager,
                    dockStateVar: this.state,
                    sizing,
                    getPointerAxis: (ev) => this._getStagePointerAxis(ev),
                    onDragStart: (dragItem) => this._startAppDrag(dragItem),
                    onDragMove: (dragItem, delta) => this._moveAppDrag(dragItem, delta),
                    onDragEnd: (dragItem) => this._finishAppDrag(dragItem, false),
                    onDragCancel: (dragItem) => this._finishAppDrag(dragItem, true),
                });
                this.buttonPool.set(group.key, item);
            }
            item.applySizing(sizing);
            item.update(group, pos, activeWs, activeAddress);
            nextItems.push(item);
        }

        for (const [key, item] of this.buttonPool.entries()) {
            if (!activeKeys.has(key)) {
                try {
                    if (item.widget?.get_parent?.() === this.stage) {
                        this.stage.remove(item.widget);
                    }
                } catch (_) {}
                item.destroy();
                this.buttonPool.delete(key);
            }
        }

        this._orderedItems = nextItems;
        this._layoutStaticItems(sizing, isVertical);

        if (this.mode === 'full') {
            this.scheduleDockFxSync();
        }
    }

    applyOrientation({ pos = 'bottom', fill = true, align = 'center', v = false, thickness = null, orientation = null } = {}) {
        const orient = orientation instanceof BarOrientation ? orientation : this.orientation;
        const thick = thickness || this.state?.value?.thickness || 44;
        const sizing = computeDockSizing(thick);
        for (const item of this.buttonPool.values()) {
            item.applySizing(sizing);
        }

        const spec = orient ? orient.resolve('dockapps') : {
            pos,
            vertical: v,
            fill,
            align,
            hexpand: !v && fill,
            vexpand: v && fill,
            hpack: (!v && fill) ? align : 'center',
            vpack: (v && fill) ? align : 'center',
        };
        const vert = Boolean(spec.vertical);
        const key = `${spec.pos}|${spec.fill}|${spec.align}|${vert}|${sizing.btnSize}`;
        if (this._lastOrientationKey === key) return;
        this._lastOrientationKey = key;

        this.pillBox.hpack = spec.hpack || 'center';
        this.pillBox.vpack = spec.vpack || 'center';
        this.dragOverlay.hpack = 'center';
        this.dragOverlay.vpack = 'center';

        if (!this._dragSession && this._orderedItems.length > 0) {
            this._layoutStaticItems(sizing, vert);
        }
    }

    getWidget() {
        return this.pillBox;
    }

    destroy() {
        this._cleanupDragSession(false);
        for (const src of ['_updateSource', '_dockFxSource']) {
            if (this[src]) {
                try { GLib.source_remove(this[src]); } catch (_) {}
                this[src] = 0;
            }
        }
        for (const item of this.buttonPool.values()) {
            try { item.destroy(); } catch (_) {}
        }
        this.buttonPool.clear();
        this._orderedItems = [];
    }
}
