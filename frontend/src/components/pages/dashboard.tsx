"use client";
import Link from "next/link";
import { useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { ArrowUpRight, Bike, CalendarDays, CarFront, ParkingSquare, Users, Activity, AlertTriangle, Building2, CheckCircle2 } from "lucide-react";
import { api, bicycleSchema, dateTime, listSchema, lotSchema, occupancySchema, reservationSchema, userSchema, vehicleSchema, type User } from "@/lib/api";
import { Empty, ErrorBox, Heading, Loading, Metric, Panel, Status } from "../ui";
import { GuardPage } from "./guard";
import { ManagerPage } from "./manager";

export function Dashboard({ user }: { user: User }) {
  if (user.roles.includes("GUARD")) return <GuardPage/>;
  if (user.roles.includes("MANAGER")) return <ManagerPage/>;
  return <PersonalDashboard user={user}/>;
}

function PersonalDashboard({ user }: { user: User }) {
  const [assetType, setAssetType] = useState<"PARKING" | "BICYCLE">("PARKING");
  const lots = useQuery({ queryKey: ["lots"], queryFn: () => api("parking-lots", { schema: listSchema(lotSchema) }) });
  const vehicles = useQuery({ queryKey: ["vehicles"], queryFn: () => api("vehicles", { schema: listSchema(vehicleSchema) }) });
  const bicycles = useQuery({ queryKey: ["bicycles"], queryFn: () => api("bicycles", { schema: listSchema(bicycleSchema) }) });
  const reservations = useQuery({ queryKey: ["reservations"], queryFn: () => api("reservations", { schema: listSchema(reservationSchema) }), refetchInterval: 5000 });
  const users = useQuery({ queryKey: ["admin-users"], enabled: user.roles.includes("ADMIN"), queryFn: () => api("users", { schema: listSchema(userSchema) }) });
  const report = useQuery({ queryKey: ["admin-report-summary"], enabled: user.roles.includes("ADMIN"), queryFn: () => api<{ active_users: number; active_campuses: number; active_lots: number; capacity: number; estimated_occupancy: number; occupancy_is_estimated: boolean; events_today: number; open_incidents: number; reservations_by_status: Record<string, number> }>("admin/reports/summary"), refetchInterval: 5000 });
  const occupancy = useQuery({ queryKey: ["user-occupancy-snapshots", lots.data?.map((lot) => lot.id)], enabled: user.roles.includes("USER") && !!lots.data?.length, queryFn: async () => Promise.all((lots.data || []).filter((lot) => lot.is_active && lot.operational_status === "OPEN").map(async (lot) => ({ lot, snapshot: await api(`parking-lots/${lot.id}/occupancy`, { schema: occupancySchema }) }))), refetchInterval: 5000 });
  if (lots.isPending || vehicles.isPending || bicycles.isPending || reservations.isPending) return <Loading/>;
  if (lots.error || vehicles.error || bicycles.error || reservations.error) return <ErrorBox error={lots.error || vehicles.error || bicycles.error || reservations.error}/>;
  const upcoming = (reservations.data || []).filter((item) => item.status === "CONFIRMED" && new Date(item.ends_at) > new Date());
  const isAdmin = user.roles.includes("ADMIN");
  const adminReport = report.data;
  const activeLots = (lots.data || []).filter((lot) => lot.is_active && lot.operational_status === "OPEN");
  const parkingLots = activeLots.filter((lot) => lot.kind !== "BICYCLE");
  const bicycleLots = activeLots.filter((lot) => lot.kind === "BICYCLE");
  const selectedPool = assetType === "PARKING" ? parkingLots : bicycleLots;
  const selectedLot = selectedPool[0];
  const selectedOccupancy = occupancy.data?.find((item) => item.lot.id === selectedLot?.id)?.snapshot;
  const freeCapacity = selectedOccupancy?.unreserved_capacity;
  const occupancyPercent = selectedOccupancy?.capacity ? Math.min(100, Math.round(selectedOccupancy.effective / selectedOccupancy.capacity * 100)) : 0;
  const nextReservation = upcoming.sort((left, right) => left.starts_at.localeCompare(right.starts_at))[0];
  if (!isAdmin) return <div className="stack user-dashboard">
    <Heading kicker="MI MOVILIDAD" title={`Hola, ${user.full_name.split(" ")[0]}`} description="Tu información de movilidad en el campus."/>
    {occupancy.error && <ErrorBox error={occupancy.error}/>}
    <Panel className="user-availability-card"><div className="availability-heading"><div><span className="eyebrow">DISPONIBILIDAD ACTUAL</span><h2>{selectedLot?.name || (assetType === "PARKING" ? "Estacionamiento" : "Bicicletero")}</h2><p>{selectedLot ? "Estimación basada en los registros de CampusMove" : "No hay recintos abiertos disponibles para mostrar."}</p></div><span className="availability-type-icon">{assetType === "PARKING" ? <ParkingSquare size={27}/> : <Bike size={27}/>}</span></div>
      <div className="availability-toggle" role="group" aria-label="Tipo de recinto"><button className={assetType === "PARKING" ? "selected" : ""} onClick={() => setAssetType("PARKING")}><CarFront size={16}/> Vehículo</button><button className={assetType === "BICYCLE" ? "selected" : ""} onClick={() => setAssetType("BICYCLE")}><Bike size={16}/> Bicicleta</button></div>
      {selectedLot && <div className="availability-number"><strong>{freeCapacity ?? "—"}</strong><span>cupos libres</span><small>{selectedOccupancy ? `${selectedOccupancy.effective} / ${selectedOccupancy.capacity} cupos ocupados · ${occupancyPercent}%` : "Consultando disponibilidad…"}</small><div className="progress-track"><div className="progress-fill" style={{ width: `${occupancyPercent}%` }}/></div></div>}
        <div className="user-primary-actions"><Link className="button button-primary button-full" href={selectedLot ? "/reservations" : "/lots"}><CalendarDays size={17}/> Reservar estacionamiento</Link><Link className="button button-secondary" href="/lots">Ver recintos <ArrowUpRight size={15}/></Link></div>
    </Panel>
    <div className="user-shortcuts"><Link href="/vehicles"><CarFront size={18}/><span>Mis vehículos</span><ArrowUpRight size={14}/></Link><Link href="/bicycles"><Bike size={18}/><span>Mis bicicletas</span><ArrowUpRight size={14}/></Link><Link href="/reservations"><CalendarDays size={18}/><span>Mis reservas</span><ArrowUpRight size={14}/></Link><Link href="/reservations"><Activity size={18}/><span>Historial de accesos</span><ArrowUpRight size={14}/></Link></div>
    <Panel title="Próxima reserva" subtitle="Tu siguiente reserva confirmada">{nextReservation ? <div className="user-next-reservation"><span className="next-reservation-icon"><CheckCircle2 size={19}/></span><div><strong>{lots.data?.find((lot) => lot.id === nextReservation.parking_lot_id)?.name || `Recinto #${nextReservation.parking_lot_id}`}</strong><span>{dateTime(nextReservation.starts_at)}</span><span>Hasta {dateTime(nextReservation.ends_at)}</span></div><Status value={nextReservation.status}/></div> : <Empty title="Sin reservas próximas" text="Cuando reserves un espacio, lo verás aquí."/>}</Panel>
    <div className="grid-two user-resource-summary"><Panel title="Mis medios de transporte" subtitle="Vehículos y bicicletas registrados"><div className="kpi-line"><span><CarFront size={17}/> Vehículos activos</span><strong>{vehicles.data?.filter((item) => item.is_active).length || 0}</strong></div><div className="kpi-line"><span><Bike size={17}/> Bicicletas activas</span><strong>{bicycles.data?.filter((item) => item.is_active).length || 0}</strong></div><div className="form-actions"><Link className="button button-secondary" href="/vehicles">Gestionar mis recursos</Link></div></Panel><Panel title="Bicicleteros" subtitle="Disponibilidad estimada">{bicycleLots.length ? bicycleLots.slice(0, 3).map((lot) => { const snapshot = occupancy.data?.find((item) => item.lot.id === lot.id)?.snapshot; return <div className="kpi-line" key={lot.id}><span><Bike size={17}/> {lot.name}</span><strong>{snapshot?.unreserved_capacity ?? "—"} libres</strong></div>; }) : <Empty title="Sin bicicleteros disponibles"/>}</Panel></div>
  </div>;
  return <div className="stack">
    <Heading kicker={isAdmin ? "PANEL INSTITUCIONAL" : "MI MOVILIDAD"} title={isAdmin ? "Administración" : `Hola, ${user.full_name.split(" ")[0]}`} description={isAdmin ? "Gestiona usuarios, campus, estacionamientos y operación de accesos." : "Consulta recintos, organiza tus reservas y gestiona tus medios de transporte."}/>
    {!isAdmin && <div className="hero-card"><small>PLATAFORMA DE MOVILIDAD UCT</small><h2>Tu campus, siempre en movimiento.</h2><p>Encuentra estacionamientos y bicicleteros, administra tus vehículos y revisa tus próximas reservas.</p>
      <div className="hero-actions"><Link className="button" href="/reservations">Reservar estacionamiento <ArrowUpRight size={15}/></Link><Link className="button" href="/lots">Ver recintos <ParkingSquare size={15}/></Link></div></div>}
    {isAdmin ? <div className="grid-four">
      <Metric label="Usuarios" value={adminReport?.active_users ?? users.data?.length ?? "…"} icon={<Users size={22}/>} footer="Cuentas activas"/>
      <Metric label="Recintos" value={adminReport?.active_lots ?? "…"} icon={<ParkingSquare size={22}/>} footer={`${adminReport?.active_campuses ?? 0} campus activos`}/>
      <Metric label="Ocupación estimada" value={adminReport ? `${adminReport.estimated_occupancy} / ${adminReport.capacity}` : "…"} icon={<CarFront size={22}/>} footer="Calculada desde eventos y sesiones"/>
      <Metric label="Accesos hoy" value={adminReport?.events_today ?? "…"} icon={<Activity size={22}/>} footer={`${adminReport?.open_incidents ?? 0} incidencias abiertas`}/>
    </div> : <div className="grid-four"><Metric label="Recintos visibles" value={lots.data?.length || 0} icon={<ParkingSquare size={22}/>}/><Metric label="Próximas reservas" value={upcoming.length} icon={<CalendarDays size={22}/>}/><Metric label="Mis vehículos" value={vehicles.data?.filter((item) => item.is_active).length || 0} icon={<CarFront size={22}/>}/><Metric label="Mis bicicletas" value={bicycles.data?.filter((item) => item.is_active).length || 0} icon={<Bike size={22}/>}/></div>}
    {!isAdmin && <div className="dashboard-shortcuts" aria-label="Accesos rápidos"><Link href="/vehicles"><CarFront size={17}/> Mis vehículos <ArrowUpRight size={14}/></Link><Link href="/bicycles"><Bike size={17}/> Mis bicicletas <ArrowUpRight size={14}/></Link><Link href="/reservations"><CalendarDays size={17}/> Mi historial de accesos <ArrowUpRight size={14}/></Link></div>}
    {!isAdmin && <div className="grid-two"><Panel title="Próximas reservas" subtitle="Confirmadas y vigentes" action={<Link href="/reservations" className="button button-ghost button-small">Ver todas <ArrowUpRight size={13}/></Link>}>
      {upcoming.length ? upcoming.slice(0, 5).map((item) => <div className="kpi-line" key={item.id}><div><strong>{lots.data?.find((lot) => lot.id === item.parking_lot_id)?.name || `Recinto #${item.parking_lot_id}`}</strong><div className="muted small">{dateTime(item.starts_at)}</div></div><Status value={item.status}/></div>) : <Empty title="Sin reservas próximas" text="Puedes crear una reserva desde el módulo Mis reservas."/>}
    </Panel><Panel title="Recintos disponibles" subtitle="Según tus permisos actuales" action={<Link href="/lots" className="button button-ghost button-small">Explorar <ArrowUpRight size={13}/></Link>}>
      {lots.data?.length ? lots.data.slice(0, 5).map((lot) => <div className="kpi-line" key={lot.id}><div><strong>{lot.name}</strong><div className="muted small">{lot.kind === "BICYCLE" ? "Bicicletero" : "Estacionamiento"} · {lot.capacity} cupos</div></div><Status value={lot.operational_status}/></div>) : <Empty title="Sin recintos visibles"/>}
    </Panel></div>}
    {isAdmin && <><Panel title="Actividad institucional" subtitle="Resumen operativo conectado a PostgreSQL. La ocupación se estima con sesiones y observaciones registradas.">{report.error ? <ErrorBox error={report.error}/> : adminReport ? <div className="grid-four"><Metric label="Campus" value={adminReport.active_campuses} icon={<Building2 size={20}/>}/><Metric label="Incidencias abiertas" value={adminReport.open_incidents} icon={<AlertTriangle size={20}/>}/><Metric label="Reservas confirmadas" value={adminReport.reservations_by_status.CONFIRMED || 0} icon={<CalendarDays size={20}/>}/><Metric label="Usuarios listados" value={users.data?.length ?? "…"} footer="Directorio disponible"/></div> : <Loading/>}</Panel><div className="dashboard-shortcuts"><Link href="/campuses"><Building2 size={17}/> Campus <ArrowUpRight size={14}/></Link><Link href="/admin-lots"><ParkingSquare size={17}/> Estacionamientos y accesos <ArrowUpRight size={14}/></Link><Link href="/users"><Users size={17}/> Usuarios y roles <ArrowUpRight size={14}/></Link><Link href="/admin-assets"><CarFront size={17}/> Recursos <ArrowUpRight size={14}/></Link><Link href="/admin-reservations"><CalendarDays size={17}/> Reservas <ArrowUpRight size={14}/></Link><Link href="/integrations"><Building2 size={17}/> Cámaras e integraciones <ArrowUpRight size={14}/></Link><Link href="/simulator"><Activity size={17}/> Simulador de acceso <ArrowUpRight size={14}/></Link><Link href="/audit"><Activity size={17}/> Auditoría <ArrowUpRight size={14}/></Link></div></>}
  </div>;
}
