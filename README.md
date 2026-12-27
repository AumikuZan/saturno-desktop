# Saturno Desktop

Entorno gráfico modular para **Hyprland / Turing Linux** (Ajustes GTK4/Libadwaita, Centro de Control, Menú de Inicio, Editor de Barras AGS y Widgets nativos en Rust).

## Instalación / Inyección rápida en Hyprland

```bash
git clone https://github.com/AumikuZan/saturno-desktop.git
cd saturno-desktop
./install.sh
```

## Actualizaciones desde Ajustes (sin compilar)

En **Turing Linux → Ajustes → Actualizaciones → Saturno Desktop**, el sistema consulta automáticamente los *Releases* (o `VERSION` en `main`) de este repositorio e inyecta los archivos nuevos y binarios precompilados en caliente.

### Publicar una nueva versión

1. Actualiza el archivo `VERSION` (ej. `1.0.1`).
2. Haz `git commit && git push`.
3. Crea un **Release** en GitHub con tag `v1.0.1` y adjunta `dist/saturno-bin-x86_64.tar.gz` si actualizaste algún binario Rust (`turing-widgets`, `turing-desktop-menu`, `mpvpaper-daemon`).
