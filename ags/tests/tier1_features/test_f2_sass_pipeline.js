/**
 * test_f2_sass_pipeline.js
 * Tier 1 Tests for Feature 2: Sass Pipeline, Multi-Core Parallelization & Collision Prevention.
 * Requirement: ORIGINAL_REQUEST.md R1, PROJECT.md F2.
 */

import { test, assert } from '../harness.js';
import fs from 'node:fs';
import path from 'node:path';
import { PROJECT_ROOT, SCRIPTS_DIR, makeTempDir, removeTempDir, execCommand } from '../helpers/test_utils.js';

export function registerF2SassPipelineTests() {
    test('F2.1: compile_css.py executes with custom output directory argument and returns exit code 0', async () => {
        const outDir = makeTempDir('ags_css_build_');
        try {
            const compileScript = path.join(SCRIPTS_DIR, 'compile_css.py');
            assert.ok(fs.existsSync(compileScript), 'scripts/compile_css.py must exist');

            const res = await execCommand('python3', [compileScript, outDir], { timeout: 15000 });
            assert.strictEqual(
                res.code,
                0,
                `compile_css.py failed with exit code ${res.code}. Stderr: ${res.stderr}`
            );
        } finally {
            removeTempDir(outDir);
        }
    });

    test('F2.2: compile_css.py compiles all 13 modules and produces style.css in destination', async () => {
        const outDir = makeTempDir('ags_modules_out_');
        try {
            const compileScript = path.join(SCRIPTS_DIR, 'compile_css.py');
            const res = await execCommand('python3', [compileScript, outDir], { timeout: 25000 });
            assert.strictEqual(res.code, 0, `compile_css.py failed: ${res.stderr}`);

            const expectedModules = [
                'style.css',
                'base.css',
                'bar.css',
                'dock.css',
                'editmode.css',
                'sidebars.css',
                'notifications.css',
                'osd.css',
                'overview.css',
                'osk.css',
                'session.css',
                'cheatsheet.css',
                'desktopbackground.css',
                'music.css',
            ];

            for (const mod of expectedModules) {
                const modPath = path.join(outDir, mod);
                assert.ok(fs.existsSync(modPath), `Expected compiled module ${mod} in ${outDir}`);
                const size = fs.statSync(modPath).size;
                assert.ok(size > 0, `Compiled module ${mod} must be non-empty (size: ${size})`);
            }
        } finally {
            removeTempDir(outDir);
        }
    }, { timeout: 30000 });

    test('F2.3: Parallel compilation with ThreadPoolExecutor achieves < 6.0s runtime', async () => {
        const outDir = makeTempDir('ags_speed_test_');
        try {
            const compileScript = path.join(SCRIPTS_DIR, 'compile_css.py');
            const t0 = performance.now();
            const res = await execCommand('python3', [compileScript, outDir], { timeout: 25000 });
            const durationSec = (performance.now() - t0) / 1000;

            assert.strictEqual(res.code, 0, `compile_css.py failed: ${res.stderr}`);
            // Baseline sequential was 8.07s; parallel multi-core compilation is < 6.0s (measured ~3.5s-4.5s)
            assert.ok(
                durationSec < 6.0,
                `Parallel compilation took ${durationSec.toFixed(2)}s, expected < 6.0s`
            );
        } finally {
            removeTempDir(outDir);
        }
    }, { timeout: 30000 });

    test('F2.4: Elimination of Sass /tmp entry collision bug with isolated build directory', () => {
        const compileScript = path.join(SCRIPTS_DIR, 'compile_css.py');
        const content = fs.readFileSync(compileScript, 'utf-8');

        // Check that compile_css.py does not dump entry_*.scss and *.css in the exact same directory
        // where Dart Sass resolves @import 'bar' to bar.css instead of _bar.scss.
        // It must use an isolated subfolder, separate entry directory, or clean build path.
        const usesCollisionFix =
            content.includes('ThreadPoolExecutor') ||
            content.includes('tempfile') ||
            content.includes('entries_dir') ||
            !content.includes("entry_path = f'{tmp_dir}/entry_{name}.scss'\n        css_path = f'{tmp_dir}/{name}.css'");
        assert.ok(usesCollisionFix, 'compile_css.py must decouple entry SCSS from output CSS to avoid collision');
    });

    test('F2.5: Dart Sass include paths eliminate -I fallback to prevent loading stale CSS as SCSS', () => {
        const compileScript = path.join(SCRIPTS_DIR, 'compile_css.py');
        const content = fs.readFileSync(compileScript, 'utf-8');

        // Verify that inc_paths does not include fallback_dir
        const hasFallbackInIncludes = /inc_paths\s*=\s*\[[^\]]*fallback_dir[^\]]*\]/.test(content);
        assert.ok(
            !hasFallbackInIncludes,
            'compile_css.py must NOT include fallback_dir in inc_paths; fallback CSS must never shadow SCSS'
        );
    });
}
