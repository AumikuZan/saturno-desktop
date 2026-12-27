import Widget from 'resource:///com/github/Aylur/ags/widget.js';
import Hyprland from 'resource:///com/github/Aylur/ags/service/hyprland.js';
import * as Utils from 'resource:///com/github/Aylur/ags/utils.js';
import { barState } from '../../../variables.js';
import { BarOrientation } from '../orientation.js';
import { setupCursorHover } from '../../.widgetutils/cursorhover.js';
import { MaterialIcon } from '../../.commonwidgets/materialicon.js';

const MAX_LOCAL_POOL = 8;      // 1..8 on eDP-1, 11..18 on eDP-2
const BRIDGE_WORKSPACE_ID = 9; // Shared unbound workspace across both screens
const KEYBOARD_WORKSPACE_ID = 20; // Dedicated Yoga Book Deck workspace on eDP-2

const getBaseOffset = (monitor = 0) => monitor * 10;

const getMonitorObj = (monitor = 0) => {
    const monitors = Hyprland.monitors || [];
    return monitors.find(m => m.id === monitor) || monitors[monitor] || null;
};

const getMonitorRawActiveWs = (monitor = 0) => {
    const mon = getMonitorObj(monitor);
    return mon?.activeWorkspace?.id || (getBaseOffset(monitor) + 1);
};

// Retorna el índice local [1..MAX_LOCAL_POOL] si el monitor está en su pool propio, o 0 si está en Puente/Teclado
const getMonitorLocalActiveWs = (monitor = 0) => {
    const base = getBaseOffset(monitor);
    const rawId = getMonitorRawActiveWs(monitor);
    if (rawId > base && rawId <= base + MAX_LOCAL_POOL) {
        return rawId - base;
    }
    return 0;
};

const switchLocalWorkspaceOnMonitor = (monitor, localId) => {
    const targetWs = getBaseOffset(monitor) + localId;
    const mon = getMonitorObj(monitor);
    const monRef = mon?.name ?? monitor;
    Hyprland.messageAsync(`dispatch focusmonitor ${monRef}`)
        .then(() => Hyprland.messageAsync(`dispatch workspace ${targetWs}`))
        .catch(() => Hyprland.messageAsync(`dispatch workspace ${targetWs}`).catch(print));
};

const pullBridgeToMonitor = (monitor) => {
    const mon = getMonitorObj(monitor);
    const monRef = mon?.name ?? monitor;
    Hyprland.messageAsync(`dispatch focusmonitor ${monRef}`)
        .then(() => Hyprland.messageAsync(`dispatch focusworkspaceoncurrentmonitor ${BRIDGE_WORKSPACE_ID}`))
        .catch(print);
};

const sendActiveWindowToBridge = () => {
    const active = Hyprland.active?.client;
    if (active?.address) {
        Hyprland.messageAsync(`dispatch movetoworkspacesilent ${BRIDGE_WORKSPACE_ID},address:${active.address}`).catch(print);
    }
};

export const getDynamicCount = (monitor = 0) => {
    const base = getBaseOffset(monitor);
    const minWs = base + 1;
    const maxWs = base + MAX_LOCAL_POOL;
    const inPool = (wsId) => wsId >= minWs && wsId <= maxWs;

    const clients = (Hyprland.clients || []).filter(c => c && inPool(c.workspace?.id));
    const clientLocalWs = new Set(clients.map(c => c.workspace.id - base));
    const workspaces = (Hyprland.workspaces || []).filter(w => inPool(w.id));
    const activeLocalId = getMonitorLocalActiveWs(monitor);

    const occupied = workspaces
        .filter(w => w.windows > 0 || clientLocalWs.has(w.id - base))
        .map(w => w.id - base);

    for (const localId of clientLocalWs) {
        if (!occupied.includes(localId)) occupied.push(localId);
    }
    if (activeLocalId > 0 && !occupied.includes(activeLocalId)) {
        occupied.push(activeLocalId);
    }

    const maxLocalId = occupied.length > 0 ? Math.max(...occupied) : 1;
    return Math.max(2, Math.min(MAX_LOCAL_POOL, maxLocalId + 1));
};

export default (monitor = 0, orientation = null) => {
    const orient = orientation instanceof BarOrientation ? orientation : new BarOrientation(barState);
    const base = getBaseOffset(monitor);

    const buttons = Array.from({ length: MAX_LOCAL_POOL }, (_, index) => {
        const localId = index + 1;
        const label = Widget.Label({
            className: 'bar-ws-txt',
            label: `${localId}`,
        });

        return Widget.Button({
            className: 'bar-ws-btn',
            hpack: 'center',
            vpack: 'center',
            onClicked: () => switchLocalWorkspaceOnMonitor(monitor, localId),
            child: label,
            setup: setupCursorHover,
        });
    });

    // Botón del Escritorio Puente Compartido (⇄, workspace 9) presente en ambos monitores
    const bridgeBtn = Widget.Button({
        className: 'bar-ws-btn',
        hpack: 'center',
        vpack: 'center',
        tooltipText: 'Escritorio Puente Compartido (⇄)\nClic: traer aquí · Clic der.: enviar ventana activa al puente',
        onClicked: () => pullBridgeToMonitor(monitor),
        onSecondaryClick: () => sendActiveWindowToBridge(),
        child: MaterialIcon('swap_horiz', 'small', { className: 'icon-material txt-small bar-ws-txt' }),
        setup: setupCursorHover,
    });

    // Botón fijo del Workspace Teclado Digital (⌨, workspace 20) en la pantalla secundaria (eDP-2)
    const keyboardWsBtn = monitor === 1 ? Widget.Button({
        className: 'bar-ws-btn',
        hpack: 'center',
        vpack: 'center',
        tooltipText: 'Modo Teclado Digital + Trackpad (⌨)\nAlternar entre Teclado Digital y Segunda Pantalla',
        onClicked: () => {
            if (typeof globalThis.toggleYogaBookDeck === 'function') {
                globalThis.toggleYogaBookDeck();
            } else {
                const mon = getMonitorObj(monitor);
                const monRef = mon?.name ?? monitor;
                Hyprland.messageAsync(`dispatch focusmonitor ${monRef}`)
                    .then(() => Hyprland.messageAsync(`dispatch workspace ${KEYBOARD_WORKSPACE_ID}`))
                    .catch(print);
            }
        },
        child: MaterialIcon('keyboard', 'small', { className: 'icon-material txt-small bar-ws-txt' }),
        setup: setupCursorHover,
    }) : null;

    const allChildren = [...buttons, bridgeBtn];
    if (keyboardWsBtn) allChildren.push(keyboardWsBtn);

    const innerBox = Widget.Box({
        hpack: 'center',
        vpack: 'center',
        className: 'spacing-h-4 bar-ws-inner',
        children: allChildren,
    });

    const outerGroup = Widget.Box({
        hpack: 'center',
        vpack: 'center',
        className: 'bar-group bar-group-standalone bar-ws-group',
        children: [innerBox],
    });

    const updateWorkspaces = () => {
        const count = getDynamicCount(monitor);
        const rawActiveId = getMonitorRawActiveWs(monitor);
        const activeLocalId = getMonitorLocalActiveWs(monitor);
        const minWs = base + 1;
        const maxWs = base + MAX_LOCAL_POOL;

        const allClients = Hyprland.clients || [];
        const occupiedLocal = new Set(
            allClients
                .filter(c => c && c.workspace?.id >= minWs && c.workspace?.id <= maxWs)
                .map(c => c.workspace.id - base)
        );

        let bridgeOccupied = allClients.some(c => c && c.workspace?.id === BRIDGE_WORKSPACE_ID);

        for (const w of (Hyprland.workspaces || [])) {
            if (w.id >= minWs && w.id <= maxWs && w.windows > 0) {
                occupiedLocal.add(w.id - base);
            }
            if (w.id === BRIDGE_WORKSPACE_ID && w.windows > 0) {
                bridgeOccupied = true;
            }
        }

        for (let i = 0; i < MAX_LOCAL_POOL; i++) {
            const btn = buttons[i];
            const localId = i + 1;
            const visible = localId <= count;
            btn.visible = visible;

            if (visible) {
                const isActive = localId === activeLocalId;
                const isOccupied = occupiedLocal.has(localId);

                btn.toggleClassName('bar-ws-btn-active', isActive);
                btn.toggleClassName('bar-ws-btn-occupied', isOccupied && !isActive);
                btn.toggleClassName('bar-ws-btn-empty', !isActive && !isOccupied);
            }
        }

        const isBridgeHere = rawActiveId === BRIDGE_WORKSPACE_ID;
        bridgeBtn.toggleClassName('bar-ws-btn-active', isBridgeHere);
        bridgeBtn.toggleClassName('bar-ws-btn-occupied', bridgeOccupied && !isBridgeHere);
        bridgeBtn.toggleClassName('bar-ws-btn-empty', !isBridgeHere && !bridgeOccupied);

        if (keyboardWsBtn) {
            const isKbActive = rawActiveId === KEYBOARD_WORKSPACE_ID;
            keyboardWsBtn.toggleClassName('bar-ws-btn-active', isKbActive);
            keyboardWsBtn.toggleClassName('bar-ws-btn-occupied', false);
            keyboardWsBtn.toggleClassName('bar-ws-btn-empty', !isKbActive);
        }
    };

    const applyOrientation = (spec = orient.resolve('workspaces')) => {
        const v = Boolean(spec.vertical);
        innerBox.vertical = v;
        outerGroup.vertical = v;

        innerBox.toggleClassName('spacing-v-4', v);
        innerBox.toggleClassName('spacing-h-4', !v);

        outerGroup.toggleClassName('vertical', v);
    };

    const eventBox = Widget.EventBox({
        hpack: 'center',
        vpack: 'center',
        className: 'bar-group-margin',
        onScrollUp: () => {
            const count = getDynamicCount(monitor);
            const cur = getMonitorLocalActiveWs(monitor) || 1;
            const next = Math.min(count, cur + 1);
            if (next !== cur) {
                switchLocalWorkspaceOnMonitor(monitor, next);
            }
        },
        onScrollDown: () => {
            const cur = getMonitorLocalActiveWs(monitor) || 1;
            const prev = Math.max(1, cur - 1);
            if (prev !== cur) {
                switchLocalWorkspaceOnMonitor(monitor, prev);
            }
        },
        child: outerGroup,
        setup: (self) => {
            let pending = 0;
            const schedule = () => {
                if (pending) return;
                pending = Utils.timeout(40, () => {
                    pending = 0;
                    updateWorkspaces();
                });
            };
            self.hook(Hyprland.active.workspace, updateWorkspaces);
            self.hook(Hyprland, schedule, 'notify::monitors');
            self.hook(Hyprland, schedule, 'notify::workspaces');
            self.hook(Hyprland, schedule, 'notify::clients');
            self.hook(Hyprland, schedule, 'client-removed');
            self.hook(Hyprland, schedule, 'client-added');
            self.hook(Hyprland, schedule, 'workspace-removed');
            self.hook(Hyprland, schedule, 'workspace-added');
            orient.bind(self, (spec) => {
                applyOrientation(spec);
                updateWorkspaces();
            }, 'workspaces');
        },
    });

    return eventBox;
};
