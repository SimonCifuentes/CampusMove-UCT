"use client";
import { useRouter } from "next/navigation";
import { useState } from "react";
import { api, userSchema, type User } from "@/lib/api";
import { Field, Heading, Panel, Status, useNotice } from "../ui";

export function ProfilePage({ user }: { user: User }) {
  const router = useRouter(); const { notify, notice } = useNotice();
  const [name, setName] = useState(user.full_name); const [rut, setRut] = useState(user.rut ?? ""); const [career, setCareer] = useState(user.career ?? ""); const [current, setCurrent] = useState(""); const [next, setNext] = useState(""); const [busy, setBusy] = useState(false);
  async function saveName() {
    setBusy(true);
    try { await api(`users/${user.id}`, { method: "PATCH", body: { full_name: name, rut, career }, schema: userSchema }); notify("Perfil actualizado."); router.refresh(); }
    catch (cause) { notify(cause instanceof Error ? cause.message : "No se pudo guardar.", true); } finally { setBusy(false); }
  }
  async function changePassword() {
    setBusy(true);
    try { const response = await fetch("/api/session/password", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ current_password: current, new_password: next }) });
      if (!response.ok) { const payload = await response.json().catch(() => ({})); throw new Error(typeof payload.detail === "string" ? payload.detail : "No se pudo cambiar la contraseña."); }
      router.replace("/login"); router.refresh();
    } catch (cause) { notify(cause instanceof Error ? cause.message : "No se pudo cambiar la contraseña.", true); } finally { setBusy(false); }
  }
  return <div className="stack"><Heading kicker="CUENTA" title="Mi perfil" description="Gestiona tus datos y credenciales de acceso."/>
    <div className="grid-two"><Panel title="Datos personales" subtitle="El RUT y la carrera solo los puede consultar Administración"><div className="stack"><div className="kpi-line"><span>Correo electrónico</span><strong>{user.email}</strong></div><div className="kpi-line"><span>Estado</span><Status value={user.is_active ? "ACTIVE" : "INACTIVE"}/></div><div className="kpi-line"><span>Rol</span><strong>{user.roles.join(", ")}</strong></div><Field label="Nombre completo"><input maxLength={160} value={name} onChange={(event) => setName(event.target.value)}/></Field><Field label="RUT"><input maxLength={12} placeholder="12.345.678-5" value={rut} onChange={(event) => setRut(event.target.value)}/></Field><Field label="Carrera"><input maxLength={120} placeholder="Ej.: Ingeniería Civil" value={career} onChange={(event) => setCareer(event.target.value)}/></Field><button className="button button-primary" disabled={busy || name.trim().length < 2 || rut.trim().length < 8 || career.trim().length < 2} onClick={saveName}>Guardar perfil</button></div></Panel>
      <Panel title="Cambiar contraseña" subtitle="Se cerrarán todas tus sesiones activas"><div className="stack"><Field label="Contraseña actual"><input type="password" autoComplete="current-password" value={current} onChange={(event) => setCurrent(event.target.value)}/></Field><Field label="Nueva contraseña"><input type="password" autoComplete="new-password" value={next} onChange={(event) => setNext(event.target.value)}/></Field><button className="button button-primary" disabled={busy || !current || next.length < 12} onClick={changePassword}>Actualizar contraseña</button></div></Panel></div>{notice}
  </div>;
}
