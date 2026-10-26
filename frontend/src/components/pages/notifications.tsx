"use client";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { Bell, Check } from "lucide-react";
import { api } from "@/lib/api";
import { Empty, ErrorBox, Heading, Loading, Panel, Status, useNotice } from "../ui";

type Notification = { id: number; type: string; title: string; message: string; read_at: string | null; created_at: string };

export function NotificationsPage() {
  const client = useQueryClient();
  const { notify, notice } = useNotice();
  const items = useQuery({ queryKey: ["notifications"], queryFn: () => api<Notification[]>("notifications"), refetchInterval: 10000 });
  async function markRead(id: number) {
    try { await api(`notifications/${id}/read`, { method: "POST" }); await client.invalidateQueries({ queryKey: ["notifications"] }); }
    catch (cause) { notify(cause instanceof Error ? cause.message : "No se pudo actualizar la notificación.", true); }
  }
  return <div className="stack"><Heading kicker="CENTRO DE AVISOS" title="Notificaciones" description="Avisos persistentes vinculados a reservas y operación."/>
    <Panel title="Actividad reciente" subtitle="Se actualiza automáticamente cada 10 segundos">
      {items.isPending ? <Loading/> : items.error ? <ErrorBox error={items.error}/> : items.data?.length ? <div className="notification-list-scroll"><div className="stack">{items.data.map((item) => <article className="panel" key={item.id} style={{ padding: 16, opacity: item.read_at ? .72 : 1 }}><div className="row-between"><div className="row"><Bell size={16}/><strong>{item.title}</strong><Status value={item.read_at ? "READ" : "NEW"}/></div>{!item.read_at && <button className="button button-secondary button-small" onClick={() => markRead(item.id)}><Check size={13}/> Marcar leída</button>}</div><p>{item.message}</p><small className="muted">{new Date(item.created_at).toLocaleString("es-CL")}</small></article>)}</div></div> : <Empty title="Sin notificaciones" text="Los avisos de reservas y accesos aparecerán aquí."/>}
    </Panel>{notice}</div>;
}
