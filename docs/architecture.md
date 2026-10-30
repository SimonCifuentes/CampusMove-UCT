# Arquitectura de CampusMove

## Componentes

- `backend/app`: API FastAPI, modelos SQLAlchemy, esquemas, políticas, autorización y servicios.
- `backend/alembic`: historial incremental del esquema PostgreSQL.
- `frontend/src`: Next.js; el servidor Next actúa como proxy de sesión/API y conserva el token en cookie `HttpOnly`.
- `docs/openapi-api.yaml`: catálogo Artemis institucional usado como referencia, no como permiso para operar contra HikCentral.

PostgreSQL es la fuente persistente de usuarios, activos, reservas, sesiones, comandos/eventos simulados, observaciones institucionales, notificaciones, auditoría y snapshots históricos. `HIKVISION_MODE=mock` es el modo predeterminado y conserva el simulador operacional con patentes completas ficticias.

## Actores y límites

`USER` gestiona sus recursos y reservas. `GUARD` accede solo a recintos asignados y requiere permiso explícito para excepciones. `MANAGER` requiere asignación por recinto y permisos específicos. `ADMIN` tiene alcance institucional. FastAPI comprueba rol, propietario, asignación y permiso en cada operación; ocultar enlaces en Next no concede ni sustituye autorización.

La política institucional de reservas se persiste en `reservation_policies` y se edita solo por `ADMIN`. El valor inicial permite hasta dos reservas futuras activas por usuario en todos los recintos y admite hasta 15 minutos de tolerancia desde el inicio. Sin paso de ingreso asociado al vencer la tolerancia, el proceso de mantenimiento marca `NO_SHOW`, libera el cupo, persiste el evento y notifica al usuario. La aplicación no suspende cuentas por inasistencia; una sanción automática requiere una política institucional aprobada.

El Panel de Guardia muestra solamente recintos asignados. Su lista de casos de autorización indica el permiso de aprobación por recinto, y el backend vuelve a comprobarlo al decidir. El guardia puede consultar ocupación, eventos, clasificación mínima de patente, registrar incidencias y órdenes manuales de salida, validar QR de bicicletas y consultar el flujo simulado. Las reglas de acceso se aplican automáticamente y se presentan al guardia como información; su configuración corresponde a ADMIN. Visitantes externos pueden quedar registrados como visitantes sin cuenta. Perfil y notificaciones tienen accesos visibles desde la barra superior.

El registro público solo crea `USER`. Un visitante externo es una sesión con identidad de visitante y patente opcional/observada; no se crea una cuenta ficticia y `parking_sessions.user_id` admite `NULL`.

Las cuentas estudiantiles registran RUT y carrera. El RUT se normaliza y valida con dígito verificador, y tiene restricción de unicidad. Ambos campos se incluyen únicamente en respuestas de perfil propio y en rutas de directorio/creación protegidas para `ADMIN`; no se entregan a GUARD ni MANAGER. Las cuentas preexistentes y las cuentas de personal pueden mantener estos campos vacíos. La consulta del perfil propio permite al estudiante completar y corregir sus datos.

## Secuencia de acceso

1. Adaptador mock produce una **lectura** (o error) de cámara/evento.
2. Servicio de políticas, reservas, activo y capacidad produce una **decisión**.
3. Si corresponde, el mock registra un **comando lógico** de barrera.
4. La simulación confirma por separado el **paso físico simulado**.
5. Solo esa confirmación actualiza sesión, ocupación, observaciones y eventos persistentes.

Una lectura o decisión por sí sola no cambia la ocupación. No hay comunicación con hardware. En campus de solo entrada no se infieren salidas; la corrección se hace mediante conciliación autorizada, motivo obligatorio y auditoría.

## HikCentral y Artemis

El puerto de adaptador mantiene intercambiabilidad MOCK/Artemis. `HikCentralAdapter` ofrece el alcance de consulta permitido por el YAML documentado. No inventa el proveedor de autenticación ni incorpora escrituras a vehículos, permisos, suscripciones o barreras. URLs, mecanismo de autenticación, acceso institucional y mapeos esperan validación de UCT. No se envían solicitudes en la demostración.

## Smart Campus–HikCentral

La API intermedia institucional está disponible según comunicación de la UCT. `SmartCampusAdapter` consulta manualmente, en modo opcional `SMARTCAMPUS_MODE=readonly`, los endpoints documentados `GET /estacionamientos` y `GET /puntos` con Bearer, intervalo máximo de siete días y espera mínima entre solicitudes. La clave personal vive solo en `.env` ignorado por Git. El modo predeterminado sigue `mock`, sin conexiones automáticas. `HIKVISION_MODE=mock` conserva el simulador operativo.

`smartcampus_occupancy.py` calcula una estimación informativa en una secuencia independiente por fuente. Reordena eventos tardíos por fecha UTC; sentidos no mapeados, cámara simulada desconectada, conteo negativo o exceso de capacidad quedan pendientes y conservan el conteo. Patentes null/enmascaradas pueden incrementar o decrementar un total agregado cuando hay mapeo operativo, sin vincular vehículos. El contrato no confirma el paso físico, así que cada resultado mantiene `physical_passage_confirmed=false` y jamás crea una sesión. Una observación manual autorizada y auditada de Manager sirve como línea base; sin ella se parte de cero no calibrado y con confianza baja. Las estimaciones no se mezclan entre datos mock y la futura fuente real, ni se tratan como sensor.

El flujo continuo Smart Campus no crea otro scheduler. Su configuración opcional se guarda dentro de `SimulationRun.settings`; `autonomous_simulator.run_scheduler` genera un payload local por cada cruce de vehículo frente a una cámara elegida. La aleatoriedad usa semilla/ordinal y los eventos retrasados viven en la cola durable del run. El advisory lock PostgreSQL existente coordina movimiento y entrega entre workers. La capa observacional recibe únicamente JSON UCT-shaped y un mapeo explícito, nunca el actor, sesión ni ocupación verdadera del mundo. El modo global sigue `mock`; un `SmartCampusAdapter(smartcampus_mock)` local persiste `SMART_CAMPUS_MOCK` sin red, identidad ni comando de barrera.

`record_live_event` publica observaciones, cambios de estimación, duplicados, cámara caída y necesidad de conciliación en `realtime_events`. El SSE existente los entrega como eventos de dominio/acceso, con filtro institucional ADMIN y MANAGER por recinto asignado; el proveedor Next invalida consultas para actualizar Integraciones y Manager sin recarga.

La UCT comunicó que la API entrega patentes completas con clave personal temporal y acuerdo de confidencialidad, sin fotos ni datos del propietario. La coincidencia exacta de `Vehicle.plate` está implementada, pero `SMARTCAMPUS_FULL_PLATE_IDENTITY_ENABLED=false` por defecto y requiere activación deliberada local. Patentes parciales nunca se asocian. La lista de eventos de MANAGER enmascara patentes institucionales completas; ADMIN puede verlas en la sección protegida de Integraciones. `HikCentralAdapter`/Artemis permanece como alternativa separada.

## Seguridad y datos

- Contraseñas Argon2id; access tokens JWT HS256 de duración corta con registro persistente para revocación.
- Clave de firma en variable de entorno/`.env`, fuera del repositorio.
- Cookie del navegador `HttpOnly`, `SameSite=Lax` y `Secure` con HTTPS; proxy Next adjunta el bearer token al backend y aplica validación de origen en rutas mutables.
- QR: secreto aleatorio de alta entropía; PostgreSQL conserva hash y vigencia, el dueño puede revocarlo y un guardia asignado lo valida.
- SSE reanuda con cursor y limita eventos a usuario, rol y recintos asignados.
- Auditoría registra cambios administrativos y conciliaciones. Las consultas a datos sensibles no están todas auditadas; la retención debe acordarse con UCT.
- El login bloquea temporalmente tras fallos repetidos por identidad. No hay rate limiter global/distribuido ni protección por IP en todas las rutas; el despliegue institucional requiere limitación en gateway/proxy y monitoreo.

La cámara web QR es una capacidad del navegador, separada de cámaras Hikvision. El operador autoriza el permiso del navegador. Sin dispositivo y autorización no se afirma que se haya completado una prueba física.

## Esquema y conservación

Las migraciones después de la inicial son aditivas. No eliminar volúmenes ni usar `down -v` para actualizar. Hacer dump PostgreSQL y validar restauraciones en otra base según [backup-recovery.md](backup-recovery.md). Historia anterior a la creación de observaciones/snapshots no se reconstruye.
