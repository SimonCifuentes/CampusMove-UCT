"""Administrative control and read-only monitoring of durable mock scenarios."""

from datetime import timedelta
from hashlib import sha256
from secrets import token_urlsafe
from typing import Annotated, Literal
from uuid import uuid4

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import func, select, text
from sqlalchemy.orm import Session

from app.models import (
    AccessEvent,
    AccessPoint,
    AuditLog,
    Bicycle,
    BicycleQrCredential,
    ParkingLot,
    ParkingSession,
    SimulationActor,
    SimulationRun,
)
from app.security import AuthContext, get_db, require_roles, utcnow
from app.services.autonomous_simulator import SCENARIOS, WORKER_LOCK_KEY, worker_enabled
from app.services.live_events import record_live_event
from app.services.lot_policy import occupancy_snapshot
from app.services.reservations import availability_for_interval

router = APIRouter(prefix="/api/v1/admin/simulator", tags=["autonomous simulator"])
AdminAuth = Annotated[AuthContext, Depends(require_roles("ADMIN"))]


class StartRunIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    parking_lot_id: int = Field(gt=0)
    scenario: Literal[
        "NORMAL", "RUSH_HOUR", "NEAR_FULL", "LOT_FULL", "RESERVED_ARRIVALS",
        "RESERVATION_NO_SHOW", "VISITORS", "UNAUTHORIZED", "CAMERA_FAILURE",
        "BARRIER_FAILURE", "DUPLICATE_READS", "ENTRY_ONLY", "BICYCLE_HIGH_DEMAND",
    ] = "NORMAL"
    seed: int = Field(default=20261020, ge=0, le=2_000_000_000)
    speed_percent: int = Field(default=100, ge=25, le=1000)
    intensity: int = Field(default=3, ge=1, le=20)
    max_movements: int = Field(default=50, ge=1, le=500)


class SmartCampusDemoIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    enabled: bool = True
    entry_access_point_id: int = Field(gt=0)
    exit_access_point_id: int | None = Field(default=None, gt=0)
    entry_camera_sense: Literal["acercandose", "alejandose", "sentido_sin_configuracion"]
    entry_interpreted_as: Literal["ENTRY", "EXIT", "UNKNOWN"]
    exit_camera_sense: Literal["acercandose", "alejandose", "sentido_sin_configuracion"] = "sentido_sin_configuracion"
    exit_interpreted_as: Literal["ENTRY", "EXIT", "UNKNOWN"] = "UNKNOWN"
    traffic_intensity: int = Field(default=3, ge=1, le=20)
    read_failure_probability: float = Field(default=0.03, ge=0, le=1)
    duplicate_probability: float = Field(default=0.02, ge=0, le=1)
    masked_probability: float = Field(default=0.18, ge=0, le=1)
    camera_disconnect_probability: float = Field(default=0.01, ge=0, le=1)
    delay_ms: int = Field(default=0, ge=0, le=300_000)


def _run_out(run: SimulationRun | None, db: Session) -> dict:
    if run is None:
        return {"status": "IDLE", "worker_available": worker_enabled(), "run": None,
                "scenarios": [{"id": key, "name": value} for key, value in SCENARIOS.items()]}
    lot_id = run.settings["parking_lot_id"]
    lot = db.get(ParkingLot, lot_id)
    counts = dict(db.execute(select(SimulationActor.world_state, func.count())
                             .where(SimulationActor.run_id == run.id)
                             .group_by(SimulationActor.world_state)).all())
    # A denied or expired exit command is not a physical exit: retain that
    # actor in the simulated lot until an operator reconciles the situation.
    rejected_exits = db.scalar(select(func.count()).select_from(SimulationActor).join(
        AccessEvent, AccessEvent.id == SimulationActor.last_access_event_id
    ).where(SimulationActor.run_id == run.id,
            SimulationActor.world_state == "ERROR",
            AccessEvent.direction == "EXIT",
            AccessEvent.passage_confirmed_at.is_(None))) or 0
    world_inside = counts.get("INSIDE", 0) + counts.get("EXIT_PENDING", 0) + rejected_exits
    snapshot = occupancy_snapshot(db, lot_id)
    availability = availability_for_interval(db, lot, utcnow(), utcnow() + timedelta(minutes=30)) if lot else None
    actors = list(db.scalars(select(SimulationActor).where(
        SimulationActor.run_id == run.id).order_by(SimulationActor.ordinal.desc()).limit(30)))
    actor_event_ids = [actor.last_access_event_id for actor in actors if actor.last_access_event_id]
    actor_events = {event.id: event for event in db.scalars(
        select(AccessEvent).where(AccessEvent.id.in_(actor_event_ids))).all()} if actor_event_ids else {}
    events = list(db.scalars(select(AccessEvent).where(
        AccessEvent.source == "SIMULATOR",
        AccessEvent.external_event_id.like(f"AUTO:{run.run_key}:%"),
    ).order_by(AccessEvent.id.desc()).limit(50)))
    points = list(db.scalars(select(AccessPoint).where(
        AccessPoint.parking_lot_id == lot_id).order_by(AccessPoint.id)))
    event_scope = select(AccessEvent.id).where(
        AccessEvent.source == "SIMULATOR",
        AccessEvent.external_event_id.like(f"AUTO:{run.run_key}:%"),
    ).exists()
    visitor_count = db.scalar(select(func.count()).select_from(AccessEvent).where(
        event_scope, AccessEvent.user_id.is_(None), AccessEvent.normalized_plate.is_not(None))) or 0
    return {
        "status": run.status, "worker_available": worker_enabled(),
        "scenarios": [{"id": key, "name": value} for key, value in SCENARIOS.items()],
        "run": {
            "id": run.id, "run_key": run.run_key, "scenario": run.scenario,
            "scenario_name": SCENARIOS.get(run.scenario, run.scenario), "seed": run.seed,
            "speed_percent": run.speed_percent, "intensity": run.intensity,
            "max_movements": run.max_movements, "tick_count": run.tick_count,
            "started_at": run.started_at, "paused_at": run.paused_at, "stopped_at": run.stopped_at,
            "campus_id": lot.campus_id if lot else None, "campus_name": lot.campus.name if lot else None,
            "parking_lot_id": lot_id, "parking_lot_name": lot.name if lot else None,
            "lot_kind": lot.kind if lot else None,
            "occupancy": {"known": snapshot.effective, "capacity": lot.capacity if lot else 0,
                          "available": availability.unreserved_capacity if availability else 0,
                          "world_inside": world_inside,
                          "unobserved_difference": abs(world_inside - snapshot.effective)},
            "counters": {"arriving": counts.get("QUEUED", 0),
                         "entry_pending": counts.get("ENTRY_PENDING", 0),
                         "inside_world": world_inside, "exit_pending": counts.get("EXIT_PENDING", 0),
                         "rejected_exits": rejected_exits,
                         "outside_world": counts.get("OUTSIDE", 0),
                         "denied": counts.get("DENIED", 0), "errors": counts.get("ERROR", 0),
                         "visitors": visitor_count},
            "cameras": [{"id": point.id, "name": point.name, "direction": point.direction,
                         "connection": "MOCK_CONNECTED" if point.is_active and point.operational_status == "ACTIVE" else "MOCK_DISCONNECTED",
                         "is_active": point.is_active, "operational_status": point.operational_status}
                        for point in points],
            "barriers": [{"access_point_id": point.id, "state": point.barrier_state,
                          "mode": point.barrier_mode} for point in points],
            "actors": [{"id": actor.id, "ordinal": actor.ordinal, "type": actor.actor_type,
                        "plate": actor.plate, "credential_identifier": actor.bicycle_identifier,
                        "world_state": actor.world_state,
                        "inside_after_exit_rejection": (
                            actor.world_state == "ERROR"
                            and actor.last_access_event_id in actor_events
                            and actor_events[actor.last_access_event_id].direction == "EXIT"
                            and actor_events[actor.last_access_event_id].passage_confirmed_at is None
                        ),
                        "next_action_at": actor.next_action_at, "last_error": actor.last_error,
                        "last_access_event_id": actor.last_access_event_id}
                       for actor in reversed(actors)],
            "events": [{"id": event.id, "external_event_id": event.external_event_id,
                        "direction": event.direction, "plate": event.normalized_plate,
                        "reading_status": event.reading_status,
                        "decision": event.authorization_result, "reason": event.decision_reason,
                        "command_status": event.command_status,
                        "passage_confirmed_at": event.passage_confirmed_at,
                        "observed_at": event.observed_at} for event in events],
            "smartcampus_demo": {
                "enabled": bool(run.settings.get("smartcampus_demo", {}).get("enabled")),
                "entry_access_point_id": run.settings.get("smartcampus_demo", {}).get("entry_access_point_id"),
                "exit_access_point_id": run.settings.get("smartcampus_demo", {}).get("exit_access_point_id"),
                "pending_delivery": len(run.settings.get("smartcampus_demo", {}).get("pending_observations", [])),
            },
            "notes": run.settings.get("reservation_note"),
        },
    }


@router.get("")
def simulator_state(auth: AdminAuth, db: Annotated[Session, Depends(get_db)]):
    run = db.scalar(select(SimulationRun).where(
        SimulationRun.status.in_(("RUNNING", "PAUSED"))
    ).order_by(SimulationRun.id.desc()).limit(1))
    if run is None:
        run = db.scalar(select(SimulationRun).order_by(SimulationRun.id.desc()).limit(1))
    return _run_out(run, db)


@router.post("/start", status_code=201)
def start_simulation(body: StartRunIn, request: Request, auth: AdminAuth,
                     db: Annotated[Session, Depends(get_db)]):
    if not getattr(request.app.state.hikvision_adapter, "simulated_readings_enabled", False):
        raise HTTPException(409, "Autonomous simulation requires HIKVISION_MODE=mock")
    if db.bind.dialect.name == "postgresql":
        db.execute(text("SELECT pg_advisory_xact_lock(:lock_key)"), {"lock_key": WORKER_LOCK_KEY})
    active = db.scalar(select(SimulationRun).where(
        SimulationRun.status.in_(("RUNNING", "PAUSED"))).with_for_update())
    if active:
        raise HTTPException(409, "There is already an active simulation run")
    expected_kind = "BICYCLE" if body.scenario == "BICYCLE_HIGH_DEMAND" else "PARKING"
    lot = db.scalar(select(ParkingLot).where(ParkingLot.id == body.parking_lot_id,
                                            ParkingLot.kind == expected_kind).with_for_update())
    if lot is None or not lot.is_active:
        raise HTTPException(404, "Active parking lot for the selected scenario not found")
    entry_point = db.scalar(select(AccessPoint.id).where(
        AccessPoint.parking_lot_id == lot.id,
        AccessPoint.is_active.is_(True),
        AccessPoint.direction.in_(("ENTRY", "BIDIRECTIONAL")),
    ).limit(1))
    if entry_point is None:
        raise HTTPException(
            422,
            "Este recinto no tiene un punto de acceso de entrada activo. Configúralo en Estacionamientos > Configurar > Puntos de acceso antes de iniciar la simulación.",
        )
    run = SimulationRun(
        run_key=str(uuid4()), owner_user_id=auth.user.id, scenario=body.scenario,
        seed=body.seed, status="RUNNING", speed_percent=body.speed_percent,
        intensity=(20 if body.scenario in ("RUSH_HOUR", "LOT_FULL")
                   else max(body.intensity, 8) if body.scenario == "NEAR_FULL" else body.intensity),
        max_movements=body.max_movements,
        settings={"parking_lot_id": lot.id, "campus_id": lot.campus_id,
                  "simulator_data": True, "scenario": body.scenario},
        next_tick_at=utcnow(), next_spawn_at=utcnow(),
    )
    db.add(run)
    db.flush()
    record_live_event(db, "simulator.started", "simulation_run", run.run_key,
                      parking_lot_id=lot.id, user_id=auth.user.id,
                      payload={"status": run.status, "scenario": run.scenario})
    db.add(AuditLog(actor_user_id=auth.user.id, action="SIMULATION_STARTED",
                    resource_type="simulation_run", resource_id=run.run_key,
                    details={"scenario": body.scenario, "parking_lot_id": lot.id,
                             "seed": body.seed, "max_movements": body.max_movements}))
    db.commit()
    db.refresh(run)
    return _run_out(run, db)


def _get_controlled_run(run_id: int, db: Session) -> SimulationRun:
    run = db.scalar(select(SimulationRun).where(SimulationRun.id == run_id).with_for_update())
    if run is None:
        raise HTTPException(404, "Simulation run not found")
    return run


@router.put("/{run_id}/smartcampus")
def configure_smartcampus_demo(run_id: int, body: SmartCampusDemoIn, request: Request, auth: AdminAuth,
                               db: Annotated[Session, Depends(get_db)]):
    if not getattr(request.app.state.hikvision_adapter, "simulated_readings_enabled", False):
        raise HTTPException(409, "The continuous Smart Campus demonstration requires HIKVISION_MODE=mock")
    if db.bind.dialect.name == "postgresql":
        db.execute(text("SELECT pg_advisory_xact_lock(:lock_key)"), {"lock_key": WORKER_LOCK_KEY})
    run = _get_controlled_run(run_id, db)
    if run.status not in ("RUNNING", "PAUSED"):
        raise HTTPException(409, "Smart Campus can only be linked to an active simulation")
    lot_id = run.settings["parking_lot_id"]
    lot = db.get(ParkingLot, lot_id)
    if body.enabled and (lot is None or lot.kind != "PARKING"):
        raise HTTPException(422, "Smart Campus LPR continuous demo is available only for vehicle parking lots.")
    entry = db.scalar(select(AccessPoint).where(
        AccessPoint.id == body.entry_access_point_id,
        AccessPoint.parking_lot_id == lot_id, AccessPoint.is_active.is_(True),
        AccessPoint.direction.in_(("ENTRY", "BIDIRECTIONAL")),
    )) if body.enabled else None
    if body.enabled and entry is None:
        raise HTTPException(422, "La cámara de entrada debe estar activa y pertenecer al recinto simulado.")
    exit_point = None
    if body.enabled and body.exit_access_point_id:
        exit_point = db.scalar(select(AccessPoint).where(
            AccessPoint.id == body.exit_access_point_id,
            AccessPoint.parking_lot_id == lot_id, AccessPoint.is_active.is_(True),
            AccessPoint.direction.in_(("EXIT", "BIDIRECTIONAL")),
        ))
        if exit_point is None:
            raise HTTPException(422, "La cámara de salida debe estar activa y pertenecer al recinto simulado.")
    previous = run.settings.get("smartcampus_demo", {})
    demo = body.model_dump()
    demo["entry_direction_map"] = {body.entry_camera_sense: body.entry_interpreted_as}
    demo["exit_direction_map"] = {body.exit_camera_sense: body.exit_interpreted_as}
    demo["pending_observations"] = previous.get("pending_observations", [])
    run.settings = {**run.settings, "smartcampus_demo": demo,
                    "continuous": bool(body.enabled)}
    if body.enabled:
        run.intensity = body.traffic_intensity
    record_live_event(
        db, "simulator.smartcampus_link", "simulation_run",
        f"{run.run_key}:smartcampus:{utcnow().isoformat()}",
        parking_lot_id=lot_id, user_id=run.owner_user_id,
        payload={"enabled": body.enabled, "entry_camera_id": body.entry_access_point_id if body.enabled else None,
                 "exit_camera_id": body.exit_access_point_id if body.enabled else None},
    )
    db.add(AuditLog(actor_user_id=auth.user.id, action="SIMULATOR_SMARTCAMPUS_CONFIGURED",
                    resource_type="simulation_run", resource_id=run.run_key,
                    details={key: value for key, value in demo.items()
                             if key != "pending_observations"}))
    db.commit()
    db.refresh(run)
    return _run_out(run, db)


@router.post("/{run_id}/pause")
def pause_simulation(run_id: int, auth: AdminAuth, db: Annotated[Session, Depends(get_db)]):
    run = _get_controlled_run(run_id, db)
    if run.status != "RUNNING":
        raise HTTPException(409, "Only a running scenario can be paused")
    run.status, run.paused_at = "PAUSED", utcnow()
    record_live_event(db, "simulator.status", "simulation_run", f"{run.run_key}:PAUSED:{run.paused_at.isoformat()}",
                      parking_lot_id=run.settings.get("parking_lot_id"), user_id=run.owner_user_id,
                      payload={"status": run.status})
    db.add(AuditLog(actor_user_id=auth.user.id, action="SIMULATION_PAUSED",
                    resource_type="simulation_run", resource_id=run.run_key))
    db.commit()
    return _run_out(run, db)


@router.post("/{run_id}/resume")
def resume_simulation(run_id: int, auth: AdminAuth, db: Annotated[Session, Depends(get_db)]):
    run = _get_controlled_run(run_id, db)
    if run.status != "PAUSED":
        raise HTTPException(409, "Only a paused scenario can be resumed")
    run.status, run.paused_at = "RUNNING", None
    run.next_tick_at = run.next_spawn_at = utcnow()
    record_live_event(db, "simulator.status", "simulation_run", f"{run.run_key}:RUNNING:{run.next_tick_at.isoformat()}",
                      parking_lot_id=run.settings.get("parking_lot_id"), user_id=run.owner_user_id,
                      payload={"status": run.status})
    db.add(AuditLog(actor_user_id=auth.user.id, action="SIMULATION_RESUMED",
                    resource_type="simulation_run", resource_id=run.run_key))
    db.commit()
    return _run_out(run, db)


@router.post("/{run_id}/stop")
def stop_simulation(run_id: int, auth: AdminAuth, db: Annotated[Session, Depends(get_db)]):
    run = _get_controlled_run(run_id, db)
    if run.status not in ("RUNNING", "PAUSED"):
        raise HTTPException(409, "Scenario is already stopped")
    run.status, run.stopped_at = "STOPPED", utcnow()
    record_live_event(db, "simulator.status", "simulation_run", f"{run.run_key}:STOPPED:{run.stopped_at.isoformat()}",
                      parking_lot_id=run.settings.get("parking_lot_id"), user_id=run.owner_user_id,
                      payload={"status": run.status})
    db.add(AuditLog(actor_user_id=auth.user.id, action="SIMULATION_STOPPED",
                    resource_type="simulation_run", resource_id=run.run_key))
    db.commit()
    return _run_out(run, db)


@router.post("/{run_id}/evacuate")
def evacuate_simulation(run_id: int, request: Request, auth: AdminAuth,
                        db: Annotated[Session, Depends(get_db)]):
    """Stop spawning and send every current in-world actor through normal exit authorization."""
    if not getattr(request.app.state.hikvision_adapter, "simulated_readings_enabled", False):
        raise HTTPException(409, "La evacuación virtual requiere HIKVISION_MODE=mock.")
    if db.bind.dialect.name == "postgresql":
        db.execute(text("SELECT pg_advisory_xact_lock(:lock_key)"), {"lock_key": WORKER_LOCK_KEY})
    run = _get_controlled_run(run_id, db)
    lot_id = run.settings.get("parking_lot_id")
    exit_point = db.scalar(select(AccessPoint).where(
        AccessPoint.parking_lot_id == lot_id, AccessPoint.is_active.is_(True),
        AccessPoint.operational_status == "ACTIVE",
        AccessPoint.direction.in_(("EXIT", "BIDIRECTIONAL")),
    ).order_by(AccessPoint.id).limit(1))
    if exit_point is None:
        raise HTTPException(409, "Configura un punto de salida activo antes de retirar los vehículos.")
    now = utcnow()
    actors = list(db.scalars(select(SimulationActor).where(
        SimulationActor.run_id == run.id,
    ).with_for_update()))
    pending = 0
    represented: set[str] = set()
    for actor in actors:
        if actor.world_state == "QUEUED":
            # These actors have not requested entry and therefore have no real session to preserve.
            actor.world_state = "DENIED"
            actor.last_error = "EVACUATION_CANCELLED_BEFORE_ENTRY"
        elif actor.world_state in ("INSIDE", "ENTRY_PENDING", "EXIT_PENDING"):
            if actor.world_state != "EXIT_PENDING":
                actor.next_action_at = now
                pending += 1
            if actor.bicycle_id:
                represented.add(f"bicycle:{actor.bicycle_id}")
            if actor.plate:
                represented.add(f"plate:{actor.plate}")
        elif actor.world_state == "ERROR" and actor.last_access_event_id:
            event = db.get(AccessEvent, actor.last_access_event_id)
            if event is not None and event.direction == "EXIT" and event.passage_confirmed_at is None:
                # Retry through the same policy, using a fresh event identifier; no session is force-closed.
                actor.world_state = "INSIDE"
                actor.last_error = None
                actor.next_action_at = now
                pending += 1
                if actor.bicycle_id:
                    represented.add(f"bicycle:{actor.bicycle_id}")
                if actor.plate:
                    represented.add(f"plate:{actor.plate}")
    # Recreate exit movements for still-open sessions left by earlier runs,
    # including runs where no exit camera observed the virtual departure.
    open_sessions = list(db.scalars(select(ParkingSession).where(
        ParkingSession.parking_lot_id == lot_id, ParkingSession.exited_at.is_(None),
    ).with_for_update()))
    skipped_unidentifiable = 0
    for session in open_sessions:
        key = f"bicycle:{session.bicycle_id}" if session.bicycle_id else f"plate:{session.normalized_plate or session.observed_plate or ''}"
        if key in represented:
            continue
        if session.bicycle_id:
            bicycle = db.get(Bicycle, session.bicycle_id)
            if bicycle is None or not bicycle.identifier:
                skipped_unidentifiable += 1
                continue
            actor = SimulationActor(
                run_id=run.id, ordinal=run.next_ordinal, parking_lot_id=lot_id,
                actor_type="BICYCLE", bicycle_identifier=bicycle.identifier,
                bicycle_id=bicycle.id, user_id=session.user_id or bicycle.user_id,
                world_state="INSIDE", next_action_at=now,
            )
        else:
            plate = session.normalized_plate or session.observed_plate
            if not plate:
                skipped_unidentifiable += 1
                continue
            actor = SimulationActor(
                run_id=run.id, ordinal=run.next_ordinal, parking_lot_id=lot_id,
                actor_type="VEHICLE", plate=plate, vehicle_id=session.vehicle_id,
                user_id=session.user_id, reservation_id=session.reservation_id,
                world_state="INSIDE", next_action_at=now,
            )
        run.next_ordinal += 1
        db.add(actor)
        db.flush()
        if session.bicycle_id:
            credential = BicycleQrCredential(
                public_id=str(uuid4()), user_id=actor.user_id, bicycle_id=actor.bicycle_id,
                secret_hash=sha256(token_urlsafe(32).encode()).hexdigest(),
                expires_at=now + timedelta(days=1), simulator_run_key=run.run_key,
                simulator_actor_id=actor.id,
            )
            db.add(credential)
            db.flush()
            actor.bicycle_credential_id = credential.id
        represented.add(key)
        if actor.plate:
            represented.add(f"plate:{actor.plate}")
        pending += 1
    run.settings = {**run.settings, "continuous": False, "draining": True}
    run.next_ordinal = max(run.next_ordinal, run.max_movements + 1)
    run.status, run.paused_at, run.stopped_at = "RUNNING", None, None
    run.next_tick_at = run.next_spawn_at = now
    record_live_event(db, "simulator.evacuating", "simulation_run",
                      f"{run.run_key}:EVACUATING:{now.isoformat()}",
                      parking_lot_id=lot_id, user_id=auth.user.id,
                      payload={"actors_to_process": pending,
                               "unidentifiable_sessions": skipped_unidentifiable})
    db.add(AuditLog(actor_user_id=auth.user.id, action="SIMULATION_EVACUATION_STARTED",
                    resource_type="simulation_run", resource_id=run.run_key,
                    details={"actors_to_process": pending, "unidentifiable_sessions": skipped_unidentifiable,
                             "lot_id": lot_id}))
    db.commit()
    db.refresh(run)
    result = _run_out(run, db)
    result["evacuation"] = {"queued": pending, "unidentifiable_sessions": skipped_unidentifiable}
    return result


@router.post("/{run_id}/reset", status_code=201)
def reset_simulation(run_id: int, request: Request, auth: AdminAuth,
                     db: Annotated[Session, Depends(get_db)]):
    if not getattr(request.app.state.hikvision_adapter, "simulated_readings_enabled", False):
        raise HTTPException(409, "Autonomous simulation requires HIKVISION_MODE=mock")
    if db.bind.dialect.name == "postgresql":
        db.execute(text("SELECT pg_advisory_xact_lock(:lock_key)"), {"lock_key": WORKER_LOCK_KEY})
    prior = _get_controlled_run(run_id, db)
    if prior.status in ("RUNNING", "PAUSED"):
        prior.status, prior.stopped_at = "STOPPED", utcnow()
    reset_settings = dict(prior.settings)
    reset_settings.pop("draining", None)
    new = SimulationRun(
        run_key=str(uuid4()), owner_user_id=auth.user.id, scenario=prior.scenario,
        seed=prior.seed, status="RUNNING", speed_percent=prior.speed_percent,
        intensity=prior.intensity, max_movements=prior.max_movements,
        settings=reset_settings, next_tick_at=utcnow(), next_spawn_at=utcnow(),
    )
    db.add(new)
    record_live_event(db, "simulator.started", "simulation_run", new.run_key,
                      parking_lot_id=new.settings.get("parking_lot_id"), user_id=auth.user.id,
                      payload={"status": new.status, "scenario": new.scenario})
    db.add(AuditLog(actor_user_id=auth.user.id, action="SIMULATION_RESET",
                    resource_type="simulation_run", resource_id=prior.run_key,
                    details={"new_run_seed": prior.seed}))
    db.flush()
    db.commit()
    db.refresh(new)
    return _run_out(new, db)


class SpeedIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    speed_percent: int = Field(ge=25, le=1000)
    intensity: int = Field(ge=1, le=20)


@router.patch("/{run_id}/speed")
def adjust_speed(run_id: int, body: SpeedIn, auth: AdminAuth,
                 db: Annotated[Session, Depends(get_db)]):
    run = _get_controlled_run(run_id, db)
    if run.status not in ("RUNNING", "PAUSED"):
        raise HTTPException(409, "Speed can only change on an active scenario")
    run.speed_percent, run.intensity = body.speed_percent, body.intensity
    record_live_event(db, "simulator.settings_changed", "simulation_run", f"{run.run_key}:{utcnow().isoformat()}",
                      parking_lot_id=run.settings.get("parking_lot_id"), user_id=run.owner_user_id,
                      payload={"speed_percent": run.speed_percent, "intensity": run.intensity})
    db.add(AuditLog(actor_user_id=auth.user.id, action="SIMULATION_SPEED_CHANGED",
                    resource_type="simulation_run", resource_id=run.run_key,
                    details=body.model_dump()))
    db.commit()
    return _run_out(run, db)
