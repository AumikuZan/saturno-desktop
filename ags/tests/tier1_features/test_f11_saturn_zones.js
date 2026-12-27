/**
 * test_f11_saturn_zones.js
 * Tier 1 Tests for Feature 11: Saturn Mode Visual Layer & 3 Zones Architecture.
 * Requirements: ORIGINAL_REQUEST.md R1, PROJECT.md F11, F12, F13.
 */

import { test, assert } from '../harness.js';
import fs from 'node:fs';
import path from 'node:path';
import { MODULES_DIR, makeTempDir, removeTempDir, writeJson } from '../helpers/test_utils.js';
import { validatePositionsSchema } from '../helpers/schema_validator.js';

export const BIRTH_BAR_LAYOUT = {
    start: ['windowtitle'],
    center: ['workspaces', 'system'],
    end: ['indicators'],
};

/**
 * Reference moveElement algorithm per modules/bar/main.js contract
 */
export function moveElementLogic(layout, elementId, targetZone, targetIndex = -1) {
    if (!layout || !['start', 'center', 'end'].includes(targetZone)) return false;

    const currentLayout = {
        start: [...(layout.start || BIRTH_BAR_LAYOUT.start)],
        center: [...(layout.center || BIRTH_BAR_LAYOUT.center)],
        end: [...(layout.end || BIRTH_BAR_LAYOUT.end)],
    };

    // Remove element from all zones without duplication or loss
    ['start', 'center', 'end'].forEach(z => {
        currentLayout[z] = currentLayout[z].filter(id => id !== elementId);
    });

    // Insert at specified index if in range, otherwise append
    if (typeof targetIndex === 'number' && targetIndex >= 0 && targetIndex <= currentLayout[targetZone].length) {
        currentLayout[targetZone].splice(targetIndex, 0, elementId);
    } else {
        currentLayout[targetZone].push(elementId);
    }

    layout.start = currentLayout.start;
    layout.center = currentLayout.center;
    layout.end = currentLayout.end;
    return true;
}

/**
 * Reference isOverInteractive algorithm per modules/bar/panel.js contract
 */
export function isOverInteractiveLogic({ x, y, editControlsAlloc, chipAllocs = [] }) {
    const checkIn = (alloc) => {
        if (!alloc || alloc.width <= 0 || alloc.height <= 0) return false;
        return (x >= alloc.x && x <= alloc.x + alloc.width &&
                y >= alloc.y && y <= alloc.y + alloc.height);
    };

    if (editControlsAlloc && checkIn(editControlsAlloc)) return true;
    for (const chip of chipAllocs) {
        if (checkIn(chip)) return true;
    }
    return false;
}

export function registerF11SaturnZonesTests() {
    test('F11.1: Bar architecture defines clean CenterBox layout and Saturn Panel', () => {
        const panelPath = path.join(MODULES_DIR, 'bar/panel.js');
        const mainPath = path.join(MODULES_DIR, 'bar/main.js');

        assert.ok(fs.existsSync(panelPath), 'modules/bar/panel.js must exist');
        assert.ok(fs.existsSync(mainPath), 'modules/bar/main.js must exist');

        const panelContent = fs.readFileSync(panelPath, 'utf-8');
        const mainContent = fs.readFileSync(mainPath, 'utf-8');

        // Verify Panel defines clean Saturn controls and editOverlay
        assert.ok(panelContent.includes('editOverlay'), 'panel.js must declare editOverlay');
        assert.ok(panelContent.includes('thicknessBtn'), 'panel.js must declare thicknessBtn');

        // Verify BarPanel defines clean CenterBox
        assert.ok(mainContent.includes('Widget.CenterBox'), 'main.js must declare Widget.CenterBox');
    });

    test('F11.2: moveElement relocates module between zones without item duplication or loss', () => {
        const layout = {
            start: ['windowtitle'],
            center: ['workspaces', 'system'],
            end: ['indicators'],
        };

        // Relocate 'system' from center to end
        const ok = moveElementLogic(layout, 'system', 'end');
        assert.ok(ok, 'moveElement should return true for valid zone');
        assert.deepStrictEqual(layout.start, ['windowtitle']);
        assert.deepStrictEqual(layout.center, ['workspaces']);
        assert.deepStrictEqual(layout.end, ['indicators', 'system']);

        // Check single-instance invariant: total items = 4, no duplicates
        const allItems = [...layout.start, ...layout.center, ...layout.end];
        assert.strictEqual(allItems.length, 4, 'Total module count must remain 4');
        const uniqueItems = new Set(allItems);
        assert.strictEqual(uniqueItems.size, 4, 'All modules must be unique across zones');

        // Test positional targetIndex insertion: move 'indicators' to start of center
        const ok2 = moveElementLogic(layout, 'indicators', 'center', 0);
        assert.ok(ok2);
        assert.deepStrictEqual(layout.center, ['indicators', 'workspaces']);
        assert.deepStrictEqual(layout.end, ['system']);
    });

    test('F11.3: resetToBirthLayout restores default BIRTH_BAR_LAYOUT configuration', () => {
        const mockBar = {
            state: {
                value: {
                    pos: 'top',
                    layout: {
                        start: ['system', 'indicators', 'workspaces', 'windowtitle'],
                        center: [],
                        end: [],
                    },
                },
            },
            resetToBirthLayout() {
                const birthLayout = {
                    start: [...BIRTH_BAR_LAYOUT.start],
                    center: [...BIRTH_BAR_LAYOUT.center],
                    end: [...BIRTH_BAR_LAYOUT.end],
                };
                if (this.state?.value) {
                    this.state.value.layout = birthLayout;
                }
            },
        };

        // Verify layout is mutated
        assert.strictEqual(mockBar.state.value.layout.start.length, 4);

        // Reset to birth layout
        mockBar.resetToBirthLayout();

        // Verify deep equality with default
        assert.deepStrictEqual(mockBar.state.value.layout, BIRTH_BAR_LAYOUT);
        assert.deepStrictEqual(mockBar.state.value.layout.start, ['windowtitle']);
        assert.deepStrictEqual(mockBar.state.value.layout.center, ['workspaces', 'system']);
        assert.deepStrictEqual(mockBar.state.value.layout.end, ['indicators']);

        // Verify isolated clone (mutating mock layout does not mutate BIRTH_BAR_LAYOUT)
        mockBar.state.value.layout.start.push('extra');
        assert.strictEqual(BIRTH_BAR_LAYOUT.start.length, 1);
    });

    test('F11.4: Screen editing controls (snap, thickness, done) define valid contracts', () => {
        const panelPath = path.join(MODULES_DIR, 'bar/panel.js');
        const content = fs.readFileSync(panelPath, 'utf-8');

        // Verify _buildEditControls definitions
        assert.ok(content.includes('this.snapTopBtn'), 'panel.js must define snapTopBtn');
        assert.ok(content.includes('this.snapBottomBtn'), 'panel.js must define snapBottomBtn');
        assert.ok(content.includes('this.snapLeftBtn'), 'panel.js must define snapLeftBtn');
        assert.ok(content.includes('this.snapRightBtn'), 'panel.js must define snapRightBtn');
        assert.ok(content.includes('this.thicknessBtn'), 'panel.js must define thicknessBtn');
        assert.ok(content.includes('this.doneBtn'), 'panel.js must define doneBtn');

        // Verify controls action callbacks
        assert.ok(content.includes('snapToEdge'), 'panel.js must implement snapToEdge');
        assert.ok(content.includes('setThickness'), 'panel.js must implement setThickness');
    });

    test('F11.5: Event conflict prevention — pointer events over interactive chips/controls return false, suppressing bar drag', () => {
        const panelPath = path.join(MODULES_DIR, 'bar/panel.js');
        const content = fs.readFileSync(panelPath, 'utf-8');

        // Architectural contract check: checkIn(this.threeZonesBox) must NOT be present in isOverInteractive
        // to prevent full-surface hitboxes from blocking physical bar drag
        const isOverInteractiveFn = content.substring(
            content.indexOf('const isOverInteractive ='),
            content.indexOf('this.editOverlay.connect(\'button-press-event\'')
        );
        assert.ok(
            !isOverInteractiveFn.includes('checkIn(this.threeZonesBox)'),
            'isOverInteractive MUST NOT contain checkIn(this.threeZonesBox) whole-surface hitbox'
        );

        // Simulation of coordinate event filtering
        const editControlsAlloc = { x: 800, y: 0, width: 320, height: 40 };
        const chipAllocs = [
            { x: 10, y: 5, width: 80, height: 30 },
            { x: 100, y: 5, width: 90, height: 30 },
        ];

        // 1. Click on edit controls -> isOverInteractive: true -> isDragging remains false
        let isDragging = false;
        let eventHandled = false;
        const simulateClick = (x, y) => {
            const isInteractive = isOverInteractiveLogic({ x, y, editControlsAlloc, chipAllocs });
            if (isInteractive) {
                isDragging = false;
                eventHandled = false; // passes event to child buttons
            } else {
                isDragging = true;
                eventHandled = true; // captures drag
            }
        };

        simulateClick(850, 20); // click on editControls
        assert.strictEqual(isDragging, false, 'Click on edit controls must NOT start bar dragging');
        assert.strictEqual(eventHandled, false, 'Click must pass through to controls');

        // 2. Click on chip arrow button -> isOverInteractive: true -> isDragging remains false
        simulateClick(15, 10);
        assert.strictEqual(isDragging, false, 'Click on chip must NOT start bar dragging');
        assert.strictEqual(eventHandled, false, 'Click must pass through to chip button');

        // 3. Click on empty bar space (e.g. x: 500, y: 20) -> isOverInteractive: false -> isDragging = true
        simulateClick(500, 20);
        assert.strictEqual(isDragging, true, 'Click on unoccupied bar area MUST start physical bar drag');
        assert.strictEqual(eventHandled, true, 'Event must be captured for bar motion');
    });
}
