# Original User Request

## Initial Request — 2026-10-26T06:32:50Z

Reconstrucción completa y optimización profunda de AGS: arranque instantáneo desacoplando la compilación síncrona de Sass, restauración total de fidelidad gráfica (transparencias, blur en Hyprland, paleta Material You dinámica y notificaciones), limpieza profunda y agresiva de código redundante/obsoleto en todo el repositorio, e implementación del sistema interactivo Saturno (arrastre físico total de la barra con Super+K, arrastre individual de aplicaciones entre barras, ajuste de grosor con la rueda del ratón y persistencia en positions.json), con soporte para inspección vía navegador en 127.0.0.1:9222.

Working directory: /home/tur/.config/ags
Integrity mode: development

## Requirements

### R1. Restauración de Integridad, Rendimiento y Arranque Rápido de AGS
- Inicio instantáneo (<1.5s): cargar estilos CSS precompilados en el arranque sin ejecuciones síncronas bloqueantes de Sass.
- Restaurar y garantizar al 100% las transparencias, el blur de Hyprland (`layerrule = blur, .*` e `ignorealpha`) y la generación dinámica de colores Material You (`colorgen.sh` / `switchwall.sh`).
- Asegurar que no existan excepciones ni cierres en el centro ni en la lista de notificaciones (`notification.js`).

### R2. Saturno: Modo de Manipulación Física de Barra con Super+K
- Al presionar `Super + K`, conmutar el Modo Edición interactivo directo en pantalla:
  - **Apagado total de botones:** Toda la barra desactiva su interacción habitual para evitar clics accidentales durante la manipulación.
  - **Arrastre físico total de la barra:** Toda la superficie de la barra actúa como área de agarre directo con el ratón para moverla y pegarla a cualquier orilla (arriba, abajo, izquierda, derecha) en Wayland.
  - **Calibración de grosor por Scroll:** Hacer scroll con la rueda del ratón sobre la barra en modo Super+K ajusta el grosor en píxeles de forma fluida y en caliente.
  - **Persistencia en positions.json:** Al confirmar o pulsar Super+K de nuevo, la geometría se guarda de forma persistente.

### R3. Arrastre Individual de Aplicaciones entre Barras (Módulo Apps)
- En modo `Super + K`, los iconos individuales de las aplicaciones ancladas (módulo DockApps/AppDock) se pueden arrastrar individualmente.
- Al soltar una aplicación sobre otra barra o dock del sistema, se traslada y ancla automáticamente en el destino y se desancla de la barra origen, actualizando `positions.json`.

### R4. Limpieza Profunda y Reducción Agresiva de Código Redundante
- Auditar y podar scripts obsoletos de hardware y mantenimiento residual en `scripts/` (ej. scripts de throttling HP, reparación grub, scripts duplicados).
- Simplificar y deduplicar librerías y componentes en `modules/` sin perder funcionalidades clave, reduciendo drásticamente las líneas de código del proyecto.
- Mantener siempre respaldos seguros antes de eliminar cualquier archivo.

### R5. Inspección y Referencias Vía Navegador
- Utilizar el puerto de depuración 127.0.0.1:9222 para verificar o inspeccionar referencias visuales o web cuando sea necesario.

## Acceptance Criteria

### Rendimiento y Fidelidad Gráfica
- [ ] AGS inicia en menos de 1.5 segundos sin congelamiento por Dart Sass.
- [ ] Transparencias y blur de Hyprland están activos y visibles en la barra, docks y menús.
- [ ] La paleta de colores Material You responde dinámicamente al cambio de fondo de pantalla sin errores CSS de GTK.
- [ ] El centro de notificaciones funciona sin excepciones de `notifObject is undefined`.

### Modo Saturno e Interacción Física
- [ ] Al pulsar `Super + K`, los botones de la barra quedan desactivados y toda la superficie permite arrastrar físicamente la barra a otra orilla.
- [ ] La rueda del ratón sobre la barra en modo Super+K modifica su grosor inmediatamente.
- [ ] Las aplicaciones individuales pueden arrastrarse entre barras, migrando su anclaje de una barra a otra en `positions.json`.
- [ ] Al salir del modo, la configuración se consolida y la interactividad normal se restaura.

### Limpieza de Código
- [ ] Reducción neta y cuantificada de líneas de código y eliminación de scripts obsoletos/redundantes.

## Follow-up — 2026-10-26T16:05:08Z

El usuario solicita continuar. Por favor retoma la orquestación del proyecto: consolida la reevaluación del Hito M1 y procede de inmediato con los Hitos M2 (notificaciones y limpieza masiva >5000 líneas), M3 (modo interactivo Saturno con arrastre físico de la barra y ajuste de grosor por scroll), M4 (arrastre individual de apps entre barras y conexión de depuración 127.0.0.1:9222) y M5 (verificación final).

## Follow-up — 2026-10-26T16:53:32Z

F1 through F6 suites all passed 100% (61/61 tests passed). The BVA_F6.6 scanner test was fixed and verified. Please proceed with M2 gate check and launch M3.
