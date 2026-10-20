# Arquitectura de CampusMove

## Componentes

- `backend/app`: API FastAPI, modelos SQLAlchemy, esquemas, políticas, autorización y servicios.
- `backend/alembic`: historial incremental del esquema PostgreSQL.
- `frontend/src`: Next.js; el servidor Next actúa como proxy de sesión/API y conserva el token en cookie `HttpOnly`.
- `docs/openapi-api.yaml`: catálogo Artemis institucional usado como referencia, no como permiso para operar contra HikCentral.

PostgreSQL es la fuente persistente de usuarios, activos, reservas, sesiones, comandos/eventos simulados, notificaciones, auditoría, observaciones y snapshots históricos. `HIKVISION_MODE=mock` es obligatorio para la demostración local.

## Actores y límites

`USER` gestiona sus recursos y reservas. `GUARD` accede solo a recintos asignados y requiere permiso explícito para excepciones. `MANAGER` requiere asignación por recinto y permisos específicos. `ADMIN` tiene alcance institucional. FastAPI comprueba rol, propietario, asignación y permiso en cada operación; ocultar enlaces en Next no concede ni sustituye autorización.

El registro público solo crea `USER`. Un visitante externo es una sesión con identidad de visitante y patente opcional/observada; no se crea una cuenta ficticia y `parking_sessions.user_id` admite `NULL`.

## Secuencia de acceso

1. Adaptador mock produce una **lectura** (o error) de cámara/evento.
2. Servicio de políticas, reservas, activo y capacidad produce una **decisión**.
3. Si corresponde, el mock registra un **comando lógico** de barrera.
4. La simulación confirma por separado el **paso físico simulado**.
5. Solo esa confirmación actualiza sesión, ocupación, observaciones y eventos persistentes.

Una lectura o decisión por sí sola no cambia la ocupación. No hay comunicación con hardware. En campus de solo entrada no se infieren salidas; la corrección se hace mediante conciliación autorizada, motivo obligatorio y auditoría.

## HikCentral y Artemis

El puerto de adaptador mantiene intercambiabilidad MOCK/Artemis. `HikCentralAdapter` ofrece el alcance de consulta permitido por el YAML documentado. No inventa el proveedor de autenticación ni incorpora escrituras a vehículos, permisos, suscripciones o barreras. URLs, mecanismo de autenticación, acceso institucional y mapeos esperan validación de UCT. No se envían solicitudes en la demostración.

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
