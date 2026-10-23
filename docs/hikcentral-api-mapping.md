# Correspondencia Artemis OpenAPI y CampusMove

## Alcance y lectura del catálogo

La referencia es `docs/openapi-api.yaml`, catálogo Artemis que la UCT identifica como HikCentral Professional V3.1.0.0. El archivo tiene las claves raíz `group` y `api` y describe 232 operaciones; no es un documento OpenAPI 3.x con `paths` y `components`. Cada operación documenta nombre, descripción, ruta, verbo, protocolo, `authenticationMode`, parámetros y ejemplos de respuesta.

Las operaciones identificadas aquí usan HTTPS y POST, incluso cuando solo consultan. En el catálogo, `userId` aparece como parámetro `Head`, y los filtros van en JSON en el cuerpo. Los ejemplos usan envoltorios con `code`, `msg` y `data`; las convenciones de código varían entre texto y número. `authenticationMode: 1` aparece en las operaciones pertinentes, pero el catálogo no define el algoritmo, encabezados, firma, obtención/renovación de token ni la creación de credenciales. Por ello, el cliente de lectura deja el proveedor de autenticación como requisito de configuración e inyectable, sin inventar un esquema.

Ninguna operación externa se ejecutó durante el desarrollo. Las pruebas usan transporte HTTP falso, sin DNS ni conexión a HikCentral.

## Matriz de consultas de solo lectura

| Capacidad UCT | Operación documentada | Campos y forma documentados | Correspondencia CampusMove | Uso y límites |
|---|---|---|---|---|
| Historial ANPR/LPR de vehículos | `POST /api/pms/v1/crossRecords/page` — Search for vehicle records | Filtros `cameraIndexCode`, `plateNo`, `startTime`, `endTime`, `pageNo`, `pageSize`; respuesta paginada `data.list` con `crossRecordSyscode`, `cameraIndexCode`, `plateNo`, `crossTime`, `vehicleDirectionType`, entre otros | Consulta de eventos/pasos existentes en `ParkingSession`, `AccessEvent` y `IntegrationEvent`; el identificador de cámara requiere asociación explícita con `AccessPoint.device_reference` | Es historial consultable, no una lectura LPR en vivo ni confirmación del paso físico. Dirección/códigos requieren validación en la instalación. No crea sesión ni cambia ocupación por sí solo. |
| Registros de paso en recinto | `POST /api/vehicle/v1/parkinglot/passageway/record` — get passageway record | Paginación `pageIndex`/`pageSize` y `queryInfo` con `parkingLotIndexCode`, período, `plateLicense`, `directionType`, `allowResult`; respuesta `data.list` incluye `parkingLotInfo`, `passagewayInfo`, `laneInfo`, `carInfo` y datos de entrada/salida | Sesiones y eventos de acceso por recinto; requiere mapear índices Artemis de recinto, paso y carril a `ParkingLot` y `AccessPoint` | Es la fuente más próxima a los movimientos de entrada/salida en el catálogo. La UCT confirma cámaras de entrada y salida en Hospital de Simulación, y solo de entrada en los demás campus. No inferir salidas faltantes. |
| Vehículos registrados | `POST /api/resource/v1/vehicle/vehicleList` — Get vehicle list | `pageNo`, `pageSize`, `vehicleGroupIndexCode`; `data.list` con `vehicleId`, `plateNo`, grupo, vencimiento y, según permisos, nombre/teléfono de propietario | `Vehicle` y `asset_registry.py` | Consulta de catálogo externo; no sincroniza ni crea vehículos UCT automáticamente. La UI debe minimizar datos personales. |
| Búsqueda de vehículos | `POST /api/resource/v1/vehicle/advance/vehicleList` — Search for vehicles | `plateNo`, `personName`, `phoneNo`, `vehicleGroupIndexCode` y paginación; lista de vehículos | Búsqueda externa administrativa, con los mismos límites de `Vehicle` | No usar `personName`/`phoneNo` salvo necesidad y permiso institucional verificados. |
| Vehículo por índice | `POST /api/resource/v1/vehicle/indexCode/vehicleInfo` — Get a vehicle information by vehicle ID | `vehicleIndexCode`; devuelve `vehicleId`, `plateNo`, fechas, grupo y datos de persona | Consulta puntual sobre `Vehicle` | Solo lectura. El índice Artemis no equivale al ID de la base local. |
| Estacionamientos Artemis | `POST /api/vehicle/v1/parkinglot/list` — get parkinglot list | Sin cuerpo de filtros en el ejemplo; `data.list` incluye `parkingLotIndexCode`, nombre, `TotalSpaceNum`, `FreeSpaceNum` | Inventario externo de `ParkingLot` | `FreeSpaceNum` y capacidad informada no son fuente de ocupación UCT: la institución confirma que no hay sensores de conteo. CampusMove calcula su ocupación con pasos confirmados y debe mostrarla como estimada. |
| Pisos y resumen | `POST /api/vehicle/v1/floor/list`, `/api/vehicle/v1/floor/overview` — get floor list/overview | Índices de recinto/piso; resúmenes con cupos totales/libres | Posible referencia de pisos/áreas para recintos | La ocupación reportada por HikCentral no reemplaza la estimación local. Sin sensor validado, los valores se etiquetan externos/no conciliados. |
| Estado de espacios | `POST /api/vehicle/v1/floor/parkingspace/status` — get parking space status | `floorIndexCode`; lista de `spaceIndexCode`, `status`, `plateNumber`, tiempos e imágenes | Sin equivalente actual a espacio individual en CampusMove | No se usará para contar espacios ocupados: la UCT confirma que no existen sensores de ocupación. Acceso futuro sujeto a privacidad y validación del origen de `status`. |
| Historial de espacio | `POST /api/vehicle/v1/parkingspace/record` — get parkingspace record | Filtros de recinto/piso/período/patente; lista paginada de estados y `occurTime` | Auditoría/historial externo | Histórico, no conteo físico actual. No modifica `ParkingSession`. |
| Dispositivos de acceso | `POST /api/resource/v1/acsDevice/acsDeviceList` y `/advance/acsDeviceList` | Paginación/búsqueda; `data.list` con `acsDevIndexCode`, nombre, tipo de protocolo y estado | `AccessPoint` e integración de dispositivos | La IP/puerto del ejemplo no son valores UCT. No se intentan conexiones a cámaras ni barreras. |
| Puntos de acceso | `POST /api/resource/v1/acsDoor/acsDoorList`, `/advance/acsDoorList`, `/indexCode/acsDoorInfo` | Paginación, filtros; `doorIndexCode`, `doorState`, `doorOutState`, `acsDevIndexCode`, nombre | `AccessPoint.device_reference` y dirección configurada por la UCT | Es metadato/estado consultable. No demuestra paso vehicular ni debe cambiar la ocupación. |
| Eventos de control de acceso | `POST /api/acs/v1/door/events` — Search for card swiping records | Período, `doorIndexCodes`, tipo, paginación; eventos de tarjeta (`eventId`, persona, puerta, tiempo, tipo entrada/salida) | `AccessEvent`/`IntegrationEvent` cuando la UCT decida importar esos eventos | Describe tarjetas y puertas; no es un evento ANPR de patente. Requiere permiso explícito por datos personales. |
| Alarmas/eventos genéricos | `POST /api/eventService/v1/eventRecords/page` — Search for alarm logs | `eventTypes`, fuente e índices de cámara, período y paginación; `data.list` incluye `eventType`, fuente, tiempo, `subSrcType` | `IntegrationEvent` y revisión operativa | El catálogo no define cuáles `eventType` corresponden a ANPR de la instalación UCT. No suscribir ni importar tipos hasta que HikCentral los confirme. |

## Separación de escrituras y barreras

Las siguientes operaciones también aparecen en el catálogo, pero no se incluyen en `ArtemisReadOnlyClient` ni tienen función invocable en la interfaz:

| Operación | Efecto documentado | Tratamiento |
|---|---|---|
| `POST /api/resource/v1/vehicle/single/add`, `/single/update`, `/single/delete` | Alta, edición o baja de vehículos en HikCentral | Fuera del adaptador de lectura; requiere autorización UCT, reglas de sincronización e idempotencia. |
| `POST /api/vehicle/v1/vehicle/blocklist/add`, `/modify`, `/delete` | Cambios en lista de bloqueo de vehículos | Operación de control de acceso; deshabilitada y requiere permiso institucional explícito. |
| `POST /api/acs/v1/privilege/group/add`, `/update`, `/delete` | Cambios de grupos/niveles de privilegio | Deshabilitada; no se sincronizan roles UCT a permisos físicos. |
| `POST /api/acs/v1/door/doControl` | Abrir, cerrar o mantener una puerta abierta/cerrada | Operación física crítica. No implementada ni invocada. Requiere aprobación UCT, permisos de escritura, prueba en ambiente controlado y una fase de seguridad aparte. |
| `POST /api/eventService/v1/eventSubscriptionByEventTypes` | Crear una suscripción de eventos y entregar un destino de callback | No es consulta de solo lectura; no se registra ni llama durante esta fase. Se requiere confirmar eventos y endpoint receptor institucional. |

La lectura de una patente, la decisión de acceso, el comando de apertura, la señal de paso físico y el cálculo de ocupación siguen siendo estados distintos. Las operaciones de consulta no ejecutan la decisión local, no abren puertas y no confirman paso.

## Servicios locales y asociación necesaria

| Dato externo | Servicio/ruta local relacionado | Asociación/configuración pendiente |
|---|---|---|
| Vehículo y patente | `asset_registry.py`; `/api/v1/vehicles`, `/api/v1/admin/vehicles` | Política institucional para sincronizar o solo comparar registros. El cliente actual solo consulta. |
| Registro de paso ANPR | `access_control.py`, `simulator.py`; `/api/v1/simulator/events`, `/api/v1/parking-lots/{id}/sessions` | Cámara → `AccessPoint`, recinto → `ParkingLot`, códigos de dirección y zona horaria. |
| Pasos de carril | `/api/v1/parking-lots/{id}/sessions`, `IntegrationEvent` | Índices de recinto/carril/punto y tratamiento de duplicados/retrasos. |
| Estado de barrera | `BarrierCommand`, `AccessPoint.barrier_state` | Solo la simulación cambia el estado lógico. No hay consulta de barrera incluida en el adaptador de lectura hasta validar una ruta/semántica de estado que no esté ligada a control. |
| Ocupación y disponibilidad | `lot_policy.py`, `reservations.py`, `/api/v1/parking-lots/{id}/availability` | Sigue siendo calculada por CampusMove. La telemetría externa de cupos libres se conserva fuera del cálculo por falta de sensores físicos confirmados. |

Los visitantes externos siguen representándose con patente y eventos/sesiones sin `user_id`. No se crearán cuentas ficticias ni se exige que HikCentral identifique a una persona.

## Seguridad y puesta en servicio pendiente

- Proveer URL HTTPS/base path institucional de Artemis, `userId` técnico y mecanismo de autenticación documentado para `authenticationMode: 1` (credenciales, firma/headers, nonce/timestamp y renovación, según aplique). No guardar secretos en el repositorio ni devolverlos al frontend.
- Crear cuenta HikCentral de solo lectura y limitarla a vehículos/patentes, registros de paso, estacionamientos y dispositivos estrictamente necesarios; confirmar visibilidad de datos personales y retención.
- Validar con UCT índices/zonas: campus, estacionamiento, cámara, carril, punto de acceso, dirección de circulación y configuración de solo entrada versus entrada/salida del Hospital.
- Confirmar con la versión instalada ejemplos reales de códigos `vehicleDirectionType`, `directionType`, `allowResult`, zona horaria, paginación máxima, orden y retención histórica.
- Confirmar si HikCentral entrega eventos ANPR en vivo por callback y el catálogo de `eventTypes`. No basta la presencia de operaciones genéricas de eventos.
- Probar conectividad TLS y certificado, latencia, paginación, errores, límites, disponibilidad, duplicados y zona horaria en ambiente UCT; sin ello no sincronizar a la ocupación.
- Mantener bloqueadas altas/ediciones/bajas de vehículos, cambios de permisos, suscripciones y control de puertas. El control real exige aprobación separada, cuenta con permiso específico, pruebas presenciadas y mecanismo de parada segura.

La configuración predeterminada permanece `HIKVISION_MODE=mock`. Cambiar a modo Artemis no hace que el simulador actual actúe físicamente: el adaptador rechaza lecturas LPR en vivo y cualquier comando/confirmación física. Las consultas de catálogo se habilitan solo tras suministrar un proveedor de autenticación conforme al mecanismo verificado por la UCT.

La nueva API intermedia UCT Smart Campus–HikCentral es otro contrato y no se representa en este mapeo Artemis. Sus patentes enmascaradas/null nunca generan asociaciones automáticas; una futura patente completa solo podrá enlazarse por coincidencia exacta con aprobación UCT. Ver [smartcampus-integration.md](smartcampus-integration.md). Ninguna de las dos integraciones se conecta durante la demostración.
