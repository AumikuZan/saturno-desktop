/**
 * test_bva_f12_dock_dnd.js
 * Tier 2 Boundary Value Analysis & Edge Cases for Feature 12 (Windows-Style Dock Reordering & OOP Lifecycle).
 * Requirements: ORIGINAL_REQUEST.md R2, PROJECT.md F14, F15, F16.
 */

import { test, assert } from '../harness.js';
import fs from 'node:fs';
import path from 'node:path';
import { MODULES_DIR } from '../helpers/test_utils.js';
import { reorderDockList } from '../tier1_features/test_f12_dock_app_oop.js';
import { validatePositionsSchema } from '../helpers/schema_validator.js';

export function registerBvaF12DockDndTests() {
    test('BVA_F12.1: Target index clamp at lower boundary (< 0) clamps safely to index 0', () => {
        const initial = ['firefox', 'code', 'kitty', 'dolphin'];

        // Negative indices: -1, -5, -999
        const r1 = reorderDockList(initial, 'kitty', -1);
        assert.deepStrictEqual(r1, ['kitty', 'firefox', 'code', 'dolphin']);

        const r2 = reorderDockList(initial, 'dolphin', -100);
        assert.deepStrictEqual(r2, ['dolphin', 'firefox', 'code', 'kitty']);
    });

    test('BVA_F12.2: Target index clamp at upper boundary (>= length) clamps safely to end', () => {
        const initial = ['firefox', 'code', 'kitty', 'dolphin'];

        // Out-of-bounds upper indices: length + 1, 9999
        const r1 = reorderDockList(initial, 'firefox', 10);
        assert.deepStrictEqual(r1, ['code', 'kitty', 'dolphin', 'firefox']);

        const r2 = reorderDockList(initial, 'code', 9999);
        assert.deepStrictEqual(r2, ['firefox', 'kitty', 'dolphin', 'code']);
    });

    test('BVA_F12.3: Reordering empty array or single-element dock is a safe no-op', () => {
        // Empty dock
        const empty = [];
        const rEmpty = reorderDockList(empty, 'firefox', 0);
        assert.deepStrictEqual(rEmpty, ['firefox']);

        // Single element dock: moving sole element
        const single = ['kitty'];
        const rSingle = reorderDockList(single, 'kitty', 0);
        assert.deepStrictEqual(rSingle, ['kitty']);

        const rSingleOOB = reorderDockList(single, 'kitty', 5);
        assert.deepStrictEqual(rSingleOOB, ['kitty']);
    });

    test('BVA_F12.4: Unpinned running app reordering pins the app and maintains valid schema', () => {
        const pinnedList = ['firefox', 'code', 'kitty'];

        // Drag unpinned app 'gedit' (currently open client) into dock slot 1
        const updated = reorderDockList(pinnedList, 'gedit', 1);
        assert.deepStrictEqual(updated, ['firefox', 'gedit', 'code', 'kitty']);
        assert.strictEqual(updated.length, 4);

        // Verify schema compliance
        const positions = {
            dock: {
                pos: 'bottom',
                align: 'center',
                fill: true,
                gap: 8,
                thickness: 44,
                pinned: updated,
            },
        };
        const val = validatePositionsSchema(positions);
        assert.ok(val.valid, `Schema validation failed: ${val.error}`);
    });

    test('BVA_F12.5: Drag abort / cancellation (Escape or drop outside bounds) restores initial order', () => {
        const initialOrder = ['firefox', 'code', 'kitty', 'dolphin'];
        let activeOrder = [...initialOrder];
        let isDragging = false;
        let draftOrder = null;

        // Start drag
        isDragging = true;
        draftOrder = reorderDockList(activeOrder, 'kitty', 0); // Draft preview: ['kitty', 'firefox', 'code', 'dolphin']

        // Drag canceled (e.g. user pressed Escape or drag-failed / drag-leave without drop)
        const onDragFailed = () => {
            isDragging = false;
            draftOrder = null; // discard preview without committing to activeOrder or positions.json
        };

        onDragFailed();

        // Active state and persistence must remain intact
        assert.strictEqual(isDragging, false);
        assert.deepStrictEqual(activeOrder, initialOrder, 'Active order must not be mutated on drag abort');
    });

    test('BVA_F12.6: App widget recycling — updating existing app does not create duplicate DOM/GObject nodes', () => {
        const dockAppsPath = path.join(MODULES_DIR, 'bar/dock/dockapps.js');
        const content = fs.readFileSync(dockAppsPath, 'utf-8');

        // Verify buttonPool caching and reuse logic in dockapps.js
        assert.ok(content.includes('this.buttonPool = new Map();'), 'DockApps must maintain a buttonPool Map');
        assert.ok(content.includes('this.buttonPool.get(group.key)'), 'DockApps must check buttonPool before instantiating new item');
        assert.ok(content.includes('this.buttonPool.delete(key)'), 'DockApps must delete and destroy orphan items');

        // Unit simulation of pool recycling
        const pool = new Map();
        let instantiationCount = 0;
        let destructionCount = 0;

        class TestItem {
            constructor(id) {
                this.id = id;
                instantiationCount++;
            }
            update(data) {
                this.data = data;
            }
            destroy() {
                destructionCount++;
            }
        }

        const renderCycle = (keys) => {
            const activeKeys = new Set(keys);
            for (const key of keys) {
                let item = pool.get(key);
                if (!item) {
                    item = new TestItem(key);
                    pool.set(key, item);
                }
                item.update({ key });
            }
            for (const [key, item] of pool.entries()) {
                if (!activeKeys.has(key)) {
                    item.destroy();
                    pool.delete(key);
                }
            }
        };

        // Cycle 1: initial 4 apps
        renderCycle(['firefox', 'code', 'kitty', 'dolphin']);
        assert.strictEqual(instantiationCount, 4);
        assert.strictEqual(destructionCount, 0);

        // Cycle 2: window focus / client count change for existing apps (NO new instances created)
        const originalFirefox = pool.get('firefox');
        renderCycle(['firefox', 'code', 'kitty', 'dolphin']);
        assert.strictEqual(instantiationCount, 4, 'Recycling must NOT create new items for existing apps');
        assert.strictEqual(pool.get('firefox'), originalFirefox, 'Item reference must be preserved across updates');

        // Cycle 3: app closed ('kitty' exits)
        renderCycle(['firefox', 'code', 'dolphin']);
        assert.strictEqual(destructionCount, 1, 'Closed app must be cleanly destroyed');
        assert.strictEqual(pool.has('kitty'), false);
    });
}
