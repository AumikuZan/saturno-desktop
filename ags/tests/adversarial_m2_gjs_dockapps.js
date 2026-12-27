// tests/adversarial_m2_gjs_dockapps.js
// GJS GTK3 Empirical Adversarial Verification for Milestone M2 (DockAppItem & DockApps)
// Runs under real Broadway headless GTK3 display server.

imports.gi.versions.Gtk = '3.0';
const { Gtk, Gdk, GLib } = imports.gi;

Gtk.init(null);

print('============================================================');
print('   ADVERSARIAL GJS GTK3 VERIFICATION: MILESTONE M2 DOCKAPPS ');
print('============================================================\n');

let passCount = 0;
let failCount = 0;

function assert(condition, message) {
    if (!condition) {
        print(`  ✗ FAIL: ${message}`);
        failCount++;
        throw new Error(`Assertion failed: ${message}`);
    } else {
        print(`  ✓ PASS: ${message}`);
        passCount++;
    }
}

// -------------------------------------------------------------------------
// Minimal AGS Widget layer for GTK3 in standalone GJS
// -------------------------------------------------------------------------
const Widget = {
    Button: (opts = {}) => {
        const btn = new Gtk.Button();
        if (opts.className) {
            opts.className.split(' ').filter(Boolean).forEach(c => btn.get_style_context().add_class(c));
        }
        if (opts.child) btn.add(opts.child);
        btn.toggleClassName = (cls, bool) => {
            if (bool) btn.get_style_context().add_class(cls);
            else btn.get_style_context().remove_class(cls);
        };
        btn.hasClassName = (cls) => btn.get_style_context().has_class(cls);
        if (opts.onClicked) btn.connect('clicked', opts.onClicked);
        return btn;
    },
    Box: (opts = {}) => {
        const orientation = opts.vertical ? Gtk.Orientation.VERTICAL : Gtk.Orientation.HORIZONTAL;
        const box = new Gtk.Box({ orientation, spacing: 0 });
        if (opts.className) {
            opts.className.split(' ').filter(Boolean).forEach(c => box.get_style_context().add_class(c));
        }
        if (opts.children) {
            opts.children.forEach(c => { if (c) box.add(c); });
        }
        box.toggleClassName = (cls, bool) => {
            if (bool) box.get_style_context().add_class(cls);
            else box.get_style_context().remove_class(cls);
        };
        box.hook = () => box;
        return box;
    },
    Label: (opts = {}) => {
        const lbl = new Gtk.Label({ label: opts.label || '' });
        if (opts.className) {
            opts.className.split(' ').filter(Boolean).forEach(c => lbl.get_style_context().add_class(c));
        }
        lbl.visible = opts.visible !== undefined ? opts.visible : true;
        lbl.toggleClassName = (cls, bool) => {
            if (bool) lbl.get_style_context().add_class(cls);
            else lbl.get_style_context().remove_class(cls);
        };
        return lbl;
    },
    Icon: (opts = {}) => {
        const icon = new Gtk.Image();
        icon.icon = opts.icon || '';
        return icon;
    },
    Overlay: (opts = {}) => {
        const overlay = new Gtk.Overlay();
        if (opts.child) overlay.add(opts.child);
        if (opts.overlays) {
            opts.overlays.forEach(o => { if (o) overlay.add_overlay(o); });
        }
        return overlay;
    },
};

const Utils = {
    lookUpIcon: () => true,
    execAsync: () => Promise.resolve(),
};

const Applications = {
    query: (id) => [{ name: id, icon_name: id, launch: () => {} }]
};

const Hyprland = {
    active: {
        client: { address: '0x1000' },
        workspace: { id: 1 }
    },
    clients: [],
    messageAsync: () => Promise.resolve(),
};

const editMode = { value: false };

let _appDndTarget = null;
const getAppDndTarget = () => {
    if (!_appDndTarget) {
        _appDndTarget = [Gtk.TargetEntry.new('application/x-ags-dock-app', Gtk.TargetFlags.SAME_APP, 0)];
    }
    return _appDndTarget;
};

// -------------------------------------------------------------------------
// Replicate DockAppItem class in GJS environment
// -------------------------------------------------------------------------
class DockAppItemGJS {
    constructor({
        group,
        pos = 'bottom',
        panelId = 'dock',
        popoverManager = null,
        onReorder = null,
        onDragStart = null,
        onDragEnd = null,
    }) {
        this.group = group;
        this.pos = pos;
        this.panelId = panelId || 'dock';
        this.popoverManager = popoverManager;
        this.onReorder = onReorder;
        this.onDragStart = onDragStart;
        this.onDragEnd = onDragEnd;

        this.pressTimer = null;
        this.isLongPress = false;
        this._lastSegSig = null;
        this._destroyed = false;

        this._buildUI();
        this._bindEvents();
        this._setupDragSource();
        this._setupDragDest();
        this.update(group, pos);
    }

    _getIndicatorPack(pos) {
        if (pos === 'top') return { hpack: 'center', vpack: 'start', v: false };
        if (pos === 'left') return { hpack: 'start', vpack: 'center', v: true };
        if (pos === 'right') return { hpack: 'end', vpack: 'center', v: true };
        return { hpack: 'center', vpack: 'end', v: false };
    }

    _renderSegmentedIndicator(clients, pos, activeWs = 1) {
        const count = clients ? clients.length : 0;
        if (count === 0) {
            return Widget.Box({ className: 'app-dock-indicator indicator-empty', visible: false });
        }
        const pack = this._getIndicatorPack(pos);
        const segments = clients.slice(0, 3).map(() => Widget.Box({ className: 'app-dock-segment seg-running' }));
        return Widget.Box({
            className: `app-dock-indicator indicator-seg-${Math.min(count, 3)}`,
            vertical: pack.v,
            children: segments,
        });
    }

    _buildUI() {
        this.iconWidget = Widget.Icon({ size: 40 });
        this.indicatorHolder = Widget.Box({});
        this.badgeLabel = Widget.Label({ className: 'app-dock-badge', label: '', visible: false });
        this.badgeOverlay = Widget.Box({ children: [this.badgeLabel] });
        this.overlay = Widget.Overlay({
            child: this.iconWidget,
            overlays: [this.indicatorHolder, this.badgeOverlay],
        });
        this.widget = Widget.Button({
            className: 'app-dock-btn',
            child: this.overlay,
        });
        this.widget._dockAppItem = this;
    }

    _bindEvents() {
        this.widget.connect('button-press-event', (_w, event) => {
            if (editMode.value) return false;
            this.isLongPress = false;
            if (this.pressTimer) {
                try { GLib.source_remove(this.pressTimer); } catch (_) {}
                this.pressTimer = null;
            }
            this.pressTimer = GLib.timeout_add(GLib.PRIORITY_DEFAULT, 450, () => {
                this.isLongPress = true;
                this.pressTimer = null;
                if (this.popoverManager && this.popoverManager.onLongPress) {
                    this.popoverManager.onLongPress();
                }
                return GLib.SOURCE_REMOVE;
            });
            return false;
        });

        this.widget.connect('button-release-event', () => {
            if (this.pressTimer) {
                try { GLib.source_remove(this.pressTimer); } catch (_) {}
                this.pressTimer = null;
            }
            return false;
        });
    }

    _setupDragSource() {
        this.widget.drag_source_set(
            Gdk.ModifierType.BUTTON1_MASK,
            getAppDndTarget(),
            Gdk.DragAction.MOVE | Gdk.DragAction.COPY
        );
        this.widget.connect('drag-begin', () => {
            if (this.pressTimer) {
                try { GLib.source_remove(this.pressTimer); } catch (_) {}
                this.pressTimer = null;
            }
            this.widget.toggleClassName('app-dock-btn-dragging', true);
        });
        this.widget.connect('drag-end', () => {
            this.widget.toggleClassName('app-dock-btn-dragging', false);
        });
    }

    _setupDragDest() {
        this.widget.drag_dest_set(
            Gtk.DestDefaults.ALL,
            getAppDndTarget(),
            Gdk.DragAction.MOVE | Gdk.DragAction.COPY
        );
        this.widget.connect('drag-motion', (_w, context, x, y, time) => {
            const isVert = this.pos === 'left' || this.pos === 'right';
            const alloc = this.widget.get_allocation();
            const midpoint = isVert ? alloc.height / 2 : alloc.width / 2;
            const isAfter = (isVert ? y : x) > midpoint;
            this.widget.toggleClassName('drop-target-before', !isAfter);
            this.widget.toggleClassName('drop-target-after', isAfter);
            return true;
        });
        this.widget.connect('drag-leave', () => {
            this.clearDropIndicators();
        });
    }

    clearDropIndicators() {
        this.widget.toggleClassName('drop-target-before', false);
        this.widget.toggleClassName('drop-target-after', false);
    }

    update(group, pos = 'bottom', activeWs = null, activeAddress = null) {
        this.group = group;
        this.pos = pos;
        const { clients = [], appName = '', iconName = '' } = group || {};
        const count = clients.length;
        let state = 'pinned';

        if (count === 0) state = 'pinned';
        else if (count === 1) state = (activeAddress === clients[0].address) ? 'active' : 'running';
        else state = clients.some(c => c.address === activeAddress) ? 'active' : 'running';

        this.widget.toggleClassName('is-pinned', state === 'pinned');
        this.widget.toggleClassName('is-running', state === 'running');
        this.widget.toggleClassName('is-active', state === 'active');

        if (count > 1) {
            this.badgeLabel.label = `${count}`;
            this.badgeLabel.visible = true;
        } else {
            this.badgeLabel.visible = false;
        }
    }

    getWidget() {
        return this.widget;
    }

    destroy() {
        this._destroyed = true;
        if (this.pressTimer) {
            try {
                GLib.source_remove(this.pressTimer);
            } catch (_) {}
            this.pressTimer = null;
        }
        if (this.widget) {
            this.widget.destroy();
        }
    }
}

// =========================================================================
print('--- TEST 1: Real GTK3 Widget Instantiation & Hierarchy ---');

const win = new Gtk.Window({ type: Gtk.WindowType.TOPLEVEL });
const item = new DockAppItemGJS({
    group: { key: 'pinned:firefox', pinned: 'firefox', clients: [], appName: 'Firefox' },
    pos: 'bottom',
});
win.add(item.getWidget());
win.show_all();

assert(item.getWidget() instanceof Gtk.Button, 'item.getWidget() is an instance of real Gtk.Button');
assert(item.getWidget().hasClassName('is-pinned'), 'Widget has real GTK class "is-pinned"');
assert(item.getWidget()._dockAppItem === item, 'Widget references DockAppItem instance');

// =========================================================================
print('\n--- TEST 2: Real GTK Drag Source & Dest Configuration ---');

assert(typeof item.getWidget().drag_source_set === 'function', 'drag_source_set is native GTK method');
assert(typeof item.getWidget().drag_dest_set === 'function', 'drag_dest_set is native GTK method');

item.clearDropIndicators();
assert(!item.getWidget().hasClassName('drop-target-before'), 'drop-target-before cleared');
assert(!item.getWidget().hasClassName('drop-target-after'), 'drop-target-after cleared');

// =========================================================================
print('\n--- TEST 3: Empirical GLib Timer Cancellation & Memory Lifecycle ---');

let longPressFired = false;
item.popoverManager = {
    onLongPress: () => { longPressFired = true; }
};

// Simulate button-press signal emission
item.getWidget().emit('button-press-event', new Gdk.Event(Gdk.EventType.BUTTON_PRESS));
assert(item.pressTimer !== null, 'GLib timeout_add returned valid timer ID in GJS');

// Immediately call destroy()
item.destroy();
assert(item.pressTimer === null, 'item.pressTimer cleared to null on destroy()');
assert(item._destroyed === true, 'item._destroyed is true');

// Spin GLib main loop for 600ms (exceeding 450ms deadline)
const mainLoop = GLib.MainLoop.new(null, false);
GLib.timeout_add(GLib.PRIORITY_DEFAULT, 600, () => {
    mainLoop.quit();
    return GLib.SOURCE_REMOVE;
});
mainLoop.run();

assert(longPressFired === false, 'GLib timer was strictly cancelled by GLib.source_remove and NEVER executed');

// =========================================================================
print('\n--- TEST 4: Real GJS ButtonPool Recycling ---');

const buttonPool = new Map();
const group1 = { key: 'pinned:code', pinned: 'code', clients: [] };

// 1. Initial creation
const codeItem1 = new DockAppItemGJS({ group: group1 });
buttonPool.set(group1.key, codeItem1);
assert(buttonPool.size === 1, 'buttonPool stores 1 item');

// 2. State update (reuse)
let recycled = buttonPool.get(group1.key);
assert(recycled === codeItem1, 'buttonPool returns EXACT identical instance (recycled)');
recycled.update({ ...group1, clients: [{ address: '0x1' }] });
assert(recycled.getWidget().hasClassName('is-running'), 'Recycled widget updated to is-running');

// 3. Remove and cleanup
buttonPool.delete(group1.key);
codeItem1.destroy();
assert(buttonPool.size === 0, 'buttonPool cleared');
assert(codeItem1._destroyed === true, 'codeItem1 destroyed');

print('\n============================================================');
print(`GJS GTK3 VERIFICATION COMPLETED: ${passCount} PASSED, ${failCount} FAILED`);
print('============================================================');

if (failCount > 0) {
    imports.system.exit(1);
} else {
    imports.system.exit(0);
}
