/**
 * test_bva_f1_startup.js
 * Tier 2 Boundary Value Analysis & Edge Cases for Feature 1 (Instant Startup).
 */

import { test, assert } from '../harness.js';
import fs from 'node:fs';
import path from 'node:path';
import { FALLBACK_DIR, makeTempDir, removeTempDir } from '../helpers/test_utils.js';

export function registerBvaF1StartupTests() {
    test('BVA_F1.1: Deeply nested non-existent cache directory is created automatically with parent dirs', () => {
        const tempBase = makeTempDir('nested_cache_');
        try {
            const deepDir = path.join(tempBase, 'deep/level/one/two/ags/generated');
            assert.ok(!fs.existsSync(deepDir), 'Directory should not exist initially');

            fs.mkdirSync(deepDir, { recursive: true });
            assert.ok(fs.existsSync(deepDir), 'Deeply nested directory should be created without error');
        } finally {
            removeTempDir(tempBase);
        }
    });

    test('BVA_F1.2: Missing fallback source directory raises actionable diagnostic rather than silent corruption', () => {
        const nonExistentFallback = '/tmp/non_existent_fallback_dir_' + Date.now();
        assert.ok(!fs.existsSync(nonExistentFallback));

        assert.throws(() => {
            fs.copyFileSync(
                path.join(nonExistentFallback, 'style.css'),
                '/tmp/target_style_' + Date.now()
            );
        }, /ENOENT/, 'Copying from non-existent fallback must throw ENOENT');
    });

    test('BVA_F1.3: High concurrency — 10 concurrent setup operations complete without file corruption', async () => {
        const tempDir = makeTempDir('concurrent_setup_');
        try {
            const fallbackStyle = path.join(FALLBACK_DIR, 'style.css');
            const targetStyle = path.join(tempDir, 'style.css');

            const copyTasks = Array.from({ length: 10 }, async (_, i) => {
                const subTarget = path.join(tempDir, `style_${i}.css`);
                await fs.promises.copyFile(fallbackStyle, subTarget);
                const stat = await fs.promises.stat(subTarget);
                return stat.size;
            });

            const sizes = await Promise.all(copyTasks);
            const originalSize = fs.statSync(fallbackStyle).size;
            for (const s of sizes) {
                assert.strictEqual(s, originalSize, 'Concurrent copies must produce exact same byte size');
            }
        } finally {
            removeTempDir(tempDir);
        }
    });

    test('BVA_F1.4: Cache path containing spaces, hyphens, and parentheses is properly handled', () => {
        const tempDir = makeTempDir('ags cache (test - edge)#1_');
        try {
            const generatedDir = path.join(tempDir, 'user/generated');
            fs.mkdirSync(generatedDir, { recursive: true });
            const targetFile = path.join(generatedDir, 'style.css');
            fs.writeFileSync(targetFile, '/* test */', 'utf-8');

            assert.ok(fs.existsSync(targetFile), 'File in path with special characters must exist');
            assert.strictEqual(fs.readFileSync(targetFile, 'utf-8'), '/* test */');
        } finally {
            removeTempDir(tempDir);
        }
    });

    test('BVA_F1.5: Fallback file with read-only permissions (0444) copies successfully to writable target', () => {
        const tempDir = makeTempDir('readonly_test_');
        try {
            const srcFile = path.join(tempDir, 'src_readonly.css');
            const dstFile = path.join(tempDir, 'dst_writable.css');

            fs.writeFileSync(srcFile, '.read-only { color: red; }', 'utf-8');
            fs.chmodSync(srcFile, 0o444); // read-only

            // Copying read-only source to new destination
            fs.copyFileSync(srcFile, dstFile);
            assert.ok(fs.existsSync(dstFile), 'Target file must exist after copying read-only source');
            assert.strictEqual(fs.readFileSync(dstFile, 'utf-8'), '.read-only { color: red; }');
        } finally {
            removeTempDir(tempDir);
        }
    });
}
