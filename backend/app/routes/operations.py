"""Role protected operational views and guard decisions (no physical device command)."""

import re
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, ConfigDict, Field, field_validator
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.models import (
    AccessEvent,
    AuditLog,
    GuardApproval,
    GuardAssignment,
    Incident,
    ManagerAssignment,
    Notification,
    ParkingLot,
    ParkingSession,
    Role,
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
