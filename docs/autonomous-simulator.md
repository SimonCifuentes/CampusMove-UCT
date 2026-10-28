# Simulador autónomo CampusMove

El simulador autónomo ejecuta un mundo virtual persistente usando PostgreSQL y `MockHikvisionAdapter`. El flujo de entrada conserva las etapas de lectura, decisión, comando MOCK, confirmación del paso y creación de sesión. Ninguna acción de este módulo contacta dispositivos físicos ni requiere credenciales HikCentral. `HIKVISION_MODE=mock` es obligatorio para iniciar escenarios.

## Arquitectura y límites

- `SimulationRun` guarda controles, semilla, velocidad, intensidad y avance. `SimulationActor` mantiene el estado verdadero de vehículos y bicicletas virtuales por separado de las sesiones observadas por CampusMove.
- El scheduler se inicia con FastAPI y reanuda ejecuciones `RUNNING` guardadas después de reiniciar el proceso. PostgreSQL advisory lock elige un procesador entre múltiples workers; los identificadores externos deterministas de cada actor hacen idempotente el reintento después de una caída.
- Cada movimiento usa los servicios existentes de acceso, barrera MOCK, reservas y sesiones. Los cupos se consumen solo al confirmar el paso. Una reserva activa de vehículo solo se utiliza si se selecciona `RESERVED_ARRIVALS`; en ese escenario su uso previsto pasa a `USED` tras el ingreso confirmado.
- El origen y la semilla quedan asociados a `AccessEvent.raw_payload`; las operaciones de control generan auditoría. Los visitantes se registran por patente y pueden persistir como sesiones sin cuenta ni vehículo.
- Para puntos que no tienen dirección de salida, el actor virtual sale del mundo sin fabricar ANPR de egreso. La sesión conocida queda activa y se expone el descuadre entre mundo y ocupación observada; la conciliación manual/institucional sigue siendo necesaria.
- La lectura se envía al adaptador MOCK. La integración Artemis real continúa siendo consulta de solo lectura independiente, sin suscripciones ni órdenes físicas.
- Los actores pueden ser vehículos con patente o bicicletas con identificadores de credencial MOCK. `BICYCLE_HIGH_DEMAND` pasa por la política del bicicletero, disponibilidad, autorizaciones y sesión de acceso reales de CampusMove; los visitantes pueden entrar sin usuario ni bicicleta registrada. La credencial es solo de prueba y no es un QR seguro ni una credencial institucional.
- En recintos de entrada solamente, una bicicleta también puede salir del mundo virtual sin evento físico de salida fabricado; su sesión conocida permanece abierta y el descuadre queda visible.
- Smart Campus demostrativo puede vincularse a una ejecución vehicular activa desde **Cámaras e integraciones**. Reutiliza el mismo scheduler, actores, velocidad y semilla: no crea un segundo motor. En cada cruce de actor frente a una cámara seleccionada se fabrica una observación ANPR UCT-shaped. Solo se entrega el payload observable (`fecha`, `punto`, `acceso`, `sentido`, `patente` y, si corresponde, estado de cámara); el estimador no consulta actor, sesión ni ocupación verdadera.
- El enlace habilita generación continua hasta **Detener**; `max_movements` deja de limitar esa ejecución mientras el enlace esté activo. La intensidad actualiza la frecuencia del motor existente y la velocidad sigue siendo controlable desde el simulador. Desvincular vuelve al límite `max_movements`.
- Probabilidades de lectura nula, duplicación, enmascaramiento y caída de cámara son parámetros de demostración, reproducibles por semilla. El retraso configurado es un máximo con variación determinista, por lo que pueden llegar lecturas fuera de orden. Una cola en `SimulationRun.settings` persiste payloads en tránsito para reanudar sin duplicar registros tras pausa o reinicio.
- Las observaciones usan un `SmartCampusAdapter` local en modo `smartcampus_mock`; `HIKVISION_MODE` permanece `mock`, sin red institucional ni órdenes físicas. Patentes completas ficticias no identifican cuentas. Lecturas nulas/enmascaradas no se asocian a vehículos ni crean sesiones. Un evento puede actualizar la estimación antes de que el acceso virtual confirme el paso, por lo que la diferencia entre conteo observado y mundo simulado es intencional y visible.
- Cada observación publica SSE persistente; el cliente React existente invalida y actualiza paneles sin recarga. ADMIN ve la institución y MANAGER solo eventos de recintos asignados con `can_view_operations`.

## Controles API

Todos los endpoints de administración requieren token ADMIN; GUARD y USER no pueden iniciar, pausar, reanudar, detener, reiniciar ni cambiar la velocidad.

| Método y ruta | Acción |
|---|---|
| `GET /api/v1/admin/simulator` | Estado de la ejecución activa/reciente, ocupación, mundo virtual, cámaras, barreras y últimos eventos. |
| `POST /api/v1/admin/simulator/start` | Crea una ejecución. Acepta `parking_lot_id`, `scenario`, `seed`, `speed_percent`, `intensity`, `max_movements`. |
| `POST /api/v1/admin/simulator/{id}/pause` | Pausa los movimientos. |
| `POST /api/v1/admin/simulator/{id}/resume` | Reanuda la ejecución persistida. |
| `POST /api/v1/admin/simulator/{id}/stop` | Detiene la creación y procesamiento de nuevos movimientos. |
| `POST /api/v1/admin/simulator/{id}/evacuate` | Detiene nuevas llegadas y genera salidas simuladas para actores dentro y sesiones abiertas del recinto, incluso de ejecuciones anteriores. Cada salida vuelve a pasar por autorización; la sesión solo se cierra al confirmar el paso. Requiere un punto de salida activo. |
| `POST /api/v1/admin/simulator/{id}/reset` | Conserva la ejecución y sus registros anteriores, y crea otra con la misma semilla/configuración. |
| `PATCH /api/v1/admin/simulator/{id}/speed` | Cambia `speed_percent` e `intensity` mientras la ejecución está activa. |
| `PUT /api/v1/admin/simulator/{id}/smartcampus` | ADMIN vincula/desvincula fuente continua. Recibe cámara(s), sentido observado e interpretación, tráfico, probabilidades y retraso máximo; registra auditoría. |

El formulario permite entre 1 y 500 movimientos, intensidad 1–20 y velocidad 25–1000 %. La velocidad se aplica a intervalos virtuales; no altera la hora del sistema ni las fechas de reservas reales. `max_movements` limita el número de actores de prueba de la ejecución. `BICYCLE_HIGH_DEMAND` requiere seleccionar un bicicletero.

## Ejecutar y demostrar

Con Docker Compose activo, abrir `/simulator` como ADMIN; seleccionar campus, estacionamiento, escenario, semilla, velocidad e intensidad; iniciar. Después, en **Cámaras e integraciones**, seleccionar las cámaras de entrada/salida y mapear explícitamente cada sentido recibido. Elegir probabilidades y retraso demostrativos, y pulsar **Vincular a sesión activa**. El motor genera observaciones durante la ejecución; los paneles se actualizan por SSE. Pausar conserva la cola; reanudar la procesa. Detener finaliza la emisión. Los escenarios por lotes siguen disponibles para pruebas deterministas.

Desde la raíz del proyecto:

```powershell
docker compose exec api alembic -c alembic.ini upgrade head
docker compose up -d --build api frontend
```

Para validar en una base PostgreSQL de pruebas aislada, usar `UCT_TEST_DATABASE_URL` y `UCT_RUN_POSTGRES_TESTS=1`; ver `docs/demo-scenarios.md`. La suite de SQLite sirve para pruebas unitarias/end-to-end de lógica, pero no valida advisory locks, transacciones ni concurrencia de PostgreSQL.

## Alcance de los escenarios

Además de los escenarios listados en la interfaz, `BICYCLE_HIGH_DEMAND` genera movimientos con credenciales `MOCK-BIKE-*` en un bicicletero. Puede asociar actores a bicicletas y reservas propias válidas; los visitantes simulados no generan cuentas ni bicicletas ficticias. El flujo físico de QR/credencial institucional sigue pendiente de definición y validación de UCT.

Los escenarios registrados son: `NORMAL`, `RUSH_HOUR`, `NEAR_FULL`, `LOT_FULL`, `RESERVED_ARRIVALS`, `RESERVATION_NO_SHOW`, `VISITORS`, `UNAUTHORIZED`, `CAMERA_FAILURE`, `BARRIER_FAILURE`, `DUPLICATE_READS` y `ENTRY_ONLY`. Cada decisión se sigue tomando con las políticas, horarios, capacidad, reservas y permisos vigentes en el recinto. Los nombres describen la presión/condición de prueba; por ejemplo, una patente desconocida puede ingresar si la política OPEN/MIXED admite visitantes.

`RESET` no elimina sesiones ni eventos previos. `STOP` puede dejar sesiones confirmadas activas porque no simula salidas. Usa **Retirar vehículos dentro** para procesar sesiones abiertas de esa ejecución y de simulaciones anteriores con el flujo normal de salida. En recintos sin un punto de salida activo, la acción no está disponible; si falta identidad en una sesión, requiere revisión manual. La ocupación no se reduce a la fuerza.
