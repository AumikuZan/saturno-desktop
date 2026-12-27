"use strict";
import './modules/.widgethacks/touchfix.js';
// Import
import Gdk from 'gi://Gdk';
import GLib from 'gi://GLib';
import App from 'resource:///com/github/Aylur/ags/app.js'
import * as Utils from 'resource:///com/github/Aylur/ags/utils.js'
// Stuff
import userOptions from './modules/.configuration/user_options.js';
import { firstRunWelcome, startBatteryWarningService } from './services/messages.js';
import { startAutoDarkModeService } from './services/darkmode.js';
import { initLiquidGlassService } from './services/liquidglass.js';
// Widgets
import { Bar, BarCornerTopleft, BarCornerTopright, ExtraBarWindow } from './modules/bar/main.js';
import { AppDock } from './modules/bar/appdock.js';
import { getConfiguredBarIds, getInitialExtraBarState } from './modules/bar/positions.js';
import Variable from 'resource:///com/github/Aylur/ags/variable.js';
import Cheatsheet from './modules/cheatsheet/main.js';

import Corner from './modules/screencorners/main.js';
import Crosshair from './modules/crosshair/main.js';
import Indicator from './modules/indicators/main.js';
import Osk from './modules/onscreenkeyboard/main.js';
import Overview from './modules/overview/main.js';
import Session from './modules/session/main.js';
import SideLeft from './modules/sideleft/main.js';
// SideRight migrated to GTK4 Turing Control Center (`saturno-settings --panel`)
// import SideRight from './modules/sideright/main.js';
import YogaBookDeck from './modules/yogabookdeck/main.js';
import { COMPILED_STYLE_DIR, setupStylesSync, compileAndApplyStylesAsync, refreshAllWidgetStyles } from './init.js';

const range = (length, start = 1) => Array.from({ length }, (_, i) => i + start);
function forMonitors(widget) {
    const n = Gdk.Display.get_default()?.get_n_monitors() || 1;
    return range(n, 0).map(widget).flat(1);
}
function forMonitorsAsync(widget) {
    const n = Gdk.Display.get_default()?.get_n_monitors() || 1;
    return Promise.all(range(n, 0).map((i) => widget(i)))
        .then(() => refreshAllWidgetStyles())
        .catch(print);
}

// Start stuff
setupStylesSync();
initLiquidGlassService().catch(print);
startAutoDarkModeService().catch(print);
firstRunWelcome().catch(print);
startBatteryWarningService().catch(print);

function hasYogaBookDeck() {
    const envFlag = GLib.getenv('TURING_HAS_YOGABOOK_DECK');
    if (envFlag === '1') return true;
    if (envFlag === '0') return false;
    const nMonitors = Gdk.Display.get_default()?.get_n_monitors() || 1;
    if (nMonitors < 2) return false;
    try {
        const [ok, bytes] = GLib.file_get_contents('/sys/class/dmi/id/product_name');
        if (ok && bytes) {
            const product = new TextDecoder('utf-8').decode(bytes);
            return /yoga.*book|82yq|83ff/i.test(product);
        }
    } catch (_) {}
    return false;
}

const Windows = () => [
    // forMonitors(DesktopBackground),
    forMonitors(Crosshair),
    Overview(),
    forMonitors(Indicator),
    forMonitors(Cheatsheet),
    SideLeft(),
    // SideRight(), // Offloaded to saturno-settings --panel (GTK4)
    ...(hasYogaBookDeck() ? [YogaBookDeck(1)] : []),
    forMonitors(Osk),
    forMonitors(Session),
    ...(userOptions.appearance.fakeScreenRounding !== 0 ? [
        forMonitors((id) => Corner(id, 'top left', true)),
        forMonitors((id) => Corner(id, 'top right', true)),
        forMonitors((id) => Corner(id, 'bottom left', true)),
        forMonitors((id) => Corner(id, 'bottom right', true)),
    ] : []),
    ...(userOptions.appearance.barRoundCorners ? [
        forMonitors(BarCornerTopleft),
        forMonitors(BarCornerTopright),
    ] : []),
];

const CLOSE_ANIM_TIME = 210; // Longer than actual anim time to make sure widgets animate fully
const closeWindowDelays = {}; // For animations
for (let i = 0; i < (Gdk.Display.get_default()?.get_n_monitors() || 1); i++) {
    closeWindowDelays[`osk${i}`] = CLOSE_ANIM_TIME;
}

App.config({
    css: `${COMPILED_STYLE_DIR}/style.css`,
    stackTraceOnError: true,
    closeWindowDelay: closeWindowDelays,
    windows: Windows().flat(1),
});

// Background Sass compilation to refresh styles asynchronously without blocking cold boot
compileAndApplyStylesAsync(true).catch(print);

// Stuff that don't need to be toggled. And they're async so ugh...
const configuredBars = getConfiguredBarIds();
forMonitorsAsync(Bar);
if (configuredBars.includes('dock')) {
    forMonitorsAsync(AppDock);
}
for (const barId of configuredBars) {
    if (barId === 'bar' || barId === 'dock') continue;
    const stateVar = Variable(getInitialExtraBarState(barId));
    const mNum = /^bar(\d+)$/.exec(barId);
    const label = mNum ? `Barra ${mNum[1]}` : barId;
    forMonitorsAsync((mon) => ExtraBarWindow(barId, mon, stateVar, label));
}
// Bar().catch(print); // Use this to debug the bar. Single monitor only.

