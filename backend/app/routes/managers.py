"""Parking-lot scoped manager operations and administrative assignments."""

from datetime import UTC, datetime, time, timedelta
from typing import Annotated
from uuid import uuid4
from zoneinfo import ZoneInfo

from fastapi import APIRouter, Body, Depends, HTTPException, Query
from pydantic import BaseModel, ConfigDict, Field, field_validator
from sqlalchemy import delete, func, select
from sqlalchemy.orm import Session

from app.facility_schemas import HolidayException, ScheduleOut, ScheduleReplace
from app.models import (
    AccessEvent,
    AccessPoint,
    AuditLog,
    Campus,
    Incident,
    ManagerAssignment,
    OccupancyObservation,
    ParkingLot,
    ParkingSchedule,
    ParkingSession,
    Reservation,
    ScheduleException,
    User,
)
from app.security import AuthContext, get_db, has_role, require_roles, utcnow
from app.services.live_events import record_live_event, record_occupancy_snapshot
from app.services.lot_policy import occupancy_snapshot, validate_lot_config
from app.services.reservations import future_reserved_peak
from app.services.smartcampus_occupancy import SOURCES, recompute_estimate

router = APIRouter(prefix="/api/v1", tags=["manager operations"])
LOCAL_ZONE = ZoneInfo("America/Santiago")
PERMISSIONS = (
    "can_view_operations", "can_manage_schedule", "can_manage_closures",
    "can_manage_capacity", "can_view_reports", "can_review_incidents",
    "can_adjust_occupancy",
)


class ManagerAssignmentIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    can_view_operations: bool = False
    can_manage_schedule: bool = False
    can_manage_closures: bool = False
    can_manage_capacity: bool = False
    can_view_reports: bool = False
    can_review_incidents: bool = False
    can_adjust_occupancy: bool = False


class ManualReconciliationIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    parking_session_id: int = Field(gt=0)
    reason: str = Field(min_length=5, max_length=500)

    @field_validator("reason")
    @classmethod
    def require_nonblank_reason(cls, value: str) -> str:
        cleaned = value.strip()
        if len(cleaned) < 5:
            raise ValueError("A meaningful reconciliation reason is required")
        return cleaned


class CapacityAdjustmentIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    capacity: int = Field(gt=0)
    reservable_capacity: int = Field(ge=0)


class OccupancyAdjustmentIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    count: int = Field(ge=0)
    reason: str = Field(min_length=5, max_length=500)


class IncidentResolutionIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    reason: str = Field(min_length=5, max_length=1000)


def manager_assignment(db: Session, auth: AuthContext, lot_id: int, permission: str | None = None) -> ManagerAssignment:
    assignment = db.scalar(select(ManagerAssignment).where(
        ManagerAssignment.manager_user_id == auth.user.id,
        ManagerAssignment.parking_lot_id == lot_id,
    ))
    if assignment is None or (permission and not getattr(assignment, permission)):
        raise HTTPException(status_code=403, detail="Manager is not assigned with the required permission")
    return assignment


def assignment_out(item: ManagerAssignment) -> dict:
    return {"id": item.id, "manager_user_id": item.manager_user_id,
            "parking_lot_id": item.parking_lot_id,
            **{name: getattr(item, name) for name in PERMISSIONS}}


def schedule_out(db: Session, lot_id: int) -> dict:
    weekly = db.scalars(select(ParkingSchedule).where(
        ParkingSchedule.parking_lot_id == lot_id,
    ).order_by(ParkingSchedule.day_of_week, ParkingSchedule.opens_at))
    exceptions = db.scalars(select(ScheduleException).where(
        ScheduleException.parking_lot_id == lot_id,
    ).order_by(ScheduleException.date))
    return {"timezone": "America/Santiago",
            "weekly": [{"day_of_week": row.day_of_week, "opens_at": row.opens_at,
                        "closes_at": row.closes_at, "spans_next_day": row.spans_next_day} for row in weekly],
            "exceptions": [{"date": row.date, "is_closed": row.is_closed,
                            "opens_at": row.opens_at, "closes_at": row.closes_at,
                            "spans_next_day": row.spans_next_day, "reason": row.reason} for row in exceptions]}


@router.get("/manager-assignments")
def list_manager_assignments(
    _auth: Annotated[AuthContext, Depends(require_roles("ADMIN"))],
    db: Annotated[Session, Depends(get_db)],
    manager_user_id: int | None = None,
):
    query = select(ManagerAssignment).order_by(ManagerAssignment.manager_user_id, ManagerAssignment.parking_lot_id)
    if manager_user_id is not None:
        query = query.where(ManagerAssignment.manager_user_id == manager_user_id)
    return [assignment_out(item) for item in db.scalars(query)]


@router.put("/manager-assignments/{lot_id}/{manager_id}")
def assign_manager(
    lot_id: int, manager_id: int, body: ManagerAssignmentIn,
    auth: Annotated[AuthContext, Depends(require_roles("ADMIN"))],
    db: Annotated[Session, Depends(get_db)],
):
    lot, manager = db.get(ParkingLot, lot_id), db.get(User, manager_id)
    if lot is None:
        raise HTTPException(status_code=404, detail="Parking lot not found")
    if manager is None or not manager.is_active or not has_role(manager, "MANAGER"):
        raise HTTPException(status_code=422, detail="Target must be an active MANAGER")
    assignment = db.scalar(select(ManagerAssignment).where(
        ManagerAssignment.manager_user_id == manager_id,
        ManagerAssignment.parking_lot_id == lot_id,
    ))
    if assignment is None:
        assignment = ManagerAssignment(manager_user_id=manager_id, parking_lot_id=lot_id)
        db.add(assignment)
    for name, value in body.model_dump().items():
        setattr(assignment, name, value)
    db.add(AuditLog(actor_user_id=auth.user.id, action="MANAGER_ASSIGNMENT_SET",
                    resource_type="parking_lot", resource_id=str(lot_id),
                    details={"manager_user_id": manager_id, **body.model_dump()}))
    db.commit()
    db.refresh(assignment)
    return assignment_out(assignment)


@router.delete("/manager-assignments/{lot_id}/{manager_id}", status_code=204)
def remove_manager_assignment(
    lot_id: int, manager_id: int,
    auth: Annotated[AuthContext, Depends(require_roles("ADMIN"))],
    db: Annotated[Session, Depends(get_db)],
):
    assignment = db.scalar(select(ManagerAssignment).where(
        ManagerAssignment.manager_user_id == manager_id,
        ManagerAssignment.parking_lot_id == lot_id,
    ))
    if assignment is None:
        raise HTTPException(status_code=404, detail="Manager assignment not found")
    db.add(AuditLog(actor_user_id=auth.user.id, action="MANAGER_ASSIGNMENT_REMOVE",
                    resource_type="parking_lot", resource_id=str(lot_id),
                    details={"manager_user_id": manager_id}))
    db.delete(assignment)
    db.commit()


@router.get("/manager/parking-lots")
def manager_lots(auth: Annotated[AuthContext, Depends(require_roles("MANAGER"))],
                 db: Annotated[Session, Depends(get_db)]):
    rows = db.execute(select(ParkingLot, ManagerAssignment).join(
        ManagerAssignment, ManagerAssignment.parking_lot_id == ParkingLot.id,
    ).where(ManagerAssignment.manager_user_id == auth.user.id,
            ManagerAssignment.can_view_operations.is_(True)).order_by(ParkingLot.id))
    return [{"id": lot.id, "campus_id": lot.campus_id, "name": lot.name,
             "kind": lot.kind, "capacity": lot.capacity,
             "reservable_capacity": lot.reservable_capacity,
             "operational_status": lot.operational_status,
             "permissions": {name: getattr(assignment, name) for name in PERMISSIONS}}
            for lot, assignment in rows]


@router.get("/manager/parking-lots/{lot_id}/occupancy")
def manager_occupancy(lot_id: int, auth: Annotated[AuthContext, Depends(require_roles("MANAGER"))],
                      db: Annotated[Session, Depends(get_db)]):
    manager_assignment(db, auth, lot_id, "can_view_operations")
    lot = db.get(ParkingLot, lot_id)
    snapshot = occupancy_snapshot(db, lot_id)
    return {"parking_lot_id": lot_id, "capacity": lot.capacity, "recorded": snapshot.recorded,
            "adjusted_observation": snapshot.external_confirmed, "effective": snapshot.effective,
            "occupancy_is_estimated": True}


@router.get("/manager/parking-lots/{lot_id}/reservations")
def manager_reservations(lot_id: int, auth: Annotated[AuthContext, Depends(require_roles("MANAGER"))],
                         db: Annotated[Session, Depends(get_db)],
                         limit: Annotated[int, Query(ge=1, le=100)] = 50):
    manager_assignment(db, auth, lot_id, "can_view_operations")
    return [{"id": r.id, "parking_lot_id": r.parking_lot_id, "user_id": r.user_id,
             "vehicle_id": r.vehicle_id, "bicycle_id": r.bicycle_id,
             "starts_at": r.starts_at, "ends_at": r.ends_at, "status": r.status,
             "cancelled_at": r.cancelled_at}
            for r in db.scalars(select(Reservation).where(Reservation.parking_lot_id == lot_id)
                                .order_by(Reservation.starts_at.desc()).limit(limit))]


@router.get("/manager/parking-lots/{lot_id}/schedules", response_model=ScheduleOut)
def manager_get_schedule(lot_id: int, auth: Annotated[AuthContext, Depends(require_roles("MANAGER"))],
                         db: Annotated[Session, Depends(get_db)]):
    assignment = manager_assignment(db, auth, lot_id)
    if not (assignment.can_view_operations or assignment.can_manage_schedule or assignment.can_manage_closures):
        raise HTTPException(status_code=403, detail="Manager lacks permission to view schedules")
    return schedule_out(db, lot_id)


@router.get("/manager/parking-lots/{lot_id}/movements")
def manager_movements(lot_id: int, auth: Annotated[AuthContext, Depends(require_roles("MANAGER"))],
                      db: Annotated[Session, Depends(get_db)],
                      limit: Annotated[int, Query(ge=1, le=100)] = 50):
    manager_assignment(db, auth, lot_id, "can_view_operations")
    sessions = db.scalars(select(ParkingSession).where(ParkingSession.parking_lot_id == lot_id)
                          .order_by(ParkingSession.entered_at.desc()).limit(limit))
    events = db.scalars(select(AccessEvent).where(AccessEvent.parking_lot_id == lot_id)
                        .order_by(AccessEvent.observed_at.desc()).limit(limit))
    return {"sessions": [{"id": s.id, "plate": s.normalized_plate,
                           "identity_type": s.identity_type, "entered_at": s.entered_at,
                           "exited_at": s.exited_at, "reservation_id": s.reservation_id}
                          for s in sessions],
            "events": [{"id": e.id, "direction": e.direction, "plate": e.observed_plate,
                        "decision": e.authorization_result, "source": e.source,
                        "observed_at": e.observed_at, "passage_confirmed_at": e.passage_confirmed_at}
                       for e in events]}


@router.get("/manager/parking-lots/{lot_id}/report")
def manager_report(lot_id: int, auth: Annotated[AuthContext, Depends(require_roles("MANAGER"))],
                   db: Annotated[Session, Depends(get_db)]):
    manager_assignment(db, auth, lot_id, "can_view_reports")
    now_local = datetime.now(UTC).astimezone(LOCAL_ZONE)
    start = datetime.combine(now_local.date(), time.min, tzinfo=LOCAL_ZONE).astimezone(UTC)
    end = start + timedelta(days=1)
    lot = db.get(ParkingLot, lot_id)
    snapshot = occupancy_snapshot(db, lot_id)
    return {"parking_lot_id": lot_id, "date": now_local.date(), "capacity": lot.capacity,
            "occupancy": snapshot.effective, "active_sessions": snapshot.recorded,
            "entries_today": db.scalar(select(func.count()).select_from(ParkingSession).where(
                ParkingSession.parking_lot_id == lot_id, ParkingSession.entered_at >= start,
                ParkingSession.entered_at < end)) or 0,
            "exits_today": db.scalar(select(func.count()).select_from(ParkingSession).where(
                ParkingSession.parking_lot_id == lot_id, ParkingSession.exited_at >= start,
                ParkingSession.exited_at < end)) or 0,
            "reservations_today": db.scalar(select(func.count()).select_from(Reservation).where(
                Reservation.parking_lot_id == lot_id, Reservation.starts_at >= start,
                Reservation.starts_at < end)) or 0,
            "open_incidents": db.scalar(select(func.count()).select_from(Incident).where(
                Incident.parking_lot_id == lot_id, Incident.status == "OPEN")) or 0}


@router.get("/manager/parking-lots/{lot_id}/incidents")
def manager_incidents(lot_id: int, auth: Annotated[AuthContext, Depends(require_roles("MANAGER"))],
                      db: Annotated[Session, Depends(get_db)],
                      status: str | None = Query(default=None, pattern="^(OPEN|RESOLVED)$")):
    manager_assignment(db, auth, lot_id, "can_review_incidents")
    query = select(Incident).where(Incident.parking_lot_id == lot_id)
    if status:
        query = query.where(Incident.status == status)
    return [{"id": i.id, "parking_lot_id": i.parking_lot_id,
             "reported_by_user_id": i.reported_by_user_id,
             "parking_session_id": i.parking_session_id, "description": i.description,
             "status": i.status, "created_at": i.created_at, "resolved_at": i.resolved_at}
            for i in db.scalars(query.order_by(Incident.created_at.desc()).limit(100))]


@router.patch("/manager/parking-lots/{lot_id}/incidents/{incident_id}")
def resolve_incident(lot_id: int, incident_id: int, body: IncidentResolutionIn,
                     auth: Annotated[AuthContext, Depends(require_roles("MANAGER"))],
                     db: Annotated[Session, Depends(get_db)]):
    manager_assignment(db, auth, lot_id, "can_review_incidents")
    incident = db.scalar(select(Incident).where(
        Incident.id == incident_id, Incident.parking_lot_id == lot_id,
    ).with_for_update())
    if incident is None:
        raise HTTPException(status_code=404, detail="Incident not found")
    if incident.status != "OPEN":
        raise HTTPException(status_code=409, detail="Incident is already resolved")
    incident.status = "RESOLVED"
    incident.resolved_at = utcnow()
    db.add(AuditLog(actor_user_id=auth.user.id, action="INCIDENT_RESOLVE",
                    resource_type="incident", resource_id=str(incident.id),
                    details={"parking_lot_id": lot_id, "reason": body.reason.strip()}))
    db.commit()
    return {"id": incident.id, "status": incident.status, "resolved_at": incident.resolved_at}


@router.put("/manager/parking-lots/{lot_id}/schedules", response_model=ScheduleOut)
def manager_replace_schedule(lot_id: int, body: ScheduleReplace,
                             auth: Annotated[AuthContext, Depends(require_roles("MANAGER"))],
                             db: Annotated[Session, Depends(get_db)]):
    manager_assignment(db, auth, lot_id, "can_manage_schedule")
    db.execute(select(ParkingLot).where(ParkingLot.id == lot_id).with_for_update())
    db.execute(delete(ParkingSchedule).where(ParkingSchedule.parking_lot_id == lot_id))
    for item in body.weekly:
        db.add(ParkingSchedule(parking_lot_id=lot_id, **item.model_dump()))
    db.add(AuditLog(actor_user_id=auth.user.id, action="MANAGER_SCHEDULE_REPLACE",
                    resource_type="parking_lot", resource_id=str(lot_id),
                    details={"weekly_count": len(body.weekly)}))
    db.commit()
    return schedule_out(db, lot_id)


@router.put("/manager/parking-lots/{lot_id}/closures", response_model=ScheduleOut)
def manager_replace_closures(
    lot_id: int,
    body: Annotated[list[HolidayException], Body(max_length=365)],
    auth: Annotated[AuthContext, Depends(require_roles("MANAGER"))],
    db: Annotated[Session, Depends(get_db)],
):
    manager_assignment(db, auth, lot_id, "can_manage_closures")
    if len({item.date for item in body}) != len(body):
        raise HTTPException(status_code=422, detail="Only one closure or exception per date is allowed")
    db.execute(select(ParkingLot).where(ParkingLot.id == lot_id).with_for_update())
    db.execute(delete(ScheduleException).where(ScheduleException.parking_lot_id == lot_id))
    for item in body:
        db.add(ScheduleException(parking_lot_id=lot_id, **item.model_dump()))
    db.add(AuditLog(actor_user_id=auth.user.id, action="MANAGER_CLOSURES_REPLACE",
                    resource_type="parking_lot", resource_id=str(lot_id),
                    details={"exception_count": len(body)}))
    db.commit()
    return schedule_out(db, lot_id)


@router.patch("/manager/parking-lots/{lot_id}/capacity")
def manager_capacity(lot_id: int, body: CapacityAdjustmentIn,
                     auth: Annotated[AuthContext, Depends(require_roles("MANAGER"))],
                     db: Annotated[Session, Depends(get_db)]):
    manager_assignment(db, auth, lot_id, "can_manage_capacity")
    lot = db.scalar(select(ParkingLot).where(ParkingLot.id == lot_id).with_for_update())
    if lot is None:
        raise HTTPException(status_code=404, detail="Parking lot not found")
    if body.reservable_capacity > body.capacity:
        raise HTTPException(status_code=422, detail="Reservable capacity cannot exceed total capacity")
    occupancy = occupancy_snapshot(db, lot_id).effective
    if body.capacity < occupancy + future_reserved_peak(db, lot_id, utcnow()):
        raise HTTPException(status_code=409, detail="Capacity cannot be lower than occupancy plus reservations")
    lot.capacity, lot.reservable_capacity = body.capacity, body.reservable_capacity
    lot.reservations_enabled = body.reservable_capacity > 0
    validate_lot_config(lot)
    db.add(AuditLog(actor_user_id=auth.user.id, action="MANAGER_CAPACITY_UPDATE",
                    resource_type="parking_lot", resource_id=str(lot_id),
                    details=body.model_dump()))
    db.commit()
    return {"parking_lot_id": lot_id, "capacity": lot.capacity,
            "reservable_capacity": lot.reservable_capacity}


@router.post("/manager/parking-lots/{lot_id}/occupancy-adjustments", status_code=201)
def manager_adjust_occupancy(lot_id: int, body: OccupancyAdjustmentIn,
                             auth: Annotated[AuthContext, Depends(require_roles("MANAGER"))],
                             db: Annotated[Session, Depends(get_db)]):
    manager_assignment(db, auth, lot_id, "can_adjust_occupancy")
    lot = db.scalar(select(ParkingLot).where(ParkingLot.id == lot_id).with_for_update())
    if lot is None:
        raise HTTPException(status_code=404, detail="Parking lot not found")
    if body.count > lot.capacity:
        raise HTTPException(status_code=422, detail="Occupancy adjustment cannot exceed capacity")
    row = OccupancyObservation(parking_lot_id=lot_id, count=body.count,
                               source="MANAGER_ADJUSTMENT", observed_at=utcnow())
    db.add(row)
    db.flush()
    db.add(AuditLog(actor_user_id=auth.user.id, action="MANAGER_OCCUPANCY_ADJUSTMENT",
                    resource_type="parking_lot", resource_id=str(lot_id),
                    details={"count": body.count, "reason": body.reason.strip(), "observation_id": row.id}))
    estimate = {source: recompute_estimate(db, lot_id, source) for source in SOURCES}
    db.commit()
    return {"id": row.id, "parking_lot_id": lot_id, "count": row.count,
            "observed_at": row.observed_at, "smartcampus_estimate": estimate}


@router.get("/manager/parking-lots/{lot_id}/reconciliation")
def manager_reconciliation(lot_id: int,
                           auth: Annotated[AuthContext, Depends(require_roles("MANAGER"))],
                           db: Annotated[Session, Depends(get_db)],
                           older_than_minutes: int = Query(default=120, ge=15, le=10080)):
    manager_assignment(db, auth, lot_id, "can_view_operations")
    lot = db.get(ParkingLot, lot_id)
    if lot is None:
        raise HTTPException(status_code=404, detail="Parking lot not found")
    exit_available = db.scalar(select(AccessPoint.id).where(
        AccessPoint.parking_lot_id == lot_id, AccessPoint.is_active.is_(True),
        AccessPoint.direction.in_(("EXIT", "BIDIRECTIONAL")),
    ).limit(1)) is not None
    cutoff = utcnow() - timedelta(minutes=older_than_minutes)
    sessions = list(db.scalars(select(ParkingSession).where(
        ParkingSession.parking_lot_id == lot_id, ParkingSession.exited_at.is_(None),
        ParkingSession.entered_at <= cutoff,
    ).order_by(ParkingSession.entered_at)))
    return {"parking_lot_id": lot_id, "recorded_occupancy": occupancy_snapshot(db, lot_id).recorded,
            "exit_detection_available": exit_available,
            "review_required": len(sessions),
            "classification": "POTENTIAL_MISSING_EXIT" if exit_available else "ENTRY_ONLY_NO_AUTOMATIC_EXIT_INFERENCE",
            "sessions": [{"id": row.id, "identity_type": row.identity_type,
                          "normalized_plate": row.normalized_plate, "bicycle_id": row.bicycle_id,
                          "entered_at": row.entered_at, "review_only": True} for row in sessions],
            "note": "No se cierra ninguna sesión automáticamente; requiere revisión autorizada."}


@router.post("/manager/parking-lots/{lot_id}/reconciliation/manual-exits", status_code=201)
def manager_reconcile_manual_exit(
    lot_id: int,
    body: ManualReconciliationIn,
    auth: Annotated[AuthContext, Depends(require_roles("MANAGER"))],
    db: Annotated[Session, Depends(get_db)],
):
    """Close a reviewed active session when an exit was not observed."""
    manager_assignment(db, auth, lot_id, "can_adjust_occupancy")
    lot = db.scalar(select(ParkingLot).where(ParkingLot.id == lot_id).with_for_update())
    if lot is None:
        raise HTTPException(status_code=404, detail="Parking lot not found")
    session = db.scalar(select(ParkingSession).where(
        ParkingSession.id == body.parking_session_id,
        ParkingSession.parking_lot_id == lot_id,
    ).with_for_update())
    if session is None:
        raise HTTPException(status_code=404, detail="Session not found in this parking lot")
    if session.exited_at is not None:
        raise HTTPException(status_code=409, detail="Session has already been closed")
    now = utcnow()
    previous = {"exited_at": None, "active": True}
    session.exited_at = now
    event = AccessEvent(
        parking_lot_id=lot_id, parking_session_id=session.id, source="MANUAL",
        external_event_id=f"RECON:{uuid4()}", direction="EXIT",
        observed_plate=session.observed_plate, normalized_plate=session.normalized_plate,
        reading_status="MANUAL", passage_confirmed_at=now, observed_at=now,
        vehicle_id=session.vehicle_id, bicycle_id=session.bicycle_id, user_id=session.user_id,
        authorization_result="MANUAL_EXIT_RECONCILED", decision_reason="AUTHORIZED_RECONCILIATION",
        command_status="NOT_SENT",
    )
    db.add(event)
    db.flush()
    count = record_occupancy_snapshot(db, event, now)
    record_live_event(db, "session.reconciled", "parking_session", session.id,
                      parking_lot_id=lot_id, user_id=session.user_id,
                      payload={"action": "MANUAL_EXIT", "event_id": event.id,
                               "reason": body.reason.strip(), "occupancy": count})
    db.add(AuditLog(
        actor_user_id=auth.user.id, action="MANAGER_SESSION_RECONCILE_EXIT",
        resource_type="parking_session", resource_id=str(session.id),
        details={"parking_lot_id": lot_id, "reason": body.reason.strip(),
                 "before": previous, "after": {"exited_at": now.isoformat(), "active": False},
                 "access_event_id": event.id, "occupancy_after": count},
    ))
    db.commit()
    return {"parking_session_id": session.id, "access_event_id": event.id,
            "exited_at": now, "occupancy": count, "source": "MANUAL", "audit_recorded": True}


@router.get("/admin/reservations")
def admin_reservations(
    _auth: Annotated[AuthContext, Depends(require_roles("ADMIN"))],
    db: Annotated[Session, Depends(get_db)],
    status: str | None = Query(default=None, pattern="^(PENDING|CONFIRMED|CANCELLED|USED|EXPIRED|NO_SHOW)$"),
    parking_lot_id: int | None = None,
    limit: Annotated[int, Query(ge=1, le=100)] = 50,
    offset: Annotated[int, Query(ge=0)] = 0,
):
    query = select(Reservation).order_by(Reservation.starts_at.desc())
    if status:
        query = query.where(Reservation.status == status)
    if parking_lot_id is not None:
        query = query.where(Reservation.parking_lot_id == parking_lot_id)
    return [{"id": r.id, "parking_lot_id": r.parking_lot_id, "user_id": r.user_id,
             "vehicle_id": r.vehicle_id, "bicycle_id": r.bicycle_id,
             "starts_at": r.starts_at, "ends_at": r.ends_at,
             "status": r.status, "cancelled_at": r.cancelled_at}
            for r in db.scalars(query.limit(limit).offset(offset))]


@router.get("/admin/reports/summary")
def admin_report_summary(
    _auth: Annotated[AuthContext, Depends(require_roles("ADMIN"))],
    db: Annotated[Session, Depends(get_db)],
):
    today = datetime.now(UTC).astimezone(LOCAL_ZONE).date()
    start = datetime.combine(today, time.min, tzinfo=LOCAL_ZONE).astimezone(UTC)
    end = start + timedelta(days=1)
    reservations = {status: count for status, count in db.execute(
        select(Reservation.status, func.count()).group_by(Reservation.status))}
    active_lots = list(db.scalars(select(ParkingLot).where(ParkingLot.is_active.is_(True))))
    estimated_occupancy = sum(occupancy_snapshot(db, lot.id).effective for lot in active_lots)
    capacity = sum(lot.capacity for lot in active_lots)
    return {
        "active_users": db.scalar(select(func.count()).select_from(User).where(User.is_active.is_(True))) or 0,
        "active_campuses": db.scalar(select(func.count()).select_from(Campus).where(Campus.is_active.is_(True))) or 0,
        "active_lots": len(active_lots), "capacity": capacity,
        "estimated_occupancy": estimated_occupancy,
        "occupancy_is_estimated": True,
        "events_today": db.scalar(select(func.count()).select_from(AccessEvent).where(
            AccessEvent.observed_at >= start, AccessEvent.observed_at < end)) or 0,
        "open_incidents": db.scalar(select(func.count()).select_from(Incident).where(Incident.status == "OPEN")) or 0,
        "reservations_by_status": reservations,
    }
