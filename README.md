# Saturno Desktop

Entorno de escritorio modular para **Turing Linux** sobre **Hyprland**.

## Compatibilidad

**Exclusivo para Hyprland `0.52.2`.**
Otras versiones modifican la ABI de plugins C++, el protocolo IPC y la sintaxis de reglas de capas (`layerrule`), por lo que no están soportadas.

## Estructura

| Ruta / Artefacto | Función |
| --- | --- |
| `saturno-settings/` | Configuración del sistema, panel lateral, menú de inicio y gestor de actualizaciones (Python 3, GTK4, Libadwaita). |
| `ags/` | Barras de estado, dock y estilos dinámicos (AGS v1). |
| `fonts/` · `icons/` | Fuente `Material Symbols Rounded` e iconos simbólicos del entorno. |
| `hypr/` | Configuración base y scripts de sesión para Hyprland `0.52.2`. |
| `saturno-bin-x86_64.tar.gz` *(Release)* | Binarios precompilados (`turing-widgets`, `turing-desktop-menu`, `mpvpaper-daemon`, `saturno-wall-gpu`) y plugins (`libhyprbars.so`, `libliquidglass.so`, `libdockfx.so`). |

## Instalación

```bash
git clone https://github.com/AumikuZan/saturno-desktop.git
cd saturno-desktop
./install.sh
```

`install.sh` conserva `~/.config/ags/positions.json`, instala fuentes e iconos de usuario y recarga barras, widgets y daemon de fondos. Los plugins C++ de Hyprland se aplican al reiniciar la sesión.

## Actualizaciones y repositorios propios

Desde **Ajustes → Actualizaciones → Saturno** cada componente (`Ajustes`, `Barras`, `Fuentes e iconos`, `Widgets`, `Motor de fondos` y `Plugins`) puede actualizarse o revertirse (*Rollback*) de forma independiente manteniendo hasta 5 respaldos locales.

Cualquier usuario puede apuntar Saturno a su propio repositorio de GitHub desde **Repositorio de Saturno → Cambiar**, conservando la estructura indicada en la tabla superior y un archivo `VERSION` en la raíz.

## Licencia

**PolyForm Noncommercial License 1.0.0** — uso gratuito únicamente para fines no comerciales. Ver [`LICENSE`](LICENSE).
