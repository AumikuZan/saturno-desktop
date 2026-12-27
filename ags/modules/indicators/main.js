import Widget from 'resource:///com/github/Aylur/ags/widget.js';
import * as Utils from 'resource:///com/github/Aylur/ags/utils.js';
import Indicator from '../../services/indicator.js';
import { showMusicControls, showColorScheme } from '../../variables.js';
import userOptions from '../.configuration/user_options.js';
import IndicatorValues from './indicatorvalues.js';
import MusicControls from './musiccontrols.js';
import ColorScheme from './colorscheme.js';
import NotificationPopups from './notificationpopups.js';

export default (monitor = 0) => {
    let win = null;

    const indicatorValues = IndicatorValues(monitor);
    const musicControls = MusicControls();
    const colorScheme = ColorScheme();

    const hasActiveContent = () => {
        const hasNotifs = notificationPopups.get_children().length > 0 ||
            (notificationPopups.attribute?.map?.size ?? 0) > 0;
        return Boolean(
            hasNotifs ||
            indicatorValues.revealChild ||
            musicControls.revealChild ||
            colorScheme.revealChild
        );
    };

    const syncHideIfEmpty = () => {
        if (!win) return;
        if (!hasActiveContent()) {
            win.visible = false;
        }
    };

    const showRevealerInWindow = (revealer) => {
        if (!win || !revealer || revealer.is_destroyed) return;
        const animDur = userOptions?.animations?.durationLarge || 180;
        if (!win.visible) {
            // Reveal synchronously before mapping the Wayland layer surface so Frame 1
            // commits opaque pixels, avoiding GdkFrameClock freeze on transparent surfaces.
            revealer.transitionDuration = 0;
            revealer.revealChild = true;
            win.visible = true;
            Utils.timeout(50, () => {
                if (revealer && !revealer.is_destroyed) {
                    revealer.transitionDuration = animDur;
                }
            });
        } else {
            Utils.timeout(10, () => {
                if (revealer && !revealer.is_destroyed) {
                    revealer.revealChild = true;
                }
            });
        }

        // Self-healing guard if Wayland frame callbacks were throttled during a transition
        Utils.timeout(animDur + 80, () => {
            if (win && revealer && !revealer.is_destroyed && revealer.revealChild && !revealer.child_revealed) {
                revealer.transitionDuration = 0;
                win.visible = false;
                win.visible = true;
                Utils.timeout(50, () => {
                    if (revealer && !revealer.is_destroyed) {
                        revealer.transitionDuration = animDur;
                    }
                });
            }
        });
    };

    const notificationPopups = NotificationPopups({
        onPopupAdded: (newNotif) => showRevealerInWindow(newNotif),
        onPopupsChanged: () => syncHideIfEmpty(),
    });

    win = Widget.Window({
        name: `indicator${monitor}`,
        monitor,
        className: 'indicator',
        layer: 'overlay',
        visible: false,
        anchor: ['top'],
        margins: [6, 0, 0, 0],
        child: Widget.EventBox({
            onHover: () => { // make the widget hide when hovering
                Indicator.popup(-1);
            },
            child: Widget.Box({
                vertical: true,
                className: 'osd-window',
                css: 'min-height: 2px;',
                children: [
                    indicatorValues,
                    musicControls,
                    notificationPopups,
                    colorScheme,
                ]
            })
        }),
        setup: (self) => {
            win = self;
            const hideCheckDelay = (userOptions?.animations?.durationLarge || 180) + 40;
            self
                .hook(Indicator, (_, value) => {
                    if (value > -1) {
                        showRevealerInWindow(indicatorValues);
                    } else {
                        Utils.timeout(hideCheckDelay, syncHideIfEmpty);
                    }
                }, 'popup')
                .hook(showMusicControls, () => {
                    if (showMusicControls.value) {
                        showRevealerInWindow(musicControls);
                    } else {
                        Utils.timeout(hideCheckDelay, syncHideIfEmpty);
                    }
                })
                .hook(showColorScheme, () => {
                    if (showColorScheme.value) {
                        showRevealerInWindow(colorScheme);
                    } else {
                        Utils.timeout(hideCheckDelay, syncHideIfEmpty);
                    }
                });
            colorScheme.connect('notify::child-revealed', () => {
                if (!colorScheme.revealChild && !colorScheme.child_revealed) {
                    syncHideIfEmpty();
                }
            });
        },
    });

    return win;
};
