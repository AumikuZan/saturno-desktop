const { GLib } = imports.gi;
import App from 'resource:///com/github/Aylur/ags/app.js';
import Widget from 'resource:///com/github/Aylur/ags/widget.js';
import * as Utils from 'resource:///com/github/Aylur/ags/utils.js';
import Audio from 'resource:///com/github/Aylur/ags/service/audio.js';
import Bluetooth from 'resource:///com/github/Aylur/ags/service/bluetooth.js';
import Network from 'resource:///com/github/Aylur/ags/service/network.js';
import Notifications from 'resource:///com/github/Aylur/ags/service/notifications.js';
const { execAsync } = Utils;
const { Box, Button, Icon, Label, Slider } = Widget;

import Brightness from '../../services/brightness.js';
import {
    liquidGlassState,
    toggleLiquidGlass,
    cycleLiquidGlassPreset,
} from '../../services/liquidglass.js';
import {
    quickShareState,
    airDropState,
    toggleQuickShare,
    openQuickShare,
    toggleAirDrop,
    openAirDropSend,
    syncQuickShareWithBluetoothOff,
} from '../../services/share.js';
import { darkMode, getDistroIcon } from '../.miscutils/system.js';
import { editMode } from '../../variables.js';
import { BluetoothIndicator, NetworkIndicator } from '../.commonwidgets/statusicons.js';
import { MaterialIcon } from '../.commonwidgets/materialicon.js';
import { ExpandingIconTabContainer } from '../.commonwidgets/tabcontainer.js';
import { setupCursorHover } from '../.widgetutils/cursorhover.js';
import { checkKeybind } from '../.widgetutils/keybind.js';
import {
    ModuleReloadIcon,
    ModuleSettingsIcon,
    ModulePowerIcon,
} from './quicktoggles.js';
import ModuleNotificationList from './centermodules/notificationlist.js';
import ModuleAudioControls from './centermodules/audiocontrols.js';
import ModuleBluetooth from './centermodules/bluetooth.js';
import ModuleWifiNetworks from './centermodules/wifinetworks.js';
import ModuleQuickAppearance from './centermodules/quickappearance.js';

const headerBox = Box({
    className: 'a16-header spacing-h-10',
    children: [
        Icon({
            icon: getDistroIcon(),
            className: 'txt txt-larger a16-distro-icon',
        }),
        Box({
            vertical: true,
            vpack: 'center',
            hexpand: true,
            children: [
                Label({
                    hpack: 'start',
                    className: 'a16-title titlefont',
                    label: 'TURING LINUX',
                }),
                Label({
                    hpack: 'start',
                    className: 'a16-subtitle',
                    setup: (self) => {
                        const decoder = new TextDecoder('utf-8');
                        let lastText = '';
                        const formatUptime = () => {
                            try {
                                const [ok, bytes] = GLib.file_get_contents('/proc/uptime');
                                if (!ok || !bytes) return '';
                                const totalSecs = Math.floor(parseFloat(decoder.decode(bytes).split(/\s+/)[0]) || 0);
                                const days = Math.floor(totalSecs / 86400);
                                const hours = Math.floor((totalSecs % 86400) / 3600);
                                const minutes = Math.floor((totalSecs % 3600) / 60);
                                const parts = [];
                                if (days > 0) parts.push(`${days} d`);
                                if (hours > 0) parts.push(`${hours} h`);
                                parts.push(`${minutes} m`);
                                return parts.join(' ');
                            } catch {
                                return '';
                            }
                        };
                        const updateSubtitle = () => {
                            const up = formatUptime();
                            const nextText = up
                                ? `1.0.0 SIAN (BETA) · ${up}`
                                : '1.0.0 SIAN (BETA)';
                            if (nextText !== lastText) {
                                lastText = nextText;
                                self.label = nextText;
                            }
                        };
                        updateSubtitle();
                        self.hook(App, (_self, winName, visible) => {
                            if (winName === 'sideright' && visible) updateSubtitle();
                        }, 'window-toggled');
                        self.poll(30000, () => {
                            if (!App.windows?.some(w => w.name === 'sideright' && w.visible)) return;
                            updateSubtitle();
                        });
                    },
                }),
            ],
        }),
        Box({
            className: 'spacing-h-4',
            vpack: 'center',
            children: [
                ModuleReloadIcon(),
                ModuleSettingsIcon(),
                ModulePowerIcon(),
            ],
        }),
    ],
});

const QuickTile = ({
    iconWidget,
    title,
    subtitleInit = '',
    onClicked,
    onSecondaryClick = null,
    setup = () => {},
}) => {
    const titleLabel = Label({
        hpack: 'start',
        xalign: 0,
        truncate: 'end',
        maxWidthChars: 14,
        className: 'a16-qs-title txt-small',
        label: title,
    });
    const subLabel = Label({
        hpack: 'start',
        xalign: 0,
        truncate: 'end',
        maxWidthChars: 16,
        className: 'a16-qs-sub txt-smaller',
        label: subtitleInit,
    });

    return Button({
        hexpand: true,
        className: 'a16-qs-tile',
        onClicked,
        ...(onSecondaryClick ? { onSecondaryClickRelease: onSecondaryClick } : {}),
        child: Box({
            className: 'spacing-h-10',
            children: [
                Box({
                    vpack: 'center',
                    className: 'a16-qs-icon-wrap',
                    children: [iconWidget],
                }),
                Box({
                    vertical: true,
                    vpack: 'center',
                    hexpand: true,
                    children: [titleLabel, subLabel],
                }),
            ],
        }),
        setup: (self) => {
            setupCursorHover(self);
            setup(self, { titleLabel, subLabel, iconWidget });
        },
    });
};

const themeIcon = MaterialIcon('dark_mode', 'norm', { className: 'a16-qs-icon' });
const dndIcon = MaterialIcon('do_not_disturb_on', 'norm', { className: 'a16-qs-icon' });

const quickTogglesGrid = Box({
    vertical: true,
    className: 'a16-qs-grid spacing-v-5',
    children: [
        // Row 1: Wi-Fi + Bluetooth
        Box({
            homogeneous: true,
            className: 'spacing-h-5',
            children: [
                QuickTile({
                    iconWidget: NetworkIndicator(),
                    title: 'Wi-Fi',
                    subtitleInit: 'Desconectado',
                    onClicked: () => Network.toggleWifi(),
                    onSecondaryClick: () => { sidebarOptionsStack.shown.value = 3; },
                    setup: (btn, { subLabel }) => {
                        const sync = () => {
                            const wired = Network.wired?.internet === 'connected';
                            const wifiOn = Boolean(Network.wifi?.enabled);
                            const wifiConn = Network.wifi?.internet === 'connected';
                            btn.toggleClassName('a16-qs-tile-active', wired || wifiConn || wifiOn);
                            if (wired && !wifiConn) {
                                subLabel.label = 'Cableado';
                            } else if (Network.wifi?.ssid) {
                                subLabel.label = Network.wifi.ssid;
                            } else {
                                subLabel.label = wifiOn ? 'Encendido' : 'Apagado';
                            }
                        };
                        sync();
                        btn.hook(Network, sync);
                    },
                }),
                QuickTile({
                    iconWidget: BluetoothIndicator(),
                    title: 'Bluetooth',
                    subtitleInit: 'Apagado',
                    onClicked: () => {
                        const wasEnabled = Boolean(Bluetooth?.enabled);
                        const action = wasEnabled ? 'block' : 'unblock';
                        execAsync(['rfkill', action, 'bluetooth']).catch(print);
                        if (wasEnabled) syncQuickShareWithBluetoothOff();
                    },
                    onSecondaryClick: () => { sidebarOptionsStack.shown.value = 2; },
                    setup: (btn, { subLabel }) => {
                        const sync = () => {
                            const enabled = Boolean(Bluetooth?.enabled);
                            const connectedCount = Bluetooth?.connected_devices?.length || 0;
                            btn.toggleClassName('a16-qs-tile-active', enabled);
                            if (!enabled) {
                                subLabel.label = 'Apagado';
                            } else if (connectedCount > 0) {
                                subLabel.label = `${connectedCount} conectado${connectedCount > 1 ? 's' : ''}`;
                            } else {
                                subLabel.label = 'Encendido';
                            }
                        };
                        sync();
                        btn.hook(Bluetooth, sync);
                    },
                }),
            ],
        }),
        // Row 2: Tema + Liquid Glass
        Box({
            homogeneous: true,
            className: 'spacing-h-5',
            children: [
                QuickTile({
                    iconWidget: themeIcon,
                    title: 'Tema',
                    subtitleInit: darkMode.value ? 'Oscuro' : 'Claro',
                    onClicked: () => { darkMode.value = !darkMode.value; },
                    onSecondaryClick: () => { sidebarOptionsStack.shown.value = 4; },
                    setup: (btn, { subLabel }) => {
                        const sync = () => {
                            const isDark = Boolean(darkMode.value);
                            btn.toggleClassName('a16-qs-tile-active', isDark);
                            themeIcon.label = isDark ? 'dark_mode' : 'light_mode';
                            subLabel.label = isDark ? 'Oscuro' : 'Claro';
                        };
                        sync();
                        btn.hook(darkMode, sync);
                    },
                }),
                QuickTile({
                    iconWidget: MaterialIcon('water_drop', 'norm', { className: 'a16-qs-icon' }),
                    title: 'Liquid Glass',
                    subtitleInit: 'Apagado',
                    onClicked: () => toggleLiquidGlass(),
                    onSecondaryClick: () => cycleLiquidGlassPreset(),
                    setup: (btn, { subLabel }) => {
                        const sync = () => {
                            const s = liquidGlassState.value || {};
                            const enabled = Boolean(s.enabled);
                            btn.toggleClassName('a16-qs-tile-active', enabled);
                            if (!enabled) {
                                subLabel.label = 'Apagado';
                            } else if (s.preset === 'clear') {
                                subLabel.label = 'Lente clara';
                            } else {
                                subLabel.label = `Esmerilado ${Math.round(s.frost ?? 50)}%`;
                            }
                        };
                        sync();
                        btn.hook(liquidGlassState, sync);
                    },
                }),
            ],
        }),
        // Row 3: No molestar + Editar Saturno
        Box({
            homogeneous: true,
            className: 'spacing-h-5',
            children: [
                QuickTile({
                    iconWidget: dndIcon,
                    title: 'No molestar',
                    subtitleInit: 'Activo',
                    onClicked: () => { Notifications.dnd = !Notifications.dnd; },
                    setup: (btn, { subLabel }) => {
                        const sync = () => {
                            const dnd = Boolean(Notifications.dnd);
                            btn.toggleClassName('a16-qs-tile-active', dnd);
                            dndIcon.label = dnd ? 'do_not_disturb_on' : 'notifications_active';
                            subLabel.label = dnd ? 'Silenciado' : 'Activo';
                        };
                        sync();
                        btn.hook(Notifications, sync);
                    },
                }),
                QuickTile({
                    iconWidget: MaterialIcon('tune', 'norm', { className: 'a16-qs-icon' }),
                    title: 'Editar Saturno',
                    subtitleInit: 'Normal',
                    onClicked: () => { globalThis.toggleEditMode?.(); },
                    onSecondaryClick: () => { sidebarOptionsStack.shown.value = 4; },
                    setup: (btn, { subLabel }) => {
                        const sync = () => {
                            const active = Boolean(editMode.value);
                            btn.toggleClassName('a16-qs-tile-active', active);
                            subLabel.label = active ? 'Editando' : 'Normal';
                        };
                        sync();
                        btn.hook(editMode, sync);
                    },
                }),
            ],
        }),
        // Row 4: Quick Share + AirDrop
        Box({
            homogeneous: true,
            className: 'spacing-h-5',
            children: [
                QuickTile({
                    iconWidget: MaterialIcon('share', 'norm', { className: 'a16-qs-icon' }),
                    title: 'Quick Share',
                    subtitleInit: 'Apagado',
                    onClicked: () => toggleQuickShare(),
                    onSecondaryClick: () => openQuickShare(),
                    setup: (btn, { subLabel }) => {
                        const sync = () => {
                            const s = quickShareState.value || {};
                            const active = Boolean(s.running && s.visible);
                            btn.toggleClassName('a16-qs-tile-active', active);
                            if (!s.installed) {
                                subLabel.label = 'No instalado';
                            } else if (active) {
                                subLabel.label = 'Visible';
                            } else if (s.running) {
                                subLabel.label = 'Oculto';
                            } else {
                                subLabel.label = 'Apagado';
                            }
                        };
                        sync();
                        btn.hook(quickShareState, sync);
                    },
                }),
                QuickTile({
                    iconWidget: MaterialIcon('podcasts', 'norm', { className: 'a16-qs-icon' }),
                    title: 'AirDrop',
                    subtitleInit: 'Apagado',
                    onClicked: () => toggleAirDrop(),
                    onSecondaryClick: () => openAirDropSend(),
                    setup: (btn, { subLabel }) => {
                        const sync = () => {
                            const s = airDropState.value || {};
                            const active = Boolean(s.active || s.state === 'starting');
                            btn.toggleClassName('a16-qs-tile-active', active);
                            if (!s.installed || !s.daemon_active) {
                                subLabel.label = 'Falta setup';
                            } else if (s.state === 'ready') {
                                subLabel.label = 'Visible (sin Wi-Fi)';
                            } else if (s.state === 'starting') {
                                subLabel.label = 'Iniciando…';
                            } else if (s.state === 'error') {
                                subLabel.label = 'Error';
                            } else {
                                subLabel.label = 'Apagado';
                            }
                        };
                        sync();
                        btn.hook(airDropState, sync);
                    },
                }),
            ],
        }),
    ],
});

const brightnessService = Brightness?.[0] || null;
const brightnessPctLabel = Label({
    className: 'a16-slider-pct txt-smaller',
    label: `${Math.round((brightnessService?.screen_value ?? 0.5) * 100)}%`,
});

const brightnessRow = Box({
    className: 'a16-slider-row spacing-h-5',
    children: [
        Button({
            className: 'a16-slider-iconbtn',
            tooltipText: 'Sincronizar brillo en todas las pantallas',
            setup: setupCursorHover,
            onClicked: () => {
                if (!brightnessService || !Array.isArray(Brightness)) return;
                const target = brightnessService.screen_value;
                Brightness.forEach((svc) => {
                    if (svc && svc !== brightnessService) svc.screen_value = target;
                });
            },
            child: MaterialIcon('light_mode', 'norm'),
        }),
        Slider({
            className: 'a16-slider',
            hexpand: true,
            drawValue: false,
            canFocus: false,
            min: 0.05,
            max: 1,
            step: 0.01,
            value: brightnessService?.screen_value ?? 0.5,
            onChange: ({ value }) => {
                brightnessPctLabel.label = `${Math.round(value * 100)}%`;
                if (!Array.isArray(Brightness)) return;
                Brightness.forEach((svc) => {
                    if (!svc) return;
                    if (typeof svc.setInteractive === 'function') svc.setInteractive(value);
                    else svc.screen_value = value;
                });
            },
            setup: (self) => {
                if (!brightnessService) return;
                self.hook(brightnessService, () => {
                    const next = brightnessService.screen_value ?? 0.5;
                    if (Math.abs(self.value - next) > 0.015) {
                        self.value = next;
                    }
                    brightnessPctLabel.label = `${Math.round(next * 100)}%`;
                });
            },
        }),
        brightnessPctLabel,
    ],
});

const volumeIcon = MaterialIcon('volume_up', 'norm');
const volumePctLabel = Label({
    className: 'a16-slider-pct txt-smaller',
    label: `${Math.round((Audio.speaker?.volume ?? 0) * 100)}%`,
});

const volumeRow = Box({
    className: 'a16-slider-row spacing-h-5',
    children: [
        Button({
            className: 'a16-slider-iconbtn',
            tooltipText: 'Silenciar audio',
            setup: setupCursorHover,
            onClicked: () => {
                if (Audio.speaker) Audio.speaker.is_muted = !Audio.speaker.is_muted;
            },
            child: volumeIcon,
        }),
        Slider({
            className: 'a16-slider',
            hexpand: true,
            drawValue: false,
            canFocus: false,
            min: 0,
            max: 1,
            step: 0.01,
            value: Audio.speaker?.volume ?? 0,
            onChange: ({ value }) => {
                if (Audio.speaker) Audio.speaker.volume = value;
                volumePctLabel.label = `${Math.round(value * 100)}%`;
            },
            setup: (self) => {
                const sync = () => {
                    const spk = Audio.speaker;
                    const vol = spk?.volume ?? 0;
                    const muted = Boolean(spk?.is_muted);
                    if (Math.abs(self.value - vol) > 0.015) {
                        self.value = vol;
                    }
                    volumeIcon.label = (muted || vol === 0) ? 'volume_off' : 'volume_up';
                    volumePctLabel.label = muted ? '0%' : `${Math.round(vol * 100)}%`;
                };
                sync();
                self.hook(Audio, sync, 'speaker-changed');
                self.hook(Audio, sync, 'changed');
            },
        }),
        volumePctLabel,
    ],
});

const slidersCard = Box({
    vertical: true,
    className: 'a16-sliders-card spacing-v-5',
    children: [
        brightnessRow,
        volumeRow,
    ],
});

const centerWidgets = [
    {
        name: 'Notificaciones',
        materialIcon: 'notifications',
        contentWidget: ModuleNotificationList,
    },
    {
        name: 'Audio',
        materialIcon: 'volume_up',
        contentWidget: ModuleAudioControls,
    },
    {
        name: 'Bluetooth',
        materialIcon: 'bluetooth',
        contentWidget: ModuleBluetooth,
    },
    {
        name: 'Wi-Fi',
        materialIcon: 'wifi',
        contentWidget: ModuleWifiNetworks,
    },
    {
        name: 'Rápido',
        materialIcon: 'tune',
        contentWidget: ModuleQuickAppearance,
    },
];

const LazyTab = (contentFn, isInitial = false) => {
    let loaded = false;
    const box = Box({
        vertical: true,
        hexpand: true,
        vexpand: true,
        attribute: {
            load: () => {
                if (loaded) return;
                loaded = true;
                const widget = contentFn();
                if (widget) {
                    box.add(widget);
                    box.show_all();
                }
            },
        },
    });

    if (isInitial) {
        box.attribute.load();
    }

    return box;
};

const tabBoxes = centerWidgets.map((api, i) => LazyTab(api.contentWidget, i === 0));

export const sidebarOptionsStack = ExpandingIconTabContainer({
    tabsHpack: 'center',
    tabSwitcherClassName: 'sidebar-icontabswitcher',
    icons: centerWidgets.map((api) => api.materialIcon),
    names: centerWidgets.map((api) => api.name),
    children: tabBoxes,
    onChange: (_self, id) => {
        if (tabBoxes[id]?.attribute?.load) {
            tabBoxes[id].attribute.load();
        }
    },
});

export default () => Box({
    vertical: true,
    vexpand: false,
    className: 'sidebar-right spacing-v-10',
    children: [
        headerBox,
        quickTogglesGrid,
        slidersCard,
        Box({
            className: 'sidebar-group a16-center-group',
            children: [
                sidebarOptionsStack,
            ],
        }),
    ],
    setup: (self) => self.on('key-press-event', (_widget, event) => {
        if (checkKeybind(event, userOptions.keybinds.sidebar.options.nextTab)) {
            sidebarOptionsStack.nextTab();
        } else if (checkKeybind(event, userOptions.keybinds.sidebar.options.prevTab)) {
            sidebarOptionsStack.prevTab();
        }
    }),
});
