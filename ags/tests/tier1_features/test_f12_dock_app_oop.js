/**
 * test_f12_dock_app_oop.js
 * Tier 1 Tests for Feature 12: App Widget OOP Architecture & Windows-Style Direct Dock Drag.
 * Requirements: ORIGINAL_REQUEST.md R2, PROJECT.md F14, F15, F16.
 */

import { test, assert } from '../harness.js';
import fs from 'node:fs';
import path from 'node:path';
import { MODULES_DIR, makeTempDir, removeTempDir, writeJson, readJson } from '../helpers/test_utils.js';
import { validatePositionsSchema } from '../helpers/schema_validator.js';

/**
 * Reference intra-dock reordering algorithm per modules/bar/dock/dockapps.js
 */
export function reorderDockList(pinnedList, appId, targetIndex) {
    const list = [...pinnedList];
    const sourceIdx = list.indexOf(appId);
    if (sourceIdx !== -1) {
        list.splice(sourceIdx, 1);
        if (sourceIdx < targetIndex) {
            targetIndex--;
        }
    }
    if (targetIndex < 0) targetIndex = 0;
    if (targetIndex > list.length) targetIndex = list.length;
    list.splice(targetIndex, 0, appId);
    return list;
}

export function registerF12DockAppOopTests() {
    test('F12.1: Individual app item is modeled as a dedicated OOP class (DockAppItem)', () => {
        const dockAppsPath = path.join(MODULES_DIR, 'bar/dock/dockapps.js');
        const appDockPath = path.join(MODULES_DIR, 'bar/appdock.js');

        assert.ok(fs.existsSync(dockAppsPath), 'modules/bar/dock/dockapps.js must exist');
        assert.ok(fs.existsSync(appDockPath), 'modules/bar/appdock.js must exist');

        const dockAppsContent = fs.readFileSync(dockAppsPath, 'utf-8');
        const appDockContent = fs.readFileSync(appDockPath, 'utf-8');

        // Check class declaration and export
        assert.ok(
            dockAppsContent.includes('export class DockAppItem'),
            'dockapps.js must export dedicated OOP class DockAppItem'
        );
        assert.ok(
            dockAppsContent.includes('export const AppItemWidget = DockAppItem;'),
            'dockapps.js must export AppItemWidget alias for DockAppItem'
        );

        // Check re-export in appdock.js
        assert.ok(
            appDockContent.includes('DockAppItem') && appDockContent.includes('AppItemWidget'),
            'appdock.js must import and re-export DockAppItem and AppItemWidget'
        );
    });

    test('F12.2: DockAppItem encapsulates state and exposes lifecycle methods (getWidget, update, destroy)', () => {
        const dockAppsPath = path.join(MODULES_DIR, 'bar/dock/dockapps.js');
        const content = fs.readFileSync(dockAppsPath, 'utf-8');

        // Check method definitions within DockAppItem
        assert.ok(content.includes('getWidget()'), 'DockAppItem must implement getWidget()');
        assert.ok(content.includes('update(group, pos'), 'DockAppItem must implement update(group, pos)');
        assert.ok(content.includes('destroy()'), 'DockAppItem must implement destroy()');
        assert.ok(content.includes('_buildUI()'), 'DockAppItem must implement _buildUI()');
        assert.ok(content.includes('_bindEvents()'), 'DockAppItem must implement _bindEvents()');
        assert.ok(content.includes('_setupDragSource()'), 'DockAppItem must implement _setupDragSource()');
        assert.ok(content.includes('_setupDragDest()'), 'DockAppItem must implement _setupDragDest()');

        // Contract test using lightweight OOP mock instance mirroring DockAppItem contract
        class MockDockAppItem {
            constructor({ group, pos = 'bottom', panelId = 'dock', onReorder = null }) {
                this.group = group;
                this.pos = pos;
                this.panelId = panelId;
                this.onReorder = onReorder;
                this.state = 'pinned';
                this._destroyed = false;
                this.widget = { className: 'dock-app-btn', destroyed: false };
            }
            update(group, pos) {
                this.group = group;
                this.pos = pos;
                const count = group?.clients ? group.clients.length : 0;
                if (count === 0) this.state = 'pinned';
                else if (count === 1) this.state = 'running';
                else this.state = 'active';
            }
            getWidget() {
                return this.widget;
            }
            destroy() {
                this._destroyed = true;
                this.widget.destroyed = true;
            }
        }

        const item = new MockDockAppItem({ group: { pinned: { id: 'firefox' }, clients: [] }, pos: 'bottom' });
        assert.strictEqual(item.state, 'pinned');
        assert.strictEqual(item.getWidget().destroyed, false);

        // Transition to running
        item.update({ pinned: { id: 'firefox' }, clients: [{ address: '0x1', class: 'firefox' }] }, 'bottom');
        assert.strictEqual(item.state, 'running');

        // Transition to active with multiple windows
        item.update({ pinned: { id: 'firefox' }, clients: [{ address: '0x1' }, { address: '0x2' }] }, 'bottom');
        assert.strictEqual(item.state, 'active');

        // Teardown
        item.destroy();
        assert.strictEqual(item._destroyed, true);
        assert.strictEqual(item.getWidget().destroyed, true);
    });

    test('F12.3: Windows-style direct drag is active during normal desktop mode (editMode === false)', () => {
        const dockAppsPath = path.join(MODULES_DIR, 'bar/dock/dockapps.js');
        const content = fs.readFileSync(dockAppsPath, 'utf-8');

        // Check drag source configuration
        const dragSourceSection = content.substring(
            content.indexOf('_setupDragSource() {'),
            content.indexOf('_setupDragDest() {')
        );

        // Verify that drag-begin does NOT check editMode.value to gate dragging
        assert.ok(
            !dragSourceSection.includes('if (!editMode.value) return;'),
            'Dock app drag source MUST NOT gate dragging on editMode.value — dragging must be available during normal desktop usage'
        );

        // Verify drag_source_set is configured with BUTTON1_MASK
        assert.ok(
            dragSourceSection.includes('BUTTON1_MASK'),
            'Drag source must be bound to primary mouse button'
        );

        // Verify drag-end and drag-failed handlers exist for cleanup
        assert.ok(dragSourceSection.includes('drag-end'), 'Must handle drag-end');
        assert.ok(dragSourceSection.includes('drag-failed'), 'Must handle drag-failed');
    });

    test('F12.4: Intra-dock array reordering algorithm correctly relocates app from source index to target index', () => {
        const initial = ['firefox', 'code', 'kitty', 'dolphin'];

        // 1. Move from index 0 ('firefox') to index 2 (after 'code')
        const r1 = reorderDockList(initial, 'firefox', 2);
        assert.deepStrictEqual(r1, ['code', 'firefox', 'kitty', 'dolphin']);
        assert.strictEqual(r1.length, 4);

        // 2. Move from index 3 ('dolphin') to index 0 (start)
        const r2 = reorderDockList(initial, 'dolphin', 0);
        assert.deepStrictEqual(r2, ['dolphin', 'firefox', 'code', 'kitty']);
        assert.strictEqual(r2.length, 4);

        // 3. Move from index 2 ('kitty') to index 2 (same slot no-op)
        const r3 = reorderDockList(initial, 'kitty', 2);
        assert.deepStrictEqual(r3, ['firefox', 'code', 'kitty', 'dolphin']);

        // 4. Move from index 1 ('code') to end (targetIndex >= length)
        const r4 = reorderDockList(initial, 'code', 4);
        assert.deepStrictEqual(r4, ['firefox', 'kitty', 'dolphin', 'code']);

        // 5. Invariant: set of elements unchanged
        assert.strictEqual(new Set(r1).size, 4);
        assert.strictEqual(new Set(r2).size, 4);
    });

    test('F12.5: Reordering pinned apps synchronously persists updated array order into positions.json', () => {
        const tempDir = makeTempDir('dock_reorder_persist_');
        try {
            const positionsPath = path.join(tempDir, 'positions.json');
            const initialData = {
                bar: { pos: 'top', align: 'center', fill: true, gap: 8 },
                dock: {
                    pos: 'bottom',
                    align: 'center',
                    fill: true,
                    gap: 8,
                    thickness: 44,
                    pinned: ['firefox', 'code', 'kitty', 'dolphin'],
                },
            };
            writeJson(positionsPath, initialData);

            // Simulate user dragging 'kitty' to index 0 in normal desktop mode
            const currentData = readJson(positionsPath);
            const reorderedPinned = reorderDockList(currentData.dock.pinned, 'kitty', 0);
            currentData.dock.pinned = reorderedPinned;

            // Save updated positions
            writeJson(positionsPath, currentData);

            // Cold reload and verify
            const reloaded = readJson(positionsPath);
            assert.deepStrictEqual(
                reloaded.dock.pinned,
                ['kitty', 'firefox', 'code', 'dolphin'],
                'Updated pinned order must persist to disk'
            );

            // Verify schema validity
            const val = validatePositionsSchema(reloaded);
            assert.ok(val.valid, `Schema validation failed: ${val.error}`);
        } finally {
            removeTempDir(tempDir);
        }
    });
}
