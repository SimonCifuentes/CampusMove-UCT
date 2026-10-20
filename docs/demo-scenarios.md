# Demostración reproducible de CampusMove

El recorrido automatizado principal está en `backend/tests/test_simulator_postgres.py::test_concurrent_confirmations_never_exceed_postgres_capacity`. Se ejecuta en un esquema aleatorio dentro de una base PostgreSQL temporal y elimina solamente ese esquema al terminar.

## Preparación de PostgreSQL aislado

Desde PowerShell, en la carpeta del proyecto:

```powershell
docker run -d --rm --name campusmove-pg-validation `
  -e POSTGRES_USER=uct_test `
  -e POSTGRES_PASSWORD=temporary-test-only-password `
  -e POSTGRES_DB=uct_validation `
  -p 127.0.0.1:15433:5432 postgres:16-alpine
```

Espera a que `docker exec campusmove-pg-validation pg_isready -U uct_test -d uct_validation` indique que acepta conexiones. Luego, desde `backend/`:

```powershell
$env:DATABASE_URL = "postgresql+psycopg://uct_test:temporary-test-only-password@127.0.0.1:15433/uct_validation"
$env:UCT_TEST_DATABASE_URL = $env:DATABASE_URL
$env:UCT_RUN_POSTGRES_TESTS = "1"
$env:AUTH_SECRET_KEY = "temporary-isolated-validation-signing-key"
python -m alembic upgrade head
python -m alembic current
python -m pytest tests/test_simulator_postgres.py tests/test_autonomous_simulator_postgres.py -q
```

Al finalizar:

```powershell
docker stop campusmove-pg-validation
```

El contenedor temporal no monta el volumen de desarrollo. La prueba crea y retira su propio esquema único. Nunca apunta a la base de desarrollo porque `UCT_TEST_DATABASE_URL` es obligatorio.

## Qué recorre la prueba PostgreSQL

1. Comprueba login real con Argon2id y una cuenta de prueba.
2. Compite dos solicitudes de reserva por el único cupo reservable; PostgreSQL acepta una y rechaza la otra.
3. Asigna permisos de `MANAGER` desde una cuenta ADMIN, revisa el reporte y verifica que un recinto no asignado da `403`.
4. Registra un ajuste de ocupación y lo deja auditado.
5. Un vehículo registrado usa su reserva para ingresar; la confirmación crea sesión y marca la reserva como `USED`.
6. La salida confirmada libera el cupo.
7. Dos visitantes sin cuenta compiten por la capacidad; se admite solamente el paso que cabe y sus sesiones permanecen con `user_id` y `vehicle_id` nulos.
8. El movimiento de salida confirmado reduce la ocupación.
9. Un punto de solo entrada rechaza una salida. La ocupación sigue ocupada hasta que se registre una salida válida.
10. `test_autonomous_simulator_postgres.py` compite workers PostgreSQL por el scheduler y comprueba que el identificador persistido evita emitir una segunda lectura al reanudar.

Las pruebas `test_reservation_and_protected_capacity` y `test_visitor_entry_confirmation_exit_and_idempotency` en `backend/tests/test_simulator.py` cubren además alta de vehículo, acceso asociado a reserva, idempotencia y visitante externo sin cuenta. La suite `backend/tests/test_managers.py` verifica permisos por actor, informes, horarios, cierres, resolución y aislamiento de historial personal.

## Recorrido manual de interfaz

1. Registra una cuenta USER en `/register`, luego crea un vehículo o bicicleta y una reserva desde `/reservations`.
2. Como ADMIN, configura un recinto con capacidad reservable, una política de acceso simulada y puntos que reflejen su dirección real.
3. Asigna una persona al rol MANAGER desde `/users`; asígnale el recinto y permisos específicos. Abre `/manager` para revisar indicadores y operaciones.
4. En `/simulator`, genera la lectura de patente y revisa la decisión. Usa la confirmación de paso simulada por separado para crear la sesión y cambiar la ocupación.
5. Revisa el movimiento en `/guard` o `/manager`, el historial propio en `/reservations` y el resumen real en el dashboard ADMIN.
6. Para un visitante externo, usa una patente no registrada con la política de visitantes habilitada. No crees un usuario ficticio.
7. Para un campus de solo entrada, configura solamente puntos `ENTRY`; una lectura de salida no debe liberar ocupación. En el Hospital de Simulación configura entradas y salidas según puntos efectivamente asignados.

Todo el flujo usa el simulador local. No se conecta a HikCentral ni acciona barreras físicas. Los indicadores de ocupación son estimaciones de CampusMove, no conteos de sensores.
