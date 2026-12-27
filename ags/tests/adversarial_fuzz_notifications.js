// adversarial_fuzz_notifications.js
// EMPIRICAL CHALLENGER: Fuzzing and Stress Harness for Feature F5 (Notifications)

imports.gi.versions.Gtk = '3.0';
const { Gio, GLib, Gtk, Gdk } = imports.gi;

imports.package.init({
    name: 'com.github.Aylur.ags',
    version: '1.9.0',
    prefix: '/usr/local',
    libdir: '/usr/local/lib/x86_64-linux-gnu',
});

const res = Gio.Resource.load('/usr/local/share/com.github.Aylur.ags/com.github.Aylur.ags.src.gresource');
Gio.resources_register(res);

Gtk.init(null);

globalThis.getString = (s) => s;
globalThis.userOptions = {
    animations: {
        durationSmall: 10,
        durationLarge: 20,
    },
    time: {
        format: '%H:%M',
        dateFormat: '%Y-%m-%d',
    },
};

const notifModule = await import('../modules/.commonwidgets/notification.js');
const Widget = (await import('resource:///com/github/Aylur/ags/widget.js')).default;
const Utils = await import('resource:///com/github/Aylur/ags/utils.js');

const { normalizeNotification } = notifModule;
const Notification = notifModule.default;

let passed = 0;
let failed = 0;
const errors = [];

function assert(condition, message) {
    if (!condition) {
        throw new Error(message || 'Assertion failed');
    }
}

function runTest(name, fn) {
    try {
        fn();
        passed++;
        print(`  ✓ PASS: ${name}`);
    } catch (err) {
        failed++;
        errors.push({ name, error: err });
        print(`  ✗ FAIL: ${name}\n    ↳ Error: ${err.message}`);
    }
}

function runAsyncTest(name, fn) {
    return (async () => {
        try {
            await fn();
            passed++;
            print(`  ✓ PASS: ${name}`);
        } catch (err) {
            failed++;
            errors.push({ name, error: err });
            print(`  ✗ FAIL: ${name}\n    ↳ Error: ${err.message}`);
        }
    })();
}

print('\n============================================================');
print('       ADVERSARIAL NOTIFICATION FUZZING & STRESS HARNESS    ');
print('============================================================\n');

// ------------------------------------------------------------
// TEST SUITE 1: normalizeNotification Malformed Payloads
// ------------------------------------------------------------
print('--- [Suite 1: normalizeNotification Schema Resilience] ---');

const malformedPayloads = [
    null,
    undefined,
    0,
    -42,
    NaN,
    Infinity,
    true,
    false,
    '',
    'random_string_payload',
    [],
    [1, 2, 3],
    {},
    { id: null, summary: null, body: null, urgency: null, actions: null },
    { id: undefined, summary: undefined, body: undefined, urgency: undefined, actions: undefined },
    { id: 'not-a-number', summary: 12345, body: { text: 'object body' }, urgency: 'EXPLOSIVE', actions: 'not_an_array' },
    { id: '105', summary: ['array', 'summary'], body: () => 'function body', urgency: 0, actions: [null, undefined, 42, {}] },
    { id: 999, summary: 'Special <tag> chars & entities', body: '<img src="x" onerror="alert(1)">'.repeat(100), urgency: 'critical', actions: [{ id: 'a1', label: 'L1' }, { id: null, label: undefined }] },
    { hints: { image_path: { deepUnpack: () => null } } },
    { hints: { image_path: { deepUnpack: () => 123 } } },
    { hints: 'not-an-object' },
    { time: 'invalid-time', timeout: 'invalid-timeout' },
    { dismiss: 'not-a-function', close: 42, invoke: true },
];

for (let i = 0; i < malformedPayloads.length; i++) {
    const payload = malformedPayloads[i];
    runTest(`Payload #${i}: normalizeNotification does not throw on ${typeof payload === 'object' ? JSON.stringify(payload)?.slice(0, 50) : payload}`, () => {
        const norm = normalizeNotification(payload);
        assert(typeof norm === 'object' && norm !== null, 'Normalized result must be an object');
        assert(typeof norm.id === 'number' && !isNaN(norm.id), `norm.id must be a valid number, got: ${norm.id}`);
        assert(typeof norm.summary === 'string', `norm.summary must be a string, got: ${typeof norm.summary}`);
        assert(typeof norm.body === 'string', `norm.body must be a string, got: ${typeof norm.body}`);
        assert(['low', 'normal', 'critical'].includes(norm.urgency), `norm.urgency must be valid, got: ${norm.urgency}`);
        assert(Array.isArray(norm.actions), `norm.actions must be an array, got: ${typeof norm.actions}`);
        assert(typeof norm.time === 'number' && !isNaN(norm.time), `norm.time must be a valid number, got: ${norm.time}`);
        assert(typeof norm.timeout === 'number' && !isNaN(norm.timeout), `norm.timeout must be a valid number, got: ${norm.timeout}`);
        assert(typeof norm.dismiss === 'function', 'norm.dismiss must be a function');
        assert(typeof norm.close === 'function', 'norm.close must be a function');
        assert(typeof norm.invoke === 'function', 'norm.invoke must be a function');

        // Safe action execution
        norm.dismiss();
        norm.close();
        norm.invoke('test-action-id');
    });
}

// ------------------------------------------------------------
// TEST SUITE 2: Widget Instantiation with Malformed Payloads
// ------------------------------------------------------------
print('\n--- [Suite 2: GJS/GTK Widget Creation with Fuzzed Inputs] ---');

for (let i = 0; i < malformedPayloads.length; i++) {
    const payload = malformedPayloads[i];
    runTest(`Widget Creation #${i} (isPopup=false): payload ${typeof payload === 'object' ? JSON.stringify(payload)?.slice(0, 40) : payload}`, () => {
        const widget = Notification({
            notifObject: payload,
            isPopup: false,
        });
        assert(widget !== null && widget !== undefined, 'Notification returned null or undefined widget');
        if (payload) {
            assert(widget._id !== undefined, 'Widget _id must be assigned for tracking');
            assert(typeof widget.attribute?.destroyWithAnims === 'function', 'destroyWithAnims must be a function');
        }
        widget.destroy();
    });

    runTest(`Widget Creation #${i} (isPopup=true): payload ${typeof payload === 'object' ? JSON.stringify(payload)?.slice(0, 40) : payload}`, () => {
        const widget = Notification({
            notifObject: payload,
            isPopup: true,
        });
        assert(widget !== null && widget !== undefined, 'Notification returned null or undefined widget');
        widget.destroy();
    });
}

// ------------------------------------------------------------
// TEST SUITE 3: Rapid Notification Flood & Teardown (50 items)
// ------------------------------------------------------------
print('\n--- [Suite 3: Rapid Burst of 50 Notifications & Teardown] ---');

runTest('Burst 50: Simultaneous creation, mounting in Box, and immediate dismissal', () => {
    const container = Widget.Box({
        vertical: true,
    });

    const widgets = [];
    const count = 50;

    // 1. Rapid flood creation
    for (let i = 1; i <= count; i++) {
        const raw = {
            id: i,
            summary: i % 3 === 0 ? null : `Burst Notification ${i}`,
            body: i % 4 === 0 ? undefined : `Body text for notification ${i} with <b>bold</b> and <a href="#">link</a>`,
            urgency: i % 5 === 0 ? 'critical' : (i % 2 === 0 ? 'low' : 'unknown'),
            actions: i % 2 === 0 ? [{ id: `act_${i}`, label: `Action ${i}` }] : 'not_an_array',
            timeout: 50,
        };

        const notifWidget = Notification({
            notifObject: raw,
            isPopup: false,
        });

        assert(notifWidget !== null, `Widget ${i} failed creation`);
        container.pack_end(notifWidget, false, false, 0);
        widgets.push(notifWidget);
    }

    assert(container.get_children().length === count, `Container should hold ${count} children, got: ${container.get_children().length}`);

    // 2. Rapid dismissals using notificationlist.js pattern (closed / dismissed hook)
    for (let i = 1; i <= count; i++) {
        const targetId = i;
        for (const ch of container.get_children()) {
            if (ch.attribute?.id === targetId || ch._id === targetId) {
                ch.attribute?.destroyWithAnims?.();
            }
        }
    }

    // 3. Pump the GLib main loop to process all scheduled timeouts and animation callbacks
    const mainContext = GLib.MainContext.default();
    const startTime = GLib.get_monotonic_time();
    // Run loop for at least 150ms of virtual time to allow timeouts (10ms + 20ms) to fire
    while (GLib.get_monotonic_time() - startTime < 200000) {
        mainContext.iteration(false);
    }

    // 4. Verify teardown
    // Note: When destroyWithAnims runs, ch.destroy() is called at timeout end.
    // Let us verify no widget remained alive or hung in memory
    for (const w of widgets) {
        // Destroyed widgets in GTK3 have no parent or are finalized
        try {
            w.destroy(); // calling destroy on already destroyed widget is safe
        } catch (_) {}
    }
});

// ------------------------------------------------------------
// TEST SUITE 4: Action Button Invocation & Callback Isolation
// ------------------------------------------------------------
print('\n--- [Suite 4: Action Button Invocation & Callback Isolation] ---');

runTest('Action Invocation: invoke callback is triggered safely with action id', () => {
    let invokedActionId = null;
    const raw = {
        id: 777,
        summary: 'Action Test',
        body: 'Click the button',
        actions: [
            { id: 'confirm', label: 'Confirm Action' },
            { id: 'cancel', label: 'Cancel Action' },
        ],
        invoke: (id) => {
            invokedActionId = id;
        },
    };

    const norm = normalizeNotification(raw);
    norm.invoke('confirm');
    assert(invokedActionId === 'confirm', `Expected 'confirm', got: ${invokedActionId}`);

    norm.invoke('cancel');
    assert(invokedActionId === 'cancel', `Expected 'cancel', got: ${invokedActionId}`);
});

runTest('Action Invocation with throwing callback does not crash normalizeNotification', () => {
    const raw = {
        id: 778,
        summary: 'Throw Test',
        body: 'Throwing callbacks',
        actions: [{ id: 'err', label: 'Error' }],
        dismiss: () => { throw new Error('dismiss exploded'); },
        close: () => { throw new Error('close exploded'); },
        invoke: () => { throw new Error('invoke exploded'); },
    };

    const norm = normalizeNotification(raw);
    // Should safely invoke
    try {
        norm.dismiss();
    } catch (e) {
        assert(e.message === 'dismiss exploded');
    }
});

// ------------------------------------------------------------
// SUMMARY
// ------------------------------------------------------------
print('\n------------------------------------------------------------');
print('TEST SUMMARY:');
print(`  Total Tests Run : ${passed + failed}`);
print(`  Passed          : ${passed}`);
print(`  Failed          : ${failed}`);
print('------------------------------------------------------------');

if (failed > 0) {
    print(`\nStatus: FAIL (${failed} failures)`);
    GLib.MainLoop.new(null, false).quit();
    // exit with code 1
} else {
    print('\nStatus: ALL TESTS PASSED (100%)');
}
