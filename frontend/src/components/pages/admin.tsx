"use client";
import { useState } from "react";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { Archive, Bike, CarFront, Check, KeyRound, MapPin, Plus, RefreshCw, RotateCcw, Search, ShieldCheck, UserRoundCog } from "lucide-react";
import { api, bicycleSchema, campusSchema, dateTime, eventSchema, listSchema, lotSchema, pointSchema, userSchema, vehicleSchema, type Bicycle, type Campus, type Lot, type Point, type User, type Vehicle } from "@/lib/api";
import { Empty, ErrorBox, Field, Heading, Loading, Modal, Panel, Status, useNotice } from "../ui";

const days = ["Lunes", "Martes", "Miércoles", "Jueves", "Viernes", "Sábado", "Domingo"];
type Weekly = { day_of_week: number; opens_at: string; closes_at: string; spans_next_day: boolean };
type Schedule = { weekly: Weekly[]; exceptions: { date: string; is_closed: boolean; opens_at?: string | null; closes_at?: string | null; spans_next_day?: boolean; reason?: string | null }[] };

export function CampusesPage() {
  const client = useQueryClient(); const { notify, notice } = useNotice();
  const [editing, setEditing] = useState<Campus | "new" | null>(null); const [name, setName] = useState(""); const [code, setCode] = useState(""); const [address, setAddress] = useState(""); const [description, setDescription] = useState(""); const [busy, setBusy] = useState(false);
  const campuses = useQuery({ queryKey: ["campuses"], queryFn: () => api("campuses", { schema: listSchema(campusSchema) }) });
  function open(item: Campus | "new") { setEditing(item); setName(item === "new" ? "" : item.name); setCode(item === "new" ? "" : item.code); setAddress(item === "new" ? "" : item.address || ""); setDescription(item === "new" ? "" : item.description || ""); }
  async function save() {
    if (!editing) return; setBusy(true);
    try { await api(`campuses${editing === "new" ? "" : `/${editing.id}`}`, { method: editing === "new" ? "POST" : "PATCH", body: { name, code, address: address || null, description: description || null }, schema: campusSchema }); await client.invalidateQueries({ queryKey: ["campuses"] }); setEditing(null); notify("Campus guardado."); }
    catch (cause) { notify(cause instanceof Error ? cause.message : "No se pudo guardar.", true); } finally { setBusy(false); }
  }
  async function toggle(item: Campus) {
    try { await api(`campuses/${item.id}`, { method: "PATCH", body: { is_active: !item.is_active }, schema: campusSchema }); await client.invalidateQueries({ queryKey: ["campuses"] }); notify("Estado actualizado."); }
    catch (cause) { notify(cause instanceof Error ? cause.message : "No se pudo cambiar el estado.", true); }
  }
  return <div className="stack"><Heading kicker="ADMINISTRACIÓN" title="Campus" description="Organiza las sedes que contienen estacionamientos y bicicleteros." actions={<button className="button button-primary" onClick={() => open("new")}><Plus size={16}/> Nuevo campus</button>}/>
    <Panel title="Sedes registradas">{campuses.isPending ? <Loading/> : campuses.error ? <ErrorBox error={campuses.error}/> : campuses.data?.length ? <div className="table-scroll"><table className="data-table"><thead><tr><th>Nombre</th><th>Código</th><th>Dirección</th><th>Estado</th><th>Acciones</th></tr></thead><tbody>{campuses.data.map((item) => <tr key={item.id}><td className="strong-cell">{item.name}</td><td>{item.code}</td><td>{item.address || "—"}</td><td><Status value={item.is_active ? "ACTIVE" : "INACTIVE"}/></td><td><div className="table-actions"><button className="button button-secondary button-small" onClick={() => open(item)}>Editar</button><button className="button button-secondary button-small" onClick={() => toggle(item)}>{item.is_active ? "Desactivar" : "Activar"}</button></div></td></tr>)}</tbody></table></div> : <Empty title="Sin campus"/>}</Panel>
    {editing && <Modal title={editing === "new" ? "Nuevo campus" : "Editar campus"} onClose={() => setEditing(null)}><div className="form-grid"><Field label="Nombre"><input required value={name} onChange={(event) => setName(event.target.value)}/></Field><Field label="Código"><input required value={code} onChange={(event) => setCode(event.target.value.toUpperCase())}/></Field><Field label="Dirección"><input value={address} onChange={(event) => setAddress(event.target.value)}/></Field><Field label="Descripción"><input value={description} onChange={(event) => setDescription(event.target.value)}/></Field></div><div className="form-actions"><button className="button button-secondary" onClick={() => setEditing(null)}>Cancelar</button><button className="button button-primary" disabled={!name.trim() || !code.trim() || busy} onClick={save}>Guardar</button></div></Modal>}{notice}
  </div>;
}

const blankLot = { campus_id: "", name: "", code: "", kind: "PARKING", capacity: "20", reservable_capacity: "0", access_policy: "OPEN", reservations_enabled: false, visitors_enabled: true, operational_status: "OPEN", require_explicit_permission: false, visitor_requires_guard: false };

export function AdminLotsPage() {
  const client = useQueryClient(); const { notify, notice } = useNotice();
  const [selected, setSelected] = useState(""); const [editing, setEditing] = useState<Lot | "new" | null>(null);
  const [lotForm, setLotForm] = useState({ ...blankLot }); const [pointForm, setPointForm] = useState({ name: "", code: "", direction: "ENTRY", barrier_mode: "NORMAL", operational_status: "ACTIVE" });
  const [pointEditing, setPointEditing] = useState<Point | "new" | null>(null); const [busy, setBusy] = useState(false);
  const [showInactivePoints, setShowInactivePoints] = useState(false);
  const [weekly, setWeekly] = useState<Weekly[]>([]); const [exceptions, setExceptions] = useState<Schedule["exceptions"]>([]); const [scheduleReady, setScheduleReady] = useState(false);
  const campuses = useQuery({ queryKey: ["campuses"], queryFn: () => api("campuses", { schema: listSchema(campusSchema) }) });
  const lots = useQuery({ queryKey: ["lots"], queryFn: () => api("parking-lots", { schema: listSchema(lotSchema) }) });
  const points = useQuery({ queryKey: ["points", selected], enabled: !!selected, queryFn: () => api(`parking-lots/${selected}/access-points`, { schema: listSchema(pointSchema) }) });
  const schedules = useQuery({ queryKey: ["schedules", selected], enabled: !!selected, queryFn: () => api<Schedule>(`parking-lots/${selected}/schedules`) });
  const currentLot = lots.data?.find((item) => item.id === Number(selected));
  async function startLot(item: Lot | "new", kind: "PARKING" | "BICYCLE" = "PARKING") {
    setEditing(item);
    setLotForm(item === "new" ? { ...blankLot, kind, campus_id: String(campuses.data?.[0]?.id || "") } : {
      campus_id: String(item.campus_id), name: item.name, code: item.code, kind: item.kind, capacity: String(item.capacity), reservable_capacity: String(item.reservable_capacity),
      access_policy: item.access_policy, reservations_enabled: item.reservations_enabled, visitors_enabled: item.visitors_enabled,
      operational_status: item.operational_status, require_explicit_permission: false, visitor_requires_guard: false,
    });
    if (item !== "new") {
      try {
        const configuration = await api<Lot & { special_rules?: { require_explicit_permission?: boolean; visitor_requires_guard?: boolean } }>(`parking-lots/${item.id}/configuration`);
        setLotForm((old) => ({ ...old, require_explicit_permission: !!configuration.special_rules?.require_explicit_permission, visitor_requires_guard: !!configuration.special_rules?.visitor_requires_guard }));
      } catch (cause) { notify(cause instanceof Error ? cause.message : "No se pudo cargar la configuración.", true); }
    }
  }
  function setLot<K extends keyof typeof blankLot>(key: K, value: (typeof blankLot)[K]) { setLotForm((old) => ({ ...old, [key]: value })); }
  async function saveLot() {
    if (!editing) return; setBusy(true);
    const body = { campus_id: Number(lotForm.campus_id), name: lotForm.name, code: lotForm.code, capacity: Number(lotForm.capacity),
      reservable_capacity: Number(lotForm.reservable_capacity), access_policy: lotForm.access_policy,
      reservations_enabled: lotForm.reservations_enabled, visitors_enabled: lotForm.visitors_enabled, operational_status: lotForm.operational_status,
      special_rules: { require_explicit_permission: lotForm.require_explicit_permission, visitor_requires_guard: lotForm.visitor_requires_guard },
      ...(editing === "new" ? { kind: lotForm.kind } : {}),
    };
    try { await api(`parking-lots${editing === "new" ? "" : `/${editing.id}`}`, { method: editing === "new" ? "POST" : "PATCH", body }); await client.invalidateQueries({ queryKey: ["lots"] }); setEditing(null); notify("Recinto guardado."); }
    catch (cause) { notify(cause instanceof Error ? cause.message : "No se pudo guardar.", true); } finally { setBusy(false); }
  }
  async function savePoint() {
    if (!pointEditing || !selected) return; setBusy(true);
    try { await api(`parking-lots/${selected}/access-points${pointEditing === "new" ? "" : `/${pointEditing.id}`}`, { method: pointEditing === "new" ? "POST" : "PATCH", body: pointForm }); await client.invalidateQueries({ queryKey: ["points", selected] }); setPointEditing(null); notify("Punto guardado."); }
    catch (cause) { notify(cause instanceof Error ? cause.message : "No se pudo guardar el punto.", true); } finally { setBusy(false); }
  }
  async function removePoint(point: Point) {
    if (!selected || !confirm(`¿Retirar “${point.name}” del recinto? Si ya tiene accesos o pasos registrados, se desactivará para conservar el historial. Si nunca se usó, se eliminará.`)) return;
    setBusy(true);
    try {
      const result = await api<{ deleted: boolean; history_retained: boolean }>(`parking-lots/${selected}/access-points/${point.id}`, { method: "DELETE" });
      await client.invalidateQueries({ queryKey: ["points", selected] });
      notify(result.deleted ? "Punto eliminado; no tenía historial asociado." : "Punto retirado del uso. Su historial se conservó.");
    } catch (cause) { notify(cause instanceof Error ? cause.message : "No se pudo retirar el punto.", true); }
    finally { setBusy(false); }
  }
  async function reactivatePoint(point: Point) {
    if (!selected) return;
    setBusy(true);
    try {
      await api(`parking-lots/${selected}/access-points/${point.id}`, { method: "PATCH", body: { operational_status: "ACTIVE" } });
      await client.invalidateQueries({ queryKey: ["points", selected] });
      notify("Punto de acceso reactivado.");
    } catch (cause) { notify(cause instanceof Error ? cause.message : "No se pudo reactivar el punto.", true); }
    finally { setBusy(false); }
  }
  function openPoint(item: Point | "new") { setPointEditing(item); setPointForm(item === "new" ? { name: "", code: "", direction: "ENTRY", barrier_mode: "NORMAL", operational_status: "ACTIVE" } : { name: item.name, code: item.code, direction: item.direction, barrier_mode: item.barrier_mode, operational_status: item.operational_status }); }
  function loadSchedule() { setWeekly(schedules.data?.weekly || []); setExceptions(schedules.data?.exceptions || []); setScheduleReady(true); }
  async function saveSchedule() {
    setBusy(true);
    try { await api(`parking-lots/${selected}/schedules`, { method: "PUT", body: { weekly, exceptions } }); await client.invalidateQueries({ queryKey: ["schedules", selected] }); setScheduleReady(false); notify("Horario actualizado."); }
    catch (cause) { notify(cause instanceof Error ? cause.message : "No se pudo actualizar el horario.", true); } finally { setBusy(false); }
  }
  const parkingLots = (lots.data || []).filter((item) => item.kind === "PARKING");
  const bicycleLots = (lots.data || []).filter((item) => item.kind === "BICYCLE");
  const visiblePoints = (points.data || []).filter((point) => showInactivePoints || point.is_active);
  function openLotConfiguration(item: Lot) {
    setSelected(String(item.id));
    setScheduleReady(false);
    setShowInactivePoints(false);
  }
  function closeLotConfiguration() {
    setSelected("");
    setScheduleReady(false);
    setPointEditing(null);
  }
  function lotTable(items: Lot[]) {
    return items.length ? <div className="table-scroll"><table className="data-table"><thead><tr><th>Recinto</th><th>Campus</th><th>Política</th><th>Capacidad</th><th>Estado</th><th>Acciones</th></tr></thead><tbody>{items.map((item) => <tr key={item.id}><td className="strong-cell">{item.name}<div className="muted small">{item.code}</div></td><td>{campuses.data?.find((campus) => campus.id === item.campus_id)?.name || item.campus_id}</td><td><Status value={item.access_policy}/></td><td>{item.capacity} / {item.reservable_capacity} reservables</td><td><Status value={item.operational_status}/></td><td><div className="table-actions"><button className="button button-secondary button-small" onClick={() => startLot(item)}>Editar</button><button className="button button-secondary button-small" onClick={() => openLotConfiguration(item)}>Configurar</button></div></td></tr>)}</tbody></table></div> : <Empty title={items === parkingLots ? "Sin estacionamientos" : "Sin bicicleteros"} text="Agrega un recinto de este tipo para configurarlo aquí."/>;
  }
  if (lots.isPending || campuses.isPending) return <Loading/>;
  if (lots.error || campuses.error) return <ErrorBox error={lots.error || campuses.error}/>;
  return <div className="stack"><Heading kicker="ADMINISTRACIÓN" title="Configurar recintos" description="Capacidad, políticas, horarios y puntos de acceso reales." actions={<div className="toolbar"><button className="button button-secondary" onClick={() => startLot("new", "PARKING")}><CarFront size={16}/> Nuevo estacionamiento</button><button className="button button-primary" onClick={() => startLot("new", "BICYCLE")}><Bike size={16}/> Nuevo bicicletero</button></div>}/>
    <div className="admin-lot-groups">
      <Panel title="Estacionamientos" subtitle="Acceso y capacidad para vehículos" action={<span className="admin-assignment-count">{parkingLots.length} recintos</span>}>{lotTable(parkingLots)}</Panel>
      <Panel title="Bicicleteros" subtitle="Acceso y capacidad para bicicletas" action={<span className="admin-assignment-count">{bicycleLots.length} recintos</span>}>{lotTable(bicycleLots)}</Panel>
    </div>
    {currentLot && <Modal title={`Configurar ${currentLot.name}`} size="wide" onClose={closeLotConfiguration}><p className="muted small">Administra los puntos de acceso, horarios y excepciones de este recinto.</p><div className="grid-two"><Panel title={`Puntos de acceso · ${currentLot.name}`} action={<div className="toolbar"><button className="button button-secondary button-small" onClick={() => setShowInactivePoints((value) => !value)}>{showInactivePoints ? "Ocultar retirados" : "Ver retirados"}</button><button className="button button-secondary button-small" onClick={() => openPoint("new")}><Plus size={13}/> Añadir</button></div>}>{points.isPending ? <Loading/> : points.error ? <ErrorBox error={points.error}/> : visiblePoints.length ? visiblePoints.map((point) => <div className="kpi-line" key={point.id}><div><strong>{point.name}</strong><div className="muted small">{point.code} · {point.direction} · {point.barrier_mode}</div><Status value={point.operational_status}/></div><div className="table-actions">{point.is_active && <Status value={point.barrier_state}/>}<button className="button button-secondary button-small" onClick={() => openPoint(point)}>Editar</button>{point.is_active ? <button className="button button-danger button-small" disabled={busy} onClick={() => removePoint(point)}><Archive size={13}/> Retirar</button> : <button className="button button-secondary button-small" disabled={busy} onClick={() => reactivatePoint(point)}><RotateCcw size={13}/> Reactivar</button>}</div></div>) : <Empty title={showInactivePoints ? "Sin puntos configurados" : "Sin puntos activos"} text={showInactivePoints ? "Agrega un punto de entrada, salida o bidireccional para este recinto." : "Los puntos retirados no se muestran. Pulsa “Ver retirados” para revisarlos."}/>}</Panel>
      <Panel title="Horarios y excepciones" subtitle="Zona America/Santiago" action={<button className="button button-secondary button-small" disabled={schedules.isPending} onClick={loadSchedule}>Editar horario</button>}>{schedules.isPending ? <Loading/> : schedules.error ? <ErrorBox error={schedules.error}/> : schedules.data?.weekly.length ? schedules.data.weekly.map((window, index) => <div className="kpi-line" key={index}><span>{days[window.day_of_week]}</span><strong>{window.opens_at}–{window.closes_at}{window.spans_next_day ? " (+1)" : ""}</strong></div>) : <Empty title="Sin horario configurado" text="El recinto se considera cerrado hasta configurar un horario."/>}<p className="muted small">Excepciones: {schedules.data?.exceptions.length || 0}</p></Panel></div></Modal>}
    {editing && <Modal title={editing === "new" ? "Nuevo recinto" : "Editar recinto"} onClose={() => setEditing(null)}><div className="form-grid">
      <Field label="Campus"><select value={lotForm.campus_id} onChange={(event) => setLot("campus_id", event.target.value)}>{campuses.data?.map((campus) => <option key={campus.id} value={campus.id}>{campus.name}</option>)}</select></Field><Field label="Nombre"><input value={lotForm.name} onChange={(event) => setLot("name", event.target.value)}/></Field>
      <Field label="Código"><input value={lotForm.code} onChange={(event) => setLot("code", event.target.value.toUpperCase())}/></Field><Field label="Tipo"><select disabled={editing !== "new"} value={lotForm.kind} onChange={(event) => setLot("kind", event.target.value)}><option value="PARKING">Estacionamiento</option><option value="BICYCLE">Bicicletero</option></select></Field>
      <Field label="Capacidad"><input type="number" min="1" value={lotForm.capacity} onChange={(event) => setLot("capacity", event.target.value)}/></Field><Field label="Cupos reservables"><input type="number" min="0" value={lotForm.reservable_capacity} onChange={(event) => { setLotForm((old) => ({ ...old, reservable_capacity: event.target.value, reservations_enabled: Number(event.target.value) > 0 })); }}/></Field>
      <Field label="Política"><select value={lotForm.access_policy} onChange={(event) => { const value = event.target.value; setLotForm((old) => ({ ...old, access_policy: value, visitors_enabled: value === "OPEN" ? true : value === "REGISTERED" ? false : old.visitors_enabled })); }}><option value="OPEN">OPEN</option><option value="MIXED">MIXED</option><option value="REGISTERED">REGISTERED</option><option value="GUARDED">GUARDED</option></select></Field><Field label="Estado"><select value={lotForm.operational_status} onChange={(event) => setLot("operational_status", event.target.value)}><option value="OPEN">Abierto</option><option value="CLOSED">Cerrado</option><option value="MAINTENANCE">Mantención</option></select></Field>
      <label className="checkbox-line"><input type="checkbox" checked={lotForm.visitors_enabled} disabled={lotForm.access_policy === "OPEN" || lotForm.access_policy === "REGISTERED"} onChange={(event) => setLot("visitors_enabled", event.target.checked)}/> Permitir visitantes</label>
      <label className="checkbox-line"><input type="checkbox" checked={lotForm.require_explicit_permission} onChange={(event) => setLot("require_explicit_permission", event.target.checked)}/> Exigir permiso explícito</label>
      <label className="checkbox-line"><input type="checkbox" checked={lotForm.visitor_requires_guard} onChange={(event) => setLot("visitor_requires_guard", event.target.checked)}/> Visitas requieren guardia</label>
    </div><div className="form-actions"><button className="button button-secondary" onClick={() => setEditing(null)}>Cancelar</button><button className="button button-primary" disabled={!lotForm.name || !lotForm.code || !lotForm.campus_id || busy} onClick={saveLot}>Guardar recinto</button></div></Modal>}
    {pointEditing && <Modal title={pointEditing === "new" ? "Nuevo punto" : "Editar punto"} onClose={() => setPointEditing(null)}><div className="form-grid"><Field label="Nombre"><input value={pointForm.name} onChange={(event) => setPointForm((old) => ({ ...old, name: event.target.value }))}/></Field><Field label="Código"><input value={pointForm.code} onChange={(event) => setPointForm((old) => ({ ...old, code: event.target.value.toUpperCase() }))}/></Field><Field label="Dirección"><select value={pointForm.direction} onChange={(event) => setPointForm((old) => ({ ...old, direction: event.target.value }))}><option value="ENTRY">Entrada</option><option value="EXIT">Salida</option><option value="BIDIRECTIONAL">Bidireccional</option></select></Field><Field label="Modo de barrera"><select value={pointForm.barrier_mode} onChange={(event) => setPointForm((old) => ({ ...old, barrier_mode: event.target.value }))}><option value="NORMAL">Normal</option><option value="NORMALLY_OPEN">Normalmente abierta</option></select></Field><Field label="Estado"><select value={pointForm.operational_status} onChange={(event) => setPointForm((old) => ({ ...old, operational_status: event.target.value }))}><option value="ACTIVE">Activo</option><option value="INACTIVE">Inactivo</option><option value="MAINTENANCE">Mantención</option></select></Field></div><p className="muted small">La salida puede permanecer normalmente abierta. Para ingresos normalmente abiertos, la política del recinto debe ser OPEN.</p><div className="form-actions"><button className="button button-secondary" onClick={() => setPointEditing(null)}>Cancelar</button><button className="button button-primary" disabled={!pointForm.name || !pointForm.code || busy} onClick={savePoint}>Guardar punto</button></div></Modal>}
    {scheduleReady && <Modal title="Horario semanal y excepciones" onClose={() => setScheduleReady(false)}><p className="muted small">Los días sin franja permanecen cerrados. Una franja puede cruzar medianoche.</p>{days.map((day, index) => { const window = weekly.find((entry) => entry.day_of_week === index); return <div className="kpi-line" key={day}><label className="checkbox-line"><input type="checkbox" checked={!!window} onChange={(event) => setWeekly((old) => event.target.checked ? [...old, { day_of_week: index, opens_at: "08:00", closes_at: "20:00", spans_next_day: false }] : old.filter((entry) => entry.day_of_week !== index))}/>{day}</label>{window && <div className="toolbar"><input className="search-field" aria-label={`Apertura ${day}`} type="time" value={window.opens_at.slice(0, 5)} onChange={(event) => setWeekly((old) => old.map((entry) => entry.day_of_week === index ? { ...entry, opens_at: event.target.value } : entry))}/><input className="search-field" aria-label={`Cierre ${day}`} type="time" value={window.closes_at.slice(0, 5)} onChange={(event) => setWeekly((old) => old.map((entry) => entry.day_of_week === index ? { ...entry, closes_at: event.target.value } : entry))}/><label className="checkbox-line"><input type="checkbox" checked={window.spans_next_day} onChange={(event) => setWeekly((old) => old.map((entry) => entry.day_of_week === index ? { ...entry, spans_next_day: event.target.checked } : entry))}/> +1 día</label></div>}</div>; })}
      <div style={{ borderTop: "1px solid var(--line)", marginTop: 14, paddingTop: 14 }}><strong>Excepciones por fecha</strong>{exceptions.map((item, index) => <div className="select-row" key={index} style={{ marginTop: 10 }}><input className="search-field" type="date" aria-label="Fecha excepción" value={item.date} onChange={(event) => setExceptions((old) => old.map((entry, i) => i === index ? { ...entry, date: event.target.value } : entry))}/><label className="checkbox-line"><input type="checkbox" checked={item.is_closed} onChange={(event) => setExceptions((old) => old.map((entry, i) => i === index ? { ...entry, is_closed: event.target.checked } : entry))}/> Cerrado</label>{!item.is_closed && <><input className="search-field" aria-label="Apertura excepción" type="time" value={item.opens_at || "08:00"} onChange={(event) => setExceptions((old) => old.map((entry, i) => i === index ? { ...entry, opens_at: event.target.value } : entry))}/><input className="search-field" aria-label="Cierre excepción" type="time" value={item.closes_at || "20:00"} onChange={(event) => setExceptions((old) => old.map((entry, i) => i === index ? { ...entry, closes_at: event.target.value } : entry))}/></>}<button className="button button-danger button-small" onClick={() => setExceptions((old) => old.filter((_, i) => i !== index))}>Quitar</button></div>)}<button className="button button-secondary button-small" style={{ marginTop: 10 }} onClick={() => setExceptions((old) => [...old, { date: "", is_closed: true, reason: "Cierre especial" }])}><Plus size={13}/> Añadir excepción</button></div>
      <div className="form-actions"><button className="button button-secondary" onClick={() => setScheduleReady(false)}>Cancelar</button><button className="button button-primary" disabled={busy || exceptions.some((item) => !item.date)} onClick={saveSchedule}>Guardar horarios</button></div></Modal>}{notice}
  </div>;
}

export function UsersPage() {
  const client = useQueryClient(); const { notify, notice } = useNotice();
  const [search, setSearch] = useState(""); const [editing, setEditing] = useState<User | null>(null); const [role, setRole] = useState("USER"); const [guardId, setGuardId] = useState(""); const [lotId, setLotId] = useState(""); const [canApprove, setCanApprove] = useState(false);
  const [createOpen, setCreateOpen] = useState(false); const [createBusy, setCreateBusy] = useState(false); const [newUser, setNewUser] = useState({ full_name: "", email: "", password: "", role: "USER", rut: "", career: "" });
  const [managerId, setManagerId] = useState(""); const [managerLotId, setManagerLotId] = useState("");
  const [managerPermissions, setManagerPermissions] = useState({ can_view_operations: true, can_manage_schedule: false, can_manage_closures: false, can_manage_capacity: false, can_view_reports: false, can_review_incidents: false, can_adjust_occupancy: false });
  const users = useQuery({ queryKey: ["admin-users"], queryFn: () => api("users", { schema: listSchema(userSchema) }) });
  const lots = useQuery({ queryKey: ["lots"], queryFn: () => api("parking-lots", { schema: listSchema(lotSchema) }) });
  const managerAssignments = useQuery({ queryKey: ["manager-assignments"], queryFn: () => api<Array<{ id: number; manager_user_id: number; parking_lot_id: number; can_view_operations: boolean; can_manage_schedule: boolean; can_manage_closures: boolean; can_manage_capacity: boolean; can_view_reports: boolean; can_review_incidents: boolean; can_adjust_occupancy: boolean }>>("manager-assignments") });
  const guardAssignments = useQuery({ queryKey: ["guard-assignments"], queryFn: () => api<Array<{ id: number; guard_user_id: number; parking_lot_id: number; can_approve_exceptions: boolean }>>("guard-assignments") });
  async function saveRole() {
    if (!editing) return;
    try { await api(`users/${editing.id}/role`, { method: "PATCH", body: { role }, schema: userSchema }); await client.invalidateQueries({ queryKey: ["admin-users"] }); setEditing(null); notify("Rol actualizado."); }
    catch (cause) { notify(cause instanceof Error ? cause.message : "No se pudo cambiar el rol.", true); }
  }
  function openCreateUser() { setNewUser({ full_name: "", email: "", password: "", role: "USER", rut: "", career: "" }); setCreateOpen(true); }
  async function createUser() {
    if (newUser.full_name.trim().length < 1 || !newUser.email.trim() || newUser.password.length < 12 || (newUser.role === "USER" && (newUser.rut.trim().length < 8 || newUser.career.trim().length < 2))) return;
    setCreateBusy(true);
    try {
      await api<User>("users", { method: "POST", body: { ...newUser, full_name: newUser.full_name.trim(), email: newUser.email.trim() }, schema: userSchema });
      await client.invalidateQueries({ queryKey: ["admin-users"] });
      setCreateOpen(false); setNewUser({ full_name: "", email: "", password: "", role: "USER", rut: "", career: "" });
      notify("Usuario creado con el rol seleccionado.");
    } catch (cause) { notify(cause instanceof Error ? cause.message : "No se pudo crear el usuario.", true); }
    finally { setCreateBusy(false); }
  }
  async function assign() {
    try { await api(`guard-assignments/${lotId}/${guardId}`, { method: "PUT", body: { can_approve_exceptions: canApprove } }); await client.invalidateQueries({ queryKey: ["guard-assignments"] }); notify("Asignación de guardia guardada."); }
    catch (cause) { notify(cause instanceof Error ? cause.message : "No se pudo asignar.", true); }
  }
  async function assignManager() {
    try { await api(`manager-assignments/${managerLotId}/${managerId}`, { method: "PUT", body: managerPermissions }); await client.invalidateQueries({ queryKey: ["manager-assignments"] }); notify("Encargado asignado con permisos por recinto."); }
    catch (cause) { notify(cause instanceof Error ? cause.message : "No se pudo asignar el encargado.", true); }
  }
  async function removeManagerAssignment(item: { manager_user_id: number; parking_lot_id: number }) {
    try { await api(`manager-assignments/${item.parking_lot_id}/${item.manager_user_id}`, { method: "DELETE" }); await client.invalidateQueries({ queryKey: ["manager-assignments"] }); notify("Asignación retirada."); }
    catch (cause) { notify(cause instanceof Error ? cause.message : "No se pudo retirar la asignación.", true); }
  }
  async function removeGuardAssignment(item: { guard_user_id: number; parking_lot_id: number }) {
    try { await api(`guard-assignments/${item.parking_lot_id}/${item.guard_user_id}`, { method: "DELETE" }); await client.invalidateQueries({ queryKey: ["guard-assignments"] }); notify("Asignación de guardia retirada."); }
    catch (cause) { notify(cause instanceof Error ? cause.message : "No se pudo retirar la asignación.", true); }
  }
  function editGuardAssignment(item: { guard_user_id: number; parking_lot_id: number; can_approve_exceptions: boolean }) {
    setGuardId(String(item.guard_user_id)); setLotId(String(item.parking_lot_id)); setCanApprove(item.can_approve_exceptions);
    document.querySelector(".admin-assignment-section")?.scrollIntoView({ behavior: "smooth", block: "start" });
  }
  function editManagerAssignment(item: { manager_user_id: number; parking_lot_id: number; can_view_operations: boolean; can_manage_schedule: boolean; can_manage_closures: boolean; can_manage_capacity: boolean; can_view_reports: boolean; can_review_incidents: boolean; can_adjust_occupancy: boolean }) {
    setManagerId(String(item.manager_user_id)); setManagerLotId(String(item.parking_lot_id));
    setManagerPermissions({ can_view_operations: item.can_view_operations, can_manage_schedule: item.can_manage_schedule, can_manage_closures: item.can_manage_closures, can_manage_capacity: item.can_manage_capacity, can_view_reports: item.can_view_reports, can_review_incidents: item.can_review_incidents, can_adjust_occupancy: item.can_adjust_occupancy });
    document.querySelector(".admin-assignment-section")?.scrollIntoView({ behavior: "smooth", block: "start" });
  }
  if (users.isPending) return <Loading/>;
  if (users.error) return <ErrorBox error={users.error}/>;
  return <div className="stack"><Heading kicker="ADMINISTRACIÓN" title="Usuarios y roles" description="Crea cuentas, administra sus roles y asigna sus recintos operativos."/>
    <Panel title="Directorio" subtitle="RUT y carrera son datos personales visibles exclusivamente para ADMIN" action={<div className="toolbar"><input className="search-field" placeholder="Buscar nombre, correo, RUT o carrera" aria-label="Buscar usuario" value={search} onChange={(event) => setSearch(event.target.value)}/><button className="button button-primary" onClick={openCreateUser}><Plus size={16}/> Crear usuario</button></div>}>{users.data?.length ? <div className="table-scroll"><table className="data-table"><thead><tr><th>Nombre</th><th>Correo</th><th>RUT</th><th>Carrera</th><th>Rol</th><th>Estado</th><th>Acción</th></tr></thead><tbody>{users.data.filter((item) => `${item.full_name} ${item.email} ${item.rut || ""} ${item.career || ""}`.toLowerCase().includes(search.toLowerCase())).map((item) => <tr key={item.id}><td className="strong-cell">{item.full_name}</td><td>{item.email}</td><td>{item.rut || "No informado"}</td><td>{item.career || "No informada"}</td><td><Status value={item.roles.join(", ")}/></td><td><Status value={item.is_active ? "ACTIVE" : "INACTIVE"}/></td><td><button className="button button-secondary button-small" onClick={() => { setEditing(item); setRole(item.roles[0] || "USER"); }}>Cambiar rol</button></td></tr>)}</tbody></table></div> : <Empty title="Todavía no hay usuarios" text="Crea la primera cuenta institucional desde este panel."/>}</Panel>
    <section className="admin-assignment-section">
      <div className="admin-assignment-heading"><div><span className="eyebrow">ACCESO OPERATIVO</span><h2>Asignaciones por recinto</h2><p>Define quién opera cada espacio y qué acciones puede realizar. Los cambios quedan registrados.</p></div><span className="admin-assignment-count">{(guardAssignments.data?.length || 0) + (managerAssignments.data?.length || 0)} asignaciones activas</span></div>
      <div className="admin-assignment-grid">
        <article className="admin-assignment-card">
          <header className="admin-assignment-card-head"><span className="admin-assignment-icon"><ShieldCheck size={20}/></span><div><h3>Guardias</h3><p>Personal de control de acceso</p></div><span className="admin-assignment-count">{guardAssignments.data?.length || 0}</span></header>
          <div className="admin-assignment-form"><Field label="Selecciona un guardia"><select value={guardId} onChange={(event) => setGuardId(event.target.value)}><option value="">Buscar guardia activo…</option>{users.data?.filter((item) => item.roles.includes("GUARD") && item.is_active).map((item) => <option key={item.id} value={item.id}>{item.full_name} · {item.email}</option>)}</select></Field><Field label="Recinto a cargo"><select value={lotId} onChange={(event) => setLotId(event.target.value)}><option value="">Selecciona estacionamiento o bicicletero…</option>{lots.data?.map((item) => <option key={item.id} value={item.id}>{item.name}</option>)}</select></Field>
            <label className="admin-permission-card"><span className="admin-permission-symbol"><KeyRound size={17}/></span><span><strong>Aprobar excepciones</strong><small>Permite resolver solicitudes especiales de acceso en este recinto.</small></span><input type="checkbox" checked={canApprove} onChange={(event) => setCanApprove(event.target.checked)}/></label>
            <button className="button button-primary admin-assignment-submit" disabled={!guardId || !lotId} onClick={assign}><Check size={16}/> Guardar asignación</button>
          </div>
          <div className="admin-assignment-list-head"><strong>Guardias asignados</strong><span>Por recinto</span></div>
          {guardAssignments.isPending ? <Loading/> : guardAssignments.error ? <ErrorBox error={guardAssignments.error}/> : guardAssignments.data?.length ? <div className="admin-assignment-list">{guardAssignments.data.map((item) => { const user = users.data?.find((candidate) => candidate.id === item.guard_user_id); const lot = lots.data?.find((candidate) => candidate.id === item.parking_lot_id); return <div className="admin-assignment-row" key={item.id}><span className="admin-assignment-avatar"><ShieldCheck size={16}/></span><div className="admin-assignment-person"><strong>{user?.full_name || `Guardia #${item.guard_user_id}`}</strong><small>{user?.email || "Cuenta no disponible"}</small></div><span className="admin-assignment-place"><MapPin size={14}/>{lot?.name || `Recinto #${item.parking_lot_id}`}</span><span className={`admin-assignment-tag ${item.can_approve_exceptions ? "is-enabled" : ""}`}>{item.can_approve_exceptions ? "Aprueba excepciones" : "Control estándar"}</span><div className="admin-assignment-actions"><button className="button button-secondary button-small" onClick={() => editGuardAssignment(item)}>Editar</button><button className="button button-danger button-small" aria-label={`Retirar a ${user?.full_name || "guardia"}`} onClick={() => removeGuardAssignment(item)}>Retirar</button></div></div>; })}</div> : <div className="admin-assignment-empty">Todavía no hay guardias asignados. Elige una persona y un recinto para comenzar.</div>}
        </article>
        <article className="admin-assignment-card">
          <header className="admin-assignment-card-head"><span className="admin-assignment-icon manager"><UserRoundCog size={20}/></span><div><h3>Encargados</h3><p>Gestión y supervisión del recinto</p></div><span className="admin-assignment-count">{managerAssignments.data?.length || 0}</span></header>
          <div className="admin-assignment-form"><Field label="Selecciona un encargado"><select value={managerId} onChange={(event) => setManagerId(event.target.value)}><option value="">Buscar encargado activo…</option>{users.data?.filter((item) => item.roles.includes("MANAGER") && item.is_active).map((item) => <option key={item.id} value={item.id}>{item.full_name} · {item.email}</option>)}</select></Field><Field label="Recinto que administrará"><select value={managerLotId} onChange={(event) => setManagerLotId(event.target.value)}><option value="">Selecciona estacionamiento o bicicletero…</option>{lots.data?.map((item) => <option key={item.id} value={item.id}>{item.name}</option>)}</select></Field>
            <div className="admin-permissions-title"><strong>Permisos para este recinto</strong><small>Activa solo las tareas necesarias para el cargo.</small></div><div className="admin-permission-grid">{([ ["can_view_operations", "Consultar operación", "Ver accesos y estado"], ["can_manage_schedule", "Editar horarios", "Configurar apertura"], ["can_manage_closures", "Gestionar cierres", "Programar cierres"], ["can_manage_capacity", "Ajustar capacidad", "Modificar cupos"], ["can_view_reports", "Consultar reportes", "Revisar indicadores"], ["can_review_incidents", "Revisar incidencias", "Resolver alertas"], ["can_adjust_occupancy", "Conciliar ocupación", "Corregir conteo con motivo"] ] as const).map(([key, title, description]) => <label className="admin-permission-option" key={key}><input type="checkbox" checked={managerPermissions[key]} onChange={(event) => setManagerPermissions((old) => ({ ...old, [key]: event.target.checked }))}/><span className="admin-permission-check"><Check size={12}/></span><span><strong>{title}</strong><small>{description}</small></span></label>)}</div>
            <button className="button button-primary admin-assignment-submit" disabled={!managerId || !managerLotId} onClick={assignManager}><Check size={16}/> Guardar permisos</button>
          </div>
          <div className="admin-assignment-list-head"><strong>Encargados asignados</strong><span>Permisos por recinto</span></div>
          {managerAssignments.isPending ? <Loading/> : managerAssignments.error ? <ErrorBox error={managerAssignments.error}/> : managerAssignments.data?.length ? <div className="admin-assignment-list">{managerAssignments.data.map((item) => { const user = users.data?.find((candidate) => candidate.id === item.manager_user_id); const lot = lots.data?.find((candidate) => candidate.id === item.parking_lot_id); const enabled = Object.entries(item).filter(([key, value]) => key.startsWith("can_") && value).length; return <div className="admin-assignment-row manager-row" key={item.id}><span className="admin-assignment-avatar manager"><UserRoundCog size={16}/></span><div className="admin-assignment-person"><strong>{user?.full_name || `Encargado #${item.manager_user_id}`}</strong><small>{user?.email || "Cuenta no disponible"}</small></div><span className="admin-assignment-place"><MapPin size={14}/>{lot?.name || `Recinto #${item.parking_lot_id}`}</span><span className="admin-assignment-tag is-enabled">{enabled} permisos</span><div className="admin-assignment-actions"><button className="button button-secondary button-small" onClick={() => editManagerAssignment(item)}>Editar permisos</button><button className="button button-danger button-small" aria-label={`Retirar a ${user?.full_name || "encargado"}`} onClick={() => removeManagerAssignment(item)}>Retirar</button></div></div>; })}</div> : <div className="admin-assignment-empty">Todavía no hay encargados asignados. Configura sus permisos por recinto.</div>}
        </article>
      </div>
    </section>    {createOpen && <Modal title="Crear usuario" onClose={() => !createBusy && setCreateOpen(false)}><div className="form-grid"><Field label="Nombre completo"><input autoComplete="name" maxLength={160} value={newUser.full_name} onChange={(event) => setNewUser((current) => ({ ...current, full_name: event.target.value }))}/></Field><Field label="Correo institucional o personal"><input type="email" autoComplete="email" maxLength={254} value={newUser.email} onChange={(event) => setNewUser((current) => ({ ...current, email: event.target.value }))}/></Field>{newUser.role === "USER" && <><Field label="RUT del estudiante"><input placeholder="12.345.678-5" maxLength={12} value={newUser.rut} onChange={(event) => setNewUser((current) => ({ ...current, rut: event.target.value }))}/></Field><Field label="Carrera"><input maxLength={120} value={newUser.career} onChange={(event) => setNewUser((current) => ({ ...current, career: event.target.value }))}/></Field></>}<Field label="Contraseña inicial"><input type="password" autoComplete="new-password" minLength={12} maxLength={128} value={newUser.password} onChange={(event) => setNewUser((current) => ({ ...current, password: event.target.value }))}/></Field><Field label="Rol inicial"><select value={newUser.role} onChange={(event) => setNewUser((current) => { const role = event.target.value; return { ...current, role, rut: role === "USER" ? current.rut : "", career: role === "USER" ? current.career : "" }; })}><option value="USER">Usuario (USER)</option><option value="GUARD">Guardia (GUARD)</option><option value="MANAGER">Encargado (MANAGER)</option><option value="ADMIN">Administrador (ADMIN)</option></select></Field></div><p className="muted small">RUT y carrera se solicitan para cuentas estudiantiles. Solo ADMIN podrá consultarlos. La contraseña inicial no se envía por correo; entrégala por un canal seguro.</p><div className="form-actions"><button className="button button-secondary" disabled={createBusy} onClick={() => setCreateOpen(false)}>Cancelar</button><button className="button button-primary" disabled={createBusy || !newUser.full_name.trim() || !newUser.email.trim() || newUser.password.length < 12 || (newUser.role === "USER" && (newUser.rut.trim().length < 8 || newUser.career.trim().length < 2))} onClick={createUser}>{createBusy ? "Creando…" : "Crear cuenta"}</button></div></Modal>}
    {editing && <Modal title={`Rol de ${editing.full_name}`} onClose={() => setEditing(null)}><Field label="Nuevo rol"><select value={role} onChange={(event) => setRole(event.target.value)}><option value="USER">USER</option><option value="GUARD">GUARD</option><option value="MANAGER">MANAGER</option><option value="ADMIN">ADMIN</option></select></Field><p className="muted small">El encargado solo accede a los recintos que el administrador le asigne.</p><div className="form-actions"><button className="button button-secondary" onClick={() => setEditing(null)}>Cancelar</button><button className="button button-primary" onClick={saveRole}>Guardar rol</button></div></Modal>}{notice}
  </div>;
}

export function AdminAssetsPage() {
  const client = useQueryClient(); const { notify, notice } = useNotice();
  const [tab, setTab] = useState<"vehicles" | "bicycles">("vehicles"); const [search, setSearch] = useState(""); const [editing, setEditing] = useState<Vehicle | Bicycle | null>(null);
  const [brand, setBrand] = useState(""); const [model, setModel] = useState(""); const [color, setColor] = useState(""); const [description, setDescription] = useState("");
  const vehicles = useQuery({ queryKey: ["admin-vehicles"], queryFn: () => api("admin/vehicles", { schema: listSchema(vehicleSchema) }) });
  const bicycles = useQuery({ queryKey: ["admin-bicycles"], queryFn: () => api("admin/bicycles", { schema: listSchema(bicycleSchema) }) });
  const items = tab === "vehicles" ? vehicles.data || [] : bicycles.data || [];
  const query = tab === "vehicles" ? vehicles : bicycles;
  function open(item: Vehicle | Bicycle) { setEditing(item); setBrand(item.brand || ""); setModel(item.model || ""); setColor(item.color || ""); setDescription(item.description || ""); }
  async function save() {
    if (!editing) return;
    try { await api(`admin/${tab}/${editing.id}`, { method: "PATCH", body: { brand: brand || null, model: model || null, color: color || null, description: description || null } }); await client.invalidateQueries({ queryKey: [`admin-${tab}`] }); setEditing(null); notify("Recurso actualizado."); }
    catch (cause) { notify(cause instanceof Error ? cause.message : "No se pudo editar.", true); }
  }
  async function deactivate(item: Vehicle | Bicycle) {
    if (!confirm("¿Desactivar este recurso? Su historial se conservará.")) return;
    try { await api(`admin/${tab}/${item.id}`, { method: "DELETE" }); await client.invalidateQueries({ queryKey: [`admin-${tab}`] }); notify("Recurso desactivado."); }
    catch (cause) { notify(cause instanceof Error ? cause.message : "No se pudo desactivar.", true); }
  }
  return <div className="stack"><Heading kicker="ADMINISTRACIÓN" title="Vehículos y bicicletas" description="Vista global, cambios autorizados y baja lógica auditada."/>
    <Panel title="Registro de recursos" subtitle="La identidad del propietario se muestra solo en esta vista administrativa" action={<div className="toolbar"><select className="search-field" value={tab} onChange={(event) => setTab(event.target.value as "vehicles" | "bicycles")}><option value="vehicles">Vehículos</option><option value="bicycles">Bicicletas</option></select><input className="search-field" aria-label="Buscar recurso" placeholder="Buscar patente, identificador o propietario" value={search} onChange={(event) => setSearch(event.target.value)}/></div>}>{query.isPending ? <Loading/> : query.error ? <ErrorBox error={query.error}/> : items.length ? <div className="table-scroll"><table className="data-table"><thead><tr><th>Identificador</th><th>Propietario</th><th>Características</th><th>Estado</th><th>Acciones</th></tr></thead><tbody>{items.filter((item) => `${"plate" in item ? item.plate : item.identifier} ${item.owner_full_name || ""} ${item.owner_email || ""} ${item.brand || ""} ${item.model || ""}`.toLowerCase().includes(search.toLowerCase())).map((item) => <tr key={item.id}><td className="strong-cell">{"plate" in item ? <><strong>{item.plate}</strong><small className="muted small" style={{ display: "block" }}>{item.vehicle_type === "MOTORCYCLE" ? "Motocicleta" : "Automóvil"}</small></> : <><strong>{item.identifier}</strong>{item.serial_number && <small className="muted small" style={{ display: "block" }}>Serie: {item.serial_number}</small>}</>}</td><td><strong>{item.owner_full_name || (item.user_id ? `Usuario #${item.user_id}` : "Sin propietario vinculado")}</strong>{item.owner_email && <small className="muted small" style={{ display: "block" }}>{item.owner_email}</small>}</td><td>{[item.brand, item.model, item.color].filter(Boolean).join(" · ") || "Sin características registradas"}</td><td><Status value={item.is_active ? "ACTIVE" : "INACTIVE"}/></td><td><div className="table-actions"><button className="button button-secondary button-small" onClick={() => open(item)}>Editar</button><button className="button button-danger button-small" disabled={!item.is_active} onClick={() => deactivate(item)}>Baja</button></div></td></tr>)}</tbody></table></div> : <Empty/>}</Panel>
    {editing && <Modal title="Editar recurso" onClose={() => setEditing(null)}><div className="form-grid"><Field label="Marca"><input value={brand} onChange={(event) => setBrand(event.target.value)}/></Field><Field label="Modelo"><input value={model} onChange={(event) => setModel(event.target.value)}/></Field><Field label="Color"><input value={color} onChange={(event) => setColor(event.target.value)}/></Field><Field label="Descripción"><input value={description} onChange={(event) => setDescription(event.target.value)}/></Field></div><div className="form-actions"><button className="button button-secondary" onClick={() => setEditing(null)}>Cancelar</button><button className="button button-primary" onClick={save}>Guardar</button></div></Modal>}{notice}
  </div>;
}

export function AdminReservationsPage() {
  const { notify, notice } = useNotice(); const client = useQueryClient();
  const [maxFutureReservations, setMaxFutureReservations] = useState<number | null>(null); const [arrivalGraceMinutes, setArrivalGraceMinutes] = useState<number | null>(null);
  const reservations = useQuery({ queryKey: ["admin-reservations"], queryFn: () => api<Array<{ id: number; parking_lot_id: number; user_id: number; starts_at: string; ends_at: string; status: string }>>("admin/reservations") });
  const pending = useQuery({ queryKey: ["admin-requests"], queryFn: () => api("admin/access-requests", { schema: listSchema(eventSchema) }) });
  const policy = useQuery({ queryKey: ["reservation-policy"], queryFn: () => api<{ max_future_reservations: number; arrival_grace_minutes: number }>("reservation-policy") });
  const maxFutureValue = maxFutureReservations ?? policy.data?.max_future_reservations ?? 2;
  const arrivalGraceValue = arrivalGraceMinutes ?? policy.data?.arrival_grace_minutes ?? 15;
  async function expire() {
    try { const result = await api<{ expired: number }>("admin/reservations/expire", { method: "POST" }); await client.invalidateQueries({ queryKey: ["admin-reservations"] }); notify(`${result.expired} reservas vencidas actualizadas.`); }
    catch (cause) { notify(cause instanceof Error ? cause.message : "No se pudo actualizar.", true); }
  }
  async function savePolicy() {
    try { await api("admin/reservation-policy", { method: "PATCH", body: { max_future_reservations: maxFutureValue, arrival_grace_minutes: arrivalGraceValue } }); await client.invalidateQueries({ queryKey: ["reservation-policy"] }); setMaxFutureReservations(null); setArrivalGraceMinutes(null); notify("Política de reservas actualizada y auditada."); }
    catch (cause) { notify(cause instanceof Error ? cause.message : "No se pudo guardar la política.", true); }
  }
  return <div className="stack"><Heading kicker="ADMINISTRACIÓN" title="Reservas y solicitudes" description="Mantenimiento de vencimientos y solicitudes operativas del simulador." actions={<button className="button button-secondary" onClick={expire}><RefreshCw size={15}/> Marcar vencidas</button>}/>
    <Panel title="Política institucional de reservas" subtitle="Se aplica en el backend a estacionamientos y bicicleteros">{policy.isPending ? <Loading/> : policy.error ? <ErrorBox error={policy.error}/> : <><div className="form-grid"><Field label="Máximo de reservas futuras activas por persona"><input type="number" min="1" max="20" value={maxFutureValue} onChange={(event) => setMaxFutureReservations(Number(event.target.value))}/></Field><Field label="Tolerancia de llegada (minutos, máximo 15)"><input type="number" min="0" max="15" value={arrivalGraceValue} onChange={(event) => setArrivalGraceMinutes(Number(event.target.value))}/></Field></div><p className="muted small">Al vencer la tolerancia sin ingreso registrado, la reserva se marca “No se presentó” y el cupo se libera. No se bloquean cuentas automáticamente.</p><div className="form-actions"><button className="button button-primary" disabled={maxFutureValue < 1 || maxFutureValue > 20 || arrivalGraceValue < 0 || arrivalGraceValue > 15} onClick={savePolicy}>Guardar política</button></div></>}</Panel>
    <Panel title="Reservas institucionales">{reservations.isPending ? <Loading/> : reservations.error ? <ErrorBox error={reservations.error}/> : reservations.data?.length ? <div className="table-scroll"><table className="data-table"><thead><tr><th>Reserva</th><th>Recinto</th><th>Usuario</th><th>Inicio</th><th>Término</th><th>Estado</th></tr></thead><tbody>{reservations.data.map((item) => <tr key={item.id}><td>#{item.id}</td><td>#{item.parking_lot_id}</td><td>#{item.user_id}</td><td>{dateTime(item.starts_at)}</td><td>{dateTime(item.ends_at)}</td><td><Status value={item.status}/></td></tr>)}</tbody></table></div> : <Empty/>}</Panel>
    <Panel title="Solicitudes pendientes de guardia">{pending.isPending ? <Loading/> : pending.error ? <ErrorBox error={pending.error}/> : pending.data?.length ? <div className="record-list-scroll">{pending.data.map((item) => <div className="kpi-line" key={item.id}><span>Evento #{item.id} · {item.normalized_plate || "Sin patente"} · Recinto #{item.parking_lot_id}</span><Status value={item.decision}/></div>)}</div> : <Empty/>}</Panel>{notice}
  </div>;
}

type Audit = { id: number; actor_user_id: number | null; action: string; resource_type: string; resource_id: string | null; details: unknown; created_at: string };
export function AuditPage() {
  const [search, setSearch] = useState("");
  const logs = useQuery({ queryKey: ["audit"], queryFn: () => api<Audit[]>("audit-logs?limit=100") });
  return <div className="stack"><Heading kicker="ADMINISTRACIÓN" title="Auditoría" description="Últimas operaciones administrativas registradas por el backend."/>
    <Panel title="Registros" action={<div className="toolbar"><Search size={15}/><input className="search-field" aria-label="Buscar evento de auditoría" placeholder="Buscar acción" value={search} onChange={(event) => setSearch(event.target.value)}/></div>}>{logs.isPending ? <Loading/> : logs.error ? <ErrorBox error={logs.error}/> : logs.data?.length ? <div className="table-scroll"><table className="data-table"><thead><tr><th>Fecha</th><th>Actor</th><th>Acción</th><th>Recurso</th><th>Detalles</th></tr></thead><tbody>{logs.data.filter((item) => item.action.toLowerCase().includes(search.toLowerCase())).map((item) => <tr key={item.id}><td>{dateTime(item.created_at)}</td><td>{item.actor_user_id ?? "Sistema"}</td><td className="strong-cell">{item.action}</td><td>{item.resource_type} #{item.resource_id || "—"}</td><td className="muted small">{item.details ? JSON.stringify(item.details) : "—"}</td></tr>)}</tbody></table></div> : <Empty/>}</Panel>
  </div>;
}
