/**
 * test_f5_notifications.js
 * Tier 1 Tests for Feature 5: Crash-Proof Notifications & Defensive Schema Normalization.
 * Requirement: ORIGINAL_REQUEST.md R1, PROJECT.md F5.
 */

import { test, assert } from '../harness.js';
import fs from 'node:fs';
import path from 'node:path';
import { MODULES_DIR } from '../helpers/test_utils.js';
import { validateNotificationSchema } from '../helpers/schema_validator.js';

// Load and execute authentic normalizeNotification directly from modules/.commonwidgets/notification.js
const notifFilePath = path.join(MODULES_DIR, '.commonwidgets/notification.js');
const notifCode = fs.readFileSync(notifFilePath, 'utf-8');
const fnMatch = notifCode.match(/export function normalizeNotification\(rawNotif\) \{([\s\S]*?\n\})/);
if (!fnMatch) throw new Error('normalizeNotification not found in modules/.commonwidgets/notification.js');
const fnBody = fnMatch[1];
const normalizeNotificationContract = new Function('rawNotif', fnBody.slice(0, fnBody.lastIndexOf('}')));

export function registerF5NotificationsTests() {
    test('F5.1: normalizeNotification returns fully validated object conforming to contract schema', () => {
        const raw = {
            id: 42,
            summary: 'Meeting in 5 minutes',
            body: 'Join Zoom link: https://zoom.us/j/12345',
            urgency: 'critical',
            actions: [{ id: 'join', label: 'Join' }],
            time: 1729921234,
            timeout: 8000,
            dismiss: () => {},
            close: () => {},
            invoke: () => {},
        };

        const normalized = normalizeNotificationContract(raw);
        const val = validateNotificationSchema(normalized);
        assert.ok(val.valid, `Schema validation failed: ${val.error}`);
        assert.strictEqual(normalized.id, 42);
        assert.strictEqual(normalized.summary, 'Meeting in 5 minutes');
        assert.strictEqual(normalized.urgency, 'critical');
    });

    test('F5.2: normalizeNotification gracefully handles null and undefined without throwing', () => {
        const cases = [null, undefined, 0, false, ''];
        for (const input of cases) {
            let res;
            assert.doesNotThrow(() => {
                res = normalizeNotificationContract(input);
            }, `normalizeNotification threw on input: ${input}`);

            const val = validateNotificationSchema(res);
            assert.ok(val.valid, `Schema validation failed for input ${input}: ${val.error}`);
            assert.strictEqual(res.summary, '');
            assert.strictEqual(res.body, '');
            assert.strictEqual(res.urgency, 'normal');
        }
    });

    test('F5.3: Raw notifications with missing summary or body do not trigger string method exceptions', () => {
        const incomplete = {
            id: 99,
            // summary and body undefined
        };
        const safe = normalizeNotificationContract(incomplete);

        // Exercise the operations that originally caused crashes
        assert.doesNotThrow(() => {
            safe.summary.toLowerCase();
            safe.summary.startsWith('<');
            safe.body.replace(/<[^>]*>/g, '').split('\n');
        }, 'String methods on normalized missing summary/body must never throw');
    });

    test('F5.4: notificationlist.js guards Notifications.getNotification(id) with a null check', () => {
        const notifListPath = path.join(MODULES_DIR, 'sideright/centermodules/notificationlist.js');
        assert.ok(fs.existsSync(notifListPath), 'notificationlist.js must exist');
        const content = fs.readFileSync(notifListPath, 'utf-8');

        // Look for null guard on getNotification(id)
        // e.g., if (!notif) return; or if (!Notifications.getNotification(id)) return;
        const hasNullGuard =
            content.includes('if (!notif) return') ||
            content.includes('if (!notif)') ||
            content.includes('if (notif)');
        assert.ok(
            hasNullGuard,
            'notificationlist.js must guard against undefined notification from getNotification(id)'
        );
    });

    test('F5.5: notificationlist.js closed hook properly matches child widget id for dismissal', () => {
        const notifListPath = path.join(MODULES_DIR, 'sideright/centermodules/notificationlist.js');
        const content = fs.readFileSync(notifListPath, 'utf-8');

        // Look for attribute.id matching or _id matching in closed hook
        const matchesAttributeId =
            content.includes('ch.attribute?.id === id') ||
            content.includes('ch.attribute.id === id') ||
            content.includes('ch._id === id');
        assert.ok(
            matchesAttributeId,
            'notificationlist.js closed hook must match child id (ch.attribute?.id === id or ch._id === id)'
        );
    });
}
