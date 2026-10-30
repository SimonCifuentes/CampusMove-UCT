"use client";
import Link from "next/link";
import { useState, type CSSProperties } from "react";
import { useQuery } from "@tanstack/react-query";
import {
  Activity, ArrowUpRight, Bell, Bike, CalendarDays, Camera,
  CarFront, CheckCircle2, ChevronDown, Clock3, Database, DoorOpen, Fence, Lightbulb,
  Link2, MapPin, ParkingSquare, QrCode, Server, ShieldCheck, Users,
} from "lucide-react";
import {
  api, bicycleSchema, campusSchema, dateTime, listSchema, lotSchema, occupancySchema,
  reservationSchema, userSchema, vehicleSchema, type User,
} from "@/lib/api";
import { Empty, ErrorBox, Field, Heading, Loading, Metric, Modal, Panel, Status, useNotice } from "../ui";
import { GuardPage } from "./guard";
import { ManagerPage } from "./manager";

type AdminSummary = {
  active_users: number;
  active_campuses: number;
  active_lots: number;
  capacity: number;
  estimated_occupancy: number;
  occupancy_is_estimated: boolean;
  events_today: number;
  open_incidents: number;
  reservations_by_status: Record<string, number>;
};
type HourRow = { hour: string; entries: number; exits: number };
type OperationsReport = {
  simulation_included: boolean;
  events: { entries: number; exits: number; denied: number; visitors: number; bicycle: number };
  confirmed_movements: { entries: number; exits: number };
  reservations: { used: number; no_show: number };
  by_hour_utc: HourRow[];
  peak_hours_utc: HourRow[];
  utilization: {
    snapshots_recorded: number;
    average_recorded_occupancy: number | null;
    maximum_recorded_occupancy: number | null;
    average_utilization_percent: number | null;
    maximum_utilization_percent: number | null;
    note: string;
  };
  occupancy_history: { parking_lot_id: number; count: number; source: string; observed_at: string }[];
};
type AuditEntry = {
  id: number;
  actor_user_id: number | null;
  action: string;
  resource_type: string;
  resource_id: string;
  details: Record<string, unknown>;
  created_at: string;
};
type IntegrationStatus = { mode: string; read_only: boolean; connection_checked: boolean; live_lpr_ingestion: boolean; physical_barrier_control: boolean };

const previewHours = [
  { label: "08:00", entries: 24, exits: 9 }, { label: "09:00", entries: 53, exits: 18 },
  { label: "10:00", entries: 61, exits: 15 }, { label: "12:00", entries: 43, exits: 18 },
  { label: "16:00", entries: 37, exits: 14 }, { label: "18:00", entries: 22, exits: 13 },
  { label: "20:00", entries: 12, exits: 8 },
];
const previewActivity = [
  { time: "Hoy, 11:24", event: "Acceso permitido", actor: "María González", detail: "Estacionamiento Central", tone: "success" },
  { time: "Hoy, 11:18", event: "Usuario creado", actor: "Administración", detail: "Cuenta de movilidad", tone: "success" },
  { time: "Hoy, 10:56", event: "Acceso denegado", actor: "Revisión de guardia", detail: "Patente no autorizada", tone: "danger" },
  { time: "Hoy, 10:42", event: "Dispositivo sin señal", actor: "Sistema", detail: "Cámara de acceso norte", tone: "warning" },
  { time: "Hoy, 10:15", event: "Rol actualizado", actor: "Administración", detail: "Permisos de usuario", tone: "success" },
];

export function Dashboard({ user }: { user: User }) {
  if (user.roles.includes("GUARD")) return <GuardPage/>;
  if (user.roles.includes("MANAGER")) return <ManagerPage/>;
  if (user.roles.includes("ADMIN")) return <AdminDashboard/>;
  return <PersonalDashboard user={user}/>;
}

function PersonalDashboard({ user }: { user: User }) {
  const [assetType, setAssetType] = useState<"PARKING" | "BICYCLE">("PARKING");
  const [selectedLotId, setSelectedLotId] = useState("");
  const [selectedBicycleId, setSelectedBicycleId] = useState("");
  const [qrResult, setQrResult] = useState<{ identifier: string; svg: string; expiresAt: string } | null>(null);
  const [qrBusy, setQrBusy] = useState(false);
  const { notify, notice } = useNotice();
  const lots = useQuery({ queryKey: ["lots"], queryFn: () => api("parking-lots", { schema: listSchema(lotSchema) }) });
  const campuses = useQuery({ queryKey: ["campuses"], queryFn: () => api("campuses", { schema: listSchema(campusSchema) }) });
  const vehicles = useQuery({ queryKey: ["vehicles"], queryFn: () => api("vehicles", { schema: listSchema(vehicleSchema) }) });
  const bicycles = useQuery({ queryKey: ["bicycles"], queryFn: () => api("bicycles", { schema: listSchema(bicycleSchema) }) });
  const reservations = useQuery({ queryKey: ["reservations"], queryFn: () => api("reservations", { schema: listSchema(reservationSchema) }), refetchInterval: 30_000 });
  const occupancy = useQuery({
    queryKey: ["user-occupancy-snapshots", lots.data?.map((lot) => lot.id)],
    enabled: !!lots.data?.length,
    queryFn: async () => Promise.all((lots.data || []).filter((lot) => lot.is_active && lot.operational_status === "OPEN").map(async (lot) => ({
      lot, snapshot: await api(`parking-lots/${lot.id}/occupancy`, { schema: occupancySchema }),
    }))),
    refetchInterval: 15_000,
  });
  if (lots.isPending || campuses.isPending || vehicles.isPending || bicycles.isPending || reservations.isPending) return <Loading/>;
  if (lots.error || campuses.error || vehicles.error || bicycles.error || reservations.error) return <ErrorBox error={lots.error || campuses.error || vehicles.error || bicycles.error || reservations.error}/>;
  const upcoming = (reservations.data || []).filter((item) => item.status === "CONFIRMED" && new Date(item.ends_at) > new Date());
  const activeLots = (lots.data || []).filter((lot) => lot.is_active && lot.operational_status === "OPEN");
  const parkingLots = activeLots.filter((lot) => lot.kind !== "BICYCLE");
  const bicycleLots = activeLots.filter((lot) => lot.kind === "BICYCLE");
  const selectedPool = assetType === "PARKING" ? parkingLots : bicycleLots;
  const selectedLot = selectedPool.find((lot) => String(lot.id) === selectedLotId) || selectedPool[0];
  const selectedCampusName = selectedLot
    ? campuses.data?.find((campus) => campus.id === selectedLot.campus_id)?.name || `Campus #${selectedLot.campus_id}`
    : null;
  const selectedOccupancy = occupancy.data?.find((item) => item.lot.id === selectedLot?.id)?.snapshot;
  const freeCapacity = selectedOccupancy?.unreserved_capacity;
  const occupancyPercent = selectedOccupancy?.capacity ? Math.min(100, Math.round(selectedOccupancy.effective / selectedOccupancy.capacity * 100)) : 0;
  const nextReservation = upcoming.sort((left, right) => left.starts_at.localeCompare(right.starts_at))[0];
  const activeBicycles = (bicycles.data || []).filter((item) => item.is_active);
  const selectedBicycle = activeBicycles.find((item) => String(item.id) === selectedBicycleId) || activeBicycles[0];
  const activeVehicles = (vehicles.data || []).filter((item) => item.is_active);
  const hasAsset = assetType === "PARKING" ? activeVehicles.length > 0 : activeBicycles.length > 0;
  const reserveHref = !hasAsset ? (assetType === "PARKING" ? "/vehicles" : "/bicycles")
    : selectedLot?.reservations_enabled ? `/reservations?parking_lot_id=${selectedLot.id}` : "/lots";
  const reserveLabel = !hasAsset ? `Registra ${assetType === "PARKING" ? "un vehículo" : "una bicicleta"} para reservar`
    : selectedLot?.reservations_enabled ? `Reservar en ${selectedLot.name}` : "Ver recintos y políticas";
  async function issueQr() {
    if (!selectedBicycle) return;
    setQrBusy(true);
    try {
      const result = await api<{ qr_svg: string; expires_at: string }>(`bicycles/${selectedBicycle.id}/qr-credentials`, {
        method: "POST", body: { valid_hours: 24 },
      });
      setQrResult({ identifier: selectedBicycle.identifier, svg: result.qr_svg, expiresAt: result.expires_at });
      notify("QR seguro listo. La credencial anterior de esta bicicleta fue revocada si seguía vigente.");
    } catch (cause) { notify(cause instanceof Error ? cause.message : "No se pudo generar el QR.", true); }
    finally { setQrBusy(false); }
  }
  return <div className="stack user-dashboard">
    <Heading kicker="MI MOVILIDAD" title={`Hola, ${user.full_name.split(" ")[0]}`} description="Tu información de movilidad en el campus."/>
    {occupancy.error && <ErrorBox error={occupancy.error}/>}
    <Panel className="user-availability-card"><div className="availability-heading"><div><span className="eyebrow">DISPONIBILIDAD ACTUAL</span><h2>{selectedLot?.name || (assetType === "PARKING" ? "Estacionamiento" : "Bicicletero")}</h2>{selectedLot ? <div className="availability-context"><span className="availability-campus"><MapPin size={13}/>Campus: <strong>{selectedCampusName}</strong></span><span className="availability-source">Cupos estimados por CampusMove</span></div> : <p>No hay recintos abiertos disponibles para mostrar.</p>}</div><span className="availability-type-icon">{assetType === "PARKING" ? <ParkingSquare size={27}/> : <Bike size={27}/>}</span></div>
      <div className="availability-toggle" role="group" aria-label="Tipo de recinto"><button className={assetType === "PARKING" ? "selected" : ""} onClick={() => { setAssetType("PARKING"); setSelectedLotId(""); }}><CarFront size={16}/> Vehículo</button><button className={assetType === "BICYCLE" ? "selected" : ""} onClick={() => { setAssetType("BICYCLE"); setSelectedLotId(""); }}><Bike size={16}/> Bicicleta</button></div>
      {selectedPool.length > 0 && <div className="user-lot-picker"><Field label={`Elige ${assetType === "PARKING" ? "estacionamiento" : "bicicletero"}`}><select aria-label="Seleccionar recinto para consultar cupos" value={String(selectedLot?.id ?? "")} onChange={(event) => setSelectedLotId(event.target.value)}>{selectedPool.map((lot) => { const campusName = campuses.data?.find((campus) => campus.id === lot.campus_id)?.name || `Campus #${lot.campus_id}`; return <option key={lot.id} value={lot.id}>{lot.name} · {campusName} · {lot.capacity} cupos</option>; })}</select></Field><span className="user-lot-picker-hint"><MapPin size={13}/>{selectedPool.length > 1 ? "Elige el recinto para consultar sus cupos" : "Único recinto abierto de este tipo"}</span></div>}
      {selectedLot && <div className="availability-number"><strong>{freeCapacity ?? "—"}</strong><span>cupos libres</span><small>{selectedOccupancy ? `${selectedOccupancy.effective} / ${selectedOccupancy.capacity} ocupados · ${occupancyPercent}% de ocupación estimada` : "Consultando disponibilidad…"}</small><div className="progress-track"><div className="progress-fill" style={{ width: `${occupancyPercent}%` }}/></div></div>}
      {!selectedLot && <div className="user-no-lot"><span className="availability-type-icon">{assetType === "PARKING" ? <ParkingSquare size={23}/> : <Bike size={23}/>}</span><div><strong>Sin {assetType === "PARKING" ? "estacionamientos" : "bicicleteros"} abiertos</strong><p>Cuando un recinto esté operativo, podrás consultar aquí sus cupos.</p></div></div>}
      <div className="user-primary-actions"><Link className={`button ${hasAsset && selectedLot?.reservations_enabled ? "button-primary" : "button-secondary"} button-full`} href={selectedLot ? reserveHref : "/lots"}><CalendarDays size={17}/>{selectedLot ? reserveLabel : "Explorar recintos"}</Link><Link className="button button-secondary" href="/lots">Ver todos <ArrowUpRight size={15}/></Link></div>
    </Panel>
    <div className="user-shortcuts"><Link href="/vehicles"><CarFront size={18}/><span>Mis vehículos</span><ArrowUpRight size={14}/></Link><Link href="/bicycles"><Bike size={18}/><span>Mis bicicletas</span><ArrowUpRight size={14}/></Link><Link href="/reservations"><CalendarDays size={18}/><span>Mis reservas</span><ArrowUpRight size={14}/></Link><Link href="/accesses"><DoorOpen size={18}/><span>Historial de accesos</span><ArrowUpRight size={14}/></Link></div>
    <div className="grid-two user-home-panels"><Panel title="Próxima reserva" subtitle="Tu siguiente reserva confirmada">{nextReservation ? <div className="user-next-reservation"><span className="next-reservation-icon"><CheckCircle2 size={19}/></span><div><strong>{lots.data?.find((lot) => lot.id === nextReservation.parking_lot_id)?.name || `Recinto #${nextReservation.parking_lot_id}`}</strong><span>{campuses.data?.find((campus) => campus.id === lots.data?.find((lot) => lot.id === nextReservation.parking_lot_id)?.campus_id)?.name || "Campus UCT"}</span><span>{dateTime(nextReservation.starts_at)} · Hasta {dateTime(nextReservation.ends_at)}</span></div><Status value={nextReservation.status}/></div> : <Empty title="Sin reservas próximas" text="Cuando reserves un espacio, lo verás aquí."/>}</Panel>
      <Panel className="user-qr-card"><div className="user-qr-heading"><div><span className="eyebrow">ACCESO EN BICICLETA</span><h2>Mi acceso QR</h2><p>{selectedBicycle ? `Credencial segura para ${selectedBicycle.identifier}` : "Registra una bicicleta para emitir tu credencial."}</p></div><span className="user-qr-icon"><QrCode size={23}/></span></div>
        {activeBicycles.length > 1 && <Field label="Bicicleta"><select aria-label="Seleccionar bicicleta para emitir QR" value={String(selectedBicycle?.id ?? "")} onChange={(event) => setSelectedBicycleId(event.target.value)}>{activeBicycles.map((item) => <option key={item.id} value={item.id}>{item.identifier}</option>)}</select></Field>}
        <div className="user-qr-actions">{selectedBicycle ? <button className="button button-primary button-full" disabled={qrBusy} onClick={issueQr}><QrCode size={16}/>{qrBusy ? "Generando QR seguro…" : "Mostrar mi QR"}</button> : <Link href="/bicycles" className="button button-secondary button-full">Registrar bicicleta <ArrowUpRight size={15}/></Link>}</div>
        <p className="user-qr-note">Válido por 24 horas. Al generar uno nuevo, se revoca el QR anterior de esta bicicleta.</p>
      </Panel></div>
    <div className="grid-two user-resource-summary"><Panel title="Mis medios de transporte" subtitle="Vehículos y bicicletas registrados"><div className="kpi-line"><span><CarFront size={17}/> Vehículos activos</span><strong>{activeVehicles.length}</strong></div><div className="kpi-line"><span><Bike size={17}/> Bicicletas activas</span><strong>{activeBicycles.length}</strong></div><div className="form-actions"><Link className="button button-secondary" href="/vehicles">Gestionar mis recursos</Link></div></Panel><Panel title="Bicicleteros" subtitle="Disponibilidad estimada">{bicycleLots.length ? bicycleLots.slice(0, 3).map((lot) => { const snapshot = occupancy.data?.find((item) => item.lot.id === lot.id)?.snapshot; const campusName = campuses.data?.find((campus) => campus.id === lot.campus_id)?.name || `Campus #${lot.campus_id}`; return <div className="kpi-line" key={lot.id}><span><Bike size={17}/> <span><strong>{lot.name}</strong><small className="muted small" style={{ display: "block" }}>{campusName}</small></span></span><strong>{snapshot?.unreserved_capacity ?? "—"} libres</strong></div>; }) : <Empty title="Sin bicicleteros disponibles"/>}</Panel></div>
    {qrResult && <Modal title="Tu QR seguro de bicicleta" onClose={() => setQrResult(null)}><div className="user-qr-modal"><p>Muéstralo al personal de acceso para registrar el ingreso de <strong>{qrResult.identifier}</strong>.</p><img width="220" height="220" alt="Código QR seguro de bicicleta" src={`data:image/svg+xml;utf8,${encodeURIComponent(qrResult.svg)}`}/><span className="badge badge-success">Vigente hasta {dateTime(qrResult.expiresAt)}</span><p className="muted small">Este código es temporal y se muestra solo en esta sesión. No compartas una captura.</p></div></Modal>}{notice}
  </div>;
}

function AdminDashboard() {
  const [preview, setPreview] = useState(false);
  const [period] = useState(() => ({
    start: new Date(Date.now() - 7 * 24 * 60 * 60 * 1000).toISOString(),
    end: new Date().toISOString(),
  }));
  const summary = useQuery({ queryKey: ["admin-report-summary"], queryFn: () => api<AdminSummary>("admin/reports/summary"), refetchInterval: 30_000 });
  const users = useQuery({ queryKey: ["admin-users"], queryFn: () => api("users", { schema: listSchema(userSchema) }), refetchInterval: 60_000 });
  const lots = useQuery({ queryKey: ["admin-dashboard-lots"], queryFn: () => api("parking-lots", { schema: listSchema(lotSchema) }), refetchInterval: 60_000 });
  const vehicles = useQuery({ queryKey: ["admin-dashboard-vehicles"], queryFn: () => api("admin/vehicles", { schema: listSchema(vehicleSchema) }), refetchInterval: 60_000 });
  const bicycles = useQuery({ queryKey: ["admin-dashboard-bicycles"], queryFn: () => api("admin/bicycles", { schema: listSchema(bicycleSchema) }), refetchInterval: 60_000 });
  const audit = useQuery({ queryKey: ["admin-dashboard-audit"], queryFn: () => api<AuditEntry[]>("audit-logs?limit=8"), refetchInterval: 30_000 });
  const integration = useQuery({ queryKey: ["admin-integration-status"], queryFn: () => api<IntegrationStatus>("integrations/hikcentral/status"), refetchInterval: 30_000 });
  const report = useQuery({
    queryKey: ["admin-dashboard-operations", period.start, period.end],
    queryFn: () => api<OperationsReport>(`admin/reports/operations?start=${encodeURIComponent(period.start)}&end=${encodeURIComponent(period.end)}`),
    refetchInterval: 60_000,
  });
  const realUsers = users.data?.filter((item) => item.is_active).length ?? summary.data?.active_users ?? 0;
  const realVehicles = vehicles.data?.filter((item) => item.is_active).length ?? 0;
  const realBicycles = bicycles.data?.filter((item) => item.is_active).length ?? 0;
  const realCapacity = summary.data?.capacity ?? 0;
  const realOccupancy = Math.min(summary.data?.estimated_occupancy ?? 0, realCapacity);
  const realPercent = realCapacity ? Math.round(realOccupancy * 100 / realCapacity) : 0;
  const realActivity = (audit.data || []).slice(0, 5).map((item) => ({
    time: dateTime(item.created_at), event: humanizeAction(item.action),
    actor: item.actor_user_id ? `Usuario #${item.actor_user_id}` : "Sistema",
    detail: `${humanizeAction(item.resource_type)} · ${item.resource_id || "—"}`,
    tone: "neutral",
  }));
  const actualHours = (report.data?.by_hour_utc || []).map((item) => ({
    label: new Date(`${item.hour.slice(0, 10)}T${item.hour.slice(11, 16)}:00Z`).toLocaleTimeString("es-CL", { hour: "2-digit", minute: "2-digit" }),
    entries: item.entries, exits: item.exits,
  }));
  const chartHours = preview ? previewHours : actualHours.slice(-7);
  const peak = (report.data?.peak_hours_utc || [])[0];
  const maxMovements = Math.max(1, ...chartHours.map((item) => item.entries + item.exits));
  const activeLots = (lots.data || []).filter((item) => item.is_active);
  const openIncidents = summary.data?.open_incidents ?? 0;
  const integrationMode = integration.data?.mode || "mock";
  const kpis = preview
    ? { users: 4821, vehicles: 2140, bicycles: 684, accesses: 1392 }
    : { users: realUsers, vehicles: realVehicles, bicycles: realBicycles, accesses: summary.data?.events_today ?? 0 };
  const occupied = preview ? 1943 : realOccupancy;
  const capacity = preview ? 2840 : realCapacity;
  const percent = preview ? 68 : realPercent;
  const free = Math.max(0, capacity - occupied);
  const displayHours = chartHours.length ? chartHours : [];
  const activity = preview ? previewActivity : realActivity;
  const today = new Intl.DateTimeFormat("es-CL", { dateStyle: "full" }).format(new Date());

  return <div className={`stack admin-dashboard ${preview ? "admin-preview-mode" : ""}`}>
    <Heading kicker="CAMPUSMOVE · UCT" title="Administrador" description="Gestiona usuarios, espacios, accesos y la operación del sistema."
      actions={<div className="admin-date-chip"><CalendarDays size={16}/><span>Hoy, {today}</span><ChevronDown size={15}/></div>}/>
    <div className="admin-dashboard-toolbar">
      <span className={`admin-data-state ${preview ? "admin-data-state-preview" : ""}`}><span/>{preview ? "VISTA ILUSTRATIVA · CIFRAS DE EJEMPLO" : "DATOS EN VIVO · CAMPUSMOVE"}</span>
      <button className="button button-secondary admin-preview-toggle" onClick={() => setPreview((value) => !value)}>
        <Activity size={15}/>{preview ? "Volver a datos reales" : "Ver muestra visual"}
      </button>
    </div>
    {summary.error && !preview && <ErrorBox error={summary.error}/>}
    <section className="grid-four admin-kpis" aria-label="Indicadores principales">
      <Metric label="Usuarios" value={summary.isPending && !preview ? "…" : kpis.users.toLocaleString("es-CL")} icon={<Users size={23}/>} footer={preview ? "Muestra visual" : `${summary.data?.active_users ?? 0} cuentas activas`}/>
      <Metric label="Vehículos" value={vehicles.isPending && !preview ? "…" : kpis.vehicles.toLocaleString("es-CL")} icon={<CarFront size={23}/>} footer={preview ? "Muestra visual" : "Recursos activos registrados"}/>
      <Metric label="Bicicletas" value={bicycles.isPending && !preview ? "…" : kpis.bicycles.toLocaleString("es-CL")} icon={<Bike size={23}/>} footer={preview ? "Muestra visual" : "Recursos activos registrados"}/>
      <Metric label="Accesos hoy" value={summary.isPending && !preview ? "…" : kpis.accesses.toLocaleString("es-CL")} icon={<Activity size={23}/>} footer={`${openIncidents} incidencias abiertas`}/>
    </section>

    <section className="admin-insight-grid">
      <Panel title="Uso de los espacios" subtitle={preview ? "Ocupación horaria · ejemplo visual" : "Movimientos confirmados en los últimos 7 días"}
        action={<Link href="/reports" className="button button-secondary button-small">Ver reportes <ArrowUpRight size={14}/></Link>}>
        <div className="admin-chart-title"><div><span className="admin-chart-icon"><ParkingSquare size={17}/></span><strong>{activeLots[0]?.name || "Todos los estacionamientos"}</strong></div><span className="muted small">{preview ? "Datos de muestra" : `${report.data?.confirmed_movements.entries ?? 0} entradas · ${report.data?.confirmed_movements.exits ?? 0} salidas`}</span></div>
        {report.isPending && !preview ? <Loading/> : displayHours.length ? <div className="admin-hour-chart" aria-label="Movimientos confirmados por hora">
          {displayHours.map((item) => {
            const total = item.entries + item.exits;
            const entriesWidth = total ? item.entries / total * 100 : 0;
            return <div className="admin-hour-row" key={item.label}><span>{item.label}</span><div className="admin-hour-track" title={`${item.entries} entradas · ${item.exits} salidas`}><div className="admin-hour-total" style={{ width: `${Math.max(4, total / maxMovements * 100)}%` }}><i style={{ width: `${entriesWidth}%` }}/></div></div><strong>{preview ? `${Math.round(total / maxMovements * 100)}%` : total}</strong></div>;
          })}
          <div className="admin-chart-legend"><span><i className="legend-entry"/> Entradas</span><span><i className="legend-exit"/> Salidas</span><small>{preview ? "Cifras de ejemplo, no guardadas" : "Solo pasos confirmados · UTC"}</small></div>
        </div> : <div className="admin-chart-empty"><span className="admin-empty-symbol"><Clock3 size={20}/></span><strong>Aún no hay movimientos históricos</strong><p>El gráfico se completará cuando existan pasos confirmados. No se reconstruyen ni inventan datos pasados.</p></div>}
      </Panel>

      <Panel title="Lectura automática" subtitle="Resumen calculado desde los datos disponibles">
        <div className="admin-insight-card"><span className="admin-insight-symbol"><Activity size={21}/></span>
          <strong>{preview ? "La actividad aumenta entre las 09:00 y las 11:00." : peak ? `La hora con más movimientos es ${peak.hour.slice(11, 16)} UTC.` : "El análisis aparecerá con más movimientos confirmados."}</strong>
          <p>{preview ? "El estacionamiento central supera el 90 % de ocupación en el período de mayor demanda." : report.data?.utilization.snapshots_recorded ? `Utilización media observada: ${report.data.utilization.average_utilization_percent ?? 0}%. Se basa en ${report.data.utilization.snapshots_recorded} observaciones guardadas.` : "Las recomendaciones se basarán en observaciones persistidas; todavía no hay suficiente histórico."}</p>
        </div>
        <div className="admin-recommendation"><span><Lightbulb size={18}/></span><div><strong>Recomendación</strong><p>{preview ? "Considerar habilitar espacios alternativos o comunicar horarios punta." : report.data?.utilization.snapshots_recorded ? "Revisa el módulo de reportes para analizar las horas de mayor demanda." : "Activa la simulación para generar eventos de demostración identificados como simulados."}</p></div></div>
      </Panel>

      <Panel title="Estado del sistema" subtitle="Integraciones y operación">
        <div className="admin-system-list">
          <SystemRow icon={<Server size={17}/>} label="Plataforma" value={summary.data ? "Operativa" : "Comprobando"} ok={!!summary.data}/>
          <SystemRow icon={<Database size={17}/>} label="Base de datos" value={summary.data ? "Conectada" : "Comprobando"} ok={!!summary.data}/>
          <SystemRow icon={<Camera size={17}/>} label="Cámaras" value={integrationMode === "mock" ? "Simuladas" : "Solo lectura"} ok={!!integration.data}/>
          <SystemRow icon={<Fence size={17}/>} label="Barreras" value="Virtuales · modo mock" ok={!!integration.data}/>
          <SystemRow icon={<Link2 size={17}/>} label="HikCentral" value={integrationMode === "mock" ? "Sin conexión física" : "Lectura no verificada"} ok={!!integration.data}/>
        </div>
        <p className="admin-system-note"><ShieldCheck size={14}/> Ninguna acción de este panel opera barreras físicas.</p>
      </Panel>
    </section>

    <section className="admin-lower-grid">
      <Panel title="Actividad reciente" subtitle={preview ? "Ejemplos visuales · no corresponden a eventos almacenados" : "Acciones registradas en la auditoría"}
        action={<Link href="/audit" className="button button-ghost button-small">Ver auditoría <ArrowUpRight size={14}/></Link>}>
        {audit.isPending && !preview ? <Loading/> : activity.length ? <div className="admin-activity-list">
          {activity.map((item, index) => <div className="admin-activity-row" key={`${item.time}-${index}`}>
            <span className={`admin-activity-dot ${"tone" in item ? `tone-${item.tone}` : ""}`}/><span className="admin-activity-time">{item.time}</span><span className="admin-activity-event">{item.event}</span><span className="admin-activity-actor">{item.actor}</span><span className="admin-activity-detail">{item.detail}</span>
          </div>)}
        </div> : <Empty title="Sin actividad reciente" text="Las operaciones aparecerán aquí cuando se registren acciones auditables."/>}
      </Panel>
      <Panel title="Distribución de espacios" subtitle={preview ? "Ejemplo ilustrativo · no es ocupación real" : "Ocupación estimada desde sesiones y observaciones"}>
        <div className="admin-distribution">
          <div className="admin-donut" style={{ "--occupancy": `${percent}%` } as CSSProperties} role="img" aria-label={`${percent}% de ocupación`}><div><strong>{percent}%</strong><span>ocupación</span></div></div>
          <div className="admin-distribution-legend">
            <div><i className="legend-entry"/><span>Ocupados</span><strong>{occupied.toLocaleString("es-CL")}</strong><small>{percent}%</small></div>
            <div><i className="legend-free"/><span>Disponibles</span><strong>{free.toLocaleString("es-CL")}</strong><small>{Math.max(0, 100 - percent)}%</small></div>
            <div><i className="legend-total"/><span>Total</span><strong>{capacity.toLocaleString("es-CL")}</strong><small>100%</small></div>
          </div>
        </div>
        {!preview && <p className="admin-system-note"><ShieldCheck size={14}/> Estimación; el campus no dispone de sensores de cupos.</p>}
      </Panel>
    </section>

    <section className="admin-quick-links" aria-label="Administración">
      <Link href="/users"><Users size={17}/> Usuarios y roles <ArrowUpRight size={14}/></Link>
      <Link href="/admin-lots"><ParkingSquare size={17}/> Estacionamientos <ArrowUpRight size={14}/></Link>
      <Link href="/integrations"><Camera size={17}/> Cámaras e integraciones <ArrowUpRight size={14}/></Link>
      <Link href="/simulator"><Activity size={17}/> Simulador <ArrowUpRight size={14}/></Link>
      <Link href="/reports"><CalendarDays size={17}/> Reportes <ArrowUpRight size={14}/></Link>
      <Link href="/audit"><Bell size={17}/> Auditoría <ArrowUpRight size={14}/></Link>
    </section>
  </div>;
}

function SystemRow({ icon, label, value, ok }: { icon: React.ReactNode; label: string; value: string; ok: boolean }) {
  return <div className="admin-system-row"><span className={`system-led ${ok ? "system-led-on" : ""}`}/><span className="admin-system-icon">{icon}</span><span className="admin-system-label">{label}</span><span className={`admin-system-value ${ok ? "" : "system-value-waiting"}`}>{value}</span></div>;
}

function humanizeAction(value: string) {
  return value.replaceAll("_", " ").replaceAll(".", " · ").toLocaleLowerCase("es-CL").replace(/\b\p{L}/gu, (letter) => letter.toLocaleUpperCase("es-CL"));
}
