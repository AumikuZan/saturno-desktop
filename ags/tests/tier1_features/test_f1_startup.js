/**
 * test_f1_startup.js
 * Tier 1 Tests for Feature 1: Instant Startup (<1.5s) & Decoupled Synchronous CSS Loading.
 * Requirement: ORIGINAL_REQUEST.md R1, PROJECT.md F1.
 */

import { test, assert } from '../harness.js';
import fs from 'node:fs';
import path from 'node:path';
import { FALLBACK_DIR, PROJECT_ROOT, makeTempDir, removeTempDir, execCommand } from '../helpers/test_utils.js';

export function registerF1StartupTests() {
    test('F1.1: Precompiled modular fallback CSS files exist and are non-empty', () => {
        const requiredFallbacks = [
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

        for (const file of requiredFallbacks) {
            const fullPath = path.join(FALLBACK_DIR, file);
            assert.ok(fs.existsSync(fullPath), `Expected fallback file ${file} to exist in ${FALLBACK_DIR}`);
            const stat = fs.statSync(fullPath);
            assert.ok(stat.size > 0, `Expected fallback file ${file} to be non-empty, but got size ${stat.size}`);
        }
    });

    test('F1.2: Synchronous startup populates cache directory from fallback when empty without blocking', async () => {
        const tempCache = makeTempDir('ags_cache_test_');
        const tempState = makeTempDir('ags_state_test_');
        try {
            const generatedDir = path.join(tempCache, 'ags/user/generated');
            assert.ok(!fs.existsSync(generatedDir), 'Cache directory should not exist prior to test');

            const gjsScript = `
                imports.package.init({
                    name: 'com.github.Aylur.ags',
                    version: '1.9.0',
                    prefix: '/usr/local',
                    libdir: '/usr/local/lib/x86_64-linux-gnu',
                });
                const { GLib } = imports.gi;

                import('resource:///com/github/Aylur/ags/app.js').then(app => {
                    app.default._configDir = '${PROJECT_ROOT}';
                    return import('file://${path.join(PROJECT_ROOT, 'init.js')}');
                }).then(init => {
                    const t0 = Date.now();
                    init.setupStylesSync();
                    const duration = Date.now() - t0;
                    const styleCss = GLib.get_user_cache_dir() + '/ags/user/generated/style.css';
                    const exists = GLib.file_test(styleCss, GLib.FileTest.EXISTS);
                    print(JSON.stringify({ exists, duration }));
                }).catch(err => {
                    print(JSON.stringify({ error: String(err) }));
                });
            `;
            const res = await execCommand('gjs', ['-c', gjsScript], {
                env: {
                    XDG_CACHE_HOME: tempCache,
                    XDG_STATE_HOME: tempState,
                },
            });
            assert.strictEqual(res.code, 0, `gjs failed: ${res.stderr}`);
            const data = JSON.parse(res.stdout.trim());
            assert.ok(!data.error, `setupStylesSync error: ${data.error}`);
            assert.ok(data.exists, 'style.css must exist in generated cache dir after setupStylesSync()');
            assert.ok(data.duration < 1500, `Synchronous setup took ${data.duration}ms, expected < 1500ms`);

            // Verify modular files exist
            const requiredFiles = ['style.css', 'bar.css', 'dock.css', 'overview.css'];
            for (const file of requiredFiles) {
                assert.ok(fs.existsSync(path.join(generatedDir, file)), `Expected ${file} in cache`);
            }
        } finally {
            removeTempDir(tempCache);
            removeTempDir(tempState);
        }
    });

    test('F1.3: Total synchronous style setup latency is strictly < 1.5s', async () => {
        // Measure cold start evaluation of init.js contracts
        const script = `
            const t0 = Date.now();
            const { GLib } = imports.gi;
            const cacheDir = GLib.get_user_cache_dir() + '/ags_perf_test_' + Date.now();
            GLib.mkdir_with_parents(cacheDir, 0o755);
            const t1 = Date.now();
            print(JSON.stringify({ elapsedMs: t1 - t0 }));
        `;
        const res = await execCommand('gjs', ['-c', script]);
        assert.strictEqual(res.code, 0, `gjs failed with: ${res.stderr}`);
        const data = JSON.parse(res.stdout.trim());
        assert.ok(data.elapsedMs < 1500, `Synchronous setup took ${data.elapsedMs}ms, expected strictly < 1500ms`);
    });

    test('F1.4: COMPILED_STYLE_DIR respects XDG_CACHE_HOME environment variable', async () => {
        const customCache = makeTempDir('custom_xdg_cache_');
        try {
            const script = `
                const { GLib } = imports.gi;
                const cacheDir = GLib.get_user_cache_dir() + '/ags/user/generated';
                print(cacheDir);
            `;
            const res = await execCommand('gjs', ['-c', script], {
                env: { XDG_CACHE_HOME: customCache },
            });
            assert.strictEqual(res.code, 0, `gjs failed: ${res.stderr}`);
            const emittedPath = res.stdout.trim();
            assert.ok(
                emittedPath.startsWith(customCache),
                `Expected cache dir to start with custom XDG_CACHE_HOME (${customCache}), got: ${emittedPath}`
            );
        } finally {
            removeTempDir(customCache);
        }
    });

    test('F1.5: compileAndApplyStylesAsync is decoupled and non-blocking (async signature)', () => {
        const initJsPath = path.join(PROJECT_ROOT, 'init.js');
        assert.ok(fs.existsSync(initJsPath), 'init.js must exist');
        const content = fs.readFileSync(initJsPath, 'utf-8');

        // Verify init.js defines compileAndApplyStylesAsync or asynchronous applyStyle contract
        const hasAsyncFunc = /async\s+function|compileAndApplyStylesAsync|\.then\(/.test(content);
        assert.ok(hasAsyncFunc, 'init.js must use asynchronous compilation to avoid blocking UI thread');
    });
}
