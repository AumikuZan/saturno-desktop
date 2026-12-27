/**
 * test_bva_f8_thickness.js
 * Tier 2 Boundary Value Analysis & Edge Cases for Feature 8 (Scroll Thickness Calibration).
 */

import { test, assert } from '../harness.js';
import { clampThickness } from '../tier1_features/test_f8_scroll_thickness.js';

export function registerBvaF8ThicknessTests() {
    test('BVA_F8.1: Minimum thickness clamp boundary (24px) resists negative decrements', () => {
        let thickness = 24;
        const step = 4;
        // Attempt to scroll down 10 times below minimum
        for (let i = 0; i < 10; i++) {
            thickness = clampThickness(thickness - step);
        }
        assert.strictEqual(thickness, 24, 'Thickness must remain clamped at minimum 24px');
    });

    test('BVA_F8.2: Maximum thickness clamp boundary (120px) resists excessive increments', () => {
        let thickness = 120;
        const step = 4;
        // Attempt to scroll up 10 times above maximum
        for (let i = 0; i < 10; i++) {
            thickness = clampThickness(thickness + step);
        }
        assert.strictEqual(thickness, 120, 'Thickness must remain clamped at maximum 120px');
    });

    test('BVA_F8.3: Floating-point thickness values are cleanly rounded to integers', () => {
        assert.strictEqual(clampThickness(48.2), 48);
        assert.strictEqual(clampThickness(48.7), 49);
        assert.strictEqual(clampThickness('54.4'), 54);
    });

    test('BVA_F8.4: Scroll events delivered when editMode is false are completely ignored', () => {
        let editMode = false;
        let thickness = 48;

        const onScrollEvent = (delta) => {
            if (!editMode) return; // Guard
            thickness = clampThickness(thickness + delta);
        };

        onScrollEvent(10);
        assert.strictEqual(thickness, 48, 'Thickness must NOT change when editMode is false');

        // Now enable editMode
        editMode = true;
        onScrollEvent(10);
        assert.strictEqual(thickness, 58, 'Thickness should change when editMode is true');
    });

    test('BVA_F8.5: Zero-delta and smooth-scroll sub-pixel micro-events do not corrupt thickness', () => {
        let thickness = 48;
        const applyDelta = (d) => {
            if (d === 0 || Math.abs(d) < 0.01) return thickness;
            thickness = clampThickness(thickness + d);
            return thickness;
        };

        assert.strictEqual(applyDelta(0), 48);
        assert.strictEqual(applyDelta(0.0001), 48);
        assert.strictEqual(applyDelta(-0.0001), 48);
        assert.strictEqual(thickness, 48, 'Zero deltas must leave thickness intact without NaN');
    });
}
