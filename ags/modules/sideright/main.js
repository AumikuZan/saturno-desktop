const { GLib } = imports.gi;
import Gdk from 'gi://Gdk';
import Widget from 'resource:///com/github/Aylur/ags/widget.js';
import App from 'resource:///com/github/Aylur/ags/app.js';
import Hyprland from 'resource:///com/github/Aylur/ags/service/hyprland.js';
import SidebarRight from "./sideright.js";
import { barState } from '../../variables.js';

const { Box, Revealer, EventBox, Window } = Widget;

const ANIM_DURATION = 210;
const CLOSED_CLASSES = [
    'sidebar-right-closed-top',
    'sidebar-right-closed-bottom',
    'sidebar-right-closed-left',
    'sidebar-right-closed-right',
];

const transitionMap = {
    'top': 'slide_down',
    'bottom': 'slide_up',
    'left': 'slide_right',
    'right': 'slide_left',
};

const getFocusedMonitorId = () => {
    const monitors = Hyprland.monitors || [];
    const focused = monitors.find(m => m.focused);
    return focused?.id ?? 0;
};

export default () => {
    let currentMonitor = 0;
    let closeTimeoutId = 0;
    let openTimeoutId = 0;
    let isOpen = false;
    const windowMonitors = new Map();

    const sidebarWidget = SidebarRight();
    const sidebarBox = sidebarWidget.get_style_context?.().has_class?.('sidebar-right')
        ? sidebarWidget
        : (sidebarWidget.get_children?.()[1] || sidebarWidget);

    const clearTimers = () => {
        if (closeTimeoutId) {
            try { GLib.source_remove(closeTimeoutId); } catch {}
            closeTimeoutId = 0;
        }
        if (openTimeoutId) {
            try { GLib.source_remove(openTimeoutId); } catch {}
            openTimeoutId = 0;
        }
    };

    const setClosedState = (closed) => {
        for (const cls of CLOSED_CLASSES) {
            sidebarBox.toggleClassName(cls, false);
        }
        sidebarBox.toggleClassName('sidebar-right-closed', Boolean(closed));
    };

    const contentRevealer = Revealer({
        transition: transitionMap[barState.value?.pos || 'top'] || 'slide_down',
        transitionDuration: ANIM_DURATION,
        revealChild: false,
        child: sidebarWidget,
    });

    // Ventanas backdrop ligeras en cada monitor para cerrar al tocar o hacer clic fuera
    const numMonitors = Math.max(1, Gdk.Display.get_default()?.get_n_monitors() || 1);
    const backdropWins = Array.from({ length: numMonitors }, (_, i) => Window({
        name: `backdrop_sr_${i}`,
        monitor: i,
        anchor: ['top', 'bottom', 'left', 'right'],
        layer: 'top',
        exclusivity: 'ignore',
        keymode: 'none',
        visible: false,
        css: 'background-color: transparent;',
        child: EventBox({
            hexpand: true,
            vexpand: true,
            onPrimaryClick: () => closeMenu(),
            onSecondaryClick: () => closeMenu(),
            onMiddleClick: () => closeMenu(),
        }),
    }));

    const showBackdrops = (visible) => {
        for (const b of backdropWins) {
            b.visible = Boolean(visible);
        }
    };

    const openMenu = (targetMonitor = null) => {
        clearTimers();
        const mon = (typeof targetMonitor === 'number' && targetMonitor >= 0)
            ? targetMonitor
            : getFocusedMonitorId();

        if (win.visible && currentMonitor !== mon) {
            win.visible = false;
            showBackdrops(false);
        }

        showBackdrops(true);

        currentMonitor = mon;
        win.monitor = mon;
        isOpen = true;
        contentRevealer.revealChild = false;
        setClosedState(true);
        win.visible = true;
        App.emit('window-toggled', 'sideright', true);

        openTimeoutId = GLib.timeout_add(GLib.PRIORITY_DEFAULT, 16, () => {
            openTimeoutId = 0;
            if (isOpen && !sidebarBox.is_destroyed) {
                contentRevealer.revealChild = true;
                setClosedState(false);
            }
            return GLib.SOURCE_REMOVE;
        });
    };

    const closeMenu = () => {
        clearTimers();
        if (!win.visible && !isOpen) {
            showBackdrops(false);
            return;
        }
        isOpen = false;
        showBackdrops(false);
        contentRevealer.revealChild = false;
        setClosedState(true);
        App.emit('window-toggled', 'sideright', false);

        closeTimeoutId = GLib.timeout_add(GLib.PRIORITY_DEFAULT, ANIM_DURATION, () => {
            closeTimeoutId = 0;
            if (!isOpen) {
                win.visible = false;
            }
            return GLib.SOURCE_REMOVE;
        });
    };

    const toggleMenu = (targetMonitor = null) => {
        const mon = (typeof targetMonitor === 'number' && targetMonitor >= 0)
            ? targetMonitor
            : getFocusedMonitorId();

        if (win.visible && isOpen) {
            if (currentMonitor !== mon) {
                openMenu(mon);
            } else {
                closeMenu();
            }
        } else {
            openMenu(mon);
        }
    };

    const menuContainer = Box({
        vpack: 'start',
        hpack: 'end',
        hexpand: false,
        css: 'margin: 6px;',
        children: [contentRevealer],
    });

    const win = Window({
        name: 'sideright',
        monitor: 0,
        anchor: ['top', 'right'],
        layer: 'overlay',
        exclusivity: 'normal',
        keymode: 'on-demand',
        visible: false,
        child: menuContainer,
        setup: (self) => {
            self.keybind("Escape", () => closeMenu());
        },
    });

    const updateOrientation = () => {
        const pos = barState.value?.pos || 'top';
        contentRevealer.transition = transitionMap[pos] || 'slide_down';

        if (pos === 'bottom') {
            win.anchor = ['bottom', 'right'];
            menuContainer.vpack = 'end';
            menuContainer.hpack = 'end';
        } else if (pos === 'left') {
            win.anchor = ['top', 'left'];
            menuContainer.vpack = 'start';
            menuContainer.hpack = 'start';
        } else {
            win.anchor = ['top', 'right'];
            menuContainer.vpack = 'start';
            menuContainer.hpack = 'end';
        }
    };

    win.hook(barState, updateOrientation);
    updateOrientation();
    setClosedState(true);

    globalThis.toggleSideright = (mon) => toggleMenu(mon);

    App.toggleWindow = (name, targetMonitor = null) => {
        if (name === 'sideright') {
            toggleMenu(targetMonitor);
            return;
        }
        const w = App.getWindow(name);
        if (!w) return;
        const mon = (typeof targetMonitor === 'number' && targetMonitor >= 0)
            ? targetMonitor
            : getFocusedMonitorId();
        const prevMon = windowMonitors.get(name);
        if (w.visible && prevMon !== undefined && prevMon !== mon) {
            w.visible = false;
            w.monitor = mon;
            windowMonitors.set(name, mon);
            w.visible = true;
            App.emit('window-toggled', name, true);
        } else {
            if (!w.visible) {
                w.monitor = mon;
                windowMonitors.set(name, mon);
            }
            w.visible = !w.visible;
            App.emit('window-toggled', name, w.visible);
        }
    };

    App.closeWindow = (name) => {
        if (name === 'sideright') {
            closeMenu();
            return;
        }
        const w = App.getWindow(name);
        if (w) {
            w.visible = false;
            App.emit('window-toggled', name, false);
        }
    };

    App.openWindow = (name, targetMonitor = null) => {
        if (name === 'sideright') {
            openMenu(targetMonitor);
            return;
        }
        const w = App.getWindow(name);
        if (!w) return;
        const mon = (typeof targetMonitor === 'number' && targetMonitor >= 0)
            ? targetMonitor
            : getFocusedMonitorId();
        const prevMon = windowMonitors.get(name);
        if (w.visible && prevMon !== undefined && prevMon !== mon) {
            w.visible = false;
        }
        w.monitor = mon;
        windowMonitors.set(name, mon);
        w.visible = true;
        App.emit('window-toggled', name, true);
    };

    return [...backdropWins, win];
};
