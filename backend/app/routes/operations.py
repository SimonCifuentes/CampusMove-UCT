"""Role protected operational views and guard decisions (no physical device command)."""

import re
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, ConfigDict, Field, field_validator
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.models import (
    AccessEvent,
    AccessPoint,
    AuditLog,
    GuardApproval,
    GuardAssignment,
    Incident,
    ManagerAssignment,
    Notification,
    ParkingLot,
    ParkingSession,
    Role,
    SimulationActor,
    SimulationRun,
    User,
)
from app.security import AuthContext, get_db, has_role, require_roles
from app.services.lot_policy import occupancy_snapshot

router = APIRouter(prefix="/api/v1", tags=["operations"])


class GuardAssignmentIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    can_approve_exceptions: bool = False


class ApprovalIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    result: Literal["APPROVED", "DENIED"]
    reason: str = Field(min_length=3, max_length=2000)

    @field_validator("reason")
    @classmethod
    def validate_reason(cls, value: str) -> str:
        stripped = value.strip()
        if len(stripped) < 3:
            raise ValueError("Reason is too short")
        return stripped


class IncidentIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    description: str = Field(min_length=3, max_length=2000)
    parking_session_id: int | None = None

    @field_validator("description")
    @classmethod
    def validate_description(cls, value: str) -> str:
        stripped = value.strip()
        if len(stripped) < 3:
            raise ValueError("Description is too short")
        return stripped


def assigned_guard(db: Session, auth: AuthContext, lot_id: int) -> GuardAssignment:
    assignment = db.scalar(select(GuardAssignment).where(
        GuardAssignment.guard_user_id == auth.user.id,
        GuardAssignment.parking_lot_id == lot_id,
    ))
    if assignment is None:
        raise HTTPException(status_code=403, detail="Guard is not assigned to this lot")
    return assignment


@router.get("/guard/my-assignments")
def my_guard_assignments(
    auth: Annotated[AuthContext, Depends(require_roles("GUARD"))],
    db: Annotated[Session, Depends(get_db)],
):
    """Return only the signed-in guard's assigned lots and exception permission."""
    assignments = db.scalars(
        select(GuardAssignment)
        .where(GuardAssignment.guard_user_id == auth.user.id)
        .order_by(GuardAssignment.parking_lot_id)
    )
    return [
        {"parking_lot_id": item.parking_lot_id,
         "can_approve_exceptions": item.can_approve_exceptions}
        for item in assignments
    ]


def event_out(event: AccessEvent) -> dict:
    return {
        "id": event.id, "parking_lot_id": event.parking_lot_id,
        "direction": event.direction, "observed_plate": event.observed_plate,
        "observed_at": event.observed_at, "authorization_result": event.authorization_result,
    }


@router.get("/guard/parking-lots/{lot_id}/occupancy")
def occupancy(
    lot_id: int, auth: Annotated[AuthContext, Depends(require_roles("GUARD"))],
    db: Annotated[Session, Depends(get_db)],
):
    assigned_guard(db, auth, lot_id)
    lot = db.get(ParkingLot, lot_id)
    snapshot = occupancy_snapshot(db, lot_id)
    return {
        "parking_lot_id": lot_id, "capacity": lot.capacity,
        "recorded_occupancy": snapshot.recorded,
        "external_confirmed_occupancy": snapshot.external_confirmed,
        "effective_occupancy": snapshot.effective,
        "occupied": snapshot.recorded,
    }


@router.get("/guard/parking-lots/{lot_id}/simulation")
def guard_simulation_flow(
    lot_id: int, auth: Annotated[AuthContext, Depends(require_roles("GUARD"))],
    db: Annotated[Session, Depends(get_db)],
):
    """Expose only the active mock flow for a lot assigned to this guard."""
    assigned_guard(db, auth, lot_id)
    runs = db.scalars(select(SimulationRun).where(
        SimulationRun.status.in_(("RUNNING", "PAUSED")),
    ).order_by(SimulationRun.id.desc()).limit(20)).all()
    run = next((candidate for candidate in runs
                if candidate.settings.get("parking_lot_id") == lot_id), None)
    if run is None:
        return {"status": "IDLE", "run": None}

    actors = list(db.scalars(select(SimulationActor).where(
        SimulationActor.run_id == run.id,
    ).order_by(SimulationActor.ordinal.desc()).limit(50)))
    counts = dict(db.execute(select(SimulationActor.world_state, func.count()).where(
        SimulationActor.run_id == run.id,
    ).group_by(SimulationActor.world_state)).all())
    points = list(db.scalars(select(AccessPoint).where(
        AccessPoint.parking_lot_id == lot_id,
    ).order_by(AccessPoint.id)))
    lot = db.get(ParkingLot, lot_id)
    snapshot = occupancy_snapshot(db, lot_id)
    events = list(db.scalars(select(AccessEvent).where(
        AccessEvent.source == "SIMULATOR",
        AccessEvent.external_event_id.like(f"AUTO:{run.run_key}:%"),
    ).order_by(AccessEvent.id.desc()).limit(8)))
    return {
        "status": run.status,
        "run": {
            "id": run.id,
            "scenario_name": {
                "NORMAL": "Flujo normal", "HIGH_DEMAND": "Alta demanda",
                "BICYCLE_HIGH_DEMAND": "Alta demanda de bicicletas",
                "MIXED_VISITORS": "Usuarios y visitantes",
            }.get(run.scenario, run.scenario.replace("_", " ").title()),
            "parking_lot_id": lot_id,
            "lot_kind": lot.kind if lot else None,
            "occupancy": {
                "known": snapshot.effective,
                "capacity": lot.capacity if lot else 0,
                "available": max(0, (lot.capacity if lot else 0) - snapshot.effective),
                "world_inside": counts.get("INSIDE", 0) + counts.get("EXIT_PENDING", 0),
                "unobserved_difference": abs(
                    counts.get("INSIDE", 0) + counts.get("EXIT_PENDING", 0) - snapshot.effective,
                ),
            },
            "cameras": [{
                "id": point.id, "name": point.name, "direction": point.direction,
                "connection": "MOCK_CONNECTED" if point.is_active and point.operational_status == "ACTIVE" else "DISCONNECTED",
            } for point in points],
            "barriers": [{
                "access_point_id": point.id, "state": point.barrier_state,
                "mode": point.barrier_mode,
            } for point in points],
            "actors": [{
                "id": actor.id, "ordinal": actor.ordinal, "type": actor.actor_type,
                "plate": actor.plate, "credential_identifier": actor.bicycle_identifier,
                "world_state": actor.world_state,
                "inside_after_exit_rejection": actor.world_state == "INSIDE" and actor.last_error is not None,
            } for actor in reversed(actors)],
            "counters": {
                "arriving": counts.get("QUEUED", 0),
                "entry_pending": counts.get("ENTRY_PENDING", 0),
                "inside": counts.get("INSIDE", 0) + counts.get("EXIT_PENDING", 0),
                "exit_pending": counts.get("EXIT_PENDING", 0),
            },
            "points": [{
                "id": point.id, "name": point.name, "direction": point.direction,
                "is_active": point.is_active,
                "operational_status": point.operational_status,
                "barrier_state": point.barrier_state,
            } for point in points],
            "events": [{
                "id": event.id, "direction": event.direction,
                "plate": event.normalized_plate or event.observed_plate,
                "decision": event.authorization_result,
                "passage_confirmed_at": event.passage_confirmed_at,
                "observed_at": event.observed_at,
            } for event in events],
        },
    }


@router.get("/guard/parking-lots/{lot_id}/access-events")
def access_events(
    lot_id: int, auth: Annotated[AuthContext, Depends(require_roles("GUARD"))],
    db: Annotated[Session, Depends(get_db)],
    pending_only: bool = False,
    limit: Annotated[int, Query(ge=1, le=100)] = 50,
):
    assigned_guard(db, auth, lot_id)
    query = select(AccessEvent).where(AccessEvent.parking_lot_id == lot_id)
    if pending_only:
        query = query.where(AccessEvent.authorization_result == "PENDING")
    events = db.scalars(query.order_by(AccessEvent.observed_at.desc()).limit(limit))
    return [event_out(event) for event in events]


@router.post("/guard/parking-lots/{lot_id}/incidents", status_code=201)
def create_incident(
    lot_id: int, body: IncidentIn,
    auth: Annotated[AuthContext, Depends(require_roles("GUARD"))],
    db: Annotated[Session, Depends(get_db)],
):
    assigned_guard(db, auth, lot_id)
    if body.parking_session_id is not None:
        session = db.get(ParkingSession, body.parking_session_id)
        if session is None or session.parking_lot_id != lot_id:
            raise HTTPException(status_code=404, detail="Session not found in this lot")
    incident = Incident(
        parking_lot_id=lot_id, reported_by_user_id=auth.user.id,
        parking_session_id=body.parking_session_id, description=body.description.strip(),
    )
    db.add(incident)
    db.flush()
    admin_ids = db.scalars(select(User.id).join(User.roles).where(Role.name == "ADMIN", User.is_active.is_(True)))
    for recipient_id in admin_ids:
        db.add(Notification(recipient_user_id=recipient_id, notification_type="INCIDENT",
                            title="Nueva incidencia", message="Se registró una incidencia que requiere revisión.",
                            dedupe_key=f"incident-admin:{incident.id}:{recipient_id}"))
    managers = db.scalars(select(ManagerAssignment.manager_user_id).where(
        ManagerAssignment.parking_lot_id == lot_id, ManagerAssignment.can_review_incidents.is_(True)))
    for recipient_id in managers:
        db.add(Notification(recipient_user_id=recipient_id, notification_type="INCIDENT",
                            title="Nueva incidencia", message="Se registró una incidencia en un recinto asignado.",
                            dedupe_key=f"incident-manager:{incident.id}:{recipient_id}"))
    db.commit()
    return {"id": incident.id, "status": incident.status}


@router.post("/guard/parking-lots/{lot_id}/access-events/{event_id}/decision", status_code=201)
def decide_access(
    lot_id: int, event_id: int, body: ApprovalIn,
    auth: Annotated[AuthContext, Depends(require_roles("GUARD"))],
    db: Annotated[Session, Depends(get_db)],
):
    assignment = assigned_guard(db, auth, lot_id)
    if not assignment.can_approve_exceptions:
        raise HTTPException(status_code=403, detail="Guard cannot approve exceptions")
    event = db.scalar(select(AccessEvent).where(
        AccessEvent.id == event_id, AccessEvent.parking_lot_id == lot_id,
    ).with_for_update())
    if event is None:
        raise HTTPException(status_code=404, detail="Access event not found")
    if event.authorization_result != "PENDING" or event.guard_approval_id is not None:
        raise HTTPException(status_code=409, detail="Access event already decided")
    normalized = re.sub(r"[^A-Z0-9]", "", (event.observed_plate or "").upper())
    approval = GuardApproval(
        parking_lot_id=lot_id, guard_user_id=auth.user.id,
        normalized_plate=normalized if 3 <= len(normalized) <= 20 else None,
        result=body.result, reason=body.reason,
    )
    db.add(approval)
    db.flush()
    event.guard_approval_id = approval.id
    event.authorization_result = body.result
    db.add(AuditLog(
        actor_user_id=auth.user.id, action="GUARD_ACCESS_DECISION",
        resource_type="access_event", resource_id=str(event.id),
        details={"result": body.result, "parking_lot_id": lot_id},
    ))
    db.commit()
    return {"approval_id": approval.id, "result": approval.result, "decided_at": approval.decided_at}


@router.put("/guard-assignments/{lot_id}/{guard_id}")
def assign_guard(
    lot_id: int, guard_id: int, body: GuardAssignmentIn,
    auth: Annotated[AuthContext, Depends(require_roles("ADMIN"))],
    db: Annotated[Session, Depends(get_db)],
):
    if db.get(ParkingLot, lot_id) is None:
        raise HTTPException(status_code=404, detail="Parking lot not found")
    guard = db.get(User, guard_id)
    if guard is None or not has_role(guard, "GUARD") or not guard.is_active:
        raise HTTPException(status_code=422, detail="Target is not an active guard")
    assignment = db.scalar(select(GuardAssignment).where(
        GuardAssignment.guard_user_id == guard_id, GuardAssignment.parking_lot_id == lot_id,
    ))
    if assignment is None:
        assignment = GuardAssignment(guard_user_id=guard_id, parking_lot_id=lot_id)
        db.add(assignment)
    assignment.can_approve_exceptions = body.can_approve_exceptions
    db.add(AuditLog(
        actor_user_id=auth.user.id, action="GUARD_ASSIGNMENT",
        resource_type="parking_lot", resource_id=str(lot_id),
        details={"guard_user_id": guard_id, "can_approve_exceptions": body.can_approve_exceptions},
    ))
    try:
        db.commit()
    except IntegrityError as exc:
        db.rollback()
        raise HTTPException(status_code=409, detail="Concurrent assignment update") from exc
    return {"guard_user_id": guard_id, "parking_lot_id": lot_id, "can_approve_exceptions": assignment.can_approve_exceptions}


@router.get("/guard-assignments")
def list_guard_assignments(
    _auth: Annotated[AuthContext, Depends(require_roles("ADMIN"))],
    db: Annotated[Session, Depends(get_db)],
):
    rows = db.execute(select(GuardAssignment).order_by(
        GuardAssignment.guard_user_id, GuardAssignment.parking_lot_id,
    ))
    return [{"id": assignment.id, "guard_user_id": assignment.guard_user_id,
             "parking_lot_id": assignment.parking_lot_id,
             "can_approve_exceptions": assignment.can_approve_exceptions}
            for (assignment,) in rows]


@router.delete("/guard-assignments/{lot_id}/{guard_id}", status_code=204)
def remove_guard_assignment(
    lot_id: int, guard_id: int,
    auth: Annotated[AuthContext, Depends(require_roles("ADMIN"))],
    db: Annotated[Session, Depends(get_db)],
):
    assignment = db.scalar(select(GuardAssignment).where(
        GuardAssignment.guard_user_id == guard_id,
        GuardAssignment.parking_lot_id == lot_id,
    ))
    if assignment is None:
        raise HTTPException(status_code=404, detail="Guard assignment not found")
    db.add(AuditLog(actor_user_id=auth.user.id, action="GUARD_ASSIGNMENT_REMOVE",
                    resource_type="parking_lot", resource_id=str(lot_id),
                    details={"guard_user_id": guard_id}))
    db.delete(assignment)
    db.commit()


@router.get("/audit-logs")
def audit_logs(
    _auth: Annotated[AuthContext, Depends(require_roles("ADMIN"))],
    db: Annotated[Session, Depends(get_db)],
    limit: Annotated[int, Query(ge=1, le=100)] = 50,
    offset: Annotated[int, Query(ge=0)] = 0,
):
    rows = db.scalars(select(AuditLog).order_by(AuditLog.id.desc()).limit(limit).offset(offset))
    return [{"id": row.id, "actor_user_id": row.actor_user_id, "action": row.action,
             "resource_type": row.resource_type, "resource_id": row.resource_id,
             "details": row.details, "created_at": row.created_at} for row in rows]
