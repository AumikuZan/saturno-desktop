import App from 'resource:///com/github/Aylur/ags/app.js';
import Audio from 'resource:///com/github/Aylur/ags/service/audio.js';
import Widget from 'resource:///com/github/Aylur/ags/widget.js';
import * as Utils from 'resource:///com/github/Aylur/ags/utils.js';

import { MaterialIcon } from './materialicon.js';
import { setupCursorHover } from '../.widgetutils/cursorhover.js';
import Bluetooth from 'resource:///com/github/Aylur/ags/service/bluetooth.js';
import Network from 'resource:///com/github/Aylur/ags/service/network.js';
import Notifications from 'resource:///com/github/Aylur/ags/service/notifications.js';
import { languages } from './statusicons_languages.js';
import { barState } from '../../variables.js';
import {
    createAnimatedBarVector,
    drawBellVector,
    drawBluetoothVector,
    drawWifiVector,
} from '../bar/bar_animations.js';

// A guessing func to try to support langs not listed in data/languages.js
function isLanguageMatch(abbreviation, word) {
    const lowerAbbreviation = abbreviation.toLowerCase();
    const lowerWord = word.toLowerCase();
    let j = 0;
    for (let i = 0; i < lowerWord.length; i++) {
        if (lowerWord[i] === lowerAbbreviation[j]) {
            j++;
        }
        if (j === lowerAbbreviation.length) {
            return true;
        }
    }
    return false;
}

export const MicMuteIndicator = ({ onClick = null } = {}) => {
    const icon = MaterialIcon('mic_off', 'norm');
    const child = onClick
        ? Widget.Button({
            className: 'bar-statusicon-btn',
            canFocus: false,
            hpack: 'center',
            vpack: 'center',
            tooltipText: 'Micrófono silenciado · Click: abrir Audio',
            onClicked: () => onClick('audio'),
            setup: (self) => {
                setupCursorHover(self);
                self.on('button-press-event', () => false);
            },
            child: icon,
        })
        : icon;
    return Widget.Revealer({
        transition: 'slide_left',
        transitionDuration: userOptions.animations.durationSmall,
        revealChild: false,
        setup: (self) => self
            .hook(Audio, (self) => {
                self.revealChild = Audio.microphone?.stream?.isMuted;
            })
            .hook(barState, (self) => {
                const v = barState.value?.pos === 'left' || barState.value?.pos === 'right';
                self.transition = v ? 'slide_down' : 'slide_left';
            })
        ,
        child,
    });
};

export const NotificationIndicator = (notifCenterName = 'sideright', animated = false, { onClick = null } = {}) => {
    const countLabel = Widget.Label({
        className: 'txt-small titlefont',
        label: '0',
    });

    const bellCtrl = animated
        ? createAnimatedBarVector({ size: 18, className: 'txt-norm bar-anim-bell', drawFn: drawBellVector, durationMs: 560 })
        : null;
    const bellIcon = bellCtrl ? bellCtrl.widget : MaterialIcon('notifications', 'norm');

    const contentBox = Widget.Box({
        className: 'spacing-h-3',
        hpack: 'center',
        vpack: 'center',
        children: [
            bellIcon,
            countLabel,
        ]
    });

    const innerWidget = onClick
        ? Widget.Button({
            className: 'bar-statusicon-btn',
            canFocus: false,
            hpack: 'center',
            vpack: 'center',
            tooltipText: 'Notificaciones · Click: abrir Notificaciones',
            onClicked: () => {
                bellCtrl?.trigger('click', 520);
                onClick('notifications');
            },
            setup: (self) => {
                setupCursorHover(self);
                self.on('enter-notify-event', () => {
                    bellCtrl?.trigger('hover', 520);
                    return false;
                });
            },
            child: contentBox,
        })
        : contentBox;

    let lastCount = -1;
    const syncIndicator = (revealer) => {
        const count = (Notifications.notifications || []).filter(Boolean).length;
        countLabel.label = `${count}`;
        revealer.revealChild = count > 0 && !Notifications.dnd;
        if (onClick && innerWidget?.tooltipText !== undefined) {
            innerWidget.tooltipText = count === 1
                ? '1 notificación · Click: abrir Notificaciones'
                : `${count} notificaciones · Click: abrir Notificaciones`;
        }
        if (bellCtrl) {
            bellCtrl.setState({ muted: Boolean(Notifications.dnd), count });
            if (lastCount >= 0 && count > lastCount && !Notifications.dnd) {
                bellCtrl.trigger('notify', 620);
            }
        }
        lastCount = count;
    };

    const widget = Widget.Revealer({
        transition: 'slide_left',
        transitionDuration: userOptions.animations.durationSmall,
        revealChild: false,
        setup: (self) => {
            syncIndicator(self);
            self
                .hook(Notifications, (s) => syncIndicator(s), 'changed')
                .hook(Notifications, (s) => syncIndicator(s), 'notified')
                .hook(Notifications, (s) => syncIndicator(s), 'dismissed')
                .hook(Notifications, (s) => syncIndicator(s), 'closed')
                .hook(Notifications, (s) => syncIndicator(s), 'notify::dnd')
                .hook(barState, (s) => {
                    const v = barState.value?.pos === 'left' || barState.value?.pos === 'right';
                    s.transition = v ? 'slide_down' : 'slide_left';
                    contentBox.vertical = v;
                    contentBox.hpack = 'center';
                    contentBox.vpack = 'center';
                });
        },
        child: innerWidget,
    });
    if (bellCtrl) widget._triggerAnim = bellCtrl.trigger;
    return widget;
}

export const BluetoothIndicator = (animated = false) => {
    if (animated) {
        const btCtrl = createAnimatedBarVector({
            size: 18,
            className: 'txt-norm bar-anim-bt',
            drawFn: drawBluetoothVector,
            durationMs: 420,
            initialState: { enabled: false, connected: false },
        });
        let prevState = '';
        const wrap = Widget.Box({
            hpack: 'center',
            vpack: 'center',
            child: btCtrl.widget,
            setup: (self) => self.hook(Bluetooth, () => {
                const enabled = Boolean(Bluetooth.enabled);
                const connected = (Bluetooth.connected_devices?.length || 0) > 0;
                const key = `${enabled}:${connected}`;
                btCtrl.setState({ enabled, connected });
                if (prevState && prevState !== key) btCtrl.trigger('pulse', 460);
                prevState = key;
            }),
        });
        wrap._triggerAnim = btCtrl.trigger;
        return wrap;
    }
    return Widget.Stack({
        transition: 'slide_up_down',
        transitionDuration: userOptions.animations.durationSmall,
        children: {
            'disabled': Widget.Label({ className: 'txt-norm icon-material', label: 'bluetooth_disabled' }),
            'enabled': Widget.Label({ className: 'txt-norm icon-material', label: 'bluetooth' }),
            'connected': Widget.Label({ className: 'txt-norm icon-material', label: 'bluetooth_connected' }),
        },
        setup: (self) =>
            self.hook(Bluetooth, (stack) => {
                if (!Bluetooth.enabled) {
                    stack.shown = 'disabled';
                } else if (Bluetooth.connected_devices.length === 0) {
                    stack.shown = 'enabled';
                } else if (Bluetooth.connected_devices.length > 0) {
                    stack.shown = 'connected';
                }
            }),
    });
};

const BluetoothDevices = () => Widget.Box({
    className: 'spacing-h-5',
    setup: self => self
        .hook(Bluetooth, self => {
            const v = barState.value?.pos === 'left' || barState.value?.pos === 'right';
            self.children = Bluetooth.connected_devices.map((device) => {
                return Widget.Box({
                    className: `bar-bluetooth-device ${v ? 'spacing-v-2' : 'spacing-h-5'}`,
                    vpack: 'center',
                    hpack: 'center',
                    vertical: v,
                    tooltipText: device.name,
                    children: [
                        Widget.Icon(`${device.iconName}-symbolic`),
                        ...(device.batteryPercentage ? [Widget.Label({
                            className: 'txt-smallie',
                            label: `${device.batteryPercentage}`,
                            setup: (self) => {
                                self.hook(device, (self) => {
                                    self.label = `${device.batteryPercentage}`;
                                }, 'notify::batteryPercentage');
                            }
                        })] : []),
                    ]
                });
            });
            self.visible = Bluetooth.connected_devices.length > 0;
        }, 'notify::connected-devices')
        .hook(barState, self => {
            const v = barState.value?.pos === 'left' || barState.value?.pos === 'right';
            self.vertical = v;
            self.hpack = 'center';
            self.toggleClassName('spacing-v-2', v);
            self.toggleClassName('spacing-h-5', !v);
        }),
});

const NetworkWiredIndicator = () => Widget.Stack({
    transition: 'slide_up_down',
    transitionDuration: userOptions.animations.durationSmall,
    children: {
        'fallback': SimpleNetworkIndicator(),
        'unknown': Widget.Label({ className: 'txt-norm icon-material', label: 'wifi_off' }),
        'disconnected': Widget.Label({ className: 'txt-norm icon-material', label: 'signal_wifi_off' }),
        'connected': Widget.Label({ className: 'txt-norm icon-material', label: 'lan' }),
        'connecting': Widget.Label({ className: 'txt-norm icon-material', label: 'settings_ethernet' }),
    },
    setup: (self) => self.hook(Network, stack => {
        if (!Network.wired)
            return;

        const { internet } = Network.wired;
        if (['connecting', 'connected'].includes(internet))
            stack.shown = internet;
        else if (Network.connectivity !== 'full')
            stack.shown = 'disconnected';
        else
            stack.shown = 'fallback';
    }),
});

const SimpleNetworkIndicator = () => Widget.Icon({
    setup: (self) => self.hook(Network, self => {
        const icon = Network[Network.primary || 'wifi']?.iconName;
        self.icon = icon || '';
        self.visible = icon;
    }),
});

const NetworkWifiIndicator = (animated = false) => {
    if (animated) {
        const wfCtrl = createAnimatedBarVector({
            size: 18,
            className: 'txt-norm bar-anim-wifi',
            drawFn: drawWifiVector,
            durationMs: 520,
            initialState: { enabled: true, connected: false, bars: 0 },
        });
        let prevKey = '';
        const calcBars = (wifi) => {
            if (!wifi?.enabled) return 0;
            const connected = wifi.internet === 'connected' || wifi.state === 'activated';
            if (!connected) return 0;
            const strength = Number(wifi.strength || 0);
            if (strength >= 75) return 4;
            if (strength >= 50) return 3;
            if (strength >= 25) return 2;
            return 1;
        };
        const syncWifi = () => {
            const wifi = Network.wifi;
            if (!wifi) return;
            const enabled = Boolean(wifi.enabled);
            const connected = wifi.internet === 'connected' || wifi.state === 'activated';
            const bars = calcBars(wifi);
            const key = `${enabled}:${connected}:${bars}`;
            wfCtrl.setState({ enabled, connected, bars });
            if (prevKey && prevKey !== key) wfCtrl.trigger('pulse', 560);
            prevKey = key;
        };
        const wrap = Widget.Box({
            hpack: 'center',
            vpack: 'center',
            child: wfCtrl.widget,
            setup: (self) => {
                syncWifi();
                self.hook(Network, syncWifi);
                if (Network.wifi && typeof Network.wifi.connect === 'function') {
                    for (const sig of ['notify::strength', 'notify::enabled', 'notify::internet', 'notify::state']) {
                        try { self.hook(Network.wifi, syncWifi, sig); } catch (_) {}
                    }
                }
            },
        });
        wrap._triggerAnim = wfCtrl.trigger;
        return wrap;
    }
    return Widget.Stack({
        transition: 'slide_up_down',
        transitionDuration: userOptions.animations.durationSmall,
        children: {
            'disabled': Widget.Label({ className: 'txt-norm icon-material', label: 'signal_wifi_off' }),
			'disconnected': Widget.Label({
				className: 'txt-norm icon-material',
				label: 'signal_wifi_statusbar_not_connected',
			}),
            'connecting': Widget.Label({ className: 'txt-norm icon-material', label: 'settings_ethernet' }),
            '0': Widget.Label({ className: 'txt-norm icon-material', label: 'signal_wifi_0_bar' }),
            '1': Widget.Label({ className: 'txt-norm icon-material', label: 'network_wifi_1_bar' }),
            '2': Widget.Label({ className: 'txt-norm icon-material', label: 'network_wifi_2_bar' }),
            '3': Widget.Label({ className: 'txt-norm icon-material', label: 'network_wifi_3_bar' }),
            '4': Widget.Label({ className: 'txt-norm icon-material', label: 'signal_wifi_4_bar' }),
        },
        setup: (self) => self.hook(Network, (stack) => {
            if (!Network.wifi) {
                return;
            }
            if (!Network.wifi.enabled) {
                stack.shown = 'disabled';
            } else if (Network.wifi.internet == 'connected') {
                stack.shown = String(Math.ceil(Network.wifi.strength / 25));
            } else if (['disconnected', 'connecting'].includes(Network.wifi.internet)) {
                stack.shown = Network.wifi.internet;
            }
        }),
    });
};

export const NetworkIndicator = (animated = false) => {
    const wifiWidget = NetworkWifiIndicator(animated);
    const stack = Widget.Stack({
        transition: 'slide_up_down',
        transitionDuration: userOptions.animations.durationSmall,
        children: {
            'fallback': SimpleNetworkIndicator(),
            'wifi': wifiWidget,
            'wired': NetworkWiredIndicator(),
        },
        setup: (self) => self.hook(Network, st => {
            if (!Network.primary) {
                st.shown = 'wifi';
                return;
            }
            const primary = Network.primary || 'fallback';
            if (['wifi', 'wired'].includes(primary))
                st.shown = primary;
            else
                st.shown = 'fallback';
        }),
    });
    if (wifiWidget?._triggerAnim) stack._triggerAnim = wifiWidget._triggerAnim;
    return stack;
};

const HyprlandXkbKeyboardLayout = async ({ useFlag } = {}) => {
    try {
        const Hyprland = (await import('resource:///com/github/Aylur/ags/service/hyprland.js')).default;
        var languageStackArray = [];

        const updateCurrentKeyboards = () => {
            var initLangs = [];
            JSON.parse(Utils.exec('hyprctl -j devices')).keyboards
                .forEach(keyboard => {
                    initLangs.push(...keyboard.layout.split(',').map(lang => lang.trim()));
                });
            initLangs = [...new Set(initLangs)];
            languageStackArray = Array.from({ length: initLangs.length }, (_, i) => {
                const lang = languages.find(lang => lang.layout == initLangs[i]);
                // if (!lang) return [
                //     initLangs[i],
                //     Widget.Label({ label: initLangs[i] })
                // ];
                // return [
                //     lang.layout,
                //     Widget.Label({ label: (useFlag ? lang.flag : lang.layout) })
                // ];
                // Object
                if (!lang) return {
                    [initLangs[i]]: Widget.Label({ label: initLangs[i] })
                };
                return {
                    [lang.layout]: Widget.Label({ label: (useFlag ? lang.flag : lang.layout) })
                };
            });
        };
        updateCurrentKeyboards();
        const widgetRevealer = Widget.Revealer({
            transition: 'slide_left',
            transitionDuration: userOptions.animations.durationSmall,
            revealChild: languageStackArray.length > 1,
        });
        const widgetKids = {
            ...languageStackArray.reduce((obj, lang) => {
                return { ...obj, ...lang };
            }, {}),
            'undef': Widget.Label({ label: '?' }),
        }
        const widgetContent = Widget.Stack({
            transition: 'slide_up_down',
            transitionDuration: userOptions.animations.durationSmall,
            children: widgetKids,
            setup: (self) => self.hook(Hyprland, (stack, kbName, layoutName) => {
                if (!kbName) {
                    return;
                }
                var lang = languages.find(lang => layoutName.includes(lang.name));
                if (lang) {
                    widgetContent.shown = lang.layout;
                }
                else { // Attempt to support langs not listed
                    lang = languageStackArray.find(lang => isLanguageMatch(lang[0], layoutName));
                    if (!lang) stack.shown = 'undef';
                    else stack.shown = lang[0];
                }
            }, 'keyboard-layout'),
        });
        widgetRevealer.child = widgetContent;
        return widgetRevealer;
    } catch {
        return null;
    }
}

const OptionalKeyboardLayout = async () => {
    try {
        return await HyprlandXkbKeyboardLayout({ useFlag: userOptions.appearance.keyboardUseFlag });
    } catch {
        return null;
    }
};
const createKeyboardLayoutInstances = async () => {
    const Hyprland = (await import('resource:///com/github/Aylur/ags/service/hyprland.js')).default;
    const monitorsCount = Hyprland.monitors.length
    const instances = await Promise.all(
        Array.from({ length: monitorsCount }, () => OptionalKeyboardLayout())
    );

    return instances;
};
const optionalKeyboardLayoutInstances = await createKeyboardLayoutInstances()

export const StatusIcons = (props = {}, monitor = 0, { onItemClick = null } = {}) => {
    const notifInd = NotificationIndicator('sideright', true, { onClick: onItemClick });
    const netInd = NetworkIndicator(true);
    const btInd = BluetoothIndicator(true);
    const bluetoothDevices = BluetoothDevices();
    const bluetoothBox = Widget.Box({
        className: 'spacing-h-5',
        hpack: 'center',
        vpack: 'center',
        children: [btInd, bluetoothDevices],
    });

    const netItem = onItemClick
        ? Widget.Button({
            className: 'bar-statusicon-btn',
            canFocus: false,
            hpack: 'center',
            vpack: 'center',
            tooltipText: 'Red / Wi-Fi · Click: abrir Wi-Fi',
            onClicked: () => {
                netInd?._triggerAnim?.('click', 480);
                onItemClick('network');
            },
            setup: (self) => {
                setupCursorHover(self);
                self.on('enter-notify-event', () => {
                    netInd?._triggerAnim?.('hover', 480);
                    return false;
                });
                self.hook(Network, () => {
                    const wifi = Network.wifi;
                    if (Network.primary === 'wired') {
                        self.tooltipText = 'Ethernet conectado · Click: abrir Red / Wi-Fi';
                    } else if (!wifi?.enabled) {
                        self.tooltipText = 'Wi-Fi desactivado · Click: abrir Wi-Fi';
                    } else if (wifi.internet === 'connected') {
                        const ssid = wifi.ssid || 'Wi-Fi';
                        self.tooltipText = `${ssid} (${wifi.strength || 0}%) · Click: abrir Wi-Fi`;
                    } else {
                        self.tooltipText = 'Wi-Fi sin conexión · Click: abrir Wi-Fi';
                    }
                });
            },
            child: netInd,
        })
        : netInd;

    const btItem = onItemClick
        ? Widget.Button({
            className: 'bar-statusicon-btn',
            canFocus: false,
            hpack: 'center',
            vpack: 'center',
            tooltipText: 'Bluetooth · Click: abrir Bluetooth',
            onClicked: () => {
                btInd?._triggerAnim?.('click', 460);
                onItemClick('bluetooth');
            },
            setup: (self) => {
                setupCursorHover(self);
                self.on('enter-notify-event', () => {
                    btInd?._triggerAnim?.('hover', 460);
                    return false;
                });
                self.hook(Bluetooth, () => {
                    if (!Bluetooth.enabled) {
                        self.tooltipText = 'Bluetooth desactivado · Click: abrir Bluetooth';
                    } else if (Bluetooth.connected_devices?.length > 0) {
                        const names = Bluetooth.connected_devices.map(d => d.name).filter(Boolean).join(', ');
                        self.tooltipText = `Bluetooth: ${names || `${Bluetooth.connected_devices.length} conectado(s)`} · Click: abrir Bluetooth`;
                    } else {
                        self.tooltipText = 'Bluetooth activado · Click: abrir Bluetooth';
                    }
                });
            },
            child: bluetoothBox,
        })
        : bluetoothBox;

    const innerBox = Widget.Box({
        className: onItemClick ? 'spacing-h-2' : 'spacing-h-15',
        hpack: 'center',
        children: [
            MicMuteIndicator({ onClick: onItemClick }),
            optionalKeyboardLayoutInstances[monitor],
            notifInd,
            netItem,
            btItem,
        ].filter(Boolean),
    });

    const mainBox = Widget.Box({
        ...props,
        hpack: 'center',
        children: [innerBox],
    });

    mainBox._triggerBarIcons = (kind = 'hover') => {
        notifInd?._triggerAnim?.(kind);
        netInd?._triggerAnim?.(kind);
        btInd?._triggerAnim?.(kind);
    };

    const apply = () => {
        const v = barState.value?.pos === 'left' || barState.value?.pos === 'right';
        mainBox.vertical = v;
        mainBox.hpack = 'center';

        innerBox.vertical = v;
        innerBox.hpack = 'center';
        innerBox.toggleClassName(onItemClick ? 'spacing-v-2' : 'spacing-v-5', v);
        innerBox.toggleClassName(onItemClick ? 'spacing-h-2' : 'spacing-h-15', !v);

        bluetoothBox.vertical = v;
        bluetoothBox.hpack = 'center';
        bluetoothBox.toggleClassName('spacing-v-2', v);
        bluetoothBox.toggleClassName('spacing-h-5', !v);
    };

    mainBox.hook(barState, apply);
    apply();

    return mainBox;
};
