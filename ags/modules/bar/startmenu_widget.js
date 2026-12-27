const { Gdk, GdkPixbuf, GLib, Gtk } = imports.gi;
import Widget from 'resource:///com/github/Aylur/ags/widget.js';
import * as Utils from 'resource:///com/github/Aylur/ags/utils.js';
import { editMode } from '../../variables.js';
import { computeDockSizing } from './dock/dockapps.js';
import { barAnimationsEnabled, onBarAnimationsToggled } from './bar_animations.js';

if (!globalThis._startMenuBtnInstances) {
    globalThis._startMenuBtnInstances = new Set();
}

globalThis['setStartMenuOpen'] = (isOpen, barId = null) => {
    const open = Boolean(isOpen);
    for (const ctrl of globalThis._startMenuBtnInstances) {
        try {
            ctrl.syncOpenState(open, barId);
        } catch (_) {}
    }
    return open;
};

globalThis['setStartMenuConfig'] = (barId, patch = {}) => {
    for (const ctrl of globalThis._startMenuBtnInstances) {
        if (!barId || ctrl.panelId === barId) {
            try {
                ctrl.applyCustomConfig(patch);
            } catch (_) {}
        }
    }
    return true;
};

// Exact CSS cubic-bezier(0.22, 1, 0.36, 1) solver (matches the Turing animated corner logo spec)
const _sampleCurve = (t, p1, p2) => {
    const c = 3.0 * p1;
    const b = 3.0 * (p2 - p1) - c;
    const a = 1.0 - c - b;
    return ((a * t + b) * t + c) * t;
};
const _sampleCurveDeriv = (t, p1, p2) => {
    const c = 3.0 * p1;
    const b = 3.0 * (p2 - p1) - c;
    const a = 1.0 - c - b;
    return (3.0 * a * t + 2.0 * b) * t + c;
};
const easeTuringBezier = (x) => {
    if (x <= 0) return 0;
    if (x >= 1) return 1;
    let t = x;
    for (let i = 0; i < 6; i++) {
        const err = _sampleCurve(t, 0.22, 0.36) - x;
        const d = _sampleCurveDeriv(t, 0.22, 0.36);
        if (Math.abs(err) < 1e-4 || Math.abs(d) < 1e-5) break;
        t = Math.max(0, Math.min(1, t - err / d));
    }
    return _sampleCurve(t, 1.0, 1.0);
};

const _readStartMenuModuleCfg = (stateObj) => {
    const mods = stateObj?.value?.modules;
    if (!Array.isArray(mods)) return {};
    const entry = mods.find(m => m && typeof m === 'object' && m.id === 'startmenu');
    return entry || {};
};

const _expandUserPath = (raw) => {
    const s = String(raw || '').trim();
    if (!s) return '';
    if (s.startsWith('~/')) return `${GLib.get_home_dir()}/${s.slice(2)}`;
    if (s.startsWith('file://')) return s.slice(7);
    return s;
};

export const StartMenuModule = ({ bar }) => {
    const state = bar?.state;
    const panelId = bar?.id || 'bar';
    const initialSizing = computeDockSizing(state?.value?.thickness || 44);
    const initialModCfg = _readStartMenuModuleCfg(state);

    let baseIconSize = initialSizing.stashIconSize || 22;
    let openProgress = 0.0;   // 0 = closed, 1 = is-open (450ms cubic-bezier)
    let hoverProgress = 0.0;  // 0 = idle, 1 = hovered (450ms cubic-bezier)
    let isHovered = false;
    let isOpen = false;
    let destroyed = false;
    let animTimerId = 0;
    let hoverRecheckId = 0;

    // Custom logo & custom CSS state (loaded independently per bar instance!)
    let customLogoPath = _expandUserPath(initialModCfg.logoPath || '');
    let customLogoPixbuf = null;
    let customLogoLoadKey = '';
    let customCssText = String(initialModCfg.customCss || '');
    let customCssApplied = null;
    let customCssProvider = new Gtk.CssProvider();
    let customLogoCssProvider = new Gtk.CssProvider();

    const loadCustomLogoIfNeeded = (pathStr, renderPx) => {
        const clean = _expandUserPath(pathStr);
        if (!clean || clean === 'default') {
            customLogoPixbuf = null;
            customLogoLoadKey = '';
            return;
        }
        const key = `${clean}@${Math.max(16, Math.round(renderPx))}`;
        if (key === customLogoLoadKey) return;
        customLogoLoadKey = key;
        try {
            if (GLib.file_test(clean, GLib.FileTest.EXISTS)) {
                const target = Math.max(24, Math.round(renderPx * 2));
                customLogoPixbuf = GdkPixbuf.Pixbuf.new_from_file_at_scale(clean, target, target, true);
            } else {
                customLogoPixbuf = null;
            }
        } catch (_) {
            customLogoPixbuf = null;
        }
    };

    const applyCustomCss = (cssRaw) => {
        const nextCss = String(cssRaw || '');
        if (nextCss === customCssApplied) return;
        customCssApplied = nextCss;
        const safe = nextCss.trim();
        try {
            customCssProvider.load_from_data(safe || '/* empty */');
            customLogoCssProvider.load_from_data(safe || '/* empty */');
        } catch (_) {
            try { customCssProvider.load_from_data(''); } catch (__) {}
            try { customLogoCssProvider.load_from_data(''); } catch (__) {}
        }
    };

    // Sub-pixel Cairo vector canvas (renders the two-corner animated Turing logo
    // OR any user-provided SVG/PNG logo with smooth cubic-bezier motion)
    const logoCanvas = new Gtk.DrawingArea({
        hexpand: true,
        vexpand: true,
        halign: Gtk.Align.FILL,
        valign: Gtk.Align.FILL,
    });
    logoCanvas.get_style_context().add_class('app-dock-stash-icon');
    logoCanvas.get_style_context().add_class('app-dock-startmenu-icon');
    logoCanvas.get_style_context().add_provider(customLogoCssProvider, Gtk.STYLE_PROVIDER_PRIORITY_USER);

    logoCanvas.connect('draw', (widget, cr) => {
        const w = widget.get_allocated_width();
        const h = widget.get_allocated_height();
        if (w <= 0 || h <= 0) return false;

        const sc = widget.get_style_context();
        const fg = sc.get_color(sc.get_state());
        const cx = w / 2.0;
        const cy = h / 2.0;

        // If user provided a custom SVG/PNG logo, draw it centered with the same smooth motion
        if (customLogoPath && customLogoPath !== 'default') {
            loadCustomLogoIfNeeded(customLogoPath, baseIconSize);
            if (customLogoPixbuf) {
                const pw = customLogoPixbuf.get_width();
                const ph = customLogoPixbuf.get_height();
                if (pw > 0 && ph > 0) {
                    const motionScale = 1.0 + hoverProgress * 0.08 * (1.0 - openProgress) + openProgress * 0.06;
                    const drawBox = baseIconSize * motionScale;
                    const s = drawBox / Math.max(pw, ph);
                    cr.save();
                    cr.translate(cx, cy);
                    cr.scale(s, s);
                    cr.translate(-pw / 2.0, -ph / 2.0);
                    Gdk.cairo_set_source_pixbuf(cr, customLogoPixbuf, 0, 0);
                    cr.paint();
                    cr.restore();
                    return false;
                }
            }
        }

        // Default: Exact two-piece animated Turing corner logo (NO "menu" text)
        // Subtle, visible expansion on hover and open without over-stretching.
        const unitBase = baseIconSize * 0.90;
        const ratio = unitBase / 84.0;
        const boxSize = (84.0 + 12.0 * openProgress) * ratio;
        const halfBox = boxSize / 2.0;
        const pieceSize = 84.0 * ratio;
        const pieceScale = 1.0 - 0.04 * openProgress;
        const hoverShift = 2.0 * hoverProgress * (1.0 - openProgress);
        const openShift = 2.0 * openProgress;
        const totalShift = (hoverShift + openShift) * ratio;

        cr.save();
        cr.setSourceRGBA(fg.red, fg.green, fg.blue, fg.alpha);

        // Piece 1: .corner-tl (origin: top left)
        // Path: M 0 0 H 100 V 29.1 H 29.1 V 100 H 0 Z
        cr.save();
        cr.translate(cx - halfBox - totalShift, cy - halfBox - totalShift);
        cr.scale((pieceSize * pieceScale) / 100.0, (pieceSize * pieceScale) / 100.0);
        cr.moveTo(0, 0);
        cr.lineTo(100, 0);
        cr.lineTo(100, 29.1);
        cr.lineTo(29.1, 29.1);
        cr.lineTo(29.1, 100);
        cr.lineTo(0, 100);
        cr.closePath();
        cr.fill();
        cr.restore();

        // Piece 2: .corner-br (origin: bottom right)
        // Path: M 71.3 40.5 H 100 V 100 H 40.5 V 71.3 H 71.3 Z
        cr.save();
        cr.translate(cx + halfBox + totalShift, cy + halfBox + totalShift);
        cr.scale((pieceSize * pieceScale) / 100.0, (pieceSize * pieceScale) / 100.0);
        cr.translate(-100.0, -100.0);
        cr.moveTo(71.3, 40.5);
        cr.lineTo(100, 40.5);
        cr.lineTo(100, 100);
        cr.lineTo(40.5, 100);
        cr.lineTo(40.5, 71.3);
        cr.lineTo(71.3, 71.3);
        cr.closePath();
        cr.fill();
        cr.restore();

        cr.restore();
        return false;
    });

    const redrawLogo = () => {
        if (!destroyed) logoCanvas.queue_draw();
    };

    const stopAnim = () => {
        if (animTimerId) {
            try { GLib.source_remove(animTimerId); } catch (_) {}
            animTimerId = 0;
        }
    };

    const clearActiveFlag = () => {
        if (destroyed) return;
        try {
            const flags = btn.get_state_flags?.() || 0;
            if (flags & Gtk.StateFlags.ACTIVE) {
                btn.unset_state_flags(Gtk.StateFlags.ACTIVE);
            }
        } catch (_) {}
    };

    const clearHoverRecheck = () => {
        if (hoverRecheckId) {
            try { GLib.source_remove(hoverRecheckId); } catch (_) {}
            hoverRecheckId = 0;
        }
    };

    const animateToTargets = (durationMs = 450) => {
        stopAnim();
        if (destroyed) return;
        const startOpen = openProgress;
        const startHover = hoverProgress;
        const targetOpen = isOpen ? 1.0 : 0.0;
        const targetHover = (isHovered && !isOpen) ? 1.0 : 0.0;
        const dOpen = targetOpen - startOpen;
        const dHover = targetHover - startHover;
        // Static lightweight vector fallback when bar animations are disabled in Ajustes
        if (!barAnimationsEnabled.value || (Math.abs(dOpen) < 0.002 && Math.abs(dHover) < 0.002)) {
            openProgress = targetOpen;
            hoverProgress = barAnimationsEnabled.value ? targetHover : 0.0;
            redrawLogo();
            return;
        }
        const startUs = GLib.get_monotonic_time();
        const durUs = Math.max(16, durationMs) * 1000;
        animTimerId = GLib.timeout_add(GLib.PRIORITY_DEFAULT, 16, () => {
            if (destroyed) {
                animTimerId = 0;
                return GLib.SOURCE_REMOVE;
            }
            const elapsed = GLib.get_monotonic_time() - startUs;
            const rawT = Math.min(1, elapsed / durUs);
            const eased = easeTuringBezier(rawT);
            openProgress = startOpen + dOpen * eased;
            hoverProgress = startHover + dHover * eased;
            redrawLogo();
            if (rawT >= 1) {
                animTimerId = 0;
                openProgress = targetOpen;
                hoverProgress = targetHover;
                redrawLogo();
                return GLib.SOURCE_REMOVE;
            }
            return GLib.SOURCE_CONTINUE;
        });
    };

    const triggerToggle = () => {
        if (editMode.value) return;
        const sent = (typeof globalThis.toggleStartMenu === 'function')
            ? globalThis.toggleStartMenu(panelId)
            : false;
        if (!sent) {
            Utils.execAsync(['/home/tur/.local/bin/saturno-settings', '--start-menu', '--toggle']).catch(() => {});
        }
    };

    const btn = Widget.Button({
        className: 'app-dock-btn app-dock-stash-btn app-dock-startmenu-btn logo-menu',
        canFocus: false,
        hpack: 'center',
        vpack: 'center',
        tooltipText: 'Inicio — Aplicaciones (Super)',
        child: logoCanvas,
        setup: (self) => {
            self.get_style_context().add_provider(customCssProvider, Gtk.STYLE_PROVIDER_PRIORITY_USER);
            // Ignore INFERIOR crossings so sweeping across the button never flickers
            self.on('enter-notify-event', (_w, event) => {
                if (event?.detail === Gdk.NotifyType.INFERIOR) return false;
                if (isOpen) return false;
                if (!isHovered) {
                    isHovered = true;
                    self.toggleClassName('is-hovered', true);
                    animateToTargets(450);
                }
                return false;
            });
            self.on('leave-notify-event', (_w, event) => {
                if (event?.detail === Gdk.NotifyType.INFERIOR) return false;
                if (isHovered) {
                    isHovered = false;
                    self.toggleClassName('is-hovered', false);
                    animateToTargets(450);
                }
                return false;
            });
            self.on('button-press-event', (_w, event) => {
                if (!event) return false;
                if (event.get_event_type() !== Gdk.EventType.BUTTON_PRESS) return true;
                const [, button] = event.get_button();
                if (button !== 1) return false;
                triggerToggle();
                return true;
            });
            self.on('button-release-event', () => {
                clearActiveFlag();
                return false;
            });
            self.on('grab-broken-event', () => {
                clearActiveFlag();
                return false;
            });
            self.on('unmap', () => {
                stopAnim();
                isHovered = false;
                self.toggleClassName('is-hovered', false);
                openProgress = isOpen ? 1.0 : 0.0;
                hoverProgress = 0.0;
                redrawLogo();
            });
            self.on('hide', () => {
                stopAnim();
                isHovered = false;
                self.toggleClassName('is-hovered', false);
                openProgress = isOpen ? 1.0 : 0.0;
                hoverProgress = 0.0;
                redrawLogo();
            });
            self.on('state-flags-changed', () => redrawLogo());
        },
    });

    const applyCustomConfig = (cfg = {}) => {
        if (destroyed || !cfg || typeof cfg !== 'object') return;
        if ('logoPath' in cfg) {
            customLogoPath = _expandUserPath(cfg.logoPath);
            customLogoLoadKey = '';
            loadCustomLogoIfNeeded(customLogoPath, baseIconSize);
        }
        if ('customCss' in cfg) {
            customCssText = String(cfg.customCss || '');
            applyCustomCss(customCssText);
        }
        redrawLogo();
    };

    const ctrl = {
        panelId,
        applyCustomConfig,
        syncOpenState: (open, targetBarId) => {
            if (destroyed) return;
            const matches = !targetBarId || targetBarId === panelId;
            const nextOpen = open && matches;
            isOpen = nextOpen;
            btn.toggleClassName('is-open', nextOpen);
            if (nextOpen) {
                clearHoverRecheck();
                isHovered = false;
                btn.toggleClassName('is-hovered', false);
                try { btn.unset_state_flags(Gtk.StateFlags.PRELIGHT | Gtk.StateFlags.ACTIVE); } catch (_) {}
            } else {
                clearHoverRecheck();
                isHovered = false;
                btn.toggleClassName('is-hovered', false);
                try { btn.unset_state_flags(Gtk.StateFlags.PRELIGHT | Gtk.StateFlags.ACTIVE); } catch (_) {}
                hoverRecheckId = GLib.timeout_add(GLib.PRIORITY_DEFAULT, 180, () => {
                    hoverRecheckId = 0;
                    if (!isOpen) clearActiveFlag();
                    return GLib.SOURCE_REMOVE;
                });
            }
            animateToTargets(450);
        },
    };
    globalThis._startMenuBtnInstances.add(ctrl);

    const unsubAnim = onBarAnimationsToggled((enabled) => {
        if (!enabled && !destroyed) {
            stopAnim();
            openProgress = isOpen ? 1.0 : 0.0;
            hoverProgress = 0.0;
            redrawLogo();
        }
    });

    btn.connect('destroy', () => {
        destroyed = true;
        clearHoverRecheck();
        stopAnim();
        unsubAnim();
        globalThis._startMenuBtnInstances.delete(ctrl);
    });

    const applySizing = (s) => {
        if (!s || destroyed) return;
        baseIconSize = s.stashIconSize || 22;
        const boxPx = Math.max(24, Math.round(s.btnSize));
        logoCanvas.set_size_request(boxPx, boxPx);
        btn.css = `min-width: ${boxPx}px; min-height: ${boxPx}px; padding: 0px;`;
        if (customLogoPath && customLogoPath !== 'default') {
            customLogoLoadKey = '';
            loadCustomLogoIfNeeded(customLogoPath, baseIconSize);
        }
        redrawLogo();
    };

    applyCustomCss(customCssText);
    applySizing(initialSizing);
    if (state) {
        btn.hook(state, () => {
            applySizing(computeDockSizing(state.value?.thickness || 44));
            const nextCfg = _readStartMenuModuleCfg(state);
            applyCustomConfig({
                logoPath: nextCfg.logoPath ?? '',
                customCss: nextCfg.customCss ?? '',
            });
        });
    }

    return btn;
};
