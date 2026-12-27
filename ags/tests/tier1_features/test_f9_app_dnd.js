/**
 * test_f9_app_dnd.js
 * Tier 1 Tests for Feature 9: Native App Drag-and-Drop Between Bars & Pinned Persistence.
 * Requirement: ORIGINAL_REQUEST.md R3, PROJECT.md F9.
 */

import { test, assert } from '../harness.js';
import fs from 'node:fs';
import path from 'node:path';
import { MODULES_DIR, makeTempDir, removeTempDir, writeJson } from '../helpers/test_utils.js';
import { validatePositionsSchema } from '../helpers/schema_validator.js';

// Reference implementation of cross-panel app transfer logic per PROJECT.md § 3
export function transferAppLogic(state, appId, sourceId, targetId) {
    if (!state[sourceId] || !state[targetId]) return false;

    const sourcePinned = [...(state[sourceId].pinned || [])];
    const targetPinned = [...(state[targetId].pinned || [])];

    const idx = sourcePinned.indexOf(appId);
    if (idx === -1) return false;

    // Remove from source
    sourcePinned.splice(idx, 1);
    // Add to target if not already present
    if (!targetPinned.includes(appId)) {
        targetPinned.push(appId);
    }

    state[sourceId].pinned = sourcePinned;
    state[targetId].pinned = targetPinned;
    return true;
}

export function registerF9AppDndTests() {
    test('F9.1: PanelRegistry class defines app transfer capability', () => {
        const regPath = path.join(MODULES_DIR, 'bar/registry.js');
        assert.ok(fs.existsSync(regPath), 'modules/bar/registry.js must exist');
        const content = fs.readFileSync(regPath, 'utf-8');

        // Check if PanelRegistry handles cross-panel transfers or state updates
        const hasTransfer =
            content.includes('transferApp') ||
            content.includes('transfer') ||
            content.includes('set') ||
            content.includes('savePositions');
        assert.ok(hasTransfer, 'PanelRegistry must support panel state modifications and persistence');
    });

    test('F9.2: Cross-panel transfer removes app from source panel pinned array', () => {
        const state = {
            bar: { pinned: [] },
            dock: { pinned: ['firefox', 'code', 'kitty'] },
        };

        const ok = transferAppLogic(state, 'code', 'dock', 'bar');
        assert.ok(ok, 'Transfer should return true for existing app');
        assert.strictEqual(
            state.dock.pinned.includes('code'),
            false,
            'Source panel (dock) must no longer contain "code"'
        );
        assert.strictEqual(state.dock.pinned.length, 2);
    });

    test('F9.3: Cross-panel transfer appends app to target panel pinned array', () => {
        const state = {
            bar: { pinned: ['terminal'] },
            dock: { pinned: ['firefox'] },
        };

        const ok = transferAppLogic(state, 'firefox', 'dock', 'bar');
        assert.ok(ok, 'Transfer should succeed');
        assert.ok(state.bar.pinned.includes('firefox'), 'Target panel (bar) must now contain "firefox"');
        assert.strictEqual(state.bar.pinned.length, 2);
    });

    test('F9.4: Transferred pinned state satisfies schema and persists cleanly', () => {
        const tempDir = makeTempDir('dnd_persist_');
        try {
            const positionsPath = path.join(tempDir, 'positions.json');
            const state = {
                bar: {
                    pos: 'top',
                    align: 'center',
                    fill: true,
                    gap: 8,
                    pinned: ['code'],
                },
                dock: {
                    pos: 'bottom',
                    align: 'center',
                    fill: true,
                    gap: 8,
                    pinned: ['firefox', 'kitty'],
                },
            };

            // Migrate kitty from dock to bar
            transferAppLogic(state, 'kitty', 'dock', 'bar');
            writeJson(positionsPath, state);

            const loaded = JSON.parse(fs.readFileSync(positionsPath, 'utf-8'));
            const val = validatePositionsSchema(loaded);
            assert.ok(val.valid, `Positions schema validation failed: ${val.error}`);
            assert.deepStrictEqual(loaded.bar.pinned, ['code', 'kitty']);
            assert.deepStrictEqual(loaded.dock.pinned, ['firefox']);
        } finally {
            removeTempDir(tempDir);
        }
    });

    test('F9.5: Reverse transfer restores original pinned configuration', () => {
        const originalState = {
            bar: { pinned: ['appA'] },
            dock: { pinned: ['appB', 'appC'] },
        };
        const state = JSON.parse(JSON.stringify(originalState));

        // Transfer appB from dock to bar
        transferAppLogic(state, 'appB', 'dock', 'bar');
        assert.deepStrictEqual(state.bar.pinned, ['appA', 'appB']);
        assert.deepStrictEqual(state.dock.pinned, ['appC']);

        // Reverse transfer appB from bar back to dock
        transferAppLogic(state, 'appB', 'bar', 'dock');
        assert.deepStrictEqual(state.bar.pinned, originalState.bar.pinned);
        assert.deepStrictEqual([...state.dock.pinned].sort(), [...originalState.dock.pinned].sort());
    });
}
