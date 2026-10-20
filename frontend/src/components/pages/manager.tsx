"use client";
import { useState } from "react";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { api, dateTime } from "@/lib/api";
import { Empty, ErrorBox, Field, Heading, Loading, Panel, Status, useNotice } from "../ui";

type Permissions = { can_view_operations: boolean; can_manage_schedule: boolean; can_manage_closures: boolean; can_manage_capacity: boolean; can_view_reports: boolean; can_review_incidents: boolean; can_adjust_occupancy: boolean };
type ManagedLot = { id: number; campus_id: number; name: string; kind: string; capacity: number; reservable_capacity: number; operational_status: string; permissions: Permissions };
type ScheduleWindow = { day_of_week: number; opens_at: string; closes_at: string; spans_next_day: boolean };
type ScheduleData = { timezone: string; weekly: ScheduleWindow[]; exceptions: { date: string; is_closed: boolean; opens_at: string | null; closes_at: string | null; spans_next_day: boolean; reason: string | null }[] };
type Incident = { id: number; description: string; status: string; created_at: string; parking_session_id: number | null };
type Report = { capacity: number; occupancy: number; active_sessions: number; entries_today: number; exits_today: number; reservations_today: number; open_incidents: number };

const dayNames = ["Lunes", "Martes", "Miércoles", "Jueves", "Viernes", "Sábado", "Domingo"];

export function ManagerPage() {
  const client = useQueryClient(); const { notify, notice } = useNotice();
  const [lotId, setLotId] = useState<number | null>(null); const [weeklyDrafts, setWeeklyDrafts] = useState<Record<number, ScheduleWindow[]>>({});
  const [closureDate, setClosureDate] = useState(""); const [closureReason, setClosureReason] = useState("");
  const [adjustedCount, setAdjustedCount] = useState(""); const [adjustmentReason, setAdjustmentReason] = useState("");
  const [reconcileSessionId, setReconcileSessionId] = useState(""); const [reconcileReason, setReconcileReason] = useState("");
  const [capacityDrafts, setCapacityDrafts] = useState<Record<number, { capacity: number; reservable: number }>>({});
  const lots = useQuery({ queryKey: ["manager-lots"], queryFn: () => api<ManagedLot[]>("manager/parking-lots") });
  const selected = lots.data?.find((lot) => lot.id === lotId) || lots.data?.[0];
  const id = selected?.id;
  const occupancy = useQuery({ queryKey: ["manager-occupancy", id], enabled: !!id, queryFn: () => api<{ capacity: number; effective: number; recorded: number; adjusted_observation: number | null; occupancy_is_estimated: boolean }>(`manager/parking-lots/${id}/occupancy`), refetchInterval: 5000 });
  const reconciliation = useQuery({ queryKey: ["manager-reconciliation", id], enabled: !!id && !!selected?.permissions.can_view_operations, queryFn: () => api<{ exit_detection_available: boolean; classification: string; sessions: { id: number; identity_type: string; normalized_plate: string | null; entered_at: string; review_only: boolean }[] }>(`manager/parking-lots/${id}/reconciliation`), refetchInterval: 10000 });
  const movements = useQuery({ queryKey: ["manager-movements", id], enabled: !!id, queryFn: () => api<{ sessions: { id: number; plate: string | null; identity_type: string; entered_at: string; exited_at: string | null; reservation_id: number | null }[]; events: { id: number; direction: string; plate: string | null; decision: string | null; source: string; observed_at: string; passage_confirmed_at: string | null }[] }>(`manager/parking-lots/${id}/movements`), refetchInterval: 3000 });
  const reservations = useQuery({ queryKey: ["manager-reservations", id], enabled: !!id, queryFn: () => api<Array<{ id: number; user_id: number; starts_at: string; ends_at: string; status: string }>>(`manager/parking-lots/${id}/reservations`), refetchInterval: 5000 });
  const report = useQuery({ queryKey: ["manager-report", id], enabled: !!id && !!selected?.permissions.can_view_reports, queryFn: () => api<Report>(`manager/parking-lots/${id}/report`), refetchInterval: 5000 });
  const incidents = useQuery({ queryKey: ["manager-incidents", id], enabled: !!id && !!selected?.permissions.can_review_incidents, queryFn: () => api<Incident[]>(`manager/parking-lots/${id}/incidents?status=OPEN`) });
  const schedule = useQuery({ queryKey: ["manager-schedule", id], enabled: !!id && (!!selected?.permissions.can_manage_schedule || !!selected?.permissions.can_manage_closures), queryFn: () => api<ScheduleData>(`manager/parking-lots/${id}/schedules`) });
  const weekly = id ? weeklyDrafts[id] ?? schedule.data?.weekly ?? [] : [];
  const capacityDraft = id ? capacityDrafts[id] ?? { capacity: selected?.capacity ?? 1, reservable: selected?.reservable_capacity ?? 0 } : { capacity: 1, reservable: 0 };
  function updateWeekly(transform: (rows: ScheduleWindow[]) => ScheduleWindow[]) {
    if (!id) return;
    setWeeklyDrafts((current) => ({ ...current, [id]: transform(current[id] ?? schedule.data?.weekly ?? []) }));
  }
  async function saveSchedule() {
    if (!id || !schedule.data) return;
    try { await api(`manager/parking-lots/${id}/schedules`, { method: "PUT", body: { weekly } }); await client.invalidateQueries({ queryKey: ["manager-schedule", id] }); notify("Horario actualizado para este recinto."); }
    catch (e) { notify(e instanceof Error ? e.message : "No se pudo guardar el horario.", true); }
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
  if (!lots.data?.length) return <div className="stack"><Heading kicker="OPERACIÓN" title="Panel de encargado" description="No tienes estacionamientos asignados con permiso de consulta."/><Empty title="Sin recintos asignados" text="Solicita al administrador que asigne recintos y permisos a tu cuenta."/></div>;
  const perms = selected!.permissions;
  return <div className="stack"><Heading kicker="OPERACIÓN POR RECINTO" title="Panel de encargado" description="Consulta y administra solo recintos asignados con permisos explícitos."/>
    <Panel title="Recinto asignado"><Field label="Estacionamiento o bicicletero"><select value={id} onChange={(e) => setLotId(Number(e.target.value))}>{lots.data.map((lot) => <option key={lot.id} value={lot.id}>{lot.name} · {lot.kind}</option>)}</select></Field></Panel>
    {perms.can_view_operations && <>
      <div className="grid-three"><div className="panel metric"><span className="metric-label">Ocupación estimada</span><div className="metric-value">{occupancy.data?.effective ?? "—"}<small> / {occupancy.data?.capacity ?? selected!.capacity}</small></div><div className="metric-footer">Sesiones confirmadas por CampusMove</div></div><div className="panel metric"><span className="metric-label">Movimientos</span><div className="metric-value">{movements.data?.events.length ?? "—"}</div><div className="metric-footer">Eventos recientes simulados</div></div><div className="panel metric"><span className="metric-label">Reservas</span><div className="metric-value">{reservations.data?.length ?? "—"}</div><div className="metric-footer">Registros del recinto</div></div></div>
      <Panel title="Movimientos y sesiones" subtitle="Los accesos de visitantes se conservan sin crear cuentas"><div className="table-scroll"><table className="data-table"><thead><tr><th>Hora</th><th>Patente</th><th>Tipo</th><th>Movimiento</th><th>Estado</th></tr></thead><tbody>{movements.data?.events.map((e) => <tr key={`e${e.id}`}><td>{dateTime(e.observed_at)}</td><td>{e.plate || "Sin lectura"}</td><td>{e.source === "SIMULATOR" || e.source === "MOCK" ? "Simulado" : e.source}</td><td>{e.direction}</td><td><Status value={e.decision || "PENDING"}/></td></tr>)}{movements.data?.sessions.map((s) => <tr key={`s${s.id}`}><td>{dateTime(s.entered_at)}</td><td>{s.plate || "Sin patente"}</td><td>{s.identity_type === "VISITOR" ? "Visitante externo" : s.identity_type}</td><td>{s.exited_at ? "Salida" : "Dentro"}</td><td>{s.reservation_id ? `Reserva #${s.reservation_id}` : "Sin reserva"}</td></tr>)}</tbody></table></div>{!movements.data?.events.length && !movements.data?.sessions.length && <Empty title="Sin movimientos"/>}</Panel>
      <Panel title="Reservas del recinto">{reservations.data?.length ? <div className="table-scroll"><table className="data-table"><thead><tr><th>Reserva</th><th>Usuario</th><th>Inicio</th><th>Término</th><th>Estado</th></tr></thead><tbody>{reservations.data.map((r) => <tr key={r.id}><td>#{r.id}</td><td>#{r.user_id}</td><td>{dateTime(r.starts_at)}</td><td>{dateTime(r.ends_at)}</td><td><Status value={r.status}/></td></tr>)}</tbody></table></div> : <Empty title="Sin reservas"/>}</Panel>
    </>}
    {perms.can_view_reports && <Panel title="Reporte operacional de hoy">{report.data ? <div className="grid-three"><div className="metric"><span className="metric-label">Entradas</span><div className="metric-value">{report.data.entries_today}</div></div><div className="metric"><span className="metric-label">Salidas</span><div className="metric-value">{report.data.exits_today}</div></div><div className="metric"><span className="metric-label">Incidencias abiertas</span><div className="metric-value">{report.data.open_incidents}</div></div></div> : report.error ? <ErrorBox error={report.error}/> : <Loading/>}</Panel>}
    {perms.can_review_incidents && <Panel title="Incidencias abiertas">{incidents.data?.length ? incidents.data.map((item) => <div className="kpi-line" key={item.id}><span>#{item.id} · {item.description} · {dateTime(item.created_at)}</span><button className="button button-secondary button-small" onClick={() => resolve(item)}>Marcar revisada</button></div>) : incidents.error ? <ErrorBox error={incidents.error}/> : <Empty title="Sin incidencias abiertas"/>}</Panel>}
    {perms.can_manage_schedule && <Panel title="Horarios semanales"><p className="muted small">Zona horaria: America/Santiago. Los cierres excepcionales se administran por separado.</p>{weekly.map((w, index) => <div className="form-grid" key={`${w.day_of_week}-${index}`}><Field label="Día"><select value={w.day_of_week} onChange={(e) => updateWeekly((rows) => rows.map((item, i) => i === index ? { ...item, day_of_week: Number(e.target.value) } : item))}>{dayNames.map((d, n) => <option key={d} value={n}>{d}</option>)}</select></Field><Field label="Apertura"><input type="time" value={w.opens_at.slice(0, 5)} onChange={(e) => updateWeekly((rows) => rows.map((item, i) => i === index ? { ...item, opens_at: e.target.value } : item))}/></Field><Field label="Cierre"><input type="time" value={w.closes_at.slice(0, 5)} onChange={(e) => updateWeekly((rows) => rows.map((item, i) => i === index ? { ...item, closes_at: e.target.value } : item))}/></Field><button className="button button-danger button-small" onClick={() => updateWeekly((rows) => rows.filter((_, i) => i !== index))}>Quitar</button></div>)}<div className="form-actions"><button className="button button-secondary" onClick={() => updateWeekly((rows) => [...rows, { day_of_week: 0, opens_at: "08:00", closes_at: "20:00", spans_next_day: false }])}>Agregar horario</button><button className="button button-primary" onClick={saveSchedule}>Guardar horarios</button></div></Panel>}
    {perms.can_manage_closures && <Panel title="Cierres y excepciones"><div className="form-grid"><Field label="Fecha"><input type="date" value={closureDate} onChange={(e) => setClosureDate(e.target.value)}/></Field><Field label="Motivo"><input value={closureReason} onChange={(e) => setClosureReason(e.target.value)} maxLength={255}/></Field></div><div className="form-actions"><button className="button button-primary" disabled={!closureDate} onClick={addClosure}>Registrar cierre</button></div>{schedule.data?.exceptions.map((e) => <div className="kpi-line" key={e.date}><span>{e.date} · {e.is_closed ? "Cerrado" : "Horario especial"} · {e.reason || "Sin motivo"}</span></div>)}</Panel>}
    {perms.can_manage_capacity && <Panel title="Capacidad del recinto"><div className="form-grid"><Field label="Capacidad total"><input type="number" min="1" value={capacityDraft.capacity} onChange={(e) => setCapacityDrafts((old) => ({ ...old, [id!]: { ...capacityDraft, capacity: Number(e.target.value) } }))}/></Field><Field label="Cupos reservables"><input type="number" min="0" value={capacityDraft.reservable} onChange={(e) => setCapacityDrafts((old) => ({ ...old, [id!]: { ...capacityDraft, reservable: Number(e.target.value) } }))}/></Field></div><div className="form-actions"><button className="button button-primary" onClick={saveCapacity}>Guardar capacidad</button></div></Panel>}
    {perms.can_adjust_occupancy && <Panel title="Ajuste autorizado de ocupación" subtitle="Registra una observación auditada; no sustituye los pasos confirmados"><div className="form-grid"><Field label="Conteo observado"><input type="number" min="0" max={selected!.capacity} value={adjustedCount} onChange={(e) => setAdjustedCount(e.target.value)}/></Field><Field label="Motivo"><input value={adjustmentReason} onChange={(e) => setAdjustmentReason(e.target.value)} minLength={5}/></Field></div><div className="form-actions"><button className="button button-secondary" disabled={adjustedCount === "" || !adjustmentReason.trim()} onClick={adjustOccupancy}>Registrar ajuste</button></div></Panel>}
    {perms.can_adjust_occupancy && <Panel title="Conciliación de sesiones" subtitle={reconciliation.data?.exit_detection_available ? "Revisión manual de salidas no observadas" : "Recinto sin detección automática de salida; no se infiere ninguna salida"}>{reconciliation.data?.sessions.length ? <><div className="table-scroll"><table className="data-table"><thead><tr><th>Sesión</th><th>Patente</th><th>Tipo</th><th>Ingreso</th></tr></thead><tbody>{reconciliation.data.sessions.map((session) => <tr key={session.id}><td>#{session.id}</td><td>{session.normalized_plate || "Sin patente"}</td><td>{session.identity_type === "VISITOR" ? "Visitante" : session.identity_type}</td><td>{dateTime(session.entered_at)}</td></tr>)}</tbody></table></div><div className="form-grid"><Field label="Sesión revisada"><select value={reconcileSessionId} onChange={(e) => setReconcileSessionId(e.target.value)}><option value="">Selecciona una sesión</option>{reconciliation.data.sessions.map((session) => <option key={session.id} value={session.id}>#{session.id} · {session.normalized_plate || "Sin patente"}</option>)}</select></Field><Field label="Motivo obligatorio"><input value={reconcileReason} onChange={(e) => setReconcileReason(e.target.value)} minLength={5} maxLength={500}/></Field></div><div className="form-actions"><button className="button button-secondary" disabled={!reconcileSessionId || reconcileReason.trim().length < 5} onClick={reconcileExit}>Confirmar salida revisada</button></div></> : reconciliation.error ? <ErrorBox error={reconciliation.error}/> : <Empty title="No hay sesiones antiguas pendientes de revisión"/>}</Panel>}{notice}
  </div>;
}
