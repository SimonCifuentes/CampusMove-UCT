# Manual por actor

Accede con la cuenta que te asignó UCT. El registro público genera únicamente `USER`; `GUARD`, `MANAGER` y `ADMIN` requieren asignación administrativa. Los controles se aplican en FastAPI además de la navegación.

## USER

- Consulta disponibilidad estimada en Inicio/Estacionamientos.
- Registra y administra sus vehículos y bicicletas.
- Crea, consulta y cancela reservas propias en **Mis reservas**.
- Puede mantener hasta dos reservas futuras activas en total. Debe registrar el ingreso dentro de los 15 minutos desde el inicio; vencido el plazo, la reserva queda como **No se presentó**, el cupo se libera y recibe una notificación.
- Ve notificaciones, perfil e historial de accesos propios.
- Para bicicleta, puede emitir QR temporal desde **Mis bicicletas** y mostrarlo una sola vez en esa sesión. Revócalo al terminar si ya no debe utilizarse.
- Visitantes externos no necesitan esta cuenta: el guardia puede registrar la patente según la política de cada recinto.

## GUARD

- En **Panel de guardia**, elige un recinto asignado, observa ocupación estimada, solicitudes y eventos.
- Revisa solicitudes de autorización; las excepciones requieren permiso asociado al guardia y recinto.
- Registra incidencias, consultas mínimas de patente y órdenes de salida manual.
- En bicicletero, pega el token QR o elige **Usar cámara para escanear**. El backend determina el movimiento: sin una sesión activa de esa bicicleta en el recinto es **Entrada**; con una sesión activa es **Salida**. Una sola cámara debe tener un punto de acceso activo **Bidireccional**. Si el acceso se autoriza, confirma el paso después de observar el cruce; recién entonces cambia la sesión y la ocupación. La cámara requiere permiso del navegador; el token manual sigue disponible.
- La simulación separa lectura, decisión, comando y confirmación de paso. Solo el paso confirmado cambia ocupación.

## MANAGER

- En **Panel de encargado**, selecciona un recinto asignado.
- Revisa operación, reservas, movimientos, cierres, horarios, reportes e incidencias solo donde su asignación conceda permisos.
- Consulta la política institucional de reservas en el panel. Los cambios los realiza únicamente ADMIN.
- La conciliación selecciona sesión/observación, exige motivo y crea auditoría. Se usa especialmente cuando falta detección de salida; no debe presentarse como telemetría física.

## ADMIN

- Gestiona personas y roles, campus/recintos, puntos, asignaciones de guardias y encargados, reportes, incidencias y auditoría.
- Configura el límite global de reservas futuras activas por usuario y la tolerancia de llegada (hasta 15 minutos) desde **Reservas y solicitudes**. Los cambios quedan auditados.
- Las inasistencias se registran y notifican, pero no suspenden cuentas automáticamente. Una sanción requiere aprobación institucional.
- Limita cada asignación a los permisos operativos requeridos.
- Inicia o pausa simulaciones y revisa estados MOCK.
- **Integraciones** solo muestra estado/requisitos de Artemis documentados. No conecta dispositivos ni habilita barreras reales.

En todos los actores, la ocupación se etiqueta como estimación cuando no hay sensor; no interpretes una captura de prototipo como dato real. Las credenciales de demostración E2E existen solo en la base temporal descrita en [testing-guide.md](testing-guide.md), nunca en la base de desarrollo.
# Sesión al iniciar sesión

En la pantalla de acceso se puede marcar **Mantener sesión iniciada**. Si se marca, la sesión permanece en ese navegador hasta 30 días y se puede terminar antes con **Cerrar sesión**. Si no se marca, se usa la duración normal configurada para los tokens (30 minutos por defecto) y la cookie no se conserva al cerrar el navegador. Cambiar la contraseña revoca las sesiones activas.
