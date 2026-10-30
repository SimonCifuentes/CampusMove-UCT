"use client";
import { useEffect, useMemo, useRef, useState } from "react";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { ArrowDownToLine, ArrowRight, ArrowUpFromLine, Bike, CalendarDays, Camera, CarFront, Check, CircleAlert, Fence, QrCode } from "lucide-react";
import { z } from "zod";
import { AutonomousLane, type LaneRun } from "../autonomous-lane";
import { api, campusSchema, dateTime, eventSchema, listSchema, lotSchema, occupancySchema, pointSchema, sessionSchema } from "@/lib/api";
import { Empty, ErrorBox, Field, Heading, Loading, Modal, Panel, Status, useNotice } from "../ui";

type AccessEvent = z.infer<typeof eventSchema>;
type LotSummary = { parking_lot_id: number; upcoming_reservations: number; window_minutes: number };
const summarySchema = z.object({ parking_lot_id: z.number(), upcoming_reservations: z.number(), window_minutes: z.number() });
const guardAssignmentsSchema = listSchema(z.object({ parking_lot_id: z.number(), can_approve_exceptions: z.boolean() }));
const guardFlowSchema = z.object({
  status: z.enum(["IDLE", "RUNNING", "PAUSED"]),
  run: z.object({ id: z.number(), scenario_name: z.string(), parking_lot_id: z.number(),
    lot_kind: z.string().nullable().optional(),
    occupancy: z.object({ known: z.number(), capacity: z.number(), available: z.number(), world_inside: z.number(), unobserved_difference: z.number() }),
    actors: z.array(z.object({ id: z.number(), ordinal: z.number(), type: z.string(), plate: z.string().nullable(), credential_identifier: z.string().nullable(), world_state: z.string(), inside_after_exit_rejection: z.boolean().optional() })),
    counters: z.object({ arriving: z.number(), entry_pending: z.number(), inside: z.number(), exit_pending: z.number() }),
    points: z.array(z.object({ id: z.number(), name: z.string(), direction: z.string(), is_active: z.boolean(), operational_status: z.string(), barrier_state: z.string() })),
    cameras: z.array(z.object({ id: z.number(), name: z.string(), direction: z.string(), connection: z.string() })),
    barriers: z.array(z.object({ access_point_id: z.number(), state: z.string(), mode: z.string() })),
    events: z.array(z.object({ id: z.number(), direction: z.string(), plate: z.string().nullable(), decision: z.string(), passage_confirmed_at: z.string().nullable(), observed_at: z.string() }))
  }).nullable()
});
const reasonLabels: Record<string, string> = {
  OPEN_POLICY: "Acceso permitido por política abierta", REGISTERED_AUTHORIZED: "Vehículo autorizado", GUARD_APPROVED: "Aprobado por guardia",
  MIXED_REGISTERED: "Vehículo registrado en recinto mixto", MIXED_VISITOR: "Visitante permitido en recinto mixto",
  GUARD_REVIEW_REQUIRED: "Requiere revisión de guardia", REGISTERED_REQUIRED: "Se requiere un vehículo registrado",
  EXPLICIT_PERMISSION_REQUIRED: "Se requiere permiso explícito", NOT_AUTHORIZED: "Sin autorización", FULL: "Recinto sin cupos disponibles",
  VISITORS_DISABLED: "El recinto no admite visitantes", INACTIVE_OR_CLOSED: "Recinto cerrado o inactivo", OUTSIDE_SCHEDULE: "Fuera del horario de atención",
  INVALID_CONFIGURATION: "Configuración del recinto pendiente de revisión", GUARD_APPROVAL_REQUIRED: "Pendiente de aprobación de guardia",
};

function reasonLabel(reason: string | null) { return reason ? reasonLabels[reason] || reason.replaceAll("_", " ").toLowerCase() : "Sin detalle adicional"; }

export function GuardPage() {
  const client = useQueryClient(); const { notify, notice } = useNotice();
  const [lotId, setLotId] = useState(""); const [decision, setDecision] = useState<{ id: number; type: "approve" | "reject" } | null>(null);
  const [reason, setReason] = useState(""); const [manualSession, setManualSession] = useState(""); const [manualPoint, setManualPoint] = useState(""); const [manualReason, setManualReason] = useState("");
  const [entryPlate, setEntryPlate] = useState(""); const [entryEvent, setEntryEvent] = useState<AccessEvent | null>(null);
  const [plate, setPlate] = useState(""); const [classification, setClassification] = useState(""); const [busy, setBusy] = useState(false);
  const [incidentDescription, setIncidentDescription] = useState(""); const [incidentSession, setIncidentSession] = useState("");
  const [qrToken, setQrToken] = useState("");
  const [qrEvent, setQrEvent] = useState<AccessEvent | null>(null);
  const [cameraActive, setCameraActive] = useState(false); const [cameraError, setCameraError] = useState(""); const [cameraStatus, setCameraStatus] = useState("");
  const videoRef = useRef<HTMLVideoElement>(null); const scannerRef = useRef<{ stop: () => void } | null>(null); const mediaStreamRef = useRef<MediaStream | null>(null);
  const lots = useQuery({ queryKey: ["lots"], queryFn: () => api("parking-lots", { schema: listSchema(lotSchema) }) });
  const campuses = useQuery({ queryKey: ["guard-campuses"], queryFn: () => api("campuses", { schema: listSchema(campusSchema) }) });
  const guardAssignments = useQuery({ queryKey: ["guard-my-assignments"], queryFn: () => api("guard/my-assignments", { schema: guardAssignmentsSchema }) });
  const selectedLotId = lotId || String(lots.data?.[0]?.id ?? "");
  const selectedLot = lots.data?.find((lot) => lot.id === Number(selectedLotId));
  const canApproveForLot = (id: number) => Boolean(guardAssignments.data?.find((item) => item.parking_lot_id === id)?.can_approve_exceptions);
  const policyLabel: Record<string, string> = { OPEN: "Acceso abierto", REGISTERED: "Solo recursos registrados", MIXED: "Registrados y visitantes según reglas", GUARDED: "Revisión de guardia según permisos" };
  useEffect(() => {
    if (!lots.data) return;
    for (const lot of lots.data) {
      const id = String(lot.id);
      void client.prefetchQuery({
        queryKey: ["points", id],
        queryFn: () => api(`parking-lots/${id}/access-points`, { schema: listSchema(pointSchema) }),
        staleTime: 30_000,
      });
    }
  }, [client, lots.data]);
  const pending = useQuery({ queryKey: ["guard-requests"], queryFn: () => api("guard/access-requests", { schema: listSchema(eventSchema) }), refetchInterval: 20_000 });
  const events = useQuery({ queryKey: ["sim-events", selectedLotId], enabled: !!selectedLotId, queryFn: () => api(`simulator/events?parking_lot_id=${selectedLotId}&limit=12`, { schema: listSchema(eventSchema) }), refetchInterval: 20_000 });
  const occupancy = useQuery({ queryKey: ["occupancy", selectedLotId], enabled: !!selectedLotId, queryFn: () => api(`parking-lots/${selectedLotId}/occupancy`, { schema: occupancySchema }), refetchInterval: 20_000 });
  const sessions = useQuery({ queryKey: ["sessions", selectedLotId], enabled: !!selectedLotId, queryFn: () => api(`parking-lots/${selectedLotId}/sessions?limit=100`, { schema: listSchema(sessionSchema) }), refetchInterval: 20_000 });
  const simulationFlow = useQuery({ queryKey: ["guard-simulation-flow", selectedLotId], enabled: !!selectedLotId, queryFn: () => api(`guard/parking-lots/${selectedLotId}/simulation`, { schema: guardFlowSchema }), refetchInterval: (query) => query.state.data?.status === "RUNNING" ? 1500 : query.state.data?.status === "PAUSED" ? 8000 : 30_000, retry: 1, retryDelay: 500 });
  const points = useQuery({ queryKey: ["points", selectedLotId], enabled: !!selectedLotId, queryFn: () => api(`parking-lots/${selectedLotId}/access-points`, { schema: listSchema(pointSchema) }), staleTime: 30_000, retry: 1, retryDelay: 500 });
  const summary = useQuery({ queryKey: ["guard-lot-summary", selectedLotId], enabled: !!selectedLotId, queryFn: () => api<LotSummary>(`guard/parking-lots/${selectedLotId}/summary`, { schema: summarySchema }), refetchInterval: 30000 });
  const entryPoints = useMemo(() => points.data?.filter((point) => point.is_active && point.operational_status === "ACTIVE" && ["ENTRY", "BIDIRECTIONAL"].includes(point.direction)) || [], [points.data]);
  const exitPoints = useMemo(() => points.data?.filter((point) => point.is_active && point.operational_status === "ACTIVE" && ["EXIT", "BIDIRECTIONAL"].includes(point.direction)) || [], [points.data]);
  const qrPoints = useMemo(() => points.data?.filter((point) => point.is_active && point.operational_status === "ACTIVE" && ["ENTRY", "EXIT", "BIDIRECTIONAL"].includes(point.direction)) || [], [points.data]);
  const entryPoint = entryPoints[0];
  const barrierLabel = entryPoint?.barrier_state === "OPEN" ? "Abierta" : entryPoint?.barrier_state === "ERROR" ? "Con falla" : entryPoint ? "Cerrada" : "Sin punto";
  const entryEnabled = Boolean(selectedLot?.is_active && selectedLot.operational_status === "OPEN" && entryPoint);
  const entryUnavailableReason = !selectedLot?.is_active ? "El recinto está inactivo." : selectedLot?.operational_status !== "OPEN" ? "El recinto está cerrado o en mantenimiento." : points.isPending ? "Cargando la configuración del acceso…" : points.isError ? "No se pudo consultar la configuración del acceso." : !entryPoint ? "No hay un punto de entrada activo configurado." : "";
  const adminSetupRequired = points.isSuccess && Boolean(selectedLot?.is_active && selectedLot.operational_status === "OPEN" && !entryPoint);
  const bikeLot = lots.data?.find((lot) => lot.kind === "BICYCLE");
  const bikeOccupancy = useQuery({ queryKey: ["guard-bike-occupancy", bikeLot?.id], enabled: !!bikeLot, queryFn: () => api(`parking-lots/${bikeLot!.id}/occupancy`, { schema: occupancySchema }), refetchInterval: 30_000 });

  async function refresh() {
    await Promise.all([
      client.invalidateQueries({ queryKey: ["guard-requests"] }), client.invalidateQueries({ queryKey: ["sim-events", selectedLotId] }),
      client.invalidateQueries({ queryKey: ["sessions", selectedLotId] }), client.invalidateQueries({ queryKey: ["occupancy", selectedLotId] }),
      client.invalidateQueries({ queryKey: ["guard-lot-summary", selectedLotId] }),
    ]);
  }
  async function registerEntry() {
    if (!selectedLotId || !entryPoint || entryPlate.trim().length < 4) return;
    setBusy(true);
    try {
      const result = await api("simulator/lpr-events", { method: "POST", body: {
        external_event_id: `GUARD-PANEL-${crypto.randomUUID()}`, parking_lot_id: Number(selectedLotId),
        access_point_id: entryPoint.id, direction: "ENTRY", observed_plate: entryPlate.trim(), confidence: 95, scenario: "NORMAL",
      }, schema: eventSchema });
      setEntryEvent(result); setEntryPlate("");
      notify(result.decision === "ALLOW" ? "Acceso autorizado. Confirma el paso simulado para actualizar la ocupación." : `Resultado: ${reasonLabel(result.reason)}`);
      await refresh();
    } catch (cause) { notify(cause instanceof Error ? cause.message : "No se pudo registrar la lectura de entrada.", true); }
    finally { setBusy(false); }
  }
  async function confirmEntry() {
    if (!entryEvent) return;
    setBusy(true);
    try {
      await api(`simulator/events/${entryEvent.id}/confirm-passage`, { method: "POST" });
      setEntryEvent(null); notify("Paso simulado confirmado. La ocupación ya fue actualizada."); await refresh();
    } catch (cause) { notify(cause instanceof Error ? cause.message : "No se pudo confirmar el paso.", true); }
    finally { setBusy(false); }
  }
  async function scanBicycleQr() {
    if (qrPoints.length === 0) { notify("Este bicicletero no tiene un punto de acceso activo.", true); return; }
    setBusy(true);
    try {
      const response = await api("guard/bicycle-qr/read", { method: "POST", body: {
        qr_token: qrToken.trim(), external_event_id: `GUARD-QR-${crypto.randomUUID()}`,
        parking_lot_id: Number(selectedLotId),
      }, schema: eventSchema });
      setQrToken(""); setQrEvent(response); await refresh();
      notify(response.decision === "ALLOW" ? "QR autorizado. Confirma el paso para actualizar la ocupación." : `Resultado: ${reasonLabel(response.reason)}`);
    } catch (cause) { notify(cause instanceof Error ? cause.message : "No se pudo leer el QR.", true); }
    finally { setBusy(false); }
  }
  async function confirmQrPassage() {
    if (!qrEvent) return;
    setBusy(true);
    try {
      await api(`simulator/events/${qrEvent.id}/confirm-passage`, { method: "POST" });
      const movement = qrEvent.direction === "ENTRY" ? "ingreso" : "salida";
      setQrEvent(null); await refresh(); notify(`Paso de ${movement} confirmado. La sesión y la ocupación fueron actualizadas.`);
    } catch (cause) { notify(cause instanceof Error ? cause.message : "No se pudo confirmar el paso de la bicicleta.", true); }
    finally { setBusy(false); }
  }
  async function confirmHistoryPassage(event: AccessEvent) {
    setBusy(true);
    try {
      await api(`simulator/events/${event.id}/confirm-passage`, { method: "POST" });
      await refresh();
      notify(`Paso de ${event.direction === "ENTRY" ? "entrada" : "salida"} confirmado. La sesión y la ocupación fueron actualizadas.`);
    } catch (cause) { notify(cause instanceof Error ? cause.message : "No se pudo confirmar el paso.", true); }
    finally { setBusy(false); }
  }
  async function startCamera() {
    setCameraError(""); setCameraStatus("Solicitando permiso para usar la cámara…");
    if (!navigator.mediaDevices?.getUserMedia) { setCameraStatus(""); setCameraError("Edge no expone la cámara en esta página. Comprueba que el acceso esté permitido para localhost:3000."); return; }
    const video = videoRef.current;
    if (!video) { setCameraStatus(""); setCameraError("No se pudo preparar la vista de cámara. Recarga el panel e inténtalo otra vez."); return; }
    setCameraActive(true);
    try {
      const stream = await navigator.mediaDevices.getUserMedia({ audio: false, video: { facingMode: { ideal: "environment" } } });
      mediaStreamRef.current = stream; video.srcObject = stream; await video.play();
      const { BrowserQRCodeReader } = await import("@zxing/browser"); const reader = new BrowserQRCodeReader();
      scannerRef.current = await reader.decodeFromStream(stream, video, (result, error) => {
        if (result) { setQrToken(result.getText()); scannerRef.current?.stop(); scannerRef.current = null; mediaStreamRef.current?.getTracks().forEach((track) => track.stop()); mediaStreamRef.current = null; video.srcObject = null; setCameraActive(false); setCameraStatus(""); }
        else if (error && error.name !== "NotFoundException") setCameraError("No se pudo leer el QR. Revisa los permisos de cámara o ingresa el token manualmente.");
      });
      setCameraStatus("Cámara activa. Enfoca el código QR dentro de la vista.");
    } catch (cause) {
      scannerRef.current?.stop(); scannerRef.current = null; mediaStreamRef.current?.getTracks().forEach((track) => track.stop()); mediaStreamRef.current = null; video.srcObject = null; setCameraActive(false); setCameraStatus("");
      const name = cause instanceof DOMException ? cause.name : "";
      setCameraError(name === "NotAllowedError" ? "Edge bloqueó el permiso de cámara. En la barra de direcciones abre los permisos del sitio, permite Cámara para localhost y vuelve a intentarlo." : name === "NotFoundError" ? "No se detectó una cámara. Conecta la cámara USB y vuelve a intentarlo." : name === "NotReadableError" ? "La cámara está ocupada o bloqueada por otra aplicación. Cierra Cámara, Teams o Zoom y vuelve a intentarlo." : "No fue posible iniciar la cámara. Revisa el permiso del sitio y que la cámara esté disponible.");
    }
  }
  function stopCamera() { scannerRef.current?.stop(); scannerRef.current = null; mediaStreamRef.current?.getTracks().forEach((track) => track.stop()); mediaStreamRef.current = null; if (videoRef.current) videoRef.current.srcObject = null; setCameraActive(false); setCameraStatus(""); }
  useEffect(() => () => { scannerRef.current?.stop(); mediaStreamRef.current?.getTracks().forEach((track) => track.stop()); }, []);
  async function decide() {
    if (!decision) return; setBusy(true);
    try { const updated = await api(`guard/access-requests/${decision.id}/${decision.type}`, { method: "POST", body: { reason }, schema: eventSchema }); if (entryEvent?.id === updated.id) setEntryEvent(updated); setDecision(null); setReason(""); await refresh(); notify("Decisión de guardia registrada."); }
    catch (cause) { notify(cause instanceof Error ? cause.message : "No se pudo registrar la decisión.", true); }
    finally { setBusy(false); }
  }
  async function manualExit() {
    setBusy(true);
    try { const event = await api("simulator/manual-exits", { method: "POST", body: { parking_session_id: Number(manualSession), access_point_id: Number(manualPoint), reason: manualReason }, schema: eventSchema });
      setManualReason(""); await refresh(); notify(`Orden de salida #${event.id} creada. Confirma el paso simulado desde Simulador de acceso.`);
    } catch (cause) { notify(cause instanceof Error ? cause.message : "No se pudo crear la salida manual.", true); }
    finally { setBusy(false); }
  }
  async function lookup() {
    try { const item = await api<{ status: string }>(`guard/parking-lots/${selectedLotId}/plates/${encodeURIComponent(plate)}/classification`); setClassification(item.status); }
    catch (cause) { notify(cause instanceof Error ? cause.message : "No se pudo consultar.", true); }
  }
  async function reportIncident() {
    if (!selectedLotId || incidentDescription.trim().length < 3) return;
    setBusy(true);
    try { const result = await api<{ id: number }>(`guard/parking-lots/${selectedLotId}/incidents`, { method: "POST", body: { description: incidentDescription.trim(), parking_session_id: incidentSession ? Number(incidentSession) : null } });
      setIncidentDescription(""); setIncidentSession(""); notify(`Incidencia #${result.id} registrada.`);
    } catch (cause) { notify(cause instanceof Error ? cause.message : "No se pudo registrar la incidencia.", true); }
    finally { setBusy(false); }
  }

  if (lots.isPending) return <Loading/>;
  if (lots.error) return <ErrorBox error={lots.error}/>;
  const visiblePending = pending.data?.filter((item) => !selectedLotId || item.parking_lot_id === Number(selectedLotId)) || [];
  const canApproveSelected = Boolean(selectedLot && canApproveForLot(selectedLot.id));
  const campusName = campuses.data?.find((campus) => campus.id === selectedLot?.campus_id)?.name;
  return <div className="stack guard-dashboard">
    <Heading kicker="OPERACIÓN DEL RECINTO" title="Panel de guardia" description={`${campusName || "Campus asignado"} · ${selectedLot?.name || "Selecciona un recinto"}`} actions={<Field label="Recinto asignado"><select value={selectedLotId} onChange={(event) => { setLotId(event.target.value); setEntryEvent(null); setClassification(""); }}><option value="">Selecciona recinto</option>{lots.data?.map((lot) => <option key={lot.id} value={lot.id}>{lot.name}</option>)}</select></Field>}/>
    <div className={`guard-entry-banner ${entryEnabled ? "is-ready" : "is-paused"}`}><span className="guard-banner-icon">{entryEnabled ? <Check size={18}/> : <CircleAlert size={18}/>}</span><div><strong>{entryEnabled ? "Ingreso habilitado" : "Ingreso no disponible"}</strong><span>{entryEnabled ? selectedLot?.kind === "BICYCLE" ? "El acceso está listo para validar credenciales QR." : "El acceso simulado está listo para evaluar vehículos." : entryUnavailableReason}</span></div><span className="guard-campus-tag">{campusName || "Campus"} · {selectedLot?.name || "Recinto"}</span></div>
    {selectedLot && <div className="guard-policy-strip"><span><strong>Política activa:</strong> {policyLabel[selectedLot.access_policy] || selectedLot.access_policy}</span><span>{selectedLot.visitors_enabled ? "Visitantes externos permitidos según las reglas del recinto" : "Ingreso de visitantes desactivado"}</span><small>Se aplica automáticamente al evaluar cada acceso; solo ADMIN puede modificarla.</small></div>}
    <nav className="guard-quick-nav" aria-label="Accesos rápidos del guardia">{[
      ["#guard-occupancy", "Ocupación"], ["#guard-simulation", "Flujo simulado"], ["#guard-requests", "Solicitudes"],
      ...(selectedLot?.kind === "BICYCLE" ? [["#guard-bicycle-qr", "Lector QR"]] : [["#guard-plate", "Consultar patente"], ["#guard-exit", "Salida manual"]]),
      ["#guard-incidents", "Incidencias"], ["#guard-history", "Historial"],
    ].map(([href, label]) => <a key={href} href={href}>{label}</a>)}</nav>

    <div id="guard-occupancy" className="grid-four guard-kpis">
      <div className="panel metric"><span className="metric-icon">{selectedLot?.kind === "BICYCLE" ? <Bike size={21}/> : <CarFront size={21}/>}</span><span className="metric-label">{selectedLot?.kind === "BICYCLE" ? "Bicicletas dentro" : "Vehículos dentro"}</span><div className="metric-value">{occupancy.data?.effective ?? "—"}<small> / {occupancy.data?.capacity ?? "—"}</small></div><div className="metric-footer">Ocupación registrada y observada</div></div>
      <div className="panel metric"><span className="metric-icon"><Fence size={21}/></span><span className="metric-label">Cupos disponibles</span><div className="metric-value">{occupancy.data?.unreserved_capacity ?? "—"}</div><div className="metric-footer">Protege los cupos reservados</div></div>
      <div className="panel metric"><span className="metric-icon"><CalendarDays size={21}/></span><span className="metric-label">Reservas próximas</span><div className="metric-value">{summary.data?.upcoming_reservations ?? "—"}</div><div className="metric-footer">Durante las próximas 2 horas</div></div>
      <div className="panel metric"><span className="metric-icon">{selectedLot?.kind === "BICYCLE" ? <QrCode size={21}/> : <Fence size={21}/>}</span><span className="metric-label">{selectedLot?.kind === "BICYCLE" ? "Validación QR" : "Barrera simulada"}</span><div className="metric-value guard-barrier-state">{selectedLot?.kind === "BICYCLE" ? entryEnabled ? "Disponible" : "Inactiva" : barrierLabel}</div><div className="metric-footer">{selectedLot?.kind === "BICYCLE" ? "Lector de acceso virtual" : "No controla dispositivos reales"}</div></div>
    </div>

    <div className="guard-main-grid">
      <Panel title="Lecturas de acceso recientes" subtitle="Actividad registrada por el simulador de acceso" action={<a className="guard-text-link" href="#guard-history">Ver historial <ArrowRight size={13}/></a>}>
        {events.isPending ? <Loading/> : events.error ? <ErrorBox error={events.error}/> : events.data?.length ? <div className="guard-live-list">{events.data.slice(0, 4).map((item) => <article className="guard-live-row" key={item.id}><span className="guard-live-icon"><CarFront size={17}/></span><time>{dateTime(item.observed_at)}</time><strong>{item.normalized_plate || item.observed_plate || "Sin lectura"}</strong><span className="guard-live-point">{points.data?.find((point) => point.id === item.access_point_id)?.name || "Punto de acceso"}<small>{item.direction === "ENTRY" ? "Entrada" : item.direction === "EXIT" ? "Salida" : "Sin determinar"}</small></span><Status value={item.decision}/></article>)}</div> : <Empty title="Aún no hay lecturas" text="Cuando el simulador registre un evento, aparecerá aquí."/>}
      </Panel>
      <Panel title="Control de acceso" subtitle={selectedLot?.kind === "BICYCLE" ? "Valida la credencial QR de la bicicleta" : "Registra una lectura de patente y revisa la decisión del sistema"}>
        <div className="guard-control-summary"><span>Disponibilidad actual</span><strong>{occupancy.data?.unreserved_capacity ?? "—"}</strong><small>cupos de {occupancy.data?.capacity ?? "—"}</small></div>
        {!entryEnabled && <div className="info-strip warning-strip">{entryUnavailableReason}{adminSetupRequired ? " Solicita su configuración a Administración." : ""}</div>}
        {selectedLot?.kind === "BICYCLE" ? <div className="guard-bike-control"><span className="guard-bike-icon"><QrCode size={22}/></span><p>Para registrar el acceso de una bicicleta, escanea su QR. Así se valida la credencial sin usar una patente.</p><button className="button button-primary guard-wide-button" onClick={() => document.getElementById("guard-bike-qr")?.scrollIntoView({ behavior: "smooth", block: "center" })}>Ir al lector QR</button></div> : <><Field label="Patente observada"><input value={entryPlate} onChange={(event) => setEntryPlate(event.target.value.toUpperCase())} placeholder="Ej.: AB-CD-12" autoComplete="off"/></Field>
        <button className="button button-primary guard-wide-button" disabled={!entryEnabled || entryPlate.trim().length < 4 || busy} onClick={registerEntry}><ArrowDownToLine size={16}/>{busy ? "Procesando…" : "Registrar lectura de entrada"}</button><small className="muted guard-visitor-note">Los visitantes externos no necesitan cuenta: ingresa la patente y la política del recinto determinará si puede pasar.</small></>}
        {selectedLot?.kind !== "BICYCLE" && <button className="button button-secondary guard-wide-button" onClick={() => document.getElementById("guard-manual-exit")?.scrollIntoView({ behavior: "smooth", block: "center" })}><ArrowUpFromLine size={16}/> Registrar salida manual</button>}
        {entryEvent && <div className="guard-entry-result"><div><span>Resultado de autorización</span><Status value={entryEvent.decision}/></div><p>{reasonLabel(entryEvent.reason)}</p>{entryEvent.decision === "ALLOW" && entryEvent.command_status === "OPENED" && !entryEvent.passage_confirmed_at && <button className="button button-primary button-small" disabled={busy} onClick={confirmEntry}>Confirmar paso simulado</button>}</div>}
        <small className="muted">La autorización y el paso son etapas separadas. La ocupación cambia al confirmar el paso simulado.</small>
      </Panel>
    </div>

    <div className="guard-secondary-grid">
      <Panel id="guard-simulation" title="Flujo de simulación" subtitle="El mismo recorrido en vivo que ve Administración, limitado al recinto asignado" action={simulationFlow.data?.status === "RUNNING" ? <span className="guard-live-pill"><i/> Simulación en curso</span> : <span className="badge badge-neutral">{simulationFlow.data?.status === "PAUSED" ? "En pausa" : "Sin simulación"}</span>}>
        {simulationFlow.isPending ? <div className="guard-sim-idle">Consultando el estado de la simulación…</div> : simulationFlow.isError ? <ErrorBox error={simulationFlow.error}/> : simulationFlow.data?.run ? <div className="guard-sim-flow">
          <div className="guard-sim-meta"><strong>{simulationFlow.data.run.scenario_name}</strong><span>{simulationFlow.data.run.counters.arriving} acercándose</span><span>{simulationFlow.data.run.counters.inside} dentro</span></div>
          <AutonomousLane run={simulationFlow.data.run as LaneRun} status={simulationFlow.data.status}/>
          <div className="guard-sim-foot"><Camera size={13}/> Estado compartido con Administración · solo lectura · sin órdenes físicas</div>
        </div> : <div className="guard-sim-idle"><span className="guard-sim-idle-icon"><Camera size={21}/></span><strong>No hay una simulación activa para este recinto</strong><span>El flujo de vehículos aparecerá aquí cuando se inicie una simulación para {selectedLot?.name || "el recinto seleccionado"}.</span></div>}
      </Panel>
      {bikeLot ? <Panel title={bikeLot.name} subtitle={`Bicicletero · ${campuses.data?.find((campus) => campus.id === bikeLot.campus_id)?.name || "Campus asignado"}`} action={<span className="guard-bike-icon"><Bike size={23}/></span>}><div className="guard-bike-count"><strong>{bikeOccupancy.data?.effective ?? "—"}</strong><span>dentro</span><i>·</i><strong>{bikeOccupancy.data?.unreserved_capacity ?? "—"}</strong><span>disponibles</span></div><p className="muted small">Capacidad total: {bikeOccupancy.data?.capacity ?? bikeLot.capacity} espacios</p><button className="button button-secondary guard-wide-button" onClick={() => { setLotId(String(bikeLot.id)); window.setTimeout(() => document.getElementById("guard-bike-qr")?.scrollIntoView({ behavior: "smooth", block: "center" }), 350); }}><QrCode size={15}/> Cambiar y validar QR</button></Panel> : <Panel title="Bicicleteros asignados" subtitle="No tienes bicicleteros asignados"><Empty title="Sin recintos de bicicletas" text="Cuando Administración te asigne uno, podrás revisar su ocupación y validar QR."/></Panel>}
    </div>

    {selectedLot?.kind === "BICYCLE" && <Panel id="guard-bicycle-qr" title="Lectura QR de bicicleta" subtitle="Un solo lector bidireccional detecta entrada o salida según la sesión activa" className="guard-bike-qr"><div id="guard-bike-qr"><div className="info-strip">Escanea el QR en la misma cámara: si la bicicleta no tiene una sesión abierta, se procesa como entrada; si ya registra una sesión dentro, como salida. El guardia confirma el cruce después de observarlo.</div><div className="form-grid"><div className="full"><Field label="Token QR"><input value={qrToken} onChange={(event) => setQrToken(event.target.value)} placeholder="Pega el token o escanea el código" autoComplete="off"/></Field></div></div>{points.isPending && <p className="muted small" role="status">Cargando punto de acceso…</p>}{points.isError && <div className="info-strip warning-strip" role="alert">No se pudo cargar la configuración del punto QR. Actualiza la pantalla o solicita revisar tu asignación al recinto.</div>}{!points.isPending && !points.isError && qrPoints.length === 0 && <div className="info-strip warning-strip" role="status">Este bicicletero necesita un punto QR activo. Para usar la misma cámara en ambos sentidos, debe estar configurado como bidireccional.</div>}{!points.isPending && qrPoints.length === 1 && qrPoints[0].direction !== "BIDIRECTIONAL" && <div className="info-strip warning-strip" role="status">El punto QR actual admite un solo sentido. Configúralo como bidireccional para automatizar entradas y salidas con la misma cámara.</div>}<div className="form-actions"><button className="button button-secondary" disabled={cameraActive} onClick={startCamera}>{cameraActive ? "Cámara activa" : "Usar cámara para escanear"}</button>{cameraActive && <button className="button button-secondary" onClick={stopCamera}>Detener cámara</button>}</div>{cameraStatus && <p className="muted small" role="status">{cameraStatus}</p>}{cameraError && <p role="alert" className="error-text">{cameraError}</p>}<video ref={videoRef} aria-label="Vista de cámara para escanear código QR" className="qr-camera-preview" muted playsInline style={{ display: cameraActive ? "block" : "none"}}/><div className="form-actions"><button className="button button-primary" disabled={busy || !qrToken.trim() || qrPoints.length === 0 || (qrPoints.length === 1 && qrPoints[0].direction !== "BIDIRECTIONAL") || Boolean(qrEvent && qrEvent.decision === "ALLOW" && !qrEvent.passage_confirmed_at)} onClick={scanBicycleQr}>Validar QR y determinar movimiento</button></div></div></Panel>}    {qrEvent && <Panel title="Resultado de acceso de bicicleta" subtitle="El paso debe confirmarse después de que la bicicleta cruce" className="guard-entry-result"><div><span>Movimiento detectado</span><strong>{qrEvent.direction === "ENTRY" ? "Entrada" : "Salida"}</strong></div><div><span>Resultado de autorización</span><Status value={qrEvent.decision}/></div><p>{reasonLabel(qrEvent.reason)}</p>{qrEvent.decision === "ALLOW" && qrEvent.command_status === "OPENED" && !qrEvent.passage_confirmed_at && <button className="button button-primary button-small" disabled={busy} onClick={confirmQrPassage}>Confirmar paso de {qrEvent.direction === "ENTRY" ? "entrada" : "salida"}</button>}</Panel>}

    <Panel id="guard-requests" title="Solicitudes que requieren revisión" subtitle="Las decisiones requieren permiso del recinto, motivo y quedan auditadas" action={<span className={`badge ${canApproveSelected ? "badge-success" : "badge-neutral"}`}>{guardAssignments.isPending ? "Verificando permiso…" : canApproveSelected ? "Aprobación habilitada" : "Solo consulta"}</span>}>{pending.isPending ? <Loading/> : pending.error ? <ErrorBox error={pending.error}/> : visiblePending.length ? <div className="table-scroll"><table className="data-table"><thead><tr><th>Evento</th><th>Recinto</th><th>Patente</th><th>Hora</th><th>Acción</th></tr></thead><tbody>{visiblePending.map((item) => <tr key={item.id}><td className="strong-cell">#{item.id}</td><td>{lots.data?.find((lot) => lot.id === item.parking_lot_id)?.name || item.parking_lot_id}</td><td>{item.normalized_plate || item.observed_plate || "—"}</td><td>{dateTime(item.observed_at)}</td><td>{guardAssignments.isPending ? "Verificando permiso…" : canApproveForLot(item.parking_lot_id) ? <div className="table-actions"><button className="button button-primary button-small" onClick={() => setDecision({ id: item.id, type: "approve" })}>Aprobar</button><button className="button button-danger button-small" onClick={() => setDecision({ id: item.id, type: "reject" })}>Rechazar</button></div> : <span className="muted small">Requiere permiso de ADMIN</span>}</td></tr>)}</tbody></table></div> : <Empty title="Sin solicitudes pendientes" text="Las solicitudes que necesiten tu revisión aparecerán en esta lista."/>}</Panel>

    <div className="grid-two"><Panel id="guard-plate" title="Consulta de patente" subtitle="Consulta su clasificación sin mostrar datos personales"><div className="select-row"><Field label="Patente"><input value={plate} onChange={(event) => setPlate(event.target.value.toUpperCase())} autoComplete="off"/></Field><button className="button button-secondary" disabled={!selectedLotId || !plate} onClick={lookup}>Consultar</button></div>{classification && <p style={{ marginTop: 15 }}><Status value={classification}/></p>}</Panel>
      <Panel id="guard-exit" title="Salida manual" subtitle="Crea una orden pendiente; el paso se confirma por separado" ><div id="guard-manual-exit" className="form-grid"><Field label="Sesión activa"><select value={manualSession} onChange={(event) => setManualSession(event.target.value)}><option value="">Selecciona sesión</option>{sessions.data?.map((session) => <option key={session.id} value={session.id}>#{session.id} · {session.normalized_plate || "Visitante"}</option>)}</select></Field><Field label="Punto de salida"><select value={manualPoint} onChange={(event) => setManualPoint(event.target.value)}><option value="">Selecciona punto</option>{exitPoints.map((point) => <option key={point.id} value={point.id}>{point.name}</option>)}</select></Field><div className="full"><Field label="Motivo"><input value={manualReason} onChange={(event) => setManualReason(event.target.value)}/></Field></div></div><div className="form-actions"><button className="button button-secondary" disabled={!manualSession || !manualPoint || manualReason.trim().length < 3 || busy} onClick={manualExit}>Crear orden de salida</button></div></Panel></div>

    <Panel id="guard-incidents" title="Registrar incidencia" subtitle="La incidencia queda asociada al recinto y a tu cuenta"><div className="form-grid"><Field label="Sesión relacionada (opcional)"><select value={incidentSession} onChange={(event) => setIncidentSession(event.target.value)} disabled={!selectedLotId}><option value="">Sin sesión asociada</option>{sessions.data?.map((session) => <option key={session.id} value={session.id}>#{session.id} · {session.normalized_plate || "Visitante"}</option>)}</select></Field><div/><div className="full"><Field label="Descripción"><textarea value={incidentDescription} onChange={(event) => setIncidentDescription(event.target.value)} maxLength={2000} placeholder="Describe lo ocurrido"/></Field></div></div><div className="form-actions"><button className="button button-primary" disabled={!selectedLotId || incidentDescription.trim().length < 3 || busy} onClick={reportIncident}>Registrar incidencia</button></div></Panel>

    <Panel id="guard-history-panel" title="Actividad reciente" subtitle="Últimos eventos de acceso de este recinto" action={<span className="badge badge-neutral">Actualización automática</span>}><div id="guard-history">{events.isPending ? <Loading/> : events.error ? <ErrorBox error={events.error}/> : events.data?.length ? <div className="table-scroll"><table className="data-table"><thead><tr><th>Fecha y hora</th><th>Operación</th><th>Patente</th><th>Decisión</th><th>Motivo</th><th>Paso</th><th>Acción</th></tr></thead><tbody>{events.data.map((item) => <tr key={item.id}><td>{dateTime(item.observed_at)}</td><td>{item.direction === "ENTRY" ? "Entrada" : item.direction === "EXIT" ? "Salida" : "Sin determinar"}</td><td className="strong-cell">{item.normalized_plate || item.observed_plate || "Sin lectura"}</td><td><Status value={item.decision}/></td><td>{reasonLabel(item.reason)}</td><td>{item.passage_confirmed_at ? <Status value="CONFIRMED"/> : item.decision === "ALLOW" && item.command_status === "OPENED" ? <Status value="PENDING"/> : item.decision === "PENDING_GUARD" ? <Status value="PENDING_GUARD"/> : <Status value="NOT_EXECUTED"/>}</td><td>{item.decision === "ALLOW" && item.command_status === "OPENED" && !item.passage_confirmed_at ? <button className="button button-secondary button-small" disabled={busy} onClick={() => confirmHistoryPassage(item)}>Confirmar paso</button> : "—"}</td></tr>)}</tbody></table></div> : <Empty title="Sin eventos" text="Los accesos registrados se mostrarán aquí."/>}</div></Panel>
    {decision && <Modal title={decision.type === "approve" ? "Aprobar solicitud" : "Rechazar solicitud"} onClose={() => setDecision(null)}><p className="muted small">La decisión queda auditada y el backend vuelve a validar las reglas de acceso.</p><Field label="Motivo"><textarea value={reason} onChange={(event) => setReason(event.target.value)}/></Field><div className="form-actions"><button className="button button-secondary" onClick={() => setDecision(null)}>Cancelar</button><button className="button button-primary" disabled={reason.trim().length < 3 || busy} onClick={decide}>Guardar decisión</button></div></Modal>}{notice}
  </div>;
}
