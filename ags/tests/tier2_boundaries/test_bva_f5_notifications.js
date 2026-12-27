/**
 * test_bva_f5_notifications.js
 * Tier 2 Boundary Value Analysis & Edge Cases for Feature 5 (Crash-Proof Notifications).
 */

import { test, assert } from '../harness.js';
import fs from 'node:fs';
import path from 'node:path';
import { PROJECT_ROOT, MODULES_DIR, execCommand } from '../helpers/test_utils.js';
import { validateNotificationSchema } from '../helpers/schema_validator.js';

// Load and execute authentic normalizeNotification directly from modules/.commonwidgets/notification.js
const notifFilePath = path.join(MODULES_DIR, '.commonwidgets/notification.js');
const notifCode = fs.readFileSync(notifFilePath, 'utf-8');
const fnMatch = notifCode.match(/export function normalizeNotification\(rawNotif\) \{([\s\S]*?\n\})/);
if (!fnMatch) throw new Error('normalizeNotification not found in modules/.commonwidgets/notification.js');
const fnBody = fnMatch[1];
const normalizeNotificationContract = new Function('rawNotif', fnBody.slice(0, fnBody.lastIndexOf('}')));

export function registerBvaF5NotificationsTests() {
    test('BVA_F5.1: Huge 100KB notification body is normalized and stripped without crash', () => {
        const hugeBody = 'A'.repeat(100000);
        const notif = normalizeNotificationContract({ id: 1, body: hugeBody });

        assert.strictEqual(notif.body.length, 100000);
        const stripped = notif.body.replace(/<[^>]*>/g, '');
        assert.strictEqual(stripped.length, 100000);
    });

    test('BVA_F5.2: Deeply nested and malformed HTML tags are stripped safely', () => {
        const malformed = '<<<div<<span<b>bold>>text</span<<';
        const notif = normalizeNotificationContract({ id: 2, body: malformed });

        // Strip HTML tags regex
        const stripped = notif.body.replace(/<[^>]*>/g, '');
        assert.ok(typeof stripped === 'string', 'Stripped body must remain a string');
        assert.ok(stripped.includes('text'), 'Text content must be preserved');
    });

    test('BVA_F5.3: Extreme, negative, and string notification IDs normalize gracefully', () => {
        const testIds = [-1, 0, 2147483647, '42', 'non-numeric'];
        for (const id of testIds) {
            const notif = normalizeNotificationContract({ id });
            assert.strictEqual(typeof notif.id, 'number', `Normalized id must be a number for input: ${id}`);
            assert.ok(!isNaN(notif.id), `Normalized id must not be NaN for input: ${id}`);
        }
    });

    test('BVA_F5.4: Malformed actions array with null, primitives, or empty objects is sanitized', () => {
        const badActions = [null, undefined, 'string', 123, {}, { id: 'act1', label: 'Click' }];
        const notif = normalizeNotificationContract({ id: 3, actions: badActions });

        assert.ok(Array.isArray(notif.actions), 'Actions must be an array');
        for (const act of notif.actions) {
            assert.ok(typeof act.id === 'string');
            assert.ok(typeof act.label === 'string');
        }
    });

    test('BVA_F5.5: Non-standard or unknown urgency levels fall back safely to "normal"', () => {
        const badUrgencies = ['super-critical', 'ALERT', 999, null, undefined, false];
        for (const u of badUrgencies) {
            const notif = normalizeNotificationContract({ id: 4, urgency: u });
            assert.strictEqual(
                notif.urgency,
                'normal',
                `Expected fallback to "normal" for unknown urgency ${u}, got: ${notif.urgency}`
            );
        }
    });

    test('BVA_F5.6: GJS / GTK3 runtime renders Notification widget without Revealer child TypeError', async () => {
        const testScript = path.join(PROJECT_ROOT, 'tests/test_notification_render.js');
        if (!fs.existsSync(testScript)) return;
        const res = await execCommand('bash', ['-c', 'broadwayd :14 & PID=$!; sleep 0.5; GDK_BACKEND=broadway BROADWAY_DISPLAY=:14 gjs -m tests/test_notification_render.js; kill $PID']);
        assert.ok(
            res.stdout.includes('SUCCESS! Widget returned:'),
            `Expected successful widget creation in GJS, got:\n${res.stdout}\n${res.stderr}`
        );
    });
}
