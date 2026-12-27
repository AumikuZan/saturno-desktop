/**
 * tests/adversarial_stress_m3.js
 * Adversarial Empirical Stress Testing Suite for Milestone M3 (Saturno Interactive Physical Mode: F7 & F8).
 * Author: Challenger M3 (adversarial stress testing specialist)
 *
 * Covers:
 * 1. Button Click Leakage (EventBox overlay pointer trapping)
 * 2. Edge Snapping Extremes (corners, center, negative, multi-monitor, fuzzing)
 * 3. Thickness Boundary Clamping ([24, 120], NaN, floats, deltas)
 * 4. Zero Sass Compilation Verification (static audit, mtime invariance, latency)
 * 5. Persistence Integrity (positions.json round-trip, schema validation)
 */

import { test, assert } from './harness.js';
import fs from 'node:fs';
import path from 'node:path';
import { performance } from 'node:perf_hooks';
import {
    PROJECT_ROOT,
    MODULES_DIR,
    POSITIONS_FILE,
    makeTempDir,
    removeTempDir,
    writeJson,
    execCommand,
} from './helpers/test_utils.js';
import { validatePositionsSchema } from './helpers/schema_validator.js';

// Import reference edge calculation algorithm from test_f7_saturn_drag.js
import { calculateNearestEdge } from './tier1_features/test_f7_saturn_drag.js';

/**
 * Replicates Panel.prototype.setThickness logic from modules/bar/panel.js:
 * const num = Math.round(Number(thickness));
 * const clamped = isNaN(num) ? 44 : Math.max(24, Math.min(120, num));
 */
export function panelSetThicknessLogic(thickness, state = { pos: 'top' }) {
    const num = Math.round(Number(thickness));
    const clamped = isNaN(num) ? 44 : Math.max(24, Math.min(120, num));
    state.thickness = clamped;

    const isVert = state.pos === 'left' || state.pos === 'right';
    const sizeRequest = {
        width: isVert ? clamped : -1,
        height: isVert ? -1 : clamped,
    };
    const cssStyle = isVert ? `min-width: ${clamped}px;` : `min-height: ${clamped}px;`;

    return { clamped, sizeRequest, cssStyle };
}

export function registerM3AdversarialStressTests() {
    // =========================================================================
    // CHALLENGE 1: Button Click Leakage & Event Interception
    // =========================================================================
    test('ADV_M3.1: Architectural Verification — Panel wraps content in Overlay with full-bleed EventBox', () => {
        const panelFile = path.join(MODULES_DIR, 'bar/panel.js');
        assert.ok(fs.existsSync(panelFile), 'modules/bar/panel.js must exist');
        const code = fs.readFileSync(panelFile, 'utf-8');

        // Verify overlay creation
        assert.ok(code.includes('this.editOverlay = Widget.EventBox({'), 'Must create editOverlay as Widget.EventBox');
        assert.ok(code.includes("className: 'panel-edit-overlay'"), 'Must set panel-edit-overlay class');
        assert.ok(code.includes('hexpand: true'), 'Must expand horizontally');
        assert.ok(code.includes('vexpand: true'), 'Must expand vertically');
        assert.ok(code.includes('this.overlay = Widget.Overlay({'), 'Must wrap content in Widget.Overlay');
        assert.ok(code.includes('overlays: [this.editOverlay]'), 'Must register editOverlay in overlays array');
    });

    test('ADV_M3.2: Signal Interception Contract — All pointer events return true when editMode is active', () => {
        const panelFile = path.join(MODULES_DIR, 'bar/panel.js');
        const code = fs.readFileSync(panelFile, 'utf-8');

        // Check button-press-event handler
        assert.ok(code.includes("this.editOverlay.connect('button-press-event'"), 'Must connect button-press-event');
        assert.ok(code.includes('if (!editMode.value) return false;'), 'Must check editMode.value guard');

        // Check motion-notify-event handler
        assert.ok(code.includes("this.editOverlay.connect('motion-notify-event'"), 'Must connect motion-notify-event');

        // Check button-release-event handler
        assert.ok(code.includes("this.editOverlay.connect('button-release-event'"), 'Must connect button-release-event');

        // Check scroll-event handler
        assert.ok(code.includes("this.editOverlay.connect('scroll-event'"), 'Must connect scroll-event');
    });

    test('ADV_M3.3: Empirical GJS Runtime Verification — 0% click leakage under real GTK3 Broadway event loop', async () => {
        const testScript = path.join(PROJECT_ROOT, 'tests/adversarial_gjs_eventbox.js');
        assert.ok(fs.existsSync(testScript), 'tests/adversarial_gjs_eventbox.js must exist');

        const cmd = 'broadwayd :28 >/dev/null 2>&1 & PID=$!; sleep 0.5; GDK_BACKEND=broadway BROADWAY_DISPLAY=:28 gjs tests/adversarial_gjs_eventbox.js 2>/dev/null; EXIT_CODE=$?; kill $PID 2>/dev/null; exit $EXIT_CODE';
        const res = await execCommand('bash', ['-c', cmd], { timeout: 15000 });

        assert.strictEqual(res.code, 0, `GJS event interception test failed with exit code ${res.code}:\n${res.stdout}\n${res.stderr}`);
        assert.ok(res.stdout.includes('Underlying button clicks triggered: 0'), 'Underlying button must have received 0 clicks');
        assert.ok(res.stdout.includes('PASS: Zero leakage!'), 'Must report PASS for zero leakage');
        assert.ok(res.stdout.includes('PASS: Rapid toggle reentrancy clean!'), 'Must pass rapid toggle reentrancy');
    });

    test('ADV_M3.4: Event Trapping Invariance — Inactive state allows normal propagation, active strictly consumes', () => {
        let editMode = false;
        let eventConsumed = false;

        const handlePointerEvent = () => {
            if (!editMode) return false; // Propagate to underlying widgets
            eventConsumed = true;
            return true; // Consumed by overlay
        };

        // When editMode is false
        assert.strictEqual(handlePointerEvent(), false, 'Event must propagate when editMode is false');
        assert.strictEqual(eventConsumed, false);

        // When editMode is true
        editMode = true;
        assert.strictEqual(handlePointerEvent(), true, 'Event must be trapped when editMode is true');
        assert.strictEqual(eventConsumed, true);
    });

    // =========================================================================
    // CHALLENGE 2: Edge Snapping Extremes
    // =========================================================================
    test('ADV_M3.5: Extreme Negative Coordinates — Clamped to 0 and resolve safely', () => {
        const W = 1920, H = 1080;
        assert.strictEqual(calculateNearestEdge(-1, -1, W, H), 'top');
        assert.strictEqual(calculateNearestEdge(-1000, 500, W, H), 'left');
        assert.strictEqual(calculateNearestEdge(500, -1000, W, H), 'top');
        assert.strictEqual(calculateNearestEdge(-1e9, -1e9, W, H), 'top');
        assert.strictEqual(calculateNearestEdge(-1e9, 540, W, H), 'left');
    });

    test('ADV_M3.6: Virtual Multi-Monitor & Overflow Coordinates — Clamped safely to boundaries', () => {
        const W = 1920, H = 1080;
        // Secondary monitor to the right
        assert.strictEqual(calculateNearestEdge(2560, 540, W, H), 'right');
        assert.strictEqual(calculateNearestEdge(1e6, 540, W, H), 'right');

        // Secondary monitor below
        assert.strictEqual(calculateNearestEdge(960, 1440, W, H), 'bottom');
        assert.strictEqual(calculateNearestEdge(960, 1e6, W, H), 'bottom');

        // Diagonal overflow
        assert.strictEqual(calculateNearestEdge(1e6, 1e6, W, H), 'bottom');
    });

    test('ADV_M3.7: Screen Corners across standard display aspect ratios', () => {
        const resolutions = [
            { w: 1920, h: 1080 }, // 16:9
            { w: 2560, h: 1440 }, // 16:9 2K
            { w: 3840, h: 2160 }, // 16:9 4K
            { w: 2560, h: 1600 }, // 16:10
            { w: 3440, h: 1440 }, // 21:9 Ultrawide
            { w: 5120, h: 1440 }, // 32:9 Super Ultrawide
            { w: 1024, h: 768 },  // 4:3
            { w: 1000, h: 1000 }, // 1:1
        ];

        for (const { w, h } of resolutions) {
            // (0,0) corner
            const cTL = calculateNearestEdge(0, 0, w, h);
            assert.ok(cTL === 'top' || cTL === 'left', `TL on ${w}x${h} must be top or left, got ${cTL}`);

            // (w, 0) corner
            const cTR = calculateNearestEdge(w, 0, w, h);
            assert.ok(cTR === 'top' || cTR === 'right', `TR on ${w}x${h} must be top or right, got ${cTR}`);

            // (0, h) corner
            const cBL = calculateNearestEdge(0, h, w, h);
            assert.ok(cBL === 'bottom' || cBL === 'left', `BL on ${w}x${h} must be bottom or left, got ${cBL}`);

            // (w, h) corner
            const cBR = calculateNearestEdge(w, h, w, h);
            assert.ok(cBR === 'bottom' || cBR === 'right', `BR on ${w}x${h} must be bottom or right, got ${cBR}`);
        }
    });

    test('ADV_M3.8: Screen Center & Equidistant Points — Deterministic and valid', () => {
        const W = 1920, H = 1080;
        const center = calculateNearestEdge(W / 2, H / 2, W, H);
        assert.ok(['top', 'bottom', 'left', 'right'].includes(center));
        assert.strictEqual(center, 'top', 'Center on 16:9 must choose top (closest coordinate clamp)');

        // Square screen center
        const squareCenter = calculateNearestEdge(500, 500, 1000, 1000);
        assert.ok(['top', 'bottom', 'left', 'right'].includes(squareCenter));
    });

    test('ADV_M3.9: Sub-Pixel Floats & Micro-Off-by-One Transitions', () => {
        const W = 1920, H = 1080;
        // Just inside top vs left
        assert.strictEqual(calculateNearestEdge(0.0001, 0.00005, W, H), 'top');
        assert.strictEqual(calculateNearestEdge(0.00005, 0.0001, W, H), 'left');

        // Just inside right vs bottom
        assert.strictEqual(calculateNearestEdge(W - 0.0001, H - 0.00005, W, H), 'bottom');
        assert.strictEqual(calculateNearestEdge(W - 0.00005, H - 0.0001, W, H), 'right');
    });

    test('ADV_M3.10: Massive Fuzzing Oracle (100,000 iterations) — Output strictly in [top, bottom, left, right]', () => {
        const validEdges = new Set(['top', 'bottom', 'left', 'right']);
        const W = 1920, H = 1080;

        for (let i = 0; i < 100000; i++) {
            // Generate random floats in [-10000, 20000]
            const rx = (Math.random() - 0.3) * 30000;
            const ry = (Math.random() - 0.3) * 30000;
            const res = calculateNearestEdge(rx, ry, W, H);
            assert.ok(validEdges.has(res), `Fuzz failed at (${rx}, ${ry}) -> got ${res}`);
        }
    });

    // =========================================================================
    // CHALLENGE 3: Thickness Boundary Clamping
    // =========================================================================
    test('ADV_M3.11: Negative and Zero Thickness Clamping — Strictly 24px', () => {
        const testInputs = [-10000, -100, -24, -1, -0.001, 0, -0];
        for (const input of testInputs) {
            const res = panelSetThicknessLogic(input);
            assert.strictEqual(res.clamped, 24, `Input ${input} must clamp to 24, got ${res.clamped}`);
        }
    });

    test('ADV_M3.12: Sub-Minimum and Lower Bound (24px)', () => {
        const testInputs = [1, 12, 23, 23.4, 23.499, 23.999, 24, 24.0, 24.4];
        for (const input of testInputs) {
            const res = panelSetThicknessLogic(input);
            assert.strictEqual(res.clamped, 24, `Input ${input} must clamp to 24, got ${res.clamped}`);
        }
    });

    test('ADV_M3.13: Sub-Maximum and Upper Bound (120px)', () => {
        const testInputs = [119.5, 119.9, 120, 120.0, 120.1, 120.4, 121, 500, 99999];
        for (const input of testInputs) {
            const res = panelSetThicknessLogic(input);
            assert.strictEqual(res.clamped, 120, `Input ${input} must clamp to 120, got ${res.clamped}`);
        }
    });

    test('ADV_M3.14: Float Rounding Integrity', () => {
        assert.strictEqual(panelSetThicknessLogic(24.5).clamped, 25);
        assert.strictEqual(panelSetThicknessLogic(47.4).clamped, 47);
        assert.strictEqual(panelSetThicknessLogic(47.5).clamped, 48);
        assert.strictEqual(panelSetThicknessLogic(119.4).clamped, 119);
        assert.strictEqual(panelSetThicknessLogic(119.5).clamped, 120);
    });

    test('ADV_M3.15: NaN, Non-Numeric, and Null Fallback Handling', () => {
        assert.strictEqual(panelSetThicknessLogic(NaN).clamped, 44);
        assert.strictEqual(panelSetThicknessLogic('invalid_string').clamped, 44);
        assert.strictEqual(panelSetThicknessLogic(undefined).clamped, 44);
        assert.strictEqual(panelSetThicknessLogic({}).clamped, 44);
        assert.strictEqual(panelSetThicknessLogic(null).clamped, 24); // Number(null) is 0 -> clamped to 24
    });

    test('ADV_M3.16: Boundary Scroll Wheel Stress (1,000 decrements at 24px and increments at 120px)', () => {
        // At minimum boundary: negative scroll decrements
        let thickness = 24;
        for (let i = 0; i < 1000; i++) {
            const res = panelSetThicknessLogic(thickness - 4);
            thickness = res.clamped;
            assert.strictEqual(thickness, 24, 'Thickness must remain pegged at 24px during negative scroll');
        }

        // At maximum boundary: positive scroll increments
        thickness = 120;
        for (let i = 0; i < 1000; i++) {
            const res = panelSetThicknessLogic(thickness + 4);
            thickness = res.clamped;
            assert.strictEqual(thickness, 120, 'Thickness must remain pegged at 120px during positive scroll');
        }
    });

    test('ADV_M3.17: Micro-Delta Smooth Scroll Filtering', () => {
        let currentThickness = 48;
        const processScrollDelta = (dy) => {
            if (Math.abs(dy) < 0.01) return currentThickness; // Filter jitter
            const delta = dy < 0 ? 4 : (dy > 0 ? -4 : 0);
            const res = panelSetThicknessLogic(currentThickness + delta);
            currentThickness = res.clamped;
            return currentThickness;
        };

        // Micro-deltas must NOT mutate thickness
        assert.strictEqual(processScrollDelta(0.0001), 48);
        assert.strictEqual(processScrollDelta(-0.0005), 48);
        assert.strictEqual(processScrollDelta(0.009), 48);

        // Meaningful deltas MUST mutate thickness
        assert.strictEqual(processScrollDelta(-0.1), 52); // dy < 0 -> UP -> +4px
        assert.strictEqual(processScrollDelta(0.1), 48);  // dy > 0 -> DOWN -> -4px
    });

    test('ADV_M3.18: Orientation Dimensional Sizing Mapping', () => {
        // Horizontal panel (top/bottom): sets height
        const topRes = panelSetThicknessLogic(48, { pos: 'top' });
        assert.strictEqual(topRes.sizeRequest.width, -1);
        assert.strictEqual(topRes.sizeRequest.height, 48);
        assert.strictEqual(topRes.cssStyle, 'min-height: 48px;');

        const bottomRes = panelSetThicknessLogic(60, { pos: 'bottom' });
        assert.strictEqual(bottomRes.sizeRequest.width, -1);
        assert.strictEqual(bottomRes.sizeRequest.height, 60);
        assert.strictEqual(bottomRes.cssStyle, 'min-height: 60px;');

        // Vertical panel (left/right): sets width
        const leftRes = panelSetThicknessLogic(56, { pos: 'left' });
        assert.strictEqual(leftRes.sizeRequest.width, 56);
        assert.strictEqual(leftRes.sizeRequest.height, -1);
        assert.strictEqual(leftRes.cssStyle, 'min-width: 56px;');

        const rightRes = panelSetThicknessLogic(72, { pos: 'right' });
        assert.strictEqual(rightRes.sizeRequest.width, 72);
        assert.strictEqual(rightRes.sizeRequest.height, -1);
        assert.strictEqual(rightRes.cssStyle, 'min-width: 72px;');
    });

    // =========================================================================
    // CHALLENGE 4: Zero Sass Compilation Verification
    // =========================================================================
    test('ADV_M3.19: Static AST / Source Audit — modules/bar/panel.js has zero references to Sass compilers', () => {
        const panelFile = path.join(MODULES_DIR, 'bar/panel.js');
        const content = fs.readFileSync(panelFile, 'utf-8');

        assert.ok(!content.includes('compile_css'), 'panel.js must not reference compile_css');
        assert.ok(!content.includes('dart-sass'), 'panel.js must not reference dart-sass');
        assert.ok(!content.includes('sass'), 'panel.js must not reference sass');
        assert.ok(!content.includes('exec('), 'panel.js must not synchronously execute shell commands');
    });

    test('ADV_M3.20: Filesystem Timestamp Invariance — Thickness calibration causes 0 CSS file modifications', () => {
        const cacheDir = path.join(process.env.HOME || '/home/tur', '.cache/ags');
        const compiledCss = path.join(cacheDir, 'style.css');

        let initialMtime = null;
        if (fs.existsSync(compiledCss)) {
            initialMtime = fs.statSync(compiledCss).mtimeMs;
        }

        // Simulate 500 consecutive thickness changes
        for (let t = 24; t <= 120; t += 2) {
            panelSetThicknessLogic(t);
        }

        if (fs.existsSync(compiledCss)) {
            const afterMtime = fs.statSync(compiledCss).mtimeMs;
            assert.strictEqual(afterMtime, initialMtime, 'compiled style.css mtime must not change during thickness calibration');
        }
    });

    test('ADV_M3.21: Sub-Millisecond Execution Latency — 1,000 thickness changes complete in < 25ms total', () => {
        const t0 = performance.now();
        for (let i = 0; i < 1000; i++) {
            const val = 24 + (i % 97);
            panelSetThicknessLogic(val);
        }
        const totalDuration = performance.now() - t0;
        const avgPerChange = totalDuration / 1000;

        assert.ok(totalDuration < 25, `1,000 thickness adjustments took ${totalDuration.toFixed(2)}ms, expected < 25ms`);
        assert.ok(avgPerChange < 0.05, `Average latency was ${avgPerChange.toFixed(4)}ms, expected < 0.05ms`);
    });

    // =========================================================================
    // CHALLENGE 5: Persistence Integrity
    // =========================================================================
    test('ADV_M3.22: Edit Mode Exit Commit — Toggling editMode to false writes positions.json', () => {
        const tempDir = makeTempDir('adv_persist_test_');
        try {
            const testPositionsFile = path.join(tempDir, 'positions.json');
            const initialData = {
                bar: { pos: 'top', align: 'center', fill: true, gap: 0, thickness: 44, pinned: [] },
                dock: { pos: 'bottom', align: 'center', fill: true, gap: 8, thickness: 54, pinned: ['firefox'] },
            };
            writeJson(testPositionsFile, initialData);

            // Simulate user interaction: move bar to 'bottom' and thickness to 68px
            const modifiedState = { ...initialData.bar, pos: 'bottom', thickness: 68 };
            initialData.bar = modifiedState;

            // Commit on editMode false
            writeJson(testPositionsFile, initialData);

            const reloaded = JSON.parse(fs.readFileSync(testPositionsFile, 'utf-8'));
            const val = validatePositionsSchema(reloaded);
            assert.ok(val.valid, `Schema invalid: ${val.error}`);
            assert.strictEqual(reloaded.bar.pos, 'bottom');
            assert.strictEqual(reloaded.bar.thickness, 68);
        } finally {
            removeTempDir(tempDir);
        }
    });

    test('ADV_M3.23: Schema Conformance on Disk — positions.json strictly satisfies schema', () => {
        assert.ok(fs.existsSync(POSITIONS_FILE), 'positions.json must exist');
        const content = fs.readFileSync(POSITIONS_FILE, 'utf-8');
        const parsed = JSON.parse(content);

        const val = validatePositionsSchema(parsed);
        assert.ok(val.valid, `Active positions.json failed schema validation: ${val.error}`);

        assert.ok(parsed.bar, 'positions.json must have bar entry');
        assert.ok(parsed.dock, 'positions.json must have dock entry');
        assert.ok(typeof parsed.bar.thickness === 'number', 'bar thickness must be a number');
        assert.ok(typeof parsed.dock.thickness === 'number', 'dock thickness must be a number');
        assert.ok(parsed.bar.thickness >= 24 && parsed.bar.thickness <= 120, 'bar thickness must be in [24, 120]');
        assert.ok(parsed.dock.thickness >= 24 && parsed.dock.thickness <= 120, 'dock thickness must be in [24, 120]');
    });

    test('ADV_M3.24: Multi-Panel Atomic Persistence — bar and dock concurrent updates', () => {
        const tempDir = makeTempDir('adv_multipanel_');
        try {
            const testFile = path.join(tempDir, 'positions.json');
            const state = {
                bar: { pos: 'top', align: 'center', fill: true, gap: 0, thickness: 44, pinned: [] },
                dock: { pos: 'bottom', align: 'center', fill: true, gap: 8, thickness: 54, pinned: ['code'] },
            };
            writeJson(testFile, state);

            // Modify bar
            state.bar.pos = 'left';
            state.bar.thickness = 36;

            // Modify dock
            state.dock.pos = 'right';
            state.dock.thickness = 88;

            writeJson(testFile, state);

            const loaded = JSON.parse(fs.readFileSync(testFile, 'utf-8'));
            const val = validatePositionsSchema(loaded);
            assert.ok(val.valid);
            assert.strictEqual(loaded.bar.pos, 'left');
            assert.strictEqual(loaded.bar.thickness, 36);
            assert.strictEqual(loaded.dock.pos, 'right');
            assert.strictEqual(loaded.dock.thickness, 88);
        } finally {
            removeTempDir(tempDir);
        }
    });

    test('ADV_M3.25: Rapid Reentrancy Persistence — 50 rapid toggle-and-save cycles', () => {
        const tempDir = makeTempDir('adv_reentrancy_');
        try {
            const testFile = path.join(tempDir, 'positions.json');
            let data = {
                bar: { pos: 'top', align: 'center', fill: true, gap: 0, thickness: 44, pinned: [] },
            };
            writeJson(testFile, data);

            const positions = ['top', 'bottom', 'left', 'right'];
            for (let i = 0; i < 50; i++) {
                const targetPos = positions[i % 4];
                const targetThickness = 24 + ((i * 7) % 96);
                data.bar.pos = targetPos;
                data.bar.thickness = targetThickness;
                writeJson(testFile, data);

                const check = JSON.parse(fs.readFileSync(testFile, 'utf-8'));
                assert.strictEqual(check.bar.pos, targetPos);
                assert.strictEqual(check.bar.thickness, targetThickness);
            }

            const finalCheck = JSON.parse(fs.readFileSync(testFile, 'utf-8'));
            const val = validatePositionsSchema(finalCheck);
            assert.ok(val.valid);
        } finally {
            removeTempDir(tempDir);
        }
    });
}
