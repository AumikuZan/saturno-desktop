import Gdk from 'gi://Gdk';
import GLib from 'gi://GLib';
import App from 'resource:///com/github/Aylur/ags/app.js';
import Widget from 'resource:///com/github/Aylur/ags/widget.js';
import Brightness from '../../../services/brightness.js';
import Indicator from '../../../services/indicator.js';
import { MaterialIcon } from '../../.commonwidgets/materialicon.js';
import { setupCursorHover } from '../../.widgetutils/cursorhover.js';
import { clamp } from '../../.miscutils/mathfuncs.js';
import { barState } from '../../../variables.js';
import { BarOrientation } from '../orientation.js';
import { OrientationSwitcher } from '../orientation_switcher.js';
import { createAnimatedBarVector, drawBrightnessVector } from '../bar_animations.js';

const BRIGHTNESS_STEP = 0.05;
const EDGE_PAD_PX = 10;
const AUTO_CLOSE_MS = 3500;

export const BarBrightness = (monitor = 0, orientation = null) => {
    const orient = orientation instanceof BarOrientation ? orientation : new BarOrientation(barState);
    const service = Brightness[monitor] || Brightness[0];
    if (!service) return Widget.Box({});

    const monitorLabel = service.monitorName || `Monitor ${monitor + 1}`;

    const syncOtherMonitors = () => {
        const target = service.screen_value;
        Brightness.forEach((svc) => {
            if (svc && svc !== service) {
                svc.screen_value = target;
            }
        });
        Indicator.popup(1);
    };

    const buildView = (vertical) => {
        let isDragging = false;
        let pointerDown = false;
        let touchActive = false;
        let lastTouchUs = 0;
        let lastToggleUs = 0;
        let dragCooldownUntilUs = 0;
        let autoCloseTimerId = 0;

        const isRecentTouch = () => touchActive || (GLib.get_monotonic_time() - lastTouchUs) < 120000;

        const isInBounds = (self, x, y, pad = 12) => {
            if (!Number.isFinite(x) || !Number.isFinite(y)) return false;
            const w = self.get_allocated_width();
            const h = self.get_allocated_height();
            return x >= -pad && x <= w + pad && y >= -pad && y <= h + pad;
        };

        const clearAutoClose = () => {
            if (autoCloseTimerId) {
                try { GLib.source_remove(autoCloseTimerId); } catch (_) {}
                autoCloseTimerId = 0;
            }
        };

        const armAutoClose = () => {
            clearAutoClose();
            if (!sliderRevealer?.revealChild || isDragging || pointerDown || touchActive) return;
            autoCloseTimerId = GLib.timeout_add(GLib.PRIORITY_DEFAULT, AUTO_CLOSE_MS, () => {
                autoCloseTimerId = 0;
                if (!isDragging && !pointerDown && !touchActive && !sliderRevealer.is_destroyed) {
                    sliderRevealer.revealChild = false;
                }
                return GLib.SOURCE_REMOVE;
            });
        };

        const brightCtrl = createAnimatedBarVector({
            size: 18,
            className: 'icon-material txt-norm bar-brightness-icon',
            drawFn: drawBrightnessVector,
            durationMs: 420,
            initialState: { level: service.screen_value ?? 0.65, angleOffset: 0.0 },
        });
        const iconWidget = brightCtrl.widget;
        let lastBrightLevel = service.screen_value ?? 0.65;

        const slider = Widget.Slider({
            className: vertical ? 'bar-brightness-slider-vert' : 'bar-brightness-slider',
            vertical,
            inverted: vertical,
            drawValue: false,
            canFocus: false,
            min: 0.01,
            max: 1,
            step: 0.0025,
            value: service.screen_value,
        });

        const applyCoord = (self, x, y, { requireInBounds = false } = {}) => {
            if (!sliderRevealer?.revealChild || !self.get_mapped()) return;
            if (!Number.isFinite(x) || !Number.isFinite(y)) return;
            const w = self.get_allocated_width();
            const h = self.get_allocated_height();
            if ((vertical ? h : w) <= EDGE_PAD_PX * 2 + 10) return;
            if (requireInBounds && !isInBounds(self, x, y, 12)) return;

            let ratio;
            if (vertical) {
                const usable = Math.max(1, h - EDGE_PAD_PX * 2);
                ratio = 1 - ((y - EDGE_PAD_PX) / usable);
            } else {
                const usable = Math.max(1, w - EDGE_PAD_PX * 2);
                ratio = (x - EDGE_PAD_PX) / usable;
            }
            const nextVal = clamp(ratio, 0.01, 1);
            slider.value = nextVal;
            if (typeof service.setInteractive === 'function') {
                service.setInteractive(nextVal);
            } else {
                service.screen_value = nextVal;
            }
            toggleButton.tooltipText = `Brillo (${monitorLabel}): ${Math.round(nextVal * 100)}%\nClick: mostrar slider · Scroll: ±5% · Click der.: sincronizar pantallas`;
        };

        const resetDrag = ({ commit = false, rearm = false } = {}) => {
            const wasActive = isDragging || pointerDown || touchActive;
            isDragging = false;
            pointerDown = false;
            touchActive = false;
            if (commit && wasActive) {
                dragCooldownUntilUs = GLib.get_monotonic_time() + 250000;
                if (typeof service.commitInteractive === 'function') {
                    service.commitInteractive();
                }
            }
            if (rearm) {
                armAutoClose();
            }
        };

        const finishDrag = () => resetDrag({ commit: true, rearm: true });

        // Dedicated above-child touch & pointer surface: 1:1 continuous tracking, zero GTK step-jumps
        const sliderTouchSurface = Widget.EventBox({
            aboveChild: true,
            visibleWindow: true,
            className: vertical ? 'bar-brightness-slider-box-vert' : 'bar-brightness-slider-box',
            vpack: 'center',
            hpack: 'center',
            child: slider,
            setup: (self) => {
                self._customTouch = true;
                self.add_events(
                    Gdk.EventMask.BUTTON_PRESS_MASK |
                    Gdk.EventMask.BUTTON_RELEASE_MASK |
                    Gdk.EventMask.BUTTON1_MOTION_MASK |
                    Gdk.EventMask.POINTER_MOTION_MASK |
                    Gdk.EventMask.LEAVE_NOTIFY_MASK |
                    Gdk.EventMask.TOUCH_MASK
                );

                self.on('touch-event', (_w, event) => {
                    if (!sliderRevealer.revealChild || !self.get_mapped()) {
                        resetDrag({ commit: false, rearm: false });
                        return false;
                    }
                    const type = event.get_event_type();
                    const [ok, x, y] = event.get_coords();
                    if (type === Gdk.EventType.TOUCH_BEGIN) {
                        if (!ok || !isInBounds(self, x, y, 12)) return false;
                        touchActive = true;
                        lastTouchUs = GLib.get_monotonic_time();
                        isDragging = true;
                        pointerDown = false;
                        clearAutoClose();
                        applyCoord(self, x, y, { requireInBounds: true });
                        return true;
                    }
                    if (type === Gdk.EventType.TOUCH_UPDATE) {
                        if (!touchActive) return false;
                        lastTouchUs = GLib.get_monotonic_time();
                        clearAutoClose();
                        if (ok) applyCoord(self, x, y);
                        return true;
                    }
                    if (type === Gdk.EventType.TOUCH_END || type === Gdk.EventType.TOUCH_CANCEL) {
                        if (!touchActive) return false;
                        lastTouchUs = GLib.get_monotonic_time();
                        if (type === Gdk.EventType.TOUCH_END && isDragging && ok && isInBounds(self, x, y, 12)) {
                            applyCoord(self, x, y, { requireInBounds: true });
                        }
                        finishDrag();
                        return true;
                    }
                    return false;
                });

                self.on('button-press-event', (_w, event) => {
                    if (!sliderRevealer.revealChild || !self.get_mapped()) return false;
                    if (isRecentTouch()) return true;
                    const [, btn] = event.get_button();
                    if (btn === 1) {
                        const [ok, x, y] = event.get_coords();
                        if (!ok || !isInBounds(self, x, y, 12)) return false;
                        pointerDown = true;
                        isDragging = true;
                        clearAutoClose();
                        applyCoord(self, x, y, { requireInBounds: true });
                        return true;
                    }
                    if (btn === 3) {
                        syncOtherMonitors();
                        return true;
                    }
                    return false;
                });

                self.on('motion-notify-event', (_w, event) => {
                    if (isRecentTouch()) return true;
                    if (pointerDown) {
                        const [hasState, state] = event.get_state();
                        if (!hasState || (state & Gdk.ModifierType.BUTTON1_MASK) === 0) {
                            finishDrag();
                            return true;
                        }
                        clearAutoClose();
                        const [ok, x, y] = event.get_coords();
                        if (ok) applyCoord(self, x, y);
                    } else if (isDragging) {
                        finishDrag();
                    }
                    // Always stop propagation so spaceright's motion handler doesn't fight OSD/events
                    return true;
                });

                self.on('button-release-event', (_w, event) => {
                    if (touchActive) return true;
                    const [, btn] = event.get_button();
                    if (btn === 1 && pointerDown) {
                        const [ok, x, y] = event.get_coords();
                        if (ok && isInBounds(self, x, y, 12)) {
                            applyCoord(self, x, y, { requireInBounds: true });
                        }
                        finishDrag();
                        return true;
                    }
                    return false;
                });

                self.connect('unmap', () => resetDrag({ commit: false, rearm: false }));
                self.connect('grab-broken-event', () => {
                    finishDrag();
                    return false;
                });
                self.connect('leave-notify-event', (_w, event) => {
                    if (pointerDown) {
                        const [hasState, state] = event.get_state();
                        if (!hasState || (state & Gdk.ModifierType.BUTTON1_MASK) === 0) {
                            finishDrag();
                        }
                    }
                    return false;
                });
            },
        });

        const sliderRevealer = Widget.Revealer({
            transition: vertical ? 'slide_up' : 'slide_left',
            transitionDuration: userOptions.animations.durationSmall || 150,
            revealChild: false,
            child: sliderTouchSurface,
        });

        const collapseSlider = () => {
            clearAutoClose();
            resetDrag({ commit: false, rearm: false });
            if (!sliderRevealer.is_destroyed) {
                sliderRevealer.revealChild = false;
            }
        };

        const setRevealed = (next) => {
            const now = GLib.get_monotonic_time();
            if (now - lastToggleUs < 160000) return;
            lastToggleUs = now;
            if (!next) {
                collapseSlider();
            } else {
                clearAutoClose();
                resetDrag({ commit: false, rearm: false });
                sliderRevealer.revealChild = true;
                armAutoClose();
            }
        };

        const toggleButton = Widget.Button({
            className: `bar-brightness-btn ${userOptions.appearance.borderless ? 'bar-brightness-btn-borderless' : ''}`,
            canFocus: false,
            hpack: 'center',
            vpack: 'center',
            onClicked: () => {
                brightCtrl.trigger('spin', 420);
                setRevealed(!sliderRevealer.revealChild);
            },
            onSecondaryClick: syncOtherMonitors,
            setup: (self) => {
                setupCursorHover(self);
                self.on('enter-notify-event', () => {
                    brightCtrl.trigger('hover', 380);
                    return false;
                });
            },
            child: iconWidget,
        });

        const container = Widget.Box({
            vertical,
            className: vertical ? 'bar-brightness-group bar-brightness-group-vert spacing-v-2' : 'bar-brightness-group spacing-h-2',
            hpack: 'center',
            vpack: 'center',
            children: [
                sliderRevealer,
                toggleButton,
            ],
        });

        const updateUI = () => {
            if (isDragging || GLib.get_monotonic_time() < dragCooldownUntilUs) return;
            const val = service.screen_value;
            const pct = Math.round(val * 100);
            toggleButton.tooltipText = `Brillo (${monitorLabel}): ${pct}%\nClick: mostrar slider · Scroll: ±5% · Click der.: sincronizar pantallas`;
            slider.value = val;
            brightCtrl.setState({ level: val });
            if (Math.abs(val - lastBrightLevel) > 0.01) {
                brightCtrl.trigger('spin', 360);
                lastBrightLevel = val;
            }
            if (sliderRevealer.revealChild) {
                armAutoClose();
            }
        };

        container.hook(service, updateUI, 'notify::screen-value');
        container.hook(App, (_self, winName, visible) => {
            if (winName === 'sideright' && visible && sliderRevealer.revealChild) {
                collapseSlider();
            }
        }, 'window-toggled');
        container.connect('destroy', clearAutoClose);
        updateUI();

        return {
            widget: container,
            collapse: collapseSlider,
        };
    };

    const horizontalView = buildView(false);
    const verticalView = buildView(true);

    const switcher = new OrientationSwitcher({
        orientation: orient,
        widgetType: 'brightness',
        horizontal: horizontalView.widget,
        vertical: verticalView.widget,
        onSwitch: () => {
            horizontalView.collapse();
            verticalView.collapse();
        },
    });

    return Widget.EventBox({
        hpack: 'center',
        vpack: 'center',
        setup: (self) => {
            self.add_events(Gdk.EventMask.SCROLL_MASK | Gdk.EventMask.SMOOTH_SCROLL_MASK);
            self.on('scroll-event', (_self, event) => {
                const [, dir] = event.get_scroll_direction();
                let delta = 0;
                if (dir === Gdk.ScrollDirection.UP) {
                    delta = BRIGHTNESS_STEP;
                } else if (dir === Gdk.ScrollDirection.DOWN) {
                    delta = -BRIGHTNESS_STEP;
                } else if (dir === Gdk.ScrollDirection.SMOOTH) {
                    const [, , dy] = event.get_scroll_deltas();
                    if (dy < 0) delta = BRIGHTNESS_STEP;
                    else if (dy > 0) delta = -BRIGHTNESS_STEP;
                }
                if (delta !== 0) {
                    service.screen_value = service.screen_value + delta;
                    Indicator.popup(1);
                }
                return true;
            });
        },
        child: switcher.getWidget(),
    });
};

export default BarBrightness;
