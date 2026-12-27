/**
 * test_f3_gtk3_css_blur.js
 * Tier 1 Tests for Feature 3: GTK3 CSS Engine Compliance & Hyprland Transparency / Blur.
 * Requirement: ORIGINAL_REQUEST.md R1, PROJECT.md F3.
 */

import { test, assert } from '../harness.js';
import fs from 'node:fs';
import path from 'node:path';
import { SCSS_DIR, FALLBACK_DIR, validateCssWithGtk3, parseHyprlandLayerRules } from '../helpers/test_utils.js';

export function registerF3Gtk3CssBlurTests() {
    test('F3.1: scss/_bar.scss contains 0 occurrences of prohibited "line-height"', () => {
        const barScssPath = path.join(SCSS_DIR, '_bar.scss');
        assert.ok(fs.existsSync(barScssPath), '_bar.scss must exist');
        const content = fs.readFileSync(barScssPath, 'utf-8');

        const matches = [...content.matchAll(/line-height\s*:\s*([^;]+);/g)];
        assert.strictEqual(
            matches.length,
            0,
            `Found ${matches.length} prohibited 'line-height' occurrences in _bar.scss: ${matches.map(m => m[0]).join(', ')}`
        );
    });

    test('F3.2: scss/fallback/*.css files contain 0 occurrences of prohibited "line-height"', () => {
        const fallbackFiles = fs.readdirSync(FALLBACK_DIR).filter(f => f.endsWith('.css'));
        const violations = [];

        for (const file of fallbackFiles) {
            const content = fs.readFileSync(path.join(FALLBACK_DIR, file), 'utf-8');
            const matches = [...content.matchAll(/line-height\s*:\s*([^;]+);/g)];
            if (matches.length > 0) {
                violations.push(`${file} (${matches.length} occurrences)`);
            }
        }

        assert.strictEqual(
            violations.length,
            0,
            `Prohibited 'line-height' found in fallback CSS files: ${violations.join(', ')}`
        );
    });

    test('F3.3: GTK3 Gtk.CssProvider parses scss/fallback/style.css with 0 errors', async () => {
        const styleCssPath = path.join(FALLBACK_DIR, 'style.css');
        assert.ok(fs.existsSync(styleCssPath), 'fallback/style.css must exist');

        const result = await validateCssWithGtk3(styleCssPath);
        assert.ok(
            result.valid,
            `GTK3 CssProvider failed to parse fallback style.css: ${result.output}`
        );
    });

    test('F3.4: Hyprland configuration contains universal blur layerrule', () => {
        const rules = parseHyprlandLayerRules();
        assert.ok(rules.length > 0, 'Hyprland config should have layer rules');

        const hasUniversalBlur = rules.some(
            r => (r.rule.toLowerCase() === 'blur' || r.rule.toLowerCase() === 'blur 1') &&
                 (r.target === '.*' || r.target === 'bar.*' || r.target === 'match:namespace .*')
        );
        assert.ok(
            hasUniversalBlur,
            `Hyprland config must contain blur layer rule (e.g. "layerrule = blur 1, match:namespace .*" or "blur, .*")`
        );
    });

    test('F3.5: Hyprland configuration contains ignorealpha 0.2 layerrule to eliminate black borders', () => {
        const rules = parseHyprlandLayerRules();
        const hasIgnoreAlpha02 = rules.some(
            r => (r.rule.toLowerCase().startsWith('ignorealpha') || r.rule.toLowerCase().startsWith('ignore_alpha')) &&
                 r.rule.includes('0.2')
        );
        assert.ok(
            hasIgnoreAlpha02,
            `Hyprland config must contain "layerrule = ignore_alpha 0.2, match:namespace .*" or legacy ignorealpha`
        );
    });
}
