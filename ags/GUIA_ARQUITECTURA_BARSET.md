# Especificación Técnica y Guía de Implementación para Agentes
## Sistema Unificado `barset`, Arquitectura POO y Modularización de AGS / Hyprland

Esta guía contiene la arquitectura completa, dependencias, rutas de archivos, código fuente y comandos de terminal necesarios para reproducir o mantener el sistema de barras, docks y estilos modulares en AGS (Aylur's GTK Shell) sobre Hyprland.

---

## 1. Resumen Ejecutivo de la Arquitectura

```mermaid
flowchart TD
    subgraph CLI ["Capa de Control (CLI / Terminal)"]
        Barset["barset (scripts/rings/barset)"]
        Dockset["dockset (proxy a barset dock)"]
    end

    subgraph Core ["Capa Lógica y Registro (POO)"]
        Registry["PanelRegistry (modules/bar/registry.js)"]
        State["positions.json / variables.js"]
    end

    subgraph Panels ["Capa de Paneles (POO)"]
        BasePanel["Panel Base (modules/bar/panel.js)"]
        BarPanel["BarPanel (modules/bar/main.js)"]
        DockPanel["DockPanel (modules/bar/appdock.js)"]
    end

    subgraph Modules ["Componentes Desacoplados"]
        Switcher["OrientationSwitcher (modules/bar/orientation_switcher.js)"]
        DockApps["DockApps (modules/bar/dock/dockapps.js)"]
        Popover["DockPopoverManager (modules/bar/dock/popover.js)"]
    end

    subgraph Styles ["Arquitectura de Estilos Modular"]
        MasterCSS["style.css (16 líneas con @import)"]
        SubCSS["base.css | bar.css | dock.css | sidebars.css ..."]
        Compiler["scripts/compile_css.py"]
    end

    CLI --> Core
    Core --> Panels
    BasePanel --> BarPanel
    BasePanel --> DockPanel
    BarPanel --> Switcher
    DockPanel --> DockApps
    DockPanel --> Popover
    Compiler --> SubCSS --> MasterCSS
```

---

## 2. Problemas Previos y Causa Raíz

| Problema | Causa Raíz | Solución Aplicada |
| :--- | :--- | :--- |
| **Monolito de 1.090 líneas en `appdock.js`** | Se mezclaban la ventana de Wayland, el Overlay de previsualizaciones, el drawer de transferencia y la lógica de apps en un solo archivo. | Se aplicó POO dividiendo en clases especializadas: `Panel`, `DockApps` y `DockPopoverManager`. |
| **Monolito de 4.780 líneas en `style.css`** | Dart Sass compilaba todo a un solo archivo estático gigante. | Se convirtió `style.css` en un índice maestro de 16 líneas con `@import url('...')` nativo de GTK3. |
| **Superposición de interfaces horizontal y vertical** | Ambos widgets estaban en un `Widget.Box` y el método nativo `show_all()` de GTK3 forzaba `visible = true` en ambos a la vez. | Se creó la clase `OrientationSwitcher` basada en `GtkStack` con `set_no_show_all(true)`. |
| **Línea de la barra "gorda" / excesivamente gruesa** | La fecha horizontal incluía el día completo (`%A`) y `.bar-time` tenía un tamaño de fuente de `1.27rem` con paddings altos. | Se calibró a `%a %d/%m`, tipografía a `1.05rem` con `line-height: 1` y padding a `0.12rem`. |
| **Error `unknown @ rule at line 0`** | Dart Sass insertaba `@charset "UTF-8";` en la línea 0 de `style.css`. | Se compila con `--no-charset` y se limpia con script Python / `sed`. |
| **Errores de unidades en CSS (`Unit is missing`)** | GTK3 CSS rechaza valores porcentuales como `min-width: 100%`. | Se eliminaron porcentajes en favor de `hexpand: true, hpack: 'fill'` de GTK. |

---

## 3. Estructura de Archivos del Proyecto

```
~/.config/ags/
├── config.js                           # Punto de entrada de AGS (sin overlays visuales de edición)
├── init.js                             # Inicialización y llamada al compilador de CSS
├── variables.js                        # Variables globales reactivas y puente a PanelRegistry
├── positions.json                      # Persistencia JSON de geometrías y apps ancladas
├── scripts/
│   ├── compile_css.py                  # Compilador modular de hojas de estilo
│   └── rings/
│       ├── barset                      # Gestor CLI unificado de barras y dock
│       └── dockset                     # Proxy hacia 'barset dock "$@"'
├── modules/bar/
│   ├── panel.js                        # Clase abstracta Panel (POO)
│   ├── registry.js                     # Singleton PanelRegistry
│   ├── orientation.js                  # Utilidades geométricas y exportación del Switcher
│   ├── orientation_switcher.js         # Clase OrientationSwitcher (evita superposición)
│   ├── positions.js                    # Lectura y guardado de positions.json
│   ├── main.js                         # BarPanel (barra principal superior/lateral)
│   ├── appdock.js                      # DockPanel (dock de aplicaciones)
│   └── dock/
│       ├── dockapps.js                 # Clase DockApps (iconos, eventos Hyprland)
│       └── popover.js                  # Clase DockPopoverManager (ventanas y stash)
└── scss/
    ├── main.scss                       # Entrada SCSS limpia (~30 líneas)
    ├── _bar.scss                       # Estilos de la barra, fecha y reloj calibrados
    ├── _turbobattery.scss              # Animaciones y caja de batería turbo
    └── fallback/                       # Versiones CSS modulares precompiladas
        ├── style.css                   # Índice maestro (@import)
        ├── base.css, bar.css, dock.css, sidebars.css...
```

---

## 4. Código Fuente de las Clases Clave

### 4.1. Clase Base `Panel` (`modules/bar/panel.js`)
```javascript
import Widget from 'resource:///com/github/Aylur/ags/widget.js';
import { getMargins, isVertical } from './orientation.js';

export class Panel {
    constructor(options = {}) {
        this.id = options.id || 'bar';
        this.monitor = options.monitor || 0;
        this.displayName = options.displayName || this.id.toUpperCase();
        this.state = options.state;
        this.onUpdate = options.onUpdate || ((patch) => {});
        this.onApply = options.onApply || null;
        this.customClass = options.customClass || 'bar-bg';
        this.windowClass = options.windowClass || 'bar-window';
        this.exclusivity = options.exclusivity || 'exclusive';

        this.contentWidget = options.contentWidget || null;
        this.startWidget = options.startWidget || Widget.Box({});
        this.centerWidget = options.centerWidget || Widget.Box({});
        this.endWidget = options.endWidget || Widget.Box({});

        this._buildUI();
        this._bindState();
        this.apply();
    }

    _buildUI() {
        if (!this.contentWidget) {
            this.contentBox = Widget.CenterBox({
                className: this.customClass,
                startWidget: this.startWidget,
                centerWidget: this.centerWidget,
                endWidget: this.endWidget,
            });
            this.contentWidget = this.contentBox;
        }

        this.window = Widget.Window({
            monitor: this.monitor,
            name: `${this.id}${this.monitor}`,
            className: this.windowClass,
            layer: 'top',
            exclusivity: this.exclusivity,
            visible: true,
            child: this.contentWidget,
        });
    }

    _bindState() {
        if (this.state) {
            this.window.hook(this.state, () => this.apply());
        }
    }

    apply() {
        const { pos = 'top', align = 'center', fill = true, gap = 0 } = (this.state?.value || {});
        const v = isVertical(pos);

        this.window.anchor = [pos, ...(v ? ['top', 'bottom'] : ['left', 'right'])];
        this.window.margins = getMargins(pos, gap, fill);

        const isDocked = gap === 0 && fill;
        if (this.contentWidget?.toggleClassName) {
            this.contentWidget.toggleClassName(`${this.id}-docked`, isDocked);
            this.contentWidget.toggleClassName(`${this.id}-floating`, !isDocked);
            this.contentWidget.toggleClassName(`${this.id}-stretch`, fill);
            this.contentWidget.toggleClassName(`${this.id}-horizontal`, !v);
            this.contentWidget.toggleClassName(`${this.id}-vertical`, v);

            ['top', 'bottom', 'left', 'right'].forEach(p => {
                this.contentWidget.toggleClassName(`pos-${p}`, pos === p);
            });
        }

        ['top', 'bottom', 'left', 'right'].forEach(p => {
            this.window.toggleClassName(`${this.id}-pos-${p}`, pos === p);
        });

        if (this.contentWidget) {
            if ('vertical' in this.contentWidget) this.contentWidget.vertical = v;
            if ('hexpand' in this.contentWidget) this.contentWidget.hexpand = !v && fill;
            if ('vexpand' in this.contentWidget) this.contentWidget.vexpand = v && fill;
            if ('hpack' in this.contentWidget) this.contentWidget.hpack = (v || fill) ? 'fill' : align;
            if ('vpack' in this.contentWidget) this.contentWidget.vpack = (!v || fill) ? 'fill' : align;
        }

        this.window.toggleClassName(`${this.id}-vertical`, v);
        this.window.toggleClassName(`${this.id}-horizontal`, !v);

        if (typeof this.onApply === 'function') {
            this.onApply(this, { pos, align, fill, gap, v, isDocked });
        }
    }

    getWindow() {
        return this.window;
    }
}
```

---

### 4.2. Clase `OrientationSwitcher` (`modules/bar/orientation_switcher.js`)
```javascript
import Widget from 'resource:///com/github/Aylur/ags/widget.js';
import { isVertical } from './orientation.js';
import { barState } from '../../variables.js';

export class OrientationSwitcher {
    constructor(options = {}) {
        this.state = options.state || barState;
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

        // Bloquear show_all() de GTK en la vista inactiva
        if (this.horizontalWidget?.set_no_show_all) this.horizontalWidget.set_no_show_all(true);
        if (this.verticalWidget?.set_no_show_all) this.verticalWidget.set_no_show_all(true);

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

        if (this.state) {
            this.stack.hook(this.state, () => this.apply());
        }
        this.apply();
    }

    apply() {
        const pos = this.state?.value?.pos || 'top';
        const v = isVertical(pos);
        if (this.horizontalWidget) this.horizontalWidget.visible = !v;
        if (this.verticalWidget) this.verticalWidget.visible = v;

        this.stack.shown = v ? 'vertical' : 'horizontal';
        this.stack.toggleClassName('is-vertical', v);
        this.stack.toggleClassName('is-horizontal', !v);

        if (typeof this.onSwitch === 'function') {
            this.onSwitch(v, v ? this.verticalWidget : this.horizontalWidget, pos);
        }
    }

    getWidget() {
        return this.stack;
    }

    static create(options) {
        return new OrientationSwitcher(options).getWidget();
    }
}
```

---

## 5. Arquitectura de Estilos CSS Modular

### 5.1. Archivo Maestro `style.css` (16 líneas)
```css
/* ============================================================================== */
/* AGS Master Stylesheet (Modular Architecture)                                  */
/* ============================================================================== */
@import url('base.css');
@import url('bar.css');
@import url('dock.css');
@import url('editmode.css');
@import url('sidebars.css');
@import url('notifications.css');
@import url('osd.css');
@import url('overview.css');
@import url('osk.css');
@import url('session.css');
@import url('cheatsheet.css');
@import url('desktopbackground.css');
@import url('music.css');
```

### 5.2. Script Compilador (`scripts/compile_css.py`)
Compila cada módulo por separado para que el usuario pueda abrir archivos pequeños (ej. `bar.css` de ~600 líneas) en lugar de un archivo inmanejable de casi 5.000 líneas.
```bash
python3 ~/.config/ags/scripts/compile_css.py ~/.cache/ags/user/generated
```

---

## 6. Manual Completo de Comandos `barset`

Toda la configuración se realiza mediante el script ejecutable `barset`:

### 6.1. Control de Barras
```bash
# Posicionamiento de la barra principal
barset top                      # Barra superior
barset bottom                   # Barra inferior
barset left                     # Barra lateral izquierda
barset right                    # Barra lateral derecha

# Ajustes de dimensiones y estilo
barset bar --gap 0              # Barra pegada al borde de pantalla
barset bar --gap 8              # Separación de 8px (modo flotante)
barset bar --fill true          # Estirada a lo largo de todo el monitor
barset bar --fill false         # Modo píldora compacta
barset bar --align center       # Alineación del contenido (start|center|end)
```

### 6.2. Control del Dock de Aplicaciones
```bash
# Posicionamiento del Dock
barset dock bottom              # Dock en el fondo
barset dock top                 # Dock arriba
barset dock left                # Dock a la izquierda

# Márgenes y dimensiones del Dock
barset dock --gap 8             # Margen respecto a la orilla
barset dock --fill false        # Formato pastilla flotante independiente
barset dock --align center      # Centrado en pantalla
```

### 6.3. Configuración de Aplicación por Aplicación
```bash
# Listar aplicaciones ancladas actualmente
barset dock apps

# Anclar aplicaciones (por nombre o identificador .desktop)
barset dock pin spotify
barset dock pin discord
barset dock pin kitty

# Desanclar una aplicación
barset dock unpin firefox
```

### 6.4. Consulta de Estado
```bash
# Ver todo el estado en formato JSON
barset get

# Ver únicamente el estado del dock
barset get dock

# Ver únicamente el estado de la barra
barset get bar
```

---

## 7. Instrucciones Paso a Paso para Otro Agente

Para replicar este entorno en una instalación limpia o solucionar problemas:

1. **Verificar dependencias básicas:**
   - Asegurarse de que `python3`, `sass` (Dart Sass) y `hyprland` están presentes.
2. **Desplegar scripts de control:**
   - Copiar `scripts/rings/barset` y otorgar permisos de ejecución (`chmod +x scripts/rings/barset`).
   - Crear el symlink o script proxy `scripts/rings/dockset`.
3. **Compilar estilos modulares:**
   - Ejecutar `python3 scripts/compile_css.py ~/.cache/ags/user/generated`.
   - Verificar que `style.css` contiene solo las directivas `@import url(...)` y que no existe la regla `@charset` en la línea 0.
4. **Validación de sintaxis JavaScript:**
   - Ejecutar:
     ```bash
     node --check config.js init.js variables.js modules/bar/panel.js modules/bar/appdock.js modules/bar/main.js modules/bar/orientation_switcher.js modules/bar/dock/dockapps.js
     ```
5. **Comprobación de persistencia:**
   - Ejecutar `barset get` y verificar que `positions.json` se crea y lee correctamente con claves `bar` y `dock`.
6. **Procedimiento de Rollback:**
   - En caso de contingencia, ejecutar el script de restauración guardado:
     ```bash
     ~/.config/ags/rollback_backup/RESTORE.sh
     ```

