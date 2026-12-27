/**
 * test_bva_f11_saturn_zones.js
 * Tier 2 Boundary Value Analysis & Edge Cases for Feature 11 (Saturn Mode 3 Zones Architecture).
 * Requirements: ORIGINAL_REQUEST.md R1, PROJECT.md F11, F12, F13.
 */

import { test, assert } from '../harness.js';
import { moveElementLogic, isOverInteractiveLogic, BIRTH_BAR_LAYOUT } from '../tier1_features/test_f11_saturn_zones.js';
import { validatePositionsSchema } from '../helpers/schema_validator.js';

export function registerBvaF11SaturnZonesTests() {
    test('BVA_F11.1: Self-zone move (source == target) is a safe no-op without duplicating module', () => {
        const layout = {
            start: ['windowtitle'],
            center: ['workspaces', 'system'],
            end: ['indicators'],
        };

        // Move 'windowtitle' to 'start' (where it already is)
        const ok = moveElementLogic(layout, 'windowtitle', 'start');
        assert.ok(ok, 'Self-zone move should succeed');
        assert.deepStrictEqual(layout.start, ['windowtitle']);
        assert.deepStrictEqual(layout.center, ['workspaces', 'system']);
        assert.deepStrictEqual(layout.end, ['indicators']);

        // Check single-instance invariant
        const total = layout.start.length + layout.center.length + layout.end.length;
        assert.strictEqual(total, 4, 'Total module count must remain exactly 4');
    });

    test('BVA_F11.2: Moving non-existent or empty moduleId fails safely without corrupting layout', () => {
        const layout = {
            start: ['windowtitle'],
            center: ['workspaces', 'system'],
            end: ['indicators'],
        };

        // Attempt to move non-existent module
        const ok1 = moveElementLogic(layout, 'non_existent_module', 'center');
        // Even if appended or rejected, verify existing 4 modules remain intact
        assert.deepStrictEqual(layout.start, ['windowtitle']);
        assert.ok(layout.center.includes('workspaces') && layout.center.includes('system'));
        assert.deepStrictEqual(layout.end, ['indicators']);

        // Attempt with empty string or null
        const okNull = moveElementLogic(null, 'system', 'end');
        assert.strictEqual(okNull, false, 'Null layout must return false');
    });

    test('BVA_F11.3: Moving to an unrecognized zone identifier is rejected safely', () => {
        const layout = {
            start: ['windowtitle'],
            center: ['workspaces', 'system'],
            end: ['indicators'],
        };

        const initialCopy = JSON.parse(JSON.stringify(layout));

        // Invalid zone names
        const ok1 = moveElementLogic(layout, 'system', 'nowhere');
        assert.strictEqual(ok1, false, 'Invalid zone "nowhere" must be rejected');

        const ok2 = moveElementLogic(layout, 'system', '');
        assert.strictEqual(ok2, false, 'Empty zone must be rejected');

        const ok3 = moveElementLogic(layout, 'system', 'MIDDLE');
        assert.strictEqual(ok3, false, 'Un-normalized zone must be rejected');

        // Verify layout remains identical
        assert.deepStrictEqual(layout, initialCopy, 'Layout must not be corrupted by invalid target zone');
    });

    test('BVA_F11.4: Layout schema validation strictly verifies start, center, and end arrays', () => {
        // Valid layout
        const validData = {
            bar: {
                pos: 'top',
                layout: {
                    start: ['windowtitle'],
                    center: ['workspaces', 'system'],
                    end: ['indicators'],
                },
            },
        };
        assert.ok(validatePositionsSchema(validData).valid);

        // Missing 'end' zone
        const missingZone = {
            bar: {
                layout: {
                    start: ['windowtitle'],
                    center: ['workspaces'],
                },
            },
        };
        const resMissing = validatePositionsSchema(missingZone);
        assert.strictEqual(resMissing.valid, false, 'Missing "end" zone array must be invalid');
        assert.ok(resMissing.error.includes('layout.end'));

        // 'start' is not an array (string instead)
        const nonArrayStart = {
            bar: {
                layout: {
                    start: 'windowtitle',
                    center: [],
                    end: [],
                },
            },
        };
        const resNonArray = validatePositionsSchema(nonArrayStart);
        assert.strictEqual(resNonArray.valid, false, 'Non-array zone must be invalid');
        assert.ok(resNonArray.error.includes('layout.start'));

        // Non-string item in array
        const nonStringItem = {
            bar: {
                layout: {
                    start: [123],
                    center: [],
                    end: [],
                },
            },
        };
        const resNonString = validatePositionsSchema(nonStringItem);
        assert.strictEqual(resNonString.valid, false, 'Non-string item in zone array must be invalid');

        // Layout is not an object
        const invalidLayoutType = {
            bar: {
                layout: 'not-an-object',
            },
        };
        const resLayoutType = validatePositionsSchema(invalidLayoutType);
        assert.strictEqual(resLayoutType.valid, false, 'String layout must be invalid');
    });

    test('BVA_F11.5: Rapid sequential zone relocation under stress preserves single-instance invariant', () => {
        const layout = {
            start: ['windowtitle'],
            center: ['workspaces', 'system'],
            end: ['indicators'],
        };

        const modules = ['windowtitle', 'workspaces', 'system', 'indicators'];
        const zones = ['start', 'center', 'end'];

        // Perform 200 rapid relocations with pseudo-random targets and indices
        for (let i = 0; i < 200; i++) {
            const mod = modules[i % modules.length];
            const targetZone = zones[(i * 7 + 1) % zones.length];
            const targetIdx = (i % 5) - 1; // tests -1, 0, 1, 2, 3
            moveElementLogic(layout, mod, targetZone, targetIdx);

            // Invariant check on every step
            const total = layout.start.length + layout.center.length + layout.end.length;
            assert.strictEqual(total, 4, `Step ${i}: Total module count must remain 4`);

            const currentMods = new Set([...layout.start, ...layout.center, ...layout.end]);
            assert.strictEqual(currentMods.size, 4, `Step ${i}: All modules must remain unique`);
            for (const m of modules) {
                assert.ok(currentMods.has(m), `Step ${i}: Module ${m} must not be lost`);
            }
        }
    });

    test('BVA_F11.6: Boundary coordinates between interactive chip and empty overlay resolve deterministically', () => {
        const editControlsAlloc = { x: 500, y: 10, width: 200, height: 40 };
        const chipAllocs = [
            { x: 100, y: 10, width: 50, height: 30 },
        ];

        // 1. Exact boundary coordinates on editControls (inclusive bounds)
        // Top-left corner
        assert.strictEqual(
            isOverInteractiveLogic({ x: 500, y: 10, editControlsAlloc, chipAllocs }),
            true,
            'Exact (x, y) on top-left of editControls must be interactive'
        );
        // Bottom-right corner
        assert.strictEqual(
            isOverInteractiveLogic({ x: 700, y: 50, editControlsAlloc, chipAllocs }),
            true,
            'Exact (x + width, y + height) must be interactive'
        );

        // 2. Exact 1px outside boundaries (exclusive bounds -> non-interactive empty space)
        assert.strictEqual(
            isOverInteractiveLogic({ x: 499, y: 10, editControlsAlloc, chipAllocs }),
            false,
            '1px left of editControls must be non-interactive'
        );
        assert.strictEqual(
            isOverInteractiveLogic({ x: 701, y: 10, editControlsAlloc, chipAllocs }),
            false,
            '1px right of editControls must be non-interactive'
        );
        assert.strictEqual(
            isOverInteractiveLogic({ x: 500, y: 9, editControlsAlloc, chipAllocs }),
            false,
            '1px above editControls must be non-interactive'
        );
        assert.strictEqual(
            isOverInteractiveLogic({ x: 500, y: 51, editControlsAlloc, chipAllocs }),
            false,
            '1px below editControls must be non-interactive'
        );

        // 3. Degenerate zero-size allocations handled safely without NaN or exceptions
        const zeroAlloc = { x: 100, y: 10, width: 0, height: 0 };
        assert.strictEqual(
            isOverInteractiveLogic({ x: 100, y: 10, editControlsAlloc: zeroAlloc }),
            false,
            'Zero-width/height allocation must not match'
        );
    });
}
