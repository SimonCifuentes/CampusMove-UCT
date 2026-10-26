"""Interval reservations and provider-independent availability."""

from datetime import datetime, timedelta
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, ConfigDict, Field, model_validator
from sqlalchemy import exists, func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.models import (
    AuditLog,
    Bicycle,
    Notification,
    ParkingLot,
    ParkingSession,
    ReservationPolicy,
    Reservation,
    User,
    Vehicle,
)
from app.routes.facilities import get_visible_lot
from app.security import AuthContext, as_utc, get_auth, get_db, require_roles, utcnow
from app.services.asset_registry import check_bicycle_for_reservation, check_vehicle_for_reservation
from app.services.live_events import record_live_event
from app.services.reservations import (
    availability_for_interval,
    expire_due_reservations,
    interval_is_open,
    overlapping_reservations,
    peak_overlap,
)

router = APIRouter(prefix="/api/v1", tags=["reservations"])


class ReservationCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")
    parking_lot_id: int = Field(gt=0)
    vehicle_id: int | None = Field(default=None, gt=0)
    bicycle_id: int | None = Field(default=None, gt=0)
    starts_at: datetime
    ends_at: datetime

    @model_validator(mode="after")
    def validate_interval(self):
        if (self.vehicle_id is None) == (self.bicycle_id is None):
            raise ValueError("Exactly one vehicle or bicycle is required")
        validate_times(self.starts_at, self.ends_at)
        return self


class ReservationOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: int
    parking_lot_id: int
    vehicle_id: int | None
    bicycle_id: int | None
    starts_at: datetime
    ends_at: datetime
    status: str
    cancelled_at: datetime | None
    created_at: datetime


class ReservationPolicyUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")
    max_future_reservations: int = Field(ge=1, le=20)
    arrival_grace_minutes: int = Field(ge=0, le=15)


def reservation_policy_out(policy: ReservationPolicy) -> dict[str, int]:
    return {"max_future_reservations": policy.max_future_reservations,
            "arrival_grace_minutes": policy.arrival_grace_minutes}


@router.get("/reservation-policy")
def get_reservation_policy(_auth: Annotated[AuthContext, Depends(get_auth)],
                           db: Annotated[Session, Depends(get_db)]):
    policy = db.get(ReservationPolicy, 1)
    if policy is None:
        raise HTTPException(status_code=503, detail="RESERVATION_POLICY_UNAVAILABLE")
    return reservation_policy_out(policy)


@router.patch("/admin/reservation-policy", tags=["administration"])
def update_reservation_policy(body: ReservationPolicyUpdate,
                              auth: Annotated[AuthContext, Depends(require_roles("ADMIN"))],
                              db: Annotated[Session, Depends(get_db)]):
    policy = db.scalar(select(ReservationPolicy).where(ReservationPolicy.id == 1).with_for_update())
    if policy is None:
        raise HTTPException(status_code=503, detail="RESERVATION_POLICY_UNAVAILABLE")
    policy.max_future_reservations = body.max_future_reservations
    policy.arrival_grace_minutes = body.arrival_grace_minutes
    db.add(AuditLog(actor_user_id=auth.user.id, action="RESERVATION_POLICY_UPDATED",
                    resource_type="reservation_policy", resource_id="1",
                    details=reservation_policy_out(policy)))
    record_live_event(db, "reservation.policy.updated", "reservation_policy", "1",
                      user_id=auth.user.id, payload=reservation_policy_out(policy))
    db.commit()
    db.refresh(policy)
    return reservation_policy_out(policy)


def validate_times(starts_at: datetime, ends_at: datetime) -> None:
    if starts_at.tzinfo is None or ends_at.tzinfo is None:
        raise ValueError("Reservation times must include a timezone")
    duration = ends_at - starts_at
    if not timedelta(minutes=15) <= duration <= timedelta(hours=24):
        raise ValueError("Reservation duration must be 15 minutes to 24 hours")


def validate_horizon(starts_at: datetime) -> None:
    now = utcnow()
    if starts_at <= now or starts_at > now + timedelta(days=30):
        raise HTTPException(status_code=422, detail="Start must be in the next 30 days")


@router.post("/reservations", response_model=ReservationOut, status_code=201)
def create_reservation(body: ReservationCreate, auth: Annotated[AuthContext, Depends(get_auth)],
                       db: Annotated[Session, Depends(get_db)]):
    validate_horizon(body.starts_at)
    starts_at, ends_at = as_utc(body.starts_at), as_utc(body.ends_at)
    # Serialize this user's creations across all lots so concurrent requests cannot evade the global cap.
    db.scalar(select(User.id).where(User.id == auth.user.id).with_for_update())
    policy = db.get(ReservationPolicy, 1)
    if policy is None:
        raise HTTPException(status_code=503, detail="RESERVATION_POLICY_UNAVAILABLE")
    active_reservations = db.scalar(select(func.count()).select_from(Reservation).where(
        Reservation.user_id == auth.user.id,
        Reservation.status.in_(["PENDING", "CONFIRMED"]),
        Reservation.ends_at > utcnow(),
    )) or 0
    if active_reservations >= policy.max_future_reservations:
        raise HTTPException(status_code=409, detail="MAX_ACTIVE_RESERVATIONS_REACHED")
    # One lot row serializes capacity checks and writes across API workers in PostgreSQL.
    lot = db.scalar(select(ParkingLot).where(ParkingLot.id == body.parking_lot_id).with_for_update())
    if lot is None:
        raise HTTPException(status_code=404, detail="Parking lot not found")
    if body.vehicle_id is not None:
        db.scalar(select(Vehicle).where(Vehicle.id == body.vehicle_id).with_for_update())
        check = check_vehicle_for_reservation(db, auth.user.id, body.vehicle_id, lot, starts_at, ends_at)
        asset_filter = Reservation.vehicle_id == body.vehicle_id
    else:
        db.scalar(select(Bicycle).where(Bicycle.id == body.bicycle_id).with_for_update())
        check = check_bicycle_for_reservation(db, auth.user.id, body.bicycle_id, lot, starts_at, ends_at)
        asset_filter = Reservation.bicycle_id == body.bicycle_id
    if not check.eligible:
        code = 404 if check.reason == "NOT_OWNED" else 409
        raise HTTPException(status_code=code, detail=check.reason)
    if not interval_is_open(db, lot.id, starts_at, ends_at):
        raise HTTPException(status_code=409, detail="OUTSIDE_SCHEDULE")
    overlapping_asset = db.scalar(select(Reservation.id).where(
        asset_filter, Reservation.status.in_(["PENDING", "CONFIRMED"]),
        Reservation.starts_at < ends_at, Reservation.ends_at > starts_at,
    ).limit(1))
    if overlapping_asset is not None:
        raise HTTPException(status_code=409, detail="ASSET_ALREADY_RESERVED")
    existing = overlapping_reservations(db, lot.id, starts_at, ends_at)
    if peak_overlap(existing, starts_at, ends_at) >= lot.reservable_capacity:
        raise HTTPException(status_code=409, detail="NO_RESERVABLE_CAPACITY")
    if starts_at <= utcnow() + timedelta(minutes=30):
        available = availability_for_interval(db, lot, starts_at, ends_at)
        if available.unreserved_capacity == 0:
            raise HTTPException(status_code=409, detail="NO_PHYSICAL_CAPACITY")
    reservation = Reservation(
        parking_lot_id=lot.id, user_id=auth.user.id,
        vehicle_id=body.vehicle_id, bicycle_id=body.bicycle_id,
        starts_at=starts_at, ends_at=ends_at, status="CONFIRMED",
    )
    db.add(reservation)
    db.flush()
    record_live_event(db, "reservation.created", "reservation", reservation.id,
                      parking_lot_id=reservation.parking_lot_id, user_id=reservation.user_id,
                      payload={"status": reservation.status, "starts_at": starts_at.isoformat(),
                               "ends_at": ends_at.isoformat()})
    db.add(Notification(recipient_user_id=auth.user.id, notification_type="RESERVATION_CONFIRMED",
                        title="Reserva confirmada", message="Tu reserva quedó registrada.",
                        dedupe_key=f"reservation-created:{reservation.id}"))
    try:
        db.commit()
    except IntegrityError as exc:
        db.rollback()
        raise HTTPException(status_code=409, detail="Reservation could not be created") from exc
    db.refresh(reservation)
    return reservation


@router.get("/reservations", response_model=list[ReservationOut])
def my_reservations(auth: Annotated[AuthContext, Depends(get_auth)],
                    db: Annotated[Session, Depends(get_db)],
                    limit: Annotated[int, Query(ge=1, le=100)] = 50,
                    offset: Annotated[int, Query(ge=0)] = 0):
    return list(db.scalars(select(Reservation).where(Reservation.user_id == auth.user.id)
                           .order_by(Reservation.starts_at.desc()).limit(limit).offset(offset)))


@router.get("/reservations/{reservation_id}", response_model=ReservationOut)
def get_reservation(reservation_id: int, auth: Annotated[AuthContext, Depends(get_auth)],
                    db: Annotated[Session, Depends(get_db)]):
    reservation = db.scalar(select(Reservation).where(
        Reservation.id == reservation_id, Reservation.user_id == auth.user.id,
    ))
    if reservation is None:
        raise HTTPException(status_code=404, detail="Reservation not found")
    return reservation


@router.delete("/reservations/{reservation_id}", response_model=ReservationOut)
def cancel_reservation(reservation_id: int, auth: Annotated[AuthContext, Depends(get_auth)],
                       db: Annotated[Session, Depends(get_db)]):
    reservation = db.scalar(select(Reservation).where(
        Reservation.id == reservation_id, Reservation.user_id == auth.user.id,
    ))
    if reservation is None:
        raise HTTPException(status_code=404, detail="Reservation not found")
    db.scalar(select(ParkingLot).where(ParkingLot.id == reservation.parking_lot_id).with_for_update())
    db.refresh(reservation, with_for_update=True)
    if reservation.status not in ("PENDING", "CONFIRMED"):
        raise HTTPException(status_code=409, detail="Reservation cannot be cancelled")
    active_session = db.scalar(select(ParkingSession.id).where(
        ParkingSession.reservation_id == reservation.id, ParkingSession.exited_at.is_(None),
    ).limit(1))
    if active_session is not None:
        raise HTTPException(status_code=409, detail="Active parking session prevents cancellation")
    reservation.status = "CANCELLED"
    reservation.cancelled_at = utcnow()
    record_live_event(db, "reservation.cancelled", "reservation", reservation.id,
                      parking_lot_id=reservation.parking_lot_id, user_id=reservation.user_id,
                      payload={"status": reservation.status})
    db.add(Notification(recipient_user_id=auth.user.id, notification_type="RESERVATION_CANCELLED",
                        title="Reserva cancelada", message="Tu reserva fue cancelada.",
                        dedupe_key=f"reservation-cancelled:{reservation.id}"))
    db.commit()
    db.refresh(reservation)
    return reservation


@router.get("/parking-lots/{lot_id}/availability")
def lot_availability(lot_id: int, starts_at: datetime, ends_at: datetime,
                     auth: Annotated[AuthContext, Depends(get_auth)],
                     db: Annotated[Session, Depends(get_db)]):
    try:
        validate_times(starts_at, ends_at)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    lot = get_visible_lot(db, auth, lot_id)
    start, end = as_utc(starts_at), as_utc(ends_at)
    available = availability_for_interval(db, lot, start, end)
    open_for_interval = interval_is_open(db, lot_id, start, end)
    visitor_policy = lot.visitors_enabled and lot.access_policy in ("OPEN", "MIXED", "GUARDED")
    return {
        "parking_lot_id": lot_id, "starts_at": start, "ends_at": end,
        "is_open_for_interval": open_for_interval,
        "capacity": available.capacity,
        "effective_occupancy": available.effective_occupancy,
        "reserved_peak": available.reserved_peak,
        "reservable_remaining": available.reservable_remaining if open_for_interval else 0,
        "unreserved_capacity": available.unreserved_capacity if open_for_interval else 0,
        "visitor_candidate_capacity": available.unreserved_capacity if open_for_interval and visitor_policy else 0,
        "guard_review_required": lot.access_policy == "GUARDED" or bool((lot.special_rules or {}).get("visitor_requires_guard")),
        "access_policy": lot.access_policy,
    }


@router.post("/admin/reservations/expire", tags=["administration"])
def expire_reservations(auth: Annotated[AuthContext, Depends(require_roles("ADMIN"))],
                        db: Annotated[Session, Depends(get_db)]):
    count = expire_due_reservations(db, utcnow())
    if count:
        db.add(AuditLog(actor_user_id=auth.user.id, action="RESERVATIONS_EXPIRE",
                        resource_type="reservation", details={"count": count}))
    db.commit()
    return {"expired": count}
