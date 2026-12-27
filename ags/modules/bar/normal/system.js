// This is for the right pills of the bar.
import Widget from 'resource:///com/github/Aylur/ags/widget.js';
import * as Utils from 'resource:///com/github/Aylur/ags/utils.js';
const { Box, Label, Button, Overlay, Revealer, Scrollable, Stack, EventBox } = Widget;
const { exec, execAsync } = Utils;
const { Gdk, GLib } = imports.gi;
import Battery from 'resource:///com/github/Aylur/ags/service/battery.js';
import Hyprland from 'resource:///com/github/Aylur/ags/service/hyprland.js';
import { MaterialIcon } from '../../.commonwidgets/materialicon.js';
import { AnimatedCircProg } from "../../.commonwidgets/cairo_circularprogress.js";
import { WWO_CODE, WEATHER_SYMBOL, NIGHT_WEATHER_SYMBOL } from '../../.commondata/weather.js';
import { setupCursorHover } from '../../.widgetutils/cursorhover.js';
import TurboBattery from './turbobattery.js';
import { barState } from '../../../variables.js';
import { BarOrientation } from '../orientation.js';
import { OrientationSwitcher } from '../orientation_switcher.js';


const WEATHER_CACHE_FOLDER = `${GLib.get_user_cache_dir()}/ags/weather`;
Utils.exec(`mkdir -p ${WEATHER_CACHE_FOLDER}`);

const BarBatteryProgress = () => {
    const _updateProgress = (circprog) => { // Set circular progress value
        circprog.css = `font-size: ${Math.abs(Battery.percent)}px;`

        circprog.toggleClassName('bar-batt-circprog-low', Battery.percent <= userOptions.battery.low);
        circprog.toggleClassName('bar-batt-circprog-full', Battery.charged);
    }
    return AnimatedCircProg({
        className: `bar-batt-circprog ${userOptions.appearance.borderless ? 'bar-batt-circprog-borderless' : ''}`,
        vpack: 'center', hpack: 'center',
        extraSetup: (self) => self
            .hook(Battery, _updateProgress)
        ,
    })
}

const time = Variable('', {
    poll: [
        userOptions.time.interval,
        () => GLib.DateTime.new_now_local().format(userOptions.time.format || '%H:%M'),
    ],
});

const date = Variable('', {
    poll: [
        userOptions.time.dateInterval,
        () => {
            const now = GLib.DateTime.new_now_local();
            // Formato compacto para evitar que la barra quede gruesa/gorda
            return now.format('%a %d/%m');
        },
    ],
});

const hourVar = Variable('', {
    poll: [
        userOptions.time.interval,
        () => GLib.DateTime.new_now_local().format('%H'),
    ],
})

const minuteVar = Variable('', {
    poll: [
        userOptions.time.interval,
        () => GLib.DateTime.new_now_local().format('%M'),
    ],
})

const compactDateVar = Variable('', {
    poll: [
        userOptions.time.dateInterval,
        () => GLib.DateTime.new_now_local().format('%d/%m'),
    ],
})

const BarClock = (orientation = null) => {
    const orient = orientation instanceof BarOrientation ? orientation : new BarOrientation(barState);
    const horizontalClock = Widget.Box({
        vpack: 'center',
        className: 'spacing-h-4 bar-clock-box',
        children: [
            Widget.Label({
                className: 'bar-time',
                label: time.bind(),
            }),
            Widget.Label({
                className: 'txt-norm txt-onLayer1',
                label: '•',
            }),
            Widget.Label({
                className: 'txt-smallie bar-date',
                label: date.bind(),
            }),
        ],
    });

    const verticalClock = Widget.Box({
        vertical: true,
        hpack: 'center',
        vpack: 'center',
        className: 'spacing-v-2 bar-clock-box-vert',
        children: [
            Widget.Label({
                className: 'bar-time-vert txt-bold',
                label: hourVar.bind(),
            }),
            Widget.Label({
                className: 'bar-time-vert txt-bold',
                label: minuteVar.bind(),
            }),
            Widget.Label({
                className: 'txt-smaller bar-date-vert txt-subtext',
                label: compactDateVar.bind(),
            }),
        ],
    });

    const clockSwitcher = new OrientationSwitcher({
        orientation: orient,
        widgetType: 'clock',
        horizontal: horizontalClock,
        vertical: verticalClock,
    });

    return clockSwitcher.getWidget();
};

const UtilButton = ({ name, icon, onClicked }) => Button({
    vpack: 'center',
    tooltipText: name,
    onClicked: onClicked,
    className: `bar-util-btn ${userOptions.appearance.borderless ? 'bar-util-btn-borderless' : ''} icon-material txt-norm`,
    label: `${icon}`,
    setup: setupCursorHover
})

const Utilities = () => Box({
    hpack: 'center',
    className: 'spacing-h-4',
    children: [
        UtilButton({
            name: getString('Screen snip'), icon: 'screenshot_region', onClicked: () => {
                Utils.execAsync(`${App.configDir}/scripts/grimblast.sh copy area`)
                    .catch(print)
            }
        }),
        UtilButton({
            name: getString('Color picker'), icon: 'colorize', onClicked: () => {
                Utils.execAsync(['hyprpicker', '-a']).catch(print)
            }
        }),
        UtilButton({
            name: getString('Toggle on-screen keyboard'), icon: 'keyboard', onClicked: () => {
                if (typeof globalThis.toggleYogaBookDeck === 'function') {
                    globalThis.toggleYogaBookDeck();
                } else {
                    toggleWindowOnAllMonitors('osk');
                }
            }
        }),
    ]
})

const BarBattery = () => Box({
    className: 'spacing-h-4 bar-batt-txt',
    children: [
        Revealer({
            transitionDuration: userOptions.animations.durationSmall,
            revealChild: false,
            transition: 'slide_right',
            child: MaterialIcon('bolt', 'norm', { tooltipText: "Charging" }),
            setup: (self) => self.hook(Battery, revealer => {
                self.revealChild = Battery.charging;
            }),
        }),
        Label({
            className: 'txt-smallie',
            setup: (self) => self.hook(Battery, label => {
                label.label = `${Number.parseFloat(Battery.percent.toFixed(1))}%`;
            }),
        }),
        Overlay({
            child: Widget.Box({
                vpack: 'center',
                className: 'bar-batt',
                homogeneous: true,
                children: [
                    MaterialIcon('battery_full', 'small'),
                ],
                setup: (self) => self.hook(Battery, box => {
                    box.toggleClassName('bar-batt-low', Battery.percent <= userOptions.battery.low);
                    box.toggleClassName('bar-batt-full', Battery.charged);
                }),
            }),
            overlays: [
                BarBatteryProgress(),
            ]
        }),
    ]
});

const BarGroup = ({ child, orientation = null }) => {
    const orient = orientation instanceof BarOrientation ? orientation : new BarOrientation(barState);
    const innerBox = Widget.Box({
        hpack: 'center',
        vpack: 'center',
        className: `bar-group${userOptions.appearance.borderless ? '-borderless' : ''} bar-group-standalone bar-group-pad-system`,
        children: [child],
    });
    const outerBox = Widget.Box({
        hpack: 'center',
        vpack: 'center',
        className: 'bar-group-margin bar-sides',
        children: [innerBox],
    });
    orient.bind(outerBox, (spec) => {
        innerBox.toggleClassName('vertical', spec.vertical);
        outerBox.toggleClassName('vertical', spec.vertical);
    }, 'clock');
    return outerBox;
};


const switchToRelativeWorkspace = async (monitor, num) => {
    try {
        const Hyprland = (await import('resource:///com/github/Aylur/ags/service/hyprland.js')).default;
        const { getDynamicCount } = await import('./workspaces_hyprland.js');
        const base = monitor * 10;
        const monitors = Hyprland.monitors || [];
        const monObj = monitors.find(m => m.id === monitor) || monitors[monitor];
        const rawWs = monObj?.activeWorkspace?.id || (base + 1);
        const curLocal = (rawWs > base && rawWs <= base + 8) ? (rawWs - base) : 1;
        const count = getDynamicCount(monitor);
        const targetLocal = Math.max(1, Math.min(count, curLocal + num));
        if (targetLocal !== curLocal) {
            const monRef = monObj?.name ?? monitor;
            const targetWs = base + targetLocal;
            Hyprland.messageAsync(`dispatch focusmonitor ${monRef}`)
                .then(() => Hyprland.messageAsync(`dispatch workspace ${targetWs}`))
                .catch(print);
        }
    } catch {
        execAsync([`${App.configDir}/scripts/sway/swayToRelativeWs.sh`, `${num}`]).catch(print);
    }
}

const isSinglePrimaryPress = (event) => {
    if (!event || typeof event.get_event_type !== 'function') return true;
    const etype = event.get_event_type();
    return etype === Gdk.EventType.BUTTON_PRESS || etype === Gdk.EventType.TOUCH_END;
};

export default (monitor = 0, orientation = null) => {
    const orient = orientation instanceof BarOrientation ? orientation : new BarOrientation(barState);
    const mainBox = Widget.Box({
        hpack: 'center',
        vpack: 'center',
        className: 'spacing-h-4',
        children: [
            BarGroup({ child: BarClock(orient), orientation: orient }),
            TurboBattery(orient),
        ],
        setup: (self) => orient.bind(self, (spec) => {
            self.vertical = spec.vertical;
            self.toggleClassName('spacing-v-4', spec.vertical);
            self.toggleClassName('spacing-h-4', !spec.vertical);
        }, 'system'),
    });

    return Widget.EventBox({
        hpack: 'center',
        vpack: 'fill',
        onScrollUp: () => switchToRelativeWorkspace(monitor, -1),
        onScrollDown: () => switchToRelativeWorkspace(monitor, +1),
        onPrimaryClick: (_self, event) => {
            if (!isSinglePrimaryPress(event)) return true;
            if (globalThis.toggleControlCenter) {
                globalThis.toggleControlCenter(null, (Hyprland.monitors?.find(m => m.id === monitor)?.name || null));
            } else {
                execAsync(['bash', '-c', '/home/tur/.local/bin/saturno-settings --panel --toggle >/dev/null 2>&1 &']).catch(print);
            }
            return true;
        },
        setup: (self) => orient.bind(self, (spec) => {
            self.hpack = spec.hpack;
            self.vpack = spec.vpack;
        }, 'system'),
        child: mainBox,
    });
};
