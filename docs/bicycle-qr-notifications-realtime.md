# Bicicleteros, QR, avisos y actualización operativa

## Operación de bicicleteros

Los bicicleteros usan el mismo modelo `ParkingLot` con `kind=BICYCLE`, campus, capacidad, horarios, puntos de acceso, política y capacidad reservable. Las bicicletas y reservas ya existentes conservan sus relaciones. La disponibilidad se calcula con sesiones confirmadas y reservas comprometidas; no se consulta un sensor físico.

Para levantar un recinto de demostración aislado en entornos no productivos se ejecuta `python -m app.cli seed-demo-bicycle` desde el contenedor API. El procedimiento es idempotente, usa códigos `CM-DEMO*`, no modifica las filas de campus/recintos existentes y se deshabilita con `APP_ENV=production`.

## Credenciales QR

- Una persona autenticada puede emitir un QR solo para una bicicleta propia, activa. Emitir otro revoca el QR vigente anterior.
- El token es aleatorio, tiene hasta 90 días de vigencia, y se entrega una única vez junto con un SVG. PostgreSQL solo conserva su SHA-256 y el identificador público; los listados no devuelven el token.
- La revocación invalida inmediatamente el token. El endpoint de lectura exige rol `GUARD` o `ADMIN`; guardias deben tener asignado el bicicletero.
- La lectura resuelve el activo desde la credencial, y el acceso se decide con la política y ocupación del recinto. El identificador interno de la bicicleta no es una credencial.
- El endpoint de simulación utiliza credenciales de vida corta, ligadas a actor y corrida. No se crean cuentas para visitantes simulados.
- Las sesiones físicas permiten entrada y salida; un evento repetido es idempotente y una bicicleta que ya está dentro no puede abrir una segunda sesión activa.

El panel de usuario muestra el QR recién emitido. El panel de guardia permite pegar el token como alternativa o leerlo con cámara mediante `@zxing/browser`; tras decodificarlo, el operador confirma la validación del backend. La imagen nunca se envía al servidor ni a HikCentral.

## Avisos

`notifications` guarda destinatario, tipo, título, mensaje, fecha y estado de lectura. Cada usuario solo puede listar o marcar sus propios avisos. La restricción única sobre `dedupe_key` evita duplicados.

Se generan avisos al crear/cancelar reservas, ante accesos de activos registrados que requieren revisión y al crear incidencias para administradores y responsables asignados con permiso de revisión. Cada 30 segundos se revisan reservas que comienzan dentro de 30 minutos y las vencidas. Los pasos que completan la capacidad y las fallas de lectura/barrera mock notifican a responsables operativos. `dedupe_key` y un bloqueo transaccional PostgreSQL evitan duplicados del proceso programado. El centro de avisos consulta cada 10 segundos.

## Eventos en vivo

`GET /api/v1/events/stream` expone SSE desde `realtime_events`, con cursor `Last-Event-ID` para reanudar tras reconexión. Emite lecturas y pasos, reservas creadas/canceladas/vencidas, ocupación posterior a cambios de sesión, cambios de barrera, notificaciones persistidas y estados/ajustes del simulador. El backend limita la visibilidad por rol y asignación (ADMIN institucional, GUARD/MANAGER por recinto, USER eventos propios). El proxy Next transmite el cursor y mantiene la sesión HTTP-only; EventSource reconecta automáticamente y los clientes invalidan sus datos cacheados. Los paneles conservan el sondeo como respaldo.

## Reportes y conciliación

- `GET /api/v1/admin/reports/operations?start=...&end=...` entrega lecturas, pasos confirmados, visitantes, bicicletas, reservas usadas/vencidas, movimientos confirmados por hora UTC, horas punta y snapshots de ocupación.
- El panel `Reportes` identifica que puede incluir datos simulados. La separación de procedencia está disponible por `source` en los eventos originales; la respuesta incluye una nota para no presentar simulaciones como mediciones institucionales.
- `GET /api/v1/manager/parking-lots/{lot_id}/reconciliation` lista sesiones abiertas antiguas para revisión y detecta si existe un punto de salida. Nunca cierra sesiones automáticamente ni usa el estado privado del simulador.
- `POST /api/v1/manager/parking-lots/{lot_id}/reconciliation/manual-exits` cierra solo la sesión seleccionada tras revisión. Requiere `can_adjust_occupancy`, motivo obligatorio, evento `MANUAL`, snapshot y auditoría before/after. Los ajustes de conteo separados siguen siendo observaciones, no cierran sesiones.

## Límites conocidos

1. El lector requiere permiso de cámara del navegador y origen seguro HTTPS (localhost también se considera seguro). Debe probarse en los modelos de dispositivo que defina UCT; no hay lector conectado a HikCentral.
2. La simulación autónoma `BICYCLE_HIGH_DEMAND` crea actores aleatorios y usa las mismas reglas de autorización, reserva, capacidad, sesión y eventos. La incorporación de horarios de permanencia configurables por escenario queda pendiente.
3. La migración no rellena historia anterior: los gráficos de ocupación empiezan con pasos confirmados y observaciones guardados desde el despliegue. En campus de entrada única la ocupación sigue siendo una estimación hasta conciliar salidas autorizadamente.
4. Las horas punta cuentan solo movimientos con paso confirmado; lecturas sin paso y denegaciones no se presentan como utilización.
5. Dos pruebas de integración PostgreSQL del proyecto requieren `UCT_TEST_DATABASE_URL` apuntando a una base de pruebas aislada y `UCT_RUN_POSTGRES_TESTS=1`. La migración de esta fase fue aplicada y la conectividad de PostgreSQL de desarrollo se verificó por separado.

## Endpoints añadidos

| Método | Ruta | Acceso |
|---|---|---|
| POST | `/api/v1/bicycles/{bicycle_id}/qr-credentials` | Propietario autenticado |
| GET | `/api/v1/bicycles/{bicycle_id}/qr-credentials` | Propietario autenticado; solo metadatos |
| DELETE | `/api/v1/bicycles/{bicycle_id}/qr-credentials/{public_id}` | Propietario autenticado |
| POST | `/api/v1/guard/bicycle-qr/read` | GUARD asignado o ADMIN |
| GET | `/api/v1/notifications` | Usuario autenticado; solo propios |
| POST | `/api/v1/notifications/{notification_id}/read` | Destinatario |
| GET | `/api/v1/events/stream` | Usuario autenticado y acotado por rol |
| GET | `/api/v1/admin/reports/operations` | ADMIN |
| GET | `/api/v1/manager/parking-lots/{lot_id}/reconciliation` | MANAGER asignado con lectura operativa |
| POST | `/api/v1/manager/parking-lots/{lot_id}/reconciliation/manual-exits` | MANAGER asignado con `can_adjust_occupancy`; motivo y auditoría obligatorios |
