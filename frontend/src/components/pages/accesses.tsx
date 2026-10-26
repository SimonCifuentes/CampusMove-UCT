"use client";
import { useQuery } from "@tanstack/react-query";
import { DoorOpen } from "lucide-react";
import { api, campusSchema, dateTime, listSchema, lotSchema } from "@/lib/api";
import { Empty, ErrorBox, Heading, Loading, Panel, Status } from "../ui";

type AccessRecord = {
  id: number;
  parking_lot_id: number;
  direction: string;
  observed_at: string;
  authorization_result: string | null;
  command_status: string | null;
  passage_confirmed_at: string | null;
  source: string;
};

export function AccessHistoryPage() {
  return <div className="stack user-access-page">
    <Heading kicker="MI ACTIVIDAD" title="Historial de accesos" description="Revisa los intentos y pasos asociados a tu cuenta en los recintos UCT."/>
    <div className="info-strip"><DoorOpen size={17}/> Solo verás movimientos asociados a tu cuenta. Los visitantes sin cuenta no aparecen vinculados a perfiles de usuario.</div>
    <AccessHistoryPanel/>
  </div>;
}

export function AccessHistoryPanel() {
  const accesses = useQuery({
    queryKey: ["my-access-history"],
    queryFn: () => api<AccessRecord[]>("users/me/access-history"),
  });
  const lots = useQuery({ queryKey: ["lots"], queryFn: () => api("parking-lots", { schema: listSchema(lotSchema) }) });
  const campuses = useQuery({ queryKey: ["campuses"], queryFn: () => api("campuses", { schema: listSchema(campusSchema) }) });

  return <Panel title="Movimientos de mi cuenta" subtitle="Intentos de acceso y pasos físicos confirmados">
    {accesses.isPending || lots.isPending || campuses.isPending ? <Loading/> : accesses.error || lots.error || campuses.error
      ? <ErrorBox error={accesses.error || lots.error || campuses.error}/>
      : accesses.data?.length ? <div className="table-scroll"><table className="data-table user-access-table">
        <thead><tr><th>Fecha y hora</th><th>Recinto</th><th>Movimiento</th><th>Autorización</th><th>Confirmación</th><th>Origen</th></tr></thead>
        <tbody>{accesses.data.map((item) => {
          const lot = lots.data?.find((entry) => entry.id === item.parking_lot_id);
          const campus = campuses.data?.find((entry) => entry.id === lot?.campus_id);
          return <tr key={item.id}>
            <td>{dateTime(item.observed_at)}</td>
            <td><strong>{lot?.name || `Recinto #${item.parking_lot_id}`}</strong>{campus && <small className="muted" style={{ display: "block" }}>{campus.name}</small>}</td>
            <td>{item.direction === "ENTRY" ? "Entrada" : item.direction === "EXIT" ? "Salida" : "Movimiento"}</td>
            <td><Status value={item.authorization_result || "PENDING"}/></td>
            <td>{item.passage_confirmed_at ? <><Status value="CONFIRMED"/><small className="muted" style={{ display: "block" }}>{dateTime(item.passage_confirmed_at)}</small></> : item.authorization_result === "ALLOW" && item.command_status === "OPENED" ? <Status value="PENDING"/> : item.authorization_result === "PENDING_GUARD" ? <Status value="PENDING_GUARD"/> : <Status value="NOT_EXECUTED"/>}</td>
            <td>{item.source === "SIMULATOR" || item.source === "MOCK" ? "Simulación" : item.source}</td>
          </tr>;
        })}</tbody>
      </table></div> : <Empty title="Todavía no hay accesos" text="Los eventos autorizados aparecerán aquí cuando estén vinculados a tu cuenta."/>}
  </Panel>;
}
