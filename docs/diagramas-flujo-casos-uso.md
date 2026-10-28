# Diagramas de flujo y casos de uso — CampusMove UCT

**Versión:** 1.0  
**Alcance:** aplicación de gestión de estacionamientos y bicicleteros de la Universidad Católica de Temuco.  
**Actores:** USER (usuario registrado), GUARD (guardia), MANAGER (encargado), ADMIN (administrador), visitante externo y servicios de notificación/simulación.

> Los diagramas representan el comportamiento disponible en la aplicación en modo de demostración. La ocupación puede ser estimada; la simulación no opera barreras ni representa telemetría física.

## 1. Actores y permisos resumidos

| Actor | Propósito | Funciones principales |
|---|---|---|
| USER | Usar los recintos como usuario registrado. | Consultar estacionamientos, administrar vehículos/bicicletas, gestionar reservas propias, consultar accesos propios y notificaciones. |
| GUARD | Apoyar la operación de un recinto asignado. | Revisar ocupación y solicitudes, registrar incidencias y accesos de visitantes, validar QR de bicicletas y confirmar pasos observados. |
| MANAGER | Supervisar la operación de recintos asignados. | Consultar operación, reservas, movimientos, cierres, horarios, reportes e incidencias; conciliar sesiones con motivo y auditoría. |
| ADMIN | Administrar la plataforma y la configuración institucional. | Gestionar usuarios/roles, campus/recintos, recursos, asignaciones, política de reservas, auditoría, reportes e integraciones documentadas. |
| Visitante externo | Ingresar a un recinto sin crear una cuenta. | Entrega datos mínimos al guardia; el guardia registra el acceso conforme a la política del recinto. |
| Servicio de notificaciones | Informar eventos relevantes al usuario. | Emite notificaciones por eventos como reserva vencida o cambios operativos aplicables. |

## 2. Diagramas de flujo por actor

### 2.1 USER — usuario registrado

```mermaid
flowchart TD
    A([Inicio]) --> B[Ingresar credenciales]
    B --> C{¿Credenciales válidas?}
    C -- No --> D[Mostrar error o bloqueo temporal]
    D --> B
    C -- Sí --> E[Mostrar resumen y recintos]
    E --> F{Elegir acción}
    F --> G[Consultar disponibilidad estimada]
    F --> H[Registrar o administrar vehículo/bicicleta]
    F --> I[Crear reserva]
    F --> J[Consultar reservas]
    F --> K[Consultar historial propio]
    F --> L[Consultar notificaciones/perfil]
    H --> M{¿Acción sobre bicicleta?}
    M -- Sí --> N[Emitir QR temporal]
    M -- No --> E
    N --> E
    I --> O{¿Cumple cupo y reglas?]
    O -- No --> P[Informar límite o regla incumplida]
    P --> E
    O -- Sí --> Q[Guardar reserva y confirmar]
    Q --> R{¿Registrar ingreso dentro de tolerancia?}
    R -- Sí --> S[Registrar acceso]
    R -- No --> T[Marcar no se presentó, liberar cupo y notificar]
    S --> E
    T --> E
    J --> U{¿Cancelar reserva propia?}
    U -- Sí --> V[Cancelar y liberar cupo]
    U -- No --> E
    V --> E
```

**Reglas representadas:** máximo global configurable de reservas futuras activas; tolerancia de llegada configurable hasta 15 minutos. El flujo no presume recuperación de contraseña por correo, que está pendiente.

### 2.2 GUARD — guardia

```mermaid
flowchart TD
    A([Inicio]) --> B[Iniciar sesión]
    B --> C{¿Rol GUARD autorizado?}
    C -- No --> D[Denegar acceso a panel]
    C -- Sí --> E[Seleccionar recinto asignado]
    E --> F[Consultar ocupación estimada, solicitudes y eventos]
    F --> G{Elegir operación}
    G --> H[Revisar solicitud de autorización]
    H --> I{¿Tiene permiso para la excepción?}
    I -- No --> J[Rechazar o escalar según procedimiento]
    I -- Sí --> K[Resolver solicitud y registrar decisión]
    G --> L[Registrar incidencia]
    G --> M[Consultar patente con datos mínimos]
    G --> N[Registrar acceso de visitante]
    N --> O[Aplicar política del recinto]
    O --> P[Guardar sesión/evento de acceso]
    G --> Q[Procesar bicicleta con QR]
    Q --> R[Leer token manual o con cámara autorizada]
    R --> S{¿Token válido y autorizado?}
    S -- No --> T[Informar rechazo]
    S -- Sí --> U[Determinar entrada o salida por sesión activa]
    U --> V[Emitir decisión/comando simulado]
    V --> W{¿Guardia observa el cruce?}
    W -- No --> X[No cambiar sesión ni ocupación]
    W -- Sí --> Y[Confirmar paso y actualizar sesión/ocupación]
    J --> F
    K --> F
    L --> F
    M --> F
    P --> F
    T --> F
    X --> F
    Y --> F
```

**Regla representada:** una lectura o autorización por sí sola no modifica la ocupación; se requiere confirmación del paso observado. La cámara requiere permiso del navegador; existe ingreso manual del token QR.

### 2.3 MANAGER — encargado

```mermaid
flowchart TD
    A([Inicio]) --> B[Iniciar sesión]
    B --> C{¿Rol MANAGER autorizado?}
    C -- No --> D[Denegar acceso]
    C -- Sí --> E[Seleccionar recinto asignado]
    E --> F{¿Tiene permiso para el recinto/acción?}
    F -- No --> G[Restringir consulta o cambio]
    F -- Sí --> H[Consultar panel de operación]
    H --> I{Elegir consulta}
    I --> J[Ver reservas y movimientos]
    I --> K[Ver cierres y horarios]
    I --> L[Ver reportes e incidencias]
    I --> M[Revisar sesión u observación pendiente]
    M --> N{¿Se requiere conciliación?}
    N -- No --> H
    N -- Sí --> O[Seleccionar sesión/observación e ingresar motivo]
    O --> P{¿Datos y motivo completos?}
    P -- No --> Q[Solicitar corrección]
    Q --> O
    P -- Sí --> R[Guardar conciliación y auditoría]
    R --> H
    G --> E
    J --> H
    K --> H
    L --> H
```

**Reglas representadas:** el encargado opera solo dentro de sus asignaciones y permisos; no cambia la política institucional de reservas. Una conciliación deja motivo y auditoría y no se presenta como telemetría física.

### 2.4 ADMIN — administrador

```mermaid
flowchart TD
    A([Inicio]) --> B[Iniciar sesión]
    B --> C{¿Rol ADMIN autorizado?}
    C -- No --> D[Denegar acceso administrativo]
    C -- Sí --> E[Mostrar administración]
    E --> F{Elegir módulo}
    F --> G[Gestionar personas, roles y permisos]
    F --> H[Gestionar campus, recintos y puntos]
    F --> I[Gestionar vehículos/bicicletas y recursos]
    F --> J[Asignar guardias y encargados por recinto]
    F --> K[Configurar política de reservas]
    F --> L[Consultar auditoría, reportes e incidencias]
    F --> M[Iniciar/pausar simulación MOCK]
    F --> N[Consultar requisitos/estado de integración]
    G --> O{¿Cambio válido?}
    H --> O
    I --> O
    J --> O
    K --> O
    O -- No --> P[Mostrar errores y solicitar corrección]
    O -- Sí --> Q[Guardar cambio y registrar auditoría]
    P --> E
    Q --> E
    M --> R[Mostrar eventos simulados]
    R --> E
    N --> S[Mostrar estado documentado; sin activar dispositivos]
    S --> E
```

**Reglas representadas:** cambios administrativos relevantes quedan auditados. Integraciones y simuladores no conectan ni activan cámaras o barreras reales.

### 2.5 Visitante externo — acceso gestionado por guardia

```mermaid
flowchart TD
    A([Llegada al recinto]) --> B[Solicitar acceso al guardia]
    B --> C[Entregar patente/datos mínimos solicitados]
    C --> D[Guardia revisa la política y autorización del recinto]
    D --> E{¿Acceso permitido?}
    E -- No --> F[Informar rechazo y registrar incidencia si corresponde]
    E -- Sí --> G[Guardia registra el acceso como visitante sin cuenta]
    G --> H[Registrar evento/sesión con user_id nulo]
    H --> I[Guardia confirma el paso observado]
    I --> J[Actualizar estado de acceso/ocupación según el flujo]
    F --> K([Fin])
    J --> K
```

**Nota:** el visitante no se registra ni inicia sesión en la aplicación. El registro de patente y la política aplicada dependen del recinto.

## 3. Diagramas de casos de uso por actor

### 3.1 USER

```mermaid
flowchart LR
    U[👤 USER]
    subgraph CM[CampusMove]
      U1((Iniciar/cerrar sesión))
      U2((Consultar disponibilidad))
      U3((Administrar vehículos))
      U4((Administrar bicicletas))
      U5((Emitir QR temporal de bicicleta))
      U6((Crear reserva))
      U7((Consultar/cancelar reservas propias))
      U8((Consultar accesos propios))
      U9((Consultar notificaciones))
      U10((Administrar perfil))
    end
    U --- U1
    U --- U2
    U --- U3
    U --- U4
    U --- U5
    U --- U6
    U --- U7
    U --- U8
    U --- U9
    U --- U10
    U6 -. <<include>> .-> U2
    U7 -. <<include>> .-> U1
    S[Servicio de notificaciones] --- U9
```

### 3.2 GUARD

```mermaid
flowchart LR
    G[👤 GUARD]
    subgraph CM[CampusMove]
      G1((Iniciar sesión))
      G2((Seleccionar recinto asignado))
      G3((Consultar ocupación/eventos))
      G4((Resolver solicitudes))
      G5((Registrar incidencia))
      G6((Consultar patente mínimamente))
      G7((Registrar acceso de visitante))
      G8((Validar QR de bicicleta))
      G9((Confirmar paso observado))
      G10((Consultar notificaciones))
      G11((Usar simulador de acceso))
    end
    G --- G1
    G --- G2
    G --- G3
    G --- G4
    G --- G5
    G --- G6
    G --- G7
    G --- G8
    G --- G9
    G --- G10
    G --- G11
    G7 -. <<include>> .-> G2
    G8 -. <<include>> .-> G9
    G4 -. <<include>> .-> G2
    V[Visitante externo] --- G7
    N[Servicio de notificaciones] --- G10
```

### 3.3 MANAGER

```mermaid
flowchart LR
    M[👤 MANAGER]
    subgraph CM[CampusMove]
      M1((Iniciar sesión))
      M2((Seleccionar recinto asignado))
      M3((Consultar operación))
      M4((Consultar reservas y movimientos))
      M5((Consultar cierres y horarios))
      M6((Consultar reportes))
      M7((Consultar incidencias))
      M8((Conciliar sesión/observación))
      M9((Consultar notificaciones))
    end
    M --- M1
    M --- M2
    M --- M3
    M --- M4
    M --- M5
    M --- M6
    M --- M7
    M --- M8
    M --- M9
    M3 -. <<include>> .-> M2
    M8 -. <<include>> .-> M2
    M8 -. <<include>> .-> M10((Ingresar motivo y auditar))
    N[Servicio de notificaciones] --- M9
```

### 3.4 ADMIN

```mermaid
flowchart LR
    A[👤 ADMIN]
    subgraph CM[CampusMove]
      A1((Iniciar sesión))
      A2((Gestionar personas y roles))
      A3((Gestionar campus/recintos/puntos))
      A4((Gestionar recursos))
      A5((Asignar guardias/encargados))
      A6((Configurar política de reservas))
      A7((Consultar auditoría))
      A8((Consultar reportes/incidencias))
      A9((Iniciar/pausar simulación MOCK))
      A10((Consultar integraciones))
      A11((Consultar notificaciones))
    end
    A --- A1
    A --- A2
    A --- A3
    A --- A4
    A --- A5
    A --- A6
    A --- A7
    A --- A8
    A --- A9
    A --- A10
    A --- A11
    A2 -. <<include>> .-> A7
    A3 -. <<include>> .-> A7
    A5 -. <<include>> .-> A7
    A6 -. <<include>> .-> A7
    N[Servicio de notificaciones] --- A11
```

### 3.5 Visitante externo

```mermaid
flowchart LR
    V[👤 Visitante externo]
    G[👤 Guardia]
    subgraph CM[CampusMove]
      V1((Solicitar acceso presencial))
      V2((Entregar patente/datos mínimos))
      V3((Recibir resultado de autorización))
      V4((Registrar acceso sin cuenta))
    end
    V --- V1
    V --- V2
    V --- V3
    G --- V4
    V4 -. <<include>> .-> V2
    V4 -. <<include>> .-> V3
```

## 4. Especificación textual de casos de uso

### CU-01 — Iniciar sesión

- **Actores:** USER, GUARD, MANAGER, ADMIN.
- **Precondición:** la cuenta existe y está habilitada.
- **Flujo principal:** el actor ingresa correo y contraseña; el sistema valida las credenciales, crea la sesión y muestra los módulos permitidos para sus roles.
- **Alternativas:** credenciales inválidas; bloqueo temporal por intentos; cuenta sin permisos para una sección. El sistema informa el resultado sin conceder acceso.
- **Postcondición:** sesión autenticada con permisos asociados al usuario.

### CU-02 — Consultar disponibilidad de recinto

- **Actores:** USER, GUARD, MANAGER, ADMIN.
- **Precondición:** sesión iniciada.
- **Flujo principal:** el actor abre Estacionamientos o Resumen; el sistema muestra recintos y disponibilidad calculada/estimada según datos existentes.
- **Alternativas:** sin datos de ocupación, se informa falta de información o estimación disponible; no se presenta como medición física.
- **Postcondición:** disponibilidad consultada; no se modifica la ocupación.

### CU-03 — Administrar vehículos y bicicletas propios

- **Actor principal:** USER.
- **Precondición:** sesión iniciada.
- **Flujo principal:** el usuario agrega, consulta o actualiza los activos de su cuenta; el sistema valida los datos y guarda los cambios.
- **Alternativas:** datos inválidos o duplicados; el sistema indica la corrección requerida.
- **Postcondición:** activos asociados a la cuenta. Para bicicleta, el usuario puede emitir un QR temporal y revocarlo cuando corresponda.

### CU-04 — Crear o cancelar una reserva propia

- **Actor principal:** USER.
- **Precondición:** sesión iniciada; recinto y horario seleccionables.
- **Flujo principal:** el usuario elige recinto y periodo; el sistema valida capacidad y política, incluyendo el límite global de reservas futuras activas; guarda la reserva y confirma.
- **Alternativas:** no hay capacidad, el límite está alcanzado o los datos no cumplen la política; no se crea la reserva. El usuario puede cancelar una reserva propia y liberar el cupo.
- **Regla temporal:** se debe registrar el ingreso dentro de la tolerancia configurada, de hasta 15 minutos. Al vencer, la reserva se marca como inasistencia, se libera el cupo y se genera una notificación.
- **Postcondición:** reserva creada, cancelada o cerrada según el evento.

### CU-05 — Consultar información personal

- **Actor principal:** USER.
- **Precondición:** sesión iniciada.
- **Flujo principal:** consulta historial de accesos propios, notificaciones y perfil.
- **Alternativas:** sin registros o notificaciones, se muestra el estado vacío.
- **Postcondición:** solo se exponen datos propios.

### CU-06 — Revisar operación de un recinto

- **Actor principal:** GUARD.
- **Precondición:** sesión iniciada; guardia asignado al recinto.
- **Flujo principal:** selecciona recinto y consulta ocupación estimada, solicitudes y eventos; el sistema limita los datos al recinto y permisos asignados.
- **Alternativas:** recinto no asignado o permiso insuficiente; la consulta se deniega.
- **Postcondición:** operación consultada sin alterar sesiones ni ocupación.

### CU-07 — Resolver solicitud o registrar incidencia

- **Actor principal:** GUARD.
- **Precondición:** sesión iniciada y recinto asignado.
- **Flujo principal:** revisa una solicitud o registra incidencia; el sistema valida el permiso aplicable y persiste el resultado.
- **Alternativas:** una excepción exige permiso específico; sin él, no se autoriza la excepción y se informa al guardia.
- **Postcondición:** decisión/incidencia queda registrada para consulta y auditoría aplicable.

### CU-08 — Registrar acceso de visitante externo

- **Actor principal:** GUARD. **Actor participante:** visitante externo.
- **Precondición:** guardia autenticado y asignado al recinto.
- **Flujo principal:** el visitante solicita acceso; el guardia recopila los datos mínimos necesarios, revisa la política del recinto y registra el acceso permitido como visitante sin cuenta (`user_id = NULL`).
- **Alternativas:** acceso no permitido; el guardia comunica el rechazo y registra una incidencia cuando corresponde.
- **Postcondición:** evento/sesión asociado al recinto y sin crear una cuenta de usuario.

### CU-09 — Validar QR de bicicleta y confirmar paso

- **Actor principal:** GUARD. **Actor participante:** USER con QR.
- **Precondición:** guardia asignado; QR temporal disponible; un punto de acceso bidireccional activo para la operación correspondiente.
- **Flujo principal:** el guardia introduce el token o escanea con cámara autorizada; el sistema valida autorización y determina entrada/salida según exista una sesión activa; el guardia observa el cruce y confirma el paso; el sistema actualiza la sesión y la ocupación.
- **Alternativas:** token inválido, vencido o revocado; cámara sin permiso; autorización denegada; no se observa el cruce. En esos casos no se confirma el paso ni se cambia ocupación.
- **Postcondición:** acceso confirmado o rechazado, con evento persistido.

### CU-10 — Conciliar sesión u observación

- **Actor principal:** MANAGER.
- **Precondición:** sesión iniciada; asignación y permiso para el recinto; existe sesión/observación que requiere conciliación.
- **Flujo principal:** selecciona la sesión u observación, ingresa el motivo y confirma; el sistema guarda la conciliación y su auditoría.
- **Alternativas:** recinto no asignado, permiso insuficiente o motivo vacío; el sistema deniega o solicita corrección.
- **Postcondición:** resultado auditable. La conciliación no se etiqueta como detección física.

### CU-11 — Supervisar y consultar reportes

- **Actor principal:** MANAGER; ADMIN según permisos.
- **Precondición:** sesión iniciada y permiso sobre el recinto o módulo.
- **Flujo principal:** abre panel o reporte, define filtros disponibles y consulta reservas, movimientos, cierres, horarios, incidencias u observaciones persistidas.
- **Alternativas:** sin registros, rango sin información o permiso insuficiente; se informa el estado sin inventar datos históricos.
- **Postcondición:** consulta de solo lectura.

### CU-12 — Administrar usuarios, recintos, recursos y asignaciones

- **Actor principal:** ADMIN.
- **Precondición:** sesión ADMIN.
- **Flujo principal:** selecciona el módulo, crea o modifica personas/roles, campus/recintos/puntos, recursos o asignaciones; el sistema valida los datos y permisos por recurso; guarda cambios y audita las operaciones relevantes.
- **Alternativas:** datos inválidos, asignación inconsistente o permisos insuficientes; el sistema no guarda el cambio y detalla el error.
- **Postcondición:** configuración actualizada y auditable.

### CU-13 — Configurar política de reservas

- **Actor principal:** ADMIN.
- **Precondición:** sesión ADMIN.
- **Flujo principal:** define límite global de reservas futuras activas por usuario y tolerancia de llegada; el sistema valida valores admitidos, guarda y audita la política.
- **Alternativas:** valor fuera de rango; se solicita corrección y no se aplica.
- **Postcondición:** política institucional disponible para validaciones futuras.

### CU-14 — Gestionar simulación e integraciones documentadas

- **Actor principal:** ADMIN.
- **Precondición:** sesión ADMIN.
- **Flujo principal:** puede iniciar/pausar una simulación MOCK y consultar estado/requisitos documentados de integración.
- **Alternativas y límites:** la simulación genera eventos ficticios. La consulta de Artemis/Smart Campus no implica conexión, activación de cámaras ni operación de barreras físicas.
- **Postcondición:** simulación MOCK controlada o estado informativo consultado.

### CU-15 — Recibir notificaciones

- **Actores principales:** USER, GUARD, MANAGER, ADMIN. **Actor secundario:** servicio de notificaciones.
- **Precondición:** evento notificable asociado al actor.
- **Flujo principal:** el sistema genera y persiste una notificación; el actor la consulta desde su cuenta.
- **Alternativas:** no hay notificaciones nuevas; se muestra el estado vacío.
- **Postcondición:** notificación visible solo para la cuenta autorizada.

## 5. Reglas y límites del sistema

1. El registro público crea únicamente cuentas USER; GUARD, MANAGER y ADMIN requieren asignación administrativa.
2. Las autorizaciones se aplican tanto en la interfaz como en la API y pueden depender de recinto y asignación.
3. Los visitantes externos no necesitan cuenta; los registra el guardia según la política del recinto.
4. Solo un paso observado y confirmado modifica una sesión y la ocupación en el flujo de acceso simulado.
5. Las vistas de ocupación se identifican como estimaciones cuando no existe sensor confirmado.
6. Las inasistencias de reserva se notifican, pero no suspenden cuentas automáticamente.
7. La operación de cámaras/barreras reales y las conexiones institucionales requieren autorización y configuración de UCT; quedan fuera de estos flujos demostrativos.

## 6. Trazabilidad de fuentes

Este documento se elaboró a partir del manual por actor, la matriz de requisitos, el README y los roles/rutas implementados en CampusMove. Referencias principales: `docs/actor-manual.md`, `docs/requirements-status.md`, `README.md` y `frontend/src/lib/navigation.ts`.
