const { Gio, GLib, Gtk } = imports.gi;
import App from 'resource:///com/github/Aylur/ags/app.js';
import Hyprland from 'resource:///com/github/Aylur/ags/service/hyprland.js';
import Variable from 'resource:///com/github/Aylur/ags/variable.js';
import * as Utils from 'resource:///com/github/Aylur/ags/utils.js';

const { execAsync } = Utils;

export const LIQUID_GLASS_CLASS = 'mode-liquid-glass';

export const DEFAULT_LIQUID_GLASS_STATE = Object.freeze({
    enabled: false,
    preset: 'frosted',
    material: 0,
    frost: 78,
    refraction: 68,
    dispersion: 40,
    bevel: 22,
    rim: 75,
    vibrancy: 22,
    contrast: 105,
    grain: 62,
    tint_enabled: true,
    tint_from_wallpaper: true,
    tint_alpha: 5,
    tint_color: '#171F33',
    layers: true,
    windows: false,
});

export const LIQUID_GLASS_PRESETS = Object.freeze({
    clear: Object.freeze({
        preset: 'clear',
        material: 0,
        frost: 0,
        refraction: 78,
        dispersion: 48,
        bevel: 24,
        rim: 82,
        vibrancy: 26,
        grain: 40,
        tint_alpha: 3,
    }),
    frosted: Object.freeze({
        preset: 'frosted',
        material: 0,
        frost: 78,
        refraction: 68,
        dispersion: 40,
        bevel: 22,
        rim: 75,
        vibrancy: 22,
        grain: 50,
        tint_alpha: 5,
    }),
    mineral: Object.freeze({
        preset: 'mineral',
        material: 1,
        frost: 68,
        refraction: 76,
        dispersion: 58,
        bevel: 24,
        rim: 85,
        vibrancy: 28,
        grain: 68,
        tint_alpha: 6,
    }),
    custom: Object.freeze({
        preset: 'custom',
        material: 2,
        frost: 60,
        refraction: 72,
        dispersion: 48,
        bevel: 22,
        rim: 80,
        vibrancy: 25,
        grain: 65,
        tint_alpha: 5,
    }),
});

function clampInt(val, min, max, fallback) {
    const n = Math.round(Number(val));
    if (!Number.isFinite(n)) return fallback;
    return Math.max(min, Math.min(max, n));
}

function getStateFilePath() {
    const stateDir = GLib.get_user_state_dir() || `${GLib.get_home_dir()}/.local/state`;
    return `${stateDir}/ags/user/liquidglass.json`;
}

function getPluginSoPath() {
    const cfgDir = App?.configDir || `${GLib.get_home_dir()}/.config/ags`;
    return `${cfgDir}/plugins/liquidglass/build/libliquidglass.so`;
}

export function sanitizeLiquidGlassState(raw = {}) {
    const base = { ...DEFAULT_LIQUID_GLASS_STATE };
    if (!raw || typeof raw !== 'object') return base;

    const validPresets = ['clear', 'frosted', 'mineral', 'custom'];
    const preset = validPresets.includes(raw.preset) ? raw.preset : 'frosted';
    const defaultMat = preset === 'mineral' ? 1 : (preset === 'custom' ? 2 : 0);

    return {
        enabled: Boolean(raw.enabled ?? base.enabled),
        preset,
        material: clampInt(raw.material, 0, 2, defaultMat),
        frost: clampInt(raw.frost, 0, 100, base.frost),
        refraction: clampInt(raw.refraction, 0, 100, base.refraction),
        dispersion: clampInt(raw.dispersion, 0, 100, base.dispersion),
        bevel: clampInt(raw.bevel, 4, 64, base.bevel),
        rim: clampInt(raw.rim, 0, 100, base.rim),
        vibrancy: clampInt(raw.vibrancy, 0, 100, base.vibrancy),
        contrast: clampInt(raw.contrast, 50, 180, base.contrast),
        grain: clampInt(raw.grain, 0, 100, base.grain),
        tint_enabled: raw.tint_enabled !== undefined ? Boolean(raw.tint_enabled) : (clampInt(raw.tint_alpha, 0, 50, base.tint_alpha) > 0),
        tint_from_wallpaper: raw.tint_from_wallpaper !== undefined ? Boolean(raw.tint_from_wallpaper) : base.tint_from_wallpaper,
        tint_alpha: clampInt(raw.tint_alpha, 0, 50, base.tint_alpha),
        tint_color: (typeof raw.tint_color === 'string' && /^#?[0-9a-fA-F]{6}$/.test(raw.tint_color.trim()))
            ? (raw.tint_color.trim().startsWith('#') ? raw.tint_color.trim().toUpperCase() : `#${raw.tint_color.trim().toUpperCase()}`)
            : base.tint_color,
        layers: raw.layers !== undefined ? Boolean(raw.layers) : base.layers,
        windows: Boolean(raw.windows ?? base.windows),
    };
}

export function loadLiquidGlassState() {
    const filePath = getStateFilePath();
    try {
        if (!GLib.file_test(filePath, GLib.FileTest.EXISTS)) {
            return { ...DEFAULT_LIQUID_GLASS_STATE };
        }
        const [ok, bytes] = GLib.file_get_contents(filePath);
        if (!ok || !bytes) return { ...DEFAULT_LIQUID_GLASS_STATE };
        const text = new TextDecoder('utf-8').decode(bytes);
        return sanitizeLiquidGlassState(JSON.parse(text));
    } catch (_) {
        return { ...DEFAULT_LIQUID_GLASS_STATE };
    }
}

function getHyprLiquidGlassConfPath() {
    const cfgHome = GLib.get_user_config_dir() || `${GLib.get_home_dir()}/.config`;
    return `${cfgHome}/hypr/Turing.conf`;
}

export function saveHyprlandLiquidGlassConf(state) {
    const s = sanitizeLiquidGlassState(state);
    const confPath = getHyprLiquidGlassConfPath();
    const sectionBody = [
        '# Anillo 2: Liquid Glass 2.0 (persistido por AGS LiquidGlass)',
        'plugin {',
        '    liquidglass {',
        `        enabled = ${s.enabled ? 1 : 0}`,
        `        layers = ${s.layers ? 1 : 0}`,
        `        windows = ${s.windows ? 1 : 0}`,
        `        material = ${s.material}`,
        `        frost = ${s.frost}`,
        `        refraction = ${s.refraction}`,
        `        dispersion = ${s.dispersion}`,
        `        bevel = ${s.bevel}`,
        `        rim = ${s.rim}`,
        `        vibrancy = ${s.vibrancy}`,
        `        contrast = ${s.contrast}`,
        `        grain = ${s.grain}`,
        `        tint_alpha = ${s.tint_enabled ? s.tint_alpha : 0}`,
        `        tint_color = ${String(s.tint_color || '#171F33').replace(/^#/, '')}`,
        '    }',
        '}',
    ].join('\n');
    const block = `# >>> TURING:LIQUIDGLASS\n${sectionBody}\n# <<< TURING:LIQUIDGLASS`;

    try {
        let nextDoc = '';
        if (GLib.file_test(confPath, GLib.FileTest.EXISTS)) {
            const [ok, bytes] = GLib.file_get_contents(confPath);
            const curDoc = ok && bytes ? new TextDecoder('utf-8').decode(bytes) : '';
            const secRe = /# >>> TURING:LIQUIDGLASS[\s\S]*?# <<< TURING:LIQUIDGLASS/;
            if (secRe.test(curDoc)) {
                nextDoc = curDoc.replace(secRe, block);
            } else {
                const sep = curDoc && !curDoc.endsWith('\n') ? '\n\n' : (curDoc ? '\n' : '');
                nextDoc = `${curDoc}${sep}${block}\n`;
            }
            if (curDoc === nextDoc) {
                return;
            }
        } else {
            nextDoc = `${block}\n`;
        }
        const dir = GLib.path_get_dirname(confPath);
        GLib.mkdir_with_parents(dir, 0o755);
        const tmpPath = `${confPath}.tmp.${GLib.get_real_time()}`;
        GLib.file_set_contents(tmpPath, nextDoc);
        Gio.File.new_for_path(tmpPath).move(
            Gio.File.new_for_path(confPath),
            Gio.FileCopyFlags.OVERWRITE,
            null,
            null
        );
    } catch (err) {
        console.error(`[LiquidGlass] Error saving Turing.conf LIQUIDGLASS section: ${err}`);
    }
}

export function saveLiquidGlassState(state) {
    const clean = sanitizeLiquidGlassState(state);
    const filePath = getStateFilePath();
    try {
        const dir = GLib.path_get_dirname(filePath);
        GLib.mkdir_with_parents(dir, 0o755);
        const content = JSON.stringify(clean, null, 2);
        GLib.file_set_contents(filePath, content);
    } catch (err) {
        console.error(`[LiquidGlass] Error saving state: ${err}`);
    }
    saveHyprlandLiquidGlassConf(clean);
}

export const liquidGlassState = Variable(loadLiquidGlassState());

function stripClassFromWidgetTree(widget, className) {
    if (!widget) return;
    try {
        if (typeof widget.toggleClassName === 'function') {
            widget.toggleClassName(className, false);
        }
        const ctx = typeof widget.get_style_context === 'function' ? widget.get_style_context() : null;
        if (ctx && ctx.has_class?.(className)) {
            ctx.remove_class(className);
        }
        if (typeof widget.get_children === 'function') {
            widget.get_children().forEach((c) => stripClassFromWidgetTree(c, className));
        } else if (typeof widget.get_child === 'function') {
            const child = widget.get_child();
            if (child) stripClassFromWidgetTree(child, className);
        }
    } catch (_) {}
}

export function applyWindowLiquidGlassClass(win, enabled = liquidGlassState.value.enabled) {
    if (!win || win.name === 'backdrop_sr') return;
    const active = Boolean(enabled);
    try {
        const ctx = typeof win.get_style_context === 'function' ? win.get_style_context() : null;
        const alreadyHas = Boolean(ctx?.has_class?.(LIQUID_GLASS_CLASS));
        if (win._liquidGlassApplied === active && alreadyHas === active) {
            return;
        }
        win._liquidGlassApplied = active;
        if (typeof win.toggleClassName === 'function') {
            win.toggleClassName(LIQUID_GLASS_CLASS, active);
        }
        if (ctx) {
            if (active) ctx.add_class(LIQUID_GLASS_CLASS);
            else ctx.remove_class(LIQUID_GLASS_CLASS);
        }
        const rootChild = typeof win.get_child === 'function' ? win.get_child() : null;
        if (!active && rootChild) {
            stripClassFromWidgetTree(rootChild, LIQUID_GLASS_CLASS);
        }
        if (rootChild && typeof rootChild.reset_style === 'function') {
            rootChild.reset_style();
        }
        if (typeof win.reset_style === 'function') {
            win.reset_style();
        }
        if (typeof win.queue_resize === 'function') {
            win.queue_resize();
        }
        if (typeof win.queue_draw === 'function') {
            win.queue_draw();
            if (typeof GLib?.timeout_add === 'function') {
                GLib.timeout_add(GLib.PRIORITY_DEFAULT, 16, () => {
                    try {
                        if (win && !win._destroyed && win.get_realized?.()) {
                            win.queue_draw();
                        }
                    } catch (_) {}
                    return GLib.SOURCE_REMOVE;
                });
            }
        }
    } catch (_) {}
}

export function syncAllWindowsClass(enabled = liquidGlassState.value.enabled) {
    const seen = new Set();
    const visit = (win) => {
        if (!win || seen.has(win)) return;
        seen.add(win);
        applyWindowLiquidGlassClass(win, enabled);
    };

    try {
        if (Array.isArray(App?.windows)) {
            App.windows.forEach(visit);
        }
    } catch (_) {}

    try {
        if (typeof Gtk?.Window?.list_toplevels === 'function') {
            const toplevels = Gtk.Window.list_toplevels();
            if (Array.isArray(toplevels)) {
                toplevels.forEach(visit);
            }
        }
    } catch (_) {}
}

export function attachLiquidGlassWindow(win) {
    if (!win) return win;
    applyWindowLiquidGlassClass(win, liquidGlassState.value.enabled);
    if (globalThis.visualStyle?.value === 'sekaipop') {
        try {
            win.get_style_context?.()?.add_class('mode-sekaipop');
            win.get_child?.()?.get_style_context?.()?.add_class('mode-sekaipop');
        } catch (_) {}
    }
    if (typeof win.hook === 'function' && !win._liquidGlassHooked) {
        win._liquidGlassHooked = true;
        win.hook(liquidGlassState, (self) => {
            applyWindowLiquidGlassClass(self, liquidGlassState.value.enabled);
        });
    }
    return win;
}

export async function ensureLiquidGlassPluginLoaded() {
    try {
        const listOut = await execAsync(['hyprctl', 'plugin', 'list']);
        if (typeof listOut === 'string' && listOut.includes('hypr-liquidglass')) {
            return true;
        }
        const soPath = getPluginSoPath();
        if (!GLib.file_test(soPath, GLib.FileTest.EXISTS)) {
            return false;
        }
        await execAsync(['hyprctl', 'plugin', 'load', soPath]);
        return true;
    } catch (_) {
        return false;
    }
}

let _wasWinGlassActive = false;

export async function syncHyprlandLiquidGlass(state = liquidGlassState.value) {
    const s = sanitizeLiquidGlassState(state);
    try {
        if (s.enabled) {
            const ok = await ensureLiquidGlassPluginLoaded();
            if (!ok) return false;
        } else {
            const listOut = await execAsync(['hyprctl', 'plugin', 'list']).catch(() => '');
            if (!listOut || !listOut.includes('hypr-liquidglass')) {
                _wasWinGlassActive = false;
                return true;
            }
        }

        const winGlassActive = Boolean(s.enabled && s.windows);
        const batchCmds = [
            `keyword plugin:liquidglass:layers ${s.layers ? 1 : 0}`,
            `keyword plugin:liquidglass:windows ${s.windows ? 1 : 0}`,
            `keyword plugin:liquidglass:material ${s.material}`,
            `keyword plugin:liquidglass:frost ${s.frost}`,
            `keyword plugin:liquidglass:refraction ${s.refraction}`,
            `keyword plugin:liquidglass:dispersion ${s.dispersion}`,
            `keyword plugin:liquidglass:bevel ${s.bevel}`,
            `keyword plugin:liquidglass:rim ${s.rim}`,
            `keyword plugin:liquidglass:vibrancy ${s.vibrancy}`,
            `keyword plugin:liquidglass:contrast ${s.contrast}`,
            `keyword plugin:liquidglass:grain ${s.grain}`,
            `keyword plugin:liquidglass:tint_alpha ${s.tint_enabled ? s.tint_alpha : 0}`,
            `keyword plugin:liquidglass:tint_color ${String(s.tint_color || '#171F33').replace(/^#/, '')}`,
            `keyword plugin:liquidglass:enabled ${s.enabled ? 1 : 0}`,
            `keyword decoration:active_opacity ${winGlassActive ? '0.88' : '1.0'}`,
            `keyword decoration:inactive_opacity ${winGlassActive ? '0.85' : '1.0'}`,
            ...(winGlassActive ? [`keyword decoration:blur:enabled 0`] : (_wasWinGlassActive ? [`keyword decoration:blur:enabled 1`] : [])),
            `liquidglass damage`,
        ];
        _wasWinGlassActive = winGlassActive;

        await execAsync(['hyprctl', '--batch', batchCmds.join(' ; ')]);
        return true;
    } catch (_) {
        return false;
    }
}

export async function reloadCustomMaterialShader() {
    try {
        await execAsync(['hyprctl', 'liquidglass', 'reload']);
        return true;
    } catch (_) {
        return false;
    }
}

export function applyLiquidGlassPatch(patch = {}) {
    let merged = { ...liquidGlassState.value };
    if (typeof patch === 'string') {
        const cmd = patch.trim().toLowerCase();
        if (cmd === 'on' || cmd === 'enable' || cmd === 'true') {
            merged.enabled = true;
        } else if (cmd === 'off' || cmd === 'disable' || cmd === 'false') {
            merged.enabled = false;
        } else if (cmd === 'toggle') {
            merged.enabled = !merged.enabled;
        } else if (cmd === 'clear' || cmd === 'lens') {
            merged = { ...merged, ...LIQUID_GLASS_PRESETS.clear, enabled: true };
        } else if (cmd === 'frosted' || cmd === 'frost') {
            merged = { ...merged, ...LIQUID_GLASS_PRESETS.frosted, enabled: true };
        } else if (cmd === 'mineral' || cmd === 'crystal' || cmd === 'quartz') {
            merged = { ...merged, ...LIQUID_GLASS_PRESETS.mineral, enabled: true };
        } else if (cmd === 'custom' || cmd === 'shader') {
            merged = { ...merged, ...LIQUID_GLASS_PRESETS.custom, enabled: true };
        } else if (cmd === 'reload') {
            reloadCustomMaterialShader().catch(() => {});
            return liquidGlassState.value;
        }
    } else if (patch && typeof patch === 'object') {
        if (patch.preset && LIQUID_GLASS_PRESETS[patch.preset]) {
            merged = { ...merged, ...LIQUID_GLASS_PRESETS[patch.preset] };
        }
        merged = { ...merged, ...patch };
    }

    const next = sanitizeLiquidGlassState(merged);
    liquidGlassState.value = next;
    syncAllWindowsClass(next.enabled);
    saveLiquidGlassState(next);
    syncHyprlandLiquidGlass(next).catch(() => {});
    return next;
}

export function setLiquidGlass(enabled, presetName = null) {
    const patch = { enabled: Boolean(enabled) };
    if (presetName && LIQUID_GLASS_PRESETS[presetName]) {
        Object.assign(patch, LIQUID_GLASS_PRESETS[presetName]);
    }
    return applyLiquidGlassPatch(patch);
}

export function toggleLiquidGlass() {
    return setLiquidGlass(!liquidGlassState.value.enabled);
}

export function cycleLiquidGlassPreset() {
    const order = ['frosted', 'clear', 'mineral', 'custom'];
    const idx = order.indexOf(liquidGlassState.value.preset);
    const nextPreset = order[(idx + 1) % order.length];
    return applyLiquidGlassPatch({
        ...LIQUID_GLASS_PRESETS[nextPreset],
        enabled: true,
    });
}

export function setLiquidGlassParam(key, value) {
    if (!(key in DEFAULT_LIQUID_GLASS_STATE)) return liquidGlassState.value;
    const patch = { [key]: value };
    if (key === 'frost' && liquidGlassState.value.material === 0) {
        patch.preset = Number(value) <= 5 ? 'clear' : 'frosted';
    } else if (key === 'material') {
        const m = Number(value);
        patch.preset = m === 1 ? 'mineral' : (m === 2 ? 'custom' : 'frosted');
    }
    return applyLiquidGlassPatch(patch);
}

let _serviceInitialized = false;

export async function initLiquidGlassService() {
    if (_serviceInitialized) return liquidGlassState.value;
    _serviceInitialized = true;

    syncAllWindowsClass(liquidGlassState.value.enabled);

    try {
        if (typeof App?.connect === 'function') {
            App.connect('window-toggled', (_app, winName) => {
                const w = winName ? App.windows?.find(win => win.name === winName) : null;
                if (w) applyWindowLiquidGlassClass(w, liquidGlassState.value.enabled);
            });
        }
    } catch (_) {}

    // Re-sync shortly after async windows (Bar, AppDock) finish constructing
    if (typeof GLib?.timeout_add === 'function') {
        GLib.timeout_add(GLib.PRIORITY_DEFAULT, 400, () => {
            syncAllWindowsClass(liquidGlassState.value.enabled);
            return GLib.SOURCE_REMOVE;
        });
    }

    if (!GLib.file_test(getHyprLiquidGlassConfPath(), GLib.FileTest.EXISTS)) {
        saveHyprlandLiquidGlassConf(liquidGlassState.value);
    }

    // Re-enforce persisted Liquid Glass state whenever Hyprland reloads config (e.g. colors.conf)
    try {
        Hyprland?.connect?.('event', (_svc, name) => {
            if (name === 'configreloaded') {
                syncHyprlandLiquidGlass(liquidGlassState.value).catch(() => {});
            }
        });
    } catch (_) {}

    // Preload plugin if available & ALWAYS sync enabled=0/1 with Hyprland (even when disabled at boot)
    ensureLiquidGlassPluginLoaded()
        .catch(() => false)
        .finally(() => {
            syncHyprlandLiquidGlass(liquidGlassState.value).catch(() => {});
        });

    return liquidGlassState.value;
}

// Expose reactive CLI & console API (ags -r "liquidGlassSet('on')" / "liquidGlass.toggle()")
globalThis.liquidGlassState = liquidGlassState;
globalThis.liquidGlassSet = (arg) => applyLiquidGlassPatch(arg);
globalThis.liquidglassset = globalThis.liquidGlassSet;
globalThis.liquidGlass = {
    state: liquidGlassState,
    enable: (preset = null) => setLiquidGlass(true, preset),
    disable: () => setLiquidGlass(false),
    toggle: () => toggleLiquidGlass(),
    cyclePreset: () => cycleLiquidGlassPreset(),
    setPreset: (preset) => applyLiquidGlassPatch({ ...(LIQUID_GLASS_PRESETS[preset] || {}), enabled: true }),
    setParam: (key, val) => setLiquidGlassParam(key, val),
    patch: (patch) => applyLiquidGlassPatch(patch),
    sync: () => syncHyprlandLiquidGlass(liquidGlassState.value),
    reload: () => reloadCustomMaterialShader(),
};

