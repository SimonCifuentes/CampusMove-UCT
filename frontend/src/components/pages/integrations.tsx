"use client";
import { useState } from "react";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { Activity, Camera, CircleOff, DoorOpen, KeyRound, ShieldCheck, Sparkles } from "lucide-react";
import { api, campusSchema, listSchema, lotSchema, pointSchema, dateTime } from "@/lib/api";
import { Empty, ErrorBox, Field, Heading, Loading, Panel, Status, useNotice } from "../ui";
import { z } from "zod";

type HikCentralStatus = {
  mode: string;
  catalog: string;
  read_only: boolean;
  read_configured: boolean;
  connection_checked: boolean;
  live_lpr_ingestion: boolean;
  physical_barrier_control: boolean;
  occupancy_source: string;
  missing_configuration: string[];
};
type SmartStatus = { mode: string; demo_available: boolean; read_only: boolean; network_enabled: boolean; connection_checked: boolean; full_plate_identity_enabled: boolean; physical_barrier_control: boolean; missing_configuration: string[] };
type UCTCamera = { acceso: string; camara: string; punto: string; sentidos: string[]; campus: string };
type SmartCampusCatalog = { success?: boolean; estacionamientos?: UCTCamera[]; torniquetes?: { acceso: string; puerta: string; punto: string; sentido: string }[]; max_dias_por_consulta?: number };
type SmartEvent = { id: number; parking_lot_id: number; access_point_id: number | null; source: string; direction: string; observed_plate: string | null; reading_status: string | null; observed_at: string; authorization_result: string | null; decision_reason: string | null; plate_information: string | null; association_level: string | null; camera_direction: string | null; occupancy_estimate: { status: string; count_after: number | null; reason: string } | null; received_out_of_order: boolean; duplicate_observation_count: number };
type SmartOccupancy = { estimated_occupancy: number; capacity: number; confidence: string; baseline_calibrated: boolean; observations: number; counted_estimates: number; duplicate_observations: number; pending_observations: number; inconsistencies: number; masked_readings: number; null_readings: number; warnings: string[]; history: { event_id: number; count_after: number | null; status: string; received_out_of_order: boolean }[]; reconciliations: { id: number; created_at: string; count: number | null; reason: string | null }[] };
type DirectionDiscovery = {
  source: "SMART_CAMPUS";
  simulation_included: false;
  selected_cameras: string[] | null;
  complete_plate_observations: number;
  matched_camera_sequences: number;
  cameras: { camera: string; total_observations: number; full_plate_observations: number; approaching_observations: number; receding_observations: number; unknown_sense_observations: number; paired_as_first: number; paired_as_later: number; direction_suggestion: string; confidence: string; first_observation_share_percent: number | null }[];
  routes: { first_camera: string; later_camera: string; matched_sequences: number; median_minutes_between_observations: number; approaching_then_receding: number; receding_then_approaching: number; approaching_then_approaching: number; receding_then_receding: number; other_or_unknown: number; sense_combinations: Record<string, number> }[];
  sequence_examples: { vehicle_reference: string; first_camera: string; first_camera_sense: string; first_seen_at: string; later_camera: string; later_camera_sense: string; later_seen_at: string; minutes_between_observations: number }[];
  warnings: string[];
};
const simulationSchema = z.object({ status: z.string(), run: z.object({ id: z.number(), seed: z.number(), speed_percent: z.number(), intensity: z.number(), parking_lot_id: z.number(), parking_lot_name: z.string().nullable(), campus_name: z.string().nullable(), smartcampus_demo: z.object({ enabled: z.boolean(), entry_access_point_id: z.number().nullable(), exit_access_point_id: z.number().nullable(), pending_delivery: z.number() }).passthrough() }).nullable() }).passthrough();
const warningLabels: Record<string, string> = {
  BASELINE_UNCALIBRATED: "Línea base sin calibrar",
  "EXIT_NOT_MAPPED; occupancy may increase without observed exits": "Salida sin configurar: la ocupación podría aumentar sin registrar salidas",
  PENDING_OBSERVATIONS_PRESERVE_LAST_ESTIMATE: "Las observaciones pendientes conservan la última estimación",
  "ESTIMATE_ONLY; no physical passage confirmation is provided by the current contract": "Solo es una estimación; los datos disponibles no confirman el paso físico",
};
const directionLabel = (value: string | null | undefined) => ({ ENTRY: "Entrada", EXIT: "Salida", UNKNOWN: "Sin determinar", acercandose: "Acercándose", alejandose: "Alejándose", sentido_sin_configuracion: "Sentido sin configurar" }[value || ""] || value || "—");
const pointSenseMeaning = (point: { direction: string } | undefined, sense: "acercandose" | "alejandose") => {
  if (sense === "acercandose" && point?.direction === "ENTRY") return "ENTRY";
  if (sense === "acercandose" && point?.direction === "EXIT") return "EXIT";
  return "UNKNOWN";
};
const warningLabel = (value: string) => warningLabels[value] || value.replaceAll("_", " ");
const chileDate = (daysAgo = 0) => new Intl.DateTimeFormat("sv-SE", { timeZone: "America/Santiago" }).format(new Date(Date.now() - daysAgo * 24 * 60 * 60 * 1000));
const cameraCampusLabel = (camera: UCTCamera) => camera.campus || (camera.punto.startsWith("CHS") ? "Hospital de Simulación" : "Campus San Francisco");
const sharedUCTCameraCatalog: UCTCamera[] = [
  { acceso: "ANPR 01", camara: "CSF11 ANPR 01", punto: "CSF11", campus: "Campus San Francisco", sentidos: ["acercandose", "alejandose", "desconocido"] },
  { acceso: "ANPR 02", camara: "CSF11 ANPR 02", punto: "CSF11", campus: "Campus San Francisco", sentidos: ["acercandose", "alejandose", "desconocido"] },
  { acceso: "ANPR 01", camara: "CSF21 ANPR 01", punto: "CSF21", campus: "Campus San Francisco", sentidos: ["acercandose", "alejandose", "desconocido"] },
  { acceso: "ANPR 02", camara: "CSF21 ANPR 02", punto: "CSF21", campus: "Campus San Francisco", sentidos: ["acercandose", "alejandose", "desconocido"] },
  { acceso: "ANPR 01", camara: "CHS01_00 ANPR 01", punto: "CHS01", campus: "Hospital de Simulación", sentidos: ["acercandose", "alejandose", "desconocido"] },
  { acceso: "ANPR 02", camara: "CHS01_00 ANPR 02", punto: "CHS01", campus: "Hospital de Simulación", sentidos: ["acercandose", "alejandose", "desconocido"] },
];

export function IntegrationsPage() {
  const client = useQueryClient(); const { notify, notice } = useNotice();
  const [lotId, setLotId] = useState(""); const [pointId, setPointId] = useState(""); const [scenario, setScenario] = useState("NORMAL"); const [generating, setGenerating] = useState(false);
  const [cameraName, setCameraName] = useState(""); const [desde, setDesde] = useState(""); const [hasta, setHasta] = useState(""); const [syncingReal, setSyncingReal] = useState(false);
  const [additionalCameraMap, setAdditionalCameraMap] = useState<Record<string, string>>({});
  const [directionCameraA, setDirectionCameraA] = useState(""); const [directionCameraB, setDirectionCameraB] = useState("");
  const [directionPointA, setDirectionPointA] = useState(""); const [directionPointB, setDirectionPointB] = useState("");
  const [directionStart, setDirectionStart] = useState(() => chileDate(6)); const [directionEnd, setDirectionEnd] = useState(() => chileDate());
  const [directionWindowMinutes, setDirectionWindowMinutes] = useState("2");
  const [observationSource, setObservationSource] = useState<"SMART_CAMPUS" | "SMART_CAMPUS_MOCK">("SMART_CAMPUS");
  const [cameraAApproach, setCameraAApproach] = useState("UNKNOWN"); const [cameraARecede, setCameraARecede] = useState("UNKNOWN");
  const [cameraBApproach, setCameraBApproach] = useState("UNKNOWN"); const [cameraBRecede, setCameraBRecede] = useState("UNKNOWN");
  const [pointsCatalog, setPointsCatalog] = useState<unknown>(null); const [loadingPointsCatalog, setLoadingPointsCatalog] = useState(false);
  const [analyzingDirections, setAnalyzingDirections] = useState(false);
  const [approachingMeaning, setApproachingMeaning] = useState("UNKNOWN"); const [recedingMeaning, setRecedingMeaning] = useState("UNKNOWN");
  const cameraCatalog = (pointsCatalog as SmartCampusCatalog | null)?.estacionamientos ?? sharedUCTCameraCatalog;
  const selectedDirectionCameraA = cameraCatalog.find((camera) => camera.camara === directionCameraA);
  const [entryCameraId, setEntryCameraId] = useState(""); const [exitCameraId, setExitCameraId] = useState(""); const [entrySense, setEntrySense] = useState(""); const [entryInterpretation, setEntryInterpretation] = useState("UNKNOWN"); const [exitSense, setExitSense] = useState(""); const [exitInterpretation, setExitInterpretation] = useState("UNKNOWN");
  const [trafficIntensity, setTrafficIntensity] = useState("3"); const [readFailure, setReadFailure] = useState("3"); const [duplicates, setDuplicates] = useState("2"); const [masked, setMasked] = useState("18"); const [cameraFailure, setCameraFailure] = useState("1"); const [delayMs, setDelayMs] = useState("0"); const [linkBusy, setLinkBusy] = useState(false);
  const status = useQuery({ queryKey: ["hikcentral-status"], queryFn: () => api<HikCentralStatus>("integrations/hikcentral/status") });
  const smartStatus = useQuery({ queryKey: ["smartcampus-status"], queryFn: () => api<SmartStatus>("integrations/smartcampus/status") });
  const campuses = useQuery({ queryKey: ["smartcampus-campuses"], queryFn: () => api("campuses", { schema: listSchema(campusSchema) }) });
  const lots = useQuery({ queryKey: ["smartcampus-lots"], queryFn: () => api("parking-lots", { schema: listSchema(lotSchema) }) });
  const points = useQuery({ queryKey: ["smartcampus-points", lotId], enabled: !!lotId, queryFn: () => api(`parking-lots/${lotId}/access-points`, { schema: listSchema(pointSchema) }) });
  const selectedPointA = points.data?.find((point) => point.id === Number(directionPointA));
  const selectedPointB = points.data?.find((point) => point.id === Number(directionPointB));
  const simulation = useQuery({ queryKey: ["autonomous-simulation"], queryFn: () => api("admin/simulator", { schema: simulationSchema }), refetchInterval: 1500 });
  const activeRun = simulation.data?.run && ["RUNNING", "PAUSED"].includes(simulation.data.status) ? simulation.data.run : null;
  const demoPoints = useQuery({ queryKey: ["smartcampus-demo-points", activeRun?.parking_lot_id], enabled: !!activeRun, queryFn: () => api(`parking-lots/${activeRun!.parking_lot_id}/access-points`, { schema: listSchema(pointSchema) }) });
  const eventPath = `integrations/smartcampus/events?source=${observationSource}${lotId ? `&parking_lot_id=${lotId}` : ""}`;
  const events = useQuery({ queryKey: ["smartcampus-events", lotId, observationSource], queryFn: () => api<SmartEvent[]>(eventPath), refetchInterval: 15000 });
  const occupancy = useQuery({ queryKey: ["smartcampus-occupancy", lotId, observationSource], enabled: !!lotId, queryFn: () => api<SmartOccupancy>(`integrations/smartcampus/occupancy?parking_lot_id=${lotId}&source=${observationSource}`), refetchInterval: 15000 });
  const directionDiscovery = useQuery<DirectionDiscovery>({ queryKey: ["smartcampus-direction-discovery", lotId, directionCameraA, directionCameraB, directionStart, directionEnd, directionWindowMinutes], enabled: false, queryFn: () => { const params = new URLSearchParams({ parking_lot_id: lotId, max_gap_minutes: directionWindowMinutes, camera_a: directionCameraA, desde: directionStart, hasta: directionEnd }); if (directionCameraB) params.set("camera_b", directionCameraB); return api<DirectionDiscovery>(`integrations/smartcampus/direction-discovery?${params}`); } });
  async function generateSamples() {
    if (!lotId || !pointId) return;
    setGenerating(true);
    try {
      await api("integrations/smartcampus/mock-events", { method: "POST", body: { parking_lot_id: Number(lotId), access_point_id: Number(pointId), scenario } });
      await client.invalidateQueries({ queryKey: ["smartcampus-events"] });
      await client.invalidateQueries({ queryKey: ["smartcampus-occupancy"] });
      notify("El escenario Smart Campus quedó registrado.");
    } catch (error) { notify(error instanceof Error ? error.message : "No se pudieron generar observaciones.", true); }
    finally { setGenerating(false); }
  }
  async function syncInstitutionalEvents() {
    if (!lotId || !pointId || !cameraName.trim()) return;
    setSyncingReal(true);
    try {
      const cameraMap = Object.fromEntries([
        [cameraName.trim(), Number(pointId)],
        ...Object.entries(additionalCameraMap).filter(([name, mappedPointId]) => name !== cameraName.trim() && mappedPointId).map(([name, mappedPointId]) => [name, Number(mappedPointId)]),
      ]);
      const result = await api<{ received: number; persisted_unique: number; unmapped_camera_events: number; invalid_records: number }>("integrations/smartcampus/sync", {
        method: "POST", body: {
          parking_lot_id: Number(lotId), camera_map: cameraMap,
          direction_map: { [cameraName.trim()]: { acercandose: approachingMeaning, alejandose: recedingMeaning, desconocido: "UNKNOWN" } },
          desde: desde || null, hasta: hasta || null,
        },
      });
      await client.invalidateQueries({ queryKey: ["smartcampus-events"] });
      await client.invalidateQueries({ queryKey: ["smartcampus-occupancy"] });
      notify(`Consulta lista: ${result.persisted_unique} evento(s) guardados. Sin cámara vinculada: ${result.unmapped_camera_events}; inválidos: ${result.invalid_records}.`);
    } catch (error) { notify(error instanceof Error ? error.message : "No se pudo consultar la API institucional.", true); }
    finally { setSyncingReal(false); }
  }
  async function loadInstitutionalPoints() {
    setLoadingPointsCatalog(true);
    try {
      const result = await api<{ catalog: unknown }>("integrations/smartcampus/points");
      setPointsCatalog(result.catalog);
    } catch (error) { notify(error instanceof Error ? error.message : "No se pudo consultar el catálogo de puntos.", true); }
    finally { setLoadingPointsCatalog(false); }
  }
  async function discoverCameraDirections() {
    if (!lotId || !directionCameraA || (directionCameraB && directionCameraA === directionCameraB)) { notify("Selecciona un recinto y una cámara; la segunda es opcional.", true); return; }
    setAnalyzingDirections(true);
    try {
      const result = await directionDiscovery.refetch();
      if (result.error) throw result.error;
      notify(directionCameraB ? `Análisis listo: ${result.data?.matched_camera_sequences ?? 0} coincidencias entre cámaras, solo como referencia.` : `Análisis listo: ${result.data?.cameras[0]?.total_observations ?? 0} lecturas de una cámara.`);
    } catch (error) { notify(error instanceof Error ? error.message : "No se pudo analizar el sentido de las cámaras.", true); }
    finally { setAnalyzingDirections(false); }
  }
  async function importPairAndAnalyze() {
    if (!lotId || !directionCameraA || !directionPointA || (directionCameraB && (directionCameraA === directionCameraB || !directionPointB))) {
      notify("Selecciona el recinto, una cámara y su punto. Si agregas una segunda cámara, asígnale también su punto.", true); return;
    }
    if (!smartStatus.data?.network_enabled) { notify("La consulta real requiere SMARTCAMPUS_MODE=readonly y una clave configurada.", true); return; }
    setAnalyzingDirections(true); setSyncingReal(true);
    try {
      const imported = await api<{ received: number; persisted_unique: number; unmapped_camera_events: number; invalid_records: number }>("integrations/smartcampus/sync", {
        method: "POST", body: {
          parking_lot_id: Number(lotId), camera_map: { [directionCameraA]: Number(directionPointA), ...(directionCameraB ? { [directionCameraB]: Number(directionPointB) } : {}) },
          direction_map: {
            [directionCameraA]: { acercandose: cameraAApproach, alejandose: cameraARecede, desconocido: "UNKNOWN" },
            ...(directionCameraB ? { [directionCameraB]: { acercandose: cameraBApproach, alejandose: cameraBRecede, desconocido: "UNKNOWN" } } : {}),
          }, desde: directionStart, hasta: directionEnd,
        },
      });
      await client.invalidateQueries({ queryKey: ["smartcampus-events"] });
      await client.invalidateQueries({ queryKey: ["smartcampus-occupancy"] });
      const analysis = await directionDiscovery.refetch();
      if (analysis.error) throw analysis.error;
      notify(`Consulta lista: ${imported.persisted_unique} lecturas guardadas${directionCameraB ? `; ${analysis.data?.matched_camera_sequences ?? 0} coincidencias opcionales entre cámaras` : " para una cámara"}.`);
    } catch (error) { notify(error instanceof Error ? error.message : "No se pudieron consultar y analizar las cámaras.", true); }
    finally { setSyncingReal(false); setAnalyzingDirections(false); }
  }
  async function linkContinuousSource(enabled: boolean) {
    if (!activeRun) return;
    setLinkBusy(true);
    try {
      await api(`admin/simulator/${activeRun.id}/smartcampus`, { method: "PUT", body: {
        enabled,
        entry_access_point_id: Number(entryCameraId || activeRun.smartcampus_demo.entry_access_point_id || 1),
        exit_access_point_id: exitCameraId ? Number(exitCameraId) : null,
        entry_camera_sense: entrySense || "sentido_sin_configuracion",
        entry_interpreted_as: entryInterpretation,
        exit_camera_sense: exitSense || "sentido_sin_configuracion",
        exit_interpreted_as: exitInterpretation,
        traffic_intensity: Number(trafficIntensity),
        read_failure_probability: Number(readFailure) / 100,
        duplicate_probability: Number(duplicates) / 100,
        masked_probability: Number(masked) / 100,
        camera_disconnect_probability: Number(cameraFailure) / 100,
        delay_ms: Number(delayMs),
      } });
      await client.invalidateQueries({ queryKey: ["autonomous-simulation"] });
      notify(enabled ? "Smart Campus quedó vinculado; recibirá eventos en cada paso frente a cámara." : "Fuente Smart Campus desvinculada.");
    } catch (error) { notify(error instanceof Error ? error.message : "No se pudo vincular la fuente de demostración.", true); }
    finally { setLinkBusy(false); }
  }
  return <div className="stack">
    <Heading kicker="ADMINISTRACIÓN" title="Cámaras e integraciones" description="Consulta cámaras institucionales, revisa lecturas y prueba la simulación desde secciones separadas."/>
    {status.isPending ? <Loading/> : status.error ? <ErrorBox error={status.error}/> : <>
      <details className="integration-accordion">
        <summary><span>HikCentral Artemis</span><small>Adaptador preparado · control físico deshabilitado</small></summary>
        <div className="integration-accordion-body">
      <div className="grid-three">
        <div className="panel metric"><span className="metric-label">Modo en ejecución</span><div className="metric-value" style={{ fontSize: 22 }}>{status.data.mode === "mock" ? "Simulación" : status.data.mode.replaceAll("_", " ")}</div><div className="metric-footer">HIKVISION_MODE</div><span className="metric-icon"><Activity size={20}/></span></div>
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
          <div className="info-strip warning-strip" style={{ marginTop: 14 }}><ShieldCheck size={16}/> El sentido se configura por cámara y punto físico confirmado. Artemis no envía comandos de barrera.</div>
          <div className="info-strip" style={{ marginTop: 10 }}><DoorOpen size={16}/> El catálogo también incluye operaciones para cambiar vehículos, permisos y puertas. Permanecen excluidas del adaptador.</div>
        </Panel>
      </div>
        </div>
      </details>
      {smartStatus.isPending ? <Loading/> : smartStatus.error ? <ErrorBox error={smartStatus.error}/> : <Panel title="Smart Campus · observaciones ANPR" subtitle={smartStatus.data.mode === "smartcampus_readonly" ? "API institucional de solo lectura; las consultas se realizan manualmente" : "Modo de demostración; no hay conexión institucional"}>
        <div className="grid-three">
          <div className="kpi-line"><span>Modo</span><Status value={smartStatus.data.mode.toUpperCase()}/></div>
          <div className="kpi-line"><span>Red institucional</span><Status value={smartStatus.data.network_enabled ? "ACTIVE" : "DISABLED"}/></div>
          <div className="kpi-line"><span>Patente completa autorizada</span><Status value={smartStatus.data.full_plate_identity_enabled ? "ACTIVE" : "DISABLED"}/></div>
        </div>
        <div className="info-strip" style={{ marginTop: 10 }}><Activity size={16}/>{smartStatus.data.demo_available ? "El simulador continúa en modo mock, sin controlar equipos reales." : "Fuente de demostración solo disponible en modo mock."}</div>
        <p className="muted small">Las patentes completas solo se asocian por coincidencia exacta si la UCT lo autorizó y se habilitó esa opción. Las patentes parciales nunca se asocian; ningún evento Smart Campus confirma un paso físico.</p>
        {smartStatus.data.missing_configuration.length > 0 && <ul className="plain-list">{smartStatus.data.missing_configuration.map((item) => <li key={item}><KeyRound size={14}/>{item}</li>)}</ul>}
        {smartStatus.data.mode === "smartcampus_readonly" && <details className="integration-accordion" open>
          <summary><span>1. Consultar lecturas institucionales</span><small>Recinto, cámara, punto físico y período</small></summary>
          <div className="integration-accordion-body"><div className="smartcampus-tools">
          <div className="form-actions"><button className="button button-secondary" disabled={!smartStatus.data.network_enabled || loadingPointsCatalog} onClick={loadInstitutionalPoints}><Camera size={15}/>{loadingPointsCatalog ? "Consultando puntos…" : "Consultar catálogo de puntos"}</button><span className="muted small">Solicitud manual a GET /puntos. Se conserva el formato documentado sin inferir campos.</span></div>
          {pointsCatalog !== null && <pre className="smartcampus-points-catalog">{JSON.stringify(pointsCatalog, null, 2)}</pre>}
          <div className="smartcampus-tool-head"><div><strong>Consultar eventos institucionales</strong><small>Consulta manual hasta 7 días. Se recomienda esperar cinco minutos entre consultas. Los datos de patente son confidenciales.</small></div><ShieldCheck size={18}/></div>
          <div className="form-grid">
            <Field label="Recinto y campus"><select value={lotId} onChange={(event) => { setLotId(event.target.value); setPointId(""); setCameraName(""); setAdditionalCameraMap({}); }}><option value="">Selecciona recinto</option>{lots.data?.map((lot) => <option key={lot.id} value={lot.id}>{campuses.data?.find((campus) => campus.id === lot.campus_id)?.name || `Campus #${lot.campus_id}`} · {lot.name}</option>)}</select></Field>
            <Field label="Punto de acceso CampusMove"><select value={pointId} disabled={!lotId} onChange={(event) => setPointId(event.target.value)}><option value="">Selecciona punto</option>{points.data?.map((point) => <option key={point.id} value={point.id}>{point.name} · {point.code}</option>)}</select></Field>
            <Field label="Cámara institucional ANPR"><select value={cameraName} onChange={(event) => setCameraName(event.target.value)}><option value="">Selecciona cámara UCT</option>{cameraCatalog.map((camera) => <option key={camera.camara} value={camera.camara}>{camera.camara} · {camera.campus || (camera.punto.startsWith("CHS") ? "Hospital de Simulación" : "Campus San Francisco")} · {camera.acceso}</option>)}</select></Field>
            <Field label="Sentido UCT: acercandose · Acercándose"><span className="muted small">Valor exacto recibido del catálogo</span></Field>
            <Field label="Interpretarlo como"><select value={approachingMeaning} onChange={(event) => setApproachingMeaning(event.target.value)}><option value="UNKNOWN">Sin mapear</option><option value="ENTRY">Entrada</option><option value="EXIT">Salida</option></select></Field>
            <Field label="Sentido UCT: alejandose · Alejándose"><span className="muted small">Valor exacto recibido del catálogo</span></Field>
            <Field label="Interpretarlo como"><select value={recedingMeaning} onChange={(event) => setRecedingMeaning(event.target.value)}><option value="UNKNOWN">Sin mapear</option><option value="ENTRY">Entrada</option><option value="EXIT">Salida</option></select></Field>
            <Field label="Desde (opcional)"><input type="date" value={desde} onChange={(event) => setDesde(event.target.value)}/></Field>
            <Field label="Hasta (opcional)"><input type="date" value={hasta} onChange={(event) => setHasta(event.target.value)}/></Field>
          </div>
          <details className="smartcampus-camera-mapping">
            <summary>Vincular otras cámaras del mismo recinto para comparar patentes</summary>
            <p className="muted small">Asocia cada cámara institucional con su punto correcto del recinto. Solo las cámaras vinculadas se guardarán; no asignes aquí cámaras de otro recinto.</p>
            <div className="table-scroll"><table className="data-table"><thead><tr><th>Cámara institucional</th><th>Punto CampusMove de este recinto</th></tr></thead><tbody>{cameraCatalog.filter((camera) => camera.camara !== cameraName).map((camera) => <tr key={camera.camara}><td>{camera.camara} · {camera.campus || (camera.punto.startsWith("CHS") ? "Hospital de Simulación" : "Campus San Francisco")}</td><td><select aria-label={`Punto CampusMove para ${camera.camara}`} value={additionalCameraMap[camera.camara] || ""} disabled={!lotId || !points.data?.length} onChange={(event) => setAdditionalCameraMap((current) => ({ ...current, [camera.camara]: event.target.value }))}><option value="">No vincular</option>{points.data?.map((point) => <option key={point.id} value={point.id}>{point.name} · {point.code}</option>)}</select></td></tr>)}</tbody></table></div>
          </details>
          <div className="info-strip">CSF11 y CSF21 corresponden al Campus San Francisco; CHS01 al Hospital de Simulación. Configura cada cámara según el acceso físico que observa: una cámara de salida puede estar en otro punto y no tiene que ser la misma cámara de entrada. El sentido recibido se interpreta localmente respecto de esa cámara; no se presupone que todos los recintos tengan la misma distribución. Confirma la ubicación con la UCT antes de aplicar el mapeo.</div>
          <div className="form-actions"><button className="button button-primary" disabled={!smartStatus.data.network_enabled || !lotId || !pointId || !cameraName.trim() || Boolean(desde) !== Boolean(hasta) || syncingReal} onClick={syncInstitutionalEvents}><Activity size={15}/>{syncingReal ? "Consultando…" : "Consultar y guardar lecturas"}</button>{!smartStatus.data.network_enabled && <span className="muted small">Agrega la clave personal al .env local y reinicia la API para habilitar consultas.</span>}</div>
          <div className="info-strip warning-strip">Solo se guarda la lectura mínima. No se usan coincidencias parciales, no se crean sesiones y no se accionan barreras.</div>
        </div></div></details>}
        <details className="integration-accordion">
          <summary><span>2. Vincular simulación continua</span><small>Usa la sesión virtual activa; no contacta dispositivos</small></summary>
          <div className="integration-accordion-body"><div className="smartcampus-tools">
          <div className="smartcampus-tool-head"><div><strong>Fuente continua · simulador autónomo</strong><small>Usa los vehículos de la sesión mock activa. Cámara y sentido son configurables; el estimador solo recibe eventos observados.</small></div><Activity size={19}/></div>
          {!activeRun ? <div className="info-strip warning-strip">Inicia primero una sesión de vehículos en Simulador autónomo. La fuente se vincula al campus y estacionamiento de esa sesión.</div> : <>
            <div className="info-strip"><Activity size={16}/>{activeRun.campus_name || "Campus"} · {activeRun.parking_lot_name || `Recinto #${activeRun.parking_lot_id}`} · semilla {activeRun.seed} · velocidad {activeRun.speed_percent}%</div>
            {demoPoints.isPending ? <Loading/> : demoPoints.error ? <ErrorBox error={demoPoints.error}/> : <div className="form-grid">
              <Field label="Cámara de entrada"><select value={entryCameraId} onChange={(e) => setEntryCameraId(e.target.value)}><option value="">Selecciona cámara</option>{demoPoints.data?.filter((point) => point.is_active && ["ENTRY", "BIDIRECTIONAL"].includes(point.direction)).map((point) => <option key={point.id} value={point.id}>{point.name} · {point.code}</option>)}</select></Field>
              <Field label="Sentido observado al entrar"><select value={entrySense} onChange={(e) => setEntrySense(e.target.value)}><option value="">Configura la orientación</option><option value="acercandose">Acercándose</option><option value="alejandose">Alejándose</option><option value="sentido_sin_configuracion">Sin sentido informado</option></select></Field>
              <Field label="Interpretar ese sentido como"><select value={entryInterpretation} onChange={(e) => setEntryInterpretation(e.target.value)}><option value="UNKNOWN">No mapeado</option><option value="ENTRY">Entrada</option><option value="EXIT">Salida</option></select></Field>
              <Field label="Cámara de salida (opcional)"><select value={exitCameraId} onChange={(e) => setExitCameraId(e.target.value)}><option value="">Sin cámara de salida</option>{demoPoints.data?.filter((point) => point.is_active && ["EXIT", "BIDIRECTIONAL"].includes(point.direction)).map((point) => <option key={point.id} value={point.id}>{point.name} · {point.code}</option>)}</select></Field>
              <Field label="Sentido observado al salir"><select value={exitSense} onChange={(e) => setExitSense(e.target.value)}><option value="">Configura la orientación</option><option value="acercandose">Acercándose</option><option value="alejandose">Alejándose</option><option value="sentido_sin_configuracion">Sin sentido informado</option></select></Field>
              <Field label="Interpretar ese sentido como"><select value={exitInterpretation} onChange={(e) => setExitInterpretation(e.target.value)}><option value="UNKNOWN">No mapeado</option><option value="ENTRY">Entrada</option><option value="EXIT">Salida</option></select></Field>
              <Field label="Intensidad del tráfico (1–20)"><input type="number" min="1" max="20" value={trafficIntensity} onChange={(e) => setTrafficIntensity(e.target.value)}/></Field>
              <Field label="Prob. de lectura nula (%)"><input type="number" min="0" max="100" value={readFailure} onChange={(e) => setReadFailure(e.target.value)}/></Field>
              <Field label="Prob. de lectura repetida (%)"><input type="number" min="0" max="100" value={duplicates} onChange={(e) => setDuplicates(e.target.value)}/></Field>
              <Field label="Prob. de patente enmascarada (%)"><input type="number" min="0" max="100" value={masked} onChange={(e) => setMasked(e.target.value)}/></Field>
              <Field label="Prob. de cámara desconectada (%)"><input type="number" min="0" max="100" value={cameraFailure} onChange={(e) => setCameraFailure(e.target.value)}/></Field>
              <Field label="Retraso de entrega (ms)"><input type="number" min="0" max="300000" step="100" value={delayMs} onChange={(e) => setDelayMs(e.target.value)}/></Field>
            </div>}
            <p className="muted small">Probabilidades demostrativas reproducibles con la semilla de la sesión; no representan mediciones ni rendimiento de cámaras UCT. La velocidad se controla desde el simulador autónomo.</p>
            <div className="form-actions"><button className="button button-primary" disabled={!entryCameraId && !activeRun.smartcampus_demo.entry_access_point_id || !entrySense || linkBusy} onClick={() => linkContinuousSource(true)}><Sparkles size={15}/>{linkBusy ? "Aplicando…" : activeRun.smartcampus_demo.enabled ? "Actualizar fuente continua" : "Vincular a sesión activa"}</button>{activeRun.smartcampus_demo.enabled && <button className="button button-secondary" disabled={linkBusy} onClick={() => linkContinuousSource(false)}>Desvincular fuente</button>}<Status value={activeRun.smartcampus_demo.enabled ? "ACTIVE" : "DISABLED"}/>{activeRun.smartcampus_demo.pending_delivery > 0 && <span className="muted small">{activeRun.smartcampus_demo.pending_delivery} evento(s) en tránsito</span>}</div>
          </>}
        </div></div></details>
        <details className="integration-accordion">
          <summary><span>3. Escenarios de demostración</span><small>Genera lecturas ficticias para probar casos</small></summary>
          <div className="integration-accordion-body">{lots.isPending ? <Loading/> : lots.error ? <ErrorBox error={lots.error}/> : <div className="smartcampus-tools">
          <div className="smartcampus-tool-head"><div><strong>Escenarios observacionales automáticos</strong><small>Genera una secuencia ficticia con el contrato de ejemplo; no utiliza el estado verdadero del simulador ni envía comandos.</small></div><Sparkles size={19}/></div>
          <div className="form-grid"><Field label="Estacionamiento"><select value={lotId} onChange={(e) => { setLotId(e.target.value); setPointId(""); }}><option value="">Selecciona recinto</option>{lots.data?.map((lot) => <option key={lot.id} value={lot.id}>{campuses.data?.find((campus) => campus.id === lot.campus_id)?.name || `Campus #${lot.campus_id}`} · {lot.name}</option>)}</select></Field><Field label="Punto / cámara"><select value={pointId} onChange={(e) => setPointId(e.target.value)} disabled={!lotId}><option value="">Selecciona punto</option>{points.data?.map((point) => <option key={point.id} value={point.id}>{point.name} · {point.code}</option>)}</select></Field><Field label="Escenario"><select value={scenario} onChange={(e) => setScenario(e.target.value)}><option value="NORMAL">Tráfico normal</option><option value="RUSH_HOUR">Hora punta</option><option value="DUPLICATE_READS">Lectura repetida</option><option value="SAME_MASK_DIFFERENT_VEHICLES">Misma máscara, distintos vehículos</option><option value="DELAYED_EVENTS">Eventos atrasados</option><option value="CAMERA_FAILURE">Cámara desconectada</option><option value="UNMAPPED_DIRECTION">Sentido sin configurar</option><option value="ENTRY_ONLY">Campus sin observación de salida</option><option value="INVALID_AND_NULL_READS">Lecturas fallidas</option><option value="TRIO">Muestra completa, enmascarada y null</option></select></Field></div>
          <div className="form-actions"><button className="button button-primary" disabled={!smartStatus.data.demo_available || !lotId || !pointId || generating} onClick={generateSamples}><Sparkles size={15}/>{generating ? "Generando…" : "Ejecutar escenario"}</button></div>
        </div>}</div></details>
        <details className="integration-accordion" open>
          <summary><span>4. Asignar y analizar cámaras</span><small>Una cámara basta; la comparación con otra es opcional</small></summary>
          <div className="integration-accordion-body"><div className="smartcampus-tools">
          <div className="smartcampus-tool-head"><div><strong>Asignar entrada o salida a cada cámara</strong><small>Una lectura al acercarse a su propio acceso basta; no se espera otra cámara después del cruce.</small></div><Activity size={19}/></div>
          <div className="form-grid">
            <Field label="Recinto"><select value={lotId} onChange={(event) => { setLotId(event.target.value); setPointId(""); setCameraName(""); setAdditionalCameraMap({}); setDirectionCameraA(""); setDirectionCameraB(""); setDirectionPointA(""); setDirectionPointB(""); }}><option value="">Selecciona recinto</option>{lots.data?.map((lot) => <option key={lot.id} value={lot.id}>{campuses.data?.find((campus) => campus.id === lot.campus_id)?.name || `Campus #${lot.campus_id}`} · {lot.name}</option>)}</select></Field>
            <Field label="Cámara (entrada o salida)"><select value={directionCameraA} onChange={(event) => { setDirectionCameraA(event.target.value); setDirectionCameraB(""); setDirectionPointB(""); setCameraAApproach("UNKNOWN"); setCameraARecede("UNKNOWN"); setCameraBApproach("UNKNOWN"); setCameraBRecede("UNKNOWN"); }}><option value="">Selecciona una cámara</option>{cameraCatalog.map((camera) => <option key={camera.camara} value={camera.camara}>{camera.camara} · {cameraCampusLabel(camera)}</option>)}</select></Field>
            <Field label="Punto CampusMove de esta cámara"><select value={directionPointA} disabled={!lotId || !points.data?.length} onChange={(event) => { const value = event.target.value; const point = points.data?.find((candidate) => candidate.id === Number(value)); setDirectionPointA(value); setCameraAApproach(pointSenseMeaning(point, "acercandose")); setCameraARecede(pointSenseMeaning(point, "alejandose")); }}><option value="">Selecciona el punto físico observado</option>{points.data?.map((point) => <option key={point.id} value={point.id}>{point.name} · {point.code}</option>)}</select></Field>
            <Field label="Otra cámara (opcional)"><select value={directionCameraB} onChange={(event) => { setDirectionCameraB(event.target.value); setDirectionPointB(""); setCameraBApproach("UNKNOWN"); setCameraBRecede("UNKNOWN"); }}><option value="">No comparar otra cámara</option>{cameraCatalog.filter((camera) => !!selectedDirectionCameraA && camera.camara !== directionCameraA && cameraCampusLabel(camera) === cameraCampusLabel(selectedDirectionCameraA)).map((camera) => <option key={camera.camara} value={camera.camara}>{camera.camara} · {camera.punto} · {cameraCampusLabel(camera)}</option>)}</select></Field>
            <Field label="Punto CampusMove de la otra cámara"><select value={directionPointB} disabled={!directionCameraB || !lotId || !points.data?.length} onChange={(event) => { const value = event.target.value; const point = points.data?.find((candidate) => candidate.id === Number(value)); setDirectionPointB(value); setCameraBApproach(pointSenseMeaning(point, "acercandose")); setCameraBRecede(pointSenseMeaning(point, "alejandose")); }}><option value="">Selecciona el punto físico observado</option>{points.data?.map((point) => <option key={point.id} value={point.id}>{point.name} · {point.code}</option>)}</select></Field>
            <Field label="Desde"><input type="date" value={directionStart} max={directionEnd} onChange={(event) => setDirectionStart(event.target.value)}/></Field>
            <Field label="Hasta"><input type="date" value={directionEnd} min={directionStart} max={chileDate()} onChange={(event) => setDirectionEnd(event.target.value)}/></Field>
            <Field label="Máximo entre lecturas"><select value={directionWindowMinutes} onChange={(event) => setDirectionWindowMinutes(event.target.value)}><option value="2">2 minutos · mismo cruce</option><option value="5">5 minutos</option><option value="30">30 minutos</option><option value="60">1 hora</option><option value="360">6 horas</option><option value="720">12 horas · posible entrada y salida</option><option value="1440">24 horas · jornada completa</option></select></Field>
          </div>
          <div className="info-strip">Asigna cada cámara al punto físico que observa, aunque entrada y salida estén en lados distintos del recinto. Si se acerca a la cámara asignada a Entrada, la lectura representa ingreso; si se acerca a la asignada a Salida, representa egreso. No hace falta una lectura posterior ni que otra cámara vuelva a leer la patente. El análisis por pares es solo una referencia opcional cuando la misma patente aparece en ambos puntos.</div>
          <details className="smartcampus-camera-mapping"><summary>Ajustar manualmente cómo se interpretan los sentidos</summary><p className="muted small">La propuesta inicial usa la orientación del punto asignado. Cambia estos valores solo si confirmaste el comportamiento de esa cámara.</p><div className="form-grid">
            <Field label={`${directionCameraA || "Cámara A"}: acercándose`}><select value={cameraAApproach} onChange={(event) => setCameraAApproach(event.target.value)}><option value="UNKNOWN">Sin determinar</option><option value="ENTRY">Entrada</option><option value="EXIT">Salida</option></select></Field>
            <Field label={`${directionCameraA || "Cámara A"}: alejándose`}><select value={cameraARecede} onChange={(event) => setCameraARecede(event.target.value)}><option value="UNKNOWN">Sin determinar</option><option value="ENTRY">Entrada</option><option value="EXIT">Salida</option></select></Field>
            <Field label={`${directionCameraB || "Cámara B"}: acercándose`}><select value={cameraBApproach} onChange={(event) => setCameraBApproach(event.target.value)}><option value="UNKNOWN">Sin determinar</option><option value="ENTRY">Entrada</option><option value="EXIT">Salida</option></select></Field>
            <Field label={`${directionCameraB || "Cámara B"}: alejándose`}><select value={cameraBRecede} onChange={(event) => setCameraBRecede(event.target.value)}><option value="UNKNOWN">Sin determinar</option><option value="ENTRY">Entrada</option><option value="EXIT">Salida</option></select></Field>
          </div></details>
          <div className="form-actions"><button className="button button-secondary" disabled={!lotId || !directionCameraA || !directionPointA || (Boolean(directionCameraB) && !directionPointB) || !directionStart || !directionEnd || directionStart > directionEnd || Date.parse(directionEnd) - Date.parse(directionStart) > 6 * 24 * 60 * 60 * 1000 || directionEnd > chileDate() || syncingReal || analyzingDirections} onClick={importPairAndAnalyze}><Activity size={15}/>{syncingReal ? "Consultando…" : analyzingDirections ? "Analizando…" : directionCameraB ? "Consultar cámaras y analizar" : "Consultar esta cámara y analizar"}</button><button className="button button-secondary" disabled={!lotId || !directionCameraA || (Boolean(directionCameraB) && directionCameraA === directionCameraB) || !directionStart || !directionEnd || analyzingDirections || syncingReal} onClick={discoverCameraDirections}>Analizar lecturas guardadas</button><span className="muted small">Solo Smart Campus real; excluye simulación.</span></div>
          {directionDiscovery.isError && <ErrorBox error={directionDiscovery.error}/>}
          {directionDiscovery.data && <>
            <div className="grid-three">
              <div className="panel metric"><span className="metric-label">Lecturas completas</span><div className="metric-value">{directionDiscovery.data.complete_plate_observations}</div><div className="metric-footer">Patentes comparadas en memoria</div></div>
              <div className="panel metric"><span className="metric-label">Coincidencias opcionales</span><div className="metric-value">{directionDiscovery.data.matched_camera_sequences}</div><div className="metric-footer">Misma patente en otro acceso; no son necesarias</div></div>
              <div className="panel metric"><span className="metric-label">Origen analizado</span><div className="metric-value" style={{ fontSize: 20 }}>Smart Campus</div><div className="metric-footer">La simulación está excluida</div></div>
            </div>
            {directionDiscovery.data.warnings.length > 0 && <details className="smartcampus-camera-mapping"><summary>Cómo interpretar el análisis ({directionDiscovery.data.warnings.length} notas)</summary><ul className="plain-list">{directionDiscovery.data.warnings.map((warning) => <li key={warning}>{warningLabel(warning)}</li>)}</ul></details>}
            {directionDiscovery.data.cameras.length > 0 ? <div className="table-scroll"><table className="data-table"><thead><tr><th>Cámara</th><th>Lecturas totales</th><th>Patente completa</th><th>Acercándose</th><th>Alejándose</th><th>Sin sentido</th><th>Punto asignado</th><th>Interpretación al acercarse</th></tr></thead><tbody>{directionDiscovery.data.cameras.map((camera) => { const isA = camera.camera === directionCameraA; const isB = camera.camera === directionCameraB; const point = isA ? selectedPointA : isB ? selectedPointB : undefined; const approaching = isA ? cameraAApproach : isB ? cameraBApproach : "UNKNOWN"; return <tr key={camera.camera}><td className="strong-cell">{camera.camera}</td><td>{camera.total_observations}</td><td>{camera.full_plate_observations}</td><td>{camera.approaching_observations}</td><td>{camera.receding_observations}</td><td>{camera.unknown_sense_observations}</td><td>{point?.name || "Asigna esta cámara"} · {directionLabel(point?.direction)}</td><td>{directionLabel(approaching)}</td></tr>; })}</tbody></table></div> : <Empty title="Aún no hay lecturas institucionales" text="Consulta las cámaras para ver sus lecturas. Una sola cámara puede aportar evidencia suficiente para interpretar su acceso."/>}
            {directionDiscovery.data.routes.length > 0 && <details className="smartcampus-optional-analysis"><summary>Ver coincidencias de patente entre cámaras (opcional)</summary><p className="muted small">Estas coincidencias ayudan a explorar recorridos entre puntos separados. No son necesarias para registrar un ingreso o egreso y no confirman el paso físico por sí solas.</p><div className="table-scroll"><table className="data-table"><thead><tr><th>Orden temporal</th><th>Lecturas emparejadas</th><th>Acercándose → alejándose</th><th>Alejándose → acercándose</th><th>Acercándose → acercándose</th><th>Otros sentidos</th><th>Intervalo mediano</th></tr></thead><tbody>{directionDiscovery.data.routes.map((route) => <tr key={`${route.first_camera}-${route.later_camera}`}><td>{route.first_camera} → {route.later_camera}</td><td>{route.matched_sequences}</td><td>{route.approaching_then_receding}</td><td>{route.receding_then_approaching}</td><td>{route.approaching_then_approaching}</td><td>{route.other_or_unknown + route.receding_then_receding}</td><td>{route.median_minutes_between_observations} min</td></tr>)}</tbody></table></div></details>}
            {directionDiscovery.data.sequence_examples.length > 0 && <details className="smartcampus-optional-analysis"><summary>Ver ejemplos de coincidencias (máximo {directionDiscovery.data.sequence_examples.length})</summary><div className="table-scroll"><table className="data-table"><thead><tr><th>Referencia temporal</th><th>Primera cámara</th><th>Sentido</th><th>Hora</th><th>Segunda cámara</th><th>Sentido</th><th>Hora</th><th>Intervalo</th></tr></thead><tbody>{directionDiscovery.data.sequence_examples.map((sequence, index) => <tr key={`${sequence.vehicle_reference}-${sequence.first_seen_at}-${index}`}><td>{sequence.vehicle_reference}</td><td>{sequence.first_camera}</td><td>{directionLabel(sequence.first_camera_sense)}</td><td>{dateTime(sequence.first_seen_at)}</td><td>{sequence.later_camera}</td><td>{directionLabel(sequence.later_camera_sense)}</td><td>{dateTime(sequence.later_seen_at)}</td><td>{sequence.minutes_between_observations} min</td></tr>)}</tbody></table></div></details>}
          </>}
        </div></div></details>
        <details className="integration-accordion">
        <summary><span>5. Ocupación y lecturas guardadas</span><small>{observationSource === "SMART_CAMPUS" ? "Smart Campus institucional" : "Simulación de demostración"} · {events.data?.length ?? 0} registros recientes</small></summary>
        <div className="integration-accordion-body">
        <div className="toolbar"><Field label="Fuente de observaciones"><select value={observationSource} onChange={(event) => setObservationSource(event.target.value as "SMART_CAMPUS" | "SMART_CAMPUS_MOCK")}><option value="SMART_CAMPUS_MOCK">Simulación de demostración</option><option value="SMART_CAMPUS">Smart Campus institucional</option></select></Field><span className="muted small">La lista de lecturas y la ocupación usan exclusivamente esta fuente.</span></div>
        {lotId && (occupancy.isPending ? <Loading/> : occupancy.error ? <ErrorBox error={occupancy.error}/> : occupancy.data && <>
          <div className="grid-four"><div className="panel metric"><span className="metric-label">Ocupación estimada</span><div className="metric-value">{occupancy.data.estimated_occupancy}<small> / {occupancy.data.capacity}</small></div><div className="metric-footer">Estimación, no conteo físico · {occupancy.data.duplicate_observations} lecturas repetidas no sumadas</div></div><div className="panel metric"><span className="metric-label">Confiabilidad</span><div className="metric-value" style={{ fontSize: 20 }}><Status value={occupancy.data.confidence}/></div><div className="metric-footer">Línea base {occupancy.data.baseline_calibrated ? "conciliada" : "sin calibrar"}</div></div><div className="panel metric"><span className="metric-label">Pendientes</span><div className="metric-value">{occupancy.data.pending_observations}</div><div className="metric-footer">Por sentido, cámara o inconsistencias</div></div><div className="panel metric"><span className="metric-label">Lecturas parciales o sin lectura</span><div className="metric-value">{occupancy.data.masked_readings + occupancy.data.null_readings}</div><div className="metric-footer">{occupancy.data.masked_readings} parciales · {occupancy.data.null_readings} sin lectura</div></div></div>
          {occupancy.data.warnings.map((warning) => <div className="info-strip warning-strip" key={warning}>{warningLabel(warning)}</div>)}
          {occupancy.data.reconciliations.length > 0 && <Panel title="Conciliaciones autorizadas" subtitle="El conteo manual con motivo y auditoría establece una nueva base para eventos posteriores">{occupancy.data.reconciliations.map((item) => <div className="kpi-line" key={item.id}><span>{dateTime(item.created_at)} · {item.reason || "Sin motivo registrado"}</span><strong>{item.count ?? "—"}</strong></div>)}</Panel>}
        </>)}
        {events.isPending ? <Loading/> : events.error ? <ErrorBox error={events.error}/> : events.data?.length ? <div className="table-scroll"><table className="data-table"><thead><tr><th>Fecha</th><th>Fuente</th><th>Patente observada</th><th>Lectura</th><th>Sentido cámara</th><th>Dirección operativa</th><th>Estimación posterior</th><th>Calidad temporal</th></tr></thead><tbody>{events.data.map((event) => <tr key={event.id}><td>{dateTime(event.observed_at)}</td><td>{event.source === "SMART_CAMPUS_MOCK" ? "Simulación de demostración" : "Smart Campus institucional"}</td><td>{event.observed_plate || "Sin lectura"}</td><td><Status value={event.plate_information || event.reading_status || "UNKNOWN"}/></td><td>{directionLabel(event.camera_direction) === "acercandose" ? "Acercándose" : directionLabel(event.camera_direction) === "alejandose" ? "Alejándose" : directionLabel(event.camera_direction)}</td><td><Status value={event.direction}/></td><td>{event.occupancy_estimate?.count_after ?? "—"} · <Status value={event.occupancy_estimate?.status || "PENDING"}/></td><td>{event.received_out_of_order ? "Atrasado" : "En orden"}{event.duplicate_observation_count > 0 ? ` · ${event.duplicate_observation_count} repetida(s)` : ""}</td></tr>)}</tbody></table></div> : <Empty title="Sin observaciones de esta fuente" text="No hay eventos para la fuente seleccionada."/>}
        </div></details>
      </Panel>}
    </>}
    {notice}
  </div>;
}
