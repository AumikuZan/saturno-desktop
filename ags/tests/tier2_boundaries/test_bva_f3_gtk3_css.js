/**
 * test_bva_f3_gtk3_css.js
 * Tier 2 Boundary Value Analysis & Edge Cases for Feature 3 (GTK3 CSS & Transparency).
 */

import { test, assert } from '../harness.js';
import { validateCssStringWithGtk3 } from '../helpers/test_utils.js';

export function registerBvaF3Gtk3CssTests() {
    test('BVA_F3.1: GTK3 CSS engine accepts negative margins and paddings', async () => {
        const css = '.test-widget { margin-top: -8px; margin-bottom: -4px; padding: 0px; }';
        const res = await validateCssStringWithGtk3(css);
        assert.ok(res.valid, `GTK3 CssProvider failed on negative margins: ${res.output}`);
    });

    test('BVA_F3.2: Extreme alpha transparency boundaries (0.0 fully transparent and 1.0 fully opaque)', async () => {
        const css = `
            .fully-transparent { background-color: rgba(0, 0, 0, 0.0); color: rgba(255, 255, 255, 0); }
            .fully-opaque { background-color: rgba(28, 27, 31, 1.0); color: rgba(255, 255, 255, 1); }
        `;
        const res = await validateCssStringWithGtk3(css);
        assert.ok(res.valid, `GTK3 CssProvider failed on boundary alpha values: ${res.output}`);
    });

    test('BVA_F3.3: Complex calc() expressions in sizing and margins are handled by GTK3', async () => {
        const css = '.calc-box { min-width: calc(100px - 32px); min-height: calc(48px + 8px); }';
        const res = await validateCssStringWithGtk3(css);
        assert.ok(res.valid, `GTK3 CssProvider failed on calc() expression: ${res.output}`);
    });

    test('BVA_F3.4: Pill and stadium border-radius extremes (9999px) parse cleanly', async () => {
        const css = '.stadium-pill { border-radius: 9999px; -gtk-outline-radius: 9999px; }';
        const res = await validateCssStringWithGtk3(css);
        assert.ok(res.valid, `GTK3 CssProvider failed on extreme border-radius: ${res.output}`);
    });

    test('BVA_F3.5: Validator accurately rejects prohibited "line-height" property and returns error', async () => {
        const badCss = '.bar-time { font-size: 14px; line-height: 1; color: white; }';
        const res = await validateCssStringWithGtk3(badCss);
        assert.strictEqual(res.valid, false, 'Validator must reject CSS containing line-height');
        assert.ok(res.output.includes('line-height'), 'Error message must specifically mention line-height');
    });
}
