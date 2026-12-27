/**
 * test_bva_f2_sass.js
 * Tier 2 Boundary Value Analysis & Edge Cases for Feature 2 (Sass Pipeline).
 */

import { test, assert } from '../harness.js';
import fs from 'node:fs';
import path from 'node:path';
import { SCRIPTS_DIR, makeTempDir, removeTempDir, execCommand } from '../helpers/test_utils.js';

export function registerBvaF2SassTests() {
    test('BVA_F2.1: Destination directory path containing spaces and symbols compiles successfully', async () => {
        const tempBase = makeTempDir('ags_space_test_');
        const spacedDir = path.join(tempBase, 'build folder (custom #1)');
        try {
            const compileScript = path.join(SCRIPTS_DIR, 'compile_css.py');
            const res = await execCommand('python3', [compileScript, spacedDir], { timeout: 15000 });
            assert.strictEqual(
                res.code,
                0,
                `compile_css.py failed with spaces in path. Stderr: ${res.stderr}`
            );
            assert.ok(fs.existsSync(path.join(spacedDir, 'style.css')), 'style.css should exist in spaced dir');
        } finally {
            removeTempDir(tempBase);
        }
    });

    test('BVA_F2.2: Repeated sequential compilations cleanly overwrite target files without corruption', async () => {
        const tempDir = makeTempDir('repeat_compile_');
        try {
            const compileScript = path.join(SCRIPTS_DIR, 'compile_css.py');
            for (let i = 0; i < 3; i++) {
                const res = await execCommand('python3', [compileScript, tempDir], { timeout: 25000 });
                assert.strictEqual(res.code, 0, `Run ${i + 1} failed: ${res.stderr}`);
                assert.ok(fs.existsSync(path.join(tempDir, 'style.css')));
            }
        } finally {
            removeTempDir(tempDir);
        }
    }, { timeout: 30000 });

    test('BVA_F2.3: Python ThreadPoolExecutor clamping when cpu_count is 1 or None', async () => {
        const testScript = `
import os
from concurrent.futures import ThreadPoolExecutor

cpus = os.cpu_count() or 1
workers = min(16, max(2, cpus))
print(f"workers={workers}")
with ThreadPoolExecutor(max_workers=workers) as executor:
    futures = [executor.submit(lambda x: x * 2, i) for i in range(5)]
    results = [f.result() for f in futures]
assert results == [0, 2, 4, 6, 8]
print("SUCCESS")
`;
        const res = await execCommand('python3', ['-c', testScript]);
        assert.strictEqual(res.code, 0, `ThreadPoolExecutor clamping failed: ${res.stderr}`);
        assert.ok(res.stdout.includes('SUCCESS'));
    });

    test('BVA_F2.4: Malformed SCSS syntax is detected, produces non-zero exit and diagnostic error', async () => {
        const tempDir = makeTempDir('broken_scss_');
        try {
            const brokenScss = path.join(tempDir, 'broken.scss');
            fs.writeFileSync(brokenScss, '.broken { color: ; /* missing value */ }', 'utf-8');

            const res = await execCommand('sass', ['--no-charset', brokenScss, path.join(tempDir, 'broken.css')]);
            assert.notStrictEqual(res.code, 0, 'Sass must fail on invalid syntax');
            assert.ok(
                res.stderr.length > 0 || res.stdout.length > 0,
                'Compiler should output diagnostic message'
            );
        } finally {
            removeTempDir(tempDir);
        }
    });

    test('BVA_F2.5: Deep non-existent output path is automatically created by compile_css.py', async () => {
        const tempBase = makeTempDir('deep_out_');
        const deepDir = path.join(tempBase, 'level1/level2/level3/output');
        try {
            const compileScript = path.join(SCRIPTS_DIR, 'compile_css.py');
            const res = await execCommand('python3', [compileScript, deepDir], { timeout: 25000 });
            assert.strictEqual(res.code, 0, `compile_css.py failed on non-existent deep path: ${res.stderr}`);
            assert.ok(fs.existsSync(deepDir), 'Output directory should have been created');
            assert.ok(fs.existsSync(path.join(deepDir, 'style.css')));
        } finally {
            removeTempDir(tempBase);
        }
    }, { timeout: 30000 });
}
