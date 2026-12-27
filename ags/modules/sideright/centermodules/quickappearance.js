const { GLib } = imports.gi;
import App from 'resource:///com/github/Aylur/ags/app.js';
import Widget from 'resource:///com/github/Aylur/ags/widget.js';
import * as Utils from 'resource:///com/github/Aylur/ags/utils.js';
const { Box, Button, Label, Scrollable, Slider } = Widget;
const { execAsync } = Utils;

import { MaterialIcon } from '../../.commonwidgets/materialicon.js';
import { setupCursorHover } from '../../.widgetutils/cursorhover.js';
import { darkMode } from '../../.miscutils/system.js';
import { barState, editMode } from '../../../variables.js';
import {
    liquidGlassState,
    setLiquidGlass,
    setLiquidGlassParam,
    cycleLiquidGlassPreset,
} from '../../../services/liquidglass.js';

const SATURNO_SETTINGS_BIN = '/home/tur/.local/bin/saturno-settings';

const ACCENT_PRESETS = [
    { hex: '#6750A4', name: 'Púrpura Material' },
    { hex: '#4285F4', name: 'Azul Google' },
    { hex: '#00897B', name: 'Verde Azulado' },
    { hex: '#D81B60', name: 'Carmesí' },
    { hex: '#F4511E', name: 'Coral' },
    { hex: '#7CB342', name: 'Lima' },
];

const launchSettings = (flag) => {
    execAsync(['bash', '-c', `${SATURNO_SETTINGS_BIN} ${flag} >/dev/null 2>&1 &`]).catch(print);
    App.closeWindow('sideright');
};

const QuickCard = ({ icon, title, headerExtra = null, children }) => Box({
    vertical: true,
    className: 'a16-quick-card spacing-v-5',
    children: [
        Box({
            className: 'spacing-h-5',
            children: [
                MaterialIcon(icon, 'norm', { className: 'txt a16-quick-card-icon' }),
                Label({
                    hexpand: true,
                    xalign: 0,
                    className: 'txt-small txt-semibold titlefont',
                    label: title,
                }),
                ...(headerExtra ? [headerExtra] : []),
            ],
        }),
        ...children,
    ],
});

const OpenSettingsButton = (label, flag) => Button({
    className: 'a16-open-btn',
    onClicked: () => launchSettings(flag),
    setup: setupCursorHover,
    child: Box({
        hpack: 'center',
        className: 'spacing-h-5',
        children: [
            MaterialIcon('open_in_new', 'small'),
            Label({ className: 'txt-smaller txt-semibold', label }),
        ],
    }),
});

export default (props = {}) => {
    let frostTimerId = 0;

    const themeModeBtn = Button({
        className: 'a16-pos-pill',
        onClicked: () => {
            darkMode.value = !darkMode.value;
        },
        setup: (self) => {
            setupCursorHover(self);
            const sync = () => {
                const isDark = Boolean(darkMode.value);
                self.toggleClassName('a16-pos-pill-active', isDark);
                self.child.label = isDark ? 'Oscuro' : 'Claro';
            };
            sync();
            self.hook(darkMode, sync);
        },
        child: Label({ className: 'txt-smaller txt-semibold', label: 'Oscuro' }),
    });

    const colorDotsRow = Box({
        hpack: 'center',
        className: 'spacing-h-10',
        children: ACCENT_PRESETS.map(({ hex, name }) => Button({
            className: 'a16-color-dot',
            tooltipText: `${name} (${hex})`,
            css: `background-color: ${hex};`,
            setup: setupCursorHover,
            onClicked: () => {
                execAsync([`${App.configDir}/scripts/color_generation/switchcolor.sh`, hex]).catch(print);
            },
        })),
    });

    const colorCard = QuickCard({
        icon: 'palette',
        title: 'Colores y tema',
        headerExtra: themeModeBtn,
        children: [
            colorDotsRow,
            OpenSettingsButton('Fondos y tema en Ajustes', '--color'),
        ],
    });

    const glassToggleBtn = Button({
        className: 'a16-pos-pill',
        onClicked: () => setLiquidGlass(!liquidGlassState.value?.enabled),
        setup: (self) => {
            setupCursorHover(self);
            const sync = () => {
                const on = Boolean(liquidGlassState.value?.enabled);
                self.toggleClassName('a16-pos-pill-active', on);
                self.child.label = on ? 'Activo' : 'Apagado';
            };
            sync();
            self.hook(liquidGlassState, sync);
        },
        child: Label({ className: 'txt-smaller txt-semibold', label: 'Activo' }),
    });

    const glassPresetBtn = Button({
        className: 'a16-pos-pill',
        hexpand: true,
        onClicked: () => cycleLiquidGlassPreset(),
        setup: (self) => {
            setupCursorHover(self);
            const sync = () => {
                const p = liquidGlassState.value?.preset;
                self.child.label = p === 'clear' ? 'Lente clara (0%)' : 'Esmerilado';
            };
            sync();
            self.hook(liquidGlassState, sync);
        },
        child: Label({ className: 'txt-smaller', label: 'Esmerilado' }),
    });

    const frostValueLabel = Label({
        className: 'txt-smaller a16-slider-pct',
        label: `${Math.round(liquidGlassState.value?.frost ?? 50)}%`,
    });

    const frostSlider = Slider({
        className: 'a16-slider',
        hexpand: true,
        drawValue: false,
        canFocus: false,
        min: 0,
        max: 100,
        step: 5,
        value: Math.min(100, Math.max(0, Number(liquidGlassState.value?.frost ?? 50))),
        onChange: ({ value }) => {
            const val = Math.round(value);
            frostValueLabel.label = `${val}%`;
            if (frostTimerId) {
                try { GLib.source_remove(frostTimerId); } catch (_) {}
                frostTimerId = 0;
            }
            frostTimerId = GLib.timeout_add(GLib.PRIORITY_DEFAULT, 80, () => {
                frostTimerId = 0;
                setLiquidGlassParam('frost', val);
                return GLib.SOURCE_REMOVE;
            });
        },
        setup: (self) => {
            self.hook(liquidGlassState, () => {
                const target = Math.min(100, Math.max(0, Number(liquidGlassState.value?.frost ?? 50)));
                if (Math.abs(self.value - target) >= 1) {
                    self.value = target;
                }
                frostValueLabel.label = `${Math.round(target)}%`;
            });
        },
    });

    const glassCard = QuickCard({
        icon: 'water_drop',
        title: 'Liquid Glass',
        headerExtra: glassToggleBtn,
        children: [
            Box({
                className: 'spacing-h-5',
                children: [
                    MaterialIcon('grain', 'small'),
                    frostSlider,
                    frostValueLabel,
                ],
            }),
            glassPresetBtn,
            OpenSettingsButton('Liquid Glass en Ajustes', '--glass'),
        ],
    });

    const POSITIONS = [
        { pos: 'top', label: 'Arriba' },
        { pos: 'bottom', label: 'Abajo' },
        { pos: 'left', label: 'Izq' },
        { pos: 'right', label: 'Der' },
    ];

    const posRow = Box({
        homogeneous: true,
        className: 'spacing-h-5',
        children: POSITIONS.map(({ pos, label }) => Button({
            className: 'a16-pos-pill',
            onClicked: () => globalThis.barSet?.({ pos }),
            setup: (self) => {
                setupCursorHover(self);
                const sync = () => {
                    self.toggleClassName('a16-pos-pill-active', (barState.value?.pos || 'top') === pos);
                };
                sync();
                self.hook(barState, sync);
            },
            child: Label({ className: 'txt-smaller txt-semibold', label }),
        })),
    });

    const editModeBtn = Button({
        className: 'a16-pos-pill',
        onClicked: () => globalThis.toggleEditMode?.(),
        setup: (self) => {
            setupCursorHover(self);
            const sync = () => {
                const active = Boolean(editMode.value);
                self.toggleClassName('a16-pos-pill-active', active);
                self.child.label = active ? 'Editando' : 'Normal';
            };
            sync();
            self.hook(editMode, sync);
        },
        child: Label({ className: 'txt-smaller txt-semibold', label: 'Normal' }),
    });

    const ringsCard = QuickCard({
        icon: 'donut_large',
        title: 'Anillos Saturno',
        headerExtra: editModeBtn,
        children: [
            posRow,
            OpenSettingsButton('Anillos en Ajustes', '--saturno'),
        ],
    });

    return Scrollable({
        ...props,
        vexpand: true,
        hexpand: true,
        hscroll: 'never',
        vscroll: 'automatic',
        child: Box({
            vertical: true,
            className: 'spacing-v-10 padding-5',
            children: [
                colorCard,
                glassCard,
                ringsCard,
            ],
        }),
        setup: (self) => {
            const vScrollbar = self.get_vscrollbar?.();
            vScrollbar?.get_style_context?.().add_class('sidebar-scrollbar');
        },
    });
};
