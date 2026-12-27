import App from 'resource:///com/github/Aylur/ags/app.js';
import Widget from 'resource:///com/github/Aylur/ags/widget.js';
import Brightness from '../../../services/brightness.js';
import Indicator from '../../../services/indicator.js';
import { distance } from '../../.miscutils/mathfuncs.js';
import { barState } from '../../../variables.js';
import { BarOrientation } from '../orientation.js';
import { OrientationSwitcher } from '../orientation_switcher.js';

const OSD_DISMISS_DISTANCE = 10;

const getMonitorWorkspaceId = (Hyprland, monitor = 0) => {
    const monitors = Hyprland.monitors || [];
    const monObj = monitors.find(m => m.id === monitor) || monitors[monitor];
    return monObj?.activeWorkspace?.id || Hyprland.active?.workspace?.id || 1;
};

const formatLocalWorkspaceName = (wsId, monitor = 0) => {
    if (wsId === 9) return 'Puente';
    if (wsId === 20) return 'Teclado Digital';
    const base = monitor * 10;
    const localId = (wsId > base && wsId <= base + 10) ? (wsId - base) : wsId;
    return `Workspace ${localId}`;
};

const getMonitorDisplayClient = (Hyprland, monitor = 0) => {
    const wsId = getMonitorWorkspaceId(Hyprland, monitor);
    const activeClient = Hyprland.active?.client;
    if (activeClient?.class && activeClient.workspace?.id === wsId) {
        return { client: activeClient, wsId };
    }
    const candidates = (Hyprland.clients || []).filter(c =>
        c && c.class && c.workspace?.id === wsId && !c.hidden
    );
    return { client: candidates[0] || null, wsId };
};

const VerticalActiveApp = async (monitor = 0) => {
    try {
        const Hyprland = (await import('resource:///com/github/Aylur/ags/service/hyprland.js')).default;
        const Applications = (await import('resource:///com/github/Aylur/ags/service/applications.js')).default;
        const { iconExists, substitute } = await import('../../.miscutils/icons.js');

        const getIcon = (clientClass) => {
            if (!clientClass || clientClass.length === 0) {
                return iconExists('user-desktop') ? 'user-desktop' : 'desktop';
            }
            const app = Applications.query(clientClass)?.[0];
            if (app?.icon_name && iconExists(app.icon_name)) return app.icon_name;
            const sub = substitute(clientClass);
            if (iconExists(sub)) return sub;
            if (iconExists(clientClass.toLowerCase())) return clientClass.toLowerCase();
            if (iconExists('application-x-executable')) return 'application-x-executable';
            if (iconExists('system-run-symbolic')) return 'system-run-symbolic';
            return 'image-missing';
        };

        const appIcon = Widget.Icon({
            className: 'bar-activeapp-icon',
            size: 22,
            icon: 'user-desktop',
            hpack: 'center',
            vpack: 'center',
        });

        const appBox = Widget.Box({
            hpack: 'center',
            vpack: 'center',
            className: 'bar-activeapp-vert',
            children: [appIcon],
        });

        const updateApp = () => {
            const { client, wsId } = getMonitorDisplayClient(Hyprland, monitor);
            const cls = client?.class || '';
            const title = client?.title || (cls ? cls : 'Desktop');
            appIcon.icon = getIcon(cls);
            appBox.tooltipText = cls ? `${cls}\n${title}` : `Desktop (${formatLocalWorkspaceName(wsId, monitor)})`;
        };

        appBox.hook(Hyprland.active.client, updateApp);
        appBox.hook(Hyprland.active.workspace, updateApp);
        appBox.hook(Hyprland, updateApp, 'notify::monitors');
        appBox.hook(Hyprland, updateApp, 'notify::clients');
        updateApp();

        return appBox;
    } catch (e) {
        console.error(e);
        return Widget.Box({});
    }
};

const WindowTitle = async (monitor = 0) => {
    try {
        const Hyprland = (await import('resource:///com/github/Aylur/ags/service/hyprland.js')).default;
        const topLabel = Widget.Label({
            xalign: 0,
            truncate: 'end',
            maxWidthChars: 1,
            className: 'txt-smaller bar-wintitle-topdesc txt',
        });
        const titleLabel = Widget.Label({
            xalign: 0,
            truncate: 'end',
            maxWidthChars: 1,
            className: 'txt-smallie bar-wintitle-txt',
        });

        const updateLabels = () => {
            const { client, wsId } = getMonitorDisplayClient(Hyprland, monitor);
            topLabel.label = client?.class ? client.class : 'Desktop';
            titleLabel.label = client?.title ? client.title : formatLocalWorkspaceName(wsId, monitor);
        };

        return Widget.Scrollable({
            hexpand: true, vexpand: true,
            hscroll: 'automatic', vscroll: 'never',
            setup: (self) => {
                self.set_kinetic_scrolling(false);
                self.hook(Hyprland.active.client, updateLabels);
                self.hook(Hyprland.active.workspace, updateLabels);
                self.hook(Hyprland, updateLabels, 'notify::monitors');
                self.hook(Hyprland, updateLabels, 'notify::clients');
                updateLabels();
            },
            child: Widget.Box({
                vertical: true,
                children: [topLabel, titleLabel],
            }),
        });
    } catch {
        return null;
    }
};

const MinimizedWindowsBar = async (monitor = 0, orientation = null) => {
    const orient = orientation instanceof BarOrientation ? orientation : new BarOrientation(barState);
    try {
        const Hyprland = (await import('resource:///com/github/Aylur/ags/service/hyprland.js')).default;
        const Utils = await import('resource:///com/github/Aylur/ags/utils.js');
        const { isClientMinimized, restoreClient, getClientIcon, getClientWorkspaceId } = await import('../windowutils.js');

        const box = Widget.Box({
            className: 'bar-minimized-list',
            visible: false,
        });

        let lastKey = null;
        const update = () => {
            const monitors = Hyprland.monitors || [];
            const monObj = monitors.find(m => m.id === monitor) || monitors[monitor];
            const currentWs = monObj?.activeWorkspace?.id || Hyprland.active.workspace?.id || 1;
            const clients = Hyprland.clients || [];
            const minimized = clients.filter(c => isClientMinimized(c) && getClientWorkspaceId(c) === currentWs);
            const isVertical = orient.vertical;

            // Skip GTK rebuild when nothing relevant changed
            const key = `${isVertical}|` + minimized.map(c => `${c.address}:${c.title}`).join(',');
            if (key === lastKey) return;
            lastKey = key;

            box.vertical = isVertical;
            box.toggleClassName('spacing-v-2', isVertical);
            box.toggleClassName('spacing-h-2', !isVertical);

            if (minimized.length === 0) {
                box.visible = false;
                box.children = [];
                return;
            }

            box.visible = true;
            box.children = minimized.map(client => {
                const icon = getClientIcon(client);
                const title = client.title || client.class || 'Ventana';
                return Widget.Button({
                    className: 'bar-minimized-btn',
                    tooltipText: `Restaurar: ${title} (${client.class})`,
                    onClicked: () => restoreClient(client, Hyprland, currentWs),
                    child: Widget.Icon({
                        icon: Utils.lookUpIcon(icon) ? icon : 'application-x-executable',
                        size: 20,
                    }),
                });
            });
        };

        let pending = 0;
        const schedule = () => {
            if (pending) return;
            pending = Utils.timeout(60, () => {
                pending = 0;
                update();
            });
        };
        box.hook(Hyprland, schedule, 'notify::clients');
        box.hook(Hyprland, schedule, 'event');
        box.hook(Hyprland.active.workspace, schedule);
        orient.bind(box, update, 'spaceleft');

        return box;
    } catch (e) {
        console.error(e);
        return Widget.Box({});
    }
};

export default async (monitor = 0, orientation = null) => {
    const orient = orientation instanceof BarOrientation ? orientation : new BarOrientation(barState);
    const optionalWindowTitleInstance = await WindowTitle(monitor);
    const verticalActiveAppInstance = await VerticalActiveApp(monitor);
    const minimizedWindowsBarInstance = await MinimizedWindowsBar(monitor, orient);

    const cornerSpacing = Widget.Box({ className: 'bar-corner-spacing' });

    const innerBox = Widget.Box({
        vertical: true,
        className: 'bar-space-button',
        children: [optionalWindowTitleInstance || Widget.Box({})],
    });

    const sideModule = Widget.Box({
        className: 'bar-sidemodule',
        hexpand: true,
        children: [innerBox],
    });

    const appViewSwitcher = new OrientationSwitcher({
        orientation: orient,
        widgetType: 'spaceleft',
        horizontal: sideModule,
        vertical: verticalActiveAppInstance,
    });

    const mainBox = Widget.Box({
        homogeneous: false,
        children: [
            appViewSwitcher.getWidget(),
            minimizedWindowsBarInstance,
            cornerSpacing,
        ],
    });

    const applyOrientation = (spec = orient.resolve('spaceleft')) => {
        const v = Boolean(spec.vertical);
        cornerSpacing.visible = spec.showCornerSpacing;
        if (cornerSpacing.set_no_show_all) cornerSpacing.set_no_show_all(true);

        sideModule.hexpand = Boolean(spec.hexpand);
        mainBox.vertical = v;
        mainBox.hpack = spec.hpack;
        mainBox.vpack = spec.vpack;
        mainBox.hexpand = Boolean(spec.hexpand);
        mainBox.vexpand = Boolean(spec.vexpand);
    };

    orient.bind(mainBox, applyOrientation, 'spaceleft');

    let scrollCursorX, scrollCursorY;
    return Widget.EventBox({
        onScrollUp: (self, event) => {
            let _;
            [_, scrollCursorX, scrollCursorY] = event.get_coords();
            Indicator.popup(1); // Since the brightness and speaker are both on the same window
            Brightness[monitor].screen_value += 0.05;
        },
        onScrollDown: (self, event) => {
            let _;
            [_, scrollCursorX, scrollCursorY] = event.get_coords();
            Indicator.popup(1); // Since the brightness and speaker are both on the same window
            Brightness[monitor].screen_value -= 0.05;
        },
        onPrimaryClick: () => {
            App.toggleWindow('sideleft', monitor);
        },
        setup: (self) => self.on('motion-notify-event', (self, event) => {
            const [_, cursorX, cursorY] = event.get_coords();
            if (distance(cursorX, cursorY, scrollCursorX, scrollCursorY) >= OSD_DISMISS_DISTANCE)
                Indicator.popup(-1);
        }),
        child: mainBox,
    });
}
