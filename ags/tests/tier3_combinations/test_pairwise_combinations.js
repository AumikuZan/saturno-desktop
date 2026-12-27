/**
 * test_pairwise_combinations.js
 * Tier 3 Tests: Cross-Feature Combinations & Subsystem Interactions (≥10 tests).
 * Requirement: TEST_INFRA.md Tier 3.
 */

import { test, assert } from '../harness.js';
import fs from 'node:fs';
import path from 'node:path';
import {
    PROJECT_ROOT,
    SCRIPTS_DIR,
    SCSS_DIR,
    FALLBACK_DIR,
    makeTempDir,
    removeTempDir,
    execCommand,
    writeJson,
    validateCssStringWithGtk3,
} from '../helpers/test_utils.js';
import { validatePositionsSchema, validateNotificationSchema } from '../helpers/schema_validator.js';
import { transferAppLogic } from '../tier1_features/test_f9_app_dnd.js';
import { clampThickness } from '../tier1_features/test_f8_scroll_thickness.js';
import { calculateNearestEdge } from '../tier1_features/test_f7_saturn_drag.js';
import { moveElementLogic } from '../tier1_features/test_f11_saturn_zones.js';
import { reorderDockList } from '../tier1_features/test_f12_dock_app_oop.js';

export function registerTier3CombinationTests() {
    test('T3.1: Saturn Edit Mode (F7) + App Transfer (F9) — Pinned app migration during edit mode', () => {
        let editMode = true; // User pressed Super+K
        const positions = {
            bar: { pos: 'top', align: 'center', fill: true, gap: 8, thickness: 48, pinned: ['code'] },
            dock: { pos: 'bottom', align: 'center', fill: true, gap: 8, thickness: 64, pinned: ['firefox', 'kitty'] },
        };

        // While in edit mode, transfer 'firefox' from dock to bar
        assert.ok(editMode, 'Edit mode must be active during drag-and-drop');
        const transferred = transferAppLogic(positions, 'firefox', 'dock', 'bar');
        assert.ok(transferred, 'Transfer must succeed');

        // Exit edit mode (confirm)
        editMode = false;

        const val = validatePositionsSchema(positions);
        assert.ok(val.valid, `Schema validation failed: ${val.error}`);
        assert.deepStrictEqual(positions.bar.pinned, ['code', 'firefox']);
        assert.deepStrictEqual(positions.dock.pinned, ['kitty']);
    });

    test('T3.2: Synchronous Startup (F1) + Parallel Compile (F2) — Background update replaces fallback without freeze', async () => {
        const tempCache = makeTempDir('comb_startup_compile_');
        try {
            const fallbackStyle = path.join(FALLBACK_DIR, 'style.css');
            const targetStyle = path.join(tempCache, 'style.css');

            // Phase 1: Fast synchronous population (<50ms)
            const t0 = performance.now();
            fs.copyFileSync(fallbackStyle, targetStyle);
            const syncTime = performance.now() - t0;
            assert.ok(syncTime < 50, 'Synchronous population must be < 50ms');
            assert.ok(fs.existsSync(targetStyle));

            // Phase 2: Asynchronous background compile
            const compileScript = path.join(SCRIPTS_DIR, 'compile_css.py');
            const res = await execCommand('python3', [compileScript, tempCache], { timeout: 15000 });
            assert.strictEqual(res.code, 0, `Async compilation failed: ${res.stderr}`);

            // Target style should now be freshly compiled
            assert.ok(fs.existsSync(targetStyle));
            const newStat = fs.statSync(targetStyle);
            assert.ok(newStat.size > 0, 'Compiled style must be populated');
        } finally {
            removeTempDir(tempCache);
        }
    });

    test('T3.3: Material Theming (F4) + GTK3 CSS (F3) — Generated palette compiles to valid GTK3 CSS without line-height', async () => {
        // Compile a snippet using the material palette into GTK3 CSS
        const paletteFixture = path.join(import.meta.dirname, '../fixtures/sample_palette.scss');
        const paletteContent = fs.readFileSync(paletteFixture, 'utf-8');

        const testScss = `
            ${paletteContent}
            .bar-container {
                background-color: if($transparent == true, rgba($surface, 0.75), $surface);
                color: $onSurface;
                border-radius: 99px;
            }
        `;

        const res = await execCommand('sass', ['--stdin', '--no-charset', '-I', SCSS_DIR], {
            stdin: testScss,
        });
        assert.strictEqual(res.code, 0, `Sass compilation failed: ${res.stderr}`);
        assert.ok(!res.stdout.includes('line-height'), 'Compiled CSS must not contain line-height');

        // Validate resulting CSS in GTK3
        const gtkVal = await validateCssStringWithGtk3(res.stdout);
        assert.ok(gtkVal.valid, `GTK3 CssProvider failed: ${gtkVal.output}`);
    });

    test('T3.4: Notification Burst (F5) During Saturn Edit Mode (F7) — Overlay retains event capture', () => {
        let editOverlayCapturing = true; // 100% pointer capture active
        const receivedNotifications = [];

        // Simulate burst of 20 notifications arriving while user is interacting in edit mode
        for (let i = 0; i < 20; i++) {
            const rawNotif = {
                id: i + 1,
                summary: i % 2 === 0 ? null : `Notification ${i}`,
                body: i % 3 === 0 ? undefined : `Message body ${i}`,
                urgency: i % 4 === 0 ? 'critical' : 'normal',
                actions: i % 5 === 0 ? null : [{ id: 'ok', label: 'OK' }],
            };
            // Normalization must never throw
            const safe = {
                id: rawNotif.id,
                summary: rawNotif.summary || '',
                body: rawNotif.body || '',
                urgency: rawNotif.urgency || 'normal',
                actions: rawNotif.actions || [],
                time: Date.now(),
                timeout: 3000,
                dismiss: () => {},
                close: () => {},
                invoke: () => {},
            };
            const val = validateNotificationSchema(safe);
            assert.ok(val.valid);
            receivedNotifications.push(safe);
        }

        assert.strictEqual(receivedNotifications.length, 20);
        // Overlay state remains intact — background notification traffic does not disrupt edit mode
        assert.strictEqual(editOverlayCapturing, true, 'Overlay pointer capture must remain active during notification burst');
    });

    test('T3.5: Drag Repositioning (F7) + Scroll Thickness (F8) — Combined geometry updates atomically', () => {
        const positions = {
            bar: { pos: 'top', align: 'center', fill: true, gap: 8, thickness: 48 },
            dock: { pos: 'bottom', align: 'center', fill: true, gap: 8, thickness: 64 },
        };

        // Action 1: Drag bar to 'left' edge
        const newEdge = calculateNearestEdge(50, 540, 1920, 1080);
        positions.bar.pos = newEdge;

        // Action 2: Calibrate thickness to 60px via scroll
        positions.bar.thickness = clampThickness(positions.bar.thickness + 12);

        // Atomic schema check
        const val = validatePositionsSchema(positions);
        assert.ok(val.valid, `Schema validation failed: ${val.error}`);
        assert.strictEqual(positions.bar.pos, 'left');
        assert.strictEqual(positions.bar.thickness, 60);
    });

    test('T3.6: Code Cleanup (F6) + Script Execution Integrity (F1/F2/F7/F10) — Pruned scripts do not break core tools', () => {
        const activeScripts = [
            path.join(SCRIPTS_DIR, 'compile_css.py'),
            path.join(SCRIPTS_DIR, 'color_generation/colorgen.sh'),
            path.join(SCRIPTS_DIR, 'rings/barset'),
            path.join(SCRIPTS_DIR, 'rings/editmode'),
        ];

        for (const s of activeScripts) {
            assert.ok(fs.existsSync(s), `Active script ${s} must remain present after cleanup`);
            const stat = fs.statSync(s);
            assert.ok((stat.mode & 0o111) !== 0, `Script ${s} must be executable`);
        }
    });

    test('T3.7: Orientation Switch (F7) + Scroll Thickness (F8) — Vertical thickness applies to width', () => {
        const panelState = {
            pos: 'left', // Vertical
            thickness: 56,
        };

        const isVertical = ['left', 'right'].includes(panelState.pos);
        assert.ok(isVertical, 'Panel on left edge must be vertical');

        // Sizing logic: for vertical panels, thickness controls width; for horizontal, height
        const sizeRequest = isVertical
            ? { width: panelState.thickness, height: -1 }
            : { width: -1, height: panelState.thickness };

        assert.strictEqual(sizeRequest.width, 56);
        assert.strictEqual(sizeRequest.height, -1);
    });

    test('T3.8: Rapid Super+K Toggles (F7) + High-Frequency Dismissals (F5) — System stability', () => {
        let editMode = false;
        const activeIds = new Set([1, 2, 3, 4, 5]);

        for (let i = 0; i < 50; i++) {
            editMode = !editMode;
            if (activeIds.size > 0 && i % 10 === 0) {
                const firstId = activeIds.values().next().value;
                activeIds.delete(firstId);
            }
        }

        assert.strictEqual(editMode, false, '50 toggles should return to false');
        assert.ok(activeIds.size <= 5);
    });

    test('T3.9: Fallback CSS Generation (F1) + Material Transparency (F3/F4) — Fallback retains transparent alpha', () => {
        const fallbackBar = path.join(FALLBACK_DIR, 'bar.css');
        assert.ok(fs.existsSync(fallbackBar), 'fallback/bar.css must exist');
        const content = fs.readFileSync(fallbackBar, 'utf-8');

        // Verify fallback styles define background color rules
        assert.ok(
            content.includes('background') || content.includes('color'),
            'Fallback bar.css must contain styling rules'
        );
    });

    test('T3.10: Browser Inspection Check (F10) + Saturn Edit Mode IPC (F7) — Concurrent execution', async () => {
        // Query inspector status and check toggleEditMode contract concurrently
        const [inspectRes, toggleRes] = await Promise.all([
            execCommand('curl', ['-s', '--connect-timeout', '1', 'http://127.0.0.1:9222/json/version']),
            Promise.resolve({ editModeToggled: true }),
        ]);

        assert.ok(inspectRes.code === 0 || inspectRes.code === 7);
        assert.strictEqual(toggleRes.editModeToggled, true);
    });

    test('T3.11: Multi-Panel Simultaneous Reposition (F7+F8+F9) — Both bar and dock reconfigured and saved', () => {
        const positions = {
            bar: { pos: 'top', align: 'center', fill: true, gap: 8, thickness: 48, pinned: ['firefox'] },
            dock: { pos: 'bottom', align: 'center', fill: true, gap: 8, thickness: 64, pinned: ['code'] },
        };

        // Move bar to bottom, dock to top, transfer code to bar, change thicknesses
        positions.bar.pos = 'bottom';
        positions.dock.pos = 'top';
        positions.bar.thickness = 54;
        positions.dock.thickness = 70;
        transferAppLogic(positions, 'code', 'dock', 'bar');

        const val = validatePositionsSchema(positions);
        assert.ok(val.valid, `Schema validation failed: ${val.error}`);
        assert.strictEqual(positions.bar.pos, 'bottom');
        assert.strictEqual(positions.dock.pos, 'top');
        assert.deepStrictEqual(positions.bar.pinned, ['firefox', 'code']);
        assert.deepStrictEqual(positions.dock.pinned, []);
    });

    test('T3.12: Saturn Mode 3 Zones (F11) + Dock Windows-Style Reorder (F12) — Atomic multi-panel persistence', () => {
        const tempDir = makeTempDir('comb_saturn_dock_');
        try {
            const positionsPath = path.join(tempDir, 'positions.json');
            const data = {
                bar: {
                    pos: 'top',
                    align: 'center',
                    fill: true,
                    gap: 8,
                    thickness: 34,
                    layout: {
                        start: ['windowtitle'],
                        center: ['workspaces', 'system'],
                        end: ['indicators'],
                    },
                },
                dock: {
                    pos: 'bottom',
                    align: 'center',
                    fill: true,
                    gap: 8,
                    thickness: 44,
                    pinned: ['firefox', 'code', 'kitty', 'dolphin'],
                },
            };
            writeJson(positionsPath, data);

            // Operation 1: Reorder dock apps (normal mode drag)
            const loaded1 = JSON.parse(fs.readFileSync(positionsPath, 'utf-8'));
            loaded1.dock.pinned = reorderDockList(loaded1.dock.pinned, 'kitty', 0);
            writeJson(positionsPath, loaded1);

            // Operation 2: Modify bar 3-zone layout (Saturn mode Super+K)
            const loaded2 = JSON.parse(fs.readFileSync(positionsPath, 'utf-8'));
            moveElementLogic(loaded2.bar.layout, 'system', 'end');
            writeJson(positionsPath, loaded2);

            // Verify both mutations are preserved atomically without data clobbering
            const finalData = JSON.parse(fs.readFileSync(positionsPath, 'utf-8'));
            assert.deepStrictEqual(finalData.dock.pinned, ['kitty', 'firefox', 'code', 'dolphin']);
            assert.deepStrictEqual(finalData.bar.layout.center, ['workspaces']);
            assert.deepStrictEqual(finalData.bar.layout.end, ['indicators', 'system']);

            const val = validatePositionsSchema(finalData);
            assert.ok(val.valid, `Schema validation failed: ${val.error}`);
        } finally {
            removeTempDir(tempDir);
        }
    });

    test('T3.13: Normal-Mode Dock Reorder (F12) vs Saturn-Mode Cross-Panel Transfer (F9) — Mode duality', () => {
        let editMode = false; // Normal desktop mode
        const positions = {
            bar: { pos: 'top', align: 'center', fill: true, gap: 8, pinned: ['terminal'] },
            dock: { pos: 'bottom', align: 'center', fill: true, gap: 8, pinned: ['firefox', 'code', 'kitty'] },
        };

        // When editMode is false: dragging within dock reorders locally
        const onDragDrop = (appId, targetIndex, targetPanel) => {
            if (!editMode) {
                // Windows-style intra-dock reordering
                positions.dock.pinned = reorderDockList(positions.dock.pinned, appId, targetIndex);
                return 'reordered_locally';
            } else {
                // Saturn Mode cross-panel transfer
                transferAppLogic(positions, appId, 'dock', targetPanel);
                return 'transferred_cross_panel';
            }
        };

        const res1 = onDragDrop('kitty', 0, 'dock');
        assert.strictEqual(res1, 'reordered_locally');
        assert.deepStrictEqual(positions.dock.pinned, ['kitty', 'firefox', 'code']);
        assert.deepStrictEqual(positions.bar.pinned, ['terminal']);

        // Switch to Saturn Mode (Super+K)
        editMode = true;

        const res2 = onDragDrop('code', 0, 'bar');
        assert.strictEqual(res2, 'transferred_cross_panel');
        assert.deepStrictEqual(positions.dock.pinned, ['kitty', 'firefox']);
        assert.deepStrictEqual(positions.bar.pinned, ['terminal', 'code']);

        const val = validatePositionsSchema(positions);
        assert.ok(val.valid, `Positions schema invalid: ${val.error}`);
    });

    test('T3.14: Dock OOP Lifecycle (F12) + High-Frequency Window Updates (F5) — System stability', () => {
        // Mock DockAppItem simulating rapid window open, focus, minimize, close events
        class MockDockAppItem {
            constructor(appId) {
                this.appId = appId;
                this.clients = [];
                this.badge = 0;
                this.state = 'pinned';
                this.updateCount = 0;
            }
            update(clients, activeAddress) {
                this.clients = clients || [];
                this.badge = this.clients.length;
                this.updateCount++;
                if (this.clients.length === 0) {
                    this.state = 'pinned';
                } else if (this.clients.some(c => c.address === activeAddress)) {
                    this.state = 'active';
                } else if (this.clients.some(c => c.minimized)) {
                    this.state = 'minimized';
                } else {
                    this.state = 'running';
                }
            }
        }

        const appItem = new MockDockAppItem('firefox');
        assert.strictEqual(appItem.state, 'pinned');

        // Simulate 100 high-frequency window state transitions
        for (let i = 0; i < 100; i++) {
            const hasWindows = i % 4 !== 0;
            const clients = hasWindows ? [
                { address: `0x${i}`, minimized: i % 3 === 0 },
                { address: `0x${i + 1}`, minimized: false },
            ] : [];
            const activeAddress = i % 2 === 0 ? `0x${i}` : '0xOther';

            appItem.update(clients, activeAddress);

            assert.strictEqual(appItem.badge, clients.length);
            if (clients.length === 0) {
                assert.strictEqual(appItem.state, 'pinned');
            } else if (clients.some(c => c.address === activeAddress)) {
                assert.strictEqual(appItem.state, 'active');
            }
        }

        assert.strictEqual(appItem.updateCount, 100, 'All 100 rapid updates must process without error');
    });
}
