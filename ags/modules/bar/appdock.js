import Widget from 'resource:///com/github/Aylur/ags/widget.js';
import Variable from 'resource:///com/github/Aylur/ags/variable.js';
import Hyprland from 'resource:///com/github/Aylur/ags/service/hyprland.js';
import { getInitialDockState, normalizePositionPatch, savePositions } from './positions.js';
import { Bar } from './bar.js';
import { DockPopoverManager, getSharedDockPopover } from './dock/popover.js';
import { DockApps, DockAppItem, AppItemWidget } from './dock/dockapps.js';
import { registry } from './registry.js';

export { DockApps, DockAppItem, AppItemWidget };

export const dockState = Variable(getInitialDockState());
globalThis.dock = dockState;
globalThis.dockSet = (patch) => {
    const patchObj = normalizePositionPatch(patch);
    dockState.value = { ...dockState.value, ...patchObj };
    savePositions('dock', dockState.value);
    return dockState.value;
};
globalThis.dockset = globalThis.dockSet;

globalThis.dockPos = {
    get value() { return dockState.value.pos; },
    set value(v) { globalThis.dockSet({ pos: v }); }
};
globalThis.dockpos = globalThis.dockPos;

globalThis.dockAlign = {
    get value() { return dockState.value.align; },
    set value(v) { globalThis.dockSet({ align: v }); }
};
globalThis.dockalign = globalThis.dockAlign;

globalThis.dockGap = {
    get value() { return dockState.value.gap; },
    set value(v) { globalThis.dockSet({ gap: v }); }
};
globalThis.dockgap = globalThis.dockGap;

globalThis.dockFill = {
    get value() { return dockState.value.fill; },
    set value(v) { globalThis.dockSet({ fill: v }); }
};
globalThis.dockfill = globalThis.dockFill;

globalThis.dockPin = (appId) => {
    if (!appId) return;
    const current = Array.isArray(dockState.value.pinned) ? [...dockState.value.pinned] : ['firefox', 'code', 'kitty', 'dolphin'];
    const id = String(appId).toLowerCase();
    if (!current.includes(id)) {
        current.push(id);
        globalThis.dockSet({ pinned: current });
    }
    if (globalThis.updateDockApps) globalThis.updateDockApps();
    return current;
};

globalThis.dockUnpin = (appId) => {
    if (!appId) return;
    const current = Array.isArray(dockState.value.pinned) ? [...dockState.value.pinned] : ['firefox', 'code', 'kitty', 'dolphin'];
    const id = String(appId).toLowerCase();
    const updated = current.filter(x => x !== id);
    globalThis.dockSet({ pinned: updated });
    if (globalThis.updateDockApps) globalThis.updateDockApps();
    return updated;
};

globalThis.dockReorder = (appId, targetIndex) => {
    if (!appId) return false;
    const dockBar = registry.get('dock');
    if (dockBar?.dockApps) {
        return dockBar.dockApps.reorderApp(appId, targetIndex);
    }
    return false;
};
globalThis.dockreorder = globalThis.dockReorder;

const _dockBars = new Set();

export const AppDock = async (monitor = 0) => {
    const popover = getSharedDockPopover(monitor, dockState);

    const dockBarInstance = new Bar({
        id: 'dock',
        stylePrefix: 'dock',
        monitor,
        displayName: 'Dock',
        state: dockState,
        modular: true,
        popoverManager: popover,
        onUpdate: (patch) => globalThis.dockSet(patch),
        customClass: 'app-dock-bar app-dock-bg',
        windowClass: 'appdock-window',
        exclusivity: 'exclusive',
    });

    dockBarInstance.reorderApp = (appId, targetIndex) => {
        const d = dockBarInstance.getDockApps();
        return d ? d.reorderApp(appId, targetIndex) : false;
    };

    const syncVisibilityForDeck = () => {
        const monObj = (Hyprland.monitors || []).find(m => m.id === monitor) || Hyprland.monitors?.[monitor];
        const isKeyboardWs = monObj?.activeWorkspace?.id === 20;
        const shouldVisible = !isKeyboardWs;
        if (dockBarInstance.window.visible !== shouldVisible) {
            dockBarInstance.window.visible = shouldVisible;
        }
    };
    dockBarInstance.window.hook(Hyprland, syncVisibilityForDeck, 'notify::monitors');
    dockBarInstance.window.hook(Hyprland.active.workspace, syncVisibilityForDeck);
    syncVisibilityForDeck();

    _dockBars.add(dockBarInstance);
    globalThis.updateDockApps = () => {
        for (const bar of registry.getAllPanels()) {
            for (const entry of bar?._mountedModules?.values?.() || []) {
                entry?.dockApps?.update();
            }
        }
    };
    globalThis.syncDockFxGeometry = () => {
        for (const bar of registry.getAllPanels()) {
            const fullDock = bar?.getDockApps?.('full');
            fullDock?.syncDockFxGeometry(true);
        }
    };
    return [dockBarInstance.getWindow(), popover.getWindow()];
};
