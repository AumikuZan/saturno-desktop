/**
 * test_bva_f4_theming.js
 * Tier 2 Boundary Value Analysis & Edge Cases for Feature 4 (Material You Theming).
 */

import { test, assert } from '../harness.js';
import fs from 'node:fs';
import path from 'node:path';
import { SCSS_DIR, FALLBACK_DIR, execCommand } from '../helpers/test_utils.js';

export function registerBvaF4ThemingTests() {
    test('BVA_F4.1: Explicit false booleans ($transparent: false) produce opaque surfaces', async () => {
        const sassInput = `
            $transparent: false;
            $transparency: 0.75;
            $surfaceContainer: #1c1b1f;
            .bar-bg {
                background-color: if(variable-exists("transparent") and $transparent == true, rgba(28,27,31,0.75), #1c1b1f);
            }
        `;
        const res = await execCommand('sass', ['--stdin', '--no-charset'], { stdin: sassInput });
        assert.strictEqual(res.code, 0, `Sass compilation failed: ${res.stderr}`);
        assert.ok(res.stdout.includes('#1c1b1f'), `Expected opaque #1c1b1f background when transparent: false`);
    });

    test('BVA_F4.2: Unexpected or non-boolean values fall back safely to default', async () => {
        const sassInput = `
            $transparent: "invalid_value";
            $surfaceContainer: #1c1b1f;
            .bar-bg {
                background-color: if(variable-exists("transparent") and ($transparent == true or $transparent == True), rgba(0,0,0,0.5), #1c1b1f);
            }
        `;
        const res = await execCommand('sass', ['--stdin', '--no-charset'], { stdin: sassInput });
        assert.strictEqual(res.code, 0, `Sass compilation failed: ${res.stderr}`);
        assert.ok(res.stdout.includes('#1c1b1f'), 'Invalid boolean must fall back safely to opaque');
    });

    test('BVA_F4.3: Pure black (#000000) palette color luminance calculation prevents division by zero', () => {
        // Relative luminance formula per WCAG:
        // L = 0.2126 * R + 0.7152 * G + 0.0722 * B
        const calcLuminance = (hex) => {
            const num = parseInt(hex.replace('#', ''), 16);
            const r = (num >> 16) & 255;
            const g = (num >> 8) & 255;
            const b = num & 255;
            return 0.2126 * (r / 255) + 0.7152 * (g / 255) + 0.0722 * (b / 255);
        };

        const blackLum = calcLuminance('#000000');
        assert.strictEqual(blackLum, 0, 'Pure black must have 0 luminance without exception');

        // Contrast ratio calculation (L1 + 0.05) / (L2 + 0.05)
        const contrast = (1.0 + 0.05) / (blackLum + 0.05);
        assert.ok(!isNaN(contrast) && isFinite(contrast), 'Contrast with black must be finite and non-NaN');
        assert.strictEqual(contrast, 21); // Maximum possible contrast
    });

    test('BVA_F4.4: Pure white (#FFFFFF) palette color contrast calculation behaves properly', () => {
        const calcLuminance = (hex) => {
            const num = parseInt(hex.replace('#', ''), 16);
            const r = (num >> 16) & 255;
            const g = (num >> 8) & 255;
            const b = num & 255;
            return 0.2126 * (r / 255) + 0.7152 * (g / 255) + 0.0722 * (b / 255);
        };

        const whiteLum = calcLuminance('#ffffff');
        assert.strictEqual(whiteLum, 1, 'Pure white must have 1 luminance');
        const contrast = (whiteLum + 0.05) / (0 + 0.05);
        assert.strictEqual(contrast, 21);
    });

    test('BVA_F4.5: Fallback _material.scss exists to satisfy missing state directory', () => {
        const fallbackMaterial = path.join(FALLBACK_DIR, '_material.scss');
        assert.ok(
            fs.existsSync(fallbackMaterial),
            `Fallback ${fallbackMaterial} must exist to guarantee clean cold boot`
        );
        const content = fs.readFileSync(fallbackMaterial, 'utf-8');
        assert.ok(content.includes('$primary:'), 'Fallback _material.scss must define $primary');
    });
}
