import Widget from 'resource:///com/github/Aylur/ags/widget.js';
import Battery from 'resource:///com/github/Aylur/ags/service/battery.js';

import { enableClickthrough } from "../.widgetutils/clickthrough.js";
import { RoundedCorner } from "../.commonwidgets/cairo_roundedcorner.js";
import { currentShellMode, barState, editMode, selectedEditBar } from '../../variables.js';
import { Bar } from './bar.js';

/**
 * Crea la instancia principal de la barra usando la clase unificada `Bar`
 * con ranuras modulares (`start` / `center` / `end`) movibles entre barras.
 */
export const createModularBarWindow = async ({
    id = 'bar',
    monitor = 0,
    state,
    displayName = 'Barra 1',
    stylePrefix = 'bar',
} = {}) => {
    let normalBarContent = null;
    let focusedBarContent = null;
    let barStack = null;
    let focusedCenterBox = null;

    const bar = new Bar({
        id,
        stylePrefix,
        monitor,
        displayName,
        state,
        modular: true,
        onUpdate: (patch) => globalThis.barSet(patch, id),
        customClass: 'bar-bg',
        windowClass: 'bar-window',
        exclusivity: 'exclusive',
        buildContent: ({ slotsBox }) => {
            normalBarContent = slotsBox;

            focusedCenterBox = Widget.Box({
                className: 'spacing-h-4',
                hpack: 'center',
                children: [],
            });

            focusedBarContent = Widget.CenterBox({
                className: 'bar-bg-focus',
                startWidget: Widget.Box({}),
                centerWidget: focusedCenterBox,
                endWidget: Widget.Box({}),
                setup: (self) => {
                    self.hook(Battery, () => {
                        if (!Battery.available) return;
                        self.toggleClassName('bar-bg-focus-batterylow', Battery.percent <= userOptions.battery.low);
                    });
                },
            });

            const nothingContent = Widget.Box({
                className: 'bar-bg-nothing',
            });

            barStack = Widget.Stack({
                homogeneous: false,
                transition: 'slide_up_down',
                transitionDuration: userOptions.animations.durationLarge,
                children: {
                    'normal': normalBarContent,
                    'focus': focusedBarContent,
                    'nothing': nothingContent,
                },
                setup: (self) => {
                    self.shown = 'normal';
                    self.hook(currentShellMode, () => {
                        const mode = currentShellMode.value?.[monitor] || 'normal';
                        self.shown = (mode === 'normal' || mode === 'focus' || mode === 'nothing') ? mode : 'normal';
                    });
                },
            });

            return barStack;
        },
        onApply: (instance, { pos, fill, v, isDocked, spec }) => {
            barStack.hpack = 'fill';
            barStack.vpack = 'fill';
            barStack.hexpand = Boolean(spec.hexpand);
            barStack.vexpand = Boolean(spec.vexpand);
            barStack.transition = spec.stackTransition || (v ? 'slide_left_right' : 'slide_up_down');

            for (const content of [normalBarContent, focusedBarContent]) {
                content.toggleClassName('bar-docked', isDocked);
                content.toggleClassName('bar-floating', !isDocked);
                content.toggleClassName('bar-stretch', fill);
                content.toggleClassName('bar-horizontal', !v);
                content.toggleClassName('bar-vertical', v);
                ['top', 'bottom', 'left', 'right'].forEach(p => {
                    content.toggleClassName(`pos-${p}`, pos === p);
                });
                content.vertical = v;
                content.hpack = 'fill';
                content.vpack = 'fill';
                content.hexpand = !v && fill;
                content.vexpand = v && fill;
            }

            focusedCenterBox.vertical = v;
            focusedCenterBox.toggleClassName(spec.spacingClass || 'spacing-h-4', true);
            focusedCenterBox.toggleClassName(v ? 'spacing-h-4' : 'spacing-v-4', false);
        },
    });

    const syncEditClasses = () => {
        const active = Boolean(editMode.value);
        const selected = active && selectedEditBar.value === id;
        for (const content of [normalBarContent, focusedBarContent]) {
            content.toggleClassName('panel-edit-mode', active);
            content.toggleClassName('panel-edit-selected', selected);
        }
    };
    bar.window.hook(editMode, syncEditClasses);
    bar.window.hook(selectedEditBar, syncEditClasses);

    return bar.getWindow();
};

export const BarWindow = async (monitor = 0) =>
    createModularBarWindow({
        id: 'bar',
        monitor,
        state: barState,
        displayName: 'Barra 1',
        stylePrefix: 'bar',
    });

export const ExtraBarWindow = async (id, monitor = 0, state, displayName = null) =>
    createModularBarWindow({
        id,
        monitor,
        state,
        displayName: displayName || id,
        stylePrefix: 'bar',
    });

export const BarWindowExport = BarWindow;
export { BarWindow as Bar };

export const BarCornerTopleft = (monitor = 0) => {
    const win = Widget.Window({
        monitor,
        name: `barcornertl${monitor}`,
        layer: 'top',
        anchor: ['top', 'left'],
        exclusivity: 'normal',
        visible: true,
        child: RoundedCorner('topleft', { className: 'corner' }),
        setup: enableClickthrough,
    });

    const apply = () => {
        const { pos = 'top', fill = true, gap = 0 } = barState.value || {};
        win.visible = (pos === 'top' && fill && gap === 0);
    };

    win.hook(barState, apply);
    apply();
    return win;
};

export const BarCornerTopright = (monitor = 0) => {
    const win = Widget.Window({
        monitor,
        name: `barcornertr${monitor}`,
        layer: 'top',
        anchor: ['top', 'right'],
        exclusivity: 'normal',
        visible: true,
        child: RoundedCorner('topright', { className: 'corner' }),
        setup: enableClickthrough,
    });

    const apply = () => {
        const { pos = 'top', fill = true, gap = 0 } = barState.value || {};
        win.visible = (pos === 'top' && fill && gap === 0);
    };

    win.hook(barState, apply);
    apply();
    return win;
};
