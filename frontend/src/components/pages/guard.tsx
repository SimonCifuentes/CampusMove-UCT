"use client";
import { useEffect, useRef, useState } from "react";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { api, dateTime, eventSchema, listSchema, lotSchema, occupancySchema, pointSchema, sessionSchema } from "@/lib/api";
import { Empty, ErrorBox, Field, Heading, Loading, Modal, Panel, Status, useNotice } from "../ui";

export function GuardPage() {
  const client = useQueryClient(); const { notify, notice } = useNotice();
  const [lotId, setLotId] = useState(""); const [decision, setDecision] = useState<{ id: number; type: "approve" | "reject" } | null>(null);
  const [reason, setReason] = useState(""); const [manualSession, setManualSession] = useState(""); const [manualPoint, setManualPoint] = useState(""); const [manualReason, setManualReason] = useState("");
  const [plate, setPlate] = useState(""); const [classification, setClassification] = useState(""); const [busy, setBusy] = useState(false);
  const [incidentDescription, setIncidentDescription] = useState(""); const [incidentSession, setIncidentSession] = useState("");
  const [qrToken, setQrToken] = useState(""); const [qrPoint, setQrPoint] = useState(""); const [qrDirection, setQrDirection] = useState<"ENTRY" | "EXIT">("ENTRY");
  const [cameraActive, setCameraActive] = useState(false); const [cameraError, setCameraError] = useState("");
  const videoRef = useRef<HTMLVideoElement>(null);
  const scannerRef = useRef<{ stop: () => void } | null>(null);
  const lots = useQuery({ queryKey: ["lots"], queryFn: () => api("parking-lots", { schema: listSchema(lotSchema) }) });
  const selectedLotId = lotId || String(lots.data?.[0]?.id ?? "");
  const pending = useQuery({ queryKey: ["guard-requests"], queryFn: () => api("guard/access-requests", { schema: listSchema(eventSchema) }), refetchInterval: 5000 });
  const events = useQuery({ queryKey: ["sim-events", selectedLotId], enabled: !!selectedLotId, queryFn: () => api(`simulator/events?parking_lot_id=${selectedLotId}`, { schema: listSchema(eventSchema) }), refetchInterval: 3000 });
  const occupancy = useQuery({ queryKey: ["occupancy", selectedLotId], enabled: !!selectedLotId, queryFn: () => api(`parking-lots/${selectedLotId}/occupancy`, { schema: occupancySchema }), refetchInterval: 5000 });
  const sessions = useQuery({ queryKey: ["sessions", selectedLotId], enabled: !!selectedLotId, queryFn: () => api(`parking-lots/${selectedLotId}/sessions`, { schema: listSchema(sessionSchema) }), refetchInterval: 5000 });
  const points = useQuery({ queryKey: ["points", selectedLotId], enabled: !!selectedLotId, queryFn: () => api(`parking-lots/${selectedLotId}/access-points`, { schema: listSchema(pointSchema) }) });
  async function refresh() { await Promise.all([client.invalidateQueries({ queryKey: ["guard-requests"] }), client.invalidateQueries({ queryKey: ["sim-events", selectedLotId] }), client.invalidateQueries({ queryKey: ["sessions", selectedLotId] }), client.invalidateQueries({ queryKey: ["occupancy", selectedLotId] })]); }
  async function scanBicycleQr() {
    setBusy(true);
    try {
      const response = await api<{ decision: string; reason: string | null }>("guard/bicycle-qr/read", { method: "POST", body: {
        qr_token: qrToken.trim(), external_event_id: `GUARD-QR-${crypto.randomUUID()}`,
        parking_lot_id: Number(selectedLotId), access_point_id: Number(qrPoint), direction: qrDirection,
      } });
      notify("Lectura QR procesada por las reglas de acceso."); setQrToken(""); await refresh();
      notify(`Resultado: ${response.decision} · ${response.reason || ""}`);
    } catch (cause) { notify(cause instanceof Error ? cause.message : "No se pudo leer el QR.", true); }
    finally { setBusy(false); }
  }
  async function startCamera() {
    setCameraError("");
    if (!navigator.mediaDevices?.getUserMedia || !videoRef.current) {
      setCameraError("Este navegador no permite usar la cámara. Puedes ingresar el token manualmente.");
      return;
    }
    try {
      const { BrowserQRCodeReader } = await import("@zxing/browser");
      const reader = new BrowserQRCodeReader();
      scannerRef.current = await reader.decodeFromVideoDevice(undefined, videoRef.current, (result, error) => {
        if (result) {
          setQrToken(result.getText());
          scannerRef.current?.stop(); scannerRef.current = null; setCameraActive(false);
        } else if (error && error.name !== "NotFoundException") {
          setCameraError("No se pudo leer el QR. Revisa los permisos de cámara o ingresa el token manualmente.");
        }
      });
      setCameraActive(true);
    } catch {
      setCameraError("No fue posible iniciar la cámara. Revisa los permisos del navegador o usa el ingreso manual.");
      scannerRef.current?.stop(); scannerRef.current = null; setCameraActive(false);
    }
  }
  function stopCamera() {
    scannerRef.current?.stop(); scannerRef.current = null; setCameraActive(false);
  }
  useEffect(() => () => { scannerRef.current?.stop(); }, []);
  async function decide() {
    if (!decision) return; setBusy(true);
    try { await api(`guard/access-requests/${decision.id}/${decision.type}`, { method: "POST", body: { reason }, schema: eventSchema }); setDecision(null); setReason(""); await refresh(); notify("Decisión de guardia registrada."); }
    catch (cause) { notify(cause instanceof Error ? cause.message : "No se pudo registrar la decisión.", true); }
    finally { setBusy(false); }
  }
  async function manualExit() {
    setBusy(true);
    try { const event = await api("simulator/manual-exits", { method: "POST", body: { parking_session_id: Number(manualSession), access_point_id: Number(manualPoint), reason: manualReason }, schema: eventSchema });
      setManualReason(""); await refresh(); notify(`Salida manual #${event.id} creada. Confirma el paso en el simulador.`);
    } catch (cause) { notify(cause instanceof Error ? cause.message : "No se pudo crear la salida manual.", true); }
    finally { setBusy(false); }
  }
  async function lookup() {
    try { const item = await api<{ status: string; normalized_plate?: string }>(`guard/parking-lots/${selectedLotId}/plates/${encodeURIComponent(plate)}/classification`); setClassification(item.status); }
    catch (cause) { notify(cause instanceof Error ? cause.message : "No se pudo consultar.", true); }
  }
  async function reportIncident() {
    if (!selectedLotId || incidentDescription.trim().length < 3) return;
    setBusy(true);
    try {
      const result = await api<{ id: number; status: string }>(`guard/parking-lots/${selectedLotId}/incidents`, {
        method: "POST", body: { description: incidentDescription.trim(),
          parking_session_id: incidentSession ? Number(incidentSession) : null },
      });
      setIncidentDescription(""); setIncidentSession("");
      notify(`Incidencia #${result.id} registrada.`);
    } catch (cause) { notify(cause instanceof Error ? cause.message : "No se pudo registrar la incidencia.", true); }
    finally { setBusy(false); }
  }
  if (lots.isPending || pending.isPending) return <Loading/>;
  if (lots.error || pending.error) return <ErrorBox error={lots.error || pending.error}/>;
  return <div className="stack"><Heading kicker="CONTROL DE ACCESO" title="Panel de guardia" description="Solo se muestran los recintos asignados. Las excepciones requieren permiso explícito."/>
    <div className="grid-four"><div className="panel metric"><span className="metric-label">Recintos asignados</span><div className="metric-value">{lots.data?.length || 0}</div><div className="metric-footer">Visibles para tu cuenta</div></div><div className="panel metric"><span className="metric-label">Solicitudes pendientes</span><div className="metric-value">{pending.data?.length || 0}</div><div className="metric-footer">Requieren revisión</div></div><div className="panel metric"><span className="metric-label">Ocupación estimada</span><div className="metric-value">{occupancy.data?.effective ?? "—"}<small> / {occupancy.data?.capacity ?? "—"}</small></div><div className="metric-footer">Conteo de pasos confirmados</div></div><div className="panel metric"><span className="metric-label">Puntos de acceso</span><div className="metric-value">{points.data?.length ?? "—"}</div><div className="metric-footer">Configurados en el recinto</div></div></div>
    <Panel title="Recinto asignado"><Field label="Estacionamiento"><select value={selectedLotId} onChange={(event) => { setLotId(event.target.value); setClassification(""); }}><option value="">Selecciona recinto</option>{lots.data?.map((lot) => <option key={lot.id} value={lot.id}>{lot.name}</option>)}</select></Field></Panel>
    {lots.data?.find((lot) => lot.id === Number(selectedLotId))?.kind === "BICYCLE" && <Panel title="Lectura QR de bicicleta" subtitle="Modo simulado: no usa cámaras ni dispositivos Hikvision"><div className="form-grid"><Field label="Movimiento"><select value={qrDirection} onChange={(event) => { setQrDirection(event.target.value as "ENTRY" | "EXIT"); setQrPoint(""); }}><option value="ENTRY">Entrada</option><option value="EXIT">Salida</option></select></Field><Field label="Punto de acceso"><select value={qrPoint} onChange={(event) => setQrPoint(event.target.value)}><option value="">Selecciona punto</option>{points.data?.filter((point) => point.is_active && (qrDirection === "ENTRY" ? ["ENTRY", "BIDIRECTIONAL"].includes(point.direction) : ["EXIT", "BIDIRECTIONAL"].includes(point.direction))).map((point) => <option key={point.id} value={point.id}>{point.name}</option>)}</select></Field><div className="full"><Field label="Token QR"><input value={qrToken} onChange={(event) => setQrToken(event.target.value)} placeholder="Pega el token o escanea el QR" autoComplete="off"/></Field></div></div><div className="form-actions"><button className="button button-secondary" disabled={cameraActive} onClick={startCamera}>Usar cámara para escanear</button>{cameraActive && <button className="button button-secondary" onClick={stopCamera}>Detener cámara</button>}</div>{cameraError && <p role="alert" className="error-text">{cameraError}</p>}{cameraActive && <video ref={videoRef} aria-label="Vista de cámara para escanear código QR" className="qr-camera-preview" muted playsInline/>}<div className="form-actions"><button className="button button-primary" disabled={busy || !qrToken.trim() || !qrPoint} onClick={scanBicycleQr}>Validar y registrar acceso</button></div></Panel>}
    <Panel title="Solicitudes de autorización" subtitle="Aprobar o rechazar con motivo registrado">{pending.data?.length ? <div className="table-scroll"><table className="data-table"><thead><tr><th>Evento</th><th>Recinto</th><th>Patente</th><th>Fecha</th><th>Acción</th></tr></thead><tbody>{pending.data.filter((item) => !selectedLotId || item.parking_lot_id === Number(selectedLotId)).map((item) => <tr key={item.id}><td className="strong-cell">#{item.id}</td><td>{lots.data?.find((lot) => lot.id === item.parking_lot_id)?.name || item.parking_lot_id}</td><td>{item.normalized_plate || "—"}</td><td>{dateTime(item.observed_at)}</td><td><div className="table-actions"><button className="button button-primary button-small" onClick={() => setDecision({ id: item.id, type: "approve" })}>Aprobar</button><button className="button button-danger button-small" onClick={() => setDecision({ id: item.id, type: "reject" })}>Rechazar</button></div></td></tr>)}</tbody></table></div> : <Empty title="Sin solicitudes pendientes"/>}</Panel>
    <div className="grid-two"><Panel title="Consulta mínima de patente" subtitle="Sin datos personales del propietario"><div className="select-row"><Field label="Patente"><input value={plate} onChange={(event) => setPlate(event.target.value)}/></Field><button className="button button-secondary" disabled={!selectedLotId || !plate} onClick={lookup}>Consultar</button></div>{classification && <p style={{ marginTop: 15 }}><Status value={classification}/></p>}</Panel>
      <Panel title="Salida manual" subtitle="Crea una orden; confirma el paso en el simulador"><div className="form-grid"><Field label="Sesión activa"><select value={manualSession} onChange={(event) => setManualSession(event.target.value)}><option value="">Selecciona sesión</option>{sessions.data?.map((session) => <option key={session.id} value={session.id}>#{session.id} · {session.normalized_plate}</option>)}</select></Field><Field label="Punto de salida"><select value={manualPoint} onChange={(event) => setManualPoint(event.target.value)}><option value="">Selecciona punto</option>{points.data?.filter((point) => point.direction !== "ENTRY" && point.is_active).map((point) => <option key={point.id} value={point.id}>{point.name}</option>)}</select></Field><div className="full"><Field label="Motivo"><input value={manualReason} onChange={(event) => setManualReason(event.target.value)}/></Field></div></div><div className="form-actions"><button className="button button-secondary" disabled={!manualSession || !manualPoint || manualReason.length < 3 || busy} onClick={manualExit}>Registrar salida</button></div></Panel></div>
    <Panel title="Registrar incidencia" subtitle="Se registra en el estacionamiento asignado y queda vinculada a tu cuenta"><div className="form-grid"><Field label="Sesión relacionada (opcional)"><select value={incidentSession} onChange={(event) => setIncidentSession(event.target.value)} disabled={!selectedLotId}><option value="">Sin sesión asociada</option>{sessions.data?.map((session) => <option key={session.id} value={session.id}>#{session.id} · {session.normalized_plate || "Visitante"}</option>)}</select></Field><div/><div className="full"><Field label="Descripción"><textarea value={incidentDescription} onChange={(event) => setIncidentDescription(event.target.value)} maxLength={2000} placeholder="Describe lo ocurrido"/></Field></div></div><div className="form-actions"><button className="button button-primary" disabled={!selectedLotId || incidentDescription.trim().length < 3 || busy} onClick={reportIncident}>Registrar incidencia</button></div></Panel>
    <Panel title="Eventos recientes" subtitle="Solo del recinto seleccionado">{!selectedLotId ? <Empty title="Selecciona un recinto"/> : events.isPending ? <Loading/> : events.error ? <ErrorBox error={events.error}/> : events.data?.length ? <div className="table-scroll"><table className="data-table"><thead><tr><th>Fecha</th><th>Patente</th><th>Dirección</th><th>Decisión</th><th>Motivo</th></tr></thead><tbody>{events.data.slice(0, 20).map((item) => <tr key={item.id}><td>{dateTime(item.observed_at)}</td><td>{item.normalized_plate || "—"}</td><td>{item.direction}</td><td><Status value={item.decision}/></td><td>{item.reason || "—"}</td></tr>)}</tbody></table></div> : <Empty/>}</Panel>
    {decision && <Modal title={decision.type === "approve" ? "Aprobar solicitud" : "Rechazar solicitud"} onClose={() => setDecision(null)}><p className="muted small">La decisión queda auditada y el backend revalida las reglas antes de abrir la barrera.</p><Field label="Motivo"><textarea value={reason} onChange={(event) => setReason(event.target.value)}/></Field><div className="form-actions"><button className="button button-secondary" onClick={() => setDecision(null)}>Cancelar</button><button className="button button-primary" disabled={reason.trim().length < 3 || busy} onClick={decide}>Guardar decisión</button></div></Modal>}{notice}
  </div>;
}
