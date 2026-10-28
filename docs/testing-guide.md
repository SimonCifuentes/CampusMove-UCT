# Instalación y guía de pruebas

## Pruebas unitarias/API locales

Desde `backend/` con el entorno virtual activo:

```powershell
python -m pytest -q
python -m ruff check app tests scripts
```

La suite predeterminada utiliza bases temporales de prueba y omite las pruebas opt-in PostgreSQL. SQLite permite probar funciones generales, pero **no** valida semántica de bloqueo ni concurrencia real de PostgreSQL.

## Pruebas PostgreSQL aisladas

Utiliza una instancia/DB de prueba separada. `--tmpfs` cubre el volumen de datos declarado por la imagen oficial de PostgreSQL y mantiene todo dentro de RAM; la base debe llamarse `test`. Nunca apuntes estas variables a desarrollo:

```powershell
docker run --rm -d --name campusmove-test-pg `
  -e POSTGRES_USER=campus_test `
  -e POSTGRES_PASSWORD=local-test-only-secret `
  -e POSTGRES_DB=campusmove_test `
  --tmpfs /var/lib/postgresql/data:rw,size=1073741824 `
  -p 127.0.0.1:15433:5432 postgres:16-alpine
```

Desde `backend/` (incluye persistencia observacional y revisa un esquema PostgreSQL temporal):

```powershell
$env:UCT_TEST_DATABASE_URL = "postgresql+psycopg://campus_test:local-test-only-secret@127.0.0.1:15433/campusmove_test"
$env:UCT_RUN_POSTGRES_TESTS = "1"
$env:AUTH_SECRET_KEY = "only-for-this-isolated-test-random-secret"
python -m pytest tests/test_simulator_postgres.py tests/test_autonomous_simulator_postgres.py tests/test_smartcampus.py -q
```

Las pruebas opt-in crean y eliminan sus propios esquemas aleatorios. Para ejecutar **toda** la suite con esas pruebas activas, después de exportar las dos variables basta `python -m pytest -q`. Al acabar: `docker stop campusmove-test-pg`; el tmpfs se descarta al retirar el contenedor y no toca el volumen de desarrollo.

Última validación de la integración continua: backend **86 aprobadas** con las pruebas PostgreSQL opt-in; frontend **21 aprobadas**, TypeScript, ESLint, build de producción y Ruff aprobados. No se hicieron solicitudes institucionales.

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

## Escenarios observacionales Smart Campus

Para pruebas por lote, en **Cámaras e integraciones** selecciona recinto/cámara y escenario (`RUSH_HOUR`, `DUPLICATE_READS`, `DELAYED_EVENTS`, `ENTRY_ONLY`). La fuente local está disponible con `HIKVISION_MODE=mock`; se guarda como `SMART_CAMPUS_MOCK` y no necesita cambiar el modo del resto de la app. Para consultar la API de UCT configura `SMARTCAMPUS_MODE=readonly` y la clave personal en el `.env` local ignorado por Git; luego ADMIN usa **Consultar y guardar lecturas**. Es una acción manual de solo lectura, con intervalo máximo de siete días. No hay llamadas automáticas al iniciar y ninguna consulta se ejecutó durante esta revisión.

Para probar el flujo continuo, inicia un escenario vehicular como ADMIN en `/simulator`. En Integraciones selecciona cámara de entrada, sentido observado y cómo se interpreta; opcionalmente define cámara/sentido de salida. Ajusta tráfico, probabilidad de lectura nula, repetida, enmascarada, falla de cámara y retraso máximo. Pulsa **Vincular a sesión activa**. Las observaciones aparecen en la tabla vía SSE y también en el panel Manager de los recintos asignados. La semilla y velocidad provienen del simulador. Prueba pausa, espera más que el retraso configurado, reanuda y confirma que el evento llega una vez; detén el run al terminar.

Los parámetros probabilísticos son solamente de demostración; no describen tasas de cámara UCT. El estimador toma la dirección mapeada y el payload de cámara, no lee actores, sesiones ni ocupación verdadera. Una lectura ANPR no confirma ingreso físico, no modifica autorizaciones, no crea sesión ni abre barrera. Revisa confianza, conteo observado y la diferencia con el mundo en `/simulator`.

Las pruebas automatizadas nuevas están en `backend/tests/test_smartcampus.py` y `backend/tests/test_autonomous_simulator_postgres.py`: enlace ADMIN, continuación más allá del límite finito, lectura nula, máscara, duplicado, cola durable, cámara caída, llegada fuera de orden y exclusión entre workers. La prueba concurrente PostgreSQL está aislada con esquema temporal.

Prueba mapeos por cámara con `AccessPoint.integration_config.smartcampus.direction_map`, por ejemplo `{"acercandose":"ENTRY","alejandose":"EXIT"}`. No asumas significado para los sentidos; sin salida mapeada la ocupación no puede decrecer y la vista indica confiabilidad baja. Para calibrar, un MANAGER con `can_adjust_occupancy` usa el formulario de ajuste existente con conteo y motivo obligatorio; la operación genera auditoría y línea base temporal.

## Frontend y build

En `frontend/`: `npm run typecheck`, `npm run lint`, `npm run test`, `npm run build` y `npm audit`. Utiliza Node 20.19+ (o 22.13+) porque el lint requiere esa versión mínima. Next.js está fijado en 16.4.2 y Vitest en 4.1.12; antecedentes y aviso oficial en [frontend-security.md](frontend-security.md).

## Probar lector QR con cámara autorizada

1. Inicia la aplicación en `localhost` (contexto seguro) y entra con un `GUARD` asignado al bicicletero.
2. Emite un QR temporal desde **Mis bicicletas** con la cuenta propietaria, y abre el QR en otro dispositivo/pantalla.
3. En **Panel de guardia**, elige el bicicletero y la dirección. Si el recinto tiene una sola cámara, Administración debe configurar su punto como **Bidireccional**; ese mismo punto estará disponible al elegir Entrada y Salida.
4. Pulsa **Usar cámara para escanear** y concede el permiso de cámara solo si el operador y la política UCT lo autorizan.
5. Verifica que el token leído aparezca en el campo. Pulsa **Validar y registrar acceso** y confirma decisión, evento y ocupación bajo reglas del servidor.
6. Detén la cámara. Si el hardware o permiso no están disponibles, usa el ingreso manual. La lectura automática física no se declara validada hasta ejecutarse en un equipo autorizado.

No se concede permiso de cámara automáticamente durante una prueba.
