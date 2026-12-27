#!/usr/bin/env node
/**
 * tests/test_m1_layout_adversarial.js
 * Adversarial Empirical Verification Suite for Milestone M1 (F11, F12, F13).
 * Author: challenger_m1_new_2 (Empirical Challenger)
 *
 * Focus:
 * 1. moveElement: Exhaustive cross-zone permutations, boundary indices (-99, -1, 0, 1, 999),
 *    and strict 4-module invariant (no duplication, no loss).
 * 2. resetToBirthLayout: Layout randomizations, deep equality with BIRTH_BAR_LAYOUT,
 *    and immutability/isolation checks.
 * 3. normalizePositionPatch: Stress-testing with invalid payloads (null, [], mixed types,
 *    prototype pollution, corrupted arrays) guaranteeing pure string arrays.
 * 4. High-frequency random walk fuzzing (10,000 steps).
 * 5. Event conflict elimination & Wayland pointer grab architectural assertions.
 */

import assert from 'node:assert';
import fs from 'node:fs';
import path from 'node:path';
import os from 'node:os';

const PROJECT_ROOT = path.resolve(import.meta.dirname, '..');
const BAR_MAIN_PATH = path.join(PROJECT_ROOT, 'modules/bar/main.js');
const BAR_POSITIONS_PATH = path.join(PROJECT_ROOT, 'modules/bar/positions.js');
const BAR_PANEL_PATH = path.join(PROJECT_ROOT, 'modules/bar/panel.js');

const EXPECTED_MODULES = ['windowtitle', 'workspaces', 'system', 'indicators'];

// ---------------------------------------------------------------------------
// Dynamic Module Loader (Mocks AGS/GJS dependencies to test real production code)
// ---------------------------------------------------------------------------

async function loadProductionPositions() {
    const raw = fs.readFileSync(BAR_POSITIONS_PATH, 'utf8');
    const lines = raw.split('\n');
    const cleanLines = [];

    for (const line of lines) {
        if (line.includes('const { GLib } = imports.gi;')) {
            cleanLines.push('const GLib = { get_user_config_dir: () => "/tmp", get_user_state_dir: () => "/tmp", file_get_contents: () => [false, null], file_set_contents: () => true };');
        } else if (line.startsWith('import ')) {
            let namesPart = line.substring(7, line.indexOf(' from ')).trim();
            if (namesPart.startsWith('{') && namesPart.endsWith('}')) {
                const names = namesPart.slice(1, -1).split(',').map(n => n.trim().split(' as ')[0]).filter(Boolean);
                cleanLines.push(names.map(n => 'const ' + n + ' = {};').join(' '));
            } else if (namesPart.startsWith('* as ')) {
                cleanLines.push('const ' + namesPart.slice(5).trim() + ' = {};');
            } else {
                cleanLines.push('const ' + namesPart.trim() + ' = {};');
            }
        } else {
            cleanLines.push(line);
        }
    }

    const tmpFile = path.join(os.tmpdir(), `pos_${Date.now()}_${Math.random().toString(36).substring(2)}.mjs`);
    fs.writeFileSync(tmpFile, cleanLines.join('\n'));
    try {
        return await import(tmpFile);
    } finally {
        try { fs.unlinkSync(tmpFile); } catch (_) {}
    }
}

async function loadProductionBarPanel() {
    const raw = fs.readFileSync(BAR_MAIN_PATH, 'utf8');
    const lines = raw.split('\n');
    const cleanLines = [];

    for (const line of lines) {
        if (line.includes('const { GLib } = imports.gi;')) {
            cleanLines.push('const GLib = undefined;');
        } else if (line.startsWith('import ')) {
            if (line.includes('positions.js')) {
                cleanLines.push('const BIRTH_BAR_LAYOUT = { start: ["windowtitle"], center: ["workspaces", "system"], end: ["indicators"] }; const savePositions = (k, v) => {};');
            } else if (line.includes('orientation.js')) {
                cleanLines.push('const isVertical = (p) => p === "left" || p === "right";');
            } else if (line.includes('panel.js')) {
                cleanLines.push('class Panel { constructor() {} }');
            } else {
                let namesPart = line.substring(7, line.indexOf(' from ')).trim();
                if (namesPart.startsWith('{') && namesPart.endsWith('}')) {
                    const names = namesPart.slice(1, -1).split(',').map(n => n.trim().split(' as ')[0]).filter(Boolean);
                    cleanLines.push(names.map(n => 'const ' + n + ' = {};').join(' '));
                } else if (namesPart.startsWith('* as ')) {
                    cleanLines.push('const ' + namesPart.slice(5).trim() + ' = {};');
                } else {
                    cleanLines.push('const ' + namesPart.trim() + ' = {};');
                }
            }
        } else {
            cleanLines.push(line);
        }
    }

    const tmpFile = path.join(os.tmpdir(), `bar_${Date.now()}_${Math.random().toString(36).substring(2)}.mjs`);
    fs.writeFileSync(tmpFile, cleanLines.join('\n'));
    try {
        return await import(tmpFile);
    } finally {
        try { fs.unlinkSync(tmpFile); } catch (_) {}
    }
}

// ---------------------------------------------------------------------------
// Test Runner Infrastructure
// ---------------------------------------------------------------------------

let testCount = 0;
let passCount = 0;
let failCount = 0;
const failures = [];

function runTest(name, fn) {
    testCount++;
    try {
        fn();
        passCount++;
        console.log(`  ✓ PASS: ${name}`);
    } catch (err) {
        failCount++;
        failures.push({ name, err });
        console.log(`  ✗ FAIL: ${name}`);
        console.log(`    ↳ ${err.message}`);
    }
}

// ---------------------------------------------------------------------------
// Invariant Verification Helper
// ---------------------------------------------------------------------------

function assertBarLayoutInvariant(layout, context = '') {
    assert.ok(layout, `Layout must exist (${context})`);
    assert.ok(Array.isArray(layout.start), `start must be an array (${context})`);
    assert.ok(Array.isArray(layout.center), `center must be an array (${context})`);
    assert.ok(Array.isArray(layout.end), `end must be an array (${context})`);

    const allModules = [...layout.start, ...layout.center, ...layout.end];

    // Check count
    assert.strictEqual(
        allModules.length,
        EXPECTED_MODULES.length,
        `Total module count must be exactly ${EXPECTED_MODULES.length}, got ${allModules.length}: ${JSON.stringify(layout)} (${context})`
    );

    // Check uniqueness (no duplicates)
    const set = new Set(allModules);
    assert.strictEqual(
        set.size,
        allModules.length,
        `Duplicate module detected in layout: ${JSON.stringify(layout)} (${context})`
    );

    // Check all expected modules are present (no lost modules)
    for (const mod of EXPECTED_MODULES) {
        assert.ok(
            set.has(mod),
            `Missing expected module '${mod}' in layout: ${JSON.stringify(layout)} (${context})`
        );
    }
}

// ---------------------------------------------------------------------------
// Main Test Execution
// ---------------------------------------------------------------------------

async function main() {
    console.log('============================================================');
    console.log('  EMPIRICAL ADVERSARIAL STRESS SUITE: MILESTONE M1 (BAR)    ');
    console.log('============================================================\n');

    const positionsMod = await loadProductionPositions();
    const barMod = await loadProductionBarPanel();

    const { BIRTH_BAR_LAYOUT, normalizePositionPatch } = positionsMod;
    const { BarPanel } = barMod;

    // Helper to create a fresh mock BarPanel instance
    function createMockBar(initialLayout = null) {
        const bar = Object.create(BarPanel.prototype);
        bar.id = 'bar';
        bar.state = {
            value: {
                pos: 'top',
                layout: initialLayout
                    ? JSON.parse(JSON.stringify(initialLayout))
                    : {
                          start: [...BIRTH_BAR_LAYOUT.start],
                          center: [...BIRTH_BAR_LAYOUT.center],
                          end: [...BIRTH_BAR_LAYOUT.end],
                      },
            },
        };
        bar.rebuildSlots = () => {};
        bar.renderThreeZones = () => {};
        bar.refreshElementsSubmenu = () => {};
        bar.showThicknessOSD = () => {};
        return bar;
    }

    // =======================================================================
    // SUITE 1: moveElement Permutations & Invariants
    // =======================================================================
    console.log('\n--- [Suite 1: moveElement Permutations & Invariants] ---');

    runTest('1.1: Initial birth layout satisfies 4-module invariant', () => {
        const bar = createMockBar();
        assertBarLayoutInvariant(bar.state.value.layout, 'Initial Birth');
        assert.deepStrictEqual(bar.state.value.layout, BIRTH_BAR_LAYOUT);
    });

    const targetIndices = [-1, 0, 1, -99, 999];
    const zones = ['start', 'center', 'end'];

    for (const targetIndex of targetIndices) {
        runTest(`1.2: Exhaustive permutation across zones with targetIndex = ${targetIndex}`, () => {
            const bar = createMockBar();
            for (const mod of EXPECTED_MODULES) {
                for (const targetZone of zones) {
                    bar.moveElement(mod, targetZone, targetIndex);
                    assertBarLayoutInvariant(bar.state.value.layout, `move(${mod} -> ${targetZone} @ ${targetIndex})`);
                    // Assert the element is in targetZone
                    assert.ok(
                        bar.state.value.layout[targetZone].includes(mod),
                        `Module '${mod}' must be in target zone '${targetZone}'`
                    );
                }
            }
        });
    }

    runTest('1.3: Specific boundary placement: targetIndex = 0 prepends to start of zone', () => {
        const bar = createMockBar();
        // Move 'indicators' to 'start' at index 0
        bar.moveElement('indicators', 'start', 0);
        assertBarLayoutInvariant(bar.state.value.layout, 'prepend 0');
        assert.strictEqual(bar.state.value.layout.start[0], 'indicators');
        assert.strictEqual(bar.state.value.layout.start[1], 'windowtitle');
    });

    runTest('1.4: Specific boundary placement: targetIndex = 1 inserts at second position', () => {
        const bar = createMockBar();
        // center initially has ['workspaces', 'system']
        // Move 'windowtitle' to 'center' at index 1
        bar.moveElement('windowtitle', 'center', 1);
        assertBarLayoutInvariant(bar.state.value.layout, 'insert 1');
        assert.strictEqual(bar.state.value.layout.center[0], 'workspaces');
        assert.strictEqual(bar.state.value.layout.center[1], 'windowtitle');
        assert.strictEqual(bar.state.value.layout.center[2], 'system');
    });

    runTest('1.5: Out-of-bounds targetIndex = -99 falls back to append', () => {
        const bar = createMockBar();
        bar.moveElement('windowtitle', 'center', -99);
        assertBarLayoutInvariant(bar.state.value.layout, 'OOB -99');
        const c = bar.state.value.layout.center;
        assert.strictEqual(c[c.length - 1], 'windowtitle', 'Should append to end of center');
    });

    runTest('1.6: Out-of-bounds targetIndex = 999 falls back to append', () => {
        const bar = createMockBar();
        bar.moveElement('windowtitle', 'end', 999);
        assertBarLayoutInvariant(bar.state.value.layout, 'OOB 999');
        const e = bar.state.value.layout.end;
        assert.strictEqual(e[e.length - 1], 'windowtitle', 'Should append to end of end');
    });

    runTest('1.7: Intra-zone reordering: swap order within center zone', () => {
        const bar = createMockBar();
        // Initial center: ['workspaces', 'system']
        bar.moveElement('system', 'center', 0);
        assertBarLayoutInvariant(bar.state.value.layout, 'intra center swap');
        assert.deepStrictEqual(bar.state.value.layout.center, ['system', 'workspaces']);

        // Swap back
        bar.moveElement('workspaces', 'center', 0);
        assertBarLayoutInvariant(bar.state.value.layout, 'intra center swap back');
        assert.deepStrictEqual(bar.state.value.layout.center, ['workspaces', 'system']);
    });

    runTest('1.8: All 4 modules packed into a single zone', () => {
        const bar = createMockBar();
        for (const mod of EXPECTED_MODULES) {
            bar.moveElement(mod, 'start', -1);
        }
        assertBarLayoutInvariant(bar.state.value.layout, 'all in start');
        assert.strictEqual(bar.state.value.layout.start.length, 4);
        assert.strictEqual(bar.state.value.layout.center.length, 0);
        assert.strictEqual(bar.state.value.layout.end.length, 0);

        // Move all to end in reverse order
        for (let i = EXPECTED_MODULES.length - 1; i >= 0; i--) {
            bar.moveElement(EXPECTED_MODULES[i], 'end', -1);
        }
        assertBarLayoutInvariant(bar.state.value.layout, 'all in end');
        assert.strictEqual(bar.state.value.layout.start.length, 0);
        assert.strictEqual(bar.state.value.layout.center.length, 0);
        assert.strictEqual(bar.state.value.layout.end.length, 4);
    });

    runTest('1.9: Invalid targetZone rejects mutation and preserves existing layout', () => {
        const bar = createMockBar();
        const before = JSON.stringify(bar.state.value.layout);
        bar.moveElement('windowtitle', 'invalid_zone', 0);
        bar.moveElement('windowtitle', null, 0);
        bar.moveElement('windowtitle', undefined, 0);
        bar.moveElement('windowtitle', '', 0);
        const after = JSON.stringify(bar.state.value.layout);
        assert.strictEqual(before, after, 'Layout must not change on invalid targetZone');
        assertBarLayoutInvariant(bar.state.value.layout, 'after invalid targetZone');
    });

    runTest('1.10: Non-number targetIndex (NaN, null, undefined, string) falls back to append', () => {
        const bar = createMockBar();
        bar.moveElement('windowtitle', 'center', NaN);
        assertBarLayoutInvariant(bar.state.value.layout, 'NaN targetIndex');
        assert.strictEqual(bar.state.value.layout.center[bar.state.value.layout.center.length - 1], 'windowtitle');

        bar.moveElement('indicators', 'center', '0');
        assertBarLayoutInvariant(bar.state.value.layout, 'string targetIndex');
        assert.strictEqual(bar.state.value.layout.center[bar.state.value.layout.center.length - 1], 'indicators');

        bar.moveElement('system', 'center', null);
        assertBarLayoutInvariant(bar.state.value.layout, 'null targetIndex');
        assert.strictEqual(bar.state.value.layout.center[bar.state.value.layout.center.length - 1], 'system');
    });

    // =======================================================================
    // SUITE 2: resetToBirthLayout Correctness & Immutability
    // =======================================================================
    console.log('\n--- [Suite 2: resetToBirthLayout Correctness & Immutability] ---');

    runTest('2.1: resetToBirthLayout restores layout after complex permutations', () => {
        const bar = createMockBar();
        // Scramble layout
        bar.moveElement('windowtitle', 'end', 0);
        bar.moveElement('indicators', 'start', 0);
        bar.moveElement('workspaces', 'end', -1);
        bar.moveElement('system', 'start', -1);
        assert.notDeepStrictEqual(bar.state.value.layout, BIRTH_BAR_LAYOUT);

        bar.resetToBirthLayout();
        assert.deepStrictEqual(bar.state.value.layout, BIRTH_BAR_LAYOUT);
        assertBarLayoutInvariant(bar.state.value.layout, 'post-reset');
    });

    runTest('2.2: resetToBirthLayout restores from completely empty zones', () => {
        const bar = createMockBar({ start: [], center: [], end: [] });
        bar.resetToBirthLayout();
        assert.deepStrictEqual(bar.state.value.layout, BIRTH_BAR_LAYOUT);
        assertBarLayoutInvariant(bar.state.value.layout, 'reset from empty');
    });

    runTest('2.3: resetToBirthLayout is idempotent over repeated calls', () => {
        const bar = createMockBar();
        bar.moveElement('system', 'start', 0);
        for (let i = 0; i < 10; i++) {
            bar.resetToBirthLayout();
            assert.deepStrictEqual(bar.state.value.layout, BIRTH_BAR_LAYOUT);
        }
    });

    runTest('2.4: Immutability / Clone Isolation: mutating bar layout does NOT mutate BIRTH_BAR_LAYOUT constant', () => {
        const bar = createMockBar();
        bar.resetToBirthLayout();
        bar.state.value.layout.start.push('MALICIOUS_MOD');
        bar.state.value.layout.center.length = 0;

        assert.strictEqual(BIRTH_BAR_LAYOUT.start.length, 1);
        assert.strictEqual(BIRTH_BAR_LAYOUT.start[0], 'windowtitle');
        assert.strictEqual(BIRTH_BAR_LAYOUT.center.length, 2);
        assert.strictEqual(BIRTH_BAR_LAYOUT.end.length, 1);
    });

    // =======================================================================
    // SUITE 3: normalizePositionPatch Schema Stress Testing
    // =======================================================================
    console.log('\n--- [Suite 3: normalizePositionPatch Schema Stress Testing] ---');

    runTest('3.1: Non-object or null patches return clean empty object', () => {
        assert.deepStrictEqual(normalizePositionPatch(null), {});
        assert.deepStrictEqual(normalizePositionPatch(undefined), {});
        assert.deepStrictEqual(normalizePositionPatch(123), {});
        assert.deepStrictEqual(normalizePositionPatch(true), {});
        assert.deepStrictEqual(normalizePositionPatch('TOP'), { pos: 'top' });
    });

    runTest('3.2: layout = null or layout = [] deletes layout key', () => {
        const p1 = normalizePositionPatch({ layout: null });
        assert.strictEqual(p1.layout, undefined, 'layout = null should be deleted');

        const p2 = normalizePositionPatch({ layout: [] });
        assert.strictEqual(p2.layout, undefined, 'layout = [] should be deleted');

        const p3 = normalizePositionPatch({ layout: 'not_an_object' });
        assert.strictEqual(p3.layout, undefined, 'layout = string should be deleted');

        const p4 = normalizePositionPatch({ layout: false });
        assert.strictEqual(p4.layout, undefined, 'layout = false should be deleted');

        const p5 = normalizePositionPatch({ layout: 0 });
        assert.strictEqual(p5.layout, undefined, 'layout = 0 should be deleted');
    });

    runTest('3.3: Dispatch required case: layout = { start: "string", center: 123, end: [null, undefined, {}, "indicators"] }', () => {
        const input = {
            layout: {
                start: 'string',
                center: 123,
                end: [null, undefined, {}, 'indicators'],
            },
        };
        const output = normalizePositionPatch(input);
        assert.ok(output.layout, 'output.layout must exist');
        assert.deepStrictEqual(output.layout.start, [], 'Non-array start zone normalized to empty array');
        assert.deepStrictEqual(output.layout.center, [], 'Non-array center zone normalized to empty array');
        assert.deepStrictEqual(output.layout.end, ['indicators'], 'end zone filters out non-strings leaving pure strings');

        // Verify pure string invariant
        for (const zone of ['start', 'center', 'end']) {
            assert.ok(Array.isArray(output.layout[zone]), `${zone} must be an array`);
            for (const item of output.layout[zone]) {
                assert.strictEqual(typeof item, 'string', `${zone} items must be pure strings`);
            }
        }
    });

    runTest('3.4: Deeply contaminated zone arrays (symbols, functions, numbers, booleans)', () => {
        const input = {
            layout: {
                start: ['windowtitle', Symbol('test'), () => {}, 42, false],
                center: [null, 'workspaces', {}, undefined, 'system'],
                end: [NaN, Infinity, 'indicators', true, new Date()],
            },
        };
        const output = normalizePositionPatch(input);
        assert.deepStrictEqual(output.layout.start, ['windowtitle']);
        assert.deepStrictEqual(output.layout.center, ['workspaces', 'system']);
        assert.deepStrictEqual(output.layout.end, ['indicators']);

        for (const zone of ['start', 'center', 'end']) {
            for (const item of output.layout[zone]) {
                assert.strictEqual(typeof item, 'string');
            }
        }
    });

    runTest('3.5: Missing zones are safely initialized to empty arrays', () => {
        const input = {
            layout: {
                start: ['windowtitle'],
            },
        };
        const output = normalizePositionPatch(input);
        assert.deepStrictEqual(output.layout, {
            start: ['windowtitle'],
            center: [],
            end: [],
        });
    });

    runTest('3.6: Extra / rogue zone properties are stripped away', () => {
        const input = {
            layout: {
                start: ['windowtitle'],
                center: ['workspaces', 'system'],
                end: ['indicators'],
                rogueZone: ['hacked_module'],
                extra: 999,
            },
        };
        const output = normalizePositionPatch(input);
        assert.deepStrictEqual(Object.keys(output.layout).sort(), ['center', 'end', 'start']);
        assert.strictEqual(output.layout.rogueZone, undefined);
    });

    runTest('3.7: Full Saturn patch validation (pos, align, thickness, pinned, layout)', () => {
        const input = {
            pos: 'BOTTOM',
            align: 'CENTER',
            thickness: '60.7',
            pinned: ['app1', 123, null, 'app2'],
            layout: {
                start: ['windowtitle'],
                center: ['workspaces', 'system'],
                end: ['indicators'],
            },
        };
        const output = normalizePositionPatch(input);
        assert.strictEqual(output.pos, 'bottom');
        assert.strictEqual(output.align, 'center');
        assert.strictEqual(output.thickness, 61);
        assert.deepStrictEqual(output.pinned, ['app1', 'app2']);
        assert.deepStrictEqual(output.layout, {
            start: ['windowtitle'],
            center: ['workspaces', 'system'],
            end: ['indicators'],
        });
    });

    // =======================================================================
    // SUITE 4: High-Frequency Fuzzing & Random Walk (10,000 steps)
    // =======================================================================
    console.log('\n--- [Suite 4: High-Frequency Fuzzing & Random Walk (10,000 steps)] ---');

    runTest('4.1: 10,000 randomized operations maintain invariant at every single step', () => {
        const bar = createMockBar();
        const randomIndices = [-999, -99, -1, 0, 1, 2, 3, 4, 99, 999, NaN, undefined, null];
        const steps = 10000;

        for (let i = 0; i < steps; i++) {
            const randomMod = EXPECTED_MODULES[Math.floor(Math.random() * EXPECTED_MODULES.length)];
            const randomZone = zones[Math.floor(Math.random() * zones.length)];
            const randomIdx = randomIndices[Math.floor(Math.random() * randomIndices.length)];

            bar.moveElement(randomMod, randomZone, randomIdx);
            assertBarLayoutInvariant(bar.state.value.layout, `Fuzz Step ${i}`);

            // Periodically reset layout
            if (i > 0 && i % 1000 === 0) {
                bar.resetToBirthLayout();
                assert.deepStrictEqual(bar.state.value.layout, BIRTH_BAR_LAYOUT, `Reset at step ${i}`);
                assertBarLayoutInvariant(bar.state.value.layout, `Post-Reset Step ${i}`);
            }
        }
    });

    // =======================================================================
    // SUITE 5: Event Conflict Elimination & Panel Architecture Invariants
    // =======================================================================
    console.log('\n--- [Suite 5: Event Conflict Elimination & Architecture Invariants] ---');

    runTest('5.1: panel.js isOverInteractive does NOT contain whole-bar checkIn(this.threeZonesBox)', () => {
        const panelCode = fs.readFileSync(BAR_PANEL_PATH, 'utf8');
        const match = panelCode.includes('checkIn(this.threeZonesBox)');
        assert.strictEqual(match, false, 'isOverInteractive must not contain checkIn(this.threeZonesBox)');
    });

    runTest('5.2: panel.js detectTargetEdge prioritizes displacement vector over static snap margins', () => {
        const panelCode = fs.readFileSync(BAR_PANEL_PATH, 'utf8');
        const distSqIndex = panelCode.indexOf('MIN_INTENT_THRESHOLD');
        const snapMarginIndex = panelCode.indexOf('snapMarginX');
        assert.ok(distSqIndex !== -1, 'MIN_INTENT_THRESHOLD must be defined');
        assert.ok(snapMarginIndex !== -1, 'snapMarginX must be defined');
        assert.ok(
            distSqIndex < snapMarginIndex,
            'Displacement vector intent check must appear BEFORE absolute screen margin checks'
        );
    });

    runTest('5.3: panel.js implements Gdk.Seat pointer grab and cleanupDrag', () => {
        const panelCode = fs.readFileSync(BAR_PANEL_PATH, 'utf8');
        assert.ok(panelCode.includes('get_default_seat()'), 'Must acquire Gdk seat');
        assert.ok(panelCode.includes('seat.grab('), 'Must grab pointer via seat.grab');
        assert.ok(panelCode.includes('cleanupDrag()'), 'Must define cleanupDrag()');
        assert.ok(panelCode.includes('seat.ungrab()'), 'Must ungrab pointer via seat.ungrab');
    });

    runTest('5.4: panel.js packs threeZonesBox as full-width CenterBox in overlayContent', () => {
        const panelCode = fs.readFileSync(BAR_PANEL_PATH, 'utf8');
        assert.ok(panelCode.includes('this.threeZonesBox = Widget.CenterBox'), 'threeZonesBox must be a CenterBox');
        assert.ok(panelCode.includes('startWidget: this.startZoneBox'), 'startWidget must be startZoneBox');
        assert.ok(panelCode.includes('centerWidget: this.centerZoneContainer'), 'centerWidget must be centerZoneContainer');
        assert.ok(panelCode.includes('endWidget: this.endZoneBox'), 'endWidget must be endZoneBox');
    });

    runTest('5.5: main.js renderThreeZones provides intra-zone (‹/›) and inter-zone («/») reordering', () => {
        const mainCode = fs.readFileSync(BAR_MAIN_PATH, 'utf8');
        assert.ok(mainCode.includes('bar-edit-chip-arrow-intra'), 'Must contain intra-zone reordering buttons');
        assert.ok(mainCode.includes('bar-edit-chip-arrow-zone'), 'Must contain inter-zone transfer buttons');
        assert.ok(mainCode.includes('this.elementChipWidgets.push'), 'All chip arrow buttons must be registered in elementChipWidgets');
    });

    // -----------------------------------------------------------------------
    // Summary
    // -----------------------------------------------------------------------
    console.log('\n============================================================');
    console.log('ADVERSARIAL STRESS TEST SUMMARY:');
    console.log(`  Total  : ${testCount}`);
    console.log(`  Passed : ${passCount} (${((passCount / testCount) * 100).toFixed(1)}%)`);
    console.log(`  Failed : ${failCount}`);
    console.log('============================================================\n');

    if (failCount > 0) {
        console.error('FAILURES:');
        for (const f of failures) {
            console.error(`- ${f.name}: ${f.err.message}`);
        }
        process.exit(1);
    } else {
        console.log('VERDICT: ALL ADVERSARIAL STRESS TESTS PASSED (100% APPROVE)');
        process.exit(0);
    }
}

main().catch(err => {
    console.error('Fatal runner error:', err);
    process.exit(1);
});
