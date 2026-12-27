#!/usr/bin/env node
/**
 * tests/adversarial_m2_node_dockapps.js
 * Empirical Adversarial Stress Test Suite for Milestone M2:
 * DockAppItem OOP Architecture, Lifecycle, State Transitions, Resource Cleanup, and ButtonPool Recycling.
 */

import fs from 'node:fs';
import path from 'node:path';
import assert from 'node:assert';

console.log('============================================================');
console.log('   EMPIRICAL ADVERSARIAL STRESS TEST: MILESTONE M2 DOCKAPPS  ');
console.log('============================================================\n');

let passCount = 0;
let failCount = 0;

function runTest(name, fn) {
    try {
        fn();
        console.log(`  ✓ PASS: ${name}`);
        passCount++;
    } catch (err) {
        console.error(`  ✗ FAIL: ${name}`);
        console.error(`    ↳ ${err.message}`);
        if (err.stack) console.error(err.stack.split('\n').slice(1, 4).join('\n'));
        failCount++;
    }
}

// -------------------------------------------------------------------------
// Setup High-Fidelity Mock Environment for AGS / GTK / GLib
// -------------------------------------------------------------------------
class MockStyleContext {
    constructor() {
        this.classes = new Set();
    }
    add_class(cls) { this.classes.add(cls); }
    remove_class(cls) { this.classes.delete(cls); }
    has_class(cls) { return this.classes.has(cls); }
}

class MockGtkWidget {
    constructor(className = '') {
        this.className = className;
        this.classes = new Set(className ? className.split(' ').filter(Boolean) : []);
        this.visible = true;
        this.children = [];
        this.parent = null;
        this.signals = new Map();
        this._destroyed = false;
        this.allocation = { width: 44, height: 44 };
    }

    toggleClassName(cls, val) {
        if (val) this.classes.add(cls);
        else this.classes.delete(cls);
        this.className = Array.from(this.classes).join(' ');
    }

    hasClassName(cls) {
        return this.classes.has(cls);
    }

    hook(service, cb, signal) {
        this._hooks = this._hooks || [];
        this._hooks.push({ service, cb, signal });
        return this;
    }

    connect(signal, cb) {
        if (!this.signals.has(signal)) this.signals.set(signal, []);
        this.signals.get(signal).push(cb);
        return { signal, cb };
    }

    emit(signal, ...args) {
        if (this._destroyed) return;
        const cbs = this.signals.get(signal) || [];
        for (const cb of cbs) {
            cb(this, ...args);
        }
    }

    drag_source_set(mask, targets, actions) {
        this._dragSource = { mask, targets, actions };
    }

    drag_source_set_icon_name(name) {
        this._dragIconName = name;
    }

    drag_dest_set(defaults, targets, actions) {
        this._dragDest = { defaults, targets, actions };
    }

    get_allocation() {
        return this.allocation;
    }

    get_parent() {
        return this.parent;
    }

    get_children() {
        return [...this.children];
    }

    destroy() {
        this._destroyed = true;
        this.signals.clear();
        for (const child of this.children) {
            if (child.destroy) child.destroy();
        }
        this.children = [];
    }
}

class MockButton extends MockGtkWidget {
    constructor(opts = {}) {
        super(opts.className || 'app-dock-btn');
        this.child = opts.child || null;
        this.tooltipText = '';
        this.onClicked = opts.onClicked;
        this.onSecondaryClick = opts.onSecondaryClick;
        this.onMiddleClick = opts.onMiddleClick;
    }
}

class MockBox extends MockGtkWidget {
    constructor(opts = {}) {
        super(opts.className || '');
        this.vertical = Boolean(opts.vertical);
        this.hpack = opts.hpack || 'start';
        this.vpack = opts.vpack || 'start';
        this.children = opts.children || [];
        for (const c of this.children) {
            if (c) c.parent = this;
        }
    }
}

class MockLabel extends MockGtkWidget {
    constructor(opts = {}) {
        super(opts.className || '');
        this.label = opts.label || '';
        this.visible = opts.visible !== undefined ? opts.visible : true;
    }
}

class MockIcon extends MockGtkWidget {
    constructor(opts = {}) {
        super(opts.className || '');
        this.icon = opts.icon || '';
        this.size = opts.size || 24;
    }
}

class MockOverlay extends MockGtkWidget {
    constructor(opts = {}) {
        super(opts.className || '');
        this.child = opts.child || null;
        this.overlays = opts.overlays || [];
        if (this.child) this.child.parent = this;
        for (const o of this.overlays) {
            if (o) o.parent = this;
        }
    }
}

class MockScrollable extends MockGtkWidget {
    constructor(opts = {}) {
        super(opts.className || '');
        this.child = opts.child || null;
        this.hscroll = opts.hscroll || 'automatic';
        this.vscroll = opts.vscroll || 'never';
        if (opts.setup) opts.setup(this);
    }
    set_kinetic_scrolling() {}
    set_overlay_scrolling() {}
}

const mockGLibSources = new Map();
let nextSourceId = 1;

const mockGLib = {
    PRIORITY_DEFAULT: 0,
    SOURCE_REMOVE: false,
    SOURCE_CONTINUE: true,
    timeout_add(priority, intervalMs, cb) {
        const id = nextSourceId++;
        const timerObj = {
            id,
            intervalMs,
            cb,
            cancelled: false,
            executed: false,
        };
        mockGLibSources.set(id, timerObj);
        return id;
    },
    source_remove(id) {
        if (!id) return false;
        const s = mockGLibSources.get(id);
        if (s) {
            s.cancelled = true;
            mockGLibSources.delete(id);
            return true;
        }
        return false;
    },
    _advanceTime(ms) {
        for (const [id, s] of Array.from(mockGLibSources.entries())) {
            if (!s.cancelled && !s.executed) {
                s.executed = true;
                mockGLibSources.delete(id);
                s.cb();
            }
        }
    },
    _getActiveCount() {
        return mockGLibSources.size;
    }
};

const mockGtk = {
    TargetEntry: {
        new: (mime, flags, id) => ({ mime, flags, id })
    },
    TargetFlags: { SAME_APP: 0 },
    DestDefaults: { ALL: 7 },
    drag_finish: (ctx, success, del, time) => { ctx._finished = success; }
};

const mockGdk = {
    ModifierType: { BUTTON1_MASK: 1 << 8 },
    DragAction: { MOVE: 1, COPY: 2 },
    drag_status: (ctx, action, time) => { ctx._status = action; }
};

const mockWidget = {
    Button: (opts) => new MockButton(opts),
    Box: (opts) => new MockBox(opts),
    Label: (opts) => new MockLabel(opts),
    Icon: (opts) => new MockIcon(opts),
    Overlay: (opts) => new MockOverlay(opts),
    Scrollable: (opts) => new MockScrollable(opts),
};

const mockUtils = {
    lookUpIcon: (name) => name && name !== 'missing-icon',
    execAsync: () => Promise.resolve(),
};

const mockApplications = {
    query: (id) => [{ name: id.toUpperCase(), icon_name: id, launch: () => {} }]
};

const mockHyprland = {
    active: {
        client: { address: '0x1000' },
        workspace: { id: 1 }
    },
    clients: [],
    messageAsync: () => Promise.resolve(),
};

const mockWindowUtils = {
    clientOriginWs: new Map(),
    updateClientOrigins: () => {},
    isClientMinimized: (c) => Boolean(c?.workspace?.name?.startsWith('special:minimized') || c?.workspace?.id === -98),
    isClientStashed: (c) => Boolean(c?.workspace?.name?.startsWith('special:stash')),
    getClientWorkspaceId: (c) => c?.workspace?.id || 1,
    restoreClient: () => Promise.resolve(),
    stashClient: () => {},
    toggleClient: () => {},
    getClientIcon: (c) => c?.class || 'application-x-executable',
};

const mockPositions = {
    savePositions: (panelId, state) => { mockPositions._lastSaved = { panelId, state }; },
    _lastSaved: null,
};

const mockRegistry = {
    panels: new Map(),
    get: (id) => mockRegistry.panels.get(id),
    register: (id, p) => mockRegistry.panels.set(id, p),
    transferApp: (appId, src, tgt, idx = -1) => true,
};

// -------------------------------------------------------------------------
// Load and Instantiate DockAppItem & DockApps from Source
// -------------------------------------------------------------------------
const dockappsPath = path.resolve('modules/bar/dock/dockapps.js');
assert.ok(fs.existsSync(dockappsPath), 'modules/bar/dock/dockapps.js must exist');
let dockappsSource = fs.readFileSync(dockappsPath, 'utf-8');

// Strip static import / export statements to inject mock dependencies cleanly in Node
dockappsSource = dockappsSource
    .replace(/const\s+\{\s*GLib,\s*Gtk,\s*Gdk\s*\}\s*=\s*imports\.gi;/, '')
    .replace(/import\s+Widget\s+from\s+[^;]+;/, '')
    .replace(/import\s+\*\s+as\s+Utils\s+from\s+[^;]+;/, '')
    .replace(/import\s+Applications\s+from\s+[^;]+;/, '')
    .replace(/import\s+Hyprland\s+from\s+[^;]+;/, '')
    .replace(/import\s+\{\s*editMode\s*\}\s+from\s+[^;]+;/, '')
    .replace(/import\s+\{\s*savePositions\s*\}\s+from\s+[^;]+;/, '')
    .replace(/import\s+\{\s*registry\s*\}\s+from\s+[^;]+;/, '')
    .replace(/import\s+\{[\s\S]*?\}\s+from\s+['"]\.\.\/windowutils\.js['"];/, '')
    .replace(/export\s+const\s+/g, 'const ')
    .replace(/export\s+class\s+/g, 'class ');

const factory = new Function(
    'GLib', 'Gtk', 'Gdk', 'Widget', 'Utils', 'Applications', 'Hyprland',
    'editMode', 'savePositions', 'registry', 'windowUtils',
    `
    const {
        clientOriginWs, updateClientOrigins, isClientMinimized,
        isClientStashed, getClientWorkspaceId, restoreClient,
        stashClient, toggleClient, getClientIcon
    } = windowUtils;

    ${dockappsSource}

    return {
        DockAppItem,
        AppItemWidget,
        DockApps,
        getAppDndTarget,
        resolvePinnedApp,
        matchesPinned,
        PINNED_APPS
    };
    `
);

const {
    DockAppItem,
    AppItemWidget,
    DockApps,
    getAppDndTarget,
    resolvePinnedApp,
    matchesPinned,
    PINNED_APPS
} = factory(
    mockGLib, mockGtk, mockGdk, mockWidget, mockUtils, mockApplications, mockHyprland,
    { value: false }, mockPositions.savePositions, mockRegistry, mockWindowUtils
);

// =========================================================================
console.log('--- SECTION 1: Class & Method Contract Verification ---');

runTest('CONTRACT 1.1: DockAppItem and AppItemWidget prototype and class identity', () => {
    assert.strictEqual(typeof DockAppItem, 'function', 'DockAppItem must be a constructor');
    assert.strictEqual(AppItemWidget, DockAppItem, 'AppItemWidget must be an alias of DockAppItem');
});

runTest('CONTRACT 1.2: Mandatory prototype methods exist on DockAppItem.prototype', () => {
    const proto = DockAppItem.prototype;
    const requiredMethods = [
        'getWidget',
        'update',
        'destroy',
        '_setupDragSource',
        '_setupDragDest',
        '_buildUI',
        '_bindEvents',
        'clearDropIndicators',
        'handlePrimaryClick',
        'handleSecondaryClick',
        'handleMiddleClick',
        'launchNew',
    ];
    for (const m of requiredMethods) {
        assert.strictEqual(typeof proto[m], 'function', `DockAppItem.prototype.${m} must be a function`);
    }
});

runTest('CONTRACT 1.3: Instantiation with standard parameters builds intact UI hierarchy', () => {
    const group = {
        key: 'pinned:firefox',
        pinned: { id: 'firefox', name: 'Firefox', fallback: 'firefox', match: ['firefox'] },
        clients: [],
        iconName: 'firefox',
        appName: 'Firefox',
    };
    const item = new DockAppItem({ group, pos: 'bottom', panelId: 'dock' });
    const widget = item.getWidget();

    assert.ok(widget instanceof MockButton, 'getWidget must return a Button instance');
    assert.strictEqual(widget._dockAppItem, item, 'Widget must reference _dockAppItem');
    assert.strictEqual(widget._iconWidget, item.iconWidget, 'Widget must reference _iconWidget');
    assert.strictEqual(widget._indicatorHolder, item.indicatorHolder, 'Widget must reference _indicatorHolder');
    assert.strictEqual(widget._badgeLabel, item.badgeLabel, 'Widget must reference _badgeLabel');
    assert.strictEqual(widget._group, group, 'Widget must reference _group');

    // Drag source & dest configured
    assert.ok(widget._dragSource, 'drag_source_set must be called');
    assert.ok(widget._dragDest, 'drag_dest_set must be called');
    item.destroy();
});

runTest('CONTRACT 1.4: Instantiation with empty/default options does not crash', () => {
    const item = new DockAppItem({});
    assert.ok(item.getWidget(), 'getWidget returns widget even with empty options');
    assert.strictEqual(item.pos, 'bottom');
    assert.strictEqual(item.panelId, 'dock');
    item.destroy();
});

runTest('CONTRACT 1.5: Verify modules/bar/appdock.js exports DockAppItem and reorderApp', () => {
    const appdockPath = path.resolve('modules/bar/appdock.js');
    const content = fs.readFileSync(appdockPath, 'utf-8');
    assert.ok(content.includes('export { DockApps, DockAppItem, AppItemWidget }'), 'appdock.js must re-export DockAppItem');
    assert.ok(content.includes('reorderApp(appId, targetIndex)'), 'appdock.js must implement reorderApp');
    assert.ok(content.includes('globalThis.dockReorder'), 'appdock.js must export globalThis.dockReorder');
});

// =========================================================================
console.log('\n--- SECTION 2: Lifecycle & State Transitions Stress Test ---');

runTest('LIFECYCLE 2.1: State sequence pinned -> running -> active -> minimized', () => {
    const group = {
        key: 'pinned:firefox',
        pinned: { id: 'firefox', name: 'Firefox' },
        clients: [],
        iconName: 'firefox',
        appName: 'Firefox',
    };
    const item = new DockAppItem({ group, pos: 'bottom' });
    const widget = item.getWidget();

    // 1. Pinned (0 clients)
    assert.strictEqual(widget.hasClassName('is-pinned'), true);
    assert.strictEqual(widget.hasClassName('is-running'), false);
    assert.strictEqual(widget.hasClassName('is-active'), false);
    assert.strictEqual(widget.hasClassName('is-minimized'), false);
    assert.strictEqual(widget.tooltipText, 'Firefox');
    assert.strictEqual(item.badgeLabel.visible, false);

    // 2. Running (1 client, inactive)
    const client1 = { address: '0x100', class: 'firefox', workspace: { id: 1 } };
    group.clients = [client1];
    item.update(group, 'bottom', 1, '0x999');
    assert.strictEqual(widget.hasClassName('is-pinned'), false);
    assert.strictEqual(widget.hasClassName('is-running'), true);
    assert.strictEqual(widget.hasClassName('is-active'), false);
    assert.strictEqual(widget.hasClassName('is-minimized'), false);
    assert.strictEqual(item.badgeLabel.visible, false);

    // 3. Active (1 client, activeAddress matches)
    item.update(group, 'bottom', 1, '0x100');
    assert.strictEqual(widget.hasClassName('is-pinned'), false);
    assert.strictEqual(widget.hasClassName('is-running'), false);
    assert.strictEqual(widget.hasClassName('is-active'), true);
    assert.strictEqual(widget.hasClassName('is-minimized'), false);

    // 4. Minimized (1 client, special:minimized)
    const clientMin = { address: '0x100', class: 'firefox', workspace: { name: 'special:minimized', id: -98 } };
    group.clients = [clientMin];
    item.update(group, 'bottom', 1, '0x999');
    assert.strictEqual(widget.hasClassName('is-pinned'), false);
    assert.strictEqual(widget.hasClassName('is-running'), false);
    assert.strictEqual(widget.hasClassName('is-active'), false);
    assert.strictEqual(widget.hasClassName('is-minimized'), true);

    item.destroy();
});

runTest('LIFECYCLE 2.2: Multi-window badges and scale down', () => {
    const group = {
        key: 'pinned:firefox',
        pinned: { id: 'firefox', name: 'Firefox' },
        clients: [],
        iconName: 'firefox',
        appName: 'Firefox',
    };
    const item = new DockAppItem({ group, pos: 'bottom' });

    // 3 clients -> badge shows '3', visible=true
    group.clients = [
        { address: '0x101', class: 'firefox', workspace: { id: 1 } },
        { address: '0x102', class: 'firefox', workspace: { id: 1 } },
        { address: '0x103', class: 'firefox', workspace: { id: 1 } },
    ];
    item.update(group, 'bottom', 1, '0x102'); // 1 client active
    assert.strictEqual(item.badgeLabel.visible, true);
    assert.strictEqual(item.badgeLabel.label, '3');
    assert.strictEqual(item.widget.hasClassName('is-active'), true);

    // Scale down to 2 clients -> badge shows '2'
    group.clients = [
        { address: '0x101', class: 'firefox', workspace: { id: 1 } },
        { address: '0x102', class: 'firefox', workspace: { id: 1 } },
    ];
    item.update(group, 'bottom', 1, '0x999'); // none active
    assert.strictEqual(item.badgeLabel.visible, true);
    assert.strictEqual(item.badgeLabel.label, '2');
    assert.strictEqual(item.widget.hasClassName('is-running'), true);

    // Scale down to 1 client -> badge hides
    group.clients = [{ address: '0x101', class: 'firefox', workspace: { id: 1 } }];
    item.update(group, 'bottom', 1, '0x999');
    assert.strictEqual(item.badgeLabel.visible, false);

    // Close all clients -> returns to pinned
    group.clients = [];
    item.update(group, 'bottom', 1, '0x999');
    assert.strictEqual(item.badgeLabel.visible, false);
    assert.strictEqual(item.widget.hasClassName('is-pinned'), true);

    item.destroy();
});

runTest('LIFECYCLE 2.3: Fuzzing 10,000 rapid state transitions without NaN or undefined', () => {
    const group = {
        key: 'pinned:code',
        pinned: { id: 'code', name: 'Visual Studio Code' },
        clients: [],
        iconName: 'code',
        appName: 'Visual Studio Code',
    };
    const item = new DockAppItem({ group, pos: 'bottom' });
    const positions = ['top', 'bottom', 'left', 'right'];

    for (let i = 0; i < 10000; i++) {
        const clientCount = i % 8; // 0 to 7 windows
        const clients = [];
        for (let c = 0; c < clientCount; c++) {
            clients.push({
                address: `0x${i}_${c}`,
                class: 'code',
                workspace: {
                    id: (c % 2 === 0) ? 1 : 2,
                    name: (c === 0 && i % 3 === 0) ? 'special:minimized' : '1',
                }
            });
        }
        group.clients = clients;
        const activeWs = (i % 2) + 1;
        const activeAddr = (i % 4 === 0 && clients.length > 0) ? clients[0].address : '0x9999';
        const pos = positions[i % 4];

        item.update(group, pos, activeWs, activeAddr);

        // Strict invariant assertions
        assert.ok(!item.badgeLabel.label.includes('NaN'), `Badge label must not contain NaN at step ${i}`);
        assert.ok(!item.badgeLabel.label.includes('undefined'), `Badge label must not contain undefined at step ${i}`);
        assert.ok(!item.widget.tooltipText.includes('NaN'), `Tooltip must not contain NaN at step ${i}`);
        assert.ok(!item.widget.tooltipText.includes('undefined'), `Tooltip must not contain undefined at step ${i}`);
        assert.ok(!item.widget.className.includes('undefined'), `ClassName must not contain undefined at step ${i}`);

        if (clientCount > 1) {
            assert.strictEqual(item.badgeLabel.visible, true);
            assert.strictEqual(item.badgeLabel.label, String(clientCount));
        } else {
            assert.strictEqual(item.badgeLabel.visible, false);
        }
    }
    item.destroy();
});

// =========================================================================
console.log('\n--- SECTION 3: Resource Cleanup & Timer Invariants ---');

runTest('CLEANUP 3.1: Button press triggers 450ms long-press timer', () => {
    const item = new DockAppItem({ group: { key: 'pinned:kitty', pinned: 'kitty' } });
    const btn = item.getWidget();

    btn.emit('button-press-event', { get_button: () => [true, 1] });
    assert.ok(item.pressTimer !== null, 'pressTimer must be non-null after button-press');
    assert.strictEqual(mockGLib._getActiveCount(), 1, 'GLib must track active timer');
    item.destroy();
});

runTest('CLEANUP 3.2: destroy() cancels active timer immediately without leak', () => {
    const item = new DockAppItem({ group: { key: 'pinned:kitty', pinned: 'kitty' } });
    const btn = item.getWidget();

    btn.emit('button-press-event', { get_button: () => [true, 1] });
    assert.ok(item.pressTimer !== null);

    // Call destroy before timer expires
    item.destroy();
    assert.strictEqual(item.pressTimer, null, 'pressTimer must be null after destroy');
    assert.strictEqual(item._destroyed, true, 'item must be marked destroyed');
    assert.strictEqual(mockGLib._getActiveCount(), 0, 'GLib timer source must be removed');

    // Advance time - verify callback NEVER runs
    mockGLib._advanceTime(500);
    assert.strictEqual(item.isLongPress, false, 'Cancelled timer callback must never fire');
});

runTest('CLEANUP 3.3: button-release cancels pending long-press timer', () => {
    const item = new DockAppItem({ group: { key: 'pinned:kitty', pinned: 'kitty' } });
    const btn = item.getWidget();

    btn.emit('button-press-event', { get_button: () => [true, 1] });
    assert.ok(item.pressTimer !== null);

    btn.emit('button-release-event');
    assert.strictEqual(item.pressTimer, null, 'pressTimer must be cleared on release');
    assert.strictEqual(mockGLib._getActiveCount(), 0);
    item.destroy();
});

runTest('CLEANUP 3.4: drag-begin cancels pending long-press timer and adds dragging class', () => {
    const item = new DockAppItem({ group: { key: 'pinned:kitty', pinned: 'kitty' } });
    const btn = item.getWidget();

    btn.emit('button-press-event', { get_button: () => [true, 1] });
    assert.ok(item.pressTimer !== null);

    btn.emit('drag-begin');
    assert.strictEqual(item.pressTimer, null, 'pressTimer must be cleared on drag-begin');
    assert.strictEqual(btn.hasClassName('app-dock-btn-dragging'), true);

    btn.emit('drag-end');
    assert.strictEqual(btn.hasClassName('app-dock-btn-dragging'), false);
    item.destroy();
});

runTest('CLEANUP 3.5: Multiple calls to destroy() are idempotent and safe', () => {
    const item = new DockAppItem({ group: { key: 'pinned:kitty', pinned: 'kitty' } });
    item.destroy();
    assert.doesNotThrow(() => {
        item.destroy();
        item.destroy();
    }, 'destroy() must be safe to call repeatedly');
});

// =========================================================================
console.log('\n--- SECTION 4: Button Pool Recycling in DockApps ---');

runTest('POOL 4.1: DockApps initializes buttonPool Map and stores DockAppItem instances', () => {
    const state = { value: { pinned: ['firefox', 'code', 'kitty'], pos: 'bottom' } };
    mockHyprland.clients = [];
    const dockApps = new DockApps(0, null, state, 'dock');

    assert.ok(dockApps.buttonPool instanceof Map, 'buttonPool must be an instance of Map');
    assert.strictEqual(dockApps.buttonPool.size, 3, 'buttonPool should contain 3 pinned items');

    const itemFirefox = dockApps.buttonPool.get('pinned:firefox');
    assert.ok(itemFirefox instanceof DockAppItem, 'buttonPool values must be DockAppItem instances');
    assert.strictEqual(itemFirefox.group.pinned.id, 'firefox');
});

runTest('POOL 4.2: App state update reuses existing DockAppItem instance (identity preservation)', () => {
    const state = { value: { pinned: ['firefox', 'code'], pos: 'bottom' } };
    mockHyprland.clients = [];
    const dockApps = new DockApps(0, null, state, 'dock');

    const originalFirefoxItem = dockApps.buttonPool.get('pinned:firefox');
    const originalCodeItem = dockApps.buttonPool.get('pinned:code');

    // Simulate window opened for firefox
    mockHyprland.clients = [
        { pid: 100, class: 'firefox', address: '0xfa1', workspace: { id: 1 } }
    ];
    mockHyprland.active.client = mockHyprland.clients[0];

    // Trigger DockApps update
    dockApps.update();

    const currentFirefoxItem = dockApps.buttonPool.get('pinned:firefox');
    const currentCodeItem = dockApps.buttonPool.get('pinned:code');

    assert.strictEqual(currentFirefoxItem, originalFirefoxItem, 'Firefox DockAppItem MUST be reused (reference equality ===)');
    assert.strictEqual(currentCodeItem, originalCodeItem, 'Code DockAppItem MUST be reused (reference equality ===)');
    assert.strictEqual(currentFirefoxItem.widget.hasClassName('is-active'), true, 'Firefox widget updated to active');
});

runTest('POOL 4.3: Unpinned running app is added to pool and destroyed when closed', () => {
    const state = { value: { pinned: ['firefox'], pos: 'bottom' } };
    mockHyprland.clients = [];
    const dockApps = new DockApps(0, null, state, 'dock');
    assert.strictEqual(dockApps.buttonPool.size, 1);

    // Open unpinned app 'gimp'
    mockHyprland.clients = [
        { pid: 200, class: 'gimp', address: '0xg1', workspace: { id: 1 } }
    ];
    dockApps.update();
    assert.strictEqual(dockApps.buttonPool.size, 2);
    const gimpItem = dockApps.buttonPool.get('app:gimp');
    assert.ok(gimpItem instanceof DockAppItem, 'Gimp item must be created');
    assert.strictEqual(gimpItem._destroyed, false);

    // Close 'gimp'
    mockHyprland.clients = [];
    dockApps.update();
    assert.strictEqual(dockApps.buttonPool.size, 1, 'Pool size must return to 1 after gimp closed');
    assert.strictEqual(dockApps.buttonPool.has('app:gimp'), false, 'Gimp item must be removed from pool');
    assert.strictEqual(gimpItem._destroyed, true, 'Gimp item destroy() must have been called');
});

runTest('POOL 4.4: 500 churning update cycles with random client flux', () => {
    const state = { value: { pinned: ['firefox', 'code', 'kitty'], pos: 'bottom' } };
    const dockApps = new DockApps(0, null, state, 'dock');

    for (let step = 0; step < 500; step++) {
        const clientCount = step % 6;
        const clients = [];
        for (let c = 0; c < clientCount; c++) {
            clients.push({
                pid: 1000 + c,
                class: (c % 2 === 0) ? 'firefox' : `unpinned_app_${c}`,
                address: `0xflux_${step}_${c}`,
                workspace: { id: 1 },
            });
        }
        mockHyprland.clients = clients;
        dockApps.update();

        // Calculate expected active keys
        const expectedKeys = new Set(['pinned:firefox', 'pinned:code', 'pinned:kitty']);
        for (const c of clients) {
            if (c.class !== 'firefox') {
                expectedKeys.add(`app:${c.class}`);
            }
        }

        assert.strictEqual(dockApps.buttonPool.size, expectedKeys.size, `Pool size must match expected active keys at step ${step}`);
        for (const key of expectedKeys) {
            assert.ok(dockApps.buttonPool.has(key), `Pool must contain key ${key} at step ${step}`);
        }
    }
});

// =========================================================================
console.log('\n--- SECTION 5: Direct Drag-and-Drop & Reordering Algorithm ---');

runTest('DND 5.1: reorderApp shifts forward cleanly and persists', () => {
    const state = { value: { pinned: ['firefox', 'code', 'kitty', 'dolphin'] } };
    const dockApps = new DockApps(0, null, state, 'dock');

    // Move 'firefox' (index 0) to index 2 (after 'code')
    const ok = dockApps.reorderApp('firefox', 2);
    assert.strictEqual(ok, true);
    assert.deepStrictEqual(dockApps.state.value.pinned, ['code', 'firefox', 'kitty', 'dolphin']);
    assert.deepStrictEqual(mockPositions._lastSaved.state.pinned, ['code', 'firefox', 'kitty', 'dolphin']);
});

runTest('DND 5.2: reorderApp shifts backward cleanly and persists', () => {
    const state = { value: { pinned: ['firefox', 'code', 'kitty', 'dolphin'] } };
    const dockApps = new DockApps(0, null, state, 'dock');

    // Move 'dolphin' (index 3) to index 1 (before 'code')
    const ok = dockApps.reorderApp('dolphin', 1);
    assert.strictEqual(ok, true);
    assert.deepStrictEqual(dockApps.state.value.pinned, ['firefox', 'dolphin', 'code', 'kitty']);
});

runTest('DND 5.3: Dragging unpinned app pins it at insertion index', () => {
    const state = { value: { pinned: ['firefox', 'code', 'kitty'] } };
    const dockApps = new DockApps(0, null, state, 'dock');

    // Drag unpinned 'gedit' to index 1
    const ok = dockApps.reorderApp('gedit', 1);
    assert.strictEqual(ok, true);
    assert.deepStrictEqual(dockApps.state.value.pinned, ['firefox', 'gedit', 'code', 'kitty']);
});

runTest('DND 5.4: Boundary handling on targetIndex (0, > length, and negative default)', () => {
    const state = { value: { pinned: ['firefox', 'code', 'kitty'] } };
    const dockApps = new DockApps(0, null, state, 'dock');

    // targetIndex = 0 (move to head)
    dockApps.reorderApp('kitty', 0);
    assert.deepStrictEqual(dockApps.state.value.pinned, ['kitty', 'firefox', 'code']);

    // targetIndex = 999 (clamp to end)
    dockApps.reorderApp('kitty', 999);
    assert.deepStrictEqual(dockApps.state.value.pinned, ['firefox', 'code', 'kitty']);

    // negative targetIndex (defaults to end append per contract)
    dockApps.reorderApp('code', -1);
    assert.deepStrictEqual(dockApps.state.value.pinned, ['firefox', 'kitty', 'code']);
});

runTest('DND 5.5: Slot midpoint indicator calculation and clearDropIndicators', () => {
    const itemHoriz = new DockAppItem({ group: { key: 'pinned:firefox', pinned: 'firefox' }, pos: 'bottom' });
    const btn = itemHoriz.getWidget();
    btn.allocation = { width: 100, height: 44 };

    // Move before midpoint (x = 30 < 50)
    btn.emit('drag-motion', {}, 30, 20, 0);
    assert.strictEqual(btn.hasClassName('drop-target-before'), true);
    assert.strictEqual(btn.hasClassName('drop-target-after'), false);

    // Move after midpoint (x = 70 > 50)
    btn.emit('drag-motion', {}, 70, 20, 0);
    assert.strictEqual(btn.hasClassName('drop-target-before'), false);
    assert.strictEqual(btn.hasClassName('drop-target-after'), true);

    // Clear indicators
    itemHoriz.clearDropIndicators();
    assert.strictEqual(btn.hasClassName('drop-target-before'), false);
    assert.strictEqual(btn.hasClassName('drop-target-after'), false);

    itemHoriz.destroy();

    // Vertical dock (pos = 'left')
    const itemVert = new DockAppItem({ group: { key: 'pinned:firefox', pinned: 'firefox' }, pos: 'left' });
    const btnV = itemVert.getWidget();
    btnV.allocation = { width: 44, height: 100 };

    btnV.emit('drag-motion', {}, 20, 30, 0); // y = 30 < 50
    assert.strictEqual(btnV.hasClassName('drop-target-before'), true);

    btnV.emit('drag-motion', {}, 20, 80, 0); // y = 80 > 50
    assert.strictEqual(btnV.hasClassName('drop-target-after'), true);

    itemVert.destroy();
});

// =========================================================================
console.log('\n============================================================');
console.log(`TEST RESULTS: ${passCount} PASSED, ${failCount} FAILED`);
console.log('============================================================');

if (failCount > 0) {
    process.exit(1);
} else {
    process.exit(0);
}
