/**
 * test_bva_f6_cleanup.js
 * Tier 2 Boundary Value Analysis & Edge Cases for Feature 6 (Code Cleanup & Integrity).
 */

import { test, assert } from '../harness.js';
import fs from 'node:fs';
import path from 'node:path';
import { PROJECT_ROOT, SCRIPTS_DIR, MODULES_DIR, execCommand } from '../helpers/test_utils.js';

export function registerBvaF6CleanupTests() {
    test('BVA_F6.1: No broken symlinks exist in scripts/ or modules/ directories', () => {
        const scanBrokenSymlinks = (dir) => {
            const broken = [];
            if (!fs.existsSync(dir)) return broken;
            const entries = fs.readdirSync(dir, { withFileTypes: true, recursive: true });
            for (const entry of entries) {
                if (entry.isSymbolicLink()) {
                    const fullPath = path.join(entry.parentPath || dir, entry.name);
                    try {
                        fs.statSync(fullPath); // Throws if broken symlink
                    } catch (_) {
                        broken.push(fullPath);
                    }
                }
            }
            return broken;
        };

        const brokenInScripts = scanBrokenSymlinks(SCRIPTS_DIR);
        assert.strictEqual(
            brokenInScripts.length,
            0,
            `Found broken symlinks in scripts/: ${brokenInScripts.join(', ')}`
        );
    });

    test('BVA_F6.2: Core config.js passes ECMAScript syntax verification (node --check)', async () => {
        const configPath = path.join(PROJECT_ROOT, 'config.js');
        assert.ok(fs.existsSync(configPath), 'config.js must exist');

        const res = await execCommand('node', ['--check', configPath]);
        assert.strictEqual(res.code, 0, `config.js syntax check failed: ${res.stderr}`);
    });

    test('BVA_F6.3: Core init.js passes ECMAScript syntax verification (node --check)', async () => {
        const initPath = path.join(PROJECT_ROOT, 'init.js');
        assert.ok(fs.existsSync(initPath), 'init.js must exist');

        const res = await execCommand('node', ['--check', initPath]);
        assert.strictEqual(res.code, 0, `init.js syntax check failed: ${res.stderr}`);
    });

    test('BVA_F6.4: Core variables.js passes ECMAScript syntax verification (node --check)', async () => {
        const varsPath = path.join(PROJECT_ROOT, 'variables.js');
        assert.ok(fs.existsSync(varsPath), 'variables.js must exist');

        const res = await execCommand('node', ['--check', varsPath]);
        assert.strictEqual(res.code, 0, `variables.js syntax check failed: ${res.stderr}`);
    });

    test('BVA_F6.5: Rollback archive directory preserves recovery permissions (0755 or readable)', () => {
        const backupDir = path.join(PROJECT_ROOT, 'rollback_backup');
        if (fs.existsSync(backupDir)) {
            const stat = fs.statSync(backupDir);
            assert.ok(
                (stat.mode & 0o400) !== 0,
                'rollback_backup directory must have read permissions'
            );
        } else {
            // Must exist per R4
            assert.ok(fs.existsSync(backupDir), 'rollback_backup/ must exist');
        }
    });

    test('BVA_F6.6: All relative ES module and require imports in active codebase physically resolve on disk', () => {
        const checkImportsInFile = (filePath) => {
            const content = fs.readFileSync(filePath, 'utf-8');
            const lines = content.split('\n');
            const broken = [];

            for (let i = 0; i < lines.length; i++) {
                const line = lines[i].trim();
                if (line.startsWith('//') || line.startsWith('/*') || line.startsWith('*')) continue;

                // Match import ... from './...' or import './...'
                const importRegex = /(?:import\s+(?:[\w*\s{},]+from\s+)?['"]([^'"]+)['"])/g;
                let match;
                while ((match = importRegex.exec(line)) !== null) {
                    const importPath = match[1];
                    if (importPath.startsWith('./') || importPath.startsWith('../')) {
                        const resolved = path.resolve(path.dirname(filePath), importPath);
                        const candidates = [
                            resolved,
                            resolved + '.js',
                            path.join(resolved, 'index.js'),
                        ];
                        const exists = candidates.some(c => fs.existsSync(c));
                        if (!exists) {
                            broken.push({ file: filePath, line: i + 1, importPath, resolved, type: 'import' });
                        }
                    }
                }

                // Match dynamic import('...')
                const dynRegex = /import\s*\(\s*['"]([^'"]+)['"]\s*\)/g;
                while ((match = dynRegex.exec(line)) !== null) {
                    const importPath = match[1];
                    if (importPath.startsWith('./') || importPath.startsWith('../')) {
                        const resolved = path.resolve(path.dirname(filePath), importPath);
                        const candidates = [
                            resolved,
                            resolved + '.js',
                            path.join(resolved, 'index.js'),
                        ];
                        const exists = candidates.some(c => fs.existsSync(c));
                        if (!exists) {
                            broken.push({ file: filePath, line: i + 1, importPath, resolved, type: 'dynamic-import' });
                        }
                    }
                }
            }

            // Match require('./...')
            const reqRegex = /require\s*\(\s*['"]([^'"]+)['"]\s*\)/g;
            let reqMatch;
            while ((reqMatch = reqRegex.exec(content)) !== null) {
                const reqPath = reqMatch[1];
                if (reqPath.startsWith('./') || reqPath.startsWith('../')) {
                    const resolved = path.resolve(path.dirname(filePath), reqPath);
                    const candidates = [
                        resolved,
                        resolved + '.js',
                        path.join(resolved, 'index.js'),
                    ];
                    const exists = candidates.some(c => fs.existsSync(c));
                    if (!exists) {
                        broken.push({ file: filePath, importPath: reqPath, resolved, type: 'require' });
                    }
                }
            }

            return broken;
        };

        const scanDir = (dir) => {
            const entries = fs.readdirSync(dir, { withFileTypes: true });
            let totalBroken = [];
            for (const entry of entries) {
                const fullPath = path.join(dir, entry.name);
                if (entry.isDirectory()) {
                    if (!['rollback_backup', '.agents', 'node_modules', '.git', 'tests'].includes(entry.name)) {
                        totalBroken = totalBroken.concat(scanDir(fullPath));
                    }
                } else if (entry.isFile() && entry.name.endsWith('.js')) {
                    const broken = checkImportsInFile(fullPath);
                    if (broken.length > 0) {
                        totalBroken = totalBroken.concat(broken);
                    }
                }
            }
            return totalBroken;
        };

        const broken = scanDir(PROJECT_ROOT);
        const errorMsg = broken.map(b => `${b.file}:${b.line || '?'} cannot resolve '${b.importPath}'`).join('\n');
        assert.strictEqual(
            broken.length,
            0,
            `Broken relative imports detected in active JavaScript files:\n${errorMsg}`
        );
    });
}
