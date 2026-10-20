# Instalación y guía de pruebas

## Pruebas unitarias/API locales

Desde `backend/` con el entorno virtual activo:

```powershell
python -m pytest -q
python -m ruff check app tests scripts
```

La suite predeterminada utiliza bases temporales de prueba y omite las pruebas opt-in PostgreSQL. SQLite permite probar funciones generales, pero **no** valida semántica de bloqueo ni concurrencia real de PostgreSQL.

## Pruebas PostgreSQL aisladas

Utiliza una instancia/DB de prueba separada. El contenedor temporal debe carecer de volumen y tener un nombre de base que incluya `test`; nunca apuntes estas variables a desarrollo:

```powershell
docker run --rm -d --name campusmove-test-pg `
  -e POSTGRES_USER=campus_test `
  -e POSTGRES_PASSWORD=local-test-only-secret `
  -e POSTGRES_DB=campusmove_test `
  -p 127.0.0.1:15433:5432 postgres:16-alpine
```

Desde `backend/`:

```powershell
$env:UCT_TEST_DATABASE_URL = "postgresql+psycopg://campus_test:local-test-only-secret@127.0.0.1:15433/campusmove_test"
$env:UCT_RUN_POSTGRES_TESTS = "1"
$env:AUTH_SECRET_KEY = "only-for-this-isolated-test-random-secret"
python -m pytest tests/test_simulator_postgres.py tests/test_autonomous_simulator_postgres.py -q
```

Ambas pruebas crean y eliminan sus propios esquemas aleatorios. Al acabar: `docker stop campusmove-test-pg`.

## Pruebas Playwright E2E

Playwright usa una base dedicada con actores sintéticos `@campusmove.test`. `backend/scripts/seed_e2e.py` rechaza nombres de DB que no incluyan `test`; úsalo solamente después de aplicar migraciones a esa base. Para levantar API de E2E debe apuntar a la misma URL aislada y usar `HIKVISION_MODE=mock`.

```powershell
# Terminal backend, carpeta backend/:
$env:DATABASE_URL = "postgresql+psycopg://campus_test:local-test-only-secret@127.0.0.1:15433/campusmove_test"
$env:UCT_E2E_DATABASE_URL = $env:DATABASE_URL
$env:UCT_E2E_PASSWORD = "TestOnly-CampusMove-2026!"
$env:AUTH_SECRET_KEY = "only-for-this-isolated-test-random-secret"
$env:HIKVISION_MODE = "mock"
python -m alembic upgrade head
python scripts/seed_e2e.py
python -m uvicorn app.main:app --host 127.0.0.1 --port 8100
```

```powershell
# Terminal frontend, carpeta frontend/:
npm ci
npx playwright install chromium
$env:UCT_E2E_PASSWORD = "TestOnly-CampusMove-2026!"
$env:UCT_E2E_API_INTERNAL_URL = "http://127.0.0.1:8100"
npm run e2e
```

Los escenarios guardan capturas bajo `frontend/test-results/` (ignorado por Git). Al finalizar, detén solo el contenedor de prueba. No uses `docker compose down -v`.

## Frontend y build

En `frontend/`: `npm run lint`, `npm run typecheck`, `npm run test`, `npm run build`. En este entorno Node 20.17 se mostró un aviso de compatibilidad de una herramienta que pide Node 20.19+; no elevó la prueba de TypeScript, el build o Playwright cuando se ejecutó.

## Probar lector QR con cámara autorizada

1. Inicia la aplicación en `localhost` (contexto seguro) y entra con un `GUARD` asignado al bicicletero.
2. Emite un QR temporal desde **Mis bicicletas** con la cuenta propietaria, y abre el QR en otro dispositivo/pantalla.
3. En **Panel de guardia**, elige el bicicletero, dirección y punto de acceso.
4. Pulsa **Usar cámara para escanear** y concede el permiso de cámara solo si el operador y la política UCT lo autorizan.
5. Verifica que el token leído aparezca en el campo. Pulsa **Validar y registrar acceso** y confirma decisión, evento y ocupación bajo reglas del servidor.
6. Detén la cámara. Si el hardware o permiso no están disponibles, usa el ingreso manual. La lectura automática física no se declara validada hasta ejecutarse en un equipo autorizado.

No se concede permiso de cámara automáticamente durante una prueba.
