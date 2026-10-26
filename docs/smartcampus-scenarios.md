# Escenarios observacionales Smart Campus

Estas secuencias por lote son datos de demostración con formato compatible con el ejemplo institucional. Requieren ADMIN y un recinto/punto existentes. En modo `HIKVISION_MODE=mock` se procesan con un adaptador Smart Campus local de demostración sin cambiar el modo global ni abrir red; la opción `smartcampus_mock` también sigue disponible para pruebas. Los lotes no consultan `SimulationRun`, no autorizan accesos ni emiten órdenes físicas.

Para un flujo continuo, iniciar el simulador vehicular en `/simulator` y abrir **Cámaras e integraciones**. Vincular una cámara de entrada (y opcionalmente una salida) al run activo; elegir el sentido recibido y cómo lo interpreta CampusMove. Configurar intensidad, probabilidades y retraso máximo. Las observaciones se producen automáticamente en cruces del motor existente y aparecen por SSE sin recargar. La semilla del run fija las lecturas nulas, enmascaradas, duplicadas, cámara desconectada y el retraso variable; estos parámetros no representan estadísticas reales de la UCT.

La cola de entregas tardías se persiste junto al run y se consume bajo el mismo bloqueo advisory que procesa movimientos. Pausar congela la entrega y reanudar la recupera; detener frena nuevos cruces. La persistencia del evento y el retiro de la cola comparten transacción PostgreSQL. El stream SSE envía datos operativos sin patente; ADMIN obtiene alcance institucional y MANAGER queda restringido por asignación.

## Escenarios disponibles

| Escenario | Secuencia | Qué permite revisar |
|---|---|---|
| `TRIO` | Patente ficticia completa, patente enmascarada y lectura null | Contrato recibido, calidad y separación de identidad |
| `NORMAL` | Entradas, máscara y lectura null | Conteo agregado con mapeo explícito |
| `RUSH_HOUR` | Diez lecturas sintéticas concentradas | Orden temporal, máscaras/null y aumento estimado |
| `DUPLICATE_READS` | El mismo JSON se recibe dos veces | Idempotencia; una fila y contador de repetición |
| `SAME_MASK_DIFFERENT_VEHICLES` | Misma máscara en dos eventos con instantes distintos | No deduplicar como si fuera el mismo vehículo ni asociar identidad |
| `DELAYED_EVENTS` | Inserción en orden distinto al tiempo observado | Bandera de recepción tardía y recálculo cronológico |
| `CAMERA_FAILURE` | Evento con cámara marcada desconectada | Evento pendiente y conteo preservado |
| `UNMAPPED_DIRECTION` | Sentido relativo no configurado | Dirección UNKNOWN y conteo preservado |
| `ENTRY_ONLY` | Tres lecturas de entrada | Estimación parcial y advertencia de que no se observan salidas |
| `INVALID_AND_NULL_READS` | Lectura null e inválida | Estadística de calidad sin asociación |

La generación por lote usa marcas de tiempo ficticias alrededor de la hora de ejecución y cadenas de patente reservadas para demostración. Los puntos/cámara se ajustan a la selección de la pantalla; la dirección solo se interpreta con `AccessPoint.integration_config.smartcampus.direction_map`, por ejemplo `{"acercandose":"ENTRY","alejandose":"EXIT"}`. En flujo continuo el mapeo se guarda por ejecución. No se asume por defecto el significado de ningún sentido.

## Lectura del cálculo

`GET /api/v1/integrations/smartcampus/occupancy?parking_lot_id={id}` devuelve solo el stream correspondiente al modo elegido: `SMART_CAMPUS` en modo observacional y `SMART_CAMPUS_MOCK` en modo de demo. El conteo inicia en cero no calibrado si no hay observación manual. Eventos con cámara desconectada, dirección no mapeada o delta fuera de límites quedan pendientes; el estado previo se conserva. Eventos direccionales mapeados afectan el estimado agregado en su orden de ocurrencia, aunque no tengan patente; la patente nunca se usa para correlacionar vehículos con máscaras repetidas.

La pantalla muestra confianza `LOW` o `MEDIUM`, la base calibrada/no calibrada, lecturas parciales/null, pendientes, inconsistencias, historial por evento y conciliaciones. Nunca muestra confianza alta: la API institucional no aporta confirmación física independiente. La conciliación autorizada existente requiere Manager con `can_adjust_occupancy`, un conteo dentro de capacidad y motivo; se audita y se usa como línea base para eventos posteriores. Esta estimación es operativa/indicativa y no sustituye un sensor ni interviene silenciosamente en autorización o sesiones.

Las pruebas unitarias del flujo usan SQLite temporal solo para lógica y permisos. La comprobación de almacenamiento PostgreSQL corre separada contra un esquema aleatorio temporal (`UCT_RUN_POSTGRES_TESTS=1` y `UCT_TEST_DATABASE_URL`); nunca apunta al volumen de desarrollo.
