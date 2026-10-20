# Escenarios del simulador autónomo

Todos los escenarios producen únicamente datos con `source=SIMULATOR` e identificadores `AUTO:<run_key>:<actor>:<direction>`. Usa recintos de demostración y revisa la política del estacionamiento seleccionado: el motor aplica esa configuración real, no fuerza una autorización para hacer que el escenario parezca exitoso.

| Escenario | Comportamiento previsto | Validación principal |
|---|---|---|
| `NORMAL` | Llegadas escalonadas, autorización por reglas actuales, permanencia virtual y salida. | Entrada/salida con cámara virtual y sesiones confirmadas. |
| `RUSH_HOUR` | Sube la intensidad a 20 actores y reduce el intervalo. | Capacidad, concurrencia y rechazo al agotarse los cupos. |
| `NEAR_FULL` | Múltiples llegadas aceleradas para aproximarse al límite. | Ocupación y cupos protegidos. |
| `LOT_FULL` | Llegadas aceleradas hasta el límite de actores configurado. | No exceder capacidad; solicitudes posteriores se rechazan por reglas. |
| `RESERVED_ARRIVALS` | Usa una reserva confirmada, vigente y con vehículo del recinto si existe; si entra, la reserva se consume por el flujo normal. | Propiedad del vehículo, reserva y estado USED al confirmar. |
| `RESERVATION_NO_SHOW` | Crea actores marcados `NO_SHOW` que no generan una lectura ni ocupan cupo. | Ausencia de falsos eventos y sesiones. |
| `VISITORS` | Patentes de prueba desconocidas, sin usuario/vehículo sintético en las tablas de personas. | Política de visitantes y sesión sin cuenta. |
| `UNAUTHORIZED` | Patente desconocida; la política del recinto determina si se permite como visitante o se deniega. | Diferencia OPEN/MIXED frente a REGISTERED/GUARDED. |
| `CAMERA_FAILURE` | El adaptador informa una lectura con cámara temporalmente desconectada. | Evento de lectura y decisión de revisión, sin sesión nueva. |
| `BARRIER_FAILURE` | La lectura pasa por autorización, pero el comando MOCK responde con error. | No confirmar paso ni incrementar ocupación. |
| `DUPLICATE_READS` | Se reenvía dos veces la misma lectura con el mismo identificador idempotente. | Una sola fila de evento y ningún doble movimiento. |
| `ENTRY_ONLY` | Solo se observa entrada; el actor sale luego del mundo virtual, sin lectura de egreso. | Diferencia entre verdad simulada y sesión/ocupación conocida. |
| `BICYCLE_HIGH_DEMAND` | Llegadas al bicicletero con credenciales internas `MOCK-BIKE-*`, algunas asociadas a reservas y bicicletas registradas vigentes; el resto puede representar visitantes sin cuenta. | Política y capacidad de bicicletas, reserva/propiedad cuando corresponda, confirmación MOCK y sesión con `bicycle_id` o visitante sin cuenta. No valida QR institucional. |

La semilla fija hace reproducible la secuencia de patentes de prueba siempre que las patentes no estén ocupando una sesión anterior. Si una patente determinista sigue activa en PostgreSQL, el motor elige el siguiente valor disponible para respetar la restricción de una sesión activa por patente.

## Recorrido de demostración

1. Inicia sesión como ADMIN y abre `/simulator`.
2. Elige un recinto de prueba con política OPEN o MIXED y un punto `BIDIRECTIONAL`; inicia `VISITORS` con semilla conocida, velocidad 100 % e intensidad 3.
3. Observa cómo el carril cambia desde llegada a acceso y después a dentro, y cómo la sesión incrementa la ocupación solo después de la confirmación MOCK.
4. Deja correr hasta la salida, o pausa/reanuda para mostrar los controles. La tabla de eventos y el historial de `/guard` consultan registros persistidos.
5. Reinicia el mismo escenario. El sistema crea otra ejecución con el mismo patrón y conserva auditoría, eventos y sesiones anteriores.
6. Configura un recinto de demostración solo con punto `ENTRY`, ejecuta `ENTRY_ONLY` y compara mundo simulado con ocupación observada. El sistema no inventa un evento EXIT ni cierra la sesión estimada.

No usar una reserva real durante una demostración sin revisar previamente que su horario esté vigente: `RESERVED_ARRIVALS` puede convertirla en USED tras una entrada confirmada. Reiniciar o detener una ejecución no elimina ni revierte movimientos ya confirmados.
