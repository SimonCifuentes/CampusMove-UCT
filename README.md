# CampusMove UCT

Aplicación de gestión de estacionamientos y bicicleteros de la Universidad Católica de Temuco. Incluye API FastAPI, frontend Next.js, PostgreSQL 16, reservas, activos, control de acceso y operación simulada para USER, GUARD, MANAGER y ADMIN.

CampusMove es demostrable sin HikCentral. `HIKVISION_MODE=mock` es el modo predeterminado. El simulador persiste sus eventos y usa los servicios de autorización, sesiones y ocupación. No se conecta a dispositivos ni abre barreras físicas. Los visitantes pueden ingresar como registros sin cuenta y sus sesiones conservan `user_id = NULL`.

## Ejecutar en Windows

Se requiere PowerShell, Python 3.12, Node.js 20.19+ (recomendado) y Docker Desktop con contenedores Linux. Desde la raíz:

```powershell
if (-not (Test-Path .env)) { Copy-Item .env.example .env }
```

Al crear `.env`, sustituye las claves de ejemplo por una contraseña de PostgreSQL local y una clave de firma aleatoria de al menos 32 caracteres. Mantén coincidente `POSTGRES_PASSWORD` y la contraseña de `DATABASE_URL`; conserva `.env` fuera de Git.

```powershell
docker compose up -d --build
docker compose exec api alembic -c alembic.ini upgrade head
docker compose exec api python -m app.cli bootstrap-admin
```

Abre `http://localhost:3000`. La API está en `http://localhost:8000`; OpenAPI en `/docs`; estado y conexión de base en `/api/v1/health` y `/api/v1/health/ready`.

Para detener sin eliminar datos, ejecuta `docker compose down`. **No uses `docker compose down -v`**: elimina el volumen de PostgreSQL.

## Desarrollo y validación

- Instrucciones para instalación y verificación: [docs/testing-guide.md](docs/testing-guide.md)
- Manual por actor: [docs/actor-manual.md](docs/actor-manual.md)
- Arquitectura y controles: [docs/architecture.md](docs/architecture.md)
- Matriz de requisitos y estado verificado: [docs/requirements-status.md](docs/requirements-status.md)
- Respaldos y recuperación: [docs/backup-recovery.md](docs/backup-recovery.md)
- Recorrido demostrativo y escenarios: [docs/demo-scenarios.md](docs/demo-scenarios.md), [docs/simulation-scenarios.md](docs/simulation-scenarios.md)
- Comparación con prototipos: [docs/prototype-module-mapping.md](docs/prototype-module-mapping.md)
- Alcance Artemis documentado: [docs/hikcentral-api-mapping.md](docs/hikcentral-api-mapping.md)

Comandos locales en `backend/`: `python -m pytest -q` y `python -m ruff check app tests scripts`. En `frontend/`: `npm run typecheck`, `npm run lint`, `npm run test`, `npm run build`. Los E2E requieren PostgreSQL aislado; no uses la base de desarrollo. Sigue [docs/testing-guide.md](docs/testing-guide.md).

## Migraciones y datos

La migración inicial hasta `0003_admin` presupone una base vacía; las migraciones siguientes son incrementales. Revisa el estado con `docker compose exec api alembic -c alembic.ini current` y aplica el esquema con `docker compose exec api alembic -c alembic.ini upgrade head`. No se deben borrar volúmenes para aplicar migraciones.

Las métricas históricas se calculan de observaciones y pasos confirmados que existen en PostgreSQL. No se generan retrospectivamente. En campus donde solo se observan entradas, la salida incierta requiere conciliación autorizada y motivo registrado.

## Limitaciones institucionales

Las consultas Artemis están preparadas según el catálogo `docs/openapi-api.yaml`, pero no se solicita conexión. Falta que UCT entregue y autorice URL, credenciales y el mecanismo para `authenticationMode: 1`, confirme permisos/retención de datos y valide los mapeos. Las operaciones mutables y de barrera física permanecen desactivadas. Consultar [docs/hikcentral-api-mapping.md](docs/hikcentral-api-mapping.md).

El acceso a la cámara del navegador para leer QR de bicicletas requiere permiso explícito del operador y un contexto seguro. La prueba automática verifica el flujo de UI y backend, no accede a hardware físico. La aplicación no incluye aún recuperación de contraseña por correo ni limitador global distribuido de peticiones; revisar [docs/requirements-status.md](docs/requirements-status.md).

## Git

El repositorio local está siendo preparado para su primer commit. `.env`, claves privadas, respaldos y resultados de pruebas se excluyen; antes de confirmar cambios, verifica siempre la lista preparada para commit. No hay push configurado ni realizado.
