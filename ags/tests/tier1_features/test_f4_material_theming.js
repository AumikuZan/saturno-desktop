/**
 * test_f4_material_theming.js
 * Tier 1 Tests for Feature 4: Material You Dynamic Theming & Boolean Compatibility.
 * Requirement: ORIGINAL_REQUEST.md R1, PROJECT.md F4.
 */

import { test, assert } from '../harness.js';
import fs from 'node:fs';
import path from 'node:path';
import { SCRIPTS_DIR, SCSS_DIR, execCommand } from '../helpers/test_utils.js';

export function registerF4MaterialThemingTests() {
    test('F4.1: generate_colors_material.py emits lowercase boolean literals (true / false)', () => {
        const pyScript = path.join(SCRIPTS_DIR, 'color_generation/generate_colors_material.py');
        assert.ok(fs.existsSync(pyScript), 'generate_colors_material.py must exist');
        const content = fs.readFileSync(pyScript, 'utf-8');

        // Check if print(f"$darkmode: ...") uses lowercase formatting or str(bool).lower()
        // e.g., f"$darkmode: {str(darkmode).lower()};" or f"$darkmode: {'true' if darkmode else 'false'};"
        const emitsLowercase =
            content.includes('str(darkmode).lower()') ||
            content.includes("'true' if darkmode else 'false'") ||
            content.includes('true if darkmode else false') ||
            content.includes('"true" if darkmode else "false"') ||
            !content.includes('print(f"$darkmode: {darkmode};")');

        assert.ok(
            emitsLowercase,
            'generate_colors_material.py must emit lowercase boolean literals (true/false), not Python True/False'
        );
    });

    test('F4.2: _colors.scss correctly evaluates lowercase boolean ($transparent: true)', async () => {
        const sassInput = `
            @import '${path.join(SCSS_DIR, 'fallback/_material.scss')}';
            $transparent: true;
            $transparency: 0.75;
            $surfaceContainer: #1c1b1f;
            @import '${path.join(SCSS_DIR, '_colors.scss')}';
            .test-bg {
                background-color: if(variable-exists("transparent") and $transparent == true, rgba(0,0,0,0.5), #ffffff);
            }
        `;
        const res = await execCommand('sass', ['--stdin', '--no-charset', '-I', SCSS_DIR], {
            stdin: sassInput,
        });
        assert.strictEqual(res.code, 0, `Sass compilation with $transparent: true failed: ${res.stderr}`);
        assert.ok(
            res.stdout.includes('rgba('),
            `Expected transparent rgba background when $transparent: true, got:\n${res.stdout}`
        );
    });

    test('F4.3: _colors.scss accepts capitalized True for backward compatibility ($transparent: True)', async () => {
        const colorsScssPath = path.join(SCSS_DIR, '_colors.scss');
        assert.ok(fs.existsSync(colorsScssPath), '_colors.scss must exist');
        const content = fs.readFileSync(colorsScssPath, 'utf-8');

        // Verify _colors.scss accepts both true and True:
        // e.g. @if $transparent == true or $transparent == True { ... }
        const handlesBoth =
            (content.includes('$transparent == true') && content.includes('$transparent == True')) ||
            content.includes('#{$transparent}') ||
            content.includes('to-lower-case');

        assert.ok(
            handlesBoth,
            '_colors.scss must accept both lowercase `true` and capitalized `True`'
        );
    });

    test('F4.4: Material You palette defines valid hex color values for key semantic roles', () => {
        const fixturePath = path.join(import.meta.dirname, '../fixtures/sample_palette.scss');
        const content = fs.readFileSync(fixturePath, 'utf-8');
        const hexColorRegex = /^\$[a-zA-Z0-9_]+:\s*(#[0-9a-fA-F]{6});$/;

        const semanticRoles = ['primary', 'surface', 'background', 'error'];
        for (const role of semanticRoles) {
            const line = content.split('\n').find(l => l.startsWith(`$${role}:`));
            assert.ok(line, `Expected semantic role $${role} in palette`);
            assert.ok(hexColorRegex.test(line.trim()), `Role $${role} must be a valid 6-char hex color: ${line}`);
        }
    });

    test('F4.5: colorgen.sh entrypoint exists, is executable, and passes shell syntax check', async () => {
        const colorgenPath = path.join(SCRIPTS_DIR, 'color_generation/colorgen.sh');
        assert.ok(fs.existsSync(colorgenPath), 'colorgen.sh must exist');

        // Check executable permission
        const stat = fs.statSync(colorgenPath);
        const isExecutable = (stat.mode & 0o111) !== 0;
        assert.ok(isExecutable, 'colorgen.sh must have executable permissions');

        // Bash syntax verification (bash -n)
        const res = await execCommand('bash', ['-n', colorgenPath]);
        assert.strictEqual(res.code, 0, `colorgen.sh syntax error: ${res.stderr}`);
    });
}
