const { Gio, GLib, Gtk } = imports.gi;
import GtkSource from "gi://GtkSource?version=3.0";
import App from 'resource:///com/github/Aylur/ags/app.js';
import * as Utils from 'resource:///com/github/Aylur/ags/utils.js';
import { darkMode } from './modules/.miscutils/system.js';
import userOptions from './modules/.configuration/user_options.js';

const CUSTOM_SOURCEVIEW_SCHEME_PATH = `${App.configDir}/assets/themes/sourceviewtheme${darkMode.value ? '' : '-light'}.xml`;

export const COMPILED_STYLE_DIR = `${GLib.get_user_cache_dir()}/ags/user/generated`;

function loadSourceViewColorScheme(filePath) {
    // Read the XML file content
    const file = Gio.File.new_for_path(filePath);
    const [success, contents] = file.load_contents(null);

    if (!success) {
        logError('Failed to load the XML file.');
        return;
    }

    // Parse the XML content and set the Style Scheme
    const schemeManager = GtkSource.StyleSchemeManager.get_default();
    schemeManager.append_search_path(file.get_parent().get_path());
}

export function refreshAllWidgetStyles() {
    const visit = (w) => {
        if (!w) return;
        try {
            if (typeof w.reset_style === 'function') w.reset_style();
            if (typeof w.get_layout === 'function') {
                const layout = w.get_layout();
                if (layout && typeof layout.context_changed === 'function') {
                    layout.context_changed();
                }
            }
            if (typeof w.queue_resize === 'function') w.queue_resize();
            if (typeof w.get_children === 'function') {
                w.get_children().forEach(visit);
            } else if (typeof w.get_child === 'function') {
                const ch = w.get_child();
                if (ch) visit(ch);
            }
        } catch (_) {}
    };
    try {
        if (typeof Gtk?.Window?.list_toplevels === 'function') {
            Gtk.Window.list_toplevels().forEach((win) => {
                visit(win);
                try { win.check_resize?.(); } catch (_) {}
            });
        }
    } catch (_) {}
}

const _textDecoder = new TextDecoder('utf-8');

function writeFileIfChanged(content, filePath) {
    try {
        if (GLib.file_test(filePath, GLib.FileTest.EXISTS)) {
            const [ok, bytes] = GLib.file_get_contents(filePath);
            if (ok && bytes && _textDecoder.decode(bytes) === content) {
                return false;
            }
        }
    } catch (_) {}
    Utils.writeFileSync(content, filePath);
    return true;
}

/**
 * Fast synchronous stylesheet initialization (<15ms).
 * Ensures style.css exists from precompiled fallback cache without blocking Dart Sass invocations.
 */
export function setupStylesSync() {
    const stateDir = `${GLib.get_user_state_dir()}/ags/scss`;
    GLib.mkdir_with_parents(stateDir, 0o755);

    // Populate fallback material if missing or empty
    const materialFile = `${stateDir}/_material.scss`;
    if (!GLib.file_test(materialFile, GLib.FileTest.EXISTS)) {
        Utils.exec(`cp "${App.configDir}/scss/fallback/_material.scss" "${materialFile}"`);
    }

    // Ensure COMPILED_STYLE_DIR exists and has precompiled CSS from fallback
    GLib.mkdir_with_parents(COMPILED_STYLE_DIR, 0o755);
    const masterStyleFile = `${COMPILED_STYLE_DIR}/style.css`;
    if (!GLib.file_test(masterStyleFile, GLib.FileTest.EXISTS)) {
        Utils.exec(['cp', '-r', `${App.configDir}/scss/fallback/.`, `${COMPILED_STYLE_DIR}/`]);
    }

    // Generate overrides without bumping mtime when unchanged
    const lightdark = darkMode.value ? "dark" : "light";
    writeFileIfChanged(
        `
@mixin symbolic-icon {
    -gtk-icon-theme: '${userOptions.icons.symbolicIconTheme[lightdark]}';
}
`,
        `${stateDir}/_lib_mixins_overrides.scss`);

    try {
        loadSourceViewColorScheme(CUSTOM_SOURCEVIEW_SCHEME_PATH);
    } catch (e) {
        console.error(e);
    }

    try {
        App.applyCss(`${COMPILED_STYLE_DIR}/style.css`);
    } catch (_) {}
}

let _styleCompileRunning = false;
let _styleCompilePending = false;
let _styleCompileResetPending = false;

/**
 * Asynchronous Sass compilation and stylesheet live reload.
 * Coalesces overlapping requests so rapid wallpaper changes always finish on the latest palette.
 */
export async function compileAndApplyStylesAsync(resetMusic = false) {
    if (_styleCompileRunning) {
        _styleCompilePending = true;
        if (resetMusic) _styleCompileResetPending = true;
        return;
    }

    _styleCompileRunning = true;
    let nextReset = resetMusic;
    try {
        while (true) {
            _styleCompilePending = false;
            _styleCompileResetPending = false;

            const stateDir = `${GLib.get_user_state_dir()}/ags/scss`;
            if (nextReset) {
                try {
                    writeFileIfChanged("/* empty */\n", `${stateDir}/_musicwal.scss`);
                    writeFileIfChanged("/* empty */\n", `${stateDir}/_musicmaterial.scss`);
                } catch (e) {
                    console.error(e);
                }
            }

            let cacheHit = false;
            try {
                const stdout = (await Utils.execAsync([
                    'python3',
                    `${App.configDir}/scripts/compile_css.py`,
                    COMPILED_STYLE_DIR
                ])) || '';
                if (stdout.includes('Cache up-to-date')) {
                    console.log('[LOG] Styles cached (up-to-date)');
                    cacheHit = true;
                }
            } catch (err) {
                console.error('[WARN] Async Sass compilation failed, using fallback styles:', err);
                Utils.exec(['cp', '-r', `${App.configDir}/scss/fallback/.`, `${COMPILED_STYLE_DIR}/`]);
            }

            if (!cacheHit) {
                App.resetCss();
                App.applyCss(`${COMPILED_STYLE_DIR}/style.css`);
                refreshAllWidgetStyles();
                GLib.timeout_add(GLib.PRIORITY_DEFAULT, 120, () => {
                    refreshAllWidgetStyles();
                    return GLib.SOURCE_REMOVE;
                });
                console.log('[LOG] Styles loaded');
            }

            if (!_styleCompilePending) break;
            nextReset = _styleCompileResetPending;
        }
    } finally {
        _styleCompileRunning = false;
    }
}

// Global hooks for backward compatibility (e.g. applycolor.sh)
globalThis['setupStylesSync'] = setupStylesSync;
globalThis['compileAndApplyStylesAsync'] = compileAndApplyStylesAsync;
globalThis['refreshAllWidgetStyles'] = refreshAllWidgetStyles;
globalThis['handleStyles'] = (resetMusic) => compileAndApplyStylesAsync(resetMusic);
