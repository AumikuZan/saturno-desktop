import App from 'resource:///com/github/Aylur/ags/app.js';
import Widget from 'resource:///com/github/Aylur/ags/widget.js';
import * as Utils from 'resource:///com/github/Aylur/ags/utils.js';
const { Gdk } = imports.gi;

import Audio from 'resource:///com/github/Aylur/ags/service/audio.js';
import Hyprland from 'resource:///com/github/Aylur/ags/service/hyprland.js';
import SystemTray from 'resource:///com/github/Aylur/ags/service/systemtray.js';
const { execAsync } = Utils;
import Indicator from '../../../services/indicator.js';
import { StatusIcons } from '../../.commonwidgets/statusicons.js';
import { Tray } from "./tray.js";
import { BarBrightness } from "./brightness.js";
import { distance } from '../../.miscutils/mathfuncs.js';
import { barState } from '../../../variables.js';
import { BarOrientation } from '../orientation.js';

const OSD_DISMISS_DISTANCE = 10;

const isSinglePrimaryPress = (event) => {
    if (!event || typeof event.get_event_type !== 'function') return true;
    const etype = event.get_event_type();
    return etype === Gdk.EventType.BUTTON_PRESS || etype === Gdk.EventType.TOUCH_END;
};

const SeparatorDot = () => Widget.Revealer({
    transition: 'slide_left',
    revealChild: false,
    attribute: {
        'count': SystemTray.items.length,
        'update': (self, diff) => {
            self.attribute.count += diff;
            self.revealChild = (self.attribute.count > 0);
        }
    },
    child: Widget.Box({
        vpack: 'center',
        className: 'separator-circle',
    }),
    setup: (self) => self
        .hook(SystemTray, (self) => self.attribute.update(self, 1), 'added')
        .hook(SystemTray, (self) => self.attribute.update(self, -1), 'removed')
    ,
});

export default (monitor = 0, orientation = null) => {
    const orient = orientation instanceof BarOrientation ? orientation : new BarOrientation(barState);
    const barTray = Tray({ orientation: orient });
    const barBrightness = BarBrightness(monitor, orient);
    const handleOpenTab = (tab = null) => {
        const monitorName = Hyprland.monitors?.find(m => m.id === monitor)?.name || null;
        if (globalThis.toggleControlCenter) {
            globalThis.toggleControlCenter(tab, monitorName);
        } else {
            const tabArgs = tab ? ['--tab', String(tab)] : [];
            execAsync(['/home/tur/.local/bin/saturno-settings', '--panel', '--toggle', ...tabArgs]).catch(print);
        }
    };
    const barStatusIcons = StatusIcons({
        className: 'bar-statusicons bar-statusicons-split',
        setup: (self) => self.hook(App, (self, currentName, visible) => {
            if (currentName === 'sideright') {
                self.toggleClassName('bar-statusicons-active', visible);
            }
        }),
    }, monitor, {
        onItemClick: (tab) => handleOpenTab(tab),
    });
    const handlePrimaryToggle = (_self, event) => {
        if (!isSinglePrimaryPress(event)) return true;
        handleOpenTab(null);
        return true;
    };
    const SpaceRightInteractions = (child) => Widget.EventBox({
        vpack: 'fill',
        onPrimaryClick: handlePrimaryToggle,
        onSecondaryClick: () => execAsync(['bash', '-c', 'playerctl next || playerctl position `bc <<< "100 * $(playerctl metadata mpris:length) / 1000000 / 100"` &']).catch(print),
        onMiddleClick: () => execAsync('playerctl play-pause').catch(print),
        setup: (self) => self.on('button-press-event', (self, event) => {
            if (event.get_button()[1] === 8)
                execAsync('playerctl previous').catch(print)
        }).on('motion-notify-event', (self, event) => {
            Indicator.popup(-1);
        }),
        child: child,
    });
    const emptyArea = SpaceRightInteractions(Widget.Box({ hexpand: true, }));
    const indicatorArea = Widget.Box({
        vpack: 'fill',
        children: [
            SeparatorDot(),
            barStatusIcons
        ],
    });
    const actualContent = Widget.Box({
        hexpand: true,
        className: 'spacing-h-5 bar-spaceright',
        children: [
            emptyArea,
            barTray,
            indicatorArea,
            barBrightness
        ],
    });

    const cornerSpacing = SpaceRightInteractions(Widget.Box({ className: 'bar-corner-spacing' }));
    const rootBox = Widget.Box({
        children: [
            actualContent,
            cornerSpacing,
        ]
    });

    const applyOrientation = (spec = orient.resolve('spaceright')) => {
        const v = Boolean(spec.vertical);
        rootBox.vertical = v;
        rootBox.hpack = spec.rootHpack;
        actualContent.vertical = v;
        actualContent.hexpand = spec.hexpand;
        actualContent.vexpand = spec.vexpand;
        actualContent.hpack = spec.contentHpack;
        actualContent.toggleClassName('spacing-v-5', v);
        actualContent.toggleClassName('spacing-h-5', !v);

        emptyArea.hexpand = spec.hexpand;
        emptyArea.vexpand = spec.vexpand;
        emptyArea.hpack = v ? 'center' : 'fill';
        emptyArea.vpack = v ? 'center' : 'fill';
        emptyArea.child.hexpand = spec.hexpand;
        emptyArea.child.vexpand = spec.vexpand;
        emptyArea.child.hpack = v ? 'center' : 'fill';

        indicatorArea.hpack = spec.indicatorHpack;
        indicatorArea.vpack = spec.indicatorVpack;
        indicatorArea.vertical = v;
        indicatorArea.toggleClassName('spacing-v-4', v);

        cornerSpacing.visible = spec.showCornerSpacing;
    };

    orient.bind(rootBox, applyOrientation, 'spaceright');

    let scrollCursorX, scrollCursorY;
    return Widget.EventBox({
        vpack: 'fill',
        hpack: 'fill',
        onScrollUp: (self, event) => {
            if (!Audio.speaker) return;
            let _;
            [_, scrollCursorX, scrollCursorY] = event.get_coords();
            if (Audio.speaker.volume <= 0.09) Audio.speaker.volume += 0.01;
            else Audio.speaker.volume += 0.03;
            Indicator.popup(1);
        },
        onScrollDown: (self, event) => {
            if (!Audio.speaker) return;
            let _;
            [_, scrollCursorX, scrollCursorY] = event.get_coords();
            if (Audio.speaker.volume <= 0.09) Audio.speaker.volume -= 0.01;
            else Audio.speaker.volume -= 0.03;
            Indicator.popup(1);
        },
        setup: (self) => self.on('motion-notify-event', (self, event) => {
            const [_, cursorX, cursorY] = event.get_coords();
            if (distance(cursorX, cursorY, scrollCursorX, scrollCursorY) >= OSD_DISMISS_DISTANCE)
                Indicator.popup(-1);
        }),
        child: rootBox,
    });
}