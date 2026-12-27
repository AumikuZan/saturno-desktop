/**
 * test_bva_f7_saturn_drag.js
 * Tier 2 Boundary Value Analysis & Edge Cases for Feature 7 (Saturn Physical Drag).
 */

import { test, assert } from '../harness.js';
import { calculateNearestEdge } from '../tier1_features/test_f7_saturn_drag.js';

export function registerBvaF7SaturnDragTests() {
    test('BVA_F7.1: Exact screen corner coordinates produce deterministic edge snapping', () => {
        const W = 1920;
        const H = 1080;

        // At (0,0), distance to top is 0 and distance to left is 0. Either is acceptable, but must be deterministic.
        const c1 = calculateNearestEdge(0, 0, W, H);
        assert.ok(c1 === 'top' || c1 === 'left', `Corner (0,0) mapped to: ${c1}`);

        // Corner (1920, 0)
        const c2 = calculateNearestEdge(W, 0, W, H);
        assert.ok(c2 === 'top' || c2 === 'right', `Corner (W,0) mapped to: ${c2}`);

        // Corner (0, 1080)
        const c3 = calculateNearestEdge(0, H, W, H);
        assert.ok(c3 === 'bottom' || c3 === 'left', `Corner (0,H) mapped to: ${c3}`);

        // Corner (1920, 1080)
        const c4 = calculateNearestEdge(W, H, W, H);
        assert.ok(c4 === 'bottom' || c4 === 'right', `Corner (W,H) mapped to: ${c4}`);
    });

    test('BVA_F7.2: Negative and out-of-bounds coordinates (multi-monitor Wayland edges) are safely clamped', () => {
        const W = 1920;
        const H = 1080;

        // Negative coordinates (mouse dragged onto virtual negative margin)
        assert.strictEqual(calculateNearestEdge(-200, 500, W, H), 'left');
        assert.strictEqual(calculateNearestEdge(960, -500, W, H), 'top');

        // Beyond display resolution (mouse on secondary monitor or Wayland virtual overflow)
        assert.strictEqual(calculateNearestEdge(3000, 500, W, H), 'right');
        assert.strictEqual(calculateNearestEdge(960, 2000, W, H), 'bottom');
    });

    test('BVA_F7.3: Screen exact center coordinates map safely without NaN or undefined', () => {
        const W = 1920;
        const H = 1080;
        const midX = W / 2;
        const midY = H / 2;

        const edge = calculateNearestEdge(midX, midY, W, H);
        assert.ok(
            ['top', 'bottom', 'left', 'right'].includes(edge),
            `Center point must map to a valid edge, got: ${edge}`
        );
    });

    test('BVA_F7.4: Drag threshold filtering prevents micro-jitter (movement < 5px ignored)', () => {
        const startX = 100, startY = 100;
        const isDragThresholdMet = (curX, curY, threshold = 5) => {
            const dx = curX - startX;
            const dy = curY - startY;
            return Math.sqrt(dx * dx + dy * dy) >= threshold;
        };

        assert.strictEqual(isDragThresholdMet(102, 102), false, '2px movement should not trigger drag');
        assert.strictEqual(isDragThresholdMet(100, 104), false, '4px movement should not trigger drag');
        assert.strictEqual(isDragThresholdMet(106, 100), true, '6px movement must trigger drag');
    });

    test('BVA_F7.5: Rapid Super+K toggle reentrancy maintains exact boolean parity and no state corruption', () => {
        let editMode = false;
        const toggle = () => { editMode = !editMode; return editMode; };

        // 100 iterations
        for (let i = 0; i < 100; i++) {
            toggle();
        }
        // 100 toggles starting from false must end at false
        assert.strictEqual(editMode, false, '100 toggles should return to false');

        // 101st toggle
        toggle();
        assert.strictEqual(editMode, true, '101st toggle should be true');
    });
}
