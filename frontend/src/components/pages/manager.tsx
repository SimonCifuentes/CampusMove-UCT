"use client";
import { useState } from "react";
import { useQueries, useQuery, useQueryClient } from "@tanstack/react-query";
import { AlertTriangle, Bike, CalendarDays, CarFront, ChevronRight, Clock3, LockKeyhole, Plus, Timer, Trash2 } from "lucide-react";
import { api, dateTime } from "@/lib/api";
import { Empty, ErrorBox, Field, Heading, Loading, Modal, Panel, Status, useNotice } from "../ui";

type Permissions = { can_view_operations: boolean; can_manage_schedule: boolean; can_manage_closures: boolean; can_manage_capacity: boolean; can_view_reports: boolean; can_review_incidents: boolean; can_adjust_occupancy: boolean };
type ManagedLot = { id: number; campus_id: number; name: string; kind: string; capacity: number; reservable_capacity: number; operational_status: string; permissions: Permissions };
type ScheduleWindow = { day_of_week: number; opens_at: string; closes_at: string; spans_next_day: boolean };
type ScheduleData = { timezone: string; weekly: ScheduleWindow[]; exceptions: { date: string; is_closed: boolean; opens_at: string | null; closes_at: string | null; spans_next_day: boolean; reason: string | null }[] };
type Incident = { id: number; description: string; status: string; created_at: string; parking_session_id: number | null };
type Report = { capacity: number; occupancy: number; active_sessions: number; entries_today: number; exits_today: number; reservations_today: number; open_incidents: number };
type SmartCampusEvent = { id: number; parking_lot_id: number; access_point_id: number | null; source: string; direction: string; observed_plate: string | null; reading_status: string | null; observed_at: string; authorization_result: string | null; decision_reason: string | null; plate_information: string | null; association_level: string | null; camera_direction: string | null; occupancy_estimate: { status: string; count_after: number | null; reason: string } | null };
type SmartOccupancyEstimate = { estimated_occupancy: number; capacity: number; confidence: string; baseline_calibrated: boolean; pending_observations: number; inconsistencies: number; warnings: string[]; reconciliations: { id: number; created_at: string; count: number | null; reason: string | null }[] };

const dayNames = ["Lunes", "Martes", "Miércoles", "Jueves", "Viernes", "Sábado", "Domingo"];
const warningLabels: Record<string, string> = {
  BASELINE_UNCALIBRATED: "Línea base sin calibrar",
  "EXIT_NOT_MAPPED; occupancy may increase without observed exits": "Salida sin configurar: la ocupación podría aumentar sin registrar salidas",
  PENDING_OBSERVATIONS_PRESERVE_LAST_ESTIMATE: "Las observaciones pendientes conservan la última estimación",
  "ESTIMATE_ONLY; no physical passage confirmation is provided by the current contract": "Es una estimación; los datos disponibles no confirman el paso físico",
};
const warningLabel = (value: string) => warningLabels[value] || value.replaceAll("_", " ");
const cameraSenseLabels: Record<string, string> = { acercandose: "Acercándose", alejandose: "Alejándose", sentido_sin_configuracion: "Sentido sin configurar" };
const cameraSenseLabel = (value: string | null) => cameraSenseLabels[value || ""] || value || "—";
const minutesFromTime = (value: string) => { const [hours, minutes] = value.slice(0, 5).split(":").map(Number); return hours * 60 + minutes; };

export function ManagerPage() {
  const client = useQueryClient(); const { notify, notice } = useNotice();
  const [lotId, setLotId] = useState<number | null>(null);
  const [closureDate, setClosureDate] = useState(""); const [closureReason, setClosureReason] = useState("");
  const [scheduleEditor, setScheduleEditor] = useState<{ day: number; index: number | null } | null>(null);
  const [scheduleDraft, setScheduleDraft] = useState<ScheduleWindow>({ day_of_week: 0, opens_at: "08:00", closes_at: "20:00", spans_next_day: false });
  const [scheduleSaving, setScheduleSaving] = useState(false);
  const [adjustedCount, setAdjustedCount] = useState(""); const [adjustmentReason, setAdjustmentReason] = useState("");
  const [reconcileSessionId, setReconcileSessionId] = useState(""); const [reconcileReason, setReconcileReason] = useState("");
  const [capacityDrafts, setCapacityDrafts] = useState<Record<number, { capacity: number; reservable: number }>>({});
  const [smartEventsPage, setSmartEventsPage] = useState<{ lotId: number | undefined; page: number }>({ lotId: undefined, page: 1 });
  const lots = useQuery({ queryKey: ["manager-lots"], queryFn: () => api<ManagedLot[]>("manager/parking-lots") });
  const selected = lots.data?.find((lot) => lot.id === lotId) || lots.data?.[0];
  const id = selected?.id;
  const occupancyByLot = useQueries({ queries: (lots.data || []).map((lot) => ({ queryKey: ["manager-occupancy", lot.id], queryFn: () => api<{ capacity: number; effective: number; recorded: number; adjusted_observation: number | null; occupancy_is_estimated: boolean }>(`manager/parking-lots/${lot.id}/occupancy`), refetchInterval: 15_000 })) });
  const scheduleByLot = useQueries({ queries: (lots.data || []).map((lot) => ({ queryKey: ["manager-schedule", lot.id], enabled: !!(lot.permissions.can_view_operations || lot.permissions.can_manage_schedule || lot.permissions.can_manage_closures), queryFn: () => api<ScheduleData>(`manager/parking-lots/${lot.id}/schedules`) })) });
  const incidentsByLot = useQueries({ queries: (lots.data || []).map((lot) => ({ queryKey: ["manager-incidents", lot.id], enabled: lot.permissions.can_review_incidents, queryFn: () => api<Incident[]>(`manager/parking-lots/${lot.id}/incidents?status=OPEN`) })) });
  const occupancy = useQuery({ queryKey: ["manager-occupancy", id], enabled: !!id, queryFn: () => api<{ capacity: number; effective: number; recorded: number; adjusted_observation: number | null; occupancy_is_estimated: boolean }>(`manager/parking-lots/${id}/occupancy`), refetchInterval: 5000 });
  const reconciliation = useQuery({ queryKey: ["manager-reconciliation", id], enabled: !!id && !!selected?.permissions.can_view_operations, queryFn: () => api<{ exit_detection_available: boolean; classification: string; sessions: { id: number; identity_type: string; normalized_plate: string | null; entered_at: string; review_only: boolean }[] }>(`manager/parking-lots/${id}/reconciliation`), refetchInterval: 30_000 });
  const movements = useQuery({ queryKey: ["manager-movements", id], enabled: !!id, queryFn: () => api<{ sessions: { id: number; plate: string | null; identity_type: string; entered_at: string; exited_at: string | null; reservation_id: number | null }[]; events: { id: number; direction: string; plate: string | null; decision: string | null; source: string; observed_at: string; passage_confirmed_at: string | null }[] }>(`manager/parking-lots/${id}/movements`), refetchInterval: 15_000 });
  const smartCampusEvents = useQuery({ queryKey: ["manager-smartcampus-events", id], enabled: !!id && !!selected?.permissions.can_view_operations, queryFn: () => api<SmartCampusEvent[]>(`integrations/smartcampus/events?parking_lot_id=${id}`), refetchInterval: 30_000 });
  const smartCampusOccupancy = useQuery({ queryKey: ["manager-smartcampus-occupancy", id], enabled: !!id && !!selected?.permissions.can_view_operations, queryFn: () => api<SmartOccupancyEstimate>(`integrations/smartcampus/occupancy?parking_lot_id=${id}`), refetchInterval: 30_000 });
  const reservations = useQuery({ queryKey: ["manager-reservations", id], enabled: !!id, queryFn: () => api<Array<{ id: number; user_id: number; starts_at: string; ends_at: string; status: string }>>(`manager/parking-lots/${id}/reservations`), refetchInterval: 20_000 });
  const report = useQuery({ queryKey: ["manager-report", id], enabled: !!id && !!selected?.permissions.can_view_reports, queryFn: () => api<Report>(`manager/parking-lots/${id}/report`), refetchInterval: 30_000 });
  const selectedLotIndex = (lots.data || []).findIndex((lot) => lot.id === id);
  const incidents = selectedLotIndex >= 0 ? incidentsByLot[selectedLotIndex] : undefined;
  const openIncidentCount = incidentsByLot.reduce((total, query) => total + (query.data?.length || 0), 0);
  const reservationPolicy = useQuery({ queryKey: ["reservation-policy"], queryFn: () => api<{ max_future_reservations: number; arrival_grace_minutes: number }>("reservation-policy") });
  const schedule = useQuery({ queryKey: ["manager-schedule", id], enabled: !!id && (!!selected?.permissions.can_manage_schedule || !!selected?.permissions.can_manage_closures), queryFn: () => api<ScheduleData>(`manager/parking-lots/${id}/schedules`) });
  const weekly = id ? schedule.data?.weekly ?? [] : [];
  const smartEvents = smartCampusEvents.data || [];
  const smartEventsPageSize = 5;
  const smartEventsPageCount = Math.max(1, Math.ceil(smartEvents.length / smartEventsPageSize));
  const currentSmartEventsPage = Math.min(smartEventsPage.lotId === id ? smartEventsPage.page : 1, smartEventsPageCount);
  const visibleSmartEvents = smartEvents.slice((currentSmartEventsPage - 1) * smartEventsPageSize, currentSmartEventsPage * smartEventsPageSize);
  const capacityDraft = id ? capacityDrafts[id] ?? { capacity: selected?.capacity ?? 1, reservable: selected?.reservable_capacity ?? 0 } : { capacity: 1, reservable: 0 };
  function scrollToSection(sectionId: string) { document.getElementById(sectionId)?.scrollIntoView({ behavior: "smooth", block: "start" }); }
  function openScheduleEditor(day: number, index: number | null) {
    const existing = index === null ? null : weekly[index];
    setScheduleDraft(existing ? { ...existing } : { day_of_week: day, opens_at: "08:00", closes_at: "20:00", spans_next_day: false });
    setScheduleEditor({ day, index });
  }
  async function saveSchedule() {
    if (!id || !schedule.data || !scheduleEditor) return;
    const nextWeekly = [...weekly];
    if (scheduleEditor.index === null) nextWeekly.push(scheduleDraft);
    else nextWeekly[scheduleEditor.index] = scheduleDraft;
    nextWeekly.sort((a, b) => a.day_of_week - b.day_of_week || a.opens_at.localeCompare(b.opens_at));
    setScheduleSaving(true);
    try {
      await api(`manager/parking-lots/${id}/schedules`, { method: "PUT", body: { weekly: nextWeekly } });
      await client.invalidateQueries({ queryKey: ["manager-schedule", id] });
      setScheduleEditor(null); notify("Horario actualizado para este recinto.");
    } catch (e) { notify(e instanceof Error ? e.message : "No se pudo guardar el horario.", true); }
    finally { setScheduleSaving(false); }
  }
  async function removeScheduleWindow() {
    if (!id || !schedule.data || !scheduleEditor || scheduleEditor.index === null) return;
    const nextWeekly = weekly.filter((_, index) => index !== scheduleEditor.index);
    setScheduleSaving(true);
    try {
      await api(`manager/parking-lots/${id}/schedules`, { method: "PUT", body: { weekly: nextWeekly } });
      await client.invalidateQueries({ queryKey: ["manager-schedule", id] });
      setScheduleEditor(null); notify("Horario eliminado del día seleccionado.");
    } catch (e) { notify(e instanceof Error ? e.message : "No se pudo eliminar el horario.", true); }
    finally { setScheduleSaving(false); }
  }
  async function addClosure() {
    if (!id || !schedule.data || !closureDate) return;
    const exceptions = schedule.data.exceptions.filter((item) => item.date !== closureDate);
    exceptions.push({ date: closureDate, is_closed: true, opens_at: null, closes_at: null, spans_next_day: false, reason: closureReason || "Cierre operativo" });
    try { await api(`manager/parking-lots/${id}/closures`, { method: "PUT", body: exceptions }); await client.invalidateQueries({ queryKey: ["manager-schedule", id] }); setClosureDate(""); setClosureReason(""); notify("Cierre registrado."); }
    catch (e) { notify(e instanceof Error ? e.message : "No se pudo registrar el cierre.", true); }
  }
  async function adjustOccupancy() {
    if (!id) return;
    try { await api(`manager/parking-lots/${id}/occupancy-adjustments`, { method: "POST", body: { count: Number(adjustedCount), reason: adjustmentReason } }); await client.invalidateQueries({ queryKey: ["manager-occupancy", id] }); await client.invalidateQueries({ queryKey: ["manager-report", id] }); setAdjustedCount(""); setAdjustmentReason(""); notify("Ajuste registrado y auditado."); }
    catch (e) { notify(e instanceof Error ? e.message : "No se pudo ajustar la ocupación.", true); }
  }
  async function reconcileExit() {
    if (!id || !reconcileSessionId || reconcileReason.trim().length < 5) return;
    try {
      await api(`manager/parking-lots/${id}/reconciliation/manual-exits`, { method: "POST", body: { parking_session_id: Number(reconcileSessionId), reason: reconcileReason.trim() } });
      await Promise.all([client.invalidateQueries({ queryKey: ["manager-reconciliation", id] }), client.invalidateQueries({ queryKey: ["manager-occupancy", id] }), client.invalidateQueries({ queryKey: ["manager-movements", id] }), client.invalidateQueries({ queryKey: ["manager-report", id] })]);
      setReconcileSessionId(""); setReconcileReason(""); notify("Salida conciliada, ocupación actualizada y acción auditada.");
    } catch (e) { notify(e instanceof Error ? e.message : "No se pudo conciliar la salida.", true); }
  }
  async function saveCapacity() {
    if (!id) return;
    try { await api(`manager/parking-lots/${id}/capacity`, { method: "PATCH", body: { capacity: capacityDraft.capacity, reservable_capacity: capacityDraft.reservable } }); await client.invalidateQueries({ queryKey: ["manager-lots"] }); await client.invalidateQueries({ queryKey: ["manager-occupancy", id] }); notify("Capacidad actualizada."); }
    catch (e) { notify(e instanceof Error ? e.message : "No se pudo actualizar la capacidad.", true); }
  }
  async function resolve(item: Incident) {
    if (!id) return;
    try { await api(`manager/parking-lots/${id}/incidents/${item.id}`, { method: "PATCH", body: { reason: "Revisada por encargado" } }); await client.invalidateQueries({ queryKey: ["manager-incidents", id] }); notify("Incidencia resuelta."); }
    catch (e) { notify(e instanceof Error ? e.message : "No se pudo resolver.", true); }
  }
  if (lots.isPending) return <Loading/>;
  if (lots.error) return <ErrorBox error={lots.error}/>;
  if (!lots.data?.length) return <div className="stack manager-page"><Heading kicker="OPERACIÓN" title="Panel de encargado" description="No tienes estacionamientos asignados con permiso de consulta."/><Empty title="Sin recintos asignados" text="Solicita al administrador que asigne recintos y permisos a tu cuenta."/></div>;
  const perms = selected!.permissions;
  return <div className="stack manager-page"><Heading kicker="OPERACIÓN UCT" title="Panel Encargado" description="Estado de tus estacionamientos y bicicleteros, con accesos rápidos a las tareas diarias." actions={<Field label="Recinto seleccionado"><select value={id} onChange={(e) => setLotId(Number(e.target.value))}>{lots.data.map((lot) => <option key={lot.id} value={lot.id}>{lot.name}</option>)}</select></Field>}/>
    {perms.can_view_operations && <>
      <div className="manager-summary-grid">
        {lots.data.map((lot, index) => {
          const current = occupancyByLot[index]?.data;
          const count = current?.effective ?? null;
          const capacity = current?.capacity ?? lot.capacity;
          const percent = count === null || capacity <= 0 ? null : Math.min(100, Math.round(count / capacity * 100));
          const Icon = lot.kind === "BICYCLE" ? Bike : CarFront;
          return <button className={`manager-summary-card ${id === lot.id ? "manager-summary-selected" : ""}`} key={lot.id} onClick={() => setLotId(lot.id)}>
            <span className="manager-summary-icon"><Icon size={23}/></span><span className="manager-summary-copy"><strong>{lot.name}</strong><b>{percent === null ? "—" : `${percent}%`}</b><small>Ocupación actual</small><span className="manager-progress"><i style={{ width: `${percent ?? 0}%` }}/></span></span>
          </button>;
        })}
        <button className="manager-summary-card manager-incident-card" onClick={() => scrollToSection("manager-incidents")}>
          <span className="manager-summary-icon manager-incident-icon"><AlertTriangle size={23}/></span><span className="manager-summary-copy"><b>{lots.data.some((lot, index) => lot.permissions.can_review_incidents && incidentsByLot[index]?.isPending) ? "—" : openIncidentCount}</b><strong>Incidencias abiertas</strong><small>{openIncidentCount ? "Requieren atención" : "Sin incidencias pendientes"}</small></span>
        </button>
      </div>
      <div className="manager-overview-grid">
        <Panel title="Estacionamientos y bicicleteros" subtitle="Selecciona un recinto para ver su operación y configuración" className="manager-overview-panel">
          <div className="manager-lot-list">{lots.data.map((lot, index) => {
            const current = occupancyByLot[index]?.data;
            const occupancyCount = current?.effective ?? null;
            const capacity = current?.capacity ?? lot.capacity;
            const percent = occupancyCount === null || capacity <= 0 ? null : Math.min(100, Math.round(occupancyCount / capacity * 100));
            const windows = scheduleByLot[index]?.data?.weekly || [];
            const openingTimes = [...new Set(windows.map((window) => window.opens_at.slice(0, 5)))];
            const closingTimes = [...new Set(windows.map((window) => window.closes_at.slice(0, 5)))];
            const hours = openingTimes.length === 1 && closingTimes.length === 1 ? `${openingTimes[0]}–${closingTimes[0]}` : windows.length ? "Horario por día" : "Sin horario configurado";
            const isOpen = lot.operational_status === "OPEN";
            const Icon = lot.kind === "BICYCLE" ? Bike : CarFront;
            return <button key={lot.id} className={`manager-lot-row ${id === lot.id ? "manager-lot-row-selected" : ""}`} onClick={() => setLotId(lot.id)}>
              <span className="manager-lot-icon"><Icon size={22}/></span><span className="manager-lot-main"><strong>{lot.name}</strong><small>Capacidad total <b>{capacity} cupos</b></small><small>Horario <b>{hours}</b></small></span>
              <span className={`manager-open-label ${isOpen ? "" : "manager-closed-label"}`}>{isOpen ? "Abierto" : lot.operational_status === "MAINTENANCE" ? "Mantenimiento" : "Cerrado"}</span>
              <span className="manager-lot-occupancy"><b>{percent === null ? "—" : `${percent}%`}</b><small>{occupancyCount === null ? `de ${capacity}` : `${occupancyCount} / ${capacity}`}</small><span className="manager-progress"><i style={{ width: `${percent ?? 0}%` }}/></span></span>
            </button>;
          })}</div>
        </Panel>
        <Panel title="Reglas y cierres" subtitle="Accesos directos a la configuración del recinto" className="manager-rules-panel">
          <div className="manager-rule-list">
            {perms.can_manage_schedule && <button onClick={() => scrollToSection("manager-schedules")}><span><Clock3 size={21}/></span><span><strong>Horarios de apertura y cierre</strong><small>Configura los horarios por día y recinto</small></span><ChevronRight size={18}/></button>}
            <button onClick={() => scrollToSection("manager-reservation-policy")}><span><CalendarDays size={21}/></span><span><strong>Reservas máximas</strong><small>Máximo {reservationPolicy.data?.max_future_reservations ?? "—"} reservas futuras por usuario</small></span><ChevronRight size={18}/></button>
            {perms.can_manage_closures && <button onClick={() => scrollToSection("manager-closures")}><span><LockKeyhole size={21}/></span><span><strong>Cierre temporal</strong><small>Cierra el recinto por mantención o eventos</small></span><ChevronRight size={18}/></button>}
            <button onClick={() => scrollToSection("manager-reservation-policy")}><span><Timer size={21}/></span><span><strong>Tolerancia de reservas</strong><small>{reservationPolicy.data?.arrival_grace_minutes ?? "—"} minutos antes de liberar el cupo</small></span><ChevronRight size={18}/></button>
          </div>
        </Panel>
      </div>
    </>}
    {perms.can_view_operations && <>
      <div className="grid-three"><div className="panel metric"><span className="metric-label">Ocupación estimada</span><div className="metric-value">{occupancy.data?.effective ?? "—"}<small> / {occupancy.data?.capacity ?? selected!.capacity}</small></div><div className="metric-footer">Sesiones confirmadas por CampusMove</div></div><div className="panel metric"><span className="metric-label">Movimientos</span><div className="metric-value">{movements.data?.events.length ?? "—"}</div><div className="metric-footer">Eventos recientes simulados</div></div><div className="panel metric"><span className="metric-label">Reservas</span><div className="metric-value">{reservations.data?.length ?? "—"}</div><div className="metric-footer">Registros del recinto</div></div></div>
      <div id="manager-reservation-policy" className="manager-anchor"><Panel title="Política institucional de reservas" subtitle="Reglas aplicadas a estacionamientos y bicicleteros">{reservationPolicy.isPending ? <Loading/> : reservationPolicy.error ? <ErrorBox error={reservationPolicy.error}/> : <div className="grid-two"><div className="metric"><span className="metric-label">Reservas futuras activas por persona</span><div className="metric-value">{reservationPolicy.data.max_future_reservations}</div></div><div className="metric"><span className="metric-label">Tolerancia de llegada</span><div className="metric-value">{reservationPolicy.data.arrival_grace_minutes}<small> min</small></div></div><p className="muted small">Sin ingreso dentro del plazo: se registra como “No se presentó” y se libera el cupo. No hay bloqueo automático de cuenta.</p></div>}</Panel></div>
      <div className="manager-anchor"><Panel title="Movimientos y sesiones" subtitle="Los accesos de visitantes se conservan sin crear cuentas"><div className="table-scroll"><table className="data-table"><thead><tr><th>Hora</th><th>Patente</th><th>Tipo</th><th>Movimiento</th><th>Estado</th></tr></thead><tbody>{movements.data?.events.map((e) => <tr key={`e${e.id}`}><td>{dateTime(e.observed_at)}</td><td>{e.plate || "Sin lectura"}</td><td>{e.source === "SIMULATOR" || e.source === "MOCK" ? "Simulado" : e.source}</td><td>{e.direction}</td><td><Status value={e.decision || "PENDING"}/></td></tr>)}{movements.data?.sessions.map((s) => <tr key={`s${s.id}`}><td>{dateTime(s.entered_at)}</td><td>{s.plate || "Sin patente"}</td><td>{s.identity_type === "VISITOR" ? "Visitante externo" : s.identity_type}</td><td>{s.exited_at ? "Salida" : "Dentro"}</td><td>{s.reservation_id ? `Reserva #${s.reservation_id}` : "Sin reserva"}</td></tr>)}</tbody></table></div>{!movements.data?.events.length && !movements.data?.sessions.length && <Empty title="Sin movimientos"/>}</Panel></div>
      <Panel title="Observaciones Smart Campus" subtitle="Datos de lectura separados de las sesiones operativas y sin asociación por patente parcial">
        {smartCampusOccupancy.isPending ? <Loading/> : smartCampusOccupancy.error ? <ErrorBox error={smartCampusOccupancy.error}/> : smartCampusOccupancy.data && <>
          <div className="grid-three"><div className="metric"><span className="metric-label">Estimación observacional</span><div className="metric-value">{smartCampusOccupancy.data.estimated_occupancy}<small> / {smartCampusOccupancy.data.capacity}</small></div></div><div className="metric"><span className="metric-label">Confiabilidad</span><div className="metric-value" style={{ fontSize: 20 }}><Status value={smartCampusOccupancy.data.confidence}/></div><div className="metric-footer">Base {smartCampusOccupancy.data.baseline_calibrated ? "conciliada" : "no calibrada"}</div></div><div className="metric"><span className="metric-label">Observaciones pendientes</span><div className="metric-value">{smartCampusOccupancy.data.pending_observations}</div><div className="metric-footer">{smartCampusOccupancy.data.inconsistencies} inconsistencias</div></div></div>
          <p className="muted small">Estimación direccional de observaciones, no confirmación física. Los eventos desconocidos conservan el último conteo disponible.</p>
          {smartCampusOccupancy.data.warnings.map((warning) => <div className="info-strip warning-strip" key={warning}>{warningLabel(warning)}</div>)}
          <div className="record-list-scroll">{smartCampusOccupancy.data.reconciliations.map((item) => <div className="kpi-line" key={item.id}><span>Conciliación {dateTime(item.created_at)} · {item.reason || "Sin motivo"}</span><strong>{item.count ?? "—"}</strong></div>)}</div>
        </>}
        {smartCampusEvents.isPending ? <Loading/> : smartCampusEvents.error ? <ErrorBox error={smartCampusEvents.error}/> : smartEvents.length ? <><div className="table-scroll smart-events-table"><table className="data-table"><thead><tr><th>Fecha</th><th>Punto</th><th>Patente recibida</th><th>Calidad de lectura</th><th>Sentido observado</th><th>Dirección operativa</th><th>Estimación posterior</th></tr></thead><tbody>{visibleSmartEvents.map((event) => <tr key={event.id}><td>{dateTime(event.observed_at)}</td><td>{event.access_point_id ? `Punto #${event.access_point_id}` : `Recinto #${event.parking_lot_id}`}</td><td>{event.observed_plate || "Sin lectura"}</td><td><Status value={event.plate_information || event.reading_status || "UNKNOWN"}/></td><td>{cameraSenseLabel(event.camera_direction)}</td><td><Status value={event.direction}/></td><td>{event.occupancy_estimate?.count_after ?? "—"} · {event.occupancy_estimate?.status || "Pendiente"}</td></tr>)}</tbody></table></div><div className="record-pagination"><span>Mostrando {(currentSmartEventsPage - 1) * smartEventsPageSize + 1}–{Math.min(currentSmartEventsPage * smartEventsPageSize, smartEvents.length)} de {smartEvents.length} observaciones</span><div><button className="button button-secondary button-small" disabled={currentSmartEventsPage <= 1} onClick={() => setSmartEventsPage({ lotId: id, page: Math.max(1, currentSmartEventsPage - 1) })}>Anterior</button><span>Página {currentSmartEventsPage} de {smartEventsPageCount}</span><button className="button button-secondary button-small" disabled={currentSmartEventsPage >= smartEventsPageCount} onClick={() => setSmartEventsPage({ lotId: id, page: Math.min(smartEventsPageCount, currentSmartEventsPage + 1) })}>Siguiente</button></div></div></> : <Empty title="Sin observaciones Smart Campus" text="Las lecturas observacionales del recinto aparecerán aquí cuando existan."/>}
      </Panel>
      <div className="manager-anchor"><Panel title="Reservas del recinto">{reservations.data?.length ? <div className="table-scroll"><table className="data-table"><thead><tr><th>Reserva</th><th>Usuario</th><th>Inicio</th><th>Término</th><th>Estado</th></tr></thead><tbody>{reservations.data.map((r) => <tr key={r.id}><td>#{r.id}</td><td>#{r.user_id}</td><td>{dateTime(r.starts_at)}</td><td>{dateTime(r.ends_at)}</td><td><Status value={r.status}/></td></tr>)}</tbody></table></div> : <Empty title="Sin reservas"/>}</Panel></div>
    </>}
    {perms.can_view_reports && <Panel title="Reporte operacional de hoy">{report.data ? <div className="grid-three"><div className="metric"><span className="metric-label">Entradas</span><div className="metric-value">{report.data.entries_today}</div></div><div className="metric"><span className="metric-label">Salidas</span><div className="metric-value">{report.data.exits_today}</div></div><div className="metric"><span className="metric-label">Incidencias abiertas</span><div className="metric-value">{report.data.open_incidents}</div></div></div> : report.error ? <ErrorBox error={report.error}/> : <Loading/>}</Panel>}
    {perms.can_review_incidents && <div id="manager-incidents" className="manager-anchor"><Panel title="Incidencias abiertas">{incidents?.data?.length ? <div className="record-list-scroll">{incidents.data.map((item) => <div className="kpi-line" key={item.id}><span>#{item.id} · {item.description} · {dateTime(item.created_at)}</span><button className="button button-secondary button-small" onClick={() => resolve(item)}>Marcar revisada</button></div>)}</div> : incidents?.error ? <ErrorBox error={incidents.error}/> : <Empty title="Sin incidencias abiertas"/>}</Panel></div>}
    {perms.can_manage_schedule && <div id="manager-schedules" className="manager-anchor"><Panel title="Horario semanal" subtitle={`Horario de ${selected?.name || "este recinto"} · Zona horaria America/Santiago`}>
      <div className="manager-week-timeline" aria-label="Horario semanal del recinto">
        <div className="manager-week-scale"><span>Día</span><div>{["00:00", "06:00", "12:00", "18:00", "24:00"].map((tick) => <span key={tick}>{tick}</span>)}</div></div>
        {dayNames.map((day, dayIndex) => {
          const segments: { window: ScheduleWindow; index: number; start: number; end: number; continues?: boolean }[] = [];
          weekly.forEach((window, index) => { if (window.day_of_week === dayIndex) segments.push({ window, index, start: minutesFromTime(window.opens_at), end: window.spans_next_day ? 1440 : minutesFromTime(window.closes_at), continues: window.spans_next_day }); });
          const previousDay = (dayIndex + 6) % 7;
          weekly.forEach((window, index) => { if (window.day_of_week === previousDay && window.spans_next_day) segments.push({ window, index, start: 0, end: minutesFromTime(window.closes_at) }); });
          segments.sort((a, b) => a.start - b.start);
          return <div className={`manager-week-row ${segments.length ? "" : "manager-week-row-closed"}`} key={day}>
            <div className="manager-week-day"><button className="manager-week-day-select" onClick={() => openScheduleEditor(dayIndex, weekly.findIndex((window) => window.day_of_week === dayIndex) >= 0 ? weekly.findIndex((window) => window.day_of_week === dayIndex) : null)}><strong>{day}</strong><small>{segments.length ? `${segments.length} tramo${segments.length === 1 ? "" : "s"}` : "Sin horario"}</small></button><button className="manager-add-window" aria-label={`Agregar tramo para ${day}`} title={`Agregar tramo para ${day}`} onClick={() => openScheduleEditor(dayIndex, null)}><Plus size={15}/></button></div>
            <div className="manager-week-lanes">{segments.length ? segments.map((segment, segmentIndex) => {
              const left = segment.start / 1440 * 100; const width = Math.max(1.5, (segment.end - segment.start) / 1440 * 100);
              const label = segment.start === 0 && segment.index >= 0 && segment.window.day_of_week !== dayIndex ? `Continúa · hasta ${segment.window.closes_at.slice(0, 5)}` : `${segment.window.opens_at.slice(0, 5)}–${segment.window.closes_at.slice(0, 5)}${segment.continues ? " · continúa" : ""}`;
              return <button key={`${segment.index}-${segmentIndex}`} className={`manager-week-bar ${segment.start === 0 && segment.window.day_of_week !== dayIndex ? "manager-week-bar-continuation" : ""}`} style={{ left: `${left}%`, width: `${width}%` }} title={`${dayNames[segment.window.day_of_week]} ${segment.window.opens_at.slice(0, 5)}–${segment.window.closes_at.slice(0, 5)}${segment.window.spans_next_day ? " (día siguiente)" : ""}`} onClick={() => openScheduleEditor(segment.window.day_of_week, segment.index)}><span>{label}</span></button>;
            }) : <button className="manager-week-empty" onClick={() => openScheduleEditor(dayIndex, null)}>Selecciona para configurar</button>}</div>
          </div>;
        })}
      </div>
      <p className="muted small manager-week-hint">Selecciona una barra para editarla. Los cierres excepcionales se administran desde “Cierres y excepciones”.</p>
    </Panel></div>}
    {scheduleEditor && <Modal title={`${scheduleEditor.index === null ? "Agregar horario" : "Editar horario"} · ${dayNames[scheduleEditor.day]}`} onClose={() => !scheduleSaving && setScheduleEditor(null)}>
      <p className="muted small">Define cuándo estará abierto este recinto cada semana. Los cambios se guardan en el calendario semanal.</p>
      <div className="manager-schedule-form"><Field label="Día de la semana"><select value={scheduleDraft.day_of_week} onChange={(event) => { const day = Number(event.target.value); setScheduleDraft((current) => ({ ...current, day_of_week: day })); setScheduleEditor((current) => current ? { ...current, day } : current); }}>{dayNames.map((day, index) => <option key={day} value={index}>{day}</option>)}</select></Field><div className="form-grid"><Field label="Hora de apertura"><input type="time" value={scheduleDraft.opens_at.slice(0, 5)} onChange={(event) => setScheduleDraft((current) => ({ ...current, opens_at: event.target.value }))}/></Field><Field label="Hora de cierre"><input type="time" value={scheduleDraft.closes_at.slice(0, 5)} onChange={(event) => setScheduleDraft((current) => ({ ...current, closes_at: event.target.value }))}/></Field></div><label className="manager-overnight-option"><input type="checkbox" checked={scheduleDraft.spans_next_day} onChange={(event) => setScheduleDraft((current) => ({ ...current, spans_next_day: event.target.checked }))}/> El cierre es al día siguiente</label></div>
      <div className="form-actions">{scheduleEditor.index !== null && <button className="button button-danger" disabled={scheduleSaving} onClick={removeScheduleWindow}><Trash2 size={15}/> Eliminar horario</button>}<button className="button button-secondary" disabled={scheduleSaving} onClick={() => setScheduleEditor(null)}>Cancelar</button><button className="button button-primary" disabled={scheduleSaving} onClick={saveSchedule}>{scheduleSaving ? "Guardando…" : "Guardar horario"}</button></div>
    </Modal>}
    {perms.can_manage_closures && <div id="manager-closures" className="manager-anchor"><Panel title="Cierres y excepciones"><div className="form-grid"><Field label="Fecha"><input type="date" value={closureDate} onChange={(e) => setClosureDate(e.target.value)}/></Field><Field label="Motivo"><input value={closureReason} onChange={(e) => setClosureReason(e.target.value)} maxLength={255}/></Field></div><div className="form-actions"><button className="button button-primary" disabled={!closureDate} onClick={addClosure}>Registrar cierre</button></div><div className="record-list-scroll">{schedule.data?.exceptions.map((e) => <div className="kpi-line" key={e.date}><span>{e.date} · {e.is_closed ? "Cerrado" : "Horario especial"} · {e.reason || "Sin motivo"}</span></div>)}</div></Panel></div>}
    {perms.can_manage_capacity && <Panel title="Capacidad del recinto"><div className="form-grid"><Field label="Capacidad total"><input type="number" min="1" value={capacityDraft.capacity} onChange={(e) => setCapacityDrafts((old) => ({ ...old, [id!]: { ...capacityDraft, capacity: Number(e.target.value) } }))}/></Field><Field label="Cupos reservables"><input type="number" min="0" value={capacityDraft.reservable} onChange={(e) => setCapacityDrafts((old) => ({ ...old, [id!]: { ...capacityDraft, reservable: Number(e.target.value) } }))}/></Field></div><div className="form-actions"><button className="button button-primary" onClick={saveCapacity}>Guardar capacidad</button></div></Panel>}
    {perms.can_adjust_occupancy && <Panel title="Ajuste autorizado de ocupación" subtitle="Registra una observación auditada; no sustituye los pasos confirmados"><div className="form-grid"><Field label="Conteo observado"><input type="number" min="0" max={selected!.capacity} value={adjustedCount} onChange={(e) => setAdjustedCount(e.target.value)}/></Field><Field label="Motivo"><input value={adjustmentReason} onChange={(e) => setAdjustmentReason(e.target.value)} minLength={5}/></Field></div><div className="form-actions"><button className="button button-secondary" disabled={adjustedCount === "" || !adjustmentReason.trim()} onClick={adjustOccupancy}>Registrar ajuste</button></div></Panel>}
    {perms.can_adjust_occupancy && <Panel title="Conciliación de sesiones" subtitle={reconciliation.data?.exit_detection_available ? "Revisión manual de salidas no observadas" : "Recinto sin detección automática de salida; no se infiere ninguna salida"}>{reconciliation.data?.sessions.length ? <><div className="table-scroll"><table className="data-table"><thead><tr><th>Sesión</th><th>Patente</th><th>Tipo</th><th>Ingreso</th></tr></thead><tbody>{reconciliation.data.sessions.map((session) => <tr key={session.id}><td>#{session.id}</td><td>{session.normalized_plate || "Sin patente"}</td><td>{session.identity_type === "VISITOR" ? "Visitante" : session.identity_type}</td><td>{dateTime(session.entered_at)}</td></tr>)}</tbody></table></div><div className="form-grid"><Field label="Sesión revisada"><select value={reconcileSessionId} onChange={(e) => setReconcileSessionId(e.target.value)}><option value="">Selecciona una sesión</option>{reconciliation.data.sessions.map((session) => <option key={session.id} value={session.id}>#{session.id} · {session.normalized_plate || "Sin patente"}</option>)}</select></Field><Field label="Motivo obligatorio"><input value={reconcileReason} onChange={(e) => setReconcileReason(e.target.value)} minLength={5} maxLength={500}/></Field></div><div className="form-actions"><button className="button button-secondary" disabled={!reconcileSessionId || reconcileReason.trim().length < 5} onClick={reconcileExit}>Confirmar salida revisada</button></div></> : reconciliation.error ? <ErrorBox error={reconciliation.error}/> : <Empty title="No hay sesiones antiguas pendientes de revisión"/>}</Panel>}{notice}
  </div>;
}
