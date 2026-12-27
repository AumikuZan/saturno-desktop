import Gio from 'gi://Gio';
import GLib from 'gi://GLib';
import Hyprland from 'resource:///com/github/Aylur/ags/service/hyprland.js';
import Service from 'resource:///com/github/Aylur/ags/service.js';
import * as Utils from 'resource:///com/github/Aylur/ags/utils.js';
const { exec, execAsync } = Utils;

import { clamp } from '../modules/.miscutils/mathfuncs.js';

function findBacklightDeviceForMonitor(monitorName) {
    try {
        const dir = GLib.Dir.open('/sys/class/backlight', 0);
        let entry;
        let fallback = null;
        while ((entry = dir.read_name()) !== null) {
            if (!fallback) fallback = entry;
            const fullPath = `/sys/class/backlight/${entry}`;
            try {
                const target = GLib.file_read_link(fullPath);
                if (monitorName && target && target.includes(`-${monitorName}/`)) {
                    dir.close();
                    return entry;
                }
            } catch (_e) { }
        }
        dir.close();
        return fallback;
    } catch (_e) {
        return null;
    }
}

class BrightnessServiceBase extends Service {
    static {
        Service.register(
            this,
            { 'screen-changed': ['float'], },
            { 'screen-value': ['float', 'rw'], },
        );
    }

    _screenValue = 0;
    monitorName = '';
    deviceName = null;
    _lastLocalWriteUs = 0;

    // the getter has to be in snake_case
    get screen_value() { return this._screenValue; }

    // the setter has to be in snake_case too
    set screen_value(percent) {
        percent = clamp(percent, 0.01, 1);
        this._screenValue = percent;
        this._lastLocalWriteUs = GLib.get_monotonic_time();

        this._applyHardwareBrightness(percent, () => {
            this.emit('screen-changed', this._screenValue);
            this.notify('screen-value');
        });
    }

    // Fast path for continuous touch/mouse slider dragging (no OSD timer spam or echo jitter)
    setInteractive(percent) {
        percent = clamp(percent, 0.01, 1);
        this._screenValue = percent;
        this._lastLocalWriteUs = GLib.get_monotonic_time();
        this._applyHardwareBrightness(percent, null);
    }

    commitInteractive() {
        this._lastLocalWriteUs = GLib.get_monotonic_time();
        this.emit('screen-changed', this._screenValue);
        this.notify('screen-value');
    }

    _applyHardwareBrightness(percent, onDone) {
        Utils.execAsync(this.setBrightnessCmd(percent))
            .then(() => { if (onDone) onDone(); })
            .catch(print);
    }

    // overwriting connectWidget method, lets you
    // change the default event that widgets connect to
    connectWidget(widget, callback, event = 'screen-changed') {
        super.connectWidget(widget, callback, event);
    }
}

class BrightnessCtlService extends BrightnessServiceBase {
    static {
        Service.register(this);
    }

    constructor(deviceName = null, monitorName = '') {
        super();
        this.deviceName = deviceName;
        this.monitorName = monitorName;
        this._max = 400;
        this._dbusBusy = false;
        this._pendingRaw = null;
        this._pendingCallbacks = [];
        this._lastSentRaw = -1;
        this._syncFromSysfs();

        if (this.deviceName) {
            const brightnessPath = `/sys/class/backlight/${this.deviceName}/brightness`;
            if (GLib.file_test(brightnessPath, GLib.FileTest.EXISTS)) {
                Utils.monitorFile(brightnessPath, () => {
                    // Ignore sysfs echo events caused by our own interactive writes
                    if (GLib.get_monotonic_time() - this._lastLocalWriteUs < 300000) {
                        return;
                    }
                    this._syncFromSysfs(true);
                });
            }
        }
    }

    _devArgs() {
        return this.deviceName ? `-d ${this.deviceName}` : '';
    }

    _applyHardwareBrightness(percent, onDone) {
        if (!this.deviceName) {
            super._applyHardwareBrightness(percent, onDone);
            return;
        }

        const rawTarget = Math.max(2, Math.min(this._max, Math.round(percent * this._max)));
        if (rawTarget === this._lastSentRaw && !this._dbusBusy) {
            if (onDone) onDone();
            return;
        }

        this._pendingRaw = rawTarget;
        if (onDone) this._pendingCallbacks.push(onDone);
        this._flushDbusBrightness();
    }

    _flushDbusBrightness() {
        if (this._dbusBusy || this._pendingRaw === null) return;

        const raw = this._pendingRaw;
        const callbacks = this._pendingCallbacks;
        this._pendingRaw = null;
        this._pendingCallbacks = [];
        this._dbusBusy = true;
        this._lastSentRaw = raw;

        Gio.DBus.system.call(
            'org.freedesktop.login1',
            '/org/freedesktop/login1/session/auto',
            'org.freedesktop.login1.Session',
            'SetBrightness',
            new GLib.Variant('(ssu)', ['backlight', this.deviceName, raw]),
            null,
            Gio.DBusCallFlags.NONE,
            500,
            null,
            (conn, res) => {
                try {
                    conn.call_finish(res);
                    callbacks.forEach((cb) => cb());
                } catch (_err) {
                    // Fallback to brightnessctl if logind D-Bus call fails
                    const pct = Math.max(1, Math.round((raw / this._max) * 100));
                    Utils.execAsync(`brightnessctl ${this._devArgs()} -n2 s ${pct}% -q`)
                        .then(() => callbacks.forEach((cb) => cb()))
                        .catch(print);
                } finally {
                    this._dbusBusy = false;
                    if (this._pendingRaw !== null) {
                        this._flushDbusBrightness();
                    }
                }
            }
        );
    }

    _syncFromSysfs(emitSignals = false) {
        try {
            let current, max;
            if (this.deviceName) {
                const base = `/sys/class/backlight/${this.deviceName}`;
                const [, curBytes] = GLib.file_get_contents(`${base}/brightness`);
                const [, maxBytes] = GLib.file_get_contents(`${base}/max_brightness`);
                current = Number(new TextDecoder().decode(curBytes).trim());
                max = Number(new TextDecoder().decode(maxBytes).trim());
            } else {
                current = Number(exec('brightnessctl g'));
                max = Number(exec('brightnessctl m'));
            }
            if (max > 0 && !Number.isNaN(current)) {
                this._max = max;
                this._lastSentRaw = current;
                const nextValue = clamp(current / max, 0, 1);
                if (!emitSignals || Math.abs(nextValue - this._screenValue) > 0.002) {
                    this._screenValue = nextValue;
                    if (emitSignals) {
                        this.emit('screen-changed', nextValue);
                        this.notify('screen-value');
                    }
                }
            }
        } catch (err) {
            print(`BrightnessCtlService sync error (${this.deviceName || 'default'}): ${err}`);
        }
    }

    setBrightnessCmd(percent) {
        const pct = Math.max(1, Math.round(percent * 100));
        return `brightnessctl ${this._devArgs()} -n2 s ${pct}% -q`;
    }
}

class BrightnessDdcService extends BrightnessServiceBase {
    static {
        Service.register(this);
    }

    constructor(busNum) {
        super();
        this._busNum = busNum;
        this._max = 100;
        this._ddcBusy = false;
        this._pendingVal = null;
        this._pendingCallbacks = [];
        this._lastSentVal = -1;
        Utils.execAsync(`ddcutil -b ${this._busNum} getvcp 10 --brief`)
            .then((out) => {
                const lines = out.trim().split('\n').filter(Boolean);
                if (lines.length === 0) return;
                const parts = lines[lines.length - 1].trim().split(/\s+/);
                const current = Number(parts[3]);
                const max = Number(parts[4]);
                if (max > 0 && Number.isFinite(current)) {
                    this._max = max;
                    this._lastSentVal = current;
                    this._screenValue = clamp(current / max, 0, 1);
                    this.emit('screen-changed', this._screenValue);
                    this.notify('screen-value');
                }
            })
            .catch(print);
    }

    _applyHardwareBrightness(percent, onDone) {
        const target = Math.max(0, Math.min(this._max, Math.round(percent * this._max)));
        if (target === this._lastSentVal && !this._ddcBusy) {
            if (onDone) onDone();
            return;
        }

        this._pendingVal = target;
        if (onDone) this._pendingCallbacks.push(onDone);
        this._flushDdcBrightness();
    }

    _flushDdcBrightness() {
        if (this._ddcBusy || this._pendingVal === null) return;

        const val = this._pendingVal;
        const callbacks = this._pendingCallbacks;
        this._pendingVal = null;
        this._pendingCallbacks = [];
        this._ddcBusy = true;
        this._lastSentVal = val;

        Utils.execAsync(`ddcutil -b ${this._busNum} setvcp 10 ${val}`)
            .then(() => callbacks.forEach((cb) => cb()))
            .catch((err) => print(`BrightnessDdcService setvcp error (bus ${this._busNum}): ${err}`))
            .finally(() => {
                this._ddcBusy = false;
                if (this._pendingVal !== null) {
                    this._flushDdcBrightness();
                }
            });
    }

    setBrightnessCmd(percent) {
        const val = Math.max(0, Math.min(this._max, Math.round(percent * this._max)));
        return `ddcutil -b ${this._busNum} setvcp 10 ${val}`;
    }
}

async function listDdcMonitors() {
    const bySn = {};
    const byConnector = {};
    const buses = [];
    try {
        // It's better not to use --brief. This way if a serial number is not
        // found we can still use the binary serial number as an alternative
        const out = await Utils.execAsync('ddcutil detect');
        const displays = out.split(/\n\s*\n/);
        displays.forEach((display) => {
            if (!/[Dd]isplay/.test(display)) return;
            const lines = display.split('\n');
            let sn = '';
            let busNum;
            let connector = '';
            let unresponsive = false;

            for (let line of lines) {
                line = line.trim();

                // Sometimes ddcutil will report a DP monitor twice, one of the
                // two copies of the monitor will "not support DDC/CI". Just ignore it
                // See https://www.ddcutil.com/faq/#duplicate_displayport
                if (line.includes('unresponsive') || line.includes('Invalid display')) {
                    unresponsive = true;
                }
                if (line.startsWith('Serial')) {
                    const idx = line.indexOf(':');
                    if (idx !== -1) sn = line.slice(idx + 1).trim();
                } else if (line.startsWith('Binary') && !sn) {
                    // Make the serial number upper case except for the leading '0x' since Hyprland
                    // seems to use upper case for the rest of the string and ddcutil uses
                    // lower case for all the binary sn
                    const match = line.match(/\(([^)]+)\)/);
                    if (match && match[1].length > 2) {
                        sn = '0x' + match[1].slice(2).toUpperCase();
                    }
                } else if (line.startsWith('I2C bus:')) {
                    const match = line.match(/\/dev\/i2c-(\d+)/);
                    if (match) busNum = match[1];
                } else if (line.startsWith('DRM_connector:') || line.startsWith('DRM connector:')) {
                    const idx = line.indexOf(':');
                    if (idx !== -1) {
                        const rawConn = line.slice(idx + 1).trim();
                        connector = rawConn.replace(/^card\d+-/, '');
                    }
                }
            }

            if (busNum !== undefined && !unresponsive) {
                buses.push(busNum);
                if (connector) byConnector[connector] = busNum;
                if (sn) bySn[sn] = busNum;
            }
        });
    } catch (_err) {
    }
    return { bySn, byConnector, buses };
}

// Service instance
const hyprMonitors = Hyprland.monitors || [];
const numMonitors = hyprMonitors.length;
const service = Array(numMonitors);
const monitorSpecs = hyprMonitors.map((m) => {
    const monitorName = m.name;
    const monitorSn = m.serial;
    const preferredController = userOptions.brightness.controllers[monitorName]
        || userOptions.brightness.controllers.default || "auto";
    const backlightDevice = findBacklightDeviceForMonitor(monitorName);
    return { monitorName, monitorSn, preferredController, backlightDevice };
});
const hasDdcutil = Boolean(GLib.find_program_in_path('ddcutil'));
const needsDdc = hasDdcutil && monitorSpecs.some((m) =>
    m.preferredController === 'ddcutil' || (m.preferredController === 'auto' && !m.backlightDevice)
);
const ddcInfo = needsDdc ? await listDdcMonitors() : { bySn: {}, byConnector: {}, buses: [] };
for (let i = 0; i < service.length; i++) {
    const { monitorName, monitorSn, preferredController, backlightDevice } = monitorSpecs[i];
    const ddcBus = ddcInfo.byConnector[monitorName]
        ?? ddcInfo.bySn[monitorSn]
        ?? (ddcInfo.buses.length === 1 && !backlightDevice ? ddcInfo.buses[0] : undefined);

    if (preferredController) {
        switch (preferredController) {
            case "brightnessctl":
                service[i] = new BrightnessCtlService(backlightDevice, monitorName);
                break;
            case "ddcutil":
                if (ddcBus !== undefined) {
                    service[i] = new BrightnessDdcService(ddcBus);
                    service[i].monitorName = monitorName;
                } else {
                    service[i] = new BrightnessCtlService(backlightDevice, monitorName);
                }
                break;
            case "auto":
                if (hasDdcutil && ddcBus !== undefined) {
                    service[i] = new BrightnessDdcService(ddcBus);
                    service[i].monitorName = monitorName;
                } else {
                    service[i] = new BrightnessCtlService(backlightDevice, monitorName);
                }
                break;
            default:
                throw new Error(`Unknown brightness controller ${preferredController}`);
        }
    }
}

// make it global for easy use with cli
globalThis.brightness = service[0];
globalThis.brightnessServices = service;
globalThis.adjustDdcBrightness = (monitorName, mode, amount) => {
    const svc = service.find((s) => s && s.monitorName === monitorName) || service[0];
    if (!svc || svc._busNum === undefined) return 'none';
    const val = Number(amount);
    if (!Number.isFinite(val)) return 'none';
    const delta = val / 100;
    if (mode === 'inc') svc.screen_value = svc.screen_value + delta;
    else if (mode === 'dec') svc.screen_value = svc.screen_value - delta;
    else if (mode === 'set') svc.screen_value = delta;
    else return 'none';
    return 'ok';
};

// export to use in other modules
export default service;
