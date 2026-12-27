const { GLib } = imports.gi;
import App from 'resource:///com/github/Aylur/ags/app.js';
import Bluetooth from 'resource:///com/github/Aylur/ags/service/bluetooth.js';
import Variable from 'resource:///com/github/Aylur/ags/variable.js';
import * as Utils from 'resource:///com/github/Aylur/ags/utils.js';

const { execAsync } = Utils;

const HOME = GLib.get_home_dir();
const QUICKSHARE_BIN = `${HOME}/.local/bin/turing-quickshare`;
const AIRDROP_BIN = `${HOME}/.local/bin/turing-airdrop`;

export const quickShareState = Variable({
    installed: false,
    running: false,
    visible: false,
    device_name: '',
});

export const airDropState = Variable({
    installed: false,
    daemon_active: false,
    active: false,
    state: 'off',
    detail: '',
});

const parseJsonSafe = (raw) => {
    try {
        const text = String(raw || '').trim();
        if (!text) return null;
        return JSON.parse(text);
    } catch {
        return null;
    }
};

export const refreshQuickShareState = async () => {
    try {
        const out = await execAsync([QUICKSHARE_BIN, 'status']);
        const parsed = parseJsonSafe(out);
        if (parsed) quickShareState.value = parsed;
    } catch {
        // Ignore transient errors while daemon restarts
    }
};

export const refreshAirDropState = async () => {
    try {
        const out = await execAsync([AIRDROP_BIN, 'status']);
        const parsed = parseJsonSafe(out);
        if (parsed) airDropState.value = parsed;
    } catch {
        // Ignore transient errors while daemon restarts
    }
};

export const refreshShareStates = async () => {
    await Promise.all([
        refreshQuickShareState(),
        refreshAirDropState(),
    ]);
};

export const toggleQuickShare = async () => {
    try {
        const out = await execAsync([QUICKSHARE_BIN, 'toggle']);
        const parsed = parseJsonSafe(out);
        if (parsed) quickShareState.value = parsed;
    } catch (e) {
        print(`Quick Share toggle error: ${e}`);
    } finally {
        Utils.timeout(300, refreshQuickShareState);
    }
};

export const openQuickShare = () => {
    execAsync([QUICKSHARE_BIN, 'open']).catch(print);
    App.closeWindow('sideright');
};

export const toggleAirDrop = async () => {
    const cur = airDropState.value || {};
    if (cur.installed && cur.daemon_active) {
        const nextActive = !cur.active;
        airDropState.value = {
            ...cur,
            active: nextActive,
            state: nextActive ? 'starting' : 'off',
            detail: nextActive ? 'Iniciando radio...' : 'Apagado',
        };
    }
    try {
        const out = await execAsync([AIRDROP_BIN, 'toggle']);
        const parsed = parseJsonSafe(out);
        if (parsed) airDropState.value = parsed;
    } catch (e) {
        print(`AirDrop toggle error: ${e}`);
    } finally {
        Utils.timeout(500, refreshAirDropState);
        Utils.timeout(3000, refreshAirDropState);
    }
};

export const openAirDropSend = () => {
    execAsync([AIRDROP_BIN, 'send']).catch(print);
    App.closeWindow('sideright');
};

export const syncQuickShareWithBluetoothOff = () => {
    return execAsync([QUICKSHARE_BIN, 'off'])
        .then(refreshQuickShareState)
        .catch(() => {});
};

refreshShareStates();

Bluetooth.connect('changed', () => {
    Utils.timeout(400, refreshQuickShareState);
});

App.connect('window-toggled', (_app, winName, visible) => {
    if (winName === 'sideright' && visible) {
        refreshShareStates();
    }
});

Utils.interval(4000, () => {
    if (!App.windows?.some(w => w.name === 'sideright' && w.visible)) return;
    refreshShareStates();
});
