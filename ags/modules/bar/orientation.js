/**
 * OrientationTable & BarOrientation (POO)
 *
 * Tabla centralizada de orientaciones para barras y microapps.
 * Cada instancia de `Bar` crea su propio `BarOrientation(bar.state)` y lo inyecta
 * en sus componentes/microapps para que ninguno dependa de un estado global único.
 */

const EDGE_TABLE = Object.freeze({
    top: Object.freeze({
        pos: 'top',
        vertical: false,
        axis: 'horizontal',
        oppositeEdge: 'bottom',
        popoverEdge: 'bottom',
        spacingClass: 'spacing-h-4',
        spacingTightClass: 'spacing-h-2',
        spacingLooseClass: 'spacing-h-5',
        traySpacingClass: 'spacing-h-15',
        trayMarginClass: 'margin-right-5',
        stackView: 'horizontal',
        revealerTransition: 'slide_left',
    }),
    bottom: Object.freeze({
        pos: 'bottom',
        vertical: false,
        axis: 'horizontal',
        oppositeEdge: 'top',
        popoverEdge: 'top',
        spacingClass: 'spacing-h-4',
        spacingTightClass: 'spacing-h-2',
        spacingLooseClass: 'spacing-h-5',
        traySpacingClass: 'spacing-h-15',
        trayMarginClass: 'margin-right-5',
        stackView: 'horizontal',
        revealerTransition: 'slide_left',
    }),
    left: Object.freeze({
        pos: 'left',
        vertical: true,
        axis: 'vertical',
        oppositeEdge: 'right',
        popoverEdge: 'right',
        spacingClass: 'spacing-v-4',
        spacingTightClass: 'spacing-v-2',
        spacingLooseClass: 'spacing-v-5',
        traySpacingClass: 'spacing-v-5',
        trayMarginClass: 'margin-bottom-5',
        stackView: 'vertical',
        revealerTransition: 'slide_down',
    }),
    right: Object.freeze({
        pos: 'right',
        vertical: true,
        axis: 'vertical',
        oppositeEdge: 'left',
        popoverEdge: 'left',
        spacingClass: 'spacing-v-4',
        spacingTightClass: 'spacing-v-2',
        spacingLooseClass: 'spacing-v-5',
        traySpacingClass: 'spacing-v-5',
        trayMarginClass: 'margin-bottom-5',
        stackView: 'vertical',
        revealerTransition: 'slide_down',
    }),
});

export class OrientationTable {
    constructor() {
        this._profiles = new Map();
        this._registerDefaultProfiles();
    }

    static normalizePos(pos = 'top') {
        return (pos in EDGE_TABLE) ? pos : 'top';
    }

    isVertical(pos = 'top') {
        return pos === 'left' || pos === 'right';
    }

    getEdgeMeta(pos = 'top') {
        return EDGE_TABLE[OrientationTable.normalizePos(pos)];
    }

    getMargins(pos = 'top', gap = 0, fill = true) {
        const cleanPos = OrientationTable.normalizePos(pos);
        const sideG = (fill && gap === 0) ? 0 : gap;
        switch (cleanPos) {
            case 'top':    return [gap, sideG, 0, sideG];
            case 'bottom': return [0, sideG, gap, sideG];
            case 'left':   return [sideG, 0, sideG, gap];
            case 'right':  return [sideG, gap, sideG, 0];
            default:       return [gap, sideG, 0, sideG];
        }
    }

    getAnchors(pos = 'top', _fill = true, _align = 'center') {
        const cleanPos = OrientationTable.normalizePos(pos);
        const vert = this.isVertical(cleanPos);
        return [cleanPos, ...(vert ? ['top', 'bottom'] : ['left', 'right'])];
    }

    registerProfile(widgetType, resolver) {
        if (widgetType && typeof resolver === 'function') {
            this._profiles.set(String(widgetType), resolver);
        }
    }

    forWidget(widgetType = 'default', pos = 'top', state = {}) {
        const meta = this.getEdgeMeta(pos);
        const v = meta.vertical;
        const fill = state?.fill !== false;
        const align = state?.align || 'center';
        const base = {
            ...meta,
            fill,
            align,
            hpack: 'center',
            vpack: 'center',
            hexpand: false,
            vexpand: false,
        };
        const resolver = this._profiles.get(widgetType);
        if (typeof resolver === 'function') {
            return { ...base, ...resolver(meta, state || {}, base) };
        }
        return base;
    }

    _registerDefaultProfiles() {
        this.registerProfile('bar', (meta, state) => {
            const v = meta.vertical;
            const fill = state?.fill !== false;
            const align = state?.align || 'center';
            return {
                hexpand: !v && fill,
                vexpand: v && fill,
                hpack: 'fill',
                vpack: 'fill',
                stageHpack: v ? 'fill' : (fill ? 'fill' : align),
                stageVpack: !v ? 'fill' : (fill ? 'fill' : align),
                stackTransition: v ? 'slide_left_right' : 'slide_up_down',
            };
        });

        this.registerProfile('dock', (meta, state) => {
            const v = meta.vertical;
            const fill = state?.fill !== false;
            const align = state?.align || 'center';
            return {
                hexpand: !v && fill,
                vexpand: v && fill,
                hpack: 'fill',
                vpack: 'fill',
                stageHpack: v ? 'fill' : (fill ? 'fill' : align),
                stageVpack: !v ? 'fill' : (fill ? 'fill' : align),
                hscroll: (v || !fill) ? 'never' : 'automatic',
                vscroll: (!v || !fill) ? 'never' : 'automatic',
            };
        });

        this.registerProfile('dockapps', (meta, state) => {
            const v = meta.vertical;
            const fill = state?.fill !== false;
            const align = state?.align || 'center';
            const modCount = Array.isArray(state?.modules) ? state.modules.length : 1;
            const allowExpand = fill && modCount <= 1;
            return {
                hexpand: !v && allowExpand,
                vexpand: v && allowExpand,
                hpack: (!v && allowExpand) ? align : 'center',
                vpack: (v && allowExpand) ? align : 'center',
                hscroll: (v || !fill) ? 'never' : 'automatic',
                vscroll: (!v || !fill) ? 'never' : 'automatic',
            };
        });

        this.registerProfile('workspaces', (meta) => ({
            spacingClass: meta.vertical ? 'spacing-v-4' : 'spacing-h-4',
            hpack: 'center',
            vpack: 'center',
        }));

        this.registerProfile('system', (meta) => ({
            hpack: meta.vertical ? 'fill' : 'center',
            vpack: meta.vertical ? 'center' : 'fill',
            spacingClass: meta.vertical ? 'spacing-v-4' : 'spacing-h-4',
        }));

        this.registerProfile('clock', (meta) => ({
            hpack: 'center',
            vpack: 'center',
            stackView: meta.vertical ? 'vertical' : 'horizontal',
        }));

        this.registerProfile('spaceright', (meta, state) => {
            const v = meta.vertical;
            const fill = state?.fill !== false;
            return {
                rootHpack: v ? 'center' : (fill ? 'fill' : 'end'),
                contentHpack: v ? 'center' : (fill ? 'fill' : 'end'),
                hexpand: !v && fill,
                vexpand: v && fill,
                indicatorHpack: v ? 'fill' : 'center',
                indicatorVpack: v ? 'center' : 'fill',
                indicatorChildHpack: v ? 'center' : 'fill',
                showCornerSpacing: !v && fill,
                spacingClass: v ? 'spacing-v-5' : 'spacing-h-5',
            };
        });

        this.registerProfile('spaceleft', (meta, state) => {
            const v = meta.vertical;
            const fill = state?.fill !== false;
            return {
                hpack: v ? 'center' : (fill ? 'fill' : 'start'),
                vpack: v ? 'start' : 'fill',
                hexpand: !v && fill,
                vexpand: v && fill,
                showCornerSpacing: !v && fill,
                stackView: v ? 'vertical' : 'horizontal',
            };
        });

        this.registerProfile('tray', (meta) => ({
            spacingClass: meta.traySpacingClass,
            marginClass: meta.trayMarginClass,
            revealerTransition: meta.revealerTransition,
            hpack: 'center',
        }));

        this.registerProfile('turbobattery', (meta) => ({
            spacingClass: meta.vertical ? 'spacing-v-2' : 'spacing-h-5',
            revealerTransition: meta.vertical ? 'slide_down' : 'slide_right',
            sizeRequest: meta.vertical ? [28, 52] : [-1, -1],
            chargingSizeRequest: meta.vertical ? [28, 76] : [-1, -1],
            hpack: 'center',
            vpack: 'center',
        }));

        this.registerProfile('brightness', (meta) => ({
            hpack: 'center',
            vpack: 'center',
            stackView: meta.vertical ? 'vertical' : 'horizontal',
        }));

        this.registerProfile('music', (meta) => ({
            hpack: 'center',
            vpack: 'center',
            stackView: meta.vertical ? 'vertical' : 'horizontal',
        }));
    }
}

export const orientationTable = new OrientationTable();

/**
 * BarOrientation
 * Objeto de orientación ligado a una instancia específica de barra (`stateVar`).
 * Cada microapp consulta a este objeto cómo orientarse según la barra donde vive.
 */
export class BarOrientation {
    constructor(stateVar, table = orientationTable) {
        this.state = stateVar;
        this.table = table || orientationTable;
    }

    get value() {
        return this.state?.value || {};
    }

    get pos() {
        return OrientationTable.normalizePos(this.state?.value?.pos || 'top');
    }

    get vertical() {
        return this.table.isVertical(this.pos);
    }

    getEdgeMeta() {
        return this.table.getEdgeMeta(this.pos);
    }

    resolve(widgetType = 'default') {
        return this.table.forWidget(widgetType, this.pos, this.value);
    }

    bind(widget, callback, widgetType = 'default') {
        if (!widget || typeof callback !== 'function') return;
        const notify = () => callback(this.resolve(widgetType), this);
        if (this.state && typeof widget.hook === 'function') {
            widget.hook(this.state, notify);
        }
        notify();
    }
}

export const isVertical = (pos) => orientationTable.isVertical(pos);

export const hookOrientation = (widget, stateVarOrOrientation, callback, widgetType = 'default') => {
    if (!widget || !stateVarOrOrientation || typeof callback !== 'function') return;
    if (stateVarOrOrientation instanceof BarOrientation) {
        stateVarOrOrientation.bind(widget, (spec, orient) => callback(spec.vertical, spec.pos, spec, orient), widgetType);
        return;
    }
    const orient = new BarOrientation(stateVarOrOrientation);
    orient.bind(widget, (spec) => callback(spec.vertical, spec.pos, spec, orient), widgetType);
};

export const getMargins = (pos = 'top', gap = 0, fill = true) =>
    orientationTable.getMargins(pos, gap, fill);

export const getAnchors = (pos = 'top', fill = true, align = 'center') =>
    orientationTable.getAnchors(pos, fill, align);

export { OrientationSwitcher } from './orientation_switcher.js';
