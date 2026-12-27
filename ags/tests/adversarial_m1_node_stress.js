#!/usr/bin/env node
/**
 * tests/adversarial_m1_node_stress.js
 * Empirical Adversarial Stress Test Suite for Milestone M1 (modules/bar/panel.js).
 * Focus: detectTargetEdge directional vector stress, BVA thresholds, coordinate clamping, and AST invariants.
 */

import fs from 'node:fs';
import path from 'node:path';
import assert from 'node:assert';

console.log('============================================================');
console.log('   EMPIRICAL ADVERSARIAL STRESS TEST: MILESTONE M1 PANEL    ');
console.log('============================================================\n');

let passCount = 0;
let failCount = 0;

function runTest(name, fn) {
    try {
        fn();
        console.log(`  ✓ PASS: ${name}`);
        passCount++;
    } catch (err) {
        console.error(`  ✗ FAIL: ${name}`);
        console.error(`    ↳ ${err.message}`);
        failCount++;
    }
}

// 1. Extract exact functions from modules/bar/panel.js
const panelPath = path.resolve('modules/bar/panel.js');
assert.ok(fs.existsSync(panelPath), 'modules/bar/panel.js must exist');
const panelContent = fs.readFileSync(panelPath, 'utf-8');

// Extract calculateNearestEdge
const calcEdgeMatch = panelContent.match(/export function calculateNearestEdge[\s\S]*?\n\}/);
assert.ok(calcEdgeMatch, 'calculateNearestEdge must be defined in modules/bar/panel.js');

// Extract detectTargetEdge
const detectEdgeMatch = panelContent.match(/export function detectTargetEdge[\s\S]*?\n\}/);
assert.ok(detectEdgeMatch, 'detectTargetEdge must be defined in modules/bar/panel.js');

// Create dynamic functions from the exact source code in panel.js
const extractFn = new Function(`
    ${calcEdgeMatch[0].replace('export function', 'function')}
    ${detectEdgeMatch[0].replace('export function', 'function')}
    return { calculateNearestEdge, detectTargetEdge };
`);
const { calculateNearestEdge, detectTargetEdge } = extractFn();

// =========================================================================
console.log('--- SECTION 1: Quadrant Vector Inversion & Directional Intent ---');

// Test 1.1: Downward drag from top surface coordinates
runTest('ADV_M1.1: Downward drag from top surface (y=15 -> y=60) resolves to "bottom"', () => {
    // Top surface coordinates: startY = 15 on a 1080p screen.
    // In old code: clampedY = 60 <= 1080 * 0.22 (237.6) -> returned 'top' (stuck!).
    // In new code: dy = 45px >= 35px threshold -> returns 'bottom'.
    const res = detectTargetEdge({
        curX: 960,
        curY: 60,
        startX: 960,
        startY: 15,
        screenW: 1920,
        screenH: 1080,
        currentPos: 'top',
    });
    assert.strictEqual(res, 'bottom', `Expected 'bottom', got '${res}'`);
});

// Test 1.2: Upward drag from bottom surface coordinates
runTest('ADV_M1.2: Upward drag from bottom surface (y=1065 -> y=1020) resolves to "top"', () => {
    // Bottom surface: startY = 1065, moving up to 1020 (dy = -45px >= 35px threshold).
    // In old code: clampedY = 1020 >= 842.4 -> returned 'bottom' (stuck!).
    const res = detectTargetEdge({
        curX: 960,
        curY: 1020,
        startX: 960,
        startY: 1065,
        screenW: 1920,
        screenH: 1080,
        currentPos: 'bottom',
    });
    assert.strictEqual(res, 'top', `Expected 'top', got '${res}'`);
});

// Test 1.3: Rightward drag from left dock surface coordinates
runTest('ADV_M1.3: Rightward drag from left surface (x=15 -> x=65) resolves to "right"', () => {
    // Left surface: startX = 15, moving right to 65 (dx = +50px >= 35px threshold).
    // In old code: clampedX = 65 <= 1920 * 0.22 (422.4) -> returned 'left' (stuck!).
    const res = detectTargetEdge({
        curX: 65,
        curY: 540,
        startX: 15,
        startY: 540,
        screenW: 1920,
        screenH: 1080,
        currentPos: 'left',
    });
    assert.strictEqual(res, 'right', `Expected 'right', got '${res}'`);
});

// Test 1.4: Leftward drag from right dock surface coordinates
runTest('ADV_M1.4: Leftward drag from right surface (x=1905 -> x=1855) resolves to "left"', () => {
    // Right surface: startX = 1905, moving left to 1855 (dx = -50px >= 35px threshold).
    const res = detectTargetEdge({
        curX: 1855,
        curY: 540,
        startX: 1905,
        startY: 540,
        screenW: 1920,
        screenH: 1080,
        currentPos: 'right',
    });
    assert.strictEqual(res, 'left', `Expected 'left', got '${res}'`);
});

// Test 1.5: 4 Quadrants with Varying Dominance
runTest('ADV_M1.5: Quadrant 1 (+dx, +dy) with dy dominance resolves to "bottom"', () => {
    const res = detectTargetEdge({ curX: 980, curY: 80, startX: 960, startY: 20, screenW: 1920, screenH: 1080 });
    // dx = 20, dy = 60, distSq = 400 + 3600 = 4000 >= 1225. |dy| > |dx| -> bottom
    assert.strictEqual(res, 'bottom');
});

runTest('ADV_M1.6: Quadrant 1 (+dx, +dy) with dx dominance resolves to "right"', () => {
    const res = detectTargetEdge({ curX: 1040, curY: 40, startX: 960, startY: 20, screenW: 1920, screenH: 1080 });
    // dx = 80, dy = 20, distSq = 6400 + 400 = 6800 >= 1225. |dx| > |dy| -> right
    assert.strictEqual(res, 'right');
});

runTest('ADV_M1.7: Quadrant 2 (-dx, +dy) with dy dominance resolves to "bottom"', () => {
    const res = detectTargetEdge({ curX: 940, curY: 80, startX: 960, startY: 20, screenW: 1920, screenH: 1080 });
    // dx = -20, dy = 60. |dy| > |dx| -> bottom
    assert.strictEqual(res, 'bottom');
});

runTest('ADV_M1.8: Quadrant 2 (-dx, +dy) with dx dominance resolves to "left"', () => {
    const res = detectTargetEdge({ curX: 880, curY: 40, startX: 960, startY: 20, screenW: 1920, screenH: 1080 });
    // dx = -80, dy = 20. |dx| > |dy| -> left
    assert.strictEqual(res, 'left');
});

runTest('ADV_M1.9: Quadrant 3 (-dx, -dy) with dy dominance resolves to "top"', () => {
    const res = detectTargetEdge({ curX: 940, curY: 980, startX: 960, startY: 1050, screenW: 1920, screenH: 1080 });
    // dx = -20, dy = -70. |dy| > |dx| -> top
    assert.strictEqual(res, 'top');
});

runTest('ADV_M1.10: Quadrant 3 (-dx, -dy) with dx dominance resolves to "left"', () => {
    const res = detectTargetEdge({ curX: 880, curY: 1030, startX: 960, startY: 1050, screenW: 1920, screenH: 1080 });
    // dx = -80, dy = -20. |dx| > |dy| -> left
    assert.strictEqual(res, 'left');
});

runTest('ADV_M1.11: Quadrant 4 (+dx, -dy) with dy dominance resolves to "top"', () => {
    const res = detectTargetEdge({ curX: 980, curY: 980, startX: 960, startY: 1050, screenW: 1920, screenH: 1080 });
    // dx = +20, dy = -70. |dy| > |dx| -> top
    assert.strictEqual(res, 'top');
});

runTest('ADV_M1.12: Quadrant 4 (+dx, -dy) with dx dominance resolves to "right"', () => {
    const res = detectTargetEdge({ curX: 1040, curY: 1030, startX: 960, startY: 1050, screenW: 1920, screenH: 1080 });
    // dx = +80, dy = -20. |dx| > |dy| -> right
    assert.strictEqual(res, 'right');
});

// =========================================================================
console.log('\n--- SECTION 2: Boundary Value Analysis (35px Intent Threshold) ---');

runTest('ADV_M1.13: Displacement exactly 34px (distSq = 1156 < 1225) falls back to magnetic margin', () => {
    // dx = 0, dy = 34. distSq = 1156 < 1225.
    // Falls back to magnetic margin. At startY = 20, curY = 54 <= 237.6 (22% margin) -> 'top'
    const res = detectTargetEdge({ curX: 960, curY: 54, startX: 960, startY: 20, screenW: 1920, screenH: 1080 });
    assert.strictEqual(res, 'top', 'Expected fallback to top margin when movement is 34px');
});

runTest('ADV_M1.14: Displacement exactly 35px (distSq = 1225 == 1225) triggers directional vector', () => {
    // dx = 0, dy = 35. distSq = 1225 >= 1225.
    // Triggers directional check -> 'bottom'
    const res = detectTargetEdge({ curX: 960, curY: 55, startX: 960, startY: 20, screenW: 1920, screenH: 1080 });
    assert.strictEqual(res, 'bottom', 'Expected 35px exact threshold to trigger downward directional intent');
});

runTest('ADV_M1.15: Displacement exactly 36px (distSq = 1296 > 1225) triggers directional vector', () => {
    const res = detectTargetEdge({ curX: 960, curY: 56, startX: 960, startY: 20, screenW: 1920, screenH: 1080 });
    assert.strictEqual(res, 'bottom', 'Expected 36px to trigger downward directional intent');
});

runTest('ADV_M1.16: Diagonal tie-breaking (|dx| == |dy|) behavior is deterministic', () => {
    // dx = +40, dy = +40. Math.abs(dy) > Math.abs(dx) is false (40 > 40 is false).
    // Else branch: dx > 0 ? 'right' : 'left' -> 'right'
    const res1 = detectTargetEdge({ curX: 1000, curY: 60, startX: 960, startY: 20, screenW: 1920, screenH: 1080 });
    assert.strictEqual(res1, 'right');

    // dx = -40, dy = +40 -> 'left'
    const res2 = detectTargetEdge({ curX: 920, curY: 60, startX: 960, startY: 20, screenW: 1920, screenH: 1080 });
    assert.strictEqual(res2, 'left');
});

// =========================================================================
console.log('\n--- SECTION 3: Multi-Monitor Clamping & Coordinate Edge Cases ---');

runTest('ADV_M1.17: Extreme negative coordinates clamped safely without NaN or crash', () => {
    const res = detectTargetEdge({ curX: -9999, curY: -8888, startX: 0, startY: 0, screenW: 1920, screenH: 1080 });
    assert.ok(['top', 'bottom', 'left', 'right'].includes(res), `Result must be valid edge, got ${res}`);
});

runTest('ADV_M1.18: Extreme positive coordinates clamped safely to screen bounds', () => {
    const res = detectTargetEdge({ curX: 99999, curY: 88888, startX: 1920, startY: 1080, screenW: 1920, screenH: 1080 });
    assert.ok(['top', 'bottom', 'left', 'right'].includes(res), `Result must be valid edge, got ${res}`);
});

runTest('ADV_M1.19: Missing startX/startY gracefully falls through to magnetic/nearest edge', () => {
    // No drag vector, cursor at bottom center (960, 1050)
    const res = detectTargetEdge({ curX: 960, curY: 1050, screenW: 1920, screenH: 1080 });
    assert.strictEqual(res, 'bottom');
});

runTest('ADV_M1.20: Missing screenW/screenH defaults safely to 1920x1080', () => {
    const res = detectTargetEdge({ curX: 10, curY: 500 });
    assert.strictEqual(res, 'left');
});

// =========================================================================
console.log('\n--- SECTION 4: 2,500-Vector Randomized Fuzz Stress Test ---');

runTest('ADV_M1.21: 2,500 randomized vectors across resolutions (4K, Ultrawide, Vertical, 1080p)', () => {
    const resolutions = [
        { w: 1920, h: 1080 }, // Full HD
        { w: 2560, h: 1440 }, // 2K QHD
        { w: 3840, h: 2160 }, // 4K UHD
        { w: 3440, h: 1440 }, // Ultrawide
        { w: 1080, h: 1920 }, // Vertical
        { w: 1366, h: 768 },  // Laptop
    ];

    let fuzzCount = 0;
    for (const res of resolutions) {
        for (let i = 0; i < 400; i++) {
            const startX = Math.random() * res.w;
            const startY = Math.random() * res.h;
            // Displacement between -200 and +200 px
            const dx = (Math.random() - 0.5) * 400;
            const dy = (Math.random() - 0.5) * 400;
            const curX = startX + dx;
            const curY = startY + dy;

            const target = detectTargetEdge({
                curX,
                curY,
                startX,
                startY,
                screenW: res.w,
                screenH: res.h,
            });

            assert.ok(
                ['top', 'bottom', 'left', 'right'].includes(target),
                `Target must be top/bottom/left/right, got ${target}`
            );

            // If intent was clearly dominant on one axis and >= 35px:
            const clampedX = Math.max(0, Math.min(curX, res.w));
            const clampedY = Math.max(0, Math.min(curY, res.h));
            const actualDx = clampedX - startX;
            const actualDy = clampedY - startY;
            const distSq = actualDx * actualDx + actualDy * actualDy;

            if (distSq >= 35 * 35) {
                if (Math.abs(actualDy) > Math.abs(actualDx) + 10) {
                    const expected = actualDy > 0 ? 'bottom' : 'top';
                    assert.strictEqual(target, expected, `Intent mismatch at dy=${actualDy}: expected ${expected}, got ${target}`);
                } else if (Math.abs(actualDx) > Math.abs(actualDy) + 10) {
                    const expected = actualDx > 0 ? 'right' : 'left';
                    assert.strictEqual(target, expected, `Intent mismatch at dx=${actualDx}: expected ${expected}, got ${target}`);
                }
            }

            fuzzCount++;
        }
    }
    console.log(`    ↳ Verified ${fuzzCount} randomized vector scenarios across 6 monitor form factors.`);
});

// =========================================================================
console.log('\n--- SECTION 5: AST & Source Code Invariant Audit ---');

runTest('ADV_M1.22: AST Audit — modules/bar/panel.js has NO checkIn(this.threeZonesBox)', () => {
    assert.ok(
        !panelContent.includes('checkIn(this.threeZonesBox)'),
        'FATAL REGRESSION: panel.js must NOT contain checkIn(this.threeZonesBox)!'
    );
});

runTest('ADV_M1.23: AST Audit — pointer grab implemented on Gdk.Seat in button-press-event', () => {
    assert.ok(
        panelContent.includes('seat.grab('),
        'panel.js must invoke seat.grab in button-press-event'
    );
    assert.ok(
        panelContent.includes('ALL_POINTING'),
        'seat.grab must use ALL_POINTING capability'
    );
});

runTest('ADV_M1.24: AST Audit — cleanupDrag ungrabs seat and is wired to unmap and button-release', () => {
    assert.ok(panelContent.includes('seat.ungrab()'), 'cleanupDrag must call seat.ungrab()');
    assert.ok(panelContent.includes("this.editOverlay.connect('unmap'"), 'unmap must be connected to cleanupDrag');
    assert.ok(panelContent.includes("this.editOverlay.connect('button-release-event'"), 'button-release-event must be connected');
});

runTest('ADV_M1.25: AST Audit — modules/bar/main.js moveElement supports targetIndex and prevents duplicates', () => {
    const mainPath = path.resolve('modules/bar/main.js');
    const mainContent = fs.readFileSync(mainPath, 'utf-8');

    assert.ok(mainContent.includes('targetIndex'), 'moveElement must support targetIndex parameter');
    assert.ok(mainContent.includes("filter(id => id !== elementId)"), 'moveElement must filter duplicates');
});

runTest('ADV_M1.26: AST Audit — modules/bar/positions.js validates layout start, center, end arrays', () => {
    const posPath = path.resolve('modules/bar/positions.js');
    const posContent = fs.readFileSync(posPath, 'utf-8');

    assert.ok(posContent.includes("clean.layout !== undefined"), 'normalizePositionPatch must validate layout');
    assert.ok(posContent.includes("['start', 'center', 'end']"), 'layout must iterate over start, center, and end zones');
});

// =========================================================================
console.log('\n============================================================');
console.log(`NODE ADVERSARIAL SUMMARY: Passed ${passCount}, Failed ${failCount}`);
console.log('============================================================\n');

if (failCount > 0) {
    process.exit(1);
} else {
    process.exit(0);
}
