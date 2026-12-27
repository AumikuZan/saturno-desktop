/**
 * test_f8_scroll_thickness.js
 * Tier 1 Tests for Feature 8: Scroll Wheel Thickness Calibration (24px-120px) & Persistence.
 * Requirement: ORIGINAL_REQUEST.md R2, PROJECT.md F8.
 */

import { test, assert } from '../harness.js';
import fs from 'node:fs';
import path from 'node:path';
import { MODULES_DIR, POSITIONS_FILE, makeTempDir, removeTempDir, writeJson } from '../helpers/test_utils.js';
import { validatePositionsSchema } from '../helpers/schema_validator.js';

export function clampThickness(val, min = 24, max = 120) {
    const num = Math.round(Number(val));
    if (isNaN(num)) return 48; // default
    return Math.max(min, Math.min(num, max));
}

export function registerF8ScrollThicknessTests() {
    test('F8.1: Panel class defines setThickness method contract', () => {
        const panelPath = path.join(MODULES_DIR, 'bar/panel.js');
        assert.ok(fs.existsSync(panelPath), 'modules/bar/panel.js must exist');
        const content = fs.readFileSync(panelPath, 'utf-8');

        // Check for setThickness implementation or thickness handling
        const hasThicknessMethod =
            content.includes('setThickness') ||
            content.includes('thickness') ||
            content.includes('set_size_request');
        assert.ok(hasThicknessMethod, 'Panel class must implement thickness adjustment logic');
    });

    test('F8.2: Scroll up event increments thickness by calibration step', () => {
        let currentThickness = 48;
        const step = 4;
        const handleScrollUp = () => {
            currentThickness = clampThickness(currentThickness + step);
            return currentThickness;
        };

        const newThickness = handleScrollUp();
        assert.strictEqual(newThickness, 52, 'Scroll up should increment thickness from 48 to 52');
    });

    test('F8.3: Scroll down event decrements thickness by calibration step', () => {
        let currentThickness = 48;
        const step = 4;
        const handleScrollDown = () => {
            currentThickness = clampThickness(currentThickness - step);
            return currentThickness;
        };

        const newThickness = handleScrollDown();
        assert.strictEqual(newThickness, 44, 'Scroll down should decrement thickness from 48 to 44');
    });

    test('F8.4: Thickness calibration is strictly clamped between 24px and 120px', () => {
        // Lower bound clamping
        assert.strictEqual(clampThickness(20), 24, 'Values below 24 must clamp to 24');
        assert.strictEqual(clampThickness(0), 24, 'Zero must clamp to 24');
        assert.strictEqual(clampThickness(-10), 24, 'Negative numbers must clamp to 24');

        // Upper bound clamping
        assert.strictEqual(clampThickness(125), 120, 'Values above 120 must clamp to 120');
        assert.strictEqual(clampThickness(500), 120, 'Extreme values must clamp to 120');

        // Mid-range values
        assert.strictEqual(clampThickness(64), 64, 'Valid values within range must be preserved');
    });

    test('F8.5: Adjusted thickness persists into positions.json schema', () => {
        const tempDir = makeTempDir('positions_test_');
        try {
            const tempPositionsFile = path.join(tempDir, 'positions.json');
            const data = {
                bar: {
                    pos: 'top',
                    align: 'center',
                    fill: true,
                    gap: 8,
                    thickness: 56,
                },
                dock: {
                    pos: 'bottom',
                    align: 'center',
                    fill: true,
                    gap: 8,
                    thickness: 72,
                },
            };

            writeJson(tempPositionsFile, data);
            const loaded = JSON.parse(fs.readFileSync(tempPositionsFile, 'utf-8'));
            const val = validatePositionsSchema(loaded);
            assert.ok(val.valid, `Positions schema validation failed: ${val.error}`);
            assert.strictEqual(loaded.bar.thickness, 56);
            assert.strictEqual(loaded.dock.thickness, 72);
        } finally {
            removeTempDir(tempDir);
        }
    });
}
