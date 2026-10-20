# Avance de desarrollo — UCT

Estado al 20 de octubre de 2026: fases 1–9 implementadas; la fase 10 documenta los prototipos UCT y prepara consultas Artemis de solo lectura. La fase 8 procesa accesos simulados y persiste sesiones solo tras confirmar el paso. No hay conexión real con HikCentral.

## Arquitectura

- FastAPI publica rutas versionadas en `/api/v1`. SQLAlchemy modela las entidades y Alembic controla el esquema PostgreSQL.
- `app/routes/facilities.py` concentra las operaciones de instalaciones y aplica permisos en el servidor. `app/facility_schemas.py` valida entradas y separa los datos públicos de la configuración administrativa.
- `app/services/lot_policy.py` evalúa las modalidades `OPEN`, `REGISTERED`, `MIXED` y `GUARDED` con hechos provistos por un llamador interno confiable. Considera estado del campus y estacionamiento, horarios, excepciones, capacidad, reservas, autorización, visitantes y reglas especiales. Devuelve una decisión reutilizable sin enviar comandos físicos.
- La ocupación registrada se deriva de sesiones activas; `occupancy_observations` guarda mediciones externas confirmadas por separado. La cifra efectiva conserva el mayor de ambos valores.
- Los cambios administrativos generan filas en `audit_logs` con actor, acción, recurso y fecha. Las consultas de `GUARD` se limitan a estacionamientos asignados; `USER` recibe solo instalaciones activas y campos no sensibles; `ADMIN` administra la configuración.
- `app/routes/resources.py` separa recursos propios, administración y consultas mínimas de guardias. `app/services/asset_registry.py` centraliza identificación de patentes y comprobaciones de recursos para futuras reservas. Ninguna clasificación de patente implica autorización de acceso.
- `app/integrations/hikvision.py` fija una interfaz independiente de reservas y permisos. `HIKVISION_MODE=mock` selecciona un dispositivo lógico sin red ni hardware. `HikCentralAdapter` tiene cliente Artemis de lectura con rutas permitidas basadas en `docs/openapi-api.yaml`; su autenticador no se inventa y queda pendiente de documentación/validación UCT.
- `app/services/reservations.py` calcula horario continuo, pico de intervalos solapados y capacidad libre para ingresos sin reserva. Se invoca desde rutas de negocio sin depender del adaptador de cámaras. El flujo futuro del simulador consumirá esta misma información.

## Migraciones y compatibilidad

`0001_initial` creó el esquema original; `0002_auth` añadió autenticación y control de roles. `0003_admin` amplió campus, estacionamientos y puntos de acceso, creó horarios, excepciones y observaciones de ocupación. `0004_assets` añade tipo, marca, modelo y color a vehículos, y marca, modelo, color y serie opcional única a bicicletas. El tipo de vehículo heredado queda en `CAR`; las filas existentes se conservan y no se recrean las tablas.

En PostgreSQL 16 real se aplicó `0003_admin` partiendo de `0002_auth` con filas heredadas de prueba. Se comprobaron su conservación, los códigos generados, la conversión de dirección, 24 tablas públicas en total y ausencia de diferencias con `alembic check`. Se retiraron solamente las filas temporales. El volumen Docker no se reinició ni eliminó.

`0004_assets` se aplicó después sobre el mismo PostgreSQL. Se verificó `0004_assets (head)`, las columnas nuevas en ambas tablas y ausencia de diferencias con `alembic check`. La API se reconstruyó sin reiniciar el servicio de base de datos. Una prueba HTTP real creó y consultó un vehículo y una bicicleta, aplicó baja lógica y retiró sus filas temporales de prueba por identificador.

La fase 7 utilizó la tabla `reservations`, sus índices, estados y restricciones existentes, sin migración adicional. En esa fase PostgreSQL quedó en `0004_assets (head)`; la fase 8 añadió después `0005_access`.

## Endpoints de la fase 5

Prefijo común `/api/v1`. Toda ruta requiere token; las escrituras y rutas `/configuration` requieren `ADMIN`.

| Método y ruta | Función |
| --- | --- |
| `GET /campuses`, `GET /campuses/{id}` | Consultar campus visibles |
| `POST /campuses`, `PATCH /campuses/{id}` | Crear y editar, incluido estado |
| `DELETE /campuses/{id}` | Eliminar solo si no tiene estacionamientos |
| `GET /parking-lots`, `GET /parking-lots/{id}` | Consultar estacionamientos visibles |
| `POST /parking-lots`, `PATCH /parking-lots/{id}` | Crear y configurar aforo, reservas, visitantes, política y estado |
| `GET /parking-lots/{id}/configuration` | Configuración administrativa |
| `GET/POST /parking-lots/{id}/access-points` | Listar o crear puntos |
| `GET/PATCH /parking-lots/{id}/access-points/{point_id}` | Consultar o modificar punto |
| `GET /parking-lots/{id}/access-points/{point_id}/configuration` | Configuración administrativa del punto |
| `GET/PUT /parking-lots/{id}/schedules` | Consultar o reemplazar horarios y excepciones de forma atómica |

Las rutas de autenticación, usuarios, vehículos, bicicletas, guardias, auditoría y operaciones de las fases previas continúan disponibles. OpenAPI en `/docs` describe esquemas y respuestas.

## Recursos y endpoints de la fase 6

- Vehículos: patente normalizada única, propietario, tipo `CAR` o `MOTORCYCLE`, marca, modelo, color, descripción, estado y fechas. Bicicletas: código interno único, serie opcional única, propietario, marca, modelo, color, descripción, estado y fechas. La baja es lógica; las referencias históricas a reservas, sesiones y eventos se conservan.
- Propietario: `GET/POST /vehicles`, `GET/PATCH/DELETE /vehicles/{id}` y equivalentes para `/bicycles`. No se acepta `user_id` en cuerpos. Lecturas o cambios ajenos devuelven 404.
- `ADMIN`: `GET /admin/vehicles`, `GET/PATCH/DELETE /admin/vehicles/{id}`, `GET /admin/vehicles/{id}/history` y equivalentes para bicicletas. Listas filtrables por `user_id`. Cambios administrativos auditados con actor, acción, recurso, fecha y campos cambiados, sin copiar valores personales al log.
- `GUARD` asignado: `GET /guard/parking-lots/{lot_id}/plates/{plate}/classification` y `GET /guard/parking-lots/{lot_id}/bicycles/{identifier}/status`. Devuelven solo estado mínimo; no exponen propietario ni permiten modificaciones.
- La baja o el cambio de identificador se bloquea con una sesión activa o reserva futura pendiente/confirmada. Los registros inactivos conservan la unicidad de patente, código y serie.

El servicio `classify_plate` distingue `REGISTERED`, `INACTIVE`, `UNKNOWN` e `INVALID`. Una patente desconocida puede corresponder a un visitante sin cuenta y no crea usuario ni vehículo. `check_vehicle_for_reservation` comprueba propiedad, actividad, patente, compatibilidad del estacionamiento y permisos para la política `REGISTERED`; el motor de reservas añade intervalo, aforo y concurrencia. La validación de patente es sintáctica, basada en los formatos del [Decreto 53](https://www.bcn.cl/leychile/navegar?i=133287) y su [modificación para motocicletas](https://nuevo.leychile.cl/servicios/Consulta/Exportar?exportar_con_notas_al_pie=True&exportar_con_notas_bcn=True&exportar_con_notas_originales=True&exportar_formato=pdf&hddResultadoExportar=1054458.2013-10-23.0.0%23&nombrearchivo=Decreto-117_27-SEP-2013&radioExportar=Normas); no consulta el Registro Civil.

## Motor de reservas de la fase 7

`POST /api/v1/reservations` crea una reserva confirmada para exactamente un vehículo o bicicleta del titular. Exige recurso activo, recinto compatible y habilitado, permiso institucional cuando corresponde, intervalo dentro de horario y cupo reservable. Limita duración a 15 minutos–24 horas y horizonte a 30 días. La fila del estacionamiento se bloquea con `FOR UPDATE` en PostgreSQL antes de consultar y escribir capacidad; también se bloquea la fila del recurso para impedir solapamientos de ese mismo vehículo o bicicleta en recintos distintos. Los cambios o bajas del recurso comparten ese bloqueo. Las reservas no abren barreras ni generan sesiones.

`GET /api/v1/reservations`, `GET /api/v1/reservations/{id}` y `DELETE /api/v1/reservations/{id}` permiten consultar y cancelar solo reservas propias; cancelar una reserva asociada a sesión activa se rechaza. `GET /api/v1/parking-lots/{id}/availability` consulta horario, ocupación efectiva, pico de reservas y capacidad sin reserva, respetando visibilidad por rol. El cálculo descuenta compromisos solapados aún no presentes como sesiones físicas. `POST /api/v1/admin/reservations/expire` marca vencimientos y audita la operación; un planificador podrá invocarlo más adelante. Los intervalos vencidos no bloquean cupos futuros aunque aún no se haya materializado el cambio de estado.

Reducir cupos reservables o deshabilitar reservas se rechaza si contradice compromisos futuros. La ocupación observada actualmente se mantiene separada de las reservas. Para un intervalo futuro, la disponibilidad sin reserva conserva el aforo actual como cota prudente: no predice salidas de vehículos estacionados.

## Decisiones y validaciones

- Códigos únicos por campus y por estacionamiento según su ámbito, con controles de duplicado.
- Capacidad no negativa, cupos reservables limitados por capacidad, reducciones impedidas bajo ocupación efectiva y desactivaciones bloqueadas cuando resultan inconsistentes.
- Horarios en `America/Santiago`; se soportan franjas que cruzan medianoche y excepciones por fecha. Se rechazan solapamientos incompatibles.
- Sin horario configurado, la evaluación considera el estacionamiento cerrado. `opening_hours` heredado sigue almacenado, sin migración automática a las nuevas tablas.
- Las sesiones de visitantes pueden carecer de `user_id`; no se crean cuentas ficticias. La configuración de integración no admite secretos de cámaras.
- El servicio de políticas no se publica como endpoint que acepte hechos de identidad o permisos declarados por el cliente.

## Verificación

- `python -m pytest -q`: 24 pruebas aprobadas, incluidas las 19 anteriores. Las nuevas cubren patentes, duplicados, propiedad, baja lógica, clasificación, visitantes sin cuenta, permisos y auditoría de recursos.
- Después del requisito transversal: `python -m pytest -q` aprobó 27 pruebas; tres nuevas cubren lecturas marcadas `SIMULATOR`, fallos, duplicados, desconexión, secuencia lógica de barrera y selección segura del adaptador. Ruff no reportó errores.
- Fase 7: `python -m pytest -q` aprobó 31 pruebas; cuatro nuevas cubren creación, solapamiento, cancelación, propiedad, horario, bicicletas, caducidad y disponibilidad. Ruff sin errores.
- PostgreSQL real: dos solicitudes HTTP simultáneas compitieron por un único cupo reservable; una recibió `201`, la otra `409`, y solo quedó una fila confirmada. Los usuarios, vehículos, recinto y reserva temporales se retiraron por identificador. No se reinició el volumen.
- `python -m ruff check app tests`: sin hallazgos.
- `python -m alembic check` sobre PostgreSQL: sin operaciones pendientes.
- Prueba HTTP con API y PostgreSQL reales: creación de campus, estacionamiento, horario y punto de acceso, y actualización de capacidad; respuestas esperadas. Datos de prueba retirados después.
- Pruebas automatizadas con SQLite temporal complementan la comprobación, sin equipararla a PostgreSQL.
- Migración fresca `0001` a `0004` en SQLite temporal y `alembic check`: correctos. Migración incremental `0003` a `0004` y `alembic check` en PostgreSQL real: correctos.

## Pendiente

Las reservas siguen separadas de la ocupación física: solo una sesión confirmada la incrementa. La clasificación de patente por sí sola no autoriza acceso. Permanecen pendientes sensores externos, caducidad de observaciones de ocupación y la interfaz de usuario.

## Fase 8: motor de acceso y simulador operativo

La decisión de operación segura es mantener `HIKVISION_MODE=mock` como predeterminado. `MockHikvisionAdapter` simula lectura LPR, desconexión, apertura, cierre y confirmación lógica del paso. `HikCentralAdapter` ahora contiene consultas Artemis documentadas, con lista permitida, sin control físico ni autenticación inventada. No se transmiten comandos a dispositivos reales. `app/services/access_control.py` es independiente del proveedor y reutiliza `asset_registry`, `lot_policy` y `reservations`.

### Entrada y salida

1. `POST /api/v1/simulator/lpr-events` recibe ID externo, recinto, punto, dirección, patente, fecha y confianza. Solo ADMIN o GUARD asignado pueden invocarlo. Se persisten `access_events` e `integration_events` con fuente `SIMULATOR`, lectura normalizada y una decisión. Una patente desconocida válida puede ser visitante; una inválida o ilegible va a revisión; un vehículo inactivo se deniega.
2. En `ALLOW` se persiste un comando lógico `OPEN` en `barrier_commands` y se marca la barrera `OPEN`; errores de dispositivo impiden la confirmación. Una aprobación de guardia necesita asignación y `can_approve_exceptions`, queda en `guard_approvals` y se audita. El administrador ve pendientes en `/api/v1/admin/access-requests`.
3. `POST /api/v1/simulator/events/{id}/confirm-passage` revalida el acceso dentro de dos minutos. Para entradas bloquea la fila del estacionamiento en PostgreSQL, recalcula aforo y cupos protegidos, y crea una sesión solo si se confirma el paso. Para salidas exige una sesión activa, la cierra y libera aforo sin exigir reserva vigente. La salida manual exige sesión y motivo auditado. Las confirmaciones rechazadas, tardías o repetidas no crean ocupación.
4. Después del paso se persiste un comando `CLOSE`, salvo que una barrera `NORMALLY_OPEN` en política `OPEN` aún tenga capacidad sin comprometer. El modo solo se configura para puntos de entrada activos de recintos `OPEN`. Los estados son `CLOSED`, `OPENING`, `OPEN`, `CLOSING` y `ERROR`.

Las decisiones son `ALLOW`, `DENY`, `PENDING_GUARD` y `MANUAL_REVIEW`. Los motivos concretos incluyen horario cerrado, recinto o punto inactivo, dirección incorrecta, vehículo inactivo, sesión previa, ausencia de permiso, aforo lleno, capacidad comprometida, lectura inválida, ausencia de sesión de salida y fallo de barrera. Una reserva no evita otras restricciones. Los visitantes no reciben cuenta ni vehículo ficticio: `parking_sessions.user_id` y `vehicle_id` quedan nulos.

### Integridad y migración

`0005_access` se ejecutó de forma incremental sobre PostgreSQL 16 y añadió columnas de barrera, metadatos de decisión e identificación en eventos, el valor `SIMULATOR` para la fuente de sesión y `barrier_commands`. Se preservaron los datos y el volumen existentes. `alembic current` mostró `0005_access (head)` y `alembic check` no encontró operaciones pendientes. El ID externo es único por fuente; el duplicado devuelve el evento original si representa la misma lectura. Las transacciones bloquean el estacionamiento al decidir y confirmar, mientras el índice parcial de sesiones activas protege contra una segunda entrada de la misma patente.

### Endpoints

| Método | Ruta `/api/v1` | Acceso |
| --- | --- | --- |
| POST | `/simulator/lpr-events` | ADMIN / GUARD asignado |
| POST | `/simulator/events/{id}/confirm-passage` | ADMIN / GUARD asignado |
| GET | `/simulator/events` | ADMIN / GUARD asignado, filtrado por recinto |
| POST | `/simulator/manual-exits` | ADMIN / GUARD asignado |
| GET | `/parking-lots/{id}/occupancy` | Usuario autenticado con visibilidad |
| GET | `/parking-lots/{id}/sessions` | ADMIN / GUARD asignado |
| GET | `/guard/access-requests` | GUARD asignado |
| POST | `/guard/access-requests/{id}/approve`, `/reject` | GUARD asignado con permiso de excepción |
| GET | `/admin/access-requests` | ADMIN |

### Pruebas y límites

`python -m pytest -q`: 41 aprobadas, una prueba PostgreSQL opcional omitida por defecto. Incluyen visitante, reserva activa y futura, políticas OPEN/MIXED/REGISTERED/GUARDED, barrera normalmente abierta, error de lectura/dispositivo, duplicados, salida, caducidad, permisos y aprobación de guardia. `python -m ruff check app tests`: sin hallazgos. Con `UCT_RUN_POSTGRES_TESTS=1`, la prueba adicional sobre PostgreSQL real pasó: dos confirmaciones simultáneas compitieron por un cupo y respondieron `200`/`409`, con una sola sesión activa; luego se confirmó la salida y la ocupación volvió a cero. Usó y retiró exclusivamente un esquema de prueba generado; no se reinició el volumen. La API en Docker respondió `200` en `/openapi.json` e incluyó las rutas nuevas. Las pruebas de lógica con SQLite temporal no validan por sí solas el bloqueo de PostgreSQL.

El mock confirma una señal lógica, no un sensor físico. Su estado de dispositivo se reinicia con el proceso, mientras eventos, comandos, decisiones, sesiones y ocupación persisten en PostgreSQL. No hay limpieza periódica de solicitudes pendientes; se rechazan confirmaciones vencidas al intentar usarlas. La integración HikCentral sigue sin conexión: faltan URL y userId institucionales, y la explicación oficial de `authenticationMode: 1`.

## Fase 9: frontend Next.js y operación visual

Se creó `frontend/` con Next.js 16.4.0, App Router, TypeScript, Tailwind CSS, React Hook Form, Zod, TanStack Query y Lucide. La aplicación usa componentes comunes de panel, tabla, estado, modal, campos, avisos y carga; sidebar y encabezado cambian por rol y se adaptan a pantallas pequeñas. El dashboard muestra solo métricas obtenidas de la API. No se presentan datos ficticios como institucionales.

### Sesión e integración

Las rutas `frontend/src/app/api/session/*` median login, registro, consulta de perfil, logout y cambio de contraseña. El JWT queda en cookie `HttpOnly`, `SameSite=Lax` y `Secure` bajo HTTPS; nunca se escribe en `localStorage`. `frontend/src/app/api/backend/[...path]/route.ts` reenvía solicitudes autenticadas a FastAPI desde el servidor Next y comprueba `Origin` en mutaciones. Las páginas protegidas consultan `auth/me` en el servidor antes de renderizar. El cliente `frontend/src/lib/api.ts` centraliza llamadas, errores HTTP y validación Zod de usuarios, recintos, recursos, reservas, eventos y ocupación. TanStack Query invalida consultas después de mutaciones.

### Cobertura funcional

- Usuario: login, registro `USER`, logout, perfil, cambio de contraseña, dashboard, recintos por campus con horarios y disponibilidad, vehículos, bicicletas y reservas propias con creación/cancelación.
- Administrador: campus, recintos, capacidad, cupos reservables, política, horarios semanales y excepciones, puntos, roles, asignación de guardias, recursos, vencimiento de reservas, solicitudes pendientes y auditoría.
- Administrador: página `/integrations` con modo, alcance y requisitos de Artemis. No muestra secretos ni comprueba conexión.
- Guardia: recintos asignados, ocupación, eventos, solicitudes, aprobación/rechazo con motivo, clasificación mínima, salidas manuales e ingreso de incidencias asociado opcionalmente a sesión.
- Simulador: campus/recinto/punto/dirección/patente/escenario, lectura LPR, decisión del backend, clasificación y reserva si se informan, comando y estado lógico, confirmación de paso independiente, ocupación, sesiones e historial. El frontend nunca decide acceso ni incrementa ocupación por una lectura o apertura. La API solo añadió `classification` y `reservation_id` al resumen de eventos existentes; no hubo migración nueva.

### Verificación

`npm run typecheck` y `npm run lint`: sin errores. `npm run test`: 14 pruebas aprobadas en ocho archivos, incluyendo login aceptado/rechazado, registro, logout, permisos de navegación, registro de vehículo, aprobación de guardia, conflicto de cupos, estados y errores API y el flujo visual de entrada y salida con confirmaciones independientes. `npm run build`: producción aprobada con Next.js 16.4.0 en host y Docker. `npm ci` dentro de Docker informó cero vulnerabilidades. `docker compose up -d --build api frontend` levantó Next, FastAPI y PostgreSQL 16; `/login` respondió `200`, `/dashboard` sin cookie respondió `307`, OpenAPI respondió `200` y Alembic siguió en `0005_access (head)`. Las pruebas backend con PostgreSQL real aprobaron 42 casos (`UCT_RUN_POSTGRES_TESTS=1`). La revisión visual mediante navegador fue rechazada por el permiso de acceso a `127.0.0.1`; no se usó otra vía de navegador.

### Limitaciones y siguiente paso

La API no expone todavía un listado administrativo global de reservas. La pantalla administrativa muestra claramente ese alcance y usa el endpoint real para vencer reservas, además de solicitudes pendientes. No hay recuperación de contraseña por correo ni sensores físicos. Antes de desplegar conviene agregar la consulta global autorizada de reservas, probar la experiencia visual en navegador con permiso y crear un primer commit local como punto de recuperación; el repositorio continúa sin commits, no se hizo push ni despliegue.

El repositorio no tenía commits al iniciar este trabajo. Primer commit propuesto: `feat: iniciar sistema UCT con autenticación y gestión de recintos y recursos`. No se realizó push ni despliegue.

## Fase 10: matrices UCT y adaptador Artemis de lectura

Los prototipos reales incluidos como `docs/Imagen1.png` (Usuario), `Imagen2.png` (Guardia), `Imagen3.png` (Encargado) y `Imagen4.png` (Administrador) se analizaron y trazaron en `docs/prototype-module-mapping.md`. Se identificaron, entre otros, faltantes de historial/QR propio, reportes y listado global de reservas. El formulario de incidencias de guardia ya quedó conectado al endpoint existente. Como no existe rol Encargado, se propone `LOT_MANAGER` con asignación por recinto y permisos separados. No se añadió todavía al esquema: faltan reglas UCT para asignación y alcance de cambios operativos.

`docs/openapi-api.yaml` se analizó como catálogo Artemis UCT con 232 operaciones. Su raíz `group`/`api` no corresponde a un OpenAPI 3.x estándar. Las rutas relevantes, sus cuerpos/respuestas, relación con servicios existentes y escrituras excluidas están en `docs/hikcentral-api-mapping.md`.

`ArtemisReadOnlyClient` implementa consultas documentadas para registros ANPR, pasos de estacionamiento, vehículos, estacionamientos, pisos, dispositivos, puertas y eventos. Las consultas aceptadas están en una lista allowlist; llamadas de escritura, eventos de suscripción y `/api/acs/v1/door/doControl` no son invocables. FastAPI ADMIN dispone de estado y rutas de lectura bajo `/api/v1/integrations/hikcentral/`; los intentos quedan auditados localmente y fallan con `503` si falta configuración. El frontend ADMIN tiene `/integrations`.

El catálogo señala `HTTPS`, `userId` en encabezado y `authenticationMode: 1`, pero no especifica firma/encabezados/obtención de credenciales. El cliente exige un proveedor autenticador inyectado. La fábrica de producción no lo configura, así que no hay lecturas externas posibles todavía. No se ejecutaron solicitudes a HikCentral ni se activó control físico. El modo `mock` sigue predeterminado. La ocupación se calcula en CampusMove; `FreeSpaceNum` y estado de espacios Artemis no se usan como conteo porque la UCT confirma que no hay sensores.

Las pruebas de contrato toman `resDemo` directamente del YAML y pasan por `httpx.MockTransport`; no salen a la red. No se añadió migración. El siguiente paso requiere la descripción oficial de `authenticationMode: 1`, URL y usuario técnico de solo lectura, autorización para consultas de patentes/personas, y mapeo UCT de cámaras/recintos/carriles/direcciones. Las operaciones de vehículos, permisos, suscripciones y puertas requieren una autorización adicional y quedan fuera.

### Verificación de fase 10

En esta fase, el backend quedó verificado con `pytest` y Ruff; el frontend con 16 pruebas, `typecheck`, lint y build de producción. Las pruebas de contrato usan el YAML y transporte HTTP simulado. No se ejecutaron solicitudes reales a HikCentral, operaciones físicas ni migraciones. La validación PostgreSQL real indicada para la fase 9 corresponde a la ejecución previa documentada; esta fase no modificó el esquema.

## Fase 11: módulos restantes de actores y validación integral

Se añadió el rol `MANAGER` y la tabla `manager_assignments` con permisos independientes por estacionamiento: consulta de operaciones, horarios, cierres, capacidad, reportes, incidencias y ajustes de ocupación. ADMIN puede asignar y retirar delegaciones. Si se quita el rol MANAGER, sus asignaciones se eliminan en la misma transacción. Las rutas de backend verifican rol, recinto y permiso específico. La interfaz `/manager` muestra solo recintos delegados, ocupación estimada, movimientos, reservas, reportes y las operaciones habilitadas. Cada mutación del encargado se registra en auditoría.

Se conectó el historial de accesos propios con `GET /api/v1/users/me/access-history`; el registro filtra por el usuario autenticado y el frontend lo muestra en `/reservations`. No se implementó QR: falta definir con UCT propósito, método de validación, expiración y rotación. El administrador dispone ahora de `GET /api/v1/admin/reservations` y `GET /api/v1/admin/reports/summary`, integrados en las pantallas existentes. Las métricas agregadas proceden de PostgreSQL y califican la ocupación como estimada.

La migración aditiva `0006_managers` crea la tabla de asignaciones y agrega el rol sin borrar filas previas. Se validó el salto completo de Alembic hasta `0006_managers (head)` en PostgreSQL 16 temporal. Las pruebas concurrentes usan `UCT_TEST_DATABASE_URL` obligatorio y un esquema único que se limpia al finalizar; no apuntan a la base de desarrollo. El recorrido incluye dos reservas compitiendo por un cupo, autenticación, asignación y aislamiento MANAGER, auditoría, vehículo con reserva, ingreso/salida confirmados, visitante sin cuenta y rechazo de salida en punto configurado solo para entrada. El recorrido de demostración y comandos están en `docs/demo-scenarios.md`.

Se conservó `HIKVISION_MODE=mock`; no se enviaron solicitudes a Artemis ni se ejecutaron comandos físicos. La UCT debe confirmar asignaciones/permisos operativos, retención de datos personales y diseño QR antes de habilitar módulos adicionales.

## Fase 12: simulador autónomo con adaptador MOCK

Se revisaron el flujo de simulación/control de acceso, reservas, recursos, ocupación, adaptadores, el YAML Artemis y la correspondencia de los cuatro prototipos visuales. La base Docker existente estaba saludable y la revisión era `0006_managers`; la suite anterior dio 54 aprobadas y una omitida antes de añadir pruebas de esta fase.

La migración aditiva `0007_simulator` agrega `simulation_runs` y `simulation_actors`. La ejecución guarda escenario/semilla/velocidad/intensidad, propietario, progreso y estado por actor. El scheduler FastAPI recupera ejecuciones RUNNING al iniciar; un advisory lock PostgreSQL serializa workers. Los eventos tienen IDs deterministas e idempotentes, y su payload registra run/actor para auditoría. Las entradas y salidas confirmadas reutilizan la lógica de autorización, comandos MOCK y sesiones. No se envían solicitudes ni órdenes a HikCentral.

La API de control `GET/POST/PATCH /api/v1/admin/simulator...` está limitada al rol ADMIN. La vista `/simulator` incluye controles, estado de cámaras/barreras MOCK, carril conectado al estado de backend, ocupación, diferencias de mundo/observación y lista de eventos con polling. El flujo manual previo permanece disponible. Recintos sin cámara de salida hacen que el vehículo salga del mundo virtual sin fabricar un evento EXIT ni cerrar artificialmente su sesión estimada.

El motor incorpora también `BICYCLE_HIGH_DEMAND`, con credenciales de prueba `MOCK-BIKE-*`, asociación opcional con bicicletas y reservas propias y persistencia de sesiones de bicicleta o visitante sin cuenta. El flujo utiliza autorización, capacidad, reservas y confirmación MOCK existentes. Esta credencial no es un QR seguro ni institucional. Las salidas no observadas requieren conciliación y STOP no revierte sesiones/eventos confirmados. `RESET` crea otra ejecución conservando historial.

## Fase 12: validación

La migración aditiva `0007_simulator` creó las tablas del motor y `0008_bicycle_sim` agregó referencias opcionales a bicicletas en actores y eventos. Ambas se aplican de forma aditiva, sin reiniciar ni borrar el volumen de PostgreSQL.

La suite backend de lógica/ASGI dio **58 aprobadas y 2 omitidas** (las pruebas PostgreSQL son opt-in en la corrida predeterminada). Ejecutadas explícitamente contra PostgreSQL real desde un esquema aislado, las pruebas de workers múltiples/idempotencia y concurrencia de acceso/reservas dieron **2 aprobadas**; cada prueba elimina únicamente su esquema temporal. El frontend dio **19 pruebas aprobadas en 11 archivos**, además de `npm run lint`, `npm run typecheck` y `npm run build` aprobados. Ruff pasó en los módulos nuevos del simulador, migración `0008` y pruebas de fase. Los chequeos amplios de archivos existentes muestran observaciones de estilo heredadas.

La validación cubre vehículos y bicicletas, visitantes sin cuenta, reservas y credenciales MOCK, paso confirmado por separado, caso solo entrada, controles de rol y eventos idempotentes. Una salida no observada no se transforma en ANPR ni cierra la sesión conocida. QR institucional y conciliación siguen pendientes.

## Consolidación final y demostración (20 de octubre de 2026)

El QR de bicicleta, notificaciones, SSE, reportes y conciliación descritos en documentos posteriores completan lo anotado como pendiente en la fase 12. La matriz vigente está en [requirements-status.md](requirements-status.md); el manual operativo y guías reproducibles están en [actor-manual.md](actor-manual.md), [testing-guide.md](testing-guide.md) y [backup-recovery.md](backup-recovery.md).

Playwright ejecutó **8 E2E aprobadas** contra PostgreSQL 16 aislado y desechable: login USER/GUARD/MANAGER/ADMIN, altas vehículo/bicicleta, reserva/cancelación, autorización y denegación, confirmación de ingreso/salida y ocupación, QR seguro manual y revocación, SSE, notificaciones, reportes, permisos/asignación, simulación y conciliación. Las capturas visuales cubren escritorio para los cuatro actores y móvil para USER, contrastadas con `Imagen1.png`–`Imagen4.png`; no son equivalencia pixel a pixel. No se autorizó ni ejecutó la cámara física.

Validación del mismo corte: backend **66 passed, 2 skipped** en suite general; las **2 pruebas PostgreSQL** opt-in se ejecutaron y aprobaron en la base temporal. Frontend: **20 passed**, TypeScript, ESLint y build de producción aprobados. Ruff sin hallazgos. `npm audit --omit=dev` encontró cero vulnerabilidades de dependencias de producción. No se creó migración: el corte no cambió el esquema. El contenedor de E2E se eliminó al terminar; los contenedores y volumen de desarrollo no se reiniciaron ni se vaciaron.

El login limita fallos repetidos por identidad, pero sigue pendiente un límite global distribuido/IP para el despliegue. La cámara física, las credenciales/autenticación Artemis, el control de barrera institucional, la política UCT de retención/consulta de datos sensibles y una prueba real de restauración son dependencias externas o pendientes identificados. `HIKVISION_MODE=mock` sigue activo; no se enviaron solicitudes institucionales.
