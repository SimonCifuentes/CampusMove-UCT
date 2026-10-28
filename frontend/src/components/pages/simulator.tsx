"use client";
import { useState } from "react";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { Activity, ArrowDownToLine, ArrowUpFromLine, Camera, CircleCheck, Pause, Play, RefreshCw, RotateCcw, ShieldAlert, Square, Zap } from "lucide-react";
import { api, campusSchema, dateTime, eventSchema, listSchema, lotSchema, occupancySchema, pointSchema, sessionSchema, type AccessEvent, type User } from "@/lib/api";
import { Empty, ErrorBox, Field, Heading, Loading, Panel, Status, useNotice } from "../ui";
import { z } from "zod";
import { AutonomousLane } from "../autonomous-lane";

const autoActorSchema = z.object({ id: z.number(), ordinal: z.number(), type: z.string(), plate: z.string().nullable(), credential_identifier: z.string().nullable(), world_state: z.string(), next_action_at: z.string(), last_error: z.string().nullable(), last_access_event_id: z.number().nullable() }).passthrough();
const autoEventSchema = z.object({ id: z.number(), external_event_id: z.string().nullable(), direction: z.string(), plate: z.string().nullable(), reading_status: z.string().nullable(), decision: z.string().nullable(), reason: z.string().nullable(), command_status: z.string().nullable(), passage_confirmed_at: z.string().nullable(), observed_at: z.string() }).passthrough();
const autoRunSchema = z.object({ id: z.number(), run_key: z.string(), scenario: z.string(), scenario_name: z.string(), seed: z.number(), speed_percent: z.number(), intensity: z.number(), max_movements: z.number(), tick_count: z.number(), campus_name: z.string().nullable(), parking_lot_id: z.number(), parking_lot_name: z.string().nullable(), lot_kind: z.string().nullable(), occupancy: z.object({ known: z.number(), capacity: z.number(), available: z.number(), world_inside: z.number(), unobserved_difference: z.number() }), counters: z.record(z.string(), z.number()), cameras: z.array(z.object({ id: z.number(), name: z.string(), direction: z.string(), connection: z.string() })), barriers: z.array(z.object({ access_point_id: z.number(), state: z.string(), mode: z.string() })), actors: z.array(autoActorSchema), events: z.array(autoEventSchema), notes: z.string().nullable().optional() }).passthrough();
const autoStateSchema = z.object({ status: z.string(), worker_available: z.boolean(), scenarios: z.array(z.object({ id: z.string(), name: z.string() })), run: autoRunSchema.nullable() }).passthrough();

export function AutonomousPanel({ user }: { user: User }) {
  const client = useQueryClient(); const { notify, notice } = useNotice();
  const [campusId, setCampusId] = useState(""); const [lotId, setLotId] = useState("");
  const [scenario, setScenario] = useState("NORMAL"); const [seed, setSeed] = useState("20261020");
  const [speed, setSpeed] = useState("100"); const [intensity, setIntensity] = useState("3"); const [busy, setBusy] = useState(false);
  const state = useQuery({ queryKey: ["autonomous-simulation"], queryFn: () => api("admin/simulator", { schema: autoStateSchema }), enabled: user.roles.includes("ADMIN"), refetchInterval: 1500, refetchOnWindowFocus: true });
  const campuses = useQuery({ queryKey: ["campuses"], queryFn: () => api("campuses", { schema: listSchema(campusSchema) }) });
  const lots = useQuery({ queryKey: ["lots"], queryFn: () => api("parking-lots", { schema: listSchema(lotSchema) }) });
  const accessPoints = useQuery({ queryKey: ["points", lotId], enabled: !!lotId, queryFn: () => api(`parking-lots/${lotId}/access-points`, { schema: listSchema(pointSchema) }) });
  const hasEntryPoint = accessPoints.data?.some((point) => point.is_active && ["ENTRY", "BIDIRECTIONAL"].includes(point.direction)) ?? false;
  const run = state.data?.run || null;
  const exitPoint = run?.cameras.some((camera) => camera.connection === "MOCK_CONNECTED" && ["EXIT", "BIDIRECTIONAL"].includes(camera.direction)) ?? false;
  const rejectedExitEvents = run?.events.filter((event) => event.direction === "EXIT" && event.decision === "DENY" && !event.passage_confirmed_at) || [];
  const rejectedExitReason = rejectedExitEvents[0]?.reason === "CONFIRMATION_EXPIRED"
    ? "Venció el tiempo para confirmar el paso."
    : rejectedExitEvents[0]?.reason === "NO_ACTIVE_SESSION" || rejectedExitEvents[0]?.reason === "NO_ACTIVE_BICYCLE_SESSION"
      ? "No se encontró una sesión de ingreso activa."
      : rejectedExitEvents[0]?.reason ? `Motivo: ${rejectedExitEvents[0].reason}.` : "";
  async function action(name: string, method: "POST" | "PATCH" = "POST", body?: unknown) {
    if (!run && name !== "start") return;
    if (name === "evacuate" && !window.confirm("¿Iniciar la salida de los vehículos que siguen dentro? Se detendrán las nuevas llegadas y cada salida pasará por la autorización habitual.")) return;
    setBusy(true);
    try {
      const path = name === "start" ? "admin/simulator/start" : `admin/simulator/${run?.id}/${name}`;
      const response = await api<z.infer<typeof autoStateSchema> & { evacuation?: { queued: number; unidentifiable_sessions: number } }>(path, { method, body, schema: autoStateSchema });
      await Promise.all([client.invalidateQueries({ queryKey: ["autonomous-simulation"] }), client.invalidateQueries({ queryKey: ["sim-events"] })]);
      notify(name === "start" ? "Simulación autónoma iniciada." : name === "evacuate" ? `${response.evacuation?.queued ?? 0} salida(s) iniciada(s) por el flujo normal.${response.evacuation?.unidentifiable_sessions ? ` ${response.evacuation.unidentifiable_sessions} sesión(es) requieren revisión.` : ""}` : "Estado de la simulación actualizado.");
    } catch (cause) { notify(cause instanceof Error ? cause.message : "No se pudo actualizar la simulación.", true); }
    finally { setBusy(false); }
  }
  async function changeSpeed() {
    await action("speed", "PATCH", { speed_percent: Number(speed), intensity: Number(intensity) });
  }
  if (!user.roles.includes("ADMIN")) return null;
  return <Panel title="Simulación autónoma" subtitle="Los movimientos los genera el backend y pasan por autorización, barrera MOCK y sesiones reales.">
    {state.isPending ? <Loading/> : state.error ? <ErrorBox error={state.error}/> : <div className="stack">
      <div className="info-strip"><Activity size={17}/> {state.data?.worker_available ? "Worker PostgreSQL disponible · no hay conexión con dispositivos físicos." : "El motor autónomo requiere PostgreSQL; los controles manuales continúan disponibles."}</div>
      {(!run || !["RUNNING", "PAUSED"].includes(run ? state.data?.status || "" : "")) && <div className="form-grid auto-start-form">
        <Field label="Campus"><select value={campusId} onChange={(event) => { setCampusId(event.target.value); setLotId(""); }}><option value="">Selecciona campus</option>{campuses.data?.map((campus) => <option key={campus.id} value={campus.id}>{campus.name}</option>)}</select></Field>
        <Field label="Estacionamiento"><select value={lotId} onChange={(event) => setLotId(event.target.value)}><option value="">Selecciona recinto</option>{lots.data?.filter((lot) => lot.campus_id === Number(campusId) && lot.kind === (scenario === "BICYCLE_HIGH_DEMAND" ? "BICYCLE" : "PARKING")).map((lot) => <option key={lot.id} value={lot.id}>{lot.name}</option>)}</select></Field>
        <Field label="Escenario"><select value={scenario} onChange={(event) => { setScenario(event.target.value); setLotId(""); }}>{state.data?.scenarios.map((item) => <option key={item.id} value={item.id}>{item.name}</option>)}</select></Field>
        <Field label="Semilla reproducible"><input type="number" min="0" max="2000000000" value={seed} onChange={(event) => setSeed(event.target.value)}/></Field>
        <Field label="Velocidad (%)"><input type="number" min="25" max="1000" value={speed} onChange={(event) => setSpeed(event.target.value)}/></Field>
        <Field label="Intensidad"><input type="number" min="1" max="20" value={intensity} onChange={(event) => setIntensity(event.target.value)}/></Field>
        {lotId && !accessPoints.isPending && !hasEntryPoint && <div className="info-strip warning-strip auto-start-warning">Este recinto no tiene un punto de acceso de entrada activo. Ve a <strong>Estacionamientos → Configurar → Puntos de acceso</strong> y agrega uno con dirección Entrada.</div>}
        <button className="button button-primary" disabled={!lotId || busy || !state.data?.worker_available || accessPoints.isPending || !hasEntryPoint} onClick={() => action("start", "POST", { parking_lot_id: Number(lotId), scenario, seed: Number(seed), speed_percent: Number(speed), intensity: Number(intensity), max_movements: 50 })}><Play size={15}/> Iniciar simulación</button>
      </div>}
      {run && <>
        <div className="auto-run-top"><div><span className="metric-label">{run.campus_name} · {run.parking_lot_name}</span><h3>{run.scenario_name}</h3><span className="muted small">Semilla {run.seed} · {run.tick_count} acciones procesadas · {run.speed_percent}% velocidad</span></div><Status value={state.data?.status}/></div>
        {state.data?.status === "ERROR" && run.cameras.length === 0 && <div className="info-strip warning-strip">Esta ejecución terminó porque el recinto no tenía un punto de entrada activo. Configura el acceso en Estacionamientos y comienza una ejecución nueva.</div>}
        <div className="auto-controls">
          {state.data?.status === "RUNNING" && <button className="button button-secondary" disabled={busy} onClick={() => action("pause")}><Pause size={15}/> Pausar</button>}
          {state.data?.status === "PAUSED" && <button className="button button-primary" disabled={busy} onClick={() => action("resume")}><Play size={15}/> Reanudar</button>}
          {Math.max(run.occupancy.world_inside, run.occupancy.known) > 0 && <button className="button button-primary" disabled={busy || !exitPoint} title={!exitPoint ? "Este recinto no tiene un punto de salida activo" : "Detiene nuevas llegadas y procesa las sesiones mediante salidas simuladas"} onClick={() => action("evacuate")}><ArrowUpFromLine size={15}/> Retirar del recinto ({Math.max(run.occupancy.world_inside, run.occupancy.known)})</button>}
          {!["STOPPED", "COMPLETED", "ERROR"].includes(state.data?.status || "") && <button className="button button-secondary" disabled={busy} onClick={() => action("stop")}><Square size={14}/> Detener</button>}
          <button className="button button-secondary" disabled={busy} onClick={() => action("reset")}><RotateCcw size={15}/> Reiniciar escenario</button>
          <label className="auto-speed">Velocidad <input aria-label="Velocidad de ejecución" type="number" min="25" max="1000" value={speed} onChange={(event) => setSpeed(event.target.value)}/> %</label>
          <label className="auto-speed">Intensidad <input aria-label="Intensidad de tráfico" type="number" min="1" max="20" value={intensity} onChange={(event) => setIntensity(event.target.value)}/></label>
          <button className="button button-secondary button-small" disabled={busy || !["RUNNING", "PAUSED"].includes(state.data?.status || "")} onClick={changeSpeed}>Aplicar</button>
        </div>
        <div className="grid-three auto-metrics">
          <div className="panel metric"><span className="metric-label">Llegando</span><div className="metric-value">{run.counters.arriving || 0}</div></div>
          <div className="panel metric"><span className="metric-label">Dentro · mundo</span><div className="metric-value">{run.occupancy.world_inside}</div></div>
          <div className="panel metric"><span className="metric-label">Dentro · observado</span><div className="metric-value">{run.occupancy.known} / {run.occupancy.capacity}</div><div className="metric-footer">{run.occupancy.available} disponibles</div></div>
          <div className="panel metric"><span className="metric-label">Visitantes / rechazados</span><div className="metric-value">{run.counters.visitors || 0} / {run.counters.denied || 0}</div><div className="metric-footer">sin cuentas ficticias</div></div>
        </div>
        {(run.counters.rejected_exits || 0) > 0 && <div className="info-strip warning-strip"><ShieldAlert size={16}/><span><strong>{run.counters.rejected_exits} salida(s) sin paso confirmado.</strong> Esos vehículos siguen dentro. {rejectedExitReason}</span></div>}
        <AutonomousLane run={run} status={state.data?.status || "IDLE"}/>
        {run.occupancy.unobserved_difference > 0 && <div className="info-strip warning-strip">Hay una diferencia de {run.occupancy.unobserved_difference} entre el mundo simulado y la ocupación observada. Sin cámara de salida, CampusMove conserva sus sesiones hasta una conciliación.</div>}
        {run.notes && <div className="info-strip">{run.notes}</div>}
        {run.scenario === "BICYCLE_HIGH_DEMAND" && <div className="info-strip">Identificación de prueba mediante credencial MOCK. No genera ni valida un QR institucional.</div>}
        <div className="table-scroll"><table className="data-table"><thead><tr><th>Hora</th><th>Movimiento</th><th>Patente</th><th>Lectura</th><th>Decisión</th><th>Comando</th><th>Paso</th></tr></thead><tbody>{run.events.slice(0, 12).map((event) => <tr key={event.id}><td>{dateTime(event.observed_at)}</td><td>{event.direction}</td><td className="strong-cell">{event.plate || "—"}</td><td><Status value={event.reading_status}/></td><td><Status value={event.decision}/></td><td><Status value={event.command_status}/></td><td>{event.passage_confirmed_at ? "Confirmado" : "Pendiente"}</td></tr>)}</tbody></table></div>
      </>}
      {!run && <Empty title="Simulación detenida" text="Selecciona un recinto y un escenario para comenzar a generar movimientos automáticamente."/>}
    </div>}{notice}
  </Panel>;
}

export function SimulatorPage({ user }: { user?: User }) {
  const client = useQueryClient(); const { notify, notice } = useNotice();
  const [campusId, setCampusId] = useState(""); const [lotId, setLotId] = useState(""); const [pointId, setPointId] = useState("");
  const [direction, setDirection] = useState<"ENTRY" | "EXIT">("ENTRY"); const [plate, setPlate] = useState("");
  const [scenario, setScenario] = useState("NORMAL"); const [confidence, setConfidence] = useState("");
  const [result, setResult] = useState<AccessEvent | null>(null); const [busy, setBusy] = useState(false);
  const campuses = useQuery({ queryKey: ["campuses"], queryFn: () => api("campuses", { schema: listSchema(campusSchema) }) });
  const lots = useQuery({ queryKey: ["lots"], queryFn: () => api("parking-lots", { schema: listSchema(lotSchema) }) });
  const points = useQuery({ queryKey: ["points", lotId], enabled: !!lotId, queryFn: () => api(`parking-lots/${lotId}/access-points`, { schema: listSchema(pointSchema) }) });
  const occupancy = useQuery({ queryKey: ["occupancy", lotId], enabled: !!lotId, queryFn: () => api(`parking-lots/${lotId}/occupancy`, { schema: occupancySchema }) });
  const sessions = useQuery({ queryKey: ["sessions", lotId], enabled: !!lotId, queryFn: () => api(`parking-lots/${lotId}/sessions`, { schema: listSchema(sessionSchema) }) });
  const events = useQuery({ queryKey: ["sim-events", lotId], enabled: !!lotId, queryFn: () => api(`simulator/events?parking_lot_id=${lotId}&limit=50`, { schema: listSchema(eventSchema) }) });
  async function refresh() { await Promise.all([client.invalidateQueries({ queryKey: ["occupancy", lotId] }), client.invalidateQueries({ queryKey: ["sessions", lotId] }), client.invalidateQueries({ queryKey: ["sim-events", lotId] })]); }
  async function simulate(event: React.FormEvent) {
    event.preventDefault(); setBusy(true); setResult(null);
    try {
      const item = await api("simulator/lpr-events", { method: "POST", body: {
        external_event_id: crypto.randomUUID(), parking_lot_id: Number(lotId), access_point_id: Number(pointId),
        direction, observed_plate: plate || null, confidence: confidence ? Number(confidence) : null,
        scenario,
      }, schema: eventSchema });
      setResult(item); await refresh(); notify(item.decision === "ALLOW" ? "Lectura procesada. Confirma el paso por separado." : `Decisión: ${item.decision || "sin decisión"}.`);
    } catch (cause) { notify(cause instanceof Error ? cause.message : "No se pudo simular la lectura.", true); }
    finally { setBusy(false); }
  }
  async function confirm(item: AccessEvent) {
    setBusy(true);
    try {
      const response = await api<{ event: AccessEvent; occupancy: number }>(`simulator/events/${item.id}/confirm-passage`, { method: "POST" });
      setResult(eventSchema.parse(response.event)); await refresh(); notify(`Paso confirmado. Ocupación actual: ${response.occupancy}.`);
    } catch (cause) { await refresh(); notify(cause instanceof Error ? cause.message : "No se pudo confirmar el paso.", true); }
    finally { setBusy(false); }
  }
  const allowedPoints = points.data?.filter((point) => point.is_active && (point.direction === direction || point.direction === "BIDIRECTIONAL")) || [];
  const chosenPoint = points.data?.find((point) => point.id === Number(pointId));
  if (campuses.isPending || lots.isPending) return <Loading/>;
  if (campuses.error || lots.error) return <ErrorBox error={campuses.error || lots.error}/>;
  return <div className="stack"><Heading kicker="OPERACIÓN · HIKVISION MOCK" title="Simulador de Control de Acceso" description="El servidor decide y persiste cada etapa. La ocupación cambia únicamente al confirmar el paso." actions={<button className="button button-secondary" onClick={refresh} disabled={!lotId}><RefreshCw size={15}/> Actualizar</button>}/>
    {user && <AutonomousPanel user={user}/>}
    <div className="info-strip"><ShieldAlert size={18}/> Modo simulado: ninguna lectura ni orden se envía a cámaras o barreras físicas. Las decisiones provienen del backend.</div>
    <div className="sim-grid"><div className="stack"><Panel title="Nueva lectura LPR" subtitle="Selecciona la infraestructura y genera un evento real en PostgreSQL"><form onSubmit={simulate} className="stack">
      <Field label="Campus"><select required value={campusId} onChange={(event) => { setCampusId(event.target.value); setLotId(""); setPointId(""); setResult(null); }}><option value="">Selecciona campus</option>{campuses.data?.map((campus) => <option key={campus.id} value={campus.id}>{campus.name}</option>)}</select></Field>
      <Field label="Estacionamiento"><select required value={lotId} onChange={(event) => { setLotId(event.target.value); setPointId(""); setResult(null); }}><option value="">Selecciona estacionamiento</option>{lots.data?.filter((lot) => lot.campus_id === Number(campusId) && lot.kind === "PARKING").map((lot) => <option key={lot.id} value={lot.id}>{lot.name}</option>)}</select></Field>
      <Field label="Operación"><select value={direction} onChange={(event) => { setDirection(event.target.value as "ENTRY" | "EXIT"); setPointId(""); }}><option value="ENTRY">Entrada</option><option value="EXIT">Salida</option></select></Field>
      <Field label="Punto de acceso"><select required value={pointId} onChange={(event) => setPointId(event.target.value)}><option value="">Selecciona punto</option>{allowedPoints.map((point) => <option key={point.id} value={point.id}>{point.name} · {point.code}</option>)}</select></Field>
      <Field label="Patente detectada"><input value={plate} onChange={(event) => setPlate(event.target.value)} placeholder="ABCD12" autoComplete="off"/></Field>
      <div className="form-grid"><Field label="Escenario"><select value={scenario} onChange={(event) => setScenario(event.target.value)}><option value="NORMAL">Lectura normal</option><option value="READ_ERROR">Lectura ilegible</option><option value="DISCONNECTED">Cámara desconectada</option><option value="BARRIER_ERROR">Error de barrera</option></select></Field><Field label="Confianza (opcional)"><input type="number" min="0" max="100" value={confidence} onChange={(event) => setConfidence(event.target.value)}/></Field></div>
      <button className="button button-primary" disabled={!lotId || !pointId || busy}><Camera size={16}/>{busy ? "Procesando…" : "Simular lectura LPR"}</button>
    </form></Panel>
    <div className="sim-visual"><div className="small">PUNTO DE ACCESO · {chosenPoint?.name || "SIN SELECCIONAR"}</div><div className="sim-road"><span className="sim-plate">{result?.normalized_plate || plate || "••••••"}</span><span className={`sim-gate ${chosenPoint?.barrier_state === "OPEN" || result?.barrier_state === "OPEN" ? "sim-gate-open" : ""}`}/></div><div className="small">Barrera lógica <strong>{result?.barrier_state || chosenPoint?.barrier_state || "CLOSED"}</strong> · {direction === "ENTRY" ? "Entrada" : "Salida"}</div></div>
    </div><div className="stack"><Panel title="Resultado de la operación" subtitle="Decisión y comando devueltos por la API">
      {result ? <div className="stack"><div className="grid-two"><div className="sim-result"><h3>Decisión</h3><Status value={result.decision}/><p className="muted small">Motivo: {result.reason || "—"}</p></div><div className="sim-result"><h3>Comando de barrera</h3><Status value={result.command_status}/><p className="muted small">Estado: {result.barrier_state || "—"}</p></div></div>
        <div className="sim-result"><div className="kpi-line"><span>Identificación</span><strong>{result.classification || "No disponible"}</strong></div><div className="kpi-line"><span>Patente normalizada</span><strong>{result.normalized_plate || "No identificada"}</strong></div><div className="kpi-line"><span>Lectura</span><Status value={result.reading_status}/></div><div className="kpi-line"><span>Reserva vigente</span><strong>{result.reservation_id ? `#${result.reservation_id}` : "No informada"}</strong></div><div className="kpi-line"><span>ID del evento</span><strong>#{result.id}</strong></div><div className="kpi-line"><span>Paso confirmado</span><strong>{result.passage_confirmed_at ? dateTime(result.passage_confirmed_at) : "Pendiente"}</strong></div></div>
        {result.decision === "ALLOW" && result.command_status === "OPENED" && !result.passage_confirmed_at && <button className="button button-primary" disabled={busy} onClick={() => confirm(result)}><CircleCheck size={16}/> Confirmar paso físico simulado</button>}
        {result.decision === "PENDING_GUARD" && <div className="info-strip warning-strip">Se requiere una decisión del guardia asignado antes de confirmar el paso.</div>}
      </div> : <Empty title="Esperando una lectura" text="Configura un punto y simula una patente para ver la decisión del backend."/>}
    </Panel>
    <div className="grid-three"><div className="panel metric"><span className="metric-label">Ocupación</span><div className="metric-value">{occupancy.data?.effective ?? "—"}</div><div className="metric-footer">de {occupancy.data?.capacity ?? "—"} cupos</div></div><div className="panel metric"><span className="metric-label">Sin reserva</span><div className="metric-value">{occupancy.data?.unreserved_capacity ?? "—"}</div><div className="metric-footer">cupo disponible</div></div><div className="panel metric"><span className="metric-label">Sesiones</span><div className="metric-value">{sessions.data?.length ?? "—"}</div><div className="metric-footer">activas</div></div></div>
    <Panel title="Sesiones activas" subtitle="Ocupación persistida tras confirmación">{sessions.isPending ? <Loading/> : sessions.error ? <ErrorBox error={sessions.error}/> : sessions.data?.length ? <div className="table-scroll"><table className="data-table"><thead><tr><th>Patente</th><th>Tipo</th><th>Ingreso</th><th>Reserva</th></tr></thead><tbody>{sessions.data.map((session) => <tr key={session.id}><td className="strong-cell">{session.normalized_plate || "—"}</td><td><Status value={session.identity_type}/></td><td>{dateTime(session.entered_at)}</td><td>{session.reservation_id || "—"}</td></tr>)}</tbody></table></div> : <Empty title="Sin sesiones activas"/>}</Panel>
    </div></div>
    <Panel title="Historial reciente de eventos" subtitle="Últimos 50 eventos de este recinto" action={<span className="badge badge-info">SIMULADOR</span>}>
      {events.isPending ? <Loading/> : events.error ? <ErrorBox error={events.error}/> : events.data?.length ? <div className="table-scroll"><table className="data-table"><thead><tr><th>Fecha</th><th>Operación</th><th>Patente</th><th>Decisión</th><th>Motivo</th><th>Paso</th><th>Acción</th></tr></thead><tbody>{events.data.map((item) => <tr key={item.id}><td>{dateTime(item.observed_at)}</td><td>{item.direction === "ENTRY" ? <ArrowDownToLine size={16}/> : <ArrowUpFromLine size={16}/>}</td><td className="strong-cell">{item.normalized_plate || "—"}</td><td><Status value={item.decision}/></td><td className="muted">{item.reason || "—"}</td><td>{item.passage_confirmed_at ? <CircleCheck size={16} color="var(--green)"/> : "—"}</td><td>{item.decision === "ALLOW" && item.command_status === "OPENED" && !item.passage_confirmed_at ? <button className="button button-secondary button-small" disabled={busy} onClick={() => confirm(item)}><Zap size={13}/> Confirmar</button> : "—"}</td></tr>)}</tbody></table></div> : <Empty title="Sin eventos" text="Los eventos aparecerán después de simular la primera lectura."/>}
    </Panel>{notice}
  </div>;
}
