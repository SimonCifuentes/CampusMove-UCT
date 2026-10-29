"""Administration and role-filtered reads of campuses, lots and access points."""

from datetime import UTC, datetime, timedelta
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import delete, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.facility_schemas import (
    AccessPointAdminOut,
    AccessPointCreate,
    AccessPointPatch,
    AccessPointPublicOut,
    CampusCreate,
    CampusOut,
    CampusPatch,
    LotAdminOut,
    LotCreate,
    LotPatch,
    LotPublicOut,
    ScheduleOut,
    ScheduleReplace,
)
from app.models import (
    AccessEvent,
    AccessPoint,
    AuditLog,
    BarrierCommand,
    Campus,
    GuardAssignment,
    ManagerAssignment,
    ParkingLot,
    ParkingSession,
    ParkingSchedule,
    SimulationRun,
    ScheduleException,
)
from app.security import AuthContext, get_auth, get_db, has_role, require_roles
from app.services.lot_policy import (
    future_reservations_exist,
    occupancy_snapshot,
    validate_lot_config,
)
from app.services.reservations import availability_for_interval, future_reserved_peak

router = APIRouter(prefix="/api/v1", tags=["facilities"])


def audit(db: Session, actor_id: int, action: str, resource_type: str, resource_id: int, details: dict | None = None) -> None:
    db.add(AuditLog(
        actor_user_id=actor_id, action=action, resource_type=resource_type,
        resource_id=str(resource_id), details=details,
    ))


def conflict(db: Session, exc: IntegrityError, message: str) -> None:
    db.rollback()
    raise HTTPException(status_code=409, detail=message) from exc


def guard_lot_ids(db: Session, auth: AuthContext) -> set[int]:
    return set(db.scalars(select(GuardAssignment.parking_lot_id).where(
        GuardAssignment.guard_user_id == auth.user.id,
    )))


def visible_lot(db: Session, auth: AuthContext, lot: ParkingLot) -> bool:
    if has_role(auth.user, "ADMIN"):
        return True
    if has_role(auth.user, "GUARD"):
        return lot.id in guard_lot_ids(db, auth)
    if has_role(auth.user, "MANAGER"):
        return db.scalar(select(ManagerAssignment.id).where(
            ManagerAssignment.manager_user_id == auth.user.id,
            ManagerAssignment.parking_lot_id == lot.id,
            ManagerAssignment.can_view_operations.is_(True),
        )) is not None
    campus = db.get(Campus, lot.campus_id)
    return bool(campus and campus.is_active and lot.is_active and lot.operational_status == "OPEN")


def get_visible_lot(db: Session, auth: AuthContext, lot_id: int) -> ParkingLot:
    lot = db.get(ParkingLot, lot_id)
    if lot is None or not visible_lot(db, auth, lot):
        raise HTTPException(status_code=404, detail="Parking lot not available")
    return lot


def get_admin_lot(db: Session, lot_id: int, lock: bool = False) -> ParkingLot:
    query = select(ParkingLot).where(ParkingLot.id == lot_id)
    if lock:
        query = query.with_for_update()
    lot = db.scalar(query)
    if lot is None:
        raise HTTPException(status_code=404, detail="Parking lot not found")
    return lot


@router.get("/campuses", response_model=list[CampusOut])
def list_campuses(
    auth: Annotated[AuthContext, Depends(get_auth)],
    db: Annotated[Session, Depends(get_db)],
    limit: Annotated[int, Query(ge=1, le=100)] = 50,
    offset: Annotated[int, Query(ge=0)] = 0,
):
    query = select(Campus)
    if has_role(auth.user, "ADMIN"):
        pass
    elif has_role(auth.user, "GUARD"):
        lot_ids = guard_lot_ids(db, auth)
        query = query.where(Campus.id.in_(select(ParkingLot.campus_id).where(ParkingLot.id.in_(lot_ids))))
    elif has_role(auth.user, "MANAGER"):
        query = query.join(ParkingLot).join(ManagerAssignment, ManagerAssignment.parking_lot_id == ParkingLot.id).where(
            ManagerAssignment.manager_user_id == auth.user.id,
            ManagerAssignment.can_view_operations.is_(True),
        ).distinct()
    else:
        query = query.where(Campus.is_active.is_(True))
    return list(db.scalars(query.order_by(Campus.id).limit(limit).offset(offset)))


@router.post("/campuses", response_model=CampusOut, status_code=201)
def create_campus(
    body: CampusCreate,
    auth: Annotated[AuthContext, Depends(require_roles("ADMIN"))],
    db: Annotated[Session, Depends(get_db)],
):
    campus = Campus(**body.model_dump())
    db.add(campus)
    try:
        db.flush()
        audit(db, auth.user.id, "CAMPUS_CREATE", "campus", campus.id)
        db.commit()
    except IntegrityError as exc:
        conflict(db, exc, "Campus name or code already exists")
    db.refresh(campus)
    return campus


@router.get("/campuses/{campus_id}", response_model=CampusOut)
def get_campus(
    campus_id: int,
    auth: Annotated[AuthContext, Depends(get_auth)],
    db: Annotated[Session, Depends(get_db)],
):
    campus = db.get(Campus, campus_id)
    if campus is None:
        raise HTTPException(status_code=404, detail="Campus not found")
    if has_role(auth.user, "ADMIN"):
        return campus
    if has_role(auth.user, "GUARD"):
        assigned = db.scalar(select(GuardAssignment.id).join(ParkingLot).where(
            GuardAssignment.guard_user_id == auth.user.id,
            ParkingLot.campus_id == campus_id,
        ).limit(1))
        if assigned is not None:
            return campus
    elif has_role(auth.user, "MANAGER"):
        assigned = db.scalar(select(ManagerAssignment.id).join(ParkingLot).where(
            ManagerAssignment.manager_user_id == auth.user.id,
            ManagerAssignment.can_view_operations.is_(True), ParkingLot.campus_id == campus_id,
        ).limit(1))
        if assigned is not None:
            return campus
    elif campus.is_active:
        return campus
    raise HTTPException(status_code=404, detail="Campus not available")


@router.patch("/campuses/{campus_id}", response_model=CampusOut)
def update_campus(
    campus_id: int, body: CampusPatch,
    auth: Annotated[AuthContext, Depends(require_roles("ADMIN"))],
    db: Annotated[Session, Depends(get_db)],
):
    campus = db.scalar(select(Campus).where(Campus.id == campus_id).with_for_update())
    if campus is None:
        raise HTTPException(status_code=404, detail="Campus not found")
    changes = body.model_dump(exclude_unset=True)
    if any(changes.get(key) is None for key in ("name", "code", "is_active") if key in changes):
        raise HTTPException(status_code=422, detail="Name, code and active state cannot be null")
    if changes.get("is_active") is False:
        active_lot = db.scalar(select(ParkingLot.id).where(
            ParkingLot.campus_id == campus_id, ParkingLot.is_active.is_(True),
        ).limit(1))
        if active_lot is not None:
            raise HTTPException(status_code=409, detail="Deactivate lots before deactivating campus")
    for key, value in changes.items():
        setattr(campus, key, value)
    audit(db, auth.user.id, "CAMPUS_UPDATE", "campus", campus_id, changes)
    try:
        db.commit()
    except IntegrityError as exc:
        conflict(db, exc, "Campus name or code already exists")
    db.refresh(campus)
    return campus


@router.delete("/campuses/{campus_id}", status_code=204)
def delete_campus(
    campus_id: int,
    auth: Annotated[AuthContext, Depends(require_roles("ADMIN"))],
    db: Annotated[Session, Depends(get_db)],
):
    campus = db.scalar(select(Campus).where(Campus.id == campus_id).with_for_update())
    if campus is None:
        raise HTTPException(status_code=404, detail="Campus not found")
    if db.scalar(select(ParkingLot.id).where(ParkingLot.campus_id == campus_id).limit(1)) is not None:
        raise HTTPException(status_code=409, detail="Campus has parking lots; deactivate it instead")
    db.delete(campus)
    audit(db, auth.user.id, "CAMPUS_DELETE", "campus", campus_id)
    db.commit()


@router.get("/parking-lots", response_model=list[LotPublicOut])
def list_lots(
    auth: Annotated[AuthContext, Depends(get_auth)],
    db: Annotated[Session, Depends(get_db)],
    campus_id: int | None = None,
    limit: Annotated[int, Query(ge=1, le=100)] = 50,
    offset: Annotated[int, Query(ge=0)] = 0,
):
    query = select(ParkingLot)
    if campus_id is not None:
        query = query.where(ParkingLot.campus_id == campus_id)
    if has_role(auth.user, "ADMIN"):
        pass
    elif has_role(auth.user, "GUARD"):
        query = query.where(ParkingLot.id.in_(guard_lot_ids(db, auth)))
    elif has_role(auth.user, "MANAGER"):
        query = query.join(ManagerAssignment, ManagerAssignment.parking_lot_id == ParkingLot.id).where(
            ManagerAssignment.manager_user_id == auth.user.id,
            ManagerAssignment.can_view_operations.is_(True),
        )
    else:
        query = query.join(Campus).where(
            Campus.is_active.is_(True), ParkingLot.is_active.is_(True),
            ParkingLot.operational_status == "OPEN",
        )
    return list(db.scalars(query.order_by(ParkingLot.id).limit(limit).offset(offset)))


@router.post("/parking-lots", response_model=LotAdminOut, status_code=201)
def create_lot(
    body: LotCreate,
    auth: Annotated[AuthContext, Depends(require_roles("ADMIN"))],
    db: Annotated[Session, Depends(get_db)],
):
    campus = db.get(Campus, body.campus_id)
    if campus is None:
        raise HTTPException(status_code=404, detail="Campus not found")
    if not campus.is_active and body.is_active:
        raise HTTPException(status_code=409, detail="Cannot activate a lot in an inactive campus")
    lot = ParkingLot(**body.model_dump())
    try:
        validate_lot_config(lot)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    db.add(lot)
    try:
        db.flush()
        audit(db, auth.user.id, "PARKING_LOT_CREATE", "parking_lot", lot.id)
        db.commit()
    except IntegrityError as exc:
        conflict(db, exc, "Parking lot name or code already exists in this campus")
    db.refresh(lot)
    return lot


@router.get("/parking-lots/{lot_id}", response_model=LotPublicOut)
def get_lot(
    lot_id: int,
    auth: Annotated[AuthContext, Depends(get_auth)],
    db: Annotated[Session, Depends(get_db)],
):
    return get_visible_lot(db, auth, lot_id)


@router.get("/parking-lots/{lot_id}/configuration", response_model=LotAdminOut)
def get_lot_configuration(
    lot_id: int,
    _auth: Annotated[AuthContext, Depends(require_roles("ADMIN"))],
    db: Annotated[Session, Depends(get_db)],
):
    return get_admin_lot(db, lot_id)


@router.patch("/parking-lots/{lot_id}", response_model=LotAdminOut)
def update_lot(
    lot_id: int, body: LotPatch,
    auth: Annotated[AuthContext, Depends(require_roles("ADMIN"))],
    db: Annotated[Session, Depends(get_db)],
):
    lot = get_admin_lot(db, lot_id, lock=True)
    changes = body.model_dump(exclude_unset=True)
    nullable = {"description", "location", "special_rules"}
    if any(value is None and key not in nullable for key, value in changes.items()):
        raise HTTPException(status_code=422, detail="Required lot fields cannot be null")
    if "campus_id" in changes and changes["campus_id"] != lot.campus_id:
        campus = db.get(Campus, changes["campus_id"])
        if campus is None:
            raise HTTPException(status_code=404, detail="Campus not found")
        if occupancy_snapshot(db, lot_id).recorded or future_reservations_exist(db, lot_id, datetime.now(UTC)):
            raise HTTPException(status_code=409, detail="Cannot move a lot with active sessions or reservations")
    else:
        campus = db.get(Campus, lot.campus_id)
    for key, value in changes.items():
        setattr(lot, key, value)
    if lot.is_active and not campus.is_active:
        raise HTTPException(status_code=409, detail="Cannot activate a lot in an inactive campus")
    try:
        validate_lot_config(lot)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    if lot.access_policy != "OPEN" and db.scalar(select(AccessPoint.id).where(
        AccessPoint.parking_lot_id == lot_id, AccessPoint.barrier_mode == "NORMALLY_OPEN",
    ).limit(1)) is not None:
        raise HTTPException(status_code=409, detail="Change normally open barriers before restricting this lot")
    snapshot = occupancy_snapshot(db, lot_id)
    if lot.capacity < snapshot.effective:
        raise HTTPException(status_code=409, detail="Capacity is below recorded or externally confirmed occupancy")
    now = datetime.now(UTC)
    if future_reserved_peak(db, lot_id, now) > lot.reservable_capacity:
        raise HTTPException(status_code=409, detail="Reservable capacity is below confirmed commitments")
    current = availability_for_interval(db, lot, now, now + timedelta(minutes=30))
    if lot.capacity < current.effective_occupancy + current.outstanding_reserved_peak:
        raise HTTPException(status_code=409, detail="Capacity is below occupancy plus imminent reservations")
    if not lot.reservations_enabled and future_reservations_exist(db, lot_id, now):
        raise HTTPException(status_code=409, detail="Cannot disable reservations with active commitments")
    if changes.get("is_active") is False:
        if snapshot.effective or future_reservations_exist(db, lot_id, datetime.now(UTC)):
            raise HTTPException(status_code=409, detail="Cannot deactivate a lot with occupancy or future reservations")
        for point in db.scalars(select(AccessPoint).where(AccessPoint.parking_lot_id == lot_id)):
            point.is_active = False
            point.operational_status = "INACTIVE"
    audit(db, auth.user.id, "PARKING_LOT_UPDATE", "parking_lot", lot_id, changes)
    try:
        db.commit()
    except IntegrityError as exc:
        conflict(db, exc, "Parking lot name or code already exists in this campus")
    db.refresh(lot)
    return lot


@router.get("/parking-lots/{lot_id}/access-points", response_model=list[AccessPointPublicOut])
def list_access_points(
    lot_id: int,
    auth: Annotated[AuthContext, Depends(get_auth)],
    db: Annotated[Session, Depends(get_db)],
):
    if not (has_role(auth.user, "ADMIN") or has_role(auth.user, "GUARD") and lot_id in guard_lot_ids(db, auth)):
        raise HTTPException(status_code=403, detail="Insufficient permissions")
    get_admin_lot(db, lot_id)
    return list(db.scalars(select(AccessPoint).where(AccessPoint.parking_lot_id == lot_id).order_by(AccessPoint.id)))


@router.post("/parking-lots/{lot_id}/access-points", response_model=AccessPointAdminOut, status_code=201)
def create_access_point(
    lot_id: int, body: AccessPointCreate,
    auth: Annotated[AuthContext, Depends(require_roles("ADMIN"))],
    db: Annotated[Session, Depends(get_db)],
):
    lot = get_admin_lot(db, lot_id)
    if body.operational_status == "ACTIVE" and not lot.is_active:
        raise HTTPException(status_code=409, detail="Cannot activate a point in an inactive lot")
    if body.barrier_mode == "NORMALLY_OPEN" and body.direction != "EXIT" and lot.access_policy != "OPEN":
        raise HTTPException(status_code=422, detail="Normally open entry requires an OPEN access policy")
    data = body.model_dump()
    point = AccessPoint(
        parking_lot_id=lot_id, **data,
        is_active=body.operational_status == "ACTIVE",
    )
    if body.barrier_mode == "NORMALLY_OPEN" and body.direction == "EXIT":
        point.barrier_state = "OPEN"
    db.add(point)
    try:
        db.flush()
        audit(db, auth.user.id, "ACCESS_POINT_CREATE", "access_point", point.id, {"parking_lot_id": lot_id})
        db.commit()
    except IntegrityError as exc:
        conflict(db, exc, "Access point name or code already exists in this lot")
    db.refresh(point)
    return point


@router.get("/parking-lots/{lot_id}/access-points/{point_id}", response_model=AccessPointPublicOut)
def get_access_point(
    lot_id: int, point_id: int,
    auth: Annotated[AuthContext, Depends(get_auth)],
    db: Annotated[Session, Depends(get_db)],
):
    if not (has_role(auth.user, "ADMIN") or has_role(auth.user, "GUARD") and lot_id in guard_lot_ids(db, auth)):
        raise HTTPException(status_code=403, detail="Insufficient permissions")
    point = db.scalar(select(AccessPoint).where(AccessPoint.id == point_id, AccessPoint.parking_lot_id == lot_id))
    if point is None:
        raise HTTPException(status_code=404, detail="Access point not found")
    return point


@router.get("/parking-lots/{lot_id}/access-points/{point_id}/configuration", response_model=AccessPointAdminOut)
def get_access_point_configuration(
    lot_id: int, point_id: int,
    _auth: Annotated[AuthContext, Depends(require_roles("ADMIN"))],
    db: Annotated[Session, Depends(get_db)],
):
    point = db.scalar(select(AccessPoint).where(AccessPoint.id == point_id, AccessPoint.parking_lot_id == lot_id))
    if point is None:
        raise HTTPException(status_code=404, detail="Access point not found")
    return point


@router.patch("/parking-lots/{lot_id}/access-points/{point_id}", response_model=AccessPointAdminOut)
def update_access_point(
    lot_id: int, point_id: int, body: AccessPointPatch,
    auth: Annotated[AuthContext, Depends(require_roles("ADMIN"))],
    db: Annotated[Session, Depends(get_db)],
):
    lot = get_admin_lot(db, lot_id)
    point = db.scalar(select(AccessPoint).where(
        AccessPoint.id == point_id, AccessPoint.parking_lot_id == lot_id,
    ).with_for_update())
    if point is None:
        raise HTTPException(status_code=404, detail="Access point not found")
    previous_mode, previous_direction = point.barrier_mode, point.direction
    changes = body.model_dump(exclude_unset=True)
    if any(value is None and key not in {"device_reference", "integration_config"} for key, value in changes.items()):
        raise HTTPException(status_code=422, detail="Required access point fields cannot be null")
    for key, value in changes.items():
        setattr(point, key, value)
    if point.operational_status == "ACTIVE" and not lot.is_active:
        raise HTTPException(status_code=409, detail="Cannot activate a point in an inactive lot")
    if point.barrier_mode == "NORMALLY_OPEN" and point.direction != "EXIT" and lot.access_policy != "OPEN":
        raise HTTPException(status_code=422, detail="Normally open entry requires an OPEN access policy")
    point.is_active = point.operational_status == "ACTIVE"
    if not point.is_active:
        point.barrier_state = "CLOSED"
    elif point.barrier_mode == "NORMALLY_OPEN" and point.direction == "EXIT":
        point.barrier_state = "OPEN"
    elif previous_mode == "NORMALLY_OPEN" and previous_direction == "EXIT":
        point.barrier_state = "CLOSED"
    audit(db, auth.user.id, "ACCESS_POINT_UPDATE", "access_point", point_id, changes)
    try:
        db.commit()
    except IntegrityError as exc:
        conflict(db, exc, "Access point name or code already exists in this lot")
    db.refresh(point)
    return point


@router.delete("/parking-lots/{lot_id}/access-points/{point_id}")
def remove_access_point(
    lot_id: int, point_id: int,
    auth: Annotated[AuthContext, Depends(require_roles("ADMIN"))],
    db: Annotated[Session, Depends(get_db)],
):
    """Remove an unused point, or retire it while preserving operational history."""
    point = db.scalar(select(AccessPoint).where(
        AccessPoint.id == point_id, AccessPoint.parking_lot_id == lot_id,
    ).with_for_update())
    if point is None:
        raise HTTPException(status_code=404, detail="No se encontró el punto de acceso")

    active_runs = db.scalars(select(SimulationRun).where(
        SimulationRun.status.in_(("RUNNING", "PAUSED")),
    )).all()
    if any((run.settings or {}).get("parking_lot_id") == lot_id for run in active_runs):
        raise HTTPException(
            status_code=409,
            detail="Detén la simulación activa del recinto antes de retirar sus puntos de acceso.",
        )

    has_history = any((
        db.scalar(select(AccessEvent.id).where(AccessEvent.access_point_id == point_id).limit(1)) is not None,
        db.scalar(select(BarrierCommand.id).where(BarrierCommand.access_point_id == point_id).limit(1)) is not None,
        db.scalar(select(ParkingSession.id).where(
            (ParkingSession.entry_access_point_id == point_id)
            | (ParkingSession.exit_access_point_id == point_id),
        ).limit(1)) is not None,
    ))

    if has_history:
        point.operational_status = "INACTIVE"
        point.is_active = False
        point.barrier_state = "CLOSED"
        action = "ACCESS_POINT_DEACTIVATE"
        outcome = {"deleted": False, "inactive": True, "history_retained": True}
    else:
        db.delete(point)
        action = "ACCESS_POINT_DELETE"
        outcome = {"deleted": True, "inactive": False, "history_retained": False}

    audit(db, auth.user.id, action, "access_point", point_id,
          {"parking_lot_id": lot_id, **outcome})
    db.commit()
    return {"id": point_id, **outcome}


@router.get("/parking-lots/{lot_id}/schedules", response_model=ScheduleOut)
def get_schedules(
    lot_id: int,
    auth: Annotated[AuthContext, Depends(get_auth)],
    db: Annotated[Session, Depends(get_db)],
):
    get_visible_lot(db, auth, lot_id)
    weekly = db.scalars(select(ParkingSchedule).where(ParkingSchedule.parking_lot_id == lot_id).order_by(
        ParkingSchedule.day_of_week, ParkingSchedule.opens_at,
    ))
    exceptions = db.scalars(select(ScheduleException).where(ScheduleException.parking_lot_id == lot_id).order_by(
        ScheduleException.date,
    ))
    return {
        "timezone": "America/Santiago",
        "weekly": [{"day_of_week": row.day_of_week, "opens_at": row.opens_at,
                    "closes_at": row.closes_at, "spans_next_day": row.spans_next_day} for row in weekly],
        "exceptions": [{"date": row.date, "is_closed": row.is_closed,
                        "opens_at": row.opens_at, "closes_at": row.closes_at,
                        "spans_next_day": row.spans_next_day, "reason": row.reason} for row in exceptions],
    }


@router.put("/parking-lots/{lot_id}/schedules", response_model=ScheduleOut)
def replace_schedules(
    lot_id: int, body: ScheduleReplace,
    auth: Annotated[AuthContext, Depends(require_roles("ADMIN"))],
    db: Annotated[Session, Depends(get_db)],
):
    get_admin_lot(db, lot_id, lock=True)
    db.execute(delete(ParkingSchedule).where(ParkingSchedule.parking_lot_id == lot_id))
    db.execute(delete(ScheduleException).where(ScheduleException.parking_lot_id == lot_id))
    for item in body.weekly:
        db.add(ParkingSchedule(parking_lot_id=lot_id, **item.model_dump()))
    for item in body.exceptions:
        db.add(ScheduleException(parking_lot_id=lot_id, **item.model_dump()))
    audit(db, auth.user.id, "PARKING_SCHEDULE_REPLACE", "parking_lot", lot_id,
          {"weekly_count": len(body.weekly), "exception_count": len(body.exceptions)})
    db.commit()
    return get_schedules(lot_id, auth, db)
