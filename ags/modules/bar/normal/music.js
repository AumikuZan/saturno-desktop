import Widget from 'resource:///com/github/Aylur/ags/widget.js';
import * as Utils from 'resource:///com/github/Aylur/ags/utils.js';
import Mpris from 'resource:///com/github/Aylur/ags/service/mpris.js';
import { barState } from '../../../variables.js';
import { BarOrientation } from '../orientation.js';
import { OrientationSwitcher } from '../orientation_switcher.js';

const { Box, Label, EventBox, Scrollable } = Widget;
const { execAsync } = Utils;

// Busca el reproductor Serpentium o toma el reproductor activo por defecto
const getPlayer = () => Mpris.getPlayer('serpentium') || Mpris.players[0] || null;

const TrackProgress = () => Widget.CircularProgress({
    className: 'bar-music-circprog',
    vpack: 'center',
    hpack: 'center',
    setup: (self) => self.hook(Mpris, () => {
        const player = getPlayer();
        if (!player) return;
        self.toggleClassName('bar-music-circprog-playing', player.playBackStatus === 'Playing');
    }),
});

const PlayStateIcon = () => Label({
    vpack: 'center',
    hpack: 'center',
    className: 'bar-music-playstate-txt txt-norm icon-material',
    setup: (self) => self.hook(Mpris, () => {
        const player = getPlayer();
        if (player && player.playBackStatus === 'Playing') {
            self.label = 'pause';
        } else {
            self.label = 'music_note';
        }
    }),
});

const TrackTitle = () => Label({
    className: 'txt-smallie bar-music-txt',
    truncate: 'end',
    maxWidthChars: 28,
    setup: (self) => self.hook(Mpris, () => {
        const player = getPlayer();
        if (player && player.trackTitle) {
            const artist = player.trackArtists.filter(Boolean).join(', ');
            self.label = artist ? `${player.trackTitle} • ${artist}` : player.trackTitle;
        } else {
            self.label = 'Serpentium';
        }
    }),
});

export default (orientation = null) => {
    const orient = orientation instanceof BarOrientation ? orientation : new BarOrientation(barState);
    const iconBox = Box({
        homogeneous: true,
        children: [Widget.Overlay({
            child: TrackProgress(),
            overlays: [PlayStateIcon()],
        })],
    });

    const horizontalView = Box({
        className: 'bar-group bar-group-standalone bar-group-pad-music spacing-h-10',
        children: [
            iconBox,
            TrackTitle(),
        ],
    });

    const verticalView = Box({
        className: 'bar-group bar-group-standalone bar-group-pad-music',
        hpack: 'center',
        vpack: 'center',
        children: [
            iconBox,
        ],
    });

    const musicSwitcher = new OrientationSwitcher({
        orientation: orient,
        widgetType: 'music',
        horizontal: horizontalView,
        vertical: verticalView,
    });

    return EventBox({
        onScrollUp: () => getPlayer()?.next(),
        onScrollDown: () => getPlayer()?.previous(),
        onPrimaryClick: () => {
            const player = getPlayer();
            if (player) {
                player.playPause();
            } else {
                execAsync(['bash', '-c', 'serpentium &']).catch(print);
            }
        },
        onSecondaryClick: () => getPlayer()?.next(),
        onMiddleClick: () => execAsync(['bash', '-c', 'serpentium &']).catch(print),
        child: Box({
            className: 'bar-group-margin bar-sides',
            children: [
                musicSwitcher.getWidget(),
            ],
        }),
    });
};
