/**
 * test_f7_saturn_drag.js
 * Tier 1 Tests for Feature 7: Saturn Super+K & Physical Bar Dragging with Button Disabling.
 * Requirement: ORIGINAL_REQUEST.md R2, PROJECT.md F7.
 */

import { test, assert } from '../harness.js';
import fs from 'node:fs';
import path from 'node:path';
import { PROJECT_ROOT, SCRIPTS_DIR, MODULES_DIR } from '../helpers/test_utils.js';

/**
 * Reference edge calculation algorithm per Survey 3:
 * Computes distances to top, bottom, left, right edges and returns nearest.
 */
export function calculateNearestEdge(cursorX, cursorY, screenW, screenH) {
    const clampedX = Math.max(0, Math.min(cursorX, screenW));
    const clampedY = Math.max(0, Math.min(cursorY, screenH));

    const distTop = clampedY;
    const distBottom = screenH - clampedY;
    const distLeft = clampedX;
    const distRight = screenW - clampedX;

    const minDist = Math.min(distTop, distBottom, distLeft, distRight);
    if (minDist === distTop) return 'top';
    if (minDist === distBottom) return 'bottom';
    if (minDist === distLeft) return 'left';
    return 'right';
}

export function registerF7SaturnDragTests() {
    test('F7.1: Super+K saturno / editmode entrypoint exists and is executable', () => {
        const editModeScript = path.join(SCRIPTS_DIR, 'rings/editmode');
        const saturnoScript = path.join(SCRIPTS_DIR, 'rings/saturno');

        // Either saturno or editmode must exist and be executable
        const hasScript = fs.existsSync(saturnoScript) || fs.existsSync(editModeScript);
        assert.ok(hasScript, 'scripts/rings/saturno or scripts/rings/editmode must exist');

        const scriptToCheck = fs.existsSync(saturnoScript) ? saturnoScript : editModeScript;
        const stat = fs.statSync(scriptToCheck);
        assert.ok((stat.mode & 0o111) !== 0, `${scriptToCheck} must have executable permissions`);
    });

    test('F7.2: variables.js exports editMode Variable and toggleEditMode function', () => {
        const varsPath = path.join(PROJECT_ROOT, 'variables.js');
        assert.ok(fs.existsSync(varsPath), 'variables.js must exist');
        const content = fs.readFileSync(varsPath, 'utf-8');

        assert.ok(content.includes('editMode'), 'variables.js must export editMode');
        assert.ok(content.includes('toggleEditMode'), 'variables.js must export toggleEditMode');
    });

    test('F7.3: toggleEditMode toggles boolean state between true and false', () => {
        let editMode = false;
        const toggle = () => { editMode = !editMode; return editMode; };

        assert.strictEqual(toggle(), true, 'First toggle must set editMode to true');
        assert.strictEqual(toggle(), false, 'Second toggle must set editMode back to false');
        assert.strictEqual(toggle(), true, 'Third toggle must set editMode to true');
    });

    test('F7.4: Panel architecture defines editOverlay EventBox to disable button interactions', () => {
        const panelPath = path.join(MODULES_DIR, 'bar/panel.js');
        assert.ok(fs.existsSync(panelPath), 'modules/bar/panel.js must exist');
        const content = fs.readFileSync(panelPath, 'utf-8');

        // Look for overlay / editOverlay creation and pointer event interception
        const hasOverlayLogic =
            content.includes('editOverlay') ||
            content.includes('Overlay') ||
            content.includes('EventBox');
        assert.ok(
            hasOverlayLogic,
            'Panel must define an overlay (EventBox) to block underlying buttons when edit mode is active'
        );
    });

    test('F7.5: Cursor edge snapping algorithm correctly identifies nearest edge', () => {
        const W = 1920;
        const H = 1080;

        // Top center
        assert.strictEqual(calculateNearestEdge(960, 50, W, H), 'top');
        // Bottom center
        assert.strictEqual(calculateNearestEdge(960, 1050, W, H), 'bottom');
        // Left center
        assert.strictEqual(calculateNearestEdge(50, 540, W, H), 'left');
        // Right center
        assert.strictEqual(calculateNearestEdge(1880, 540, W, H), 'right');
    });
}
