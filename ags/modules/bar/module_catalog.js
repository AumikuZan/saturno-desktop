import Widget from 'resource:///com/github/Aylur/ags/widget.js';
import WindowTitle from './normal/spaceleft.js';
import Workspaces from './normal/workspaces_hyprland.js';
import System from './normal/system.js';
import Indicators from './normal/spaceright.js';
import { DockApps } from './dock/dockapps.js';
import { getSharedDockPopover } from './dock/popover.js';
import { CarrierModule } from './carrier_widget.js';
import { StartMenuModule } from './startmenu_widget.js';
import { editMode, selectedEditBar, selectedEditItem } from '../../variables.js';

export const MODULE_META = Object.freeze({
    windowtitle: { id: 'windowtitle', label: 'Título', icon: 'window-symbolic' },
    workspaces:  { id: 'workspaces',  label: 'Escritorios', icon: 'view-grid-symbolic' },
    system:      { id: 'system',      label: 'Reloj', icon: 'preferences-system-time-symbolic' },
    indicators:  { id: 'indicators',  label: 'Indicadores', icon: 'preferences-system-symbolic' },
    dockapps:    { id: 'dockapps',    label: 'Dock Apps', icon: 'view-app-grid-symbolic' },
    barapps:     { id: 'barapps',     label: 'Apps', icon: 'application-x-executable-symbolic' },
    carrier:     { id: 'carrier',     label: 'Carrier', icon: 'folder-download-symbolic' },
    startmenu:   { id: 'startmenu',   label: 'Inicio',  icon: 'turing-start-symbolic' },
});

const _FACTORIES = {
    windowtitle: ({ monitor, orientation }) => {
        const holder = Widget.Box({
            className: 'bar-module-async-holder',
            hexpand: false,
            vexpand: false,
        });
        let destroyed = false;
        holder.connect('destroy', () => { destroyed = true; });
        if (orientation?.bind) {
            orientation.bind(holder, (spec) => {
                holder.hexpand = Boolean(spec.hexpand);
                holder.vexpand = Boolean(spec.vexpand);
            }, 'spaceleft');
        }
        WindowTitle(monitor, orientation)
            .then((w) => {
                if (!destroyed && w) {
                    holder.children = [w];
                }
            })
            .catch(print);
        return holder;
    },

    workspaces: ({ monitor, orientation }) => Workspaces(monitor, orientation),

    system: ({ monitor, orientation }) => System(monitor, orientation),

    indicators: ({ monitor, orientation }) => Indicators(monitor, orientation),

    dockapps: ({ bar, monitor, orientation }) => {
        const popover = bar?.popoverManager || getSharedDockPopover(monitor, bar?.state);
        const dockApps = new DockApps(monitor, popover, bar.state, bar.id, orientation, {
            mode: 'full',
            moduleId: 'dockapps',
        });
        const widget = dockApps.getWidget();
        widget._dockAppsInstance = dockApps;
        return widget;
    },

    barapps: ({ bar, monitor, orientation }) => {
        const popover = bar?.popoverManager || getSharedDockPopover(monitor, bar?.state);
        const dockApps = new DockApps(monitor, popover, bar.state, bar.id, orientation, {
            mode: 'pinned-only',
            moduleId: 'barapps',
        });
        const widget = dockApps.getWidget();
        widget._dockAppsInstance = dockApps;
        return widget;
    },

    carrier: (ctx) => CarrierModule(ctx),
    startmenu: (ctx) => StartMenuModule(ctx),
};

export function createBarModuleWidget(moduleId, ctx) {
    const factory = _FACTORIES[moduleId];
    if (typeof factory !== 'function') return null;
    const inner = factory(ctx);
    if (!inner) return null;
    const wrapper = wrapEditableModule(moduleId, ctx.bar?.id || 'bar', inner);
    if (inner._dockAppsInstance) {
        wrapper._dockAppsInstance = inner._dockAppsInstance;
    }
    wrapper._moduleId = moduleId;
    return wrapper;
}

export function wrapEditableModule(moduleId, barId, innerWidget) {
    const barSelected = () => Boolean(editMode.value) && selectedEditBar.value === barId;
    const isSelectedNow = () => {
        const sel = selectedEditItem.value;
        return Boolean(
            barSelected() &&
            sel &&
            sel.kind === 'module' &&
            sel.barId === barId &&
            sel.moduleId === moduleId
        );
    };
    // Primero se selecciona la barra; después se puede elegir elemento por elemento.
    const handleRelease = () => {
        if (!editMode.value) return false;
        if (!barSelected()) {
            globalThis.selectEditBar?.(barId);
        } else {
            globalThis.selectEditItem?.({ kind: 'module', barId, moduleId });
        }
        return true;
    };

    // Todos los módulos (incluido dockapps) se envuelven igual: bloque entero en edición,
    // pass-through total fuera de edición para que el clic y arrastre nativo de apps funcionen sin interferencia.
    const editShield = Widget.EventBox({
        className: `bar-module-edit-shield bar-module-shield-${moduleId}`,
        hexpand: true,
        vexpand: true,
        visible: false,
        sensitive: false,
        setup: (self) => {
            if (typeof self.set_no_show_all === 'function') {
                self.set_no_show_all(true);
            }
        },
    });

    editShield.connect('button-press-event', () => {
        if (!editMode.value) return false;
        return true;
    });
    editShield.connect('button-release-event', handleRelease);

    const wrapper = Widget.Overlay({
        className: `bar-module-item bar-module-${moduleId}`,
        child: innerWidget,
        overlays: [editShield],
    });
    if (typeof wrapper.set_overlay_pass_through === 'function') {
        try {
            wrapper.set_overlay_pass_through(editShield, true);
        } catch (_) {}
    }

    const sync = () => {
        const active = Boolean(editMode.value);
        const showEdit = barSelected();
        const isSel = isSelectedNow();
        editShield.visible = active;
        editShield.sensitive = active;
        if (typeof wrapper.set_overlay_pass_through === 'function') {
            try {
                wrapper.set_overlay_pass_through(editShield, !active);
            } catch (_) {}
        }
        editShield.toggleClassName('bar-item-edit', showEdit);
        editShield.toggleClassName('bar-item-selected', isSel);
        wrapper.toggleClassName('bar-item-edit', showEdit);
        wrapper.toggleClassName('bar-item-selected', isSel);
    };
    wrapper.hook(editMode, sync);
    wrapper.hook(selectedEditBar, sync);
    wrapper.hook(selectedEditItem, sync);
    sync();

    return wrapper;
}
