const { GLib } = imports.gi;
import App from 'resource:///com/github/Aylur/ags/app.js';
import * as Utils from 'resource:///com/github/Aylur/ags/utils.js';

const VALID_SLOTS = ['start', 'center', 'end'];

const DEFAULT_BAR_MODULES = [
    { id: 'windowtitle', slot: 'start' },
    { id: 'workspaces', slot: 'center' },
    { id: 'system', slot: 'center' },
    { id: 'indicators', slot: 'end' },
];

const DEFAULT_DOCK_MODULES = [
    { id: 'dockapps', slot: 'center' },
    { id: 'carrier', slot: 'center' },
];

export function normalizeModulesList(list, fallback = []) {
    const src = Array.isArray(list) ? list : fallback;
    const seen = new Set();
    const out = [];
    for (const item of src) {
        if (!item) continue;
        const id = typeof item === 'string' ? item : String(item.id || '').trim();
        if (!id || seen.has(id)) continue;
        seen.add(id);
        const slot = (typeof item === 'object' && VALID_SLOTS.includes(item.slot)) ? item.slot : 'center';
        if (typeof item === 'object') {
            out.push({ ...item, id, slot });
        } else {
            out.push({ id, slot });
        }
    }
    return out;
}

const DEFAULT_BAR = {
    pos: 'top',
    align: 'center',
    fill: true,
    gap: 0,
    thickness: 44,
    pinned: [],
    modules: DEFAULT_BAR_MODULES,
};
const DEFAULT_DOCK = {
    pos: 'bottom',
    align: 'center',
    fill: true,
    gap: 8,
    thickness: 54,
    pinned: ['firefox', 'code', 'kitty', 'dolphin'],
    modules: DEFAULT_DOCK_MODULES,
};

export const getConfigDir = () => {
    if (App?.configDir) return App.configDir;
    return `${GLib.get_user_config_dir()}/ags`;
};

export const getConfigFile = () => {
    return `${getConfigDir()}/positions.json`;
};

export const getStateDir = () => {
    return `${GLib.get_user_state_dir()}/ags/user`;
};

export const getStateFile = () => {
    return `${getStateDir()}/positions.json`;
};

const getUserOptions = () => {
    try {
        if (typeof userOptions !== 'undefined') return userOptions;
        if (typeof globalThis.userOptions !== 'undefined') return globalThis.userOptions;
    } catch (_) {}
    return {};
};

function readJsonFile(filePath) {
    try {
        let content = null;
        try {
            content = Utils.readFile(filePath);
        } catch (_) {}

        if (!content || content.trim().length === 0) {
            try {
                const [ok, bytes] = GLib.file_get_contents(filePath);
                if (ok && bytes) {
                    content = new TextDecoder('utf-8').decode(bytes);
                }
            } catch (_) {}
        }

        if (content && content.trim().length > 0) {
            const parsed = JSON.parse(content);
            if (parsed && typeof parsed === 'object') {
                return parsed;
            }
        }
    } catch (_) {
        // Ignorar si el archivo no existe o el JSON es inválido
    }
    return null;
}

function writeJsonFile(filePath, data) {
    const jsonStr = JSON.stringify(data, null, 2);
    try {
        GLib.file_set_contents(filePath, jsonStr);
        return true;
    } catch (_) {
        try {
            Utils.writeFileSync(jsonStr, filePath);
            return true;
        } catch (_) {
            return false;
        }
    }
}

export function loadPositions() {
    // 1. Intentar cargar desde el archivo principal en ~/.config/ags/positions.json
    const fromConfig = readJsonFile(getConfigFile());
    if (fromConfig && typeof fromConfig === 'object') {
        return fromConfig;
    }

    // 2. Intentar cargar desde ~/.local/state/ags/user/positions.json
    const fromState = readJsonFile(getStateFile());
    if (fromState && typeof fromState === 'object') {
        return fromState;
    }

    return {};
}

export function normalizePositionPatch(patch) {
    if (typeof patch === 'string') {
        return { pos: patch.toLowerCase() };
    }
    if (!patch || typeof patch !== 'object') {
        return {};
    }
    const clean = { ...patch };
    if (typeof clean.pos === 'string') {
        clean.pos = clean.pos.toLowerCase();
    }
    if (typeof clean.align === 'string') {
        clean.align = clean.align.toLowerCase();
    }
    if (clean.thickness !== undefined) {
        const num = Math.round(Number(clean.thickness));
        if (!isNaN(num)) {
            clean.thickness = Math.max(24, Math.min(120, num));
        } else {
            delete clean.thickness;
        }
    }
    if (clean.gap !== undefined) {
        const num = Math.round(Number(clean.gap));
        if (!isNaN(num)) {
            clean.gap = Math.max(0, Math.min(64, num));
        } else {
            delete clean.gap;
        }
    }
    if (clean.fill !== undefined) {
        clean.fill = Boolean(clean.fill);
    }
    if (clean.pinned !== undefined) {
        if (Array.isArray(clean.pinned)) {
            clean.pinned = clean.pinned.filter(x => typeof x === 'string');
        } else {
            delete clean.pinned;
        }
    }
    if (clean.modules !== undefined) {
        if (Array.isArray(clean.modules)) {
            clean.modules = normalizeModulesList(clean.modules);
        } else {
            delete clean.modules;
        }
    }
    if (clean.layout !== undefined) {
        delete clean.layout;
    }
    return clean;
}

export function sortBarIds(ids) {
    const orderKey = (id) => {
        if (id === 'bar') return [0, 0];
        if (id === 'dock') return [0, 1];
        const m = /^bar(\d+)$/.exec(String(id || ''));
        if (m) return [1, Number(m[1])];
        return [2, String(id || '')];
    };
    return [...ids].sort((a, b) => {
        const ka = orderKey(a);
        const kb = orderKey(b);
        if (ka[0] !== kb[0]) return ka[0] - kb[0];
        if (ka[1] < kb[1]) return -1;
        if (ka[1] > kb[1]) return 1;
        return 0;
    });
}

export function isBarKey(key) {
    return key === 'bar' || key === 'dock' || /^bar\d+$/.test(String(key || ''));
}

export function getConfiguredBarIds() {
    const saved = loadPositions();
    const hasFile = saved && typeof saved === 'object' && Object.keys(saved).length > 0;
    const ids = new Set(['bar']);
    if (!hasFile) {
        ids.add('dock');
    } else {
        for (const k of Object.keys(saved)) {
            if (isBarKey(k)) ids.add(k);
        }
    }
    return sortBarIds(Array.from(ids));
}

export function getExtraBarIds() {
    return getConfiguredBarIds().filter(id => id !== 'bar' && id !== 'dock');
}

export function getNextBarId() {
    const used = new Set(getConfiguredBarIds());
    let n = 3;
    while (used.has(`bar${n}`)) n++;
    return `bar${n}`;
}

export function getDefaultExtraBarState() {
    return {
        pos: 'bottom',
        align: 'center',
        fill: false,
        gap: 8,
        thickness: 44,
        pinned: [],
        modules: [],
    };
}

export function getInitialExtraBarState(id) {
    const saved = loadPositions();
    const defaults = getDefaultExtraBarState();
    const merged = {
        ...defaults,
        ...(saved?.[id] || {}),
    };
    merged.modules = normalizeModulesList(merged.modules, []);
    return merged;
}

export function removePositionKey(key) {
    if (!key || key === 'bar') return false;
    try {
        const current = loadPositions();
        if (!(key in current)) return true;
        delete current[key];
        const written = writeJsonFile(getConfigFile(), current);
        try {
            const stateDir = getStateDir();
            if (GLib.mkdir_with_parents(stateDir, 0o755) === 0) {
                writeJsonFile(getStateFile(), current);
            }
        } catch (_) {}
        return written;
    } catch (e) {
        print(`[positions] Error al eliminar ${key}: ${e}`);
        return false;
    }
}

export function savePositions(key, value) {
    try {
        const current = loadPositions();
        if (key && value) {
            const cleanPatch = normalizePositionPatch(value);
            current[key] = {
                ...(current[key] || {}),
                ...cleanPatch,
            };
        }

        // Si faltan datos de bar en el archivo, intentar completarlos con los valores actuales en memoria
        if (!current.bar && globalThis.bar?.value) {
            current.bar = globalThis.bar.value;
        }

        let written = false;

        // 1. Guardar siempre en ~/.config/ags/positions.json (garantizado de existir y ser persistente)
        const configFile = getConfigFile();
        if (writeJsonFile(configFile, current)) {
            written = true;
        }

        // 2. Guardar también en ~/.local/state/ags/user/positions.json si la carpeta existe o se puede crear
        try {
            const stateDir = getStateDir();
            if (GLib.mkdir_with_parents(stateDir, 0o755) === 0) {
                writeJsonFile(getStateFile(), current);
            }
        } catch (_) {}

        return written;
    } catch (e) {
        print(`[positions] Error al guardar posición para ${key}: ${e}`);
        return false;
    }
}

export function getInitialBarState() {
    const saved = loadPositions();
    const opts = getUserOptions()?.bar || {};
    const dockClaims = Array.isArray(saved.dock?.modules)
        ? new Set(saved.dock.modules.map(m => (typeof m === 'string' ? m : m?.id)).filter(Boolean))
        : new Set();
    const defaultModules = DEFAULT_BAR.modules.filter(m => !dockClaims.has(m.id));
    const defaults = {
        pos: opts.pos || DEFAULT_BAR.pos,
        align: opts.align || DEFAULT_BAR.align,
        fill: opts.fill !== undefined ? opts.fill : DEFAULT_BAR.fill,
        gap: opts.gap !== undefined ? opts.gap : DEFAULT_BAR.gap,
        thickness: opts.thickness !== undefined ? opts.thickness : DEFAULT_BAR.thickness,
        pinned: Array.isArray(opts.pinned) ? opts.pinned : DEFAULT_BAR.pinned,
        modules: Array.isArray(opts.modules) ? normalizeModulesList(opts.modules) : defaultModules,
    };
    const merged = {
        ...defaults,
        ...(saved.bar || {}),
    };
    merged.modules = normalizeModulesList(merged.modules, defaultModules);
    return merged;
}

export function getInitialDockState() {
    const saved = loadPositions();
    const opts = getUserOptions()?.dock || {};
    const barClaims = Array.isArray(saved.bar?.modules)
        ? new Set(saved.bar.modules.map(m => (typeof m === 'string' ? m : m?.id)).filter(Boolean))
        : new Set();
    const defaultModules = DEFAULT_DOCK.modules.filter(m => !barClaims.has(m.id));
    const defaults = {
        pos: opts.pos || DEFAULT_DOCK.pos,
        align: opts.align || DEFAULT_DOCK.align,
        fill: opts.fill !== undefined ? opts.fill : DEFAULT_DOCK.fill,
        gap: opts.gap !== undefined ? opts.gap : DEFAULT_DOCK.gap,
        thickness: opts.thickness !== undefined ? opts.thickness : DEFAULT_DOCK.thickness,
        pinned: Array.isArray(opts.pinned) ? opts.pinned : DEFAULT_DOCK.pinned,
        modules: Array.isArray(opts.modules) ? normalizeModulesList(opts.modules) : defaultModules,
    };
    const merged = {
        ...defaults,
        ...(saved.dock || {}),
    };
    merged.modules = normalizeModulesList(merged.modules, defaultModules);
    return merged;
}
