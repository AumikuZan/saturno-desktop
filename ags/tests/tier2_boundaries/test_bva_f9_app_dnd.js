/**
 * test_bva_f9_app_dnd.js
 * Tier 2 Boundary Value Analysis & Edge Cases for Feature 9 (App Drag-and-Drop).
 */

import { test, assert } from '../harness.js';
import { transferAppLogic } from '../tier1_features/test_f9_app_dnd.js';

export function registerBvaF9AppDndTests() {
    test('BVA_F9.1: Attempting to transfer a non-existent appId returns false without altering state', () => {
        const state = {
            bar: { pinned: ['terminal'] },
            dock: { pinned: ['firefox'] },
        };

        const res = transferAppLogic(state, 'non_existent_app', 'dock', 'bar');
        assert.strictEqual(res, false, 'Transfer of non-existent app must return false');
        assert.deepStrictEqual(state.dock.pinned, ['firefox']);
        assert.deepStrictEqual(state.bar.pinned, ['terminal']);
    });

    test('BVA_F9.2: Self-panel transfer (source == target) does not duplicate app in pinned array', () => {
        const state = {
            dock: { pinned: ['firefox', 'code'] },
        };

        const res = transferAppLogic(state, 'firefox', 'dock', 'dock');
        assert.ok(res, 'Self transfer may reorder but should succeed');
        assert.strictEqual(
            state.dock.pinned.filter(a => a === 'firefox').length,
            1,
            'App must not appear more than once in pinned array'
        );
    });

    test('BVA_F9.3: Transfer from an empty pinned list is handled safely without exception', () => {
        const state = {
            bar: { pinned: [] },
            dock: { pinned: ['firefox'] },
        };

        const res = transferAppLogic(state, 'anything', 'bar', 'dock');
        assert.strictEqual(res, false, 'Transfer from empty list should fail safely');
        assert.deepStrictEqual(state.bar.pinned, []);
    });

    test('BVA_F9.4: Transferring every app leaves an empty array [] without deleting key', () => {
        const state = {
            dock: { pinned: ['singleApp'] },
            bar: { pinned: [] },
        };

        transferAppLogic(state, 'singleApp', 'dock', 'bar');
        assert.deepStrictEqual(state.dock.pinned, [], 'Source should now be an empty array');
        assert.deepStrictEqual(state.bar.pinned, ['singleApp'], 'Target should contain the transferred app');
    });

    test('BVA_F9.5: Complex desktop IDs with dots, dashes, and reverse-DNS names are preserved intact', () => {
        const complexId = 'com.visualstudio.code-insiders.desktop';
        const state = {
            dock: { pinned: [complexId] },
            bar: { pinned: [] },
        };

        transferAppLogic(state, complexId, 'dock', 'bar');
        assert.strictEqual(state.bar.pinned[0], complexId);
        assert.strictEqual(state.dock.pinned.length, 0);
    });
}
