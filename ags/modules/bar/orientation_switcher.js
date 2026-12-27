import Widget from 'resource:///com/github/Aylur/ags/widget.js';
import { BarOrientation, isVertical } from './orientation.js';
import { barState } from '../../variables.js';

/**
 * OrientationSwitcher (POO)
 *
 * Componente modular desacoplado que conmuta mutuamente y de forma estricta
 * entre la versión horizontal y la versión vertical de un widget según `BarOrientation`
 * (consultando a `OrientationTable` por la barra padre de la microapp).
 */
export class OrientationSwitcher {
    /**
     * @param {Object} options
     * @param {BarOrientation} [options.orientation] - Contexto de orientación de la barra padre
     * @param {Variable} [options.state] - Variable reactiva alternativa si no se pasó `orientation`
     * @param {string} [options.widgetType] - Perfil en `OrientationTable`
     * @param {Widget|Function} options.horizontal - Vista horizontal ('top' / 'bottom')
     * @param {Widget|Function} options.vertical - Vista vertical ('left' / 'right')
     * @param {string} [options.transition] - Transición ('none', 'crossfade', etc.)
     * @param {number} [options.transitionDuration] - Duración de transición en ms
     * @param {string} [options.className] - Clase CSS del contenedor
     * @param {Function} [options.onSwitch] - Callback opcional al cambiar de orientación
     */
    constructor(options = {}) {
        this.orientation = options.orientation instanceof BarOrientation
            ? options.orientation
            : new BarOrientation(options.state || barState);
        this.state = this.orientation.state;
        this.widgetType = options.widgetType || 'default';
        this.className = options.className || 'orientation-switcher';
        this.transition = options.transition || 'none';
        this.transitionDuration = options.transitionDuration || 150;
        this.onSwitch = options.onSwitch || null;

        this.horizontalWidget = typeof options.horizontal === 'function'
            ? options.horizontal()
            : (options.horizontal || Widget.Box({}));

        this.verticalWidget = typeof options.vertical === 'function'
            ? options.vertical()
            : (options.vertical || Widget.Box({}));

        if (this.horizontalWidget?.set_no_show_all) {
            this.horizontalWidget.set_no_show_all(true);
        }
        if (this.verticalWidget?.set_no_show_all) {
            this.verticalWidget.set_no_show_all(true);
        }

        this._buildUI();
        this._bindState();
        this.apply();
    }

    _buildUI() {
        this.stack = Widget.Stack({
            className: this.className,
            homogeneous: false,
            transition: this.transition,
            transitionDuration: this.transitionDuration,
            children: {
                'horizontal': this.horizontalWidget,
                'vertical': this.verticalWidget,
            },
        });
    }

    _bindState() {
        if (this.state) {
            this.stack.hook(this.state, () => this.apply());
        }
    }

    apply() {
        const spec = this.orientation.resolve(this.widgetType);
        const v = Boolean(spec.vertical);
        const pos = spec.pos;
        const targetView = spec.stackView || (v ? 'vertical' : 'horizontal');

        if (this.horizontalWidget) {
            this.horizontalWidget.visible = !v;
        }
        if (this.verticalWidget) {
            this.verticalWidget.visible = v;
        }

        this.stack.shown = targetView;
        this.stack.toggleClassName('is-vertical', v);
        this.stack.toggleClassName('is-horizontal', !v);

        if (typeof this.onSwitch === 'function') {
            const activeWidget = v ? this.verticalWidget : this.horizontalWidget;
            this.onSwitch(v, activeWidget, pos, spec);
        }
    }

    getWidget() {
        return this.stack;
    }

    isVertical() {
        return isVertical(this.orientation.pos);
    }

    static create(options) {
        const instance = new OrientationSwitcher(options);
        return instance.getWidget();
    }
}
