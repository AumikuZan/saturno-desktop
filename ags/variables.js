const { Gdk, Gtk, GLib, Gio } = imports.gi;
import App from 'resource:///com/github/Aylur/ags/app.js'
import Audio from 'resource:///com/github/Aylur/ags/service/audio.js';
import Hyprland from 'resource:///com/github/Aylur/ags/service/hyprland.js';
import Mpris from 'resource:///com/github/Aylur/ags/service/mpris.js';
import Notifications from 'resource:///com/github/Aylur/ags/service/notifications.js';
import Variable from 'resource:///com/github/Aylur/ags/variable.js';
import * as Utils from 'resource:///com/github/Aylur/ags/utils.js';
const { exec, execAsync } = Utils;
import { init as i18n_init, getString } from './i18n/i18n.js'
import { getInitialBarState, savePositions, normalizePositionPatch } from './modules/bar/positions.js';
import { ingestCarrierPayload } from './services/carrier.js';
//init i18n, Load language file
i18n_init()
Gtk.IconTheme.get_default().append_search_path(`${App.configDir}/assets/icons`);

// Global vars for external control (through keybinds)
export const showMusicControls = Variable(false, {})
export const showColorScheme = Variable(false, {})
export const editMode = Variable(false, {})
export const selectedEditBar = Variable(null, {})
export const selectedEditItem = Variable(null, {})
globalThis['editMode'] = editMode;
globalThis['selectedEditBar'] = selectedEditBar;
globalThis['selectedEditItem'] = selectedEditItem;

let _inCleanDesktop = false;
let _savedWorkspaces = [];

const _isEditGhostWorkspace = (wsName) => {
    const clean = String(wsName || '');
    return clean === 'saturno-edit' || clean.startsWith('saturno-edit-');
};

const _closeGhostWorkspaceClients = () => {
    return Hyprland.messageAsync('j/clients')
        .then((raw) => {
            let clients = [];
            try {
                clients = JSON.parse(raw || '[]');
            } catch (_) {
                clients = Array.isArray(Hyprland.clients) ? Hyprland.clients : [];
            }
            if (!Array.isArray(clients)) return;
            const ghostClients = clients.filter(c => {
                if (!c?.address) return false;
                if (!_isEditGhostWorkspace(c.workspace?.name)) return false;
                const cls = String(c.class || '');
                if (cls === 'dev.saturno.Settings') return false;
                return true;
            });
            let chain = Promise.resolve();
            for (const c of ghostClients) {
                chain = chain.then(() =>
                    Hyprland.messageAsync(`dispatch closewindow address:${c.address}`).catch(() => {})
                );
            }
            return chain;
        })
        .catch(() => {});
};

// Block stray windows from staying open on the ghost workspace during Edit Mode
Hyprland.connect('event', (_h, eventName, eventData) => {
    if (!_inCleanDesktop || eventName !== 'openwindow') return;
    // openwindow format: WINDOWADDRESS,WORKSPACENAME,WINDOWCLASS,WINDOWTITLE
    const parts = String(eventData || '').split(',');
    const rawAddr = (parts[0] || '').trim();
    const wsName = (parts[1] || '').trim();
    const winClass = (parts[2] || '').trim();
    if (!rawAddr || !_isEditGhostWorkspace(wsName)) return;
    if (winClass === 'dev.saturno.Settings') return;
    const addr = rawAddr.startsWith('0x') ? rawAddr : `0x${rawAddr}`;
    Hyprland.messageAsync(`dispatch closewindow address:${addr}`).catch(() => {});
});

const _enterCleanDesktop = () => {
    if (_inCleanDesktop) return;
    _inCleanDesktop = true;
    try {
        _sendPanelSocket({ close_dropdowns: true, keep_editor: true, desktop_widgets: 'edit_on' });
        Hyprland.messageAsync('dispatch submap saturno-edit').catch(print);
        const mons = Array.isArray(Hyprland.monitors) ? Hyprland.monitors : [];
        const valid = mons.filter(m => m?.name && Number(m.activeWorkspace?.id) > 0 && !_isEditGhostWorkspace(m.activeWorkspace?.name));
        _savedWorkspaces = valid.map(m => ({
            name: m.name,
            wsId: Number(m.activeWorkspace.id),
            focused: Boolean(m.focused),
        }));
        if (mons.length <= 1) {
            Hyprland.messageAsync('dispatch workspace name:saturno-edit').catch(print);
            return;
        }
        const focusedName = valid.find(m => m.focused)?.name || valid[0]?.name;
        let chain = Promise.resolve();
        mons.forEach((m, idx) => {
            if (!m?.name) return;
            const wsName = idx === 0 ? 'saturno-edit' : `saturno-edit-${idx}`;
            chain = chain
                .then(() => Hyprland.messageAsync(`dispatch focusmonitor ${m.name}`))
                .then(() => Hyprland.messageAsync(`dispatch workspace name:${wsName}`));
        });
        if (focusedName) {
            chain = chain.then(() => Hyprland.messageAsync(`dispatch focusmonitor ${focusedName}`));
        }
        chain.catch(print);
    } catch (e) {
        print(`[CleanDesktop] enter error: ${e}`);
    }
};

const _leaveCleanDesktop = () => {
    if (!_inCleanDesktop) return;
    _inCleanDesktop = false;
    const saved = _savedWorkspaces;
    _savedWorkspaces = [];
    try {
        _sendPanelSocket({ desktop_widgets: 'edit_off' });
        Hyprland.messageAsync('dispatch submap reset').catch(print);
        let chain = _closeGhostWorkspaceClients();
        if (!Array.isArray(saved) || saved.length === 0) {
            chain.catch(print);
            return;
        }
        if (saved.length === 1) {
            chain
                .then(() => Hyprland.messageAsync(`dispatch workspace ${saved[0].wsId}`))
                .catch(print);
            return;
        }
        const focusedName = saved.find(s => s.focused)?.name || saved[0]?.name;
        for (const s of saved) {
            chain = chain
                .then(() => Hyprland.messageAsync(`dispatch focusmonitor ${s.name}`))
                .then(() => Hyprland.messageAsync(`dispatch workspace ${s.wsId}`));
        }
        if (focusedName) {
            chain = chain.then(() => Hyprland.messageAsync(`dispatch focusmonitor ${focusedName}`));
        }
        chain.catch(print);
    } catch (e) {
        print(`[CleanDesktop] leave error: ${e}`);
    }
};

const _syncAllBarsEditState = () => {
    const groups = globalThis.panelRegistry?._panelGroups;
    if (!groups || typeof groups.values !== 'function') return;
    for (const set of groups.values()) {
        for (const bar of set) {
            bar?._cleanupDrag?.();
            bar?._syncEditClasses?.();
        }
    }
};

let _saturnoCloseIdleId = 0;
const _scheduleSaturnoEditorClose = () => {
    if (_saturnoCloseIdleId) return;
    _saturnoCloseIdleId = GLib.idle_add(GLib.PRIORITY_DEFAULT_IDLE, () => {
        _saturnoCloseIdleId = 0;
        if (!editMode.value) {
            _sendPanelSocket({ saturno_edit: 'close' });
        }
        return GLib.SOURCE_REMOVE;
    });
};

globalThis['toggleEditMode'] = () => {
    return globalThis['setEditMode'](!editMode.value);
};
globalThis['setEditMode'] = (v) => {
    const next = Boolean(v);
    editMode.value = next;
    if (next) {
        _enterCleanDesktop();
    } else {
        selectedEditBar.value = null;
        selectedEditItem.value = null;
        _leaveCleanDesktop();
        _syncAllBarsEditState();
        _scheduleSaturnoEditorClose();
    }
    return editMode.value;
};
globalThis['selectEditBar'] = (barId = null) => {
    if (!editMode.value) {
        selectedEditBar.value = null;
        selectedEditItem.value = null;
        return null;
    }
    const clean = barId ? String(barId) : null;
    selectedEditItem.value = null;
    selectedEditBar.value = clean;
    if (clean && editMode.value) {
        _sendPanelSocket({ saturno_edit: 'open', target: clean, item: null });
    }
    return clean;
};
globalThis['selectEditItem'] = (item = null) => {
    if (!editMode.value || !item || !item.barId) {
        selectedEditItem.value = null;
        return null;
    }
    const cleanItem = {
        kind: item.kind === 'app' ? 'app' : 'module',
        barId: String(item.barId),
        moduleId: item.moduleId ? String(item.moduleId) : null,
        appId: item.appId ? String(item.appId).toLowerCase() : null,
    };
    selectedEditBar.value = cleanItem.barId;
    selectedEditItem.value = cleanItem;
    _sendPanelSocket({ saturno_edit: 'open', target: cleanItem.barId, item: cleanItem });
    return cleanItem;
};
globalThis['moveEditModule'] = (moduleId, fromBarId, toBarId, slot = 'center') => {
    const ok = Boolean(globalThis.panelRegistry?.moveModule?.(moduleId, fromBarId, toBarId, slot));
    if (ok && editMode.value && selectedEditItem.value?.kind === 'module' && selectedEditItem.value?.moduleId === moduleId) {
        selectedEditBar.value = String(toBarId);
        selectedEditItem.value = { ...selectedEditItem.value, barId: String(toBarId) };
    }
    return ok;
};
globalThis['setModuleSlot'] = (barId, moduleId, slot = 'center') => {
    return Boolean(globalThis.panelRegistry?.setModuleSlot?.(barId, moduleId, slot));
};
globalThis['setModuleConfig'] = (barId, moduleId, patch = {}) => {
    return Boolean(globalThis.panelRegistry?.setModuleConfig?.(barId, moduleId, patch));
};
globalThis['nudgeModuleOrder'] = (barId, moduleId, delta = 1) => {
    return Boolean(globalThis.panelRegistry?.nudgeModuleOrder?.(barId, moduleId, delta));
};
globalThis['moveEditApp'] = (appId, fromBarId, toBarId, targetIndex = -1) => {
    const cleanApp = String(appId || '').toLowerCase();
    const ok = Boolean(globalThis.panelRegistry?.transferApp?.(cleanApp, fromBarId, toBarId, targetIndex));
    if (ok && editMode.value && selectedEditItem.value?.kind === 'app' && selectedEditItem.value?.appId === cleanApp) {
        selectedEditBar.value = String(toBarId);
        selectedEditItem.value = {
            ...selectedEditItem.value,
            barId: String(toBarId),
            moduleId: 'dockapps',
        };
    }
    return ok;
};
globalThis['nudgeAppOrder'] = (barId, appId, delta = 1) => {
    return Boolean(globalThis.panelRegistry?.nudgeAppOrder?.(barId, appId, delta));
};
globalThis['addBar'] = (opts = {}) => {
    return globalThis.panelRegistry?.addBar?.(opts);
};
globalThis['removeBar'] = (id) => {
    return Boolean(globalThis.panelRegistry?.removeBar?.(id));
};
globalThis['getBarIds'] = () => {
    return globalThis.panelRegistry?.getBarIds?.() || ['bar', 'dock'];
};
globalThis['addBarModule'] = (barId, moduleId, slot = 'center') => {
    return Boolean(globalThis.panelRegistry?.addModule?.(barId, moduleId, slot));
};
globalThis['removeBarModule'] = (barId, moduleId) => {
    return Boolean(globalThis.panelRegistry?.removeModule?.(barId, moduleId));
};
globalThis['pinBarApp'] = (barId, appId) => {
    return Boolean(globalThis.panelRegistry?.pinApp?.(barId, appId));
};
globalThis['unpinBarApp'] = (barId, appId) => {
    return Boolean(globalThis.panelRegistry?.unpinApp?.(barId, appId));
};
globalThis['toggleCarrierMenu'] = (barId = 'bar') => {
    return _sendPanelSocket({ carrier: 'toggle', bar_id: String(barId || 'bar') });
};
globalThis['openCarrierMenu'] = (barId = 'bar') => {
    return _sendPanelSocket({ carrier: 'open', bar_id: String(barId || 'bar') });
};
globalThis['closeCarrierMenu'] = () => {
    return _sendPanelSocket({ carrier: 'close' });
};
globalThis['toggleStartMenu'] = (barId = null) => {
    const payload = { start_menu: 'toggle' };
    if (barId) payload.bar_id = String(barId);
    return _sendPanelSocket(payload);
};
globalThis['openStartMenu'] = (barId = null) => {
    const payload = { start_menu: 'open' };
    if (barId) payload.bar_id = String(barId);
    return _sendPanelSocket(payload);
};
globalThis['closeStartMenu'] = () => {
    return _sendPanelSocket({ start_menu: 'close' });
};
globalThis['ingestCarrierDrop'] = (payload = {}) => {
    return Boolean(ingestCarrierPayload(payload));
};
// Estado único: pos = left|right|top|bottom, align = start|center|end,
// fill = fondo a todo el borde o compacto, gap = px entre la barra y el borde
export const barState = Variable(getInitialBarState());
globalThis['bar'] = barState;
globalThis['barSet'] = (patch, target = 'bar') => {
    const id = patch?.id || (typeof target === 'string' ? target : 'bar');
    const patchObj = normalizePositionPatch(patch);

    if (globalThis.panelRegistry) {
        return globalThis.panelRegistry.set(id, patchObj);
    }

    if (id === 'dock') {
        if (typeof globalThis.dockSet === 'function') return globalThis.dockSet(patchObj);
        savePositions('dock', patchObj);
        return patchObj;
    }

    barState.value = { ...barState.value, ...patchObj };
    savePositions('bar', barState.value);
    return barState.value;
};
globalThis['barset'] = globalThis['barSet'];
globalThis['getPanelStates'] = () => {
    if (globalThis.panelRegistry) return globalThis.panelRegistry.getAllStates();
    return {
        bar: barState.value,
        dock: globalThis.dock?.value || {},
    };
};

globalThis['barPos'] = {
    get value() { return barState.value.pos; },
    set value(v) { globalThis['barSet']({ pos: v }); }
};
globalThis['barpos'] = globalThis['barPos'];

globalThis['barAlign'] = {
    get value() { return barState.value.align; },
    set value(v) { globalThis['barSet']({ align: v }); }
};
globalThis['baralign'] = globalThis['barAlign'];

globalThis['barGap'] = {
    get value() { return barState.value.gap; },
    set value(v) { globalThis['barSet']({ gap: v }); }
};
globalThis['bargap'] = globalThis['barGap'];

globalThis['barFill'] = {
    get value() { return barState.value.fill; },
    set value(v) { globalThis['barSet']({ fill: v }); }
};
globalThis['barfill'] = globalThis['barFill'];
globalThis['openMusicControls'] = showMusicControls;
globalThis['openColorScheme'] = showColorScheme;
globalThis['mpris'] = Mpris;
const NOTIF_CACHE_DIR = `${GLib.get_user_cache_dir()}/ags/user`;
const NOTIF_CACHE_FILE = `${NOTIF_CACHE_DIR}/turing_notifications.json`;
const PANEL_SOCK_PATH = `${GLib.get_user_runtime_dir()}/saturno-panel.sock`;
const _panelEncoder = new TextEncoder();

const _extractNotifImage = (n) => {
    let img = '';
    try {
        img = n.hints?.image_path?.deepUnpack?.() || n.hints?.['image-path']?.deepUnpack?.() || n.image || '';
    } catch (_) {
        img = n.image || '';
    }
    if (typeof img !== 'string') img = String(img || '');
    if (img.startsWith('file://')) img = img.slice(7);
    return img;
};

const _serializeNotifications = () => JSON.stringify({
    dnd: Boolean(Notifications.dnd),
    volume: typeof Audio.speaker?.volume === 'number'
        ? Math.max(0, Math.min(100, Math.round(Audio.speaker.volume * 100)))
        : null,
    items: (Notifications.notifications || []).filter(Boolean).slice(-25).reverse().map((n) => ({
        id: n.id,
        appName: n.appName || n.app_name || n.appEntry || n.app_entry || '',
        appEntry: n.appEntry || n.app_entry || '',
        appIcon: n.appIcon || n.app_icon || '',
        image: _extractNotifImage(n),
        summary: n.summary || '',
        body: n.body || '',
        urgency: n.urgency || 'normal',
        time: Number(n.time || 0),
        actions: Array.isArray(n.actions)
            ? n.actions
                .map((a) => ({ id: String(a?.id ?? ''), label: String(a?.label ?? a?.id ?? '') }))
                .filter((a) => a.id || a.label)
            : [],
    })),
});

let _flushTimerId = 0;
const flushNotificationsCache = () => {
    if (_flushTimerId) return;
    _flushTimerId = GLib.idle_add(GLib.PRIORITY_DEFAULT_IDLE, () => {
        _flushTimerId = 0;
        try {
            GLib.mkdir_with_parents(NOTIF_CACHE_DIR, 0o755);
            const payload = _serializeNotifications();
            const tmpPath = `${NOTIF_CACHE_FILE}.tmp`;
            GLib.file_set_contents(tmpPath, payload);
            Gio.File.new_for_path(tmpPath).move(
                Gio.File.new_for_path(NOTIF_CACHE_FILE),
                Gio.FileCopyFlags.OVERWRITE,
                null,
                null,
            );
        } catch (_) {}
        return GLib.SOURCE_REMOVE;
    });
};

for (const sig of ['changed', 'notified', 'dismissed', 'closed']) {
    try {
        Notifications.connect(sig, flushNotificationsCache);
    } catch (_) {}
}
let _volFlushTimerId = 0;
try {
    Audio.connect('speaker-changed', () => {
        if (_volFlushTimerId) GLib.source_remove(_volFlushTimerId);
        _volFlushTimerId = GLib.timeout_add(GLib.PRIORITY_DEFAULT_IDLE, 150, () => {
            _volFlushTimerId = 0;
            flushNotificationsCache();
            return GLib.SOURCE_REMOVE;
        });
    });
} catch (_) {}
flushNotificationsCache();

const _sendPanelSocket = (payloadObj) => {
    try {
        if (!GLib.file_test(PANEL_SOCK_PATH, GLib.FileTest.EXISTS)) return false;
        const client = new Gio.SocketClient();
        client.set_timeout(1);
        const conn = client.connect(Gio.UnixSocketAddress.new(PANEL_SOCK_PATH), null);
        try {
            const out = conn.get_output_stream();
            const msg = `${JSON.stringify(payloadObj)}\n`;
            out.write_all(_panelEncoder.encode(msg), null);
            out.flush(null);
            const din = Gio.DataInputStream.new(conn.get_input_stream());
            const res = din.read_line_utf8(null);
            const reply = Array.isArray(res) ? res[0] : res;
            return String(reply || '').trim() === 'ok';
        } finally {
            try {
                conn.close(null);
            } catch (_) {}
        }
    } catch (_) {
        return false;
    }
};

globalThis['focusSaturnoEditor'] = (target = 'bar') => globalThis['selectEditBar'](target);

editMode.connect('changed', () => {
    selectedEditBar.value = null;
    selectedEditItem.value = null;
    if (editMode.value) {
        _enterCleanDesktop();
    } else {
        _leaveCleanDesktop();
        _syncAllBarsEditState();
        _scheduleSaturnoEditorClose();
    }
});

globalThis['toggleControlCenter'] = (tab = null, monitorName = null) => {
    if (_sendPanelSocket({ toggle: true, tab, monitor: monitorName })) {
        return true;
    }
    const extraArgs = [];
    if (tab) extraArgs.push('--tab', String(tab));
    if (monitorName) extraArgs.push('--monitor', String(monitorName));
    execAsync([
        'bash',
        '-c',
        '"/home/tur/.local/bin/saturno-settings" --panel --toggle "$@" >/dev/null 2>&1 &',
        '_',
        ...extraArgs,
    ]).catch(print);
    return false;
};

globalThis['turingNotifications'] = {
    list: () => _serializeNotifications(),
    dismiss: (id) => {
        const n = Notifications.getNotification?.(id) || Notifications.notifications?.find(x => x?.id === id);
        if (n) n.close();
        flushNotificationsCache();
        return true;
    },
    invoke: (id, actionId) => {
        const n = Notifications.getNotification?.(id) || Notifications.notifications?.find(x => x?.id === id);
        if (n && typeof n.invoke === 'function') {
            n.invoke(String(actionId));
            return true;
        }
        return false;
    },
    clear: () => {
        Notifications.clear?.();
        flushNotificationsCache();
        return true;
    },
    setDnd: (val) => {
        Notifications.dnd = Boolean(val);
        flushNotificationsCache();
        return Boolean(Notifications.dnd);
    },
    toggleDnd: () => {
        Notifications.dnd = !Boolean(Notifications.dnd);
        flushNotificationsCache();
        return Boolean(Notifications.dnd);
    },
};
globalThis['getString'] = getString
// load monitor shell modes from userOptions
const initialMonitorShellModes = () => {
    const numberOfMonitors = Gdk.Display.get_default()?.get_n_monitors() || 1;
    const monitorBarConfigs = [];
    for (let i = 0; i < numberOfMonitors; i++) {
        if (userOptions.bar.modes[i]) {
            monitorBarConfigs.push(userOptions.bar.modes[i])
        } else {
            monitorBarConfigs.push('normal')
        }
    }
    return monitorBarConfigs;

}
export const currentShellMode = Variable(initialMonitorShellModes(), {}) // normal, focus

// Mode switching
const updateMonitorShellMode = (monitorShellModes, monitor, mode) => {
    const newValue = [...monitorShellModes.value];
    newValue[monitor] = mode;
    monitorShellModes.value = newValue;
}
globalThis['currentMode'] = currentShellMode;
globalThis['cycleMode'] = () => {
    const monitor = Hyprland.active.monitor.id || 0;

    if (currentShellMode.value[monitor] === 'normal') {
        updateMonitorShellMode(currentShellMode, monitor, 'focus')
    }
    else if (currentShellMode.value[monitor] === 'focus') {
        updateMonitorShellMode(currentShellMode, monitor, 'nothing')
    }
    else {
        updateMonitorShellMode(currentShellMode, monitor, 'normal')
    }
}

// Window controls
const range = (length, start = 1) => Array.from({ length }, (_, i) => i + start);
globalThis['toggleWindowOnAllMonitors'] = (name) => {
    range(Gdk.Display.get_default()?.get_n_monitors() || 1, 0).forEach(id => {
        App.toggleWindow(`${name}${id}`);
    });
}
globalThis['closeWindowOnAllMonitors'] = (name) => {
    range(Gdk.Display.get_default()?.get_n_monitors() || 1, 0).forEach(id => {
        App.closeWindow(`${name}${id}`);
    });
}
globalThis['openWindowOnAllMonitors'] = (name) => {
    range(Gdk.Display.get_default()?.get_n_monitors() || 1, 0).forEach(id => {
        App.openWindow(`${name}${id}`);
    });
}

globalThis['closeEverything'] = () => {
    const numMonitors = Gdk.Display.get_default()?.get_n_monitors() || 1;
    for (let i = 0; i < numMonitors; i++) {
        App.closeWindow(`cheatsheet${i}`);
        App.closeWindow(`session${i}`);
    }
    App.closeWindow('sideleft');
    App.closeWindow('sideright');
    App.closeWindow('overview');
};

// ==============================================================================
// Visual Style Mode (Turing Default, SekaiPop & Community Theme Packs)
// ==============================================================================
const VISUAL_STYLE_PATH = `${GLib.get_user_state_dir()}/ags/user/visual_style.json`;
const MATERIAL_SCSS_FILE = `${GLib.get_user_state_dir()}/ags/scss/_material.scss`;
const THEME_PACKS_DIR = `${GLib.get_home_dir()}/.local/share/turing/themes`;
const SEKAIPOP_CLASS = 'mode-sekaipop';
const PACK_ID_RE = /^[a-z0-9][a-z0-9_-]{1,39}$/;
const MAX_PACK_CSS_BYTES = 512 * 1024;
let _themePackProvider = null;
let _activeModeClasses = new Set([SEKAIPOP_CLASS]);

function _sanitizeStyleId(rawStyle) {
    const clean = String(rawStyle || 'default').trim().toLowerCase();
    if (clean === 'default' || clean === 'sekaipop') return clean;
    if (PACK_ID_RE.test(clean) && GLib.file_test(`${THEME_PACKS_DIR}/${clean}/manifest.json`, GLib.FileTest.EXISTS)) {
        return clean;
    }
    return 'default';
}

function _readMaterialTokens() {
    const tokens = {};
    try {
        if (!GLib.file_test(MATERIAL_SCSS_FILE, GLib.FileTest.EXISTS)) return tokens;
        const [ok, bytes] = GLib.file_get_contents(MATERIAL_SCSS_FILE);
        if (!ok || !bytes) return tokens;
        const txt = new TextDecoder('utf-8').decode(bytes);
        const re = /^\s*\$([A-Za-z0-9_]+)\s*:\s*([^;\s]+)\s*;/gm;
        let m;
        while ((m = re.exec(txt)) !== null) {
            tokens[m[1]] = m[2];
        }
    } catch (_) {}
    return tokens;
}

function _renderThemePackCss(styleId) {
    if (!styleId || styleId === 'default' || styleId === 'sekaipop') return '';
    const packDir = `${THEME_PACKS_DIR}/${styleId}`;
    let cssRel = 'ags.css';
    try {
        const [ok, mBytes] = GLib.file_get_contents(`${packDir}/manifest.json`);
        if (ok && mBytes) {
            const manifest = JSON.parse(new TextDecoder('utf-8').decode(mBytes));
            if (typeof manifest?.ags_css === 'string' && manifest.ags_css.endsWith('.css') && !manifest.ags_css.includes('..')) {
                cssRel = manifest.ags_css;
            }
        }
    } catch (_) {}
    const cssPath = `${packDir}/${cssRel}`;
    if (!GLib.file_test(cssPath, GLib.FileTest.EXISTS)) return '';
    try {
        const gFile = Gio.File.new_for_path(cssPath);
        const info = gFile.query_info('standard::size', Gio.FileQueryInfoFlags.NONE, null);
        if (info.get_size() > MAX_PACK_CSS_BYTES) return '';
        const [ok, bytes] = GLib.file_get_contents(cssPath);
        if (!ok || !bytes) return '';
        const raw = new TextDecoder('utf-8').decode(bytes);
        const tokens = _readMaterialTokens();
        return raw.replace(/\{\{\s*\$?([A-Za-z0-9_]+)\s*\}\}/g, (orig, key) => (
            Object.prototype.hasOwnProperty.call(tokens, key) ? tokens[key] : orig
        ));
    } catch (_) {
        return '';
    }
}

function _syncThemePackCssProvider(styleId) {
    try {
        const screen = Gdk.Screen.get_default();
        if (!screen) return;
        if (!_themePackProvider) {
            _themePackProvider = new Gtk.CssProvider();
            Gtk.StyleContext.add_provider_for_screen(
                screen,
                _themePackProvider,
                Gtk.STYLE_PROVIDER_PRIORITY_USER + 1
            );
        }
        const css = _renderThemePackCss(styleId);
        _themePackProvider.load_from_data(css);
    } catch (e) {
        print(`[ThemePack] CSS inject failed: ${e}`);
    }
}

function _readVisualStyleFromDisk() {
    try {
        if (!GLib.file_test(VISUAL_STYLE_PATH, GLib.FileTest.EXISTS)) {
            return 'default';
        }
        const [ok, bytes] = GLib.file_get_contents(VISUAL_STYLE_PATH);
        if (!ok || !bytes) return 'default';
        const raw = new TextDecoder('utf-8').decode(bytes).trim();
        if (!raw) return 'default';
        const parsed = JSON.parse(raw);
        return _sanitizeStyleId(parsed?.style);
    } catch (_) {
        return 'default';
    }
}

export const visualStyle = Variable(_readVisualStyleFromDisk(), {});
globalThis['visualStyle'] = visualStyle;

function _applyWindowVisualStyleClass(win, styleId) {
    if (!win) return;
    const nextClass = (styleId && styleId !== 'default') ? `mode-${styleId}` : null;
    try {
        const sc = win.get_style_context?.();
        if (sc) {
            for (const oldCls of _activeModeClasses) {
                if (oldCls !== nextClass) sc.remove_class(oldCls);
            }
            if (nextClass) sc.add_class(nextClass);
        }
        const child = win.get_child?.();
        const csc = child?.get_style_context?.();
        if (csc) {
            for (const oldCls of _activeModeClasses) {
                if (oldCls !== nextClass) csc.remove_class(oldCls);
            }
            if (nextClass) csc.add_class(nextClass);
        }
        child?.reset_style?.();
        win.reset_style?.();
        win.queue_resize?.();
        win.queue_draw?.();
    } catch (_) {}
}

export function syncAllWindowsVisualStyle(style = visualStyle.value) {
    const clean = _sanitizeStyleId(style);
    _syncThemePackCssProvider(clean);
    if (clean !== 'default') _activeModeClasses.add(`mode-${clean}`);
    const seen = new Set();
    const visit = (win) => {
        if (!win || seen.has(win)) return;
        seen.add(win);
        _applyWindowVisualStyleClass(win, clean);
    };
    try {
        if (Array.isArray(App?.windows)) App.windows.forEach(visit);
    } catch (_) {}
    try {
        if (typeof Gtk?.Window?.list_toplevels === 'function') {
            Gtk.Window.list_toplevels().forEach(visit);
        }
    } catch (_) {}
    _activeModeClasses = clean !== 'default' ? new Set([`mode-${clean}`]) : new Set([SEKAIPOP_CLASS]);
}

globalThis['setVisualStyle'] = (style) => {
    const normalized = _sanitizeStyleId(style);
    visualStyle.value = normalized;
    syncAllWindowsVisualStyle(normalized);
    return normalized;
};

let _visualStyleMonitor = null;
let _materialMonitor = null;
try {
    GLib.mkdir_with_parents(`${GLib.get_user_state_dir()}/ags/user`, 0o755);
    const vFile = Gio.File.new_for_path(VISUAL_STYLE_PATH);
    _visualStyleMonitor = vFile.monitor_file(Gio.FileMonitorFlags.NONE, null);
    _visualStyleMonitor.connect('changed', (_mon, _f, _o, eventType) => {
        if (
            eventType === Gio.FileMonitorEvent.CHANGES_DONE_HINT ||
            eventType === Gio.FileMonitorEvent.CREATED ||
            eventType === Gio.FileMonitorEvent.DELETED ||
            eventType === Gio.FileMonitorEvent.MOVED_IN
        ) {
            const next = _readVisualStyleFromDisk();
            visualStyle.value = next;
            syncAllWindowsVisualStyle(next);
        }
    });
    const mFile = Gio.File.new_for_path(MATERIAL_SCSS_FILE);
    _materialMonitor = mFile.monitor_file(Gio.FileMonitorFlags.NONE, null);
    _materialMonitor.connect('changed', (_mon, _f, _o, eventType) => {
        if (eventType === Gio.FileMonitorEvent.CHANGES_DONE_HINT && visualStyle.value !== 'default' && visualStyle.value !== 'sekaipop') {
            _syncThemePackCssProvider(visualStyle.value);
        }
    });
} catch (e) {
    print(`[VisualStyle] monitor init failed: ${e}`);
}

App.connect('window-toggled', () => {
    syncAllWindowsVisualStyle(visualStyle.value);
});
GLib.timeout_add(GLib.PRIORITY_DEFAULT, 300, () => {
    syncAllWindowsVisualStyle(visualStyle.value);
    return GLib.SOURCE_REMOVE;
});
GLib.timeout_add(GLib.PRIORITY_DEFAULT, 1200, () => {
    syncAllWindowsVisualStyle(visualStyle.value);
    if (visualStyle.value === 'sekaipop') {
        Hyprland.messageAsync(
            '[[BATCH]]keyword general:border_size 3;keyword decoration:rounding 16;keyword decoration:shadow:enabled true;keyword decoration:shadow:range 1;keyword decoration:shadow:render_power 1;keyword decoration:shadow:offset 0 5;keyword decoration:shadow:color rgba(121218ee)'
        ).catch(() => {});
    }
    return GLib.SOURCE_REMOVE;
});
