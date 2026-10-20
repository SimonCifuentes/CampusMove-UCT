"use client";
import { useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { Search } from "lucide-react";
import { api, availabilitySchema, campusSchema, listSchema, lotSchema, pointSchema, queryString, type Lot } from "@/lib/api";
import { Empty, ErrorBox, Field, Heading, Loading, Panel, Status } from "../ui";

function LotDetails({ lot }: { lot: Lot }) {
  const [starts, setStarts] = useState("");
  const [ends, setEnds] = useState("");
  const [check, setCheck] = useState(false);
  const points = useQuery({ queryKey: ["points", lot.id], queryFn: () => api(`parking-lots/${lot.id}/access-points`, { schema: listSchema(pointSchema) }) });
  const schedule = useQuery({ queryKey: ["schedules", lot.id], queryFn: () => api<{ weekly: { day_of_week: number; opens_at: string; closes_at: string }[] }>(`parking-lots/${lot.id}/schedules`) });
  const availability = useQuery({ queryKey: ["availability", lot.id, starts, ends], enabled: check && !!starts && !!ends,
    queryFn: () => api(`parking-lots/${lot.id}/availability?${queryString({ starts_at: new Date(starts).toISOString(), ends_at: new Date(ends).toISOString() })}`, { schema: availabilitySchema }) });
  return <Panel title={lot.name} subtitle={`${lot.code} · ${lot.kind === "BICYCLE" ? "Bicicletero" : "Estacionamiento"}`} action={<Status value={lot.operational_status}/>}>
    <div className="grid-three"><div><div className="muted small">Capacidad</div><strong>{lot.capacity} cupos</strong></div><div><div className="muted small">Reservables</div><strong>{lot.reservable_capacity} cupos</strong></div><div><div className="muted small">Política</div><Status value={lot.access_policy}/></div></div>
    <p className="muted small" style={{ marginTop: 14 }}>{lot.location || "Ubicación no registrada"} · Visitantes {lot.visitors_enabled ? "permitidos" : "no permitidos"}</p>
    <div className="muted small">Puntos: {points.data?.map((point) => `${point.name} (${point.direction})`).join(", ") || "Sin puntos disponibles"}</div>
    <div className="muted small" style={{ marginTop: 6 }}>Horario: {schedule.data?.weekly.length ? schedule.data.weekly.map((window) => `${["Lu", "Ma", "Mi", "Ju", "Vi", "Sa", "Do"][window.day_of_week]} ${window.opens_at.slice(0, 5)}–${window.closes_at.slice(0, 5)}`).join(" · ") : "Sin horario publicado"}</div>
    <div style={{ borderTop: "1px solid var(--line)", marginTop: 16, paddingTop: 16 }}><strong>Consultar disponibilidad</strong><div className="select-row" style={{ marginTop: 10 }}>
      <Field label="Desde"><input type="datetime-local" value={starts} onChange={(event) => { setStarts(event.target.value); setCheck(false); }}/></Field>
      <Field label="Hasta"><input type="datetime-local" value={ends} onChange={(event) => { setEnds(event.target.value); setCheck(false); }}/></Field>
      <button className="button button-secondary" disabled={!starts || !ends} onClick={() => setCheck(true)}><Search size={15}/> Consultar</button></div>
      {availability.isFetching && <p className="muted small">Consultando…</p>}{availability.error && <ErrorBox error={availability.error}/>}
      {availability.data && <div className="info-strip" style={{ marginTop: 14 }}>{availability.data.is_open_for_interval ? "Abierto" : "Fuera de horario"} · {availability.data.reservable_remaining} cupos reservables · {availability.data.unreserved_capacity} cupos sin reserva</div>}
    </div>
  </Panel>;
}

export function LotsPage() {
  const [campusId, setCampusId] = useState("");
  const [search, setSearch] = useState("");
  const campuses = useQuery({ queryKey: ["campuses"], queryFn: () => api("campuses", { schema: listSchema(campusSchema) }) });
  const lots = useQuery({ queryKey: ["lots"], queryFn: () => api("parking-lots", { schema: listSchema(lotSchema) }) });
  if (campuses.isPending || lots.isPending) return <Loading/>;
  if (campuses.error || lots.error) return <ErrorBox error={campuses.error || lots.error}/>;
  const filtered = (lots.data || []).filter((lot) => (!campusId || lot.campus_id === Number(campusId)) && lot.name.toLowerCase().includes(search.toLowerCase()));
  return <div className="stack"><Heading kicker="INSTALACIONES" title="Estacionamientos y bicicleteros" description="Explora recintos y consulta disponibilidad real por intervalo."/>
    <Panel><div className="toolbar"><select className="search-field" aria-label="Filtrar por campus" value={campusId} onChange={(event) => setCampusId(event.target.value)}><option value="">Todos los campus</option>{campuses.data?.map((item) => <option key={item.id} value={item.id}>{item.name}</option>)}</select><input className="search-field" aria-label="Buscar recinto" placeholder="Buscar recinto" value={search} onChange={(event) => setSearch(event.target.value)}/></div></Panel>
    {filtered.length ? <div className="grid-two">{filtered.map((lot) => <LotDetails key={lot.id} lot={lot}/>)}</div> : <Panel><Empty title="Sin resultados" text="Prueba otro campus o término de búsqueda."/></Panel>}
  </div>;
}
