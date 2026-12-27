const { GLib, Gtk } = imports.gi;
import Variable from 'resource:///com/github/Aylur/ags/variable.js';

const STATE_FILE = `${GLib.get_user_state_dir() || `${GLib.get_home_dir()}/.local/state`}/ags/user/bar_animations.json`;

const loadEnabled = () => {
    try {
        if (!GLib.file_test(STATE_FILE, GLib.FileTest.EXISTS)) return true;
        const [ok, bytes] = GLib.file_get_contents(STATE_FILE);
        if (!ok || !bytes) return true;
        const data = JSON.parse(new TextDecoder('utf-8').decode(bytes));
        if (typeof data?.enabled === 'boolean') return data.enabled;
    } catch (_) {}
    return true;
};

const saveEnabled = (enabled) => {
    try {
        const dir = `${GLib.get_user_state_dir() || `${GLib.get_home_dir()}/.local/state`}/ags/user`;
        GLib.mkdir_with_parents(dir, 0o755);
        GLib.file_set_contents(STATE_FILE, JSON.stringify({ enabled: Boolean(enabled) }, null, 2) + '\n');
    } catch (_) {}
};

export const barAnimationsEnabled = Variable(loadEnabled());

const _stopListeners = new Set();

export const onBarAnimationsToggled = (fn) => {
    _stopListeners.add(fn);
    return () => _stopListeners.delete(fn);
};

export const setBarAnimationsEnabled = (enabled) => {
    const next = Boolean(enabled);
    barAnimationsEnabled.value = next;
    saveEnabled(next);
    for (const fn of _stopListeners) {
        try { fn(next); } catch (_) {}
    }
    return next;
};

globalThis['barAnimationsEnabled'] = barAnimationsEnabled;
globalThis['setBarAnimationsEnabled'] = setBarAnimationsEnabled;

/**
 * Lightweight sub-pixel Cairo vector icon widget with optional one-shot animation.
 * When barAnimationsEnabled is false, runs zero timers and renders crisp static vector geometry.
 */
export const createAnimatedBarVector = ({
    size = 18,
    className = '',
    drawFn,
    durationMs = 460,
    initialState = {},
}) => {
    const canvas = new Gtk.DrawingArea({
        widthRequest: size,
        heightRequest: size,
        halign: Gtk.Align.CENTER,
        valign: Gtk.Align.CENTER,
    });
    if (className) {
        for (const c of className.split(/\s+/).filter(Boolean)) {
            canvas.get_style_context().add_class(c);
        }
    }

    let progress = 0.0; // 0 = rest, (0..1) = animating
    let animKind = 'idle';
    let timerId = 0;
    let destroyed = false;
    const state = { ...initialState };

    const stopAnim = (reset = true) => {
        if (timerId) {
            try { GLib.source_remove(timerId); } catch (_) {}
            timerId = 0;
        }
        if (reset) {
            progress = 0.0;
            animKind = 'idle';
            if (!destroyed) canvas.queue_draw();
        }
    };

    const unsub = onBarAnimationsToggled((enabled) => {
        if (!enabled) stopAnim(true);
    });

    canvas.connect('destroy', () => {
        destroyed = true;
        stopAnim(false);
        unsub();
    });

    canvas.connect('draw', (widget, cr) => {
        const w = widget.get_allocated_width();
        const h = widget.get_allocated_height();
        if (w <= 0 || h <= 0) return false;
        const sc = widget.get_style_context();
        const fg = sc.get_color(sc.get_state());
        cr.save();
        cr.setSourceRGBA(fg.red, fg.green, fg.blue, fg.alpha);
        drawFn(cr, w, h, progress, animKind, state, fg);
        cr.restore();
        return false;
    });

    const trigger = (kind = 'pulse', customDurMs = durationMs) => {
        if (destroyed) return;
        if (!barAnimationsEnabled.value) {
            stopAnim(true);
            return;
        }
        stopAnim(false);
        animKind = kind;
        const startUs = GLib.get_monotonic_time();
        const durUs = Math.max(80, customDurMs) * 1000;
        progress = 0.0;
        canvas.queue_draw();
        timerId = GLib.timeout_add(GLib.PRIORITY_DEFAULT, 16, () => {
            if (destroyed || !barAnimationsEnabled.value) {
                timerId = 0;
                progress = 0.0;
                animKind = 'idle';
                if (!destroyed) canvas.queue_draw();
                return GLib.SOURCE_REMOVE;
            }
            const t = Math.min(1, (GLib.get_monotonic_time() - startUs) / durUs);
            progress = t;
            canvas.queue_draw();
            if (t >= 1) {
                timerId = 0;
                progress = 0.0;
                animKind = 'idle';
                canvas.queue_draw();
                return GLib.SOURCE_REMOVE;
            }
            return GLib.SOURCE_CONTINUE;
        });
    };

    const setState = (patch = {}) => {
        Object.assign(state, patch);
        if (!destroyed) canvas.queue_draw();
    };

    canvas._triggerAnim = trigger;
    canvas._setVectorState = setState;
    return { widget: canvas, trigger, setState, stop: () => stopAnim(true) };
};

// --- Crisp Vector Renderers (all in normalized 24x24 coordinates) ---

export const drawBellVector = (cr, w, h, p, _kind, state) => {
    const s = Math.min(w, h) / 24.0;
    const damp = p > 0 ? Math.sin(p * Math.PI * 3.0) * (1.0 - p) : 0.0;
    const angle = damp * 0.28; // ~±16 deg subtle ring swing
    const scale = state?.muted ? 0.94 : 1.0;

    cr.translate(w / 2.0, h / 2.0 - 6.0 * s);
    cr.rotate(angle);
    cr.scale(s * scale, s * scale);
    cr.translate(-12.0, -6.0);
    cr.setLineCap(1); // ROUND
    cr.setLineJoin(1);

    // Bell dome
    cr.setLineWidth(1.9);
    cr.moveTo(6, 17);
    cr.curveTo(6, 12, 6.5, 6.5, 12, 6.5);
    cr.curveTo(17.5, 6.5, 18, 12, 18, 17);
    cr.lineTo(19.5, 18.5);
    cr.lineTo(4.5, 18.5);
    cr.closePath();
    cr.stroke();
    // Top knob
    cr.arc(12, 4.8, 1.3, 0, Math.PI * 2);
    cr.fill();
    // Clapper swings slightly delayed
    cr.arc(12 - damp * 1.4, 20.4, 1.7, 0, Math.PI);
    cr.fill();
};

export const drawWifiVector = (cr, w, h, p, _kind, state, fg) => {
    const s = Math.min(w, h) / 24.0;
    const enabled = state?.enabled !== false;
    const bars = Math.max(0, Math.min(4, Number(state?.bars ?? 4)));
    const pulseWave = p > 0 ? p * 4.2 : -1;

    cr.translate(w / 2.0, h / 2.0 + 1.0 * s);
    cr.scale(s, s);
    cr.translate(-12.0, -14.0);
    cr.setLineCap(1);
    cr.setLineWidth(2.0);

    const drawArcLevel = (idx, radius, active) => {
        let alpha = active ? fg.alpha : fg.alpha * 0.28;
        if (pulseWave >= 0 && enabled) {
            const dist = Math.abs(pulseWave - idx);
            if (dist < 1.1) alpha = Math.min(1.0, alpha + (1.0 - dist / 1.1) * 0.45);
        }
        cr.setSourceRGBA(fg.red, fg.green, fg.blue, alpha);
        if (idx === 0) {
            cr.arc(12, 19.5, 1.65, 0, Math.PI * 2);
            cr.fill();
        } else {
            cr.newPath();
            cr.arc(12, 19.5, radius, -Math.PI * 0.78, -Math.PI * 0.22);
            cr.stroke();
        }
    };

    const connected = state?.connected !== false && bars > 0;
    drawArcLevel(0, 0, enabled && connected && bars >= 1);
    drawArcLevel(1, 5.2, enabled && connected && bars >= 2);
    drawArcLevel(2, 9.2, enabled && connected && bars >= 3);
    drawArcLevel(3, 13.2, enabled && connected && bars >= 4);

    if (!enabled) {
        cr.setSourceRGBA(fg.red, fg.green, fg.blue, fg.alpha);
        cr.setLineWidth(2.0);
        cr.moveTo(4.5, 5.5);
        cr.lineTo(19.5, 20.5);
        cr.stroke();
    }
};

export const drawBluetoothVector = (cr, w, h, p, _kind, state, fg) => {
    const s = Math.min(w, h) / 24.0;
    const enabled = state?.enabled !== false;
    const connected = Boolean(state?.connected);
    const tilt = p > 0 ? Math.sin(p * Math.PI * 2.0) * (1.0 - p) * 0.22 : 0.0;
    const pop = p > 0 ? 1.0 + Math.sin(p * Math.PI) * 0.14 : 1.0;

    cr.translate(w / 2.0, h / 2.0);
    cr.rotate(tilt);
    cr.scale(s * pop, s * pop);
    cr.translate(-12.0, -12.0);
    cr.setLineCap(1);
    cr.setLineJoin(1);
    cr.setLineWidth(1.9);

    cr.setSourceRGBA(fg.red, fg.green, fg.blue, enabled ? fg.alpha : fg.alpha * 0.45);
    cr.moveTo(7.2, 8.0);
    cr.lineTo(16.8, 16.0);
    cr.lineTo(12.0, 20.2);
    cr.lineTo(12.0, 3.8);
    cr.lineTo(16.8, 8.0);
    cr.lineTo(7.2, 16.0);
    cr.stroke();

    if (connected) {
        cr.setSourceRGBA(fg.red, fg.green, fg.blue, fg.alpha);
        cr.arc(5.0, 12.0, 1.35, 0, Math.PI * 2);
        cr.fill();
        cr.arc(19.0, 12.0, 1.35, 0, Math.PI * 2);
        cr.fill();
    } else if (!enabled) {
        cr.setSourceRGBA(fg.red, fg.green, fg.blue, fg.alpha);
        cr.moveTo(4.5, 4.5);
        cr.lineTo(19.5, 19.5);
        cr.stroke();
    }
};

export const drawBrightnessVector = (cr, w, h, p, _kind, state) => {
    const s = Math.min(w, h) / 24.0;
    const val = Math.max(0.05, Math.min(1.0, Number(state?.level ?? 0.65)));
    const spin = (p > 0 ? (1.0 - Math.pow(1.0 - p, 3)) * (Math.PI / 4.0) : 0.0) + (state?.angleOffset || 0.0);
    const pulse = p > 0 ? 1.0 + Math.sin(p * Math.PI) * 0.12 : 1.0;

    cr.translate(w / 2.0, h / 2.0);
    cr.scale(s * pulse, s * pulse);
    cr.setLineCap(1);

    // Core sun circle scales subtly with brightness level
    const coreR = 3.6 + val * 1.1;
    cr.arc(0, 0, coreR, 0, Math.PI * 2);
    cr.setLineWidth(1.9);
    cr.stroke();

    // 8 sun rays rotating cleanly
    cr.rotate(spin);
    const rIn = coreR + 2.2;
    const rOut = coreR + 3.2 + val * 2.1;
    cr.setLineWidth(1.85);
    for (let i = 0; i < 8; i++) {
        const a = (i * Math.PI) / 4.0;
        cr.moveTo(Math.cos(a) * rIn, Math.sin(a) * rIn);
        cr.lineTo(Math.cos(a) * rOut, Math.sin(a) * rOut);
    }
    cr.stroke();
};
