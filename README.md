# Saturno Desktop

Entorno de escritorio modular diseñado para **Turing Linux** sobre **Hyprland**.

## Compatibilidad

> **Requisito estricto:** Saturno Desktop está desarrollado y validado **exclusivamente para Hyprland `0.52.2`**.
> Versiones posteriores o anteriores de Hyprland introducen cambios en la sintaxis de reglas de capas (`layerrule`), IPC y ABI de plugins C++ (`hyprbars`, `liquidglass`, `dockfx`) que no están soportados.

## Arquitectura y funcionamiento

Saturno separa la interfaz de usuario del sistema base para permitir actualizaciones rápidas sin recompilar el sistema operativo:

- **`saturno-settings` (Python 3 + GTK4 / Libadwaita):** aplicación de ajustes, centro de control, menú de inicio, editor de barras y gestor de actualizaciones. En Turing Linux se ejecuta desde `~/.local/share/saturno-desktop/saturno-settings` con prioridad sobre el paquete base del sistema.
- **`ags/` (AGS v1):** barras de estado, dock de aplicaciones, indicadores y estilos dinámicos sincronizados con la paleta Material You.
- **Componentes nativos y plugins precompilados (`dist/saturno-bin-x86_64.tar.gz`):**
  - `turing-widgets`: motor de widgets de escritorio por ventana `Layer::Bottom` con detección automática de todas las barras activas en `positions.json`.
  - `turing-desktop-menu`: menú contextual nativo del escritorio.
  - `mpvpaper-daemon` / `mpvpaper-ctl` / `saturno-wall-gpu`: gestor de fondos estáticos y animados con extracción de paleta de colores.
  - `plugins/libhyprbars.so`, `plugins/libliquidglass.so`, `plugins/libdockfx.so`: plugins C++ compilados exclusivamente para Hyprland `0.52.2` (barra de títulos, efecto Liquid Glass y animaciones DockFX).
- **`hypr/`:** configuración base y scripts de inicio de sesión para Hyprland `0.52.2`.

## Instalación manual

```bash
git clone https://github.com/AumikuZan/saturno-desktop.git
cd saturno-desktop
./install.sh
```

El script `install.sh` conserva tu configuración de barras existente (`~/.config/ags/positions.json`) y recarga los procesos de interfaz en caliente.

## Actualizaciones y repositorios personalizados

En **Ajustes → Actualizaciones → Saturno**, el sistema permite:
- Actualizar o revertir (**Rollback**) cada componente por separado (`saturno-settings`, `ags`, `fonts`/`icons`, `widgets`, `wallpapers` y `plugins`).
- Cambiar el **Repositorio de Saturno** a tu propio *fork* en GitHub (`usuario/tu-saturno`) manteniendo exactamente esta estructura (`VERSION`, `saturno-settings/`, `ags/`, `fonts/`, `icons/` y opcionalmente `saturno-bin-x86_64.tar.gz` en Releases).

## Licencia

Distribuido bajo **PolyForm Noncommercial License 1.0.0** (uso gratuito exclusivamente para fines no comerciales). Consulta el archivo [`LICENSE`](LICENSE) para los términos completos.
