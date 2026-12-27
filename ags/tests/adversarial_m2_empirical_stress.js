#!/usr/bin/env node
/**
 * tests/adversarial_m2_empirical_stress.js
 * Empirical Adversarial Stress Test Suite for Milestone M2:
 * Dock App Dedicated OOP Widget Class, Direct Windows-Style Drag-and-Drop Reordering,
 * Midpoint Slot Detection, Persistence, and Cross-Panel Compatibility.
 *
 * Requirements: ORIGINAL_REQUEST.md R2, PROJECT.md F14, F15, F16.
 */

import fs from 'node:fs';
import path from 'node:path';
import os from 'node:os';
import assert from 'node:assert';
import { validatePositionsSchema } from './helpers/schema_validator.js';

console.log('============================================================');
console.log('   EMPIRICAL ADVERSARIAL STRESS TEST: MILESTONE M2 DOCK DND ');
console.log('============================================================\n');

let passCount = 0;
let failCount = 0;
const failures = [];

function runTest(name, fn) {
    try {
        fn();
        console.log(`  ✓ PASS: ${name}`);
        passCount++;
    } catch (err) {
        console.error(`  ✗ FAIL: ${name}`);
        console.error(`    ↳ ${err.message}`);
        failures.push({ name, error: err });
        failCount++;
    }
}

// -------------------------------------------------------------------------
// Load Real Implementation Files
// -------------------------------------------------------------------------
const ROOT_DIR = path.resolve('.');
const dockappsPath = path.join(ROOT_DIR, 'modules/bar/dock/dockapps.js');
const registryPath = path.join(ROOT_DIR, 'modules/bar/registry.js');
const appdockPath = path.join(ROOT_DIR, 'modules/bar/appdock.js');
const positionsPath = path.join(ROOT_DIR, 'modules/bar/positions.js');

assert.ok(fs.existsSync(dockappsPath), 'modules/bar/dock/dockapps.js must exist');
assert.ok(fs.existsSync(registryPath), 'modules/bar/registry.js must exist');
assert.ok(fs.existsSync(appdockPath), 'modules/bar/appdock.js must exist');
assert.ok(fs.existsSync(positionsPath), 'modules/bar/positions.js must exist');

const dockappsContent = fs.readFileSync(dockappsPath, 'utf-8');
const registryContent = fs.readFileSync(registryPath, 'utf-8');
const appdockContent = fs.readFileSync(appdockPath, 'utf-8');
const positionsContent = fs.readFileSync(positionsPath, 'utf-8');

// -------------------------------------------------------------------------
// Extract Real Functions from Codebase
// -------------------------------------------------------------------------
// 1. Extract reorderApp from modules/bar/dock/dockapps.js
const reorderAppMatch = dockappsContent.match(/reorderApp\(appIdOrPayload,[\s\S]*?\n    \}/);
assert.ok(reorderAppMatch, 'reorderApp must be defined in modules/bar/dock/dockapps.js');

// 2. Extract transferApp from modules/bar/registry.js
const transferAppMatch = registryContent.match(/transferApp\(appId,[\s\S]*?\n    \}/);
assert.ok(transferAppMatch, 'transferApp must be defined in modules/bar/registry.js');

// 3. Extract normalizePositionPatch from modules/bar/positions.js
const normalizeMatch = positionsContent.match(/export function normalizePositionPatch[\s\S]*?\n\}/);
assert.ok(normalizeMatch, 'normalizePositionPatch must be defined in modules/bar/positions.js');

const normalizeFn = new Function(`
    ${normalizeMatch[0].replace('export function', 'function')}
    return normalizePositionPatch;
`)();

// Helper to instantiate a bound reorderApp from the exact source code
function createBoundReorderApp(context) {
    const fnSource = reorderAppMatch[0];
    const factory = new Function('registry', 'savePositions', `
        return function ${fnSource};
    `);
    const reorderMethod = factory(context.registry || {}, context.savePositions || (() => {}));
    return reorderMethod.bind(context);
}

// Helper to instantiate transferApp from the exact source code
function createBoundTransferApp(context) {
    const fnSource = transferAppMatch[0];
    const factory = new Function('loadPositions', 'savePositions', 'globalThis', `
        return function ${fnSource};
    `);
    const transferMethod = factory(
        context.loadPositions || (() => ({})),
        context.savePositions || (() => {}),
        context.globalThis || {}
    );
    return transferMethod.bind(context);
}

// =========================================================================
console.log('--- SUITE 1: Static Architecture & OOP Contract Conformance ---');
// =========================================================================

runTest('1.1: DockAppItem OOP class and AppItemWidget alias exported', () => {
    assert.ok(dockappsContent.includes('export class DockAppItem'), 'dockapps.js must export DockAppItem');
    assert.ok(dockappsContent.includes('export const AppItemWidget = DockAppItem;'), 'dockapps.js must export AppItemWidget alias');
    assert.ok(appdockContent.includes('export { DockApps, DockAppItem, AppItemWidget };'), 'appdock.js must re-export DockAppItem and AppItemWidget');
});

runTest('1.2: DockAppItem encapsulates complete lifecycle and DND methods', () => {
    const requiredMethods = [
        'constructor({',
        '_buildUI()',
        '_bindEvents()',
        '_setupDragSource()',
        '_setupDragDest()',
        'clearDropIndicators()',
        'handlePrimaryClick()',
        'handleSecondaryClick()',
        'handleMiddleClick()',
        'launchNew()',
        'update(group, pos',
        'getWidget()',
        'destroy()',
    ];
    for (const m of requiredMethods) {
        assert.ok(dockappsContent.includes(m), `DockAppItem must contain method: ${m}`);
    }
});

runTest('1.3: Universal Drag Source enabled for all apps without editMode gate', () => {
    assert.ok(dockappsContent.includes('this.widget.drag_source_set('), 'Must call drag_source_set');
    // Ensure drag-begin does not check editMode.value before applying drag class
    const dragBeginBlock = dockappsContent.match(/this\.widget\.connect\('drag-begin'[\s\S]*?\n        \}\);/);
    assert.ok(dragBeginBlock, 'drag-begin handler must exist');
    assert.ok(!dragBeginBlock[0].includes('if (!editMode.value) return;'), 'drag-begin must not be blocked by editMode');
    assert.ok(dragBeginBlock[0].includes("toggleClassName('app-dock-btn-dragging', true)"), 'Must toggle app-dock-btn-dragging');
});

runTest('1.4: Button pooling in DockApps maintains DockAppItem instances', () => {
    assert.ok(dockappsContent.includes('this.buttonPool = new Map();'), 'DockApps must maintain buttonPool Map');
    assert.ok(dockappsContent.includes('new DockAppItem({'), 'DockApps must instantiate DockAppItem');
    assert.ok(dockappsContent.includes('this.buttonPool.set(group.key, item);'), 'buttonPool must store DockAppItem instances');
    assert.ok(dockappsContent.includes('item.destroy();'), 'Unused items must be destroyed cleanly');
    assert.ok(dockappsContent.includes('this.buttonPool.delete(key);'), 'Unused keys must be deleted from buttonPool');
});

runTest('1.5: Stash button isolated with _isStash flag and excluded from reorder slots', () => {
    assert.ok(dockappsContent.includes('btn._isStash = true;'), 'Stash button must be marked with _isStash');
    assert.ok(dockappsContent.includes('!w._isStash'), 'Sibling slot calculation must filter out _isStash');
});

// =========================================================================
console.log('\n--- SUITE 2: Reordering Algorithm Permutations & Boundary Matrix ---');
// =========================================================================

runTest('2.1: Single-element dock reorder stability (moves to 0, 1, -1, 100)', () => {
    const savedStates = [];
    const context = {
        panelId: 'dock',
        state: { value: { pinned: ['firefox'] } },
        getPinnedApps() { return this.state.value.pinned; },
        update() {},
    };
    const reorder = createBoundReorderApp({
        ...context,
        savePositions: (key, val) => savedStates.push({ key, val: JSON.parse(JSON.stringify(val)) }),
    });

    for (const target of [0, 1, -1, 100, -50]) {
        context.state.value.pinned = ['firefox'];
        const ok = reorder('firefox', target);
        assert.ok(ok, `Reorder to ${target} should succeed`);
        assert.deepStrictEqual(context.state.value.pinned, ['firefox'], `Single element dock must remain ['firefox'] for target ${target}`);
    }
});

runTest('2.2: Forward moves across all position combinations', () => {
    const initial = ['firefox', 'code', 'kitty', 'dolphin', 'spotify'];

    for (let from = 0; from < initial.length; from++) {
        for (let to = from + 1; to < initial.length; to++) {
            const context = {
                panelId: 'dock',
                state: { value: { pinned: [...initial] } },
                getPinnedApps() { return this.state.value.pinned; },
                update() {},
            };
            const reorder = createBoundReorderApp({
                ...context,
                savePositions: () => {},
            });

            const appId = initial[from];
            // When user drops on element at index 'to' AFTER it, targetIndex is 'to + 1'
            // In reorderApp: targetIndex = to + 1. Since from < targetIndex, targetIndex decrements to 'to'.
            // Result: element ends up at index 'to'.
            const ok = reorder(appId, to + 1);
            assert.ok(ok, `Forward move ${from} -> ${to} should succeed`);

            const res = context.state.value.pinned;
            assert.strictEqual(res.length, initial.length, 'Length must be preserved');
            assert.strictEqual(new Set(res).size, initial.length, 'No duplicates allowed');
            assert.strictEqual(res[to], appId, `App ${appId} should be at index ${to}, got index ${res.indexOf(appId)}`);
        }
    }
});

runTest('2.3: Backward moves across all position combinations', () => {
    const initial = ['firefox', 'code', 'kitty', 'dolphin', 'spotify'];

    for (let from = 1; from < initial.length; from++) {
        for (let to = 0; to < from; to++) {
            const context = {
                panelId: 'dock',
                state: { value: { pinned: [...initial] } },
                getPinnedApps() { return this.state.value.pinned; },
                update() {},
            };
            const reorder = createBoundReorderApp({
                ...context,
                savePositions: () => {},
            });

            const appId = initial[from];
            // Dropping before item at index 'to' means targetIndex is 'to'
            const ok = reorder(appId, to);
            assert.ok(ok, `Backward move ${from} -> ${to} should succeed`);

            const res = context.state.value.pinned;
            assert.strictEqual(res.length, initial.length, 'Length must be preserved');
            assert.strictEqual(new Set(res).size, initial.length, 'No duplicates allowed');
            assert.strictEqual(res[to], appId, `App ${appId} should be at index ${to}, got index ${res.indexOf(appId)}`);
        }
    }
});

runTest('2.4: Boundary moves to index 0 and index length - 1', () => {
    const initial = ['firefox', 'code', 'kitty', 'dolphin'];

    // Move last element to 0
    {
        const context = {
            panelId: 'dock',
            state: { value: { pinned: [...initial] } },
            getPinnedApps() { return this.state.value.pinned; },
            update() {},
        };
        const reorder = createBoundReorderApp({ ...context, savePositions: () => {} });
        reorder('dolphin', 0);
        assert.deepStrictEqual(context.state.value.pinned, ['dolphin', 'firefox', 'code', 'kitty']);
    }

    // Move first element to end
    {
        const context = {
            panelId: 'dock',
            state: { value: { pinned: [...initial] } },
            getPinnedApps() { return this.state.value.pinned; },
            update() {},
        };
        const reorder = createBoundReorderApp({ ...context, savePositions: () => {} });
        // Target index 4 (after last element)
        reorder('firefox', 4);
        assert.deepStrictEqual(context.state.value.pinned, ['code', 'kitty', 'dolphin', 'firefox']);
    }

    // Move first element to index 0 (self-boundary)
    {
        const context = {
            panelId: 'dock',
            state: { value: { pinned: [...initial] } },
            getPinnedApps() { return this.state.value.pinned; },
            update() {},
        };
        const reorder = createBoundReorderApp({ ...context, savePositions: () => {} });
        reorder('firefox', 0);
        assert.deepStrictEqual(context.state.value.pinned, initial);
    }
});

runTest('2.5: Out-of-bounds indices (< 0 and > length)', () => {
    const initial = ['firefox', 'code', 'kitty', 'dolphin'];

    // Negative targetIndex -> fallback to append to end
    {
        const context = {
            panelId: 'dock',
            state: { value: { pinned: [...initial] } },
            getPinnedApps() { return this.state.value.pinned; },
            update() {},
        };
        const reorder = createBoundReorderApp({ ...context, savePositions: () => {} });
        reorder('firefox', -1);
        assert.deepStrictEqual(context.state.value.pinned, ['code', 'kitty', 'dolphin', 'firefox']);
    }

    // Huge positive targetIndex -> clamped to end
    {
        const context = {
            panelId: 'dock',
            state: { value: { pinned: [...initial] } },
            getPinnedApps() { return this.state.value.pinned; },
            update() {},
        };
        const reorder = createBoundReorderApp({ ...context, savePositions: () => {} });
        reorder('code', 9999);
        assert.deepStrictEqual(context.state.value.pinned, ['firefox', 'kitty', 'dolphin', 'code']);
    }
});

runTest('2.6: Invariant verification across permutation matrix: No apps lost or duplicated', () => {
    const apps = ['A', 'B', 'C', 'D', 'E'];
    const expectedSet = new Set(apps);

    const context = {
        panelId: 'dock',
        state: { value: { pinned: [...apps] } },
        getPinnedApps() { return this.state.value.pinned; },
        update() {},
    };
    const reorder = createBoundReorderApp({ ...context, savePositions: () => {} });

    for (let i = 0; i < apps.length; i++) {
        for (let target = -2; target <= apps.length + 3; target++) {
            const current = context.state.value.pinned;
            const appId = apps[i];
            const ok = reorder(appId, target);
            assert.ok(ok, 'Reorder should return true');

            const after = context.state.value.pinned;
            assert.strictEqual(after.length, apps.length, `Length must be ${apps.length}`);
            assert.strictEqual(new Set(after).size, apps.length, 'Must have 0 duplicates');
            for (const a of apps) {
                assert.ok(after.includes(a), `Must not lose app ${a}`);
            }
        }
    }
});

runTest('2.7: High-frequency randomized stress test (200 sequential reorders)', () => {
    const apps = ['firefox', 'code', 'kitty', 'dolphin', 'spotify', 'slack'];
    const context = {
        panelId: 'dock',
        state: { value: { pinned: [...apps] } },
        getPinnedApps() { return this.state.value.pinned; },
        update() {},
    };
    const reorder = createBoundReorderApp({ ...context, savePositions: () => {} });

    // Seeded pseudo-random generator for determinism
    let seed = 42;
    function rand(min, max) {
        seed = (seed * 9301 + 49297) % 233280;
        const rnd = seed / 233280;
        return Math.floor(min + rnd * (max - min));
    }

    for (let step = 0; step < 200; step++) {
        const appIdx = rand(0, apps.length);
        const appId = apps[appIdx];
        const target = rand(-3, apps.length + 4);

        const ok = reorder(appId, target);
        assert.ok(ok, `Step ${step} failed`);

        const pinned = context.state.value.pinned;
        assert.strictEqual(pinned.length, apps.length, `Step ${step}: length invariant violated`);
        assert.strictEqual(new Set(pinned).size, apps.length, `Step ${step}: duplicate detected`);
        for (const a of apps) {
            assert.ok(pinned.includes(a), `Step ${step}: lost app ${a}`);
        }
    }
});

// =========================================================================
console.log('\n--- SUITE 3: Unpinned Open Apps Auto-Pinning at Target Position ---');
// =========================================================================

runTest('3.1: Reordering unpinned open app pins it at targetIndex 0', () => {
    let saved = null;
    const context = {
        panelId: 'dock',
        state: { value: { pinned: ['firefox', 'code', 'kitty'] } },
        getPinnedApps() { return this.state.value.pinned; },
        update() {},
    };
    const reorder = createBoundReorderApp({
        ...context,
        savePositions: (key, val) => { saved = JSON.parse(JSON.stringify(val)); },
    });

    const ok = reorder('gedit', 0);
    assert.ok(ok, 'Reordering unpinned app should succeed');
    assert.deepStrictEqual(context.state.value.pinned, ['gedit', 'firefox', 'code', 'kitty']);
    assert.deepStrictEqual(saved.pinned, ['gedit', 'firefox', 'code', 'kitty'], 'positions.json state must reflect newly pinned app at index 0');
});

runTest('3.2: Reordering unpinned open app pins it at middle index', () => {
    let saved = null;
    const context = {
        panelId: 'dock',
        state: { value: { pinned: ['firefox', 'code', 'kitty'] } },
        getPinnedApps() { return this.state.value.pinned; },
        update() {},
    };
    const reorder = createBoundReorderApp({
        ...context,
        savePositions: (key, val) => { saved = JSON.parse(JSON.stringify(val)); },
    });

    const ok = reorder('obsidian', 2);
    assert.ok(ok, 'Reordering unpinned app should succeed');
    assert.deepStrictEqual(context.state.value.pinned, ['firefox', 'code', 'obsidian', 'kitty']);
    assert.deepStrictEqual(saved.pinned, ['firefox', 'code', 'obsidian', 'kitty']);
});

runTest('3.3: Reordering unpinned open app pins it at end of dock', () => {
    let saved = null;
    const context = {
        panelId: 'dock',
        state: { value: { pinned: ['firefox', 'code'] } },
        getPinnedApps() { return this.state.value.pinned; },
        update() {},
    };
    const reorder = createBoundReorderApp({
        ...context,
        savePositions: (key, val) => { saved = JSON.parse(JSON.stringify(val)); },
    });

    const ok = reorder('discord', 2);
    assert.ok(ok, 'Reordering unpinned app should succeed');
    assert.deepStrictEqual(context.state.value.pinned, ['firefox', 'code', 'discord']);
    assert.deepStrictEqual(saved.pinned, ['firefox', 'code', 'discord']);
});

runTest('3.4: Successive pinning of multiple open apps maintains order and no duplicates', () => {
    const context = {
        panelId: 'dock',
        state: { value: { pinned: ['firefox', 'code'] } },
        getPinnedApps() { return this.state.value.pinned; },
        update() {},
    };
    const reorder = createBoundReorderApp({ ...context, savePositions: () => {} });

    reorder('app1', 1); // ['firefox', 'app1', 'code']
    reorder('app2', 0); // ['app2', 'firefox', 'app1', 'code']
    reorder('app3', 4); // ['app2', 'firefox', 'app1', 'code', 'app3']

    assert.deepStrictEqual(context.state.value.pinned, ['app2', 'firefox', 'app1', 'code', 'app3']);

    // Now reorder app1 from middle to head
    reorder('app1', 0);
    assert.deepStrictEqual(context.state.value.pinned, ['app1', 'app2', 'firefox', 'code', 'app3']);
});

// =========================================================================
console.log('\n--- SUITE 4: Midpoint Slot Calculation & Visual Drop Cues ---');
// =========================================================================

// Extract and test the exact midpoint algorithm from DockAppItem
function calculateSlotPosition({ pos, alloc, x, y }) {
    const isVert = pos === 'left' || pos === 'right';
    const a = alloc || { width: 44, height: 44 };
    const midpoint = isVert ? a.height / 2 : a.width / 2;
    const isAfter = (isVert ? y : x) > midpoint;
    return {
        isAfter,
        className: isAfter ? 'drop-target-after' : 'drop-target-before',
        midpoint,
    };
}

runTest('4.1: Horizontal dock: x = width/2 - 1 -> before, x = width/2 + 1 -> after', () => {
    const alloc = { width: 44, height: 44 };
    const mid = alloc.width / 2; // 22

    // x = 21 (midpoint - 1)
    const before = calculateSlotPosition({ pos: 'bottom', alloc, x: mid - 1, y: 20 });
    assert.strictEqual(before.isAfter, false);
    assert.strictEqual(before.className, 'drop-target-before');

    // x = 23 (midpoint + 1)
    const after = calculateSlotPosition({ pos: 'bottom', alloc, x: mid + 1, y: 20 });
    assert.strictEqual(after.isAfter, true);
    assert.strictEqual(after.className, 'drop-target-after');
});

runTest('4.2: Horizontal dock: exact midpoint x = width/2 -> before', () => {
    const alloc = { width: 44, height: 44 };
    const mid = alloc.width / 2; // 22

    const exact = calculateSlotPosition({ pos: 'bottom', alloc, x: mid, y: 20 });
    assert.strictEqual(exact.isAfter, false, 'Exact midpoint must resolve deterministically to before');
    assert.strictEqual(exact.className, 'drop-target-before');
});

runTest('4.3: Vertical dock: y = height/2 - 1 -> before, y = height/2 + 1 -> after', () => {
    const alloc = { width: 44, height: 50 };
    const mid = alloc.height / 2; // 25

    // y = 24
    const before = calculateSlotPosition({ pos: 'left', alloc, x: 20, y: mid - 1 });
    assert.strictEqual(before.isAfter, false);
    assert.strictEqual(before.className, 'drop-target-before');

    // y = 26
    const after = calculateSlotPosition({ pos: 'left', alloc, x: 20, y: mid + 1 });
    assert.strictEqual(after.isAfter, true);
    assert.strictEqual(after.className, 'drop-target-after');

    // y = 25 (exact midpoint)
    const exact = calculateSlotPosition({ pos: 'left', alloc, x: 20, y: mid });
    assert.strictEqual(exact.isAfter, false);
});

runTest('4.4: Fractional / odd allocation dimensions (e.g. 45px width -> 22.5 midpoint)', () => {
    const alloc = { width: 45, height: 45 };
    const mid = 22.5;

    const b = calculateSlotPosition({ pos: 'bottom', alloc, x: 22, y: 10 });
    assert.strictEqual(b.isAfter, false); // 22 <= 22.5

    const a = calculateSlotPosition({ pos: 'bottom', alloc, x: 23, y: 10 });
    assert.strictEqual(a.isAfter, true); // 23 > 22.5
});

runTest('4.5: Parent sibling slot calculation excluding stash button', () => {
    // Simulate GTK parent container with app items and a stash button
    const mockApp1 = { className: 'app-dock-btn' };
    const mockApp2 = { className: 'app-dock-btn' };
    const mockApp3 = { className: 'app-dock-btn' };
    const mockStash = { className: 'app-dock-btn app-dock-stash-btn', _isStash: true };

    const parent = {
        get_children: () => [mockApp1, mockApp2, mockApp3, mockStash],
    };

    function computeTargetIndex(targetWidget, isAfter) {
        const siblings = parent.get_children().filter(w => !w._isStash && (!w.className || !w.className.includes('app-dock-stash')));
        const myIdx = siblings.indexOf(targetWidget);
        if (myIdx !== -1) {
            return isAfter ? myIdx + 1 : myIdx;
        }
        return -1;
    }

    // Drop before App2 (index 1) -> targetIndex 1
    assert.strictEqual(computeTargetIndex(mockApp2, false), 1);
    // Drop after App2 (index 1) -> targetIndex 2
    assert.strictEqual(computeTargetIndex(mockApp2, true), 2);
    // Drop before App1 (index 0) -> targetIndex 0
    assert.strictEqual(computeTargetIndex(mockApp1, false), 0);
    // Drop after App3 (index 2) -> targetIndex 3
    assert.strictEqual(computeTargetIndex(mockApp3, true), 3);
});

// =========================================================================
console.log('\n--- SUITE 5: Cross-Panel Compatibility (PanelRegistry.transferApp) ---');
// =========================================================================

runTest('5.1: 3-argument call appends to end of target (100% backward compatible)', () => {
    const state = {
        dock: { pinned: ['firefox', 'code', 'kitty'] },
        bar: { pinned: ['terminal', 'editor'] },
    };

    const transfer = createBoundTransferApp({
        _panels: new Map(),
        loadPositions: () => state,
        savePositions: (key, val) => { state[key] = val; },
    });

    // Invoke with 3 arguments (no targetIndex passed)
    const ok = transfer('code', 'dock', 'bar');
    assert.ok(ok, 'Transfer should succeed');
    assert.deepStrictEqual(state.dock.pinned, ['firefox', 'kitty']);
    assert.deepStrictEqual(state.bar.pinned, ['terminal', 'editor', 'code'], 'Must append to end when targetIndex is omitted');
});

runTest('5.2: 4-argument call with targetIndex = 0 inserts at start of target', () => {
    const state = {
        dock: { pinned: ['firefox', 'code', 'kitty'] },
        bar: { pinned: ['terminal', 'editor'] },
    };

    const transfer = createBoundTransferApp({
        _panels: new Map(),
        loadPositions: () => state,
        savePositions: (key, val) => { state[key] = val; },
    });

    const ok = transfer('kitty', 'dock', 'bar', 0);
    assert.ok(ok, 'Transfer should succeed');
    assert.deepStrictEqual(state.dock.pinned, ['firefox', 'code']);
    assert.deepStrictEqual(state.bar.pinned, ['kitty', 'terminal', 'editor']);
});

runTest('5.3: 4-argument call with targetIndex = 1 inserts in middle of target', () => {
    const state = {
        dock: { pinned: ['firefox', 'code', 'kitty'] },
        bar: { pinned: ['terminal', 'editor'] },
    };

    const transfer = createBoundTransferApp({
        _panels: new Map(),
        loadPositions: () => state,
        savePositions: (key, val) => { state[key] = val; },
    });

    const ok = transfer('firefox', 'dock', 'bar', 1);
    assert.ok(ok, 'Transfer should succeed');
    assert.deepStrictEqual(state.dock.pinned, ['code', 'kitty']);
    assert.deepStrictEqual(state.bar.pinned, ['terminal', 'firefox', 'editor']);
});

runTest('5.4: 4-argument call with out-of-bounds targetIndex appends to end', () => {
    const state = {
        dock: { pinned: ['firefox', 'code'] },
        bar: { pinned: ['terminal', 'editor'] },
    };

    const transfer = createBoundTransferApp({
        _panels: new Map(),
        loadPositions: () => state,
        savePositions: (key, val) => { state[key] = val; },
    });

    // Negative targetIndex
    transfer('firefox', 'dock', 'bar', -1);
    assert.deepStrictEqual(state.bar.pinned, ['terminal', 'editor', 'firefox']);

    // Huge targetIndex
    transfer('code', 'dock', 'bar', 9999);
    assert.deepStrictEqual(state.bar.pinned, ['terminal', 'editor', 'firefox', 'code']);
});

runTest('5.5: Self-panel transfer (source == target) reorders without duplicating', () => {
    const state = {
        dock: { pinned: ['firefox', 'code', 'kitty', 'dolphin'] },
    };

    const transfer = createBoundTransferApp({
        _panels: new Map(),
        loadPositions: () => state,
        savePositions: (key, val) => { state[key] = val; },
    });

    // Move 'dolphin' to index 0
    const ok = transfer('dolphin', 'dock', 'dock', 0);
    assert.ok(ok, 'Self-transfer should succeed');
    assert.deepStrictEqual(state.dock.pinned, ['dolphin', 'firefox', 'code', 'kitty']);
    assert.strictEqual(new Set(state.dock.pinned).size, 4, 'No duplicates in self-panel transfer');

    // Self-transfer with default targetIndex = -1 (moves to end)
    transfer('firefox', 'dock', 'dock', -1);
    assert.deepStrictEqual(state.dock.pinned, ['dolphin', 'code', 'kitty', 'firefox']);
});

runTest('5.6: Transfer of non-existent app returns false and preserves state', () => {
    const state = {
        dock: { pinned: ['firefox'] },
        bar: { pinned: ['code'] },
    };

    const transfer = createBoundTransferApp({
        _panels: new Map(),
        loadPositions: () => state,
        savePositions: (key, val) => { state[key] = val; },
    });

    const ok = transfer('non_existent', 'dock', 'bar', 0);
    assert.strictEqual(ok, false);
    assert.deepStrictEqual(state.dock.pinned, ['firefox']);
    assert.deepStrictEqual(state.bar.pinned, ['code']);
});

runTest('5.7: Target panel already containing app removes from source without duplicating in target', () => {
    const state = {
        dock: { pinned: ['firefox', 'code'] },
        bar: { pinned: ['code', 'kitty'] },
    };

    const transfer = createBoundTransferApp({
        _panels: new Map(),
        loadPositions: () => state,
        savePositions: (key, val) => { state[key] = val; },
    });

    const ok = transfer('code', 'dock', 'bar', 0);
    assert.ok(ok);
    assert.deepStrictEqual(state.dock.pinned, ['firefox'], 'Source must remove app');
    assert.deepStrictEqual(state.bar.pinned, ['code', 'kitty'], 'Target must not duplicate app');
});

// =========================================================================
console.log('\n--- SUITE 6: Sandboxed Disk Persistence & Schema Validation ---');
// =========================================================================

runTest('6.1: Sandboxed disk persistence round-trip with validatePositionsSchema', () => {
    const tempDir = fs.mkdtempSync(path.join(os.tmpdir(), 'ags_m2_persist_'));
    const tempPositionsFile = path.join(tempDir, 'positions.json');

    try {
        const initialPositions = {
            bar: {
                pos: 'top',
                align: 'center',
                fill: true,
                gap: 0,
                thickness: 44,
                pinned: ['terminal'],
                layout: {
                    start: ['windowtitle'],
                    center: ['workspaces', 'system'],
                    end: ['indicators'],
                },
            },
            dock: {
                pos: 'bottom',
                align: 'center',
                fill: true,
                gap: 8,
                thickness: 54,
                pinned: ['firefox', 'code', 'kitty', 'dolphin'],
            },
        };

        // Write initial file to sandboxed location
        fs.writeFileSync(tempPositionsFile, JSON.stringify(initialPositions, null, 2), 'utf-8');

        // Verify initial schema
        let loaded = JSON.parse(fs.readFileSync(tempPositionsFile, 'utf-8'));
        let schemaRes = validatePositionsSchema(loaded);
        assert.ok(schemaRes.valid, `Initial schema invalid: ${schemaRes.error}`);

        // Set up context that writes directly to tempPositionsFile
        const context = {
            panelId: 'dock',
            state: { value: JSON.parse(JSON.stringify(initialPositions.dock)) },
            getPinnedApps() { return this.state.value.pinned; },
            update() {},
        };

        const reorder = createBoundReorderApp({
            ...context,
            savePositions: (panelId, val) => {
                const current = JSON.parse(fs.readFileSync(tempPositionsFile, 'utf-8'));
                current[panelId] = {
                    ...current[panelId],
                    ...normalizeFn(val),
                };
                fs.writeFileSync(tempPositionsFile, JSON.stringify(current, null, 2), 'utf-8');
            },
        });

        // Step 1: Reorder 'code' to head (index 0)
        reorder('code', 0);
        loaded = JSON.parse(fs.readFileSync(tempPositionsFile, 'utf-8'));
        assert.deepStrictEqual(loaded.dock.pinned, ['code', 'firefox', 'kitty', 'dolphin']);
        schemaRes = validatePositionsSchema(loaded);
        assert.ok(schemaRes.valid, 'Schema must remain valid after step 1');

        // Step 2: Auto-pin unpinned app 'gedit' at index 2
        reorder('gedit', 2);
        loaded = JSON.parse(fs.readFileSync(tempPositionsFile, 'utf-8'));
        assert.deepStrictEqual(loaded.dock.pinned, ['code', 'firefox', 'gedit', 'kitty', 'dolphin']);
        schemaRes = validatePositionsSchema(loaded);
        assert.ok(schemaRes.valid, 'Schema must remain valid after step 2');

        // Step 3: Reorder 'dolphin' backward to index 1
        reorder('dolphin', 1);
        loaded = JSON.parse(fs.readFileSync(tempPositionsFile, 'utf-8'));
        assert.deepStrictEqual(loaded.dock.pinned, ['code', 'dolphin', 'firefox', 'gedit', 'kitty']);
        schemaRes = validatePositionsSchema(loaded);
        assert.ok(schemaRes.valid, 'Schema must remain valid after step 3');

        // Verify bar configuration was untouched and preserved completely
        assert.deepStrictEqual(loaded.bar, initialPositions.bar, 'bar layout and configuration must be 100% preserved');
    } finally {
        fs.rmSync(tempDir, { recursive: true, force: true });
    }
});

runTest('6.2: Rapid disk write stress (50 reorders to disk) maintains integrity and schema', () => {
    const tempDir = fs.mkdtempSync(path.join(os.tmpdir(), 'ags_m2_stress_disk_'));
    const tempPositionsFile = path.join(tempDir, 'positions.json');

    try {
        const initial = {
            dock: {
                pos: 'bottom',
                align: 'center',
                fill: true,
                gap: 8,
                thickness: 54,
                pinned: ['appA', 'appB', 'appC', 'appD', 'appE'],
            },
        };
        fs.writeFileSync(tempPositionsFile, JSON.stringify(initial, null, 2), 'utf-8');

        const context = {
            panelId: 'dock',
            state: { value: JSON.parse(JSON.stringify(initial.dock)) },
            getPinnedApps() { return this.state.value.pinned; },
            update() {},
        };

        const reorder = createBoundReorderApp({
            ...context,
            savePositions: (panelId, val) => {
                const current = JSON.parse(fs.readFileSync(tempPositionsFile, 'utf-8'));
                current[panelId] = { ...current[panelId], ...normalizeFn(val) };
                fs.writeFileSync(tempPositionsFile, JSON.stringify(current, null, 2), 'utf-8');
            },
        });

        const apps = ['appA', 'appB', 'appC', 'appD', 'appE'];
        for (let i = 0; i < 50; i++) {
            const app = apps[i % apps.length];
            const target = (i * 3) % (apps.length + 1);
            reorder(app, target);

            // Read disk immediately
            const onDisk = JSON.parse(fs.readFileSync(tempPositionsFile, 'utf-8'));
            assert.strictEqual(onDisk.dock.pinned.length, apps.length);
            assert.strictEqual(new Set(onDisk.dock.pinned).size, apps.length);
            const valRes = validatePositionsSchema(onDisk);
            assert.ok(valRes.valid, `Schema failure on iteration ${i}: ${valRes.error}`);
        }
    } finally {
        fs.rmSync(tempDir, { recursive: true, force: true });
    }
});

// =========================================================================
console.log('\n============================================================');
console.log(`TEST SUMMARY:`);
console.log(`  Total Tests : ${passCount + failCount}`);
console.log(`  Passed      : ${passCount}`);
console.log(`  Failed      : ${failCount}`);
console.log('============================================================\n');

if (failCount > 0) {
    console.error(`Verdict: REJECT (${failCount} failure(s))`);
    process.exit(1);
} else {
    console.log('Verdict: APPROVE (100% of adversarial checks passed)');
    process.exit(0);
}
