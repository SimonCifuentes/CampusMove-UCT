"use client";
import { useQuery } from "@tanstack/react-query";
import { Activity, Camera, CircleOff, DoorOpen, KeyRound, ShieldCheck } from "lucide-react";
import { api } from "@/lib/api";
import { ErrorBox, Heading, Loading, Panel, Status } from "../ui";

type HikCentralStatus = {
  mode: "mock" | "hikcentral-read-only";
  catalog: string;
  read_only: boolean;
  read_configured: boolean;
  connection_checked: boolean;
  live_lpr_ingestion: boolean;
  physical_barrier_control: boolean;
  occupancy_source: string;
  missing_configuration: string[];
};

export function IntegrationsPage() {
  const status = useQuery({ queryKey: ["hikcentral-status"], queryFn: () => api<HikCentralStatus>("integrations/hikcentral/status") });
  return <div className="stack">
    <Heading kicker="ADMINISTRACIÓN" title="Cámaras e integraciones" description="Estado del adaptador y alcance autorizado para HikCentral Artemis."/>
    {status.isPending ? <Loading/> : status.error ? <ErrorBox error={status.error}/> : <>
      <div className="grid-three">
        <div className="panel metric"><span className="metric-label">Modo en ejecución</span><div className="metric-value" style={{ fontSize: 22 }}>{status.data.mode === "mock" ? "Simulación" : "Artemis · lectura"}</div><div className="metric-footer">HIKVISION_MODE</div><span className="metric-icon"><Activity size={20}/></span></div>
        <div className="panel metric"><span className="metric-label">Consulta HikCentral</span><div className="metric-value" style={{ fontSize: 22 }}>{status.data.read_configured ? "Configurada" : "Pendiente"}</div><div className="metric-footer">Conexión real no comprobada</div><span className="metric-icon"><Camera size={20}/></span></div>
        <div className="panel metric"><span className="metric-label">Control físico</span><div className="metric-value" style={{ fontSize: 22 }}>Deshabilitado</div><div className="metric-footer">Requiere autorización institucional</div><span className="metric-icon"><CircleOff size={20}/></span></div>
      </div>
      <Panel title="Estado del adaptador" subtitle={status.data.catalog}>
        <div className="kpi-line"><span>Modo seleccionado</span><Status value={status.data.mode === "mock" ? "SIMULATOR" : "READ_ONLY"}/></div>
        <div className="kpi-line"><span>Ingesta LPR en vivo</span><Status value={status.data.live_lpr_ingestion ? "ACTIVE" : "DISABLED"}/></div>
        <div className="kpi-line"><span>Apertura/cierre de barreras</span><Status value={status.data.physical_barrier_control ? "ACTIVE" : "DISABLED"}/></div>
        <div className="kpi-line"><span>Fuente de ocupación</span><strong>Estimación CampusMove basada en pasos confirmados</strong></div>
        <p className="muted small">No hay sensores de conteo de espacios. El resumen libre/ocupado informado por Artemis no se usa para calcular disponibilidad.</p>
      </Panel>
      <div className="grid-two">
        <Panel title="Lecturas disponibles en el catálogo" subtitle="Consultas preparadas; requieren configuración y autenticación verificadas">
          <div className="kpi-line"><span>Registros de paso ANPR y patente</span><strong>/api/pms/v1/crossRecords/page</strong></div>
          <div className="kpi-line"><span>Movimientos por estacionamiento/pasillo</span><strong>/api/vehicle/v1/parkinglot/passageway/record</strong></div>
          <div className="kpi-line"><span>Vehículos registrados</span><strong>/api/resource/v1/vehicle/vehicleList</strong></div>
          <div className="kpi-line"><span>Estacionamientos y puntos</span><strong>vehicle/parkinglot · resource/acsDoor</strong></div>
        </Panel>
        <Panel title="Requisitos pendientes" subtitle="La cuenta inicial será de solo lectura">
          {status.data.missing_configuration.length ? <ul className="plain-list">{status.data.missing_configuration.map((item) => <li key={item}><KeyRound size={14}/>{item}</li>)}</ul> : <p>La configuración de lectura está presente. La conexión solo se considera validada después de una comprobación institucional explícita.</p>}
          <div className="info-strip warning-strip" style={{ marginTop: 14 }}><ShieldCheck size={16}/> Hospital de Simulación: entradas y salidas. Otros campus: entradas solamente; no se inferirán salidas.</div>
          <div className="info-strip" style={{ marginTop: 10 }}><DoorOpen size={16}/> El catálogo también incluye operaciones para cambiar vehículos, permisos y puertas. Permanecen excluidas del adaptador.</div>
        </Panel>
      </div>
    </>}
  </div>;
}
