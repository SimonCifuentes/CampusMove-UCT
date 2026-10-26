"""Provider-independent access decision using trusted database facts."""

from dataclasses import dataclass
from datetime import datetime, timedelta

from sqlalchemy import or_, select
from sqlalchemy.orm import Session

from app.models import (
    AccessPermission,
    AccessPoint,
    Bicycle,
    ParkingLot,
    ParkingSession,
    Reservation,
    User,
    Vehicle,
)
from app.services.asset_registry import classify_plate
from app.services.lot_policy import AccessFacts, evaluate_access
from app.services.reservations import availability_for_interval


@dataclass(frozen=True)
class AccessAssessment:
    outcome: str  # ALLOW, DENY, PENDING_GUARD, MANUAL_REVIEW
    reason: str
    normalized_plate: str | None = None
    vehicle_id: int | None = None
    user_id: int | None = None
    reservation_id: int | None = None
    session_id: int | None = None
    identity_type: str | None = None
    bicycle_id: int | None = None


def active_session(db: Session, normalized_plate: str, lot_id: int | None = None) -> ParkingSession | None:
    query = select(ParkingSession).where(
        ParkingSession.normalized_plate == normalized_plate, ParkingSession.exited_at.is_(None),
    )
    if lot_id is not None:
        query = query.where(ParkingSession.parking_lot_id == lot_id)
    return db.scalar(query.order_by(ParkingSession.id.desc()).limit(1))


def matching_reservation(db: Session, lot_id: int, vehicle_id: int, now: datetime) -> Reservation | None:
    return db.scalar(select(Reservation).where(
        Reservation.parking_lot_id == lot_id, Reservation.vehicle_id == vehicle_id,
        Reservation.status == "CONFIRMED",
        Reservation.starts_at <= now, Reservation.ends_at > now,
    ).order_by(Reservation.id).limit(1).with_for_update(skip_locked=True))


def has_permission(db: Session, lot_id: int, user_id: int | None, plate: str, now: datetime) -> bool:
    predicate = AccessPermission.normalized_plate == plate
    if user_id is not None:
        predicate = or_(AccessPermission.user_id == user_id, predicate)
    return db.scalar(select(AccessPermission.id).where(
        AccessPermission.parking_lot_id == lot_id,
        AccessPermission.revoked_at.is_(None),
        AccessPermission.starts_at <= now, AccessPermission.ends_at > now,
        predicate,
    ).limit(1)) is not None


def assess_access(db: Session, lot: ParkingLot, point: AccessPoint, direction: str,
                  observed_plate: str | None, reading_status: str, now: datetime,
                  *, guard_approved: bool = False) -> AccessAssessment:
    if point.parking_lot_id != lot.id or not point.is_active or point.operational_status != "ACTIVE":
        return AccessAssessment("DENY", "POINT_INACTIVE")
    if point.direction not in (direction, "BIDIRECTIONAL"):
        return AccessAssessment("DENY", "WRONG_DIRECTION")
    if reading_status != "READ" or observed_plate is None:
        return AccessAssessment("MANUAL_REVIEW", "READ_FAILED")
    classification = classify_plate(db, observed_plate)
    plate = classification.normalized_plate
    if classification.status == "INVALID" or plate is None:
        return AccessAssessment("MANUAL_REVIEW", "INVALID_PLATE")
    if direction == "EXIT":
        session = active_session(db, plate, lot.id)
        if session is None:
            return AccessAssessment("MANUAL_REVIEW", "NO_ACTIVE_SESSION", plate)
        return AccessAssessment("ALLOW", "EXIT_WITH_SESSION", plate, session.vehicle_id,
                                session.user_id, session.reservation_id, session.id,
                                session.identity_type)
    if classification.status == "INACTIVE":
        return AccessAssessment("DENY", "INACTIVE_VEHICLE", plate, classification.vehicle_id)
    if active_session(db, plate) is not None:
        return AccessAssessment("DENY", "ALREADY_INSIDE", plate)
    vehicle = db.get(Vehicle, classification.vehicle_id) if classification.vehicle_id else None
    user = db.get(User, vehicle.user_id) if vehicle else None
    if user is not None and not user.is_active:
        return AccessAssessment("DENY", "INACTIVE_USER", plate, vehicle.id, user.id)
    reservation = matching_reservation(db, lot.id, vehicle.id, now) if vehicle else None
    permitted = has_permission(db, lot.id, user.id if user else None, plate, now)
    facts = AccessFacts(
        registered=vehicle is not None,
        vehicle_authorized=permitted,
        has_reservation=reservation is not None,
        explicit_permission=permitted,
        guard_approved=guard_approved,
    )
    result = evaluate_access(db, lot, facts, now)
    identity = "REGISTERED" if vehicle else "VISITOR"
    context = {
        "normalized_plate": plate,
        "vehicle_id": vehicle.id if vehicle else None,
        "user_id": user.id if user else None,
        "reservation_id": reservation.id if reservation else None,
        "identity_type": identity,
    }
    if result.outcome == "DENY":
        return AccessAssessment("DENY", result.reason, **context)
    if reservation is None:
        available = availability_for_interval(db, lot, now, now + timedelta(minutes=30))
        if available.unreserved_capacity == 0:
            return AccessAssessment("DENY", "RESERVED_CAPACITY", **context)
    if result.outcome == "REVIEW":
        return AccessAssessment("PENDING_GUARD", result.reason, **context)
    return AccessAssessment("ALLOW", result.reason, **context)


def assess_bicycle_access(db: Session, lot: ParkingLot, point: AccessPoint, direction: str,
                          identifier: str | None, reading_status: str, now: datetime) -> AccessAssessment:
    """Evaluate a bicycle credential using the same lot policy and capacity rules."""
    if lot.kind != "BICYCLE":
        return AccessAssessment("DENY", "WRONG_LOT_KIND")
    if point.parking_lot_id != lot.id or not point.is_active or point.operational_status != "ACTIVE":
        return AccessAssessment("DENY", "POINT_INACTIVE")
    if point.direction not in (direction, "BIDIRECTIONAL"):
        return AccessAssessment("DENY", "WRONG_DIRECTION")
    if reading_status != "READ" or not identifier:
        return AccessAssessment("MANUAL_REVIEW", "CREDENTIAL_READ_FAILED")

    bicycle = db.scalar(select(Bicycle).where(Bicycle.identifier == identifier))
    if direction == "EXIT":
        session = db.scalar(select(ParkingSession).where(
            ParkingSession.parking_lot_id == lot.id,
            ParkingSession.exited_at.is_(None),
            (ParkingSession.bicycle_id == bicycle.id) if bicycle else
            ParkingSession.normalized_plate == identifier,
        ).order_by(ParkingSession.id.desc()).limit(1))
        if session is None:
            return AccessAssessment("MANUAL_REVIEW", "NO_ACTIVE_BICYCLE_SESSION", identifier)
        return AccessAssessment("ALLOW", "EXIT_WITH_BICYCLE_SESSION", identifier,
                                user_id=session.user_id, reservation_id=session.reservation_id,
                                session_id=session.id, identity_type=session.identity_type,
                                bicycle_id=session.bicycle_id)
    if bicycle is not None and not bicycle.is_active:
        return AccessAssessment("DENY", "INACTIVE_BICYCLE", identifier, user_id=bicycle.user_id,
                                identity_type="REGISTERED", bicycle_id=bicycle.id)
    active = db.scalar(select(ParkingSession.id).where(
        ParkingSession.parking_lot_id == lot.id,
        ParkingSession.exited_at.is_(None),
        ((ParkingSession.bicycle_id == bicycle.id) | (ParkingSession.normalized_plate == identifier))
        if bicycle else ParkingSession.normalized_plate == identifier,
    ).limit(1))
    if active is not None:
        return AccessAssessment("DENY", "BICYCLE_ALREADY_INSIDE", identifier,
                                user_id=bicycle.user_id if bicycle else None,
                                identity_type="REGISTERED" if bicycle else "VISITOR",
                                bicycle_id=bicycle.id if bicycle else None)
    user = db.get(User, bicycle.user_id) if bicycle and bicycle.user_id else None
    if user is not None and not user.is_active:
        return AccessAssessment("DENY", "INACTIVE_USER", identifier, user_id=user.id,
                                identity_type="REGISTERED", bicycle_id=bicycle.id)
    reservation = db.scalar(select(Reservation).where(
        Reservation.parking_lot_id == lot.id, Reservation.bicycle_id == bicycle.id,
        Reservation.status == "CONFIRMED", Reservation.starts_at <= now,
        Reservation.ends_at > now,
    ).order_by(Reservation.id).limit(1).with_for_update(skip_locked=True)) if bicycle else None
    permission = has_permission(db, lot.id, user.id if user else None, identifier, now)
    facts = AccessFacts(registered=bicycle is not None,
                        vehicle_authorized=permission,
                        has_reservation=reservation is not None,
                        explicit_permission=permission)
    result = evaluate_access(db, lot, facts, now)
    context = {
        "normalized_plate": identifier,
        "user_id": user.id if user else None,
        "reservation_id": reservation.id if reservation else None,
        "identity_type": "REGISTERED" if bicycle else "VISITOR",
        "bicycle_id": bicycle.id if bicycle else None,
    }
    if result.outcome == "DENY":
        return AccessAssessment("DENY", result.reason, **context)
    if reservation is None:
        available = availability_for_interval(db, lot, now, now + timedelta(minutes=30))
        if available.unreserved_capacity == 0:
            return AccessAssessment("DENY", "RESERVED_CAPACITY", **context)
    if result.outcome == "REVIEW":
        return AccessAssessment("PENDING_GUARD", result.reason, **context)
    return AccessAssessment("ALLOW", result.reason, **context)
