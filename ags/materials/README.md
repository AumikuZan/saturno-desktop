# Hypr-LiquidGlass Material Engine (`~/.config/ags/materials/`)

El motor gráfico de ventanas `hypr-liquidglass` separa la tubería óptica de captura/campo normal de la **ecuación física del material**, permitiendo cambiar de material en tiempo real o programar tus propios shaders GLSL ES 3.00 sin recompilar el plugin de C++.

## Materiales Incluidos

| ID (`plugin:liquidglass:material`) | Nombre | Descripción |
|---|---|---|
| `0` | **Liquid Glass** (`liquid`) | Cristal líquido óptico estilo iOS 26 / macOS Tahoe con refracción de Snell en menisco 3D, dispersión cromática RGB y pirámide Dual-Kawase profunda. |
| `1` | **Mineral Crystal** (`mineral`) | Cristal mineral físico (Cuarzo / Obsidiana / Jade / Mica) con micro-facetas cristalinas de Voronoi, vetas minerales refractivas, birrefringencia doble, absorción de profundidad Beer-Lambert y destellos de mica especular controlados por `grain`. |
| `2` | **Custom Shader** (`custom`) | Carga y compila en caliente `~/.config/ags/materials/custom.frag`. |

## Cómo crear o editar tu propio efecto (`custom.frag`)

1. Edita `~/.config/ags/materials/custom.frag`.
2. Activa el modo `custom` y recarga en vivo sin reiniciar Hyprland:
   ```bash
   fxset glass preset custom
   fxset glass reload
   # o directamente con hyprctl:
   hyprctl keyword plugin:liquidglass:material 2
   hyprctl liquidglass reload
   ```

## Uniforms Disponibles en `custom.frag`

- `sampler2D u_bgSharp`: Escena de fondo nítida a resolución `1.0x`.
- `sampler2D u_blur0`: Pirámide Dual-Kawase intermedia (esmerilado suave).
- `sampler2D u_blur1`: Pirámide Dual-Kawase profunda (esmerilado intenso).
- `sampler2D u_fieldTex`: Campo óptico continuo (`RG` = vector normal 2D del borde, `B` = factor de menisco `0..1`, `A` = máscara de silueta del widget).
- `sampler2D u_uiTex`: Textura original de la ventana o capa GTK/Wayland.
- `vec2 u_fbSize`: Resolución física del monitor en píxeles.
- `vec4 u_boxRect`: Rectángulo físico `(x, y, w, h)` de la superficie actual.
- `float u_bevelPx`, `u_refraction`, `u_dispersion`, `u_frost`, `u_rim`, `u_vibrancy`, `u_grain`, `u_tintAlpha`, `u_alpha`: Parámetros ópticos normalizados controlables desde el panel de AGS o `fxset`.
