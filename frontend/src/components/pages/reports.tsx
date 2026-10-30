"use client";
import { useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { api, campusSchema, listSchema, lotSchema } from "@/lib/api";
import { ErrorBox, Field, Heading, Panel } from "../ui";

type Report = {
  simulation_included: boolean;
  events: Record<string, number>;
  confirmed_movements: { entries: number; exits: number };
  reservations: Record<string, number>;
  by_hour_utc: { hour: string; entries: number; exits: number }[];
  peak_hours_utc: { hour: string; entries: number; exits: number }[];
  utilization: { snapshots_recorded: number; average_recorded_occupancy: number | null; maximum_recorded_occupancy: number | null; average_utilization_percent: number | null; maximum_utilization_percent: number | null; note: string };
  occupancy_observations: { parking_lot_id: number; count: number; source: string; observed_at: string }[];
  occupancy_history: { parking_lot_id: number; count: number; source: string; observed_at: string }[];
};

const eventLabels: Record<string, string> = {
  entries: "Entradas detectadas",
  exits: "Salidas detectadas",
  denied: "Accesos rechazados",
  visitors: "Ingresos de visitantes",
  bicycle: "Accesos de bicicletas",
};
const reservationLabels: Record<string, string> = {
  used: "Reservas utilizadas",
  no_show: "Inasistencias a reservas",
};
const sourceLabels: Record<string, string> = {
  SIMULATOR: "Simulación vehicular",
  SMART_CAMPUS: "Smart Campus institucional",
  SMART_CAMPUS_MOCK: "Smart Campus simulado",
  MANUAL_RECONCILIATION: "Conciliación manual",
  MANUAL: "Registro manual",
};
const labelFor = (value: string, labels: Record<string, string>) => labels[value] || value.replaceAll("_", " ").toLocaleLowerCase("es-CL").replace(/^./, (char) => char.toLocaleUpperCase("es-CL"));
const localDateTime = (value: string) => new Date(value).toLocaleString("es-CL", { dateStyle: "short", timeStyle: "short" });

export function ReportsPage() {
  const now = new Date();
  const [start, setStart] = useState(new Date(now.getTime() - 7 * 86400000).toISOString().slice(0, 16));
  const [end, setEnd] = useState(now.toISOString().slice(0, 16));
  const [campusId, setCampusId] = useState("");
  const [parkingLotId, setParkingLotId] = useState("");
  const [report, setReport] = useState<Report | null>(null);
  const [error, setError] = useState("");
  const campuses = useQuery({ queryKey: ["report-campuses"], queryFn: () => api("campuses", { schema: listSchema(campusSchema) }) });
  const lots = useQuery({ queryKey: ["report-parking-lots"], queryFn: () => api("parking-lots", { schema: listSchema(lotSchema) }) });
  const availableLots = (lots.data || []).filter((lot) => !campusId || String(lot.campus_id) === campusId);

  async function load() {
    setError("");
    setReport(null);
    if (new Date(start) >= new Date(end)) {
      setError("La fecha de inicio debe ser anterior a la fecha de término.");
      return;
    }
    const params = new URLSearchParams({ start: new Date(start).toISOString(), end: new Date(end).toISOString() });
    if (campusId) params.set("campus_id", campusId);
    if (parkingLotId) params.set("parking_lot_id", parkingLotId);
    try { setReport(await api<Report>(`admin/reports/operations?${params}`)); }
    catch (cause) { setError(cause instanceof Error ? cause.message : "No se pudo cargar el reporte."); }
  }

  return <div className="stack">
    <Heading kicker="ANÁLISIS INSTITUCIONAL" title="Reportes operacionales" description="Consulta movimientos, reservas y ocupación según el período, campus y recinto que quieras revisar."/>
    <Panel title="Filtros del reporte" subtitle="Selecciona un período y limita los resultados a toda la universidad, un campus o un recinto específico.">
      <div className="form-grid">
        <Field label="Campus"><select value={campusId} onChange={(event) => { setCampusId(event.target.value); setParkingLotId(""); }}><option value="">Todos los campus</option>{campuses.data?.map((campus) => <option key={campus.id} value={campus.id}>{campus.name}</option>)}</select></Field>
        <Field label="Estacionamiento o bicicletero"><select value={parkingLotId} onChange={(event) => setParkingLotId(event.target.value)} disabled={lots.isPending || availableLots.length === 0}><option value="">Todos los recintos del campus</option>{availableLots.map((lot) => <option key={lot.id} value={lot.id}>{lot.name}</option>)}</select></Field>
        <Field label="Desde"><input type="datetime-local" value={start} onChange={(event) => setStart(event.target.value)}/></Field>
        <Field label="Hasta"><input type="datetime-local" value={end} onChange={(event) => setEnd(event.target.value)}/></Field>
      </div>
      {(campuses.error || lots.error) && <ErrorBox error={campuses.error || lots.error!}/>}
      <div className="form-actions"><button className="button button-primary" onClick={load}>Generar reporte</button><span className="muted small">Los resultados se consultan desde PostgreSQL y respetan los filtros seleccionados.</span></div>
      {error && <p role="alert" className="error-text">{error}</p>}
    </Panel>
    {report && <>
      <div className="info-strip">{report.simulation_included ? "Este informe incluye eventos simulados, identificados por su origen; no representan una conexión física." : "Este informe no incluye datos de simulación."}</div>
      <div className="grid-four">{Object.entries(report.events).map(([key, value]) => <div className="panel metric" key={key}><span className="metric-label">{labelFor(key, eventLabels)}</span><div className="metric-value">{value}</div></div>)}{Object.entries(report.reservations).map(([key, value]) => <div className="panel metric" key={key}><span className="metric-label">{labelFor(key, reservationLabels)}</span><div className="metric-value">{value}</div></div>)}<div className="panel metric"><span className="metric-label">Pasos confirmados</span><div className="metric-value">{report.confirmed_movements.entries + report.confirmed_movements.exits}</div><div className="metric-footer">{report.confirmed_movements.entries} entradas · {report.confirmed_movements.exits} salidas</div></div></div>
      <Panel title="Movimientos confirmados por hora (UTC)"><div className="table-scroll"><table className="data-table"><thead><tr><th>Hora</th><th>Entradas</th><th>Salidas</th></tr></thead><tbody>{report.by_hour_utc.map((row) => <tr key={row.hour}><td>{row.hour}</td><td>{row.entries}</td><td>{row.exits}</td></tr>)}</tbody></table></div>{!report.by_hour_utc.length && <p className="muted">No hay pasos confirmados en este período.</p>}</Panel>
      <Panel title="Horas de mayor actividad"><div className="grid-three">{report.peak_hours_utc.map((row) => <div className="metric" key={row.hour}><span className="metric-label">{row.hour}</span><div className="metric-value">{row.entries + row.exits}</div><div className="metric-footer">{row.entries} entradas · {row.exits} salidas</div></div>)}</div>{!report.peak_hours_utc.length && <p className="muted">No hay movimientos confirmados para calcular horas de mayor actividad.</p>}</Panel>
      <Panel title="Ocupación observada"><p>{report.utilization.snapshots_recorded ? `Ocupación promedio: ${report.utilization.average_recorded_occupancy}; máximo registrado: ${report.utilization.maximum_recorded_occupancy}; utilización promedio: ${report.utilization.average_utilization_percent}%; máximo: ${report.utilization.maximum_utilization_percent}%.` : "Todavía no hay observaciones históricas; no se inventan datos para completar el informe."}</p><p className="muted small">Los valores se calculan solo con observaciones y pasos confirmados que están guardados.</p>{report.occupancy_history.length > 0 && <div className="table-scroll"><table className="data-table"><thead><tr><th>Recinto</th><th>Ocupación</th><th>Fuente</th><th>Fecha y hora</th></tr></thead><tbody>{report.occupancy_history.map((row, index) => <tr key={`${row.parking_lot_id}-${index}`}><td>{lots.data?.find((lot) => lot.id === row.parking_lot_id)?.name || `Recinto #${row.parking_lot_id}`}</td><td>{row.count}</td><td>{labelFor(row.source, sourceLabels)}</td><td>{localDateTime(row.observed_at)}</td></tr>)}</tbody></table></div>}</Panel>
      <Panel title="Conciliaciones de ocupación"><div className="table-scroll"><table className="data-table"><thead><tr><th>Recinto</th><th>Conteo registrado</th><th>Origen</th><th>Fecha y hora</th></tr></thead><tbody>{report.occupancy_observations.map((row, index) => <tr key={`${row.parking_lot_id}-${index}`}><td>{lots.data?.find((lot) => lot.id === row.parking_lot_id)?.name || `Recinto #${row.parking_lot_id}`}</td><td>{row.count}</td><td>{labelFor(row.source, sourceLabels)}</td><td>{localDateTime(row.observed_at)}</td></tr>)}</tbody></table></div>{!report.occupancy_observations.length && <p className="muted">No hay conciliaciones en este período.</p>}</Panel>
    </>}
  </div>;
}
