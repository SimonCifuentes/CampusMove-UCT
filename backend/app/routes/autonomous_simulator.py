"""Administrative control and read-only monitoring of durable mock scenarios."""

from datetime import timedelta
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
    ParkingLot,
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


def _run_out(run: SimulationRun | None, db: Session) -> dict:
    if run is None:
        return {"status": "IDLE", "worker_available": worker_enabled(), "run": None,
                "scenarios": [{"id": key, "name": value} for key, value in SCENARIOS.items()]}
    lot_id = run.settings["parking_lot_id"]
    lot = db.get(ParkingLot, lot_id)
    counts = dict(db.execute(select(SimulationActor.world_state, func.count())
                             .where(SimulationActor.run_id == run.id)
                             .group_by(SimulationActor.world_state)).all())
    world_inside = counts.get("INSIDE", 0) + counts.get("EXIT_PENDING", 0)
    snapshot = occupancy_snapshot(db, lot_id)
    availability = availability_for_interval(db, lot, utcnow(), utcnow() + timedelta(minutes=30)) if lot else None
    actors = list(db.scalars(select(SimulationActor).where(
        SimulationActor.run_id == run.id).order_by(SimulationActor.ordinal.desc()).limit(30)))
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
                         "outside_world": counts.get("OUTSIDE", 0),
                         "denied": counts.get("DENIED", 0), "errors": counts.get("ERROR", 0),
                         "visitors": visitor_count},
            "cameras": [{"id": point.id, "name": point.name, "direction": point.direction,
                         "connection": "MOCK_CONNECTED"} for point in points],
            "barriers": [{"access_point_id": point.id, "state": point.barrier_state,
                          "mode": point.barrier_mode} for point in points],
            "actors": [{"id": actor.id, "ordinal": actor.ordinal, "type": actor.actor_type,
                        "plate": actor.plate, "credential_identifier": actor.bicycle_identifier,
                        "world_state": actor.world_state,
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
    new = SimulationRun(
        run_key=str(uuid4()), owner_user_id=auth.user.id, scenario=prior.scenario,
        seed=prior.seed, status="RUNNING", speed_percent=prior.speed_percent,
        intensity=prior.intensity, max_movements=prior.max_movements,
        settings=dict(prior.settings), next_tick_at=utcnow(), next_spawn_at=utcnow(),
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
