# Matriz final de requisitos y verificación

Estado de esta auditoría. **Implementado** describe disponibilidad de código; **probado** se concede solo al escenario que se ejecutó. Las pruebas automáticas no equivalen a validación institucional ni física.

| Requisito | Implementado | Probado en esta revisión | Estado / dependencia |
|---|---|---|---|
| USER, GUARD, MANAGER y ADMIN; roles y permisos por recurso | Sí, API y UI | Sesión por actor y restricciones de API en E2E; pruebas backend | Probado en modo de demostración |
| Vehículos, bicicletas, reservas, cancelación y capacidad | Sí | Alta de ambos activos y reserva/cancelación E2E; concurrencia PostgreSQL | Probado |
| Perfil estudiantil con RUT validado y carrera; directorio con visibilidad administrativa | Sí, migración aditiva, registro, perfil y directorio ADMIN | TypeScript/Ruff; pruebas funcionales no ejecutadas en este cambio | Implementado; falta verificación de integración tras migrar |
| Visitantes externos sin cuenta | Sí, `user_id` nulo y patente/eventos | Prueba backend y PostgreSQL | Probado; aplicación de política por recinto |
| Lectura/decisión/comando/paso/ocupación separados | Sí en simulador | E2E simulado y pruebas backend | Probado sin hardware |
| Casos GUARD visibles: recintos asignados, ocupación, autorizaciones, incidencias, patente, salida manual, visitantes, QR, simulador, perfil y notificaciones | Sí; accesos rápidos, permisos mostrados por recinto y validación RBAC en backend | Ruff, ESLint y TypeScript; suite funcional no ejecutada en este cambio | Implementado; aprobación operativa sigue condicionada al permiso ADMIN del recinto |
| Simulador vehicular y bicicleta autónomo | Sí, persistido y MOCK | Inicio/pausa/detención E2E y pruebas PostgreSQL | Probado en PostgreSQL aislado |
| QR de bicicleta, revocación, cámara del navegador y alternativa manual | Sí | Token emitido, lectura manual autorizada y revocación E2E; cámara UI en test de componente | Parcial: lectura óptica y cámara física en equipo autorizado UCT |
| Notificaciones automáticas e idempotentes | Sí | Persistencia y deduplicación en backend; falla virtual incluida en E2E cuando termina | Probado en flujo simulado |
| SSE persistente con permisos y reconexión por cursor | Sí | E2E recibe un evento de acceso con guardia; filtrado en backend | Parcial: E2E de reconexión/cursor independiente |
| Reportes desde observaciones/snapshots persistidos | Sí | Respuesta de reporte con datos de prueba PostgreSQL; pantalla en E2E | Probado; no hay historia anterior al registro |
| Conciliación autorizada con motivo y auditoría | Sí | Encargado asignado reconcilia; recinto ajeno devuelve 403 en E2E/backend | Probado; criterios son institucionales |
| Interfaz de cuatro actores | Sí, prototipos Imagen1–4 como referencia | E2E captura viewport escritorio de cada actor y USER movil; revisión estructural documentada | Parcial: no se considera calce pixel a pixel |
| HikCentral Artemis | Consultas preparadas; mock predeterminado | Pruebas de contrato con YAML/transporte simulado | Pendiente UCT: URL, autenticación, credenciales de solo lectura, permisos y mapeo |
| Smart Campus: normalización, streams real/mock y ocupación estimada | Sí, eventos idempotentes, sentido por punto, línea base auditada, pendientes y reportes | Suite backend; prueba PostgreSQL aislada con línea base y streams separados | Simulación validada; API real aún requiere clave y validación supervisada; no es conteo físico |
| Escenarios autónomos observacionales Smart Campus por lote | Sí, tráfico normal/punta, fallos, retrasos, repetidos y entrada solamente | Suite `test_smartcampus.py`; también demo por lote con `HIKVISION_MODE=mock` | Probado con eventos ficticios |
| Smart Campus continuo acoplado al simulador de vehículos | Sí, mismo scheduler/semilla/velocidad; cola durable con pausa, reanudación y llegada tardía | Pruebas lógicas de emisión, nulidad/máscara, fallas, orden tardío, enlace ADMIN y corrida PostgreSQL concurrente aislada | Probado en entorno mock; no es telemetría UCT ni conteo físico |
| Smart Campus por SSE en vivo y filtrado por actor | Sí; nueva observación, conteo/pendiente, duplicado y cámara caída generan eventos persistentes | Prueba consume el SSE como MANAGER asignado; frontend invalidación global mantiene consultas al día | Parcial: falta E2E de streaming en navegador para este tipo de evento |
| Consulta manual API Smart Campus UCT | Sí; `GET /estacionamientos`, `GET /puntos`, Bearer, rango máximo siete días, mapeo exacto de cámara/sentido | Contrato comunicado; no se hicieron llamadas reales en esta revisión | Pendiente: la clave personal no venía adjunta; falta prueba supervisada en entorno autorizado |
| Dependencias frontend con avisos | Next.js 16.4.2 y Vitest 4.1.12; lockfile actualizado | TypeScript, ESLint, 21 pruebas Vitest, build y `npm audit` previo (0 vulnerabilidades) | Parcheado y validado en esta revisión |
| Barreras y cámaras institucionales | No activadas | Ninguna solicitud física ejecutada | Dependiente de autorización y pruebas UCT |
| Seguridad: Argon2id, token breve revocable, cookie HttpOnly, QR hash, RBAC, SSE filtrado, auditoría de cambios | Sí | Pruebas unitarias/API y E2E de rol/propiedad | Implementado; falta revisión externa de despliegue |
| Límite de intentos / petición | Login tiene bloqueo temporal por identidad | Pruebas backend | Parcial: falta límite global distribuido/IP en gateway |
| Recuperación de contraseña y privacidad/retención | No completa | No aplica | Pendiente definición institucional, correo/IdP, retención y auditoría de consulta |
| Respaldo y recuperación PostgreSQL | Procedimiento documentado | Sin restauración ejecutada | Parcial: UCT debe fijar cifrado, frecuencia y retención |
| Git | Primer commit local al cierre de esta auditoría | Escaneo de staged files y `.gitignore` | Sin push ni remoto |

Datos de los prototipos y nombres/porcentajes ilustrativos no se usan como telemetría. No se inventaron datos históricos. El hardware no fue activado ni probado.

Validación de este cambio: backend **86 pruebas aprobadas**, incluyendo pruebas PostgreSQL opt-in sobre una instancia temporal sin volumen; Ruff sin hallazgos. Frontend: **21 pruebas aprobadas**, TypeScript, ESLint y build de producción aprobados.
