/**
 * test_utils.js
 * Core utilities for E2E testing: process execution, file sandboxing, GTK3 CSS validation.
 */

import { spawn } from 'node:child_process';
import fs from 'node:fs';
import path from 'node:path';
import os from 'node:os';

export const PROJECT_ROOT = path.resolve(import.meta.dirname, '../..');
export const SCSS_DIR = path.join(PROJECT_ROOT, 'scss');
export const FALLBACK_DIR = path.join(SCSS_DIR, 'fallback');
export const SCRIPTS_DIR = path.join(PROJECT_ROOT, 'scripts');
export const MODULES_DIR = path.join(PROJECT_ROOT, 'modules');
export const HYPR_CONF = path.join(os.homedir(), '.config/hypr/hyprland.conf');
export const POSITIONS_FILE = path.join(PROJECT_ROOT, 'positions.json');

/**
 * Execute a command asynchronously with arguments and options
 */
export function execCommand(command, args = [], options = {}) {
    return new Promise((resolve) => {
        const timeout = options.timeout || 15000;
        const child = spawn(command, args, {
            cwd: options.cwd || PROJECT_ROOT,
            env: { ...process.env, ...options.env },
            shell: options.shell || false,
        });

        let stdout = '';
        let stderr = '';
        let timer = null;

        if (timeout > 0) {
            timer = setTimeout(() => {
                child.kill('SIGKILL');
                resolve({
                    code: -1,
                    stdout,
                    stderr: stderr + `\n[TIMEOUT] Process timed out after ${timeout}ms`,
                    timedOut: true,
                });
            }, timeout);
        }

        if (options.stdin) {
            child.stdin.write(options.stdin);
            child.stdin.end();
        }

        child.stdout?.on('data', (d) => { stdout += d.toString(); });
        child.stderr?.on('data', (d) => { stderr += d.toString(); });

        child.on('error', (err) => {
            if (timer) clearTimeout(timer);
            resolve({
                code: -1,
                stdout,
                stderr: stderr + `\n[ERROR] ${err.message}`,
                timedOut: false,
                error: err,
            });
        });

        child.on('close', (code) => {
            if (timer) clearTimeout(timer);
            resolve({
                code: code === null ? -1 : code,
                stdout,
                stderr,
                timedOut: false,
            });
        });
    });
}

/**
 * Validate a CSS file using the Python GTK3 Gtk.CssProvider wrapper
 */
export async function validateCssWithGtk3(filePath) {
    const validatorPath = path.join(PROJECT_ROOT, 'tests/helpers/css_validator.py');
    const res = await execCommand('python3', [validatorPath, filePath]);
    return {
        valid: res.code === 0,
        output: res.stdout + res.stderr,
        code: res.code,
    };
}

/**
 * Validate a raw CSS string using the Python GTK3 wrapper
 */
export async function validateCssStringWithGtk3(cssString) {
    const validatorPath = path.join(PROJECT_ROOT, 'tests/helpers/css_validator.py');
    const res = await execCommand('python3', [validatorPath, '--string', cssString]);
    return {
        valid: res.code === 0,
        output: res.stdout + res.stderr,
        code: res.code,
    };
}

/**
 * Create a unique temporary directory
 */
export function makeTempDir(prefix = 'ags_test_') {
    return fs.mkdtempSync(path.join(os.tmpdir(), prefix));
}

/**
 * Remove a temporary directory and all contents
 */
export function removeTempDir(dirPath) {
    try {
        if (fs.existsSync(dirPath)) {
            fs.rmSync(dirPath, { recursive: true, force: true });
        }
    } catch (_) {}
}

/**
 * Read and parse JSON file safely
 */
export function readJson(filePath) {
    if (!fs.existsSync(filePath)) return null;
    const content = fs.readFileSync(filePath, 'utf-8');
    return JSON.parse(content);
}

/**
 * Write formatted JSON file
 */
export function writeJson(filePath, data) {
    const dir = path.dirname(filePath);
    if (!fs.existsSync(dir)) fs.mkdirSync(dir, { recursive: true });
    fs.writeFileSync(filePath, JSON.stringify(data, null, 2), 'utf-8');
}

/**
 * Parse Hyprland layer rules from config file
 */
export function parseHyprlandLayerRules(confPath = HYPR_CONF) {
    if (!fs.existsSync(confPath)) {
        return [];
    }
    const lines = fs.readFileSync(confPath, 'utf-8').split('\n');
    const layerRules = [];

    for (const line of lines) {
        const trimmed = line.trim();
        if (trimmed.startsWith('#')) continue;
        const match = trimmed.match(/^layerrule\s*=\s*([^,]+),\s*(.+)$/);
        if (match) {
            layerRules.push({
                rule: match[1].trim(),
                target: match[2].trim(),
                raw: trimmed,
            });
        }
    }
    return layerRules;
}
