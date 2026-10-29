# Integración Smart Campus de la UCT

## Alcance aprobado y estado

La UCT informó que su API de lectura está disponible y entrega patentes completas, sin fotografías ni datos del propietario. El acceso usa una clave personal temporal, bajo el acuerdo de confidencialidad indicado por la UCT. CampusMove incorpora el transporte documentado como consulta manual de solo lectura. La consulta no se ejecuta al iniciar la aplicación ni en segundo plano.

No se hizo ninguna solicitud a la API durante esta implementación. El modo predeterminado continúa siendo `SMARTCAMPUS_MODE=mock` y el motor operativo sigue en `HIKVISION_MODE=mock`. No se envían comandos de barrera, no se confirman pasos físicos y no se crean sesiones a partir de lecturas institucionales.

## Contrato recibido

- Base URL: `https://integrasmartcampus.uct.cl/api/lectura`
- `GET /puntos`
- `GET /estacionamientos?desde=...&hasta=...`
- Autenticación: `Authorization: Bearer <clave personal>`.
- Respuesta de eventos: `{success, fuente, desde, hasta, total, registros}`. Cada registro documentado incluye `fecha`, `dia`, `hora`, `dia_semana`, `semana_iso`, `mes`, `edificio`, `punto`, `acceso`, `sentido`, `camara`, `patente`, `lectura_completa`, `tipo_vehiculo`, `marca` y `color`.
- Fechas admitidas: ISO `YYYY-MM-DD` o fecha/hora ISO. Las fechas sin zona se interpretan en `America/Santiago`. Si se omiten ambas, CampusMove consulta desde la medianoche local hasta el momento actual.
- Ventana máxima: siete días por consulta. La guía recomienda cinco minutos entre consultas, no más de una por minuto. Se realizan consultas manuales, serializadas y con timeout de 120 segundos. Un HTTP 502 puede reintentarse tras 30 y 60 segundos.

El catálogo de `/puntos` se conserva sin inferir campos. El mapeo institucional disponible identifica `CSF11` y `CSF21` como Campus San Francisco, y `CHS01` como Hospital de Simulación. El catálogo enumera `acercandose`, `alejandose` y `desconocido` para cada cámara; son sentidos relativos a la cámara y no identifican solos el rol del acceso. CampusMove permite asignar cada cámara al punto físico que observa, incluso cuando las cámaras de entrada y salida están en lugares distintos. No se infiere que una cámara vaya a leer otra vez el mismo vehículo después del cruce: una lectura al acercarse a la cámara asignada como entrada puede registrarse como ingreso; acercarse a una cámara asignada como salida puede registrarse como egreso. El sentido `alejándose` queda sin determinar de forma predeterminada, salvo que se confirme explícitamente. ADMIN debe validar el lugar y el mapeo con la UCT; los nombres no se emparejan por similitud. Los torniquetes de la respuesta forman una categoría separada y no se tratan como cámaras ANPR.

## Configuración local y secreto

La clave entregada por la UCT no venía incluida en el archivo adjunto y no está configurada en el entorno local actual. No la pegues en el chat, en el código, en capturas ni en documentación. Agrégala únicamente al `.env` local ignorado por Git:

```dotenv
HIKVISION_MODE=mock
SMARTCAMPUS_MODE=readonly
SMARTCAMPUS_BASE_URL=https://integrasmartcampus.uct.cl/api/lectura
SMARTCAMPUS_API_KEY=<clave personal recibida de la UCT>
SMARTCAMPUS_FULL_PLATE_IDENTITY_ENABLED=false
SMARTCAMPUS_TIMEOUT_SECONDS=120
```

Reinicia el servicio backend para cargar la configuración. El estado ADMIN mostrará si la clave está configurada, pero no valida su vigencia ni se conecta automáticamente. Para mantener la simulación, conserva `SMARTCAMPUS_MODE=mock`; el botón de consulta institucional quedará deshabilitado.

La identificación por patente completa permanece desactivada por defecto. Para que una patente completa se compare con vehículos CampusMove, cambia deliberadamente `SMARTCAMPUS_FULL_PLATE_IDENTITY_ENABLED=true` en el `.env` local, solo bajo el acuerdo institucional aplicable. Se normaliza el formato y se usa coincidencia exacta; nunca se usan prefijos, tolerancias ni coincidencias aproximadas. Las patentes enmascaradas o nulas nunca identifican personas.

## Flujo de consulta manual

1. ADMIN configura `SMARTCAMPUS_MODE=readonly` y la clave fuera del repositorio; reinicia el backend.
2. En **Cámaras e integraciones**, selecciona recinto y punto, escribe el nombre exacto de cámara de la API y opcionalmente el intervalo. Se permite hasta siete días; ambos campos temporales deben estar vacíos o completados.
3. Asigna la cámara al acceso físico que observa y mapea el sentido confirmado para esa cámara. La configuración no se restringe según el nombre del campus: puede haber una cámara dedicada a entrada y otra, en otro punto, dedicada a salida. Si la relación no está confirmada, déjala como `UNKNOWN`; esos eventos no cambian la estimación.
4. Pulsa **Consultar y guardar lecturas**. Esta acción realiza una única consulta HTTPS a `/estacionamientos`, persiste eventos normalizados y recalcula la estimación. Los conteos de cámaras no mapeadas e inválidos se muestran sin revelar placas en el aviso.

### Descubrimiento supervisado del sentido de las cámaras

La pantalla **Cámaras e integraciones → Asignar entrada o salida a cada cámara** muestra conteos independientes por cámara: lecturas totales, patentes completas, sentido acercándose, alejándose y desconocido. Una cámara puede aportar evidencia aunque no haya pareja de patente en otra cámara. ADMIN puede consultar dos cámaras para analizarlas conjuntamente, pero las coincidencias quedan como una referencia opcional para explorar recorridos entre accesos separados; no son una condición para registrar entradas/salidas y no prueban el paso físico. La consulta manual guarda solo las cámaras seleccionadas y vinculadas; se mantiene la espera recomendada por la UCT.

El análisis toma hasta 30 días de observaciones ya guardadas. Agrupa en memoria las patentes completas normalizadas, reduce lecturas consecutivas repetidas de la misma cámara y puede contar coincidencias entre cámaras separadas por hasta 24 horas. Devuelve conteos por sentido incluso para lecturas parciales o nulas, además de coincidencias temporales opcionales; nunca devuelve la patente usada para emparejar. Patentes parciales, nulas e inválidas no participan en las coincidencias entre cámaras y eventos `SMART_CAMPUS_MOCK` quedan excluidos. No se requiere habilitar asociación de patentes con cuentas o vehículos.

La sugerencia requiere al menos cinco secuencias emparejadas y que una cámara aparezca primero (o después) en al menos el 80 % de ellas. La confianza sube a media desde diez secuencias y alta desde veinte con al menos 90 % de consistencia. Son umbrales heurísticos del módulo, no métricas de calidad definidas por la UCT.

El orden de dos lecturas no determina si una cámara es entrada o salida: pueden ser accesos físicamente separados y el mismo vehículo puede aparecer horas después en la otra cámara. ADMIN asigna cada cámara según su ubicación y operación confirmadas. Las coincidencias temporales no guardan ni aplican automáticamente sentidos; tampoco accionan barreras ni confirman el cruce.

Endpoint de consulta agregada (ADMIN): `GET /api/v1/integrations/smartcampus/direction-discovery?parking_lot_id={id}&camera_a=...&camera_b=...&desde=YYYY-MM-DD&hasta=YYYY-MM-DD&max_gap_minutes=2`. El intervalo acepta 1–1440 minutos; también admite `days` (1–30) cuando no se indica un rango explícito. La vista de comparación aplica el máximo de siete días de una consulta institucional.

La ruta administrativa es `POST /api/v1/integrations/smartcampus/sync`. El estado está en `GET /api/v1/integrations/smartcampus/status`; el catálogo se puede consultar con `GET /puntos` desde el adaptador preparado (la UI no presupone su forma). La consulta de eventos persistidos y la estimación se mantienen en sus endpoints existentes. Estas operaciones requieren ADMIN; MANAGER puede consultar operaciones de sus recintos asignados, con patentes completas enmascaradas en la lista de observaciones.

## Privacidad, identidad y estimación

| Dato | Tratamiento |
|---|---|
| Patente completa | Se guarda como evento institucional confidencial. Si la opción local está habilitada, se normaliza y asocia únicamente por igualdad exacta con un vehículo registrado; se evalúan las reglas existentes como dato de decisión, no se abre barrera ni se crea sesión. |
| Patente enmascarada | Se conserva tal cual para estadísticas; no se reconstruye ni asocia con usuarios, vehículos o reservas. |
| Patente nula | Se registra como lectura no disponible y puede contar como observación direccional si el sentido está mapeado. |
| Foto/propietario | La API no los entrega y CampusMove no los solicita. |

Los eventos observados sirven para estimar ocupación, no constituyen sensores ni confirmación de paso físico. Las salidas solo se descuentan si la orientación de la cámara está confirmada y la API entrega el evento correspondiente; en campus sin detección de salida, la ocupación puede requerir conciliación manual con motivo y auditoría. No se inventan historiales.

Las lecturas institucionales completas se limitan a ADMIN en el panel de integración; los MANAGER reciben la patente completa enmascarada en la lista. La clave y las respuestas brutas no se escriben en logs ni en auditorías. Los eventos almacenados contienen la observación necesaria para operación y auditoría: limita acceso a PostgreSQL, protege respaldos y elimina los datos institucionales cuando termine la necesidad del trabajo, de acuerdo con la política/ acuerdo de la UCT.

## Artemis permanece separado

`HikCentralAdapter` y su mapeo Artemis siguen disponibles como una integración independiente. No se deducen operaciones Smart Campus desde el catálogo Artemis, y esta API no habilita funciones físicas. Ninguno de los adaptadores implementa comandos de apertura/cierre.

## Pendientes de validación institucional

- La clave temporal válida debe agregarse al `.env` local por su titular y probarse en una consulta supervisada; nunca se comparte con el repositorio.
- Confirmar política de renovación, expiración y revocación de la clave, certificados/ambiente y retención autorizada.
- Confirmar nombres exactos de cámaras, puntos, valores de `sentido`, cobertura de salidas y su correspondencia con recintos CampusMove.
- Confirmar las reglas operativas para tratar una coincidencia exacta de patente. La autorización de lectura no autoriza control físico.
- Verificar con la UCT la eliminación de observaciones y respaldos al terminar el periodo autorizado.

La clave no aparece en el adjunto compartido, así que el adaptador queda implementado pero sin conexión verificada hasta configurarla. No se atribuye a cámaras UCT ninguna probabilidad de lectura ni nivel de rendimiento.
