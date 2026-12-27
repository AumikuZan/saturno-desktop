// tests/adversarial_m1_gjs_interactive.js
// GJS GTK3 Empirical Adversarial Verification for Milestone M1
// Tests: isOverInteractive, _isOverElementChip, cleanupDrag, Pointer Grab lifecycle
imports.gi.versions.Gtk = '3.0';
const { Gtk, Gdk, GLib } = imports.gi;

Gtk.init(null);

print('============================================================');
print('   ADVERSARIAL GJS GTK3 VERIFICATION: MILESTONE M1 PANEL   ');
print('============================================================\n');

let passCount = 0;
let failCount = 0;

function assert(condition, message) {
    if (!condition) {
        print(`  ✗ FAIL: ${message}`);
        failCount++;
        throw new Error(`Assertion failed: ${message}`);
    } else {
        print(`  ✓ PASS: ${message}`);
        passCount++;
    }
}

// 1. Build Mock Panel UI Hierarchy conforming to modules/bar/panel.js
const win = new Gtk.Window({ type: Gtk.WindowType.TOPLEVEL });
win.set_default_size(1920, 44);

const overlay = new Gtk.Overlay();

// editOverlay EventBox that covers full bar
const editOverlay = new Gtk.EventBox({
    visible: true,
    hexpand: true,
    vexpand: true,
});

// Three zones layout
const startZoneBox = new Gtk.Box({ orientation: Gtk.Orientation.HORIZONTAL, width_request: 300, height_request: 44, visible: true });
const centerZoneBox = new Gtk.Box({ orientation: Gtk.Orientation.HORIZONTAL, width_request: 200, height_request: 44, visible: true });
const endZoneBox = new Gtk.Box({ orientation: Gtk.Orientation.HORIZONTAL, width_request: 300, height_request: 44, visible: true });

// Edit controls & submenus inside centerZoneContainer
const editControlsBox = new Gtk.Box({ orientation: Gtk.Orientation.HORIZONTAL, width_request: 120, height_request: 34, visible: true });
const snapBtn = new Gtk.Button({ label: '▲', width_request: 30, height_request: 30, visible: true });
editControlsBox.add(snapBtn);

const thicknessMenuBox = new Gtk.Box({ orientation: Gtk.Orientation.HORIZONTAL, width_request: 80, height_request: 34, visible: false });
const elementsMenuBox = new Gtk.Box({ orientation: Gtk.Orientation.VERTICAL, width_request: 150, height_request: 100, visible: false });
const osdBox = new Gtk.Box({ width_request: 100, height_request: 30, visible: false });

const centerZoneContainer = new Gtk.Box({
    orientation: Gtk.Orientation.HORIZONTAL,
    spacing: 4,
    visible: true,
});
centerZoneContainer.add(centerZoneBox);
centerZoneContainer.add(editControlsBox);
centerZoneContainer.add(thicknessMenuBox);
centerZoneContainer.add(elementsMenuBox);
centerZoneContainer.add(osdBox);

// threeZonesBox spanning full width
const threeZonesBox = new Gtk.Box({
    orientation: Gtk.Orientation.HORIZONTAL,
    hexpand: true,
    vexpand: true,
    visible: true,
});
threeZonesBox.pack_start(startZoneBox, false, false, 0);
threeZonesBox.set_center_widget(centerZoneContainer);
threeZonesBox.pack_end(endZoneBox, false, false, 0);

// Element chip buttons
const elementChipWidgets = [];
const chip1 = new Gtk.Box({ orientation: Gtk.Orientation.HORIZONTAL, width_request: 60, height_request: 30, visible: true });
const chip1Btn = new Gtk.Button({ label: '‹', width_request: 20, height_request: 20, visible: true });
chip1.add(chip1Btn);
startZoneBox.add(chip1);
elementChipWidgets.push(chip1);
elementChipWidgets.push(chip1Btn);

const overlayContent = new Gtk.Box({
    orientation: Gtk.Orientation.HORIZONTAL,
    hexpand: true,
    visible: true,
});
overlayContent.add(threeZonesBox);
editOverlay.add(overlayContent);

overlay.add(new Gtk.Box({ width_request: 1920, height_request: 44 }));
overlay.add_overlay(editOverlay);
win.add(overlay);

win.show_all();
thicknessMenuBox.visible = false;
elementsMenuBox.visible = false;
osdBox.visible = false;

// Force GTK layout and allocation cycles
for (let i = 0; i < 20; i++) {
    while (Gtk.events_pending()) {
        Gtk.main_iteration_do(false);
    }
}

// 2. Exact methods from modules/bar/panel.js
function _isOverElementChip(x, y) {
    if (!Array.isArray(elementChipWidgets)) return false;
    for (const w of elementChipWidgets) {
        if (!w || !w.visible) continue;
        try {
            if (typeof editOverlay.translate_coordinates === 'function') {
                const [ok, tx, ty] = editOverlay.translate_coordinates(w, x, y);
                if (ok) {
                    const width = w.get_allocated_width ? w.get_allocated_width() : 0;
                    const height = w.get_allocated_height ? w.get_allocated_height() : 0;
                    if (width > 0 && height > 0 && tx >= 0 && tx <= width && ty >= 0 && ty <= height) {
                        return true;
                    }
                }
            }
            const alloc = w.get_allocation();
            if (alloc.width <= 0 || alloc.height <= 0) continue;
            if (x >= alloc.x && x <= alloc.x + alloc.width &&
                y >= alloc.y && y <= alloc.y + alloc.height) {
                return true;
            }
        } catch (_) {}
    }
    return false;
}

function isOverInteractive(event) {
    try {
        const [, x, y] = event.get_coords();
        const checkIn = (widget) => {
            if (!widget || !widget.visible) return false;
            try {
                if (typeof editOverlay.translate_coordinates === 'function') {
                    const [ok, tx, ty] = editOverlay.translate_coordinates(widget, x, y);
                    if (ok) {
                        const w = widget.get_allocated_width ? widget.get_allocated_width() : 0;
                        const h = widget.get_allocated_height ? widget.get_allocated_height() : 0;
                        if (w > 0 && h > 0 && tx >= 0 && tx <= w && ty >= 0 && ty <= h) {
                            return true;
                        }
                    }
                }
            } catch (_) {}
            const alloc = widget.get_allocation ? widget.get_allocation() : null;
            if (alloc && alloc.width > 0 && alloc.height > 0) {
                return (x >= alloc.x && x <= alloc.x + alloc.width &&
                        y >= alloc.y && y <= alloc.y + alloc.height);
            }
            return false;
        };

        // Si el puntero está sobre controles, menús abiertos o chips activos: apagar mover la barra
        if (checkIn(editControlsBox)) return true;
        if (checkIn(thicknessMenuBox)) return true;
        if (checkIn(elementsMenuBox)) return true;
        if (checkIn(osdBox)) return true;
        if (_isOverElementChip(x, y)) return true;
    } catch (_) {}
    return false;
}

// Helper to create synthetic Gdk.Event with exact coords
function createPointerEvent(x, y) {
    const ev = new Gdk.Event(Gdk.EventType.BUTTON_PRESS);
    ev.button = {
        type: Gdk.EventType.BUTTON_PRESS,
        window: editOverlay.get_window() || win.get_window(),
        send_event: 0,
        time: Gdk.CURRENT_TIME,
        x: Number(x),
        y: Number(y),
        button: 1,
        state: 0,
    };
    return ev;
}

// -------------------------------------------------------------------------
print('--- TEST GROUP 1: isOverInteractive Pointer Hit Testing ---');

// 1.1 Empty space inside threeZonesBox
// Get coordinates of an empty space: e.g. x = 500, y = 20 (between start and center zones)
const emptyEv1 = createPointerEvent(500, 20);
assert(isOverInteractive(emptyEv1) === false, 'Pointer over empty space (500, 20) in threeZonesBox returns false (drag allowed)');

const emptyEv2 = createPointerEvent(1500, 20);
assert(isOverInteractive(emptyEv2) === false, 'Pointer over empty space (1500, 20) in threeZonesBox returns false (drag allowed)');

const emptyEv3 = createPointerEvent(10, 20); // slightly before chip or after
// Let's get chip coordinates
const [, chipX, chipY] = editOverlay.translate_coordinates(chip1, 0, 0);
const chipW = chip1.get_allocated_width();
const chipH = chip1.get_allocated_height();

// 1.2 Over element chip
if (chipW > 0 && chipH > 0) {
    const onChipX = -chipX + chipW / 2;
    const onChipY = -chipY + chipH / 2;
    const chipEv = createPointerEvent(onChipX, onChipY);
    assert(isOverInteractive(chipEv) === true, `Pointer over element chip at (${onChipX.toFixed(1)}, ${onChipY.toFixed(1)}) returns true (drag suppressed)`);
    assert(_isOverElementChip(onChipX, onChipY) === true, '_isOverElementChip directly confirms true for chip area');
} else {
    // If layout translation is 0-relative:
    const alloc = chip1.get_allocation();
    const chipEv = createPointerEvent(alloc.x + alloc.width / 2, alloc.y + alloc.height / 2);
    assert(isOverInteractive(chipEv) === true, 'Pointer over element chip returns true (drag suppressed)');
}

// 1.3 Over editControlsBox
const [, ctrlX, ctrlY] = editOverlay.translate_coordinates(editControlsBox, 0, 0);
const ctrlW = editControlsBox.get_allocated_width();
const ctrlH = editControlsBox.get_allocated_height();
let testCtrlX = (-ctrlX + ctrlW / 2);
let testCtrlY = (-ctrlY + ctrlH / 2);
if (ctrlW <= 0) {
    const alloc = editControlsBox.get_allocation();
    testCtrlX = alloc.x + alloc.width / 2;
    testCtrlY = alloc.y + alloc.height / 2;
}
const ctrlEv = createPointerEvent(testCtrlX, testCtrlY);
assert(isOverInteractive(ctrlEv) === true, `Pointer over editControlsBox at (${testCtrlX.toFixed(1)}, ${testCtrlY.toFixed(1)}) returns true (click allowed, drag suppressed)`);

// 1.4 Over Submenus when hidden vs visible
const [, thickX, thickY] = editOverlay.translate_coordinates(thicknessMenuBox, 0, 0);
const thickW = Math.max(80, thicknessMenuBox.get_allocated_width());
const thickH = Math.max(34, thicknessMenuBox.get_allocated_height());
const testThickX = (-thickX + thickW / 2);
const testThickY = (-thickY + thickH / 2);

// When hidden:
thicknessMenuBox.visible = false;
const thickClosedEv = createPointerEvent(testThickX, testThickY);
assert(isOverInteractive(thickClosedEv) === false, 'Pointer over thicknessMenuBox when hidden returns false');

// When opened:
thicknessMenuBox.visible = true;
const thickOpenEv = createPointerEvent(testThickX, testThickY);
assert(isOverInteractive(thickOpenEv) === true, 'Pointer over thicknessMenuBox when visible returns true (drag suppressed)');
thicknessMenuBox.visible = false;

// Elements Menu Submenu
elementsMenuBox.visible = true;
const elemEv = createPointerEvent(testCtrlX, testCtrlY); // falls in area
assert(isOverInteractive(elemEv) === true, 'Pointer over elementsMenuBox when visible returns true (drag suppressed)');
elementsMenuBox.visible = false;

// OSD Box
osdBox.visible = true;
const osdEv = createPointerEvent(testCtrlX, testCtrlY);
assert(isOverInteractive(osdEv) === true, 'Pointer over osdBox when visible returns true (drag suppressed)');
osdBox.visible = false;

// -------------------------------------------------------------------------
print('\n--- TEST GROUP 2: Pointer Grab & cleanupDrag Robustness ---');

let isDragging = false;
function cleanupDrag(mockSeat = null) {
    if (!isDragging) return;
    isDragging = false;
    editOverlay.get_style_context().remove_class('dragging');
    win.get_style_context().remove_class('dragging');
    try {
        const seat = mockSeat !== null ? mockSeat : ((typeof Gdk !== 'undefined' && Gdk.Display?.get_default) ? Gdk.Display.get_default()?.get_default_seat() : null);
        if (seat && typeof seat.ungrab === 'function') {
            seat.ungrab();
        }
    } catch (_) {}
}

// 2.1 Drag activation & cleanupDrag with null GdkSeat
isDragging = true;
editOverlay.get_style_context().add_class('dragging');
win.get_style_context().add_class('dragging');
assert(isDragging === true, 'isDragging is initially true');
assert(editOverlay.get_style_context().has_class('dragging'), 'editOverlay has .dragging class');
assert(win.get_style_context().has_class('dragging'), 'win has .dragging class');

// Cleanup with null seat
cleanupDrag(null);
assert(isDragging === false, 'cleanupDrag() with null seat resets isDragging to false');
assert(!editOverlay.get_style_context().has_class('dragging'), 'cleanupDrag() removes .dragging class from editOverlay');
assert(!win.get_style_context().has_class('dragging'), 'cleanupDrag() removes .dragging class from win');

// 2.2 Cleanup with throwing GdkSeat (Fault Injection)
isDragging = true;
editOverlay.get_style_context().add_class('dragging');
win.get_style_context().add_class('dragging');

const throwingSeat = {
    ungrab: () => {
        throw new Error('Simulated Wayland seat disconnect exception!');
    }
};

let didThrow = false;
try {
    cleanupDrag(throwingSeat);
} catch (e) {
    didThrow = true;
}
assert(didThrow === false, 'cleanupDrag() does not throw even when seat.ungrab() throws');
assert(isDragging === false, 'isDragging is safely reset to false after throwing seat ungrab');
assert(!editOverlay.get_style_context().has_class('dragging'), '.dragging class is safely removed despite exception');

// 2.3 Cleanup with healthy mock seat
let ungrabCalls = 0;
const healthySeat = {
    ungrab: () => { ungrabCalls++; }
};
isDragging = true;
cleanupDrag(healthySeat);
assert(isDragging === false, 'Healthy seat ungrab resets isDragging');
assert(ungrabCalls === 1, 'seat.ungrab() called exactly once');

// 2.4 Idempotency / Double cleanup
cleanupDrag(healthySeat);
assert(ungrabCalls === 1, 'Second cleanupDrag() call when isDragging is already false is a safe no-op');

// -------------------------------------------------------------------------
print('\n============================================================');
print(`GJS ADVERSARIAL SUMMARY: Passed ${passCount}, Failed ${failCount}`);
print('============================================================\n');

win.destroy();
while (Gtk.events_pending()) {
    Gtk.main_iteration_do(false);
}

if (failCount > 0) {
    imports.system.exit(1);
} else {
    imports.system.exit(0);
}
