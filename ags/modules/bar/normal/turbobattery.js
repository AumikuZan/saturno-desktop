import Widget from 'resource:///com/github/Aylur/ags/widget.js';
import * as Utils from 'resource:///com/github/Aylur/ags/utils.js';
import Battery from 'resource:///com/github/Aylur/ags/service/battery.js';
import GLib from 'gi://GLib';
import Gio from 'gi://Gio';
import { barState } from '../../../variables.js';
import { BarOrientation } from '../orientation.js';

const { Box, Label, EventBox, Revealer } = Widget;

const PS = '/sys/class/power_supply';
const ANIM_TICK_MS = 600;       // refresco de Watts mientras el revealer está abierto
const ANIM_TICKS = 7;           // 7 × 600 ms = 4200 ms (igual que el original)
const UDEV_DEBOUNCE_MS = 30;    // agrupa ráfagas de eventos (adaptador + batería)
const FALLBACK_POLL_MS = 2000;  // solo se activa si udevadm no está disponible

const FILLS = [
    'rgba(255, 255, 255, 0.22)', // 0: blanco translúcido normal
    'rgba(48, 209, 88, 0.38)',   // 1: verde translúcido al cargar
    'rgba(255, 69, 58, 0.45)',   // 2: rojo si tiene poca batería
];

const decoder = new TextDecoder();

// Lectura síncrona directa de sysfs (sin logs de error si el archivo no existe)
const readSys = (path) => {
    try {
        const [ok, bytes] = Gio.File.new_for_path(path).load_contents(null);
        return ok ? decoder.decode(bytes).trim() : null;
    } catch {
        return null;
    }
};

// Detecta una sola vez la batería real y los adaptadores de corriente (en vez de fijar BAT0)
const detectSupplies = () => {
    const bats = [];
    const adapters = [];
    try {
        const en = Gio.File.new_for_path(PS)
            .enumerate_children('standard::name', Gio.FileQueryInfoFlags.NONE, null);
        let info;
        while ((info = en.next_file(null))) {
            const path = `${PS}/${info.get_name()}`;
            const type = readSys(`${path}/type`);
            // scope=Device son baterías de periféricos (mouse, teclado...), se ignoran
            if (type === 'Battery' && readSys(`${path}/scope`) !== 'Device') bats.push(path);
            else if (type === 'Mains' || type === 'USB') adapters.push(path);
        }
    } catch {}
    return {
        bat: bats[0] ?? `${PS}/BAT0`,
        adapters,
        hasBattery: bats.length > 0,
    };
};

const { bat: BAT, adapters: ADAPTERS, hasBattery: HAS_BATTERY } = detectSupplies();

// true/false según el adaptador; null si el sistema no expone ninguno
const isPlugged = () => {
    if (ADAPTERS.length === 0) return null;
    return ADAPTERS.some((p) => readSys(`${p}/online`) === '1');
};

// El adaptador (online) cambia ANTES que el status de la batería y que UPower,
// por eso va primero. Battery.charging (UPower) queda como último recurso.
const isReallyCharging = () => {
    const plugged = isPlugged();
    if (plugged === false) return false; // desenchufado: instantáneo, sin leer más

    const status = readSys(`${BAT}/status`);
    if (plugged === true) return status !== 'Not charging'; // salvo límite de carga

    // Sin adaptador detectable: usar el estado del kernel
    if (status === 'Charging' || status === 'Full') return true;
    if (status === 'Discharging') return false;
    return Battery.charging;
};

// Calcula los Watts reales (soporta power_now o corriente*voltaje)
const getChargingWatts = () => {
    const power = parseInt(readSys(`${BAT}/power_now`)) || 0; // µW
    if (power > 100000) return (power / 1e6).toFixed(1);

    const curr = parseInt(readSys(`${BAT}/current_now`)) || 0;
    const volt = parseInt(readSys(`${BAT}/voltage_now`)) || 0;
    const watts = (Math.abs(curr) * Math.abs(volt)) / 1e12;
    if (watts > 0.1) return watts.toFixed(1);

    const rate = Math.abs(Battery.energy_rate ?? Battery['energy-rate'] ?? 0);
    return rate > 0.1 ? rate.toFixed(1) : '0.0';
};

// Llenado de izquierda a derecha en horizontal (to right) o de abajo hacia arriba en vertical (to top)
const fillCss = (p, color, v = false) => `
    background-image: linear-gradient(
        ${v ? 'to top' : 'to right'},
        ${color} 0%,
        ${color} ${p}%,
        rgba(255, 255, 255, 0.05) ${Math.min(100, p + 1)}%,
        rgba(255, 255, 255, 0.05) 100%
    );
`;

export default (orientation = null) => {
    const orient = orientation instanceof BarOrientation ? orientation : new BarOrientation(barState);
    if (!HAS_BATTERY && !Battery.available) {
        return Box({
            visible: false,
            setup: (s) => {
                if (typeof s.set_no_show_all === 'function') s.set_no_show_all(true);
            },
        });
    }

    let tickId = 0;
    let wasCharging = null; // null = aún sin evaluar: fuerza sincronizar el estado visual al arrancar

    const wattsLabel = Label({
        className: 'txt-smallie turbo-watts-label',
        label: '+0.0W',
    });

    const wattsRevealer = Revealer({
        transition: 'slide_right',
        transitionDuration: 350,
        revealChild: false,
        child: wattsLabel,
    });

    // Rayito/símbolo minimalista que solo aparece cuando carga
    const boltIcon = Label({
        className: 'turbo-bolt-icon',
        label: '⚡',
        visible: false,
        // GTK3: show_all() de la ventana ignora visible:false; con no_show_all
        // solo se muestra cuando lo activamos explícitamente
        setup: (self) => self.set_no_show_all(true),
    });

    // Dibujo de batería horizontal moderna en CSS (Cuerpo + Piquito positivo)
    const customBatteryGraphic = Box({
        className: 'turbo-bat-graphic',
        vpack: 'center',
        children: [
            Box({
                className: 'turbo-bat-body',
                vpack: 'center',
            }),
            boltIcon,
        ],
    });

    const percentLabel = Label({
        className: 'txt-smallie turbo-percent-label',
        label: `${Battery.percent}%`,
    });

    const stopTick = () => {
        if (tickId) {
            GLib.source_remove(tickId);
            tickId = 0;
        }
    };

    const stopTurboAnimation = (boxWidget) => {
        stopTick();
        wattsRevealer.revealChild = false;
        boxWidget.toggleClassName('turbo-stretch', false);
        boxWidget.toggleClassName('turbo-charging-pulse', false);
        customBatteryGraphic.toggleClassName('is-charging', false);
        boltIcon.visible = false;
        const v = orient.vertical;
        if (v) boxWidget.set_size_request(28, 52);
    };

    const triggerTurboAnimation = (boxWidget, charging = isReallyCharging()) => {
        // Si NO está cargando, aborta de inmediato y no muestra nada
        if (!charging) {
            stopTurboAnimation(boxWidget);
            return;
        }

        const v = orient.vertical;
        wattsLabel.label = v ? `+${getChargingWatts()}W` : ` +${getChargingWatts()}W`;

        wattsRevealer.revealChild = true;
        boxWidget.toggleClassName('turbo-stretch', true);
        boxWidget.toggleClassName('turbo-charging-pulse', true);
        customBatteryGraphic.toggleClassName('is-charging', true);
        boltIcon.visible = true;
        if (v) boxWidget.set_size_request(28, 76);

        // Un solo timer para toda la animación: refresca los Watts (la corriente
        // sube durante el primer segundo) y al final oculta el revealer
        stopTick();
        let ticks = 0;
        tickId = GLib.timeout_add(GLib.PRIORITY_DEFAULT, ANIM_TICK_MS, () => {
            if (++ticks < ANIM_TICKS) {
                wattsLabel.label = v ? `+${getChargingWatts()}W` : ` +${getChargingWatts()}W`;
                return GLib.SOURCE_CONTINUE;
            }

            tickId = 0;
            wattsRevealer.revealChild = false;
            boxWidget.toggleClassName('turbo-stretch', false);
            if (v) boxWidget.set_size_request(28, 52);
            if (!isReallyCharging()) {
                boxWidget.toggleClassName('turbo-charging-pulse', false);
                customBatteryGraphic.toggleClassName('is-charging', false);
                boltIcon.visible = false;
            }
            return GLib.SOURCE_REMOVE;
        });
    };

    const pillBox = Box({
        className: 'bar-group bar-group-standalone bar-group-pad-system spacing-h-5 turbo-battery-box',
        hpack: 'center',
        vpack: 'center',
        children: [
            customBatteryGraphic,
            percentLabel,
            wattsRevealer,
        ],
        setup: (self) => {
            let lastKey = -1;
            let pending = 0;
            let fallbackOn = false;

            const updateState = () => {
                const v = orient.vertical;
                const p = Math.max(0, Math.min(100, Math.round(Battery.percent) || 0));
                const charging = isReallyCharging();

                // CSS y label solo si cambió el % o el estado (evita repintados inútiles)
                const state = charging ? 1 : (p <= 20 ? 2 : 0);
                const key = p * 3 + state;
                if (key !== lastKey) {
                    lastKey = key;
                    percentLabel.label = `${p}%`;
                    self.css = fillCss(p, FILLS[state], v);
                }

                // Clases, rayo y animación solo cuando cambia el estado de carga
                // (y siempre en la primera evaluación, para que el rayo nunca quede
                // visible por error al arrancar)
                if (charging !== wasCharging) {
                    const isTransition = wasCharging !== null;
                    wasCharging = charging;

                    customBatteryGraphic.toggleClassName('is-charging', charging);
                    boltIcon.visible = charging;
                    self.toggleClassName('turbo-charging-pulse', charging);

                    if (charging) {
                        if (isTransition) triggerTurboAnimation(self, true);
                    } else {
                        stopTurboAnimation(self);
                    }
                }
            };

            const applyOrientation = (spec = orient.resolve('turbobattery')) => {
                const v = Boolean(spec.vertical);
                self.vertical = v;
                self.hpack = spec.hpack;
                self.vpack = spec.vpack;
                self.toggleClassName('vertical', v);
                self.toggleClassName('spacing-v-2', v);
                self.toggleClassName('spacing-h-5', !v);
                wattsRevealer.transition = spec.revealerTransition;

                const [reqW, reqH] = spec.sizeRequest || [-1, -1];
                self.set_size_request(reqW, reqH);

                // Forzar repintado de fondo con nueva dirección
                lastKey = -1;
                updateState();
            };

            orient.bind(self, applyOrientation, 'turbobattery');

            // 1) UPower (tu hook original: porcentaje y respaldo lento)
            self.hook(Battery, updateState);

            // 2) Eventos del kernel vía udev: reacción instantánea al enchufar/desenchufar,
            //    sin timers. (monitorFile NO sirve en /sys: sysfs no emite eventos inotify.)
            //    Pasar `self` mata el proceso al destruir el widget / recargar AGS.
            const startFallbackPoll = () => {
                if (fallbackOn) return;
                fallbackOn = true;
                Utils.interval(FALLBACK_POLL_MS, updateState, self);
            };

            Utils.subprocess(
                ['udevadm', 'monitor', '--udev', '--subsystem-match=power_supply'],
                (line) => {
                    if (pending || !line.includes('power_supply')) return;
                    pending = GLib.timeout_add(GLib.PRIORITY_DEFAULT, UDEV_DEBOUNCE_MS, () => {
                        pending = 0;
                        updateState();
                        return GLib.SOURCE_REMOVE;
                    });
                },
                (err) => {
                    console.error('[turbo-battery] udevadm:', err);
                    startFallbackPoll(); // sin udev, mejor sondear que quedarse ciego
                },
                self,
            );

            self.connect('destroy', () => {
                stopTick();
                if (pending) GLib.source_remove(pending);
            });

            applyOrientation();
        },
    });

    const outerBox = Box({
        className: 'bar-sides turbo-outer-wrapper',
        hpack: 'center',
        vpack: 'center',
        children: [pillBox],
        setup: (self) => orient.bind(self, (spec) => {
            self.toggleClassName('vertical', spec.vertical);
            self.hpack = spec.hpack;
            self.vpack = spec.vpack;
        }, 'turbobattery'),
    });

    return EventBox({
        hpack: 'center',
        vpack: 'center',
        // Solo abre los Watts al hacer clic si realmente tiene el cargador conectado
        onPrimaryClick: () => {
            if (isReallyCharging()) {
                triggerTurboAnimation(pillBox);
            }
        },
        child: outerBox,
    });
};