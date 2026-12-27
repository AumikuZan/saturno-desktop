import Applications from 'resource:///com/github/Aylur/ags/service/applications.js';
import * as Utils from 'resource:///com/github/Aylur/ags/utils.js';
import App from 'resource:///com/github/Aylur/ags/app.js';
import GLib from 'gi://GLib';
import { substitute, iconExists } from '../.miscutils/icons.js';

// Mapa para recordar el escritorio de origen de cada ventana
export const clientOriginWs = new Map();

export const updateClientOrigins = (clients = []) => {
    const currentAddresses = new Set();
    for (const c of clients) {
        if (!c?.address) continue;
        currentAddresses.add(c.address);
        if (c.workspace?.id > 0) {
            clientOriginWs.set(c.address, c.workspace.id);
        }
    }
    // Limpieza de ventanas cerradas y de sus capturas en caché
    for (const addr of clientOriginWs.keys()) {
        if (!currentAddresses.has(addr)) {
            clientOriginWs.delete(addr);
            const clean = addr.replace(/^0x/, '');
            Utils.execAsync(['rm', '-f', `/tmp/ags_snap_${clean}.png`]).catch(() => {});
        }
    }
};

export const isClientMinimized = (client) => {
    if (!client) return false;
    const ws = client.workspace;
    return ws?.name === 'special:minimized' || (typeof ws?.name === 'string' && ws.name.startsWith('special:minimized')) || ws?.id === -98;
};

export const isClientStashed = (client) => {
    if (!client) return false;
    const ws = client.workspace;
    return ws?.name === 'special:stash' || (typeof ws?.name === 'string' && ws.name.startsWith('special:stash'));
};

export const getClientWorkspaceId = (client) => {
    if (!client) return 1;
    if (isClientStashed(client)) return 'stash';
    if (isClientMinimized(client)) {
        return clientOriginWs.get(client.address) || 1;
    }
    return client.workspace?.id || 1;
};

export const restoreClient = (client, Hyprland, overrideWs = null) => {
    if (!client?.address) return Promise.resolve();
    const clean = client.address.replace(/^0x/, '');
    Utils.execAsync(['rm', '-f', `/tmp/ags_snap_${clean}.png`]).catch(() => {});

    let targetWs = overrideWs !== null ? overrideWs : (Hyprland.active.workspace?.id || clientOriginWs.get(client.address) || 1);
    if (targetWs <= 0) targetWs = 1;
    return Hyprland.messageAsync(`dispatch movetoworkspacesilent ${targetWs},address:${client.address}`)
        .then(() => Hyprland.messageAsync(`dispatch focuswindow address:${client.address}`))
        .catch(print);
};

export const minimizeClient = (client, Hyprland) => {
    if (!client?.address) return Promise.resolve();
    if (client.workspace?.id > 0) {
        clientOriginWs.set(client.address, client.workspace.id);
    }

    const clean = client.address.replace(/^0x/, '');
    const snapFile = `/tmp/ags_snap_${clean}.png`;
    const live = Hyprland.getClient(client.address) || client;

    // Toma de captura ligera en segundo plano usando grim antes de mover la ventana
    if (live.at && live.size && live.size[0] > 10 && live.size[1] > 10) {
        const geom = `${live.at[0]},${live.at[1]} ${live.size[0]}x${live.size[1]}`;
        const grimBin = `${App.configDir}/scripts/grim`;
        Utils.execAsync([grimBin, '-g', geom, snapFile]).catch(() => {});
    }

    return Hyprland.messageAsync(`dispatch movetoworkspacesilent special:minimized,address:${client.address}`)
        .catch(print);
};

export const stashClient = (client, Hyprland) => {
    if (!client?.address) return Promise.resolve();
    const liveClient = Hyprland.getClient(client.address) || client;
    if (liveClient.workspace?.id > 0) {
        clientOriginWs.set(liveClient.address, liveClient.workspace.id);
    }

    // Si la ventana está en modo tiling, la pasamos a modo ventana (floating) para que no rompa el layout
    const floatPromise = (!liveClient.floating)
        ? Hyprland.messageAsync(`dispatch togglefloating address:${client.address}`)
        : Promise.resolve();

    return floatPromise
        .then(() => Hyprland.messageAsync(`dispatch movetoworkspacesilent special:stash,address:${client.address}`))
        .catch(print);
};

export const popFromStash = (client, Hyprland, targetWs = null) => {
    if (!client?.address) return Promise.resolve();
    const clean = client.address.replace(/^0x/, '');
    Utils.execAsync(['rm', '-f', `/tmp/ags_snap_${clean}.png`]).catch(() => {});

    let ws = targetWs !== null ? targetWs : (Hyprland.active.workspace?.id || 1);
    if (ws <= 0) ws = 1;
    if (client.address) {
        clientOriginWs.set(client.address, ws);
    }
    return Hyprland.messageAsync(`dispatch movetoworkspacesilent ${ws},address:${client.address}`)
        .then(() => Hyprland.messageAsync(`dispatch focuswindow address:${client.address}`))
        .catch(print);
};

export const toggleClient = (client, Hyprland, targetWs = null) => {
    if (!client?.address) return Promise.resolve();
    const liveClient = Hyprland.getClient(client.address) || client;

    if (isClientStashed(liveClient)) {
        return popFromStash(liveClient, Hyprland, targetWs);
    }
    if (isClientMinimized(liveClient)) {
        return restoreClient(liveClient, Hyprland, targetWs);
    }
    const activeAddress = Hyprland.active.client?.address;
    if (activeAddress && activeAddress === liveClient.address) {
        return minimizeClient(liveClient, Hyprland);
    }
    return Hyprland.messageAsync(`dispatch focuswindow address:${liveClient.address}`).catch(print);
};

export const getClientIcon = (client) => {
    const cls = client?.class || '';
    const initialCls = client?.initialClass || '';
    const app = Applications.query(cls)?.[0] || Applications.query(initialCls)?.[0];
    if (app?.icon_name && Utils.lookUpIcon(app.icon_name)) return app.icon_name;
    const sub = substitute(cls);
    if (Utils.lookUpIcon(sub)) return sub;
    const subInit = substitute(initialCls);
    if (Utils.lookUpIcon(subInit)) return subInit;
    if (Utils.lookUpIcon(cls.toLowerCase())) return cls.toLowerCase();

    const lower = (cls || initialCls).toLowerCase();
    if (lower.includes('code')) return 'visual-studio-code';
    if (lower.includes('kitty')) return 'utilities-terminal';
    if (lower.includes('firefox')) return 'firefox';
    if (lower.includes('dolphin')) return 'system-file-manager';
    return 'application-x-executable';
};
