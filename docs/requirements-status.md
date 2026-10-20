# Matriz final de requisitos y verificación

Estado de esta auditoría. **Implementado** describe disponibilidad de código; **probado** se concede solo al escenario que se ejecutó. Las pruebas automáticas no equivalen a validación institucional ni física.

| Requisito | Implementado | Probado en esta revisión | Estado / dependencia |
|---|---|---|---|
| USER, GUARD, MANAGER y ADMIN; roles y permisos por recurso | Sí, API y UI | Sesión por actor y restricciones de API en E2E; pruebas backend | Probado en modo de demostración |
| Vehículos, bicicletas, reservas, cancelación y capacidad | Sí | Alta de ambos activos y reserva/cancelación E2E; concurrencia PostgreSQL | Probado |
| Visitantes externos sin cuenta | Sí, `user_id` nulo y patente/eventos | Prueba backend y PostgreSQL | Probado; aplicación de política por recinto |
| Lectura/decisión/comando/paso/ocupación separados | Sí en simulador | E2E simulado y pruebas backend | Probado sin hardware |
| Simulador vehicular y bicicleta autónomo | Sí, persistido y MOCK | Inicio/pausa/detención E2E y pruebas PostgreSQL | Probado en PostgreSQL aislado |
| QR de bicicleta, revocación, cámara del navegador y alternativa manual | Sí | Token emitido, lectura manual autorizada y revocación E2E; cámara UI en test de componente | Parcial: lectura óptica y cámara física en equipo autorizado UCT |
| Notificaciones automáticas e idempotentes | Sí | Persistencia y deduplicación en backend; falla virtual incluida en E2E cuando termina | Probado en flujo simulado |
| SSE persistente con permisos y reconexión por cursor | Sí | E2E recibe un evento de acceso con guardia; filtrado en backend | Parcial: E2E de reconexión/cursor independiente |
| Reportes desde observaciones/snapshots persistidos | Sí | Respuesta de reporte con datos de prueba PostgreSQL; pantalla en E2E | Probado; no hay historia anterior al registro |
| Conciliación autorizada con motivo y auditoría | Sí | Encargado asignado reconcilia; recinto ajeno devuelve 403 en E2E/backend | Probado; criterios son institucionales |
| Interfaz de cuatro actores | Sí, prototipos Imagen1–4 como referencia | E2E captura viewport escritorio de cada actor y USER movil; revisión estructural documentada | Parcial: no se considera calce pixel a pixel |
| HikCentral Artemis | Consultas preparadas; mock predeterminado | Pruebas de contrato con YAML/transporte simulado | Pendiente UCT: URL, autenticación, credenciales de solo lectura, permisos y mapeo |
| Barreras y cámaras institucionales | No activadas | Ninguna solicitud física ejecutada | Dependiente de autorización y pruebas UCT |
| Seguridad: Argon2id, token breve revocable, cookie HttpOnly, QR hash, RBAC, SSE filtrado, auditoría de cambios | Sí | Pruebas unitarias/API y E2E de rol/propiedad | Implementado; falta revisión externa de despliegue |
| Límite de intentos / petición | Login tiene bloqueo temporal por identidad | Pruebas backend | Parcial: falta límite global distribuido/IP en gateway |
| Recuperación de contraseña y privacidad/retención | No completa | No aplica | Pendiente definición institucional, correo/IdP, retención y auditoría de consulta |
| Respaldo y recuperación PostgreSQL | Procedimiento documentado | Sin restauración ejecutada | Parcial: UCT debe fijar cifrado, frecuencia y retención |
| Git | Primer commit local al cierre de esta auditoría | Escaneo de staged files y `.gitignore` | Sin push ni remoto |

Datos de los prototipos y nombres/porcentajes ilustrativos no se usan como telemetría. No se inventaron datos históricos. El hardware no fue activado ni probado.
