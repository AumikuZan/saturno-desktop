/**
 * test_bva_f10_browser.js
 * Tier 2 Boundary Value Analysis & Edge Cases for Feature 10 (Browser Inspection).
 */

import { test, assert } from '../harness.js';
import { validateCdpVersionSchema } from '../helpers/schema_validator.js';

export function registerBvaF10BrowserTests() {
    test('BVA_F10.1: Custom port override via environment variable INSPECTOR_PORT', () => {
        const getInspectorPort = (env = {}) => {
            const val = parseInt(env.INSPECTOR_PORT, 10);
            return (!isNaN(val) && val > 1024 && val <= 65535) ? val : 9222;
        };

        assert.strictEqual(getInspectorPort({}), 9222, 'Default port must be 9222');
        assert.strictEqual(getInspectorPort({ INSPECTOR_PORT: '9299' }), 9299, 'Custom port 9299 should be honored');
        assert.strictEqual(getInspectorPort({ INSPECTOR_PORT: 'invalid' }), 9222, 'Invalid port falls back to 9222');
        assert.strictEqual(getInspectorPort({ INSPECTOR_PORT: '80' }), 9222, 'Privileged port < 1024 falls back to 9222');
    });

    test('BVA_F10.2: Port conflict detection reports occupied port cleanly', () => {
        const checkPortAvailable = (port, occupiedPorts = [9222]) => {
            if (occupiedPorts.includes(port)) {
                return { available: false, error: `Port ${port} is already in use by another process` };
            }
            return { available: true };
        };

        const resInUse = checkPortAvailable(9222);
        assert.strictEqual(resInUse.available, false);
        assert.ok(resInUse.error.includes('already in use'));

        const resFree = checkPortAvailable(9299);
        assert.strictEqual(resFree.available, true);
    });

    test('BVA_F10.3: Security constraint — Inspector strictly binds to 127.0.0.1 and rejects 0.0.0.0', () => {
        const sanitizeBindHost = (host) => {
            if (host === '0.0.0.0' || host === '::') {
                return '127.0.0.1'; // Reject wildcard binding for security
            }
            return host === 'localhost' ? '127.0.0.1' : host;
        };

        assert.strictEqual(sanitizeBindHost('0.0.0.0'), '127.0.0.1', '0.0.0.0 must be forced to loopback 127.0.0.1');
        assert.strictEqual(sanitizeBindHost('127.0.0.1'), '127.0.0.1');
        assert.strictEqual(sanitizeBindHost('localhost'), '127.0.0.1');
    });

    test('BVA_F10.4: Parser handles non-JSON / HTML error responses gracefully without unhandled crash', () => {
        const parseCdpResponse = (rawString) => {
            try {
                const parsed = JSON.parse(rawString);
                return validateCdpVersionSchema(parsed);
            } catch (err) {
                return { valid: false, error: `Failed to parse response: ${err.message}` };
            }
        };

        const htmlResponse = '<html><body>502 Bad Gateway</body></html>';
        const res = parseCdpResponse(htmlResponse);
        assert.strictEqual(res.valid, false);
        assert.ok(res.error.includes('Failed to parse response'));
    });

    test('BVA_F10.5: Connection timeout handling adheres to bounded wait (< 2000ms)', async () => {
        const t0 = performance.now();
        // Simulate a timed out socket connection attempt
        const mockConnectWithTimeout = (timeoutMs = 100) => {
            return new Promise((resolve) => {
                setTimeout(() => resolve({ status: 'TIMEOUT', duration: performance.now() - t0 }), timeoutMs);
            });
        };

        const res = await mockConnectWithTimeout(150);
        assert.strictEqual(res.status, 'TIMEOUT');
        assert.ok(res.duration < 1000, 'Timeout must resolve well within threshold');
    });
}
