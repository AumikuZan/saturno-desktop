import Widget from 'resource:///com/github/Aylur/ags/widget.js';
import SystemTray from 'resource:///com/github/Aylur/ags/service/systemtray.js';
import { barState } from '../../../variables.js';
import { BarOrientation } from '../orientation.js';
const { Box, Icon, Button, Revealer } = Widget;
const { Gravity } = imports.gi.Gdk;

const SysTrayItem = (item) => item.id !== null ? Button({
    className: 'bar-systray-item',
    child: Icon({ hpack: 'center' }).bind('icon', item, 'icon'),
    setup: (self) => self
        .hook(item, (self) => self.tooltipMarkup = item['tooltip-markup'])
    ,
    onPrimaryClick: (_, event) => item.activate(event),
    onSecondaryClick: (btn, event) => item.menu.popup_at_widget(btn, Gravity.SOUTH, Gravity.NORTH, null),
}) : null;

export const Tray = (props = {}) => {
    const { orientation = null, ...boxProps } = props;
    const orient = orientation instanceof BarOrientation ? orientation : new BarOrientation(barState);
    const trayContent = Box({
        className: 'margin-right-5 spacing-h-15',
        setup: (self) => {
            self.hook(SystemTray, () => {
                self.children = SystemTray.items.map(SysTrayItem);
                self.show_all();
            });
            orient.bind(self, (spec) => {
                self.vertical = spec.vertical;
                self.toggleClassName('spacing-v-5', spec.vertical);
                self.toggleClassName('spacing-h-15', !spec.vertical);
                self.toggleClassName('margin-bottom-5', spec.vertical);
                self.toggleClassName('margin-right-5', !spec.vertical);
            }, 'tray');
        },
    });
    const trayRevealer = Widget.Revealer({
        revealChild: true,
        transition: 'slide_left',
        transitionDuration: userOptions.animations.durationLarge,
        child: trayContent,
        setup: (self) => orient.bind(self, (spec) => {
            self.transition = spec.revealerTransition;
        }, 'tray'),
    });
    return Box({
        ...boxProps,
        hpack: 'center',
        children: [trayRevealer],
    });
}
