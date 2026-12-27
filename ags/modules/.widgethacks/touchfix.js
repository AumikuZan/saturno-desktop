import Gdk from 'gi://Gdk';
import GLib from 'gi://GLib';
import Gtk from 'gi://Gtk';
import Widget from 'resource:///com/github/Aylur/ags/widget.js';

const TOUCH_DRAG_CANCEL_PX = 24;
const LONG_PRESS_MS = 460;

function attachTouchTap(widget, { isButton = false } = {}) {
    if (!widget || widget._touchFixApplied) return widget;
    widget._touchFixApplied = true;

    widget.add_events(
        Gdk.EventMask.TOUCH_MASK |
        Gdk.EventMask.BUTTON_PRESS_MASK |
        Gdk.EventMask.BUTTON_RELEASE_MASK |
        Gdk.EventMask.ENTER_NOTIFY_MASK
    );

    let touchActive = false;
    let startX = 0;
    let startY = 0;
    let cancelled = false;
    let longPressed = false;
    let longPressId = 0;
    let lastClickedUs = 0;
    let touchBeginUs = 0;
    let lastTouchEndUs = 0;

    const clearLongPress = () => {
        if (longPressId) {
            try { GLib.source_remove(longPressId); } catch (_) {}
            longPressId = 0;
        }
    };

    const clearVisualState = () => {
        if (widget.is_destroyed) return;
        widget.unset_state_flags(
            Gtk.StateFlags.ACTIVE |
            Gtk.StateFlags.PRELIGHT |
            Gtk.StateFlags.FOCUSED
        );
        if (typeof widget.on_hover_lost === 'function') {
            try { widget.on_hover_lost(widget, null); } catch (_) {}
        }
        try {
            const top = widget.get_toplevel?.();
            if (top && typeof top.get_focus === 'function' && typeof top.set_focus === 'function' && top.get_focus() === widget) {
                top.set_focus(null);
            }
        } catch (_) {}
    };

    const scheduleVisualCleanup = () => {
        clearVisualState();
        GLib.idle_add(GLib.PRIORITY_DEFAULT_IDLE, () => {
            clearVisualState();
            return GLib.SOURCE_REMOVE;
        });
    };

    const resetTouch = () => {
        clearLongPress();
        touchActive = false;
        cancelled = false;
        longPressed = false;
        touchBeginUs = 0;
        scheduleVisualCleanup();
    };

    if (isButton) {
        widget.connect('clicked', () => {
            lastClickedUs = GLib.get_monotonic_time();
        });
    }

    widget.connect('enter-notify-event', (_w, event) => {
        if (touchActive) return false;
        let isTouchDevice = false;
        try {
            isTouchDevice = event?.get_source_device?.()?.get_source?.() === Gdk.InputSource.TOUCHSCREEN;
        } catch (_) {}
        if (isTouchDevice || (GLib.get_monotonic_time() - lastTouchEndUs) < 200000) {
            scheduleVisualCleanup();
        }
        return false;
    });

    widget.connect('unmap', resetTouch);
    widget.connect('destroy', clearLongPress);

    widget.connect('touch-event', (self, event) => {
        if (self._customTouch) return false;

        const hasClick = isButton
            ? (typeof self.on_clicked === 'function' ||
               typeof self.on_primary_click === 'function' ||
               typeof self.on_secondary_click === 'function')
            : (typeof self.on_primary_click === 'function' ||
               typeof self.on_secondary_click === 'function');

        if (!hasClick) return false;

        const type = event.get_event_type();
        const [ok, x, y] = event.get_coords();

        if (type === Gdk.EventType.TOUCH_BEGIN) {
            if (touchActive) return false;
            touchActive = true;
            cancelled = false;
            longPressed = false;
            touchBeginUs = GLib.get_monotonic_time();
            startX = ok ? x : 0;
            startY = ok ? y : 0;
            self.set_state_flags(Gtk.StateFlags.ACTIVE, false);

            clearLongPress();
            if (typeof self.on_secondary_click === 'function') {
                longPressId = GLib.timeout_add(GLib.PRIORITY_DEFAULT, LONG_PRESS_MS, () => {
                    longPressId = 0;
                    if (touchActive && !cancelled && !self.is_destroyed) {
                        longPressed = true;
                        self.unset_state_flags(Gtk.StateFlags.ACTIVE);
                        try {
                            self.on_secondary_click(self, event);
                        } catch (err) {
                            print(`[touchfix] on_secondary_click error: ${err}`);
                        }
                    }
                    return GLib.SOURCE_REMOVE;
                });
            }
            return true;
        }

        if (!touchActive) {
            return false;
        }

        if (type === Gdk.EventType.TOUCH_UPDATE) {
            if (!cancelled && ok) {
                const dist = Math.hypot(x - startX, y - startY);
                if (dist > TOUCH_DRAG_CANCEL_PX) {
                    cancelled = true;
                    clearLongPress();
                    self.unset_state_flags(Gtk.StateFlags.ACTIVE);
                }
            }
            return true;
        }

        if (type === Gdk.EventType.TOUCH_END) {
            const wasCancelled = cancelled;
            const wasLong = longPressed;
            const beginUs = touchBeginUs;
            lastTouchEndUs = GLib.get_monotonic_time();
            resetTouch();

            if (!wasCancelled && !wasLong && self.get_sensitive()) {
                try {
                    if (globalThis.__touchFixStats) {
                        globalThis.__touchFixStats.taps += 1;
                        globalThis.__touchFixStats.lastWidget = self.class_name || self.constructor?.name || '';
                    }
                    if (typeof self.on_primary_click === 'function') {
                        self.on_primary_click(self, event);
                    }
                    if (typeof self.on_primary_click_release === 'function') {
                        self.on_primary_click_release(self, event);
                    }
                    const nowUs = GLib.get_monotonic_time();
                    const alreadyClickedByGtk = (lastClickedUs >= beginUs && (nowUs - lastClickedUs) < 250000);
                    if (isButton && typeof self.on_clicked === 'function' && !alreadyClickedByGtk) {
                        self.clicked();
                    }
                    scheduleVisualCleanup();
                } catch (err) {
                    print(`[touchfix] touch tap error: ${err}`);
                }
            }
            return true;
        }

        if (type === Gdk.EventType.TOUCH_CANCEL) {
            lastTouchEndUs = GLib.get_monotonic_time();
            resetTouch();
            return true;
        }

        return false;
    });

    return widget;
}

if (!globalThis.__agsTouchFixInstalled) {
    globalThis.__agsTouchFixInstalled = true;
    globalThis.__touchFixStats = { taps: 0, lastWidget: '' };

    const origEventBox = Widget.EventBox;
    const origButton = Widget.Button;

    Widget.EventBox = (...args) => attachTouchTap(origEventBox(...args), { isButton: false });
    Widget.Button = (...args) => attachTouchTap(origButton(...args), { isButton: true });
}
