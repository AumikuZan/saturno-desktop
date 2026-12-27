const { Gdk, GLib, Gtk } = imports.gi;
import Cairo from 'gi://cairo?version=1.0';
import Widget from 'resource:///com/github/Aylur/ags/widget.js';
import { editMode, selectedEditBar, selectedEditItem } from '../../variables.js';
import { savePositions, normalizeModulesList } from './positions.js';
import { BarOrientation, orientationTable } from './orientation.js';
import { registry } from './registry.js';
import { createBarModuleWidget } from './module_catalog.js';
import { attachLiquidGlassWindow } from '../../services/liquidglass.js';

let _panelDndTarget = null;
const getPanelDndTarget = () => {
    if (!_panelDndTarget) {
        _panelDndTarget = [Gtk.TargetEntry.new('application/x-ags-dock-app', Gtk.TargetFlags.SAME_APP, 0)];
    }
    return _panelDndTarget;
};

export function calculateNearestEdge(cursorX, cursorY, screenW, screenH) {
    const clampedX = Math.max(0, Math.min(cursorX, screenW));
    const clampedY = Math.max(0, Math.min(cursorY, screenH));

    const distTop = clampedY;
    const distBottom = screenH - clampedY;
    const distLeft = clampedX;
    const distRight = screenW - clampedX;

    const minDist = Math.min(distTop, distBottom, distLeft, distRight);
    if (minDist === distTop) return 'top';
    if (minDist === distBottom) return 'bottom';
    if (minDist === distLeft) return 'left';
    return 'right';
}

export function detectTargetEdge({ curX, curY, startX, startY, screenW, screenH }) {
    const w = screenW || 1920;
    const h = screenH || 1080;
    const clampedX = Math.max(0, Math.min(curX, w));
    const clampedY = Math.max(0, Math.min(curY, h));

    if (typeof startX === 'number' && typeof startY === 'number') {
        const dx = clampedX - startX;
        const dy = clampedY - startY;
        const distSq = dx * dx + dy * dy;
        const MIN_INTENT_THRESHOLD = 35;

        if (distSq >= MIN_INTENT_THRESHOLD * MIN_INTENT_THRESHOLD) {
            if (Math.abs(dy) > Math.abs(dx)) {
                return dy > 0 ? 'bottom' : 'top';
            }
            return dx > 0 ? 'right' : 'left';
        }
    }

    const snapMarginX = w * 0.22;
    const snapMarginY = h * 0.22;
    if (clampedY <= snapMarginY) return 'top';
    if (clampedY >= h - snapMarginY) return 'bottom';
    if (clampedX <= snapMarginX) return 'left';
    if (clampedX >= w - snapMarginX) return 'right';

    return calculateNearestEdge(clampedX, clampedY, w, h);
}

/**
 * Bar (Clase Unificada N-Barras)
 *
 * Modela cualquier barra del sistema (barra principal, dock, o futuras N barras).
 * Inyecta su propio `BarOrientation(state)` en los componentes hijos, gestiona anclas/márgenes
 * mediante `OrientationTable`, y provee el borde gris -> verde al hacer clic en modo edición.
 */
export class Bar {
    constructor(options = {}) {
        this.id = options.id || 'bar';
        this.monitor = options.monitor || 0;
        this.displayName = options.displayName || this.id.toUpperCase();
        this.state = options.state;
        this.orientation = new BarOrientation(this.state, orientationTable);
        this.onUpdate = options.onUpdate || ((patch) => {});
        this.onApply = options.onApply || null;
        this.customClass = options.customClass || 'bar-bg';
        this.stylePrefix = options.stylePrefix || this.id;
        this.windowClass = options.windowClass || 'bar-window';
        this.exclusivity = options.exclusivity || 'exclusive';
        this.modular = options.modular !== false;
        this.popoverManager = options.popoverManager || null;

        this._mountedModules = new Map();
        this._mountedSignature = '';
        this._osdTimeoutId = null;
        this._inputRegionIdleId = 0;
        this._lastInputRectKey = null;
        this._lastVertical = null;

        if (this.modular) {
            this._buildSlotsUI();
        }

        if (typeof options.buildContent === 'function') {
            this.contentWidget = options.buildContent({
                bar: this,
                id: this.id,
                monitor: this.monitor,
                state: this.state,
                orientation: this.orientation,
                slotsBox: this.slotsCenterBox || null,
            });
        } else {
            this.contentWidget = options.contentWidget || this.slotsCenterBox || null;
        }

        this.startWidget = options.startWidget || Widget.Box({});
        this.centerWidget = options.centerWidget || Widget.Box({});
        this.endWidget = options.endWidget || Widget.Box({});

        this._buildUI();
        if (this.modular) {
            this.syncModules();
        }
        this._bindState();
        this.apply();
        registry.register(this.id, this);
    }

    _buildSlotsUI() {
        this.startSlotBox = Widget.Box({
            className: 'bar-slot bar-slot-start spacing-h-4',
            hpack: 'start',
            vpack: 'center',
            visible: false,
            children: [],
        });
        this.centerSlotBox = Widget.Box({
            className: 'bar-slot bar-slot-center spacing-h-4',
            hpack: 'center',
            vpack: 'center',
            visible: false,
            children: [],
        });
        this.endSlotBox = Widget.Box({
            className: 'bar-slot bar-slot-end spacing-h-4',
            hpack: 'end',
            vpack: 'center',
            visible: false,
            children: [],
        });
        this.slotsCenterBox = Widget.CenterBox({
            className: this.customClass,
            startWidget: this.startSlotBox,
            centerWidget: this.centerSlotBox,
            endWidget: this.endSlotBox,
        });
    }

    getDockApps(preferMode = null) {
        for (const entry of this._mountedModules.values()) {
            if (entry?.dockApps) {
                if (!preferMode || entry.dockApps.mode === preferMode) {
                    return entry.dockApps;
                }
            }
        }
        return null;
    }

    syncModules() {
        if (!this.modular || !this.slotsCenterBox) return;
        const specs = normalizeModulesList(this.state?.value?.modules, []);
        const nextIds = new Set(specs.map(s => s.id));
        const sig = specs.map(s => `${s.id}:${s.slot}`).join('|');

        // Remover módulos que ya no pertenecen a esta barra
        for (const [id, entry] of Array.from(this._mountedModules.entries())) {
            if (!nextIds.has(id)) {
                try { entry.dockApps?.destroy?.(); } catch (_) {}
                try { entry.wrapper?.destroy?.(); } catch (_) {}
                this._mountedModules.delete(id);
            }
        }

        if (this._mountedSignature === sig && specs.every(s => this._mountedModules.has(s.id))) {
            return;
        }
        this._mountedSignature = sig;

        const buckets = { start: [], center: [], end: [] };
        for (const spec of specs) {
            let entry = this._mountedModules.get(spec.id);
            if (!entry) {
                const wrapper = createBarModuleWidget(spec.id, {
                    bar: this,
                    id: this.id,
                    monitor: this.monitor,
                    state: this.state,
                    orientation: this.orientation,
                });
                if (!wrapper) continue;
                entry = {
                    id: spec.id,
                    wrapper,
                    dockApps: wrapper._dockAppsInstance || null,
                };
                this._mountedModules.set(spec.id, entry);
            }
            buckets[spec.slot || 'center'].push(entry.wrapper);
        }

        // AGS Box.children destruye los hijos que no estén en la nueva lista: primero desprender
        // todos los módulos montados de su ranura actual para poder moverlos entre ranuras sin destruirlos.
        for (const e of this._mountedModules.values()) {
            const w = e.wrapper;
            const parent = w?.get_parent?.();
            if (parent && typeof parent.remove === 'function') {
                try { parent.remove(w); } catch (_) {}
            }
        }

        this.startSlotBox.children = buckets.start;
        this.startSlotBox.visible = buckets.start.length > 0;
        this.centerSlotBox.children = buckets.center;
        this.centerSlotBox.visible = buckets.center.length > 0;
        this.endSlotBox.children = buckets.end;
        this.endSlotBox.visible = buckets.end.length > 0;

        this.dockApps = this.getDockApps('full') || this.getDockApps();
        this._scheduleInputRegionUpdate();
    }

    _buildUI() {
        if (!this.contentWidget) {
            this.contentBox = Widget.CenterBox({
                className: this.customClass,
                startWidget: this.startWidget,
                centerWidget: this.centerWidget,
                endWidget: this.endWidget,
            });
            this.contentWidget = this.contentBox;
        }

        this.osdLabel = Widget.Label({
            className: 'panel-thickness-osd-label',
            label: `Grosor: ${this.state?.value?.thickness || 44}px`,
        });

        this.osdBox = Widget.Box({
            className: 'panel-thickness-osd',
            hpack: 'center',
            vpack: 'center',
            visible: false,
            child: this.osdLabel,
            setup: (self) => {
                if (typeof self.set_no_show_all === 'function') {
                    self.set_no_show_all(true);
                }
            },
        });

        this.overlayContent = Widget.Box({
            className: 'panel-edit-overlay-container',
            vertical: this.orientation.vertical,
            hpack: 'center',
            vpack: 'center',
            hexpand: true,
            children: [this.osdBox],
        });

        this.barHitBox = Widget.EventBox({
            className: 'bar-hit-box',
            hexpand: true,
            vexpand: true,
            child: this.contentWidget,
        });

        this.osdOverlay = Widget.Box({
            className: 'panel-osd-overlay',
            hexpand: true,
            vexpand: true,
            visible: false,
            child: this.overlayContent,
            setup: (self) => {
                if (typeof self.set_no_show_all === 'function') {
                    self.set_no_show_all(true);
                }
            },
        });

        // Alias retrocompatible
        this.editOverlay = this.barHitBox;

        this._setupEditOverlayEvents();

        this.overlay = Widget.Overlay({
            child: this.barHitBox,
            overlays: [this.osdOverlay],
        });
        if (typeof this.overlay.set_overlay_pass_through === 'function') {
            try {
                this.overlay.set_overlay_pass_through(this.osdOverlay, true);
            } catch (_) {}
        }

        this.stageBox = Widget.Box({
            className: 'bar-stage',
            hexpand: true,
            vexpand: true,
            children: [this.overlay],
        });

        this.window = Widget.Window({
            monitor: this.monitor,
            name: `${this.id}${this.monitor}`,
            className: this.windowClass,
            layer: 'top',
            exclusivity: this.exclusivity,
            visible: true,
            child: this.stageBox,
            setup: (self) => {
                attachLiquidGlassWindow(self);
            },
        });

        this.overlay.connect('size-allocate', () => this._scheduleInputRegionUpdate());
        this.window.connect('realize', () => this._scheduleInputRegionUpdate());
        this.window.connect('destroy', () => {
            if (this._inputRegionIdleId) {
                try { GLib.source_remove(this._inputRegionIdleId); } catch (_) {}
                this._inputRegionIdleId = 0;
            }
        });

        this._setupDragDest(this.barHitBox);
        this._setupDragDest(this.overlay);
        this._setupDragDest(this.window);
    }

    _scheduleInputRegionUpdate() {
        if (this._inputRegionIdleId) return;
        if (typeof GLib?.idle_add !== 'function') return;
        this._inputRegionIdleId = GLib.idle_add(GLib.PRIORITY_DEFAULT_IDLE, () => {
            this._inputRegionIdleId = 0;
            this._updateInputRegion();
            return GLib.SOURCE_REMOVE;
        });
    }

    _updateInputRegion() {
        if (!this.window || typeof this.window.get_realized !== 'function' || !this.window.get_realized()) {
            return;
        }
        if (typeof this.window.input_shape_combine_region !== 'function') {
            return;
        }

        const fill = this.state?.value?.fill !== false;
        if (fill) {
            if (this._lastInputRectKey !== 'full') {
                this._lastInputRectKey = 'full';
                this.window.input_shape_combine_region(null);
            }
            return;
        }

        if (!this.overlay || typeof this.overlay.get_allocation !== 'function' || typeof this.overlay.translate_coordinates !== 'function') {
            return;
        }
        const alloc = this.overlay.get_allocation();
        if (!alloc || alloc.width <= 0 || alloc.height <= 0) {
            return;
        }
        const res = this.overlay.translate_coordinates(this.window, 0, 0);
        if (!Array.isArray(res) || !res[0]) {
            return;
        }

        const rect = {
            x: Math.max(0, Math.floor(res[1])),
            y: Math.max(0, Math.floor(res[2])),
            width: Math.ceil(alloc.width),
            height: Math.ceil(alloc.height),
        };
        if (rect.width <= 0 || rect.height <= 0) {
            return;
        }

        const key = `${rect.x},${rect.y},${rect.width},${rect.height}`;
        if (key !== this._lastInputRectKey) {
            this._lastInputRectKey = key;
            const region = new Cairo.Region();
            region.unionRectangle(rect);
            this.window.input_shape_combine_region(region);
        }
    }

    _setupDragDest(widget) {
        if (!widget || typeof widget.drag_dest_set !== 'function') return;
        try {
            widget.drag_dest_set(
                Gtk.DestDefaults.ALL,
                getPanelDndTarget(),
                Gdk.DragAction.MOVE | Gdk.DragAction.COPY
            );
            widget.connect('drag-data-received', (_w, context, _x, _y, data, _info, time) => {
                let success = false;
                try {
                    let text = data.get_text();
                    if (!text) {
                        const rawBytes = data.get_data();
                        if (rawBytes) {
                            text = new TextDecoder('utf-8').decode(rawBytes);
                        }
                    }
                    if (text) {
                        const parsed = JSON.parse(text);
                        if (parsed && parsed.appId) {
                            success = registry.transferApp(parsed.appId, parsed.sourcePanelId || 'dock', this.id);
                        }
                    }
                } catch (err) {
                    print(`[Bar:${this.id}] Error in drag-data-received: ${err}`);
                }
                try {
                    Gtk.drag_finish(context, success, false, time);
                } catch (_) {}
            });
        } catch (err) {
            print(`[Bar:${this.id}] Error setting up drag_dest_set: ${err}`);
        }
    }

    _getScreenWidth() {
        try {
            const display = Gdk.Display.get_default();
            const monitor = (typeof this.monitor === 'number' && display?.get_monitor)
                ? display.get_monitor(this.monitor)
                : (display?.get_primary_monitor() || null);
            if (monitor) {
                const geom = monitor.get_geometry();
                if (geom && geom.width > 0) return geom.width;
            }
            const screen = Gdk.Screen.get_default();
            if (screen && screen.get_width() > 0) return screen.get_width();
        } catch (_) {}
        return 1920;
    }

    _getScreenHeight() {
        try {
            const display = Gdk.Display.get_default();
            const monitor = (typeof this.monitor === 'number' && display?.get_monitor)
                ? display.get_monitor(this.monitor)
                : (display?.get_primary_monitor() || null);
            if (monitor) {
                const geom = monitor.get_geometry();
                if (geom && geom.height > 0) return geom.height;
            }
            const screen = Gdk.Screen.get_default();
            if (screen && screen.get_height() > 0) return screen.get_height();
        } catch (_) {}
        return 1080;
    }

    showDragFeedback(targetEdge) {
        const edgeName = targetEdge ? targetEdge.toUpperCase() : '';
        if (this.osdLabel) {
            this.osdLabel.label = `🎯 Soltar para pegar en: ${edgeName}`;
            if (this.osdOverlay) this.osdOverlay.visible = true;
            if (this.osdBox) this.osdBox.visible = true;
        }
    }

    snapToEdge(newPos) {
        if (!['top', 'bottom', 'left', 'right'].includes(newPos)) return;
        if (this.state?.value) {
            this.state.value.pos = newPos;
        }
        if (typeof this.onUpdate === 'function') {
            this.onUpdate({ pos: newPos });
        }
        this.apply();
        if (this.state?.value) {
            savePositions(this.id, this.state.value);
        }
        this.showThicknessOSD(`✓ Pegado en ${newPos.toUpperCase()}`);
    }

    _setupEditOverlayEvents() {
        let isDragging = false;
        let startRootX = 0;
        let startRootY = 0;

        const cleanupDrag = () => {
            if (!isDragging) return;
            isDragging = false;
            this.barHitBox?.toggleClassName('dragging', false);
            this.window.toggleClassName('dragging', false);
            try {
                const seat = Gdk.Display?.get_default?.()?.get_default_seat?.() || null;
                if (seat && typeof seat.ungrab === 'function') {
                    seat.ungrab();
                }
            } catch (_) {}
        };
        this._cleanupDrag = cleanupDrag;

        this.barHitBox.connect('button-press-event', (widget, event) => {
            if (!editMode.value) {
                cleanupDrag();
                this._syncEditClasses();
                return false;
            }
            const [, x, y] = event.get_coords();
            const [, rx, ry] = event.get_root_coords();
            startRootX = rx || x;
            startRootY = ry || y;
            isDragging = true;
            this.barHitBox.toggleClassName('dragging', true);
            this.window.toggleClassName('dragging', true);

            try {
                const seat = Gdk.Display?.get_default?.()?.get_default_seat?.() || null;
                const gdkWin = widget.get_window ? widget.get_window() : null;
                if (seat && gdkWin && typeof seat.grab === 'function') {
                    const caps = Gdk.SeatCapabilities?.ALL_POINTING || 7;
                    seat.grab(gdkWin, caps, false, null, event, null);
                }
            } catch (_) {}

            return true;
        });

        this.barHitBox.connect('motion-notify-event', (_widget, event) => {
            if (!editMode.value || !isDragging) return Boolean(editMode.value);
            const [, curX, curY] = event.get_coords();
            const [, rx, ry] = event.get_root_coords();
            const rootX = rx || curX;
            const rootY = ry || curY;
            const dx = rootX - startRootX;
            const dy = rootY - startRootY;

            if (dx * dx + dy * dy >= 35 * 35) {
                const target = detectTargetEdge({
                    curX: rootX,
                    curY: rootY,
                    startX: startRootX,
                    startY: startRootY,
                    screenW: this._getScreenWidth(),
                    screenH: this._getScreenHeight(),
                });
                if (target) this.showDragFeedback(target);
            }
            return true;
        });

        this.barHitBox.connect('button-release-event', (_widget, event) => {
            if (!editMode.value || !isDragging) return false;
            const [, releaseX, releaseY] = event.get_coords();
            const [, rx, ry] = event.get_root_coords();
            const rootX = rx || releaseX;
            const rootY = ry || releaseY;
            const dx = rootX - startRootX;
            const dy = rootY - startRootY;
            const dragged = (dx * dx + dy * dy) >= 35 * 35;

            const newPos = dragged ? detectTargetEdge({
                curX: rootX,
                curY: rootY,
                startX: startRootX,
                startY: startRootY,
                screenW: this._getScreenWidth(),
                screenH: this._getScreenHeight(),
            }) : null;

            cleanupDrag();

            if (newPos) {
                this.snapToEdge(newPos);
            }
            if (editMode.value && typeof globalThis.selectEditBar === 'function') {
                globalThis.selectEditBar(this.id);
            }
            return true;
        });

        this.barHitBox.connect('unmap', () => cleanupDrag());

        this.barHitBox.connect('scroll-event', (_widget, event) => {
            if (!editMode.value) return false;
            let delta = 0;
            const [, direction] = event.get_scroll_direction();
            if (Gdk?.ScrollDirection) {
                if (direction === Gdk.ScrollDirection.UP) delta = 4;
                else if (direction === Gdk.ScrollDirection.DOWN) delta = -4;
                else if (direction === Gdk.ScrollDirection.SMOOTH) {
                    const [, , dy] = event.get_scroll_deltas();
                    if (Math.abs(dy) >= 0.01) {
                        delta = dy < 0 ? 4 : -4;
                    }
                }
            }
            if (delta !== 0) {
                const current = Number(this.state?.value?.thickness) || (this.orientation.vertical ? 44 : 38);
                this.setThickness(current + delta);
            }
            return true;
        });
    }

    _syncEditClasses() {
        const active = Boolean(editMode.value);
        const selected = active && selectedEditBar.value === this.id;

        if (!active) {
            this._cleanupDrag?.();
            if (this.osdBox) this.osdBox.visible = false;
            if (this.osdOverlay) this.osdOverlay.visible = false;
        }

        this.window.toggleClassName('panel-edit-mode', active);
        this.window.toggleClassName('panel-edit-selected', selected);
        if (this.barHitBox?.toggleClassName) {
            this.barHitBox.toggleClassName('panel-edit-mode', active);
            this.barHitBox.toggleClassName('panel-edit-selected', selected);
        }
        for (const w of [this.contentWidget, this.slotsCenterBox]) {
            if (w?.toggleClassName) {
                w.toggleClassName('panel-edit-mode', active);
                w.toggleClassName('panel-edit-selected', selected);
            }
        }
    }

    _bindState() {
        if (this.state) {
            this.window.hook(this.state, () => {
                if (this.modular) {
                    this.syncModules();
                }
                this.apply();
            });
        }

        this.window.hook(editMode, () => {
            const active = Boolean(editMode.value);
            this._syncEditClasses();
            if (!active) {
                if (typeof this._cleanupDrag === 'function') {
                    this._cleanupDrag();
                }
                if (this.osdBox) this.osdBox.visible = false;
                if (this.osdOverlay) this.osdOverlay.visible = false;
                if (this.state?.value) {
                    savePositions(this.id, this.state.value);
                }
            } else {
                this.apply();
            }
        });

        this.window.hook(selectedEditBar, () => {
            this._syncEditClasses();
        });
        this.window.hook(selectedEditItem, () => {
            this._syncEditClasses();
        });
    }

    showOSD(text) {
        if (!this.osdBox || !this.osdLabel) return;
        this.osdLabel.label = String(text);
        if (this.osdOverlay) this.osdOverlay.visible = true;
        this.osdBox.visible = true;

        if (GLib?.timeout_add) {
            if (this._osdTimeoutId) {
                GLib.source_remove(this._osdTimeoutId);
                this._osdTimeoutId = null;
            }
            this._osdTimeoutId = GLib.timeout_add(GLib.PRIORITY_DEFAULT, 850, () => {
                if (this.osdBox) this.osdBox.visible = false;
                if (this.osdOverlay) this.osdOverlay.visible = false;
                this._osdTimeoutId = null;
                return GLib.SOURCE_REMOVE;
            });
        }
    }

    showThicknessOSD(thickness) {
        const text = typeof thickness === 'number' ? `Grosor: ${thickness}px` : String(thickness);
        this.showOSD(text);
    }

    setThickness(thickness) {
        const num = Math.round(Number(thickness));
        const clamped = isNaN(num) ? 44 : Math.max(24, Math.min(120, num));

        if (this.state?.value) {
            this.state.value.thickness = clamped;
        }

        const v = this.orientation.vertical;
        if (this.contentWidget) {
            if (typeof this.contentWidget.set_size_request === 'function') {
                this.contentWidget.set_size_request(v ? clamped : -1, v ? -1 : clamped);
            }
            if (typeof this.contentWidget.setCss === 'function') {
                this.contentWidget.setCss(v ? `min-width: ${clamped}px;` : `min-height: ${clamped}px;`);
            }
        }

        for (const entry of this._mountedModules.values()) {
            if (entry?.dockApps) {
                entry.dockApps.applyOrientation({
                    pos: this.state?.value?.pos || 'bottom',
                    fill: this.state?.value?.fill,
                    align: this.state?.value?.align,
                    v,
                    thickness: clamped,
                    orientation: this.orientation,
                });
            }
        }

        this.showOSD(`Grosor: ${clamped}px`);
        if (this.state?.value) {
            savePositions(this.id, this.state.value);
        }
        return clamped;
    }

    setGap(gap) {
        const num = Math.round(Number(gap));
        const clamped = isNaN(num) ? 0 : Math.max(0, Math.min(64, num));

        if (this.state?.value) {
            this.state.value.gap = clamped;
        }
        this.apply();
        this.showOSD(`Margen: ${clamped}px`);
        if (this.state?.value) {
            savePositions(this.id, this.state.value);
        }
        return clamped;
    }

    toggleFill() {
        if (!this.state?.value) return false;
        const nextFill = !(this.state.value.fill !== false);
        this.state.value.fill = nextFill;
        this.apply();
        this.showOSD(nextFill ? 'Modo: Borde Completo' : 'Modo: Cápsula Flotante');
        if (this.state?.value) {
            savePositions(this.id, this.state.value);
        }
        return nextFill;
    }

    apply() {
        const { pos = 'top', align = 'center', fill = true, gap = 0, thickness } = (this.state?.value || {});
        const v = orientationTable.isVertical(pos);
        const spec = this.orientation.resolve(this.id);

        this.window.anchor = orientationTable.getAnchors(pos, fill, align);
        this.window.margins = orientationTable.getMargins(pos, gap, fill);

        const isDocked = gap === 0 && fill;
        const prefix = this.stylePrefix || this.id;
        if (this.contentWidget?.toggleClassName) {
            this.contentWidget.toggleClassName(`${prefix}-docked`, isDocked);
            this.contentWidget.toggleClassName(`${prefix}-floating`, !isDocked);
            this.contentWidget.toggleClassName(`${prefix}-stretch`, fill);
            this.contentWidget.toggleClassName(`${prefix}-horizontal`, !v);
            this.contentWidget.toggleClassName(`${prefix}-vertical`, v);
            ['top', 'bottom', 'left', 'right'].forEach(p => {
                this.contentWidget.toggleClassName(`pos-${p}`, pos === p);
            });
        }

        ['top', 'bottom', 'left', 'right'].forEach(p => {
            this.window.toggleClassName(`${this.id}-pos-${p}`, pos === p);
        });

        if (this.stageBox) {
            this.stageBox.vertical = v;
        }

        if (this.overlay) {
            if ('hexpand' in this.overlay) this.overlay.hexpand = !v;
            if ('vexpand' in this.overlay) this.overlay.vexpand = v;
            if ('hpack' in this.overlay) {
                this.overlay.hpack = spec.stageHpack ?? (v ? 'fill' : (fill ? 'fill' : align));
            }
            if ('vpack' in this.overlay) {
                this.overlay.vpack = spec.stageVpack ?? (!v ? 'fill' : (fill ? 'fill' : align));
            }
        }

        if (this.contentWidget) {
            if ('vertical' in this.contentWidget) this.contentWidget.vertical = v;
            if ('hexpand' in this.contentWidget) this.contentWidget.hexpand = Boolean(spec.hexpand);
            if ('vexpand' in this.contentWidget) this.contentWidget.vexpand = Boolean(spec.vexpand);
            if ('hpack' in this.contentWidget) this.contentWidget.hpack = 'fill';
            if ('vpack' in this.contentWidget) this.contentWidget.vpack = 'fill';
        }

        if (this.modular && this.slotsCenterBox) {
            const mods = Array.isArray(this.state?.value?.modules) ? this.state.value.modules : [];
            const singleDock = mods.length === 1 && (mods[0]?.id === 'dockapps' || mods[0]?.id === 'barapps');
            this.slotsCenterBox.vertical = v;
            this.slotsCenterBox.hexpand = Boolean(spec.hexpand);
            this.slotsCenterBox.vexpand = Boolean(spec.vexpand);
            this.slotsCenterBox.hpack = 'fill';
            this.slotsCenterBox.vpack = 'fill';
            if (this.slotsCenterBox !== this.contentWidget && this.slotsCenterBox.toggleClassName) {
                this.slotsCenterBox.toggleClassName(`${prefix}-docked`, isDocked);
                this.slotsCenterBox.toggleClassName(`${prefix}-floating`, !isDocked);
                this.slotsCenterBox.toggleClassName(`${prefix}-stretch`, fill);
                this.slotsCenterBox.toggleClassName(`${prefix}-horizontal`, !v);
                this.slotsCenterBox.toggleClassName(`${prefix}-vertical`, v);
                ['top', 'bottom', 'left', 'right'].forEach(p => {
                    this.slotsCenterBox.toggleClassName(`pos-${p}`, pos === p);
                });
            }

            const slotSpacingAdd = v ? 'spacing-v-4' : 'spacing-h-4';
            const slotSpacingRm = v ? 'spacing-h-4' : 'spacing-v-4';
            for (const slotBox of [this.startSlotBox, this.centerSlotBox, this.endSlotBox]) {
                slotBox.vertical = v;
                slotBox.toggleClassName(slotSpacingAdd, true);
                slotBox.toggleClassName(slotSpacingRm, false);
            }
            this.startSlotBox.hpack = v ? 'center' : 'start';
            this.startSlotBox.vpack = v ? 'start' : 'center';
            this.centerSlotBox.hpack = (!v && fill && singleDock) ? align : 'center';
            this.centerSlotBox.vpack = (v && fill && singleDock) ? align : 'center';
            this.endSlotBox.hpack = v ? 'center' : 'end';
            this.endSlotBox.vpack = v ? 'end' : 'center';

            for (const entry of this._mountedModules.values()) {
                if (entry?.dockApps) {
                    entry.dockApps.applyOrientation({
                        pos,
                        fill,
                        align,
                        v,
                        thickness,
                        orientation: this.orientation,
                    });
                    entry.dockApps.update();
                }
            }
        }

        if (this.overlayContent) {
            this.overlayContent.vertical = v;
        }

        if (thickness && this.contentWidget) {
            const num = Math.round(Number(thickness));
            const clamped = isNaN(num) ? 44 : Math.max(24, Math.min(120, num));
            if (typeof this.contentWidget.set_size_request === 'function') {
                this.contentWidget.set_size_request(v ? clamped : -1, v ? -1 : clamped);
            }
            if (typeof this.contentWidget.setCss === 'function') {
                this.contentWidget.setCss(v ? `min-width: ${clamped}px;` : `min-height: ${clamped}px;`);
            }
        }

        if (this._lastVertical !== null && this._lastVertical !== v) {
            try {
                if (typeof this.window.set_size_request === 'function') {
                    this.window.set_size_request(-1, -1);
                }
                if (typeof this.window.resize === 'function') {
                    this.window.resize(1, 1);
                }
            } catch (_) {}
        }
        this._lastVertical = v;

        this.window.toggleClassName(`${this.id}-vertical`, v);
        this.window.toggleClassName(`${this.id}-horizontal`, !v);

        if (typeof this.onApply === 'function') {
            this.onApply(this, { pos, align, fill, gap, v, isDocked, thickness, spec, orientation: this.orientation });
        }

        this._lastInputRectKey = null;
        this._scheduleInputRegionUpdate();
    }

    setSlot(slot, widget) {
        if (!this.contentBox) return;
        if (slot === 'start') {
            this.startWidget = widget;
            this.contentBox.startWidget = widget;
        } else if (slot === 'center') {
            this.centerWidget = widget;
            this.contentBox.centerWidget = widget;
        } else if (slot === 'end') {
            this.endWidget = widget;
            this.contentBox.endWidget = widget;
        }
    }

    getWindow() {
        return this.window;
    }
}

export const Panel = Bar;
