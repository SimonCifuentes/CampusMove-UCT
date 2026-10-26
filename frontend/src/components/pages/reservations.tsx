"use client";
import { useEffect, useRef, useState } from "react";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { zodResolver } from "@hookform/resolvers/zod";
import { useForm, useWatch } from "react-hook-form";
import { z } from "zod";
import { CalendarPlus, Plus, Search, Trash2 } from "lucide-react";
import { api, availabilitySchema, bicycleSchema, campusSchema, dateTime, listSchema, lotSchema, queryString, reservationSchema, vehicleSchema, type Reservation } from "@/lib/api";
import { Empty, ErrorBox, Field, Heading, Loading, Modal, Panel, Status, useNotice } from "../ui";
import { AccessHistoryPanel } from "./accesses";

const schema = z.object({ campus_id: z.string().min(1, "Selecciona campus"), parking_lot_id: z.string().min(1, "Selecciona recinto"),
  resource: z.string().min(1, "Selecciona vehículo o bicicleta"), starts_at: z.string().min(1, "Selecciona inicio"), ends_at: z.string().min(1, "Selecciona término") });
type Values = z.infer<typeof schema>;

export function ReservationsPage() {
  const client = useQueryClient(); const { notify, notice } = useNotice();
  const [showForm, setShowForm] = useState(false); const [availability, setAvailability] = useState<z.infer<typeof availabilitySchema> | null>(null);
  const [checking, setChecking] = useState(false); const [saving, setSaving] = useState(false); const [error, setError] = useState("");
  const [cancelItem, setCancelItem] = useState<Reservation | null>(null);
  const form = useForm<Values>({ resolver: zodResolver(schema), defaultValues: { campus_id: "", parking_lot_id: "", resource: "", starts_at: "", ends_at: "" } });
  const campusId = useWatch({ control: form.control, name: "campus_id" });
  const lotId = useWatch({ control: form.control, name: "parking_lot_id" });
  const reservations = useQuery({ queryKey: ["reservations"], queryFn: () => api("reservations", { schema: listSchema(reservationSchema) }) });
  const lots = useQuery({ queryKey: ["lots"], queryFn: () => api("parking-lots", { schema: listSchema(lotSchema) }) });
  const campuses = useQuery({ queryKey: ["campuses"], queryFn: () => api("campuses", { schema: listSchema(campusSchema) }) });
  const vehicles = useQuery({ queryKey: ["vehicles"], queryFn: () => api("vehicles", { schema: listSchema(vehicleSchema) }) });
  const bicycles = useQuery({ queryKey: ["bicycles"], queryFn: () => api("bicycles", { schema: listSchema(bicycleSchema) }) });
  const reservationPolicy = useQuery({ queryKey: ["reservation-policy"], queryFn: () => api<{ max_future_reservations: number; arrival_grace_minutes: number }>("reservation-policy") });
  const preselected = useRef(false);
  useEffect(() => {
    if (preselected.current || !lots.data?.length || !campuses.data?.length) return;
    const parkingLotId = new URLSearchParams(window.location.search).get("parking_lot_id");
    const lot = lots.data.find((item) => String(item.id) === parkingLotId && item.reservations_enabled);
    if (!lot) return;
    form.setValue("campus_id", String(lot.campus_id));
    form.setValue("parking_lot_id", String(lot.id));
    const frame = window.requestAnimationFrame(() => {
      preselected.current = true;
      setShowForm(true);
    });
    return () => window.cancelAnimationFrame(frame);
  }, [lots.data, campuses.data, form]);
  async function check(values: Values) {
    setError(""); setChecking(true); setAvailability(null);
    try { const data = await api(`parking-lots/${values.parking_lot_id}/availability?${queryString({ starts_at: new Date(values.starts_at).toISOString(), ends_at: new Date(values.ends_at).toISOString() })}`, { schema: availabilitySchema }); setAvailability(data); }
    catch (cause) { setError(cause instanceof Error ? cause.message : "No se pudo consultar."); }
    finally { setChecking(false); }
  }
  async function create(values: Values) {
    setSaving(true); setError("");
    const [type, id] = values.resource.split(":");
    try { await api("reservations", { method: "POST", body: { parking_lot_id: Number(values.parking_lot_id),
      vehicle_id: type === "vehicle" ? Number(id) : null, bicycle_id: type === "bicycle" ? Number(id) : null,
      starts_at: new Date(values.starts_at).toISOString(), ends_at: new Date(values.ends_at).toISOString(),
    }, schema: reservationSchema });
      await client.invalidateQueries({ queryKey: ["reservations"] }); setShowForm(false); setAvailability(null); form.reset(); notify("Reserva confirmada.");
    } catch (cause) { const message = cause instanceof Error ? cause.message : "No se pudo crear la reserva."; setError(message === "MAX_ACTIVE_RESERVATIONS_REACHED" ? `Ya tienes el máximo de ${reservationPolicy.data?.max_future_reservations ?? 2} reservas futuras activas. Cancela una reserva antes de crear otra.` : message); }
    finally { setSaving(false); }
  }
  async function cancel() {
    if (!cancelItem) return;
    try { await api(`reservations/${cancelItem.id}`, { method: "DELETE", schema: reservationSchema }); await client.invalidateQueries({ queryKey: ["reservations"] }); setCancelItem(null); notify("Reserva cancelada."); }
    catch (cause) { notify(cause instanceof Error ? cause.message : "No se pudo cancelar.", true); }
  }
  const data = reservations.data || [];
  return <div className="stack"><Heading kicker="PLANIFICACIÓN" title="Mis reservas" description="Consulta disponibilidad, reserva un cupo y revisa tu historial." actions={<button className="button button-primary" onClick={() => setShowForm(true)}><Plus size={16}/> Nueva reserva</button>}/>
    <div className="grid-three"><div className="panel metric"><span className="metric-label">Confirmadas</span><div className="metric-value">{data.filter((r) => r.status === "CONFIRMED").length}</div><div className="metric-footer">Pendientes de uso</div></div><div className="panel metric"><span className="metric-label">Utilizadas</span><div className="metric-value">{data.filter((r) => r.status === "USED").length}</div><div className="metric-footer">Con ingreso registrado</div></div><div className="panel metric"><span className="metric-label">Historial</span><div className="metric-value">{data.length}</div><div className="metric-footer">Primeros 50 registros</div></div></div>
    <Panel title="Historial de reservas" subtitle="Las cancelaciones y las inasistencias conservan su registro">
      {reservations.isPending || lots.isPending ? <Loading/> : reservations.error || lots.error ? <ErrorBox error={reservations.error || lots.error}/> : data.length ? <div className="table-scroll"><table className="data-table"><thead><tr><th>Recinto</th><th>Recurso</th><th>Inicio</th><th>Término</th><th>Estado</th><th>Acción</th></tr></thead><tbody>
        {data.map((item) => <tr key={item.id}><td className="strong-cell">{lots.data?.find((lot) => lot.id === item.parking_lot_id)?.name || `#${item.parking_lot_id}`}</td><td>{item.vehicle_id ? vehicles.data?.find((v) => v.id === item.vehicle_id)?.plate || `Vehículo #${item.vehicle_id}` : bicycles.data?.find((b) => b.id === item.bicycle_id)?.identifier || `Bicicleta #${item.bicycle_id}`}</td><td>{dateTime(item.starts_at)}</td><td>{dateTime(item.ends_at)}</td><td><Status value={item.status}/></td><td>{["CONFIRMED", "PENDING"].includes(item.status) ? <button className="button button-danger button-small" onClick={() => setCancelItem(item)}><Trash2 size={13}/> Cancelar</button> : "—"}</td></tr>)}
      </tbody></table></div> : <Empty title="Aún no tienes reservas" text="Consulta un recinto y crea tu primera reserva."/>}
    </Panel>
    <AccessHistoryPanel/>
    {showForm && <Modal title="Nueva reserva" onClose={() => setShowForm(false)}><form onSubmit={form.handleSubmit(create)}><div className="form-grid">
      <Field label="Campus" error={form.formState.errors.campus_id?.message}><select {...form.register("campus_id", { onChange: () => { form.setValue("parking_lot_id", ""); setAvailability(null); } })}><option value="">Selecciona campus</option>{campuses.data?.map((item) => <option key={item.id} value={item.id}>{item.name}</option>)}</select></Field>
      <Field label="Recinto" error={form.formState.errors.parking_lot_id?.message}><select {...form.register("parking_lot_id", { onChange: () => { form.setValue("resource", ""); setAvailability(null); } })}><option value="">Selecciona recinto</option>{lots.data?.filter((item) => item.campus_id === Number(campusId) && item.reservations_enabled).map((item) => <option key={item.id} value={item.id}>{item.name}</option>)}</select></Field>
      <Field label="Vehículo o bicicleta" error={form.formState.errors.resource?.message}><select {...form.register("resource")}><option value="">Selecciona recurso</option>{lots.data?.find((lot) => lot.id === Number(lotId))?.kind === "BICYCLE" ? bicycles.data?.filter((item) => item.is_active).map((item) => <option key={item.id} value={`bicycle:${item.id}`}>{item.identifier}</option>) : vehicles.data?.filter((item) => item.is_active).map((item) => <option key={item.id} value={`vehicle:${item.id}`}>{item.plate}</option>)}</select></Field>
      <div/><Field label="Inicio" error={form.formState.errors.starts_at?.message}><input type="datetime-local" {...form.register("starts_at", { onChange: () => setAvailability(null) })}/></Field><Field label="Término" error={form.formState.errors.ends_at?.message}><input type="datetime-local" {...form.register("ends_at", { onChange: () => setAvailability(null) })}/></Field>
    </div><div className="form-actions"><button type="button" className="button button-secondary" disabled={checking} onClick={form.handleSubmit(check)}><Search size={15}/> {checking ? "Consultando…" : "Ver disponibilidad"}</button><button className="button button-primary" disabled={saving}><CalendarPlus size={15}/>{saving ? "Guardando…" : "Confirmar reserva"}</button></div>
      {reservationPolicy.data && <div className="info-strip" style={{ marginTop: 13 }}>Puedes mantener hasta {reservationPolicy.data.max_future_reservations} reservas futuras activas. Registra tu ingreso dentro de los {reservationPolicy.data.arrival_grace_minutes} minutos desde el inicio; luego el cupo se libera y la reserva queda como “No se presentó”.</div>}
      {availability && <div className={`info-strip ${!availability.is_open_for_interval || !availability.reservable_remaining ? "warning-strip" : ""}`} style={{ marginTop: 13 }}>Horario: {availability.is_open_for_interval ? "abierto" : "cerrado"} · Cupos reservables: {availability.reservable_remaining} · Ocupación: {availability.effective_occupancy}/{availability.capacity}</div>}
      {error && <div className="info-strip error-strip" role="alert" style={{ marginTop: 13 }}>{error}</div>}
    </form></Modal>}
    {cancelItem && <Modal title="Cancelar reserva" onClose={() => setCancelItem(null)}><p>¿Cancelar la reserva #{cancelItem.id}? Se conservará en el historial.</p><div className="form-actions"><button className="button button-secondary" onClick={() => setCancelItem(null)}>Volver</button><button className="button button-danger" onClick={cancel}>Cancelar reserva</button></div></Modal>}{notice}
  </div>;
}
