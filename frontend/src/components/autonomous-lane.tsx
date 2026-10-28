"use client";

import { useEffect, useRef, useState } from "react";
import { ArrowDownToLine, ArrowUpFromLine, Bike, Camera, Car, CarFront, Check, CircleCheck, CircleDot, Radio, ShieldAlert } from "lucide-react";

export type LaneActor = {
  id: number; ordinal: number; type: string; plate: string | null;
  credential_identifier: string | null; world_state: string;
  inside_after_exit_rejection?: boolean;
};

export type LaneRun = {
  id: number; scenario_name: string; lot_kind?: string | null;
  occupancy: { known: number; capacity: number; world_inside: number; unobserved_difference: number };
  counters: Record<string, number>;
  actors: LaneActor[];
  cameras: Array<{ id: number; name: string; direction: string; connection?: string }>;
  barriers: Array<{ access_point_id: number; state: string; mode?: string }>;
};

const barrierLabel: Record<string, string> = { OPEN: "Abierta", CLOSED: "Cerrada", OPENING: "Abriendo", CLOSING: "Cerrando", ERROR: "Con falla", UNKNOWN: "Sin confirmar" };
const actorName = (actor: LaneActor) => actor.plate || actor.credential_identifier || `Móvil #${actor.ordinal}`;

/** Same read-only, backend-driven access animation shared by Administration and Guardia. */
export function AutonomousLane({ run, status }: { run: LaneRun; status: string }) {
  const [crossing, setCrossing] = useState<Record<number, LaneActor>>({});
  const [exiting, setExiting] = useState<Record<number, LaneActor>>({});
  const previous = useRef<{ runId: number; states: Map<number, string>; maxId: number } | null>(null);
  const timers = useRef(new Map<number, number>());
  const exitTimers = useRef(new Map<number, number>());

  useEffect(() => {
    const states = new Map(run.actors.map((actor) => [actor.id, actor.world_state]));
    const prior = previous.current;
    if (!prior || prior.runId !== run.id) {
      timers.current.forEach(window.clearTimeout); timers.current.clear();
      exitTimers.current.forEach(window.clearTimeout); exitTimers.current.clear();
      setCrossing({}); setExiting({});
      previous.current = { runId: run.id, states, maxId: Math.max(0, ...states.keys()) };
      return;
    }
    for (const actor of run.actors) {
      const old = prior.states.get(actor.id);
      const entered = actor.world_state === "INSIDE" && ((old !== undefined && old !== "INSIDE") || (old === undefined && actor.id > prior.maxId));
      const left = actor.world_state === "OUTSIDE" && old !== undefined && ["INSIDE", "EXIT_PENDING"].includes(old);
      if (entered) {
        setCrossing((current) => ({ ...current, [actor.id]: actor }));
        const oldTimer = timers.current.get(actor.id); if (oldTimer) window.clearTimeout(oldTimer);
        timers.current.set(actor.id, window.setTimeout(() => { setCrossing((current) => { const next = { ...current }; delete next[actor.id]; return next; }); timers.current.delete(actor.id); }, 2600));
      }
      if (left) {
        setExiting((current) => ({ ...current, [actor.id]: actor }));
        const oldTimer = exitTimers.current.get(actor.id); if (oldTimer) window.clearTimeout(oldTimer);
        exitTimers.current.set(actor.id, window.setTimeout(() => { setExiting((current) => { const next = { ...current }; delete next[actor.id]; return next; }); exitTimers.current.delete(actor.id); }, 2600));
      }
    }
    previous.current = { runId: run.id, states, maxId: Math.max(prior.maxId, ...states.keys()) };
  }, [run.id, run.actors]);
  useEffect(() => () => { timers.current.forEach(window.clearTimeout); exitTimers.current.forEach(window.clearTimeout); }, []);

  const entry = run.cameras.find((point) => ["ENTRY", "BIDIRECTIONAL"].includes(point.direction));
  const exit = run.cameras.find((point) => point.direction === "EXIT") || run.cameras.find((point) => point.direction === "BIDIRECTIONAL");
  const entryGate = run.barriers.find((barrier) => barrier.access_point_id === entry?.id);
  const exitGate = run.barriers.find((barrier) => barrier.access_point_id === exit?.id);
  const samePoint = !!entry && !!exit && entry.id === exit.id;
  const inside = run.actors.filter((actor) => actor.world_state === "INSIDE" || actor.inside_after_exit_rejection);
  const parked = inside.filter((actor) => !crossing[actor.id] && !exiting[actor.id]);

  return <section className="auto-lane" aria-label="Recorrido de simulación en vivo">
    <div className="auto-lane-heading"><div className="auto-live-indicator"><i/> {status === "RUNNING" ? "SIMULACIÓN EN VIVO" : status === "PAUSED" ? "SIMULACIÓN EN PAUSA" : "RECORRIDO RECIENTE"}</div><span><Camera size={13}/>{run.cameras.length ? `${run.cameras.length} punto(s) simulado(s)` : "Sin cámaras configuradas"}</span></div>
    <div className="auto-flow-steps" aria-label="Etapas del acceso"><div className="auto-flow-step active"><span><Camera size={14}/></span><div><strong>Lectura</strong><small>Patente o credencial</small></div></div><i/><div className={`auto-flow-step ${run.counters.entry_pending ? "active waiting" : ""}`}><span><ShieldAlert size={14}/></span><div><strong>Autorización</strong><small>{run.counters.entry_pending ? "Acceso permitido" : "Reglas del recinto"}</small></div></div><i/><div className={`auto-flow-step ${entryGate?.state === "OPEN" || exitGate?.state === "OPEN" ? "active waiting" : ""}`}><span><CircleDot size={14}/></span><div><strong>Barreras</strong><small>Entrada {entryGate ? barrierLabel[entryGate.state] || "Sin confirmar" : "—"} · Salida {exitGate ? barrierLabel[exitGate.state] || "Sin confirmar" : "—"}</small></div></div><i/><div className="auto-flow-step active"><span><Check size={14}/></span><div><strong>Paso y ocupación</strong><small>{run.occupancy.world_inside} dentro · simulación</small></div></div></div>
    <div className="auto-road-scene auto-dual-lanes">
      <section className="auto-direction-row" aria-label="Vía de entrada">
        <div className="auto-direction-row-head"><strong><ArrowDownToLine size={15}/> ENTRADA</strong><span>{entry?.name || "Punto de entrada"} · cámara virtual</span><span className="auto-point-state">{entryGate ? barrierLabel[entryGate.state] || "Sin confirmar" : "Sin barrera"}</span></div>
        <div className="auto-direction-track entry-track"><div className="auto-lane-road"><div className="auto-road-markings"/><div className="auto-vehicles">{run.actors.filter((actor) => ["QUEUED", "ENTRY_PENDING"].includes(actor.world_state)).slice(-3).map((actor) => <div key={actor.id} className={`auto-car auto-car-${actor.world_state.toLowerCase()}`}><span className="auto-car-icon">{actor.type === "BICYCLE" ? <Bike size={23}/> : <CarFront size={24}/>}</span><small>{actorName(actor)}</small><em>{actor.world_state === "QUEUED" ? "Acercándose" : "Autorizado · esperando"}</em></div>)}</div>{!run.actors.some((actor) => ["QUEUED", "ENTRY_PENDING"].includes(actor.world_state)) && !Object.keys(crossing).length && <div className="auto-lane-clear"><CircleCheck size={16}/><span><strong>Vía despejada</strong><small>Esperando próximo vehículo</small></span></div>}</div><div className={`auto-direction-gate ${entryGate?.state === "OPEN" ? "gate-open" : ""}`}><i/><small>{entryGate ? barrierLabel[entryGate.state] || "Sin confirmar" : "Sin configurar"}</small></div><div className="auto-direction-lot"><div><strong>RECINTO</strong><span>{run.occupancy.known}/{run.occupancy.capacity} observados</span></div><section>{parked.slice(-3).map((actor) => <span key={actor.id} className={actor.inside_after_exit_rejection ? "auto-exit-rejected" : undefined} title={actorName(actor)}>{actor.type === "BICYCLE" ? <Bike size={18}/> : <CarFront size={19}/>}</span>)}{parked.length > 3 && <b>+{parked.length - 3}</b>}{!inside.length && <small>Vacío</small>}</section></div>{Object.values(crossing).map((actor) => <div className="auto-moving-vehicle" key={actor.id}><span>{actor.type === "BICYCLE" ? <Bike size={25}/> : <Car size={27}/>}</span><div><strong>{actorName(actor)}</strong><small>Ingresando al recinto</small></div></div>)}</div>
        <div className="auto-direction-caption"><ArrowDownToLine size={13}/>Exterior → recinto<span/><strong>{entry?.name || "Entrada no configurada"}</strong></div>
      </section>
      {exit ? <section className="auto-direction-row" aria-label="Vía de salida"><div className="auto-direction-row-head"><strong><ArrowUpFromLine size={15}/> SALIDA</strong><span>{exit.name} · {samePoint ? "Punto bidireccional compartido" : "Punto independiente · cámara virtual"}</span><span className="auto-point-state">{exitGate ? barrierLabel[exitGate.state] || "Sin confirmar" : "Sin barrera"}</span></div><div className="auto-direction-track exit-track"><div className="auto-direction-lot"><div><strong>RECINTO</strong><span>{run.occupancy.world_inside} dentro · simulación</span></div><section>{parked.slice(-3).map((actor) => <span key={actor.id} className={actor.inside_after_exit_rejection ? "auto-exit-rejected" : undefined} title={actorName(actor)}>{actor.type === "BICYCLE" ? <Bike size={18}/> : <CarFront size={19}/>}</span>)}{parked.length > 3 && <b>+{parked.length - 3}</b>}{!inside.length && <small>Vacío</small>}</section></div><div className={`auto-direction-gate ${exitGate?.state === "OPEN" ? "gate-open" : ""}`}><i/><small>{exitGate ? barrierLabel[exitGate.state] || "Sin confirmar" : "Sin configurar"}</small></div><div className="auto-lane-road"><div className="auto-road-markings"/><div className="auto-vehicles">{run.actors.filter((actor) => actor.world_state === "EXIT_PENDING").slice(-3).map((actor) => <div key={actor.id} className="auto-car auto-car-exit_pending"><span className="auto-car-icon">{actor.type === "BICYCLE" ? <Bike size={23}/> : <CarFront size={24}/>}</span><small>{actorName(actor)}</small><em>Salida autorizada</em></div>)}</div>{!run.actors.some((actor) => actor.world_state === "EXIT_PENDING") && !Object.keys(exiting).length && <div className="auto-lane-clear"><CircleCheck size={16}/><span><strong>Vía despejada</strong><small>Sin salidas en curso</small></span></div>}</div>{Object.values(exiting).map((actor) => <div className="auto-moving-vehicle exit-motion" key={actor.id}><span>{actor.type === "BICYCLE" ? <Bike size={25}/> : <Car size={27}/>}</span><div><strong>{actorName(actor)}</strong><small>Saliendo del recinto</small></div></div>)}</div><div className="auto-direction-caption"><ArrowUpFromLine size={13}/>Recinto → exterior<span/><strong>{samePoint ? "Mismo punto en sentido inverso" : "Barrera y cámara de salida"}</strong></div></section> : <div className="info-strip warning-strip">No hay un punto de salida activo configurado para este recinto.</div>}
    </div>
    <div className="auto-lane-foot"><span><Radio size={13}/> Estado recibido del mismo simulador · actualización automática</span><span>{samePoint ? "Punto bidireccional compartido" : `${Number(!!entryGate) + Number(!!exitGate)} barreras virtuales`} · solo lectura</span></div>
  </section>;
}
