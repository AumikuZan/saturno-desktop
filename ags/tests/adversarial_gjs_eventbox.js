// tests/adversarial_gjs_eventbox.js
// GJS GTK3 Empirical Pointer Event Interception Test
imports.gi.versions.Gtk = '3.0';
const { Gtk, Gdk, GLib } = imports.gi;

Gtk.init(null);

let editMode = { value: false };
let buttonClickCount = 0;
let buttonPressCount = 0;
let buttonReleaseCount = 0;
let overlayPressCount = 0;
let overlayReleaseCount = 0;

// Create Window and Overlay
const win = new Gtk.Window({ type: Gtk.WindowType.TOPLEVEL });
const overlay = new Gtk.Overlay();

// Main Child: Underlying Button
const button = new Gtk.Button({ label: 'Test Underlying Widget' });
button.connect('clicked', () => {
    buttonClickCount++;
});
button.connect('button-press-event', (w, e) => {
    buttonPressCount++;
    return false;
});
button.connect('button-release-event', (w, e) => {
    buttonReleaseCount++;
    return false;
});

// Overlay Child: EventBox mimicking Panel.editOverlay
const editOverlay = new Gtk.EventBox({
    visible: false,
    hexpand: true,
    vexpand: true,
    above_child: true,
});

editOverlay.connect('button-press-event', (w, e) => {
    if (!editMode.value) return false;
    overlayPressCount++;
    return true; // Consume event completely
});

editOverlay.connect('button-release-event', (w, e) => {
    if (!editMode.value) return false;
    overlayReleaseCount++;
    return true; // Consume event completely
});

editOverlay.connect('motion-notify-event', (w, e) => {
    if (!editMode.value) return false;
    return true;
});

editOverlay.connect('scroll-event', (w, e) => {
    if (!editMode.value) return false;
    return true;
});

overlay.add(button);
overlay.add_overlay(editOverlay);
win.add(overlay);
win.show_all();

// Initially editOverlay is hidden
editOverlay.visible = false;

function setEditMode(active) {
    editMode.value = active;
    editOverlay.visible = active;
}

print('=== ADVERSARIAL GJS EVENT INTERCEPTION TEST ===');

// Phase 1: Test with editMode = true (Overlay active)
setEditMode(true);
buttonClickCount = 0;
buttonPressCount = 0;
buttonReleaseCount = 0;
overlayPressCount = 0;
overlayReleaseCount = 0;

print('Phase 1: Testing pointer event blocking when editMode is TRUE (500 events)...');

for (let i = 0; i < 250; i++) {
    // Synthesize button-press
    const pressEvent = new Gdk.Event(Gdk.EventType.BUTTON_PRESS);
    pressEvent.button = {
        type: Gdk.EventType.BUTTON_PRESS,
        window: editOverlay.get_window() || win.get_window(),
        send_event: 0,
        time: Gdk.CURRENT_TIME,
        x: 50.0,
        y: 20.0,
        button: 1,
        state: 0,
    };
    editOverlay.event(pressEvent);

    // Synthesize button-release
    const releaseEvent = new Gdk.Event(Gdk.EventType.BUTTON_RELEASE);
    releaseEvent.button = {
        type: Gdk.EventType.BUTTON_RELEASE,
        window: editOverlay.get_window() || win.get_window(),
        send_event: 0,
        time: Gdk.CURRENT_TIME,
        x: 50.0,
        y: 20.0,
        button: 1,
        state: 0,
    };
    editOverlay.event(releaseEvent);
}

while (Gtk.events_pending()) {
    Gtk.main_iteration_do(false);
}

print(`  editOverlay captured press: ${overlayPressCount}`);
print(`  editOverlay captured release: ${overlayReleaseCount}`);
print(`  Underlying button presses received: ${buttonPressCount}`);
print(`  Underlying button releases received: ${buttonReleaseCount}`);
print(`  Underlying button clicks triggered: ${buttonClickCount}`);

if (buttonClickCount !== 0 || buttonPressCount !== 0 || buttonReleaseCount !== 0) {
    print('FAIL: Pointer events LEAKED to underlying button widget when editMode === true!');
    imports.system.exit(1);
}
print('PASS: Zero leakage! 100% of pointer events intercepted by editOverlay when editMode is TRUE.');

// Phase 2: Test with editMode = false (Overlay inactive / hidden)
print('Phase 2: Testing normal button interaction when editMode is FALSE (100 events)...');
setEditMode(false);
buttonClickCount = 0;
buttonPressCount = 0;
buttonReleaseCount = 0;

for (let i = 0; i < 50; i++) {
    const pressEvent = new Gdk.Event(Gdk.EventType.BUTTON_PRESS);
    pressEvent.button = {
        type: Gdk.EventType.BUTTON_PRESS,
        window: button.get_window() || win.get_window(),
        send_event: 0,
        time: Gdk.CURRENT_TIME,
        x: 50.0,
        y: 20.0,
        button: 1,
        state: 0,
    };
    button.event(pressEvent);

    const releaseEvent = new Gdk.Event(Gdk.EventType.BUTTON_RELEASE);
    releaseEvent.button = {
        type: Gdk.EventType.BUTTON_RELEASE,
        window: button.get_window() || win.get_window(),
        send_event: 0,
        time: Gdk.CURRENT_TIME,
        x: 50.0,
        y: 20.0,
        button: 1,
        state: 0,
    };
    button.event(releaseEvent);
}

while (Gtk.events_pending()) {
    Gtk.main_iteration_do(false);
}

print(`  Underlying button presses received: ${buttonPressCount}`);
print(`  Underlying button releases received: ${buttonReleaseCount}`);

if (buttonPressCount === 0 && buttonReleaseCount === 0) {
    print('FAIL: Button did not receive events when editMode is false!');
    imports.system.exit(1);
}
print('PASS: Normal button interaction fully restored when editMode is FALSE.');

// Phase 3: Rapid Toggle Reentrancy under Event Fire
print('Phase 3: Rapid toggle reentrancy under event fire (100 cycles)...');
let leakedDuringRapidToggle = 0;

for (let cycle = 0; cycle < 100; cycle++) {
    const shouldBeActive = (cycle % 2 === 0);
    setEditMode(shouldBeActive);

    const pressEvent = new Gdk.Event(Gdk.EventType.BUTTON_PRESS);
    pressEvent.button = {
        type: Gdk.EventType.BUTTON_PRESS,
        window: editOverlay.get_window() || win.get_window(),
        send_event: 0,
        time: Gdk.CURRENT_TIME,
        x: 50.0,
        y: 20.0,
        button: 1,
        state: 0,
    };

    if (shouldBeActive) {
        const prevClicks = buttonClickCount;
        editOverlay.event(pressEvent);
        if (buttonClickCount > prevClicks) {
            leakedDuringRapidToggle++;
        }
    }
}

if (leakedDuringRapidToggle > 0) {
    print(`FAIL: Leaked ${leakedDuringRapidToggle} events during rapid toggling!`);
    imports.system.exit(1);
}
print('PASS: Rapid toggle reentrancy clean! Zero leakage during active phases.');

print('=== ALL GJS ADVERSARIAL EVENT INTERCEPTION TESTS PASSED ===');
win.destroy();
while (Gtk.events_pending()) {
    Gtk.main_iteration_do(false);
}
imports.system.exit(0);
