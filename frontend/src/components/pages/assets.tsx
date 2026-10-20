"use client";
import { useState } from "react";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { zodResolver } from "@hookform/resolvers/zod";
import { useForm } from "react-hook-form";
import { z } from "zod";
import { Pencil, Plus, QrCode, Search, Trash2 } from "lucide-react";
import { api, bicycleSchema, listSchema, vehicleSchema, type Bicycle, type Vehicle } from "@/lib/api";
import { Empty, ErrorBox, Field, Heading, Loading, Modal, Panel, Status, useNotice } from "../ui";

const assetFormSchema = z.object({
  plate: z.string().optional(), identifier: z.string().optional(), vehicle_type: z.enum(["CAR", "MOTORCYCLE"]),
  brand: z.string().max(80), model: z.string().max(80), color: z.string().max(40),
  serial_number: z.string().max(80), description: z.string().max(160),
});
type FormValues = z.infer<typeof assetFormSchema>;

function AssetForm({ kind, item, onDone, onCancel }: { kind: "vehicles" | "bicycles"; item?: Vehicle | Bicycle; onDone: () => void; onCancel: () => void }) {
  const [error, setError] = useState(""); const [saving, setSaving] = useState(false);
  const vehicle = item && "plate" in item ? item : undefined;
  const bicycle = item && "identifier" in item ? item : undefined;
  const form = useForm<FormValues>({ resolver: zodResolver(assetFormSchema), defaultValues: {
    plate: vehicle?.plate || "", identifier: bicycle?.identifier || "", vehicle_type: vehicle?.vehicle_type === "MOTORCYCLE" ? "MOTORCYCLE" : "CAR",
    brand: item?.brand || "", model: item?.model || "", color: item?.color || "", serial_number: bicycle?.serial_number || "", description: item?.description || "",
  } });
  async function save(values: FormValues) {
    if (kind === "vehicles" && !values.plate?.trim()) { setError("Ingresa una patente."); return; }
    if (kind === "bicycles" && !values.identifier?.trim()) { setError("Ingresa un identificador."); return; }
    setSaving(true); setError("");
    const common = { brand: values.brand || null, model: values.model || null, color: values.color || null, description: values.description || null };
    const body = kind === "vehicles" ? { ...common, plate: values.plate, vehicle_type: values.vehicle_type } :
      { ...common, identifier: values.identifier, serial_number: values.serial_number || null };
    try { await api(`${kind}${item ? `/${item.id}` : ""}`, { method: item ? "PATCH" : "POST", body }); onDone(); }
    catch (cause) { setError(cause instanceof Error ? cause.message : "No se pudo guardar."); }
    finally { setSaving(false); }
  }
  return <form onSubmit={form.handleSubmit(save)}><div className="form-grid">
    {kind === "vehicles" ? <><Field label="Patente" error={form.formState.errors.plate?.message}><input autoComplete="off" {...form.register("plate")}/></Field><Field label="Tipo"><select {...form.register("vehicle_type")}><option value="CAR">Automóvil</option><option value="MOTORCYCLE">Motocicleta</option></select></Field></> : <><Field label="Identificador" error={form.formState.errors.identifier?.message}><input {...form.register("identifier")}/></Field><Field label="N.º de serie"><input {...form.register("serial_number")}/></Field></>}
    <Field label="Marca"><input {...form.register("brand")}/></Field><Field label="Modelo"><input {...form.register("model")}/></Field>
    <Field label="Color"><input {...form.register("color")}/></Field><Field label="Descripción"><input {...form.register("description")}/></Field>
  </div>{error && <div className="info-strip error-strip" role="alert" style={{ marginTop: 14 }}>{error}</div>}
    <div className="form-actions"><button type="button" className="button button-secondary" onClick={onCancel}>Cancelar</button><button className="button button-primary" disabled={saving}>{saving ? "Guardando…" : item ? "Guardar cambios" : "Registrar"}</button></div>
  </form>;
}

export function AssetsPage({ kind }: { kind: "vehicles" | "bicycles" }) {
  const queryClient = useQueryClient(); const { notify, notice } = useNotice();
  const [search, setSearch] = useState(""); const [editing, setEditing] = useState<Vehicle | Bicycle | null | "new">(null);
  const [removing, setRemoving] = useState<Vehicle | Bicycle | null>(null); const [busy, setBusy] = useState(false);
  const [qrResult, setQrResult] = useState<{ bicycleId: number; token: string; svg: string; expiresAt: string } | null>(null);
  const [qrBusy, setQrBusy] = useState(false);
  const vehicles = useQuery({ queryKey: ["vehicles"], enabled: kind === "vehicles", queryFn: () => api("vehicles", { schema: listSchema(vehicleSchema) }) });
  const bicycles = useQuery({ queryKey: ["bicycles"], enabled: kind === "bicycles", queryFn: () => api("bicycles", { schema: listSchema(bicycleSchema) }) });
  const query = kind === "vehicles" ? vehicles : bicycles;
  const items = (kind === "vehicles" ? vehicles.data : bicycles.data) || [];
  const filtered = items.filter((item) => ("plate" in item ? item.plate : item.identifier).toLowerCase().includes(search.toLowerCase()));
  async function remove() {
    if (!removing) return; setBusy(true);
    try { await api(`${kind}/${removing.id}`, { method: "DELETE" }); await queryClient.invalidateQueries({ queryKey: [kind] }); notify("Recurso desactivado correctamente."); setRemoving(null); }
    catch (cause) { notify(cause instanceof Error ? cause.message : "No se pudo desactivar.", true); }
    finally { setBusy(false); }
  }
  async function issueQr(bicycle: Bicycle) {
    setQrBusy(true);
    try {
      const result = await api<{ qr_token: string; qr_svg: string; expires_at: string }>(`bicycles/${bicycle.id}/qr-credentials`, { method: "POST", body: { valid_hours: 720 } });
      setQrResult({ bicycleId: bicycle.id, token: result.qr_token, svg: result.qr_svg, expiresAt: result.expires_at });
      notify("QR emitido. El QR anterior de esta bicicleta quedó revocado.");
    } catch (cause) { notify(cause instanceof Error ? cause.message : "No se pudo emitir el QR.", true); }
    finally { setQrBusy(false); }
  }
  const title = kind === "vehicles" ? "Mis vehículos" : "Mis bicicletas";
  return <div className="stack"><Heading kicker="MI ESPACIO" title={title} description="Registra y gestiona solo los recursos de tu cuenta."
    actions={<button className="button button-primary" onClick={() => setEditing("new")}><Plus size={16}/> Registrar {kind === "vehicles" ? "vehículo" : "bicicleta"}</button>}/>
    <Panel title="Registro" subtitle={`${items.length} ${kind === "vehicles" ? "vehículos" : "bicicletas"} en tu cuenta`} action={<div className="toolbar"><Search size={15} className="muted"/><input className="search-field" aria-label="Buscar recurso" placeholder="Buscar por identificador" value={search} onChange={(event) => setSearch(event.target.value)}/></div>}>
      {query.isPending ? <Loading/> : query.error ? <ErrorBox error={query.error}/> : filtered.length ? <div className="table-scroll"><table className="data-table"><thead><tr><th>Identificador</th><th>Marca / Modelo</th><th>Color</th><th>Estado</th><th>Acciones</th></tr></thead><tbody>
        {filtered.map((item) => <tr key={item.id}><td className="strong-cell">{"plate" in item ? item.plate : item.identifier}</td><td>{item.brand || "—"} {item.model || ""}</td><td>{item.color || "—"}</td><td><Status value={item.is_active ? "ACTIVE" : "INACTIVE"}/></td><td><div className="table-actions">{kind === "bicycles" && item.is_active && <button disabled={qrBusy} className="button button-secondary button-small" onClick={() => issueQr(item as Bicycle)}><QrCode size={13}/> QR seguro</button>}<button className="button button-secondary button-small" onClick={() => setEditing(item)}><Pencil size={13}/> Editar</button><button disabled={!item.is_active} className="button button-danger button-small" onClick={() => setRemoving(item)}><Trash2 size={13}/> Baja</button></div></td></tr>)}
      </tbody></table></div> : <Empty title="Sin recursos" text="Registra tu primer recurso para gestionar reservas."/>}
    </Panel>
    {editing && <Modal title={editing === "new" ? `Registrar ${kind === "vehicles" ? "vehículo" : "bicicleta"}` : "Editar recurso"} onClose={() => setEditing(null)}><AssetForm key={editing === "new" ? "new" : editing.id} kind={kind} item={editing === "new" ? undefined : editing} onCancel={() => setEditing(null)} onDone={async () => { setEditing(null); await queryClient.invalidateQueries({ queryKey: [kind] }); notify("Recurso guardado correctamente."); }}/></Modal>}
    {qrResult && <Modal title="QR de bicicleta" onClose={() => setQrResult(null)}><div className="stack" style={{ alignItems: "center", textAlign: "center" }}><p>Escanea este código desde el panel de guardia. Se muestra solo en esta sesión.</p><img width="240" height="240" alt="Credencial QR de bicicleta" src={`data:image/svg+xml;utf8,${encodeURIComponent(qrResult.svg)}`}/><strong>Vigente hasta {new Date(qrResult.expiresAt).toLocaleString("es-CL")}</strong><p className="muted small">Si cierras esta ventana, genera uno nuevo para reemplazarlo.</p><button className="button button-secondary" onClick={() => navigator.clipboard?.writeText(qrResult.token)}>Copiar token para la simulación</button></div></Modal>}
    {removing && <Modal title="Confirmar baja lógica" onClose={() => setRemoving(null)}><p>El recurso quedará inactivo. Su historial se conservará.</p><div className="form-actions"><button className="button button-secondary" onClick={() => setRemoving(null)}>Cancelar</button><button className="button button-danger" disabled={busy} onClick={remove}>Confirmar baja</button></div></Modal>}{notice}
  </div>;
}
