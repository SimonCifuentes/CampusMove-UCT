# Reconstrucción del historial de desarrollo

El proyecto se trabajó localmente antes de su publicación. El repositorio conservaba un snapshot consolidado del 20 de octubre de 2026, sin commits intermedios ni reflogs de esas sesiones. Para que el historial público refleje el trabajo local que sí quedó en los archivos, los cambios disponibles se separaron por la fecha de última modificación conservada por Windows (NTFS). Cada commit usa la hora de guardado más reciente de los archivos incluidos ese día.

Esta reconstrucción conserva la fecha local registrada en los archivos; no recupera versiones anteriores de un mismo archivo ni permite afirmar qué líneas cambiaron en cada edición intermedia. Los archivos sin snapshot anterior se incluyen con su versión disponible al momento del último guardado. La referencia local `backup/pre-timeline-rebuild-20261202` conserva el snapshot consolidado publicado antes de esta reconstrucción.

| Fecha local | Commit | Archivos agrupados |
|---|---|---:|
| 2026-10-23 | `feat: preparar interfaz y adaptadores` | 7 |
| 2026-10-26 | `feat: mejorar QR, reservas y notificaciones` | 23 |
| 2026-10-27 | `feat: ajustar asignaciones de encargados` | 1 |
| 2026-10-28 | `feat: completar simulador autonomo y casos de uso` | 33 |
| 2026-10-29 | `feat: agregar analisis y estimacion Smart Campus` | 7 |
| 2026-10-30 | `feat: completar perfiles, recursos y paneles` | 22 |
| 2026-11-12 | `feat: refinar interfaz de administracion` | 3 |
| 2026-12-01 | `docs: agregar informe de Etapa 1` | 1 |
| 2026-12-02 | `docs: agregar informe de Etapa 2 e historial` | 3 |
| 2026-12-02 | `docs: finalizar informe de Etapa 2` | 2 |
| 2026-12-02 | `docs: finalizar informe de Etapa 1` | 2 |
| 2026-12-02 | `docs: mejorar diagramas de Etapa 2` | 2 |
| 2026-12-02 | `docs: simplificar diagramas de Etapa 2` | 2 |
| 2026-12-02 | `docs: agregar informe de Etapa 3` | 3 |
| 2026-12-02 | `docs: precisar API Smart Campus y cámaras` | 2 |
| 2026-12-02 | `docs: agregar informe de Etapa 4` | 3 |

La secuencia conserva el commit base del 20 de octubre de 2026 y ordena los cambios posteriores por estas marcas locales. Las fechas se usan como evidencia de guardado de los archivos, no como reconstrucción de cada versión intermedia.
