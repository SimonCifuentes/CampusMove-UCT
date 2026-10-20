"""Trusted access policy evaluation; no device command or client asserted approval."""

from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from zoneinfo import ZoneInfo

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.models import (
    Campus,
    OccupancyObservation,
    ParkingLot,
    ParkingSchedule,
    ParkingSession,
    Reservation,
    ScheduleException,
)

LOCAL_ZONE = ZoneInfo("America/Santiago")


@dataclass(frozen=True)
class AccessFacts:
    """Facts resolved by trusted server code, not a public request body."""

    registered: bool = False
    vehicle_authorized: bool = False
    has_reservation: bool = False
    explicit_permission: bool = False
    guard_approved: bool = False


@dataclass(frozen=True)
class AccessDecision:
    outcome: str  # ALLOW, DENY or REVIEW
    reason: str
    recorded_occupancy: int
    external_confirmed_occupancy: int | None


@dataclass(frozen=True)
class OccupancySnapshot:
    recorded: int
    external_confirmed: int | None

    @property
    def effective(self) -> int:
        return max(self.recorded, self.external_confirmed or 0)


def occupancy_snapshot(db: Session, lot_id: int) -> OccupancySnapshot:
    recorded = db.scalar(select(func.count()).select_from(ParkingSession).where(
        ParkingSession.parking_lot_id == lot_id, ParkingSession.exited_at.is_(None),
    )) or 0
    observation = db.scalar(select(OccupancyObservation).where(
        OccupancyObservation.parking_lot_id == lot_id,
    ).order_by(OccupancyObservation.observed_at.desc(), OccupancyObservation.id.desc()).limit(1))
    return OccupancySnapshot(recorded=recorded, external_confirmed=observation.count if observation else None)


def future_reservations_exist(db: Session, lot_id: int, at: datetime) -> bool:
    return db.scalar(select(Reservation.id).where(
        Reservation.parking_lot_id == lot_id,
        Reservation.ends_at > at,
        Reservation.status.in_(["PENDING", "CONFIRMED"]),
    ).limit(1)) is not None


def validate_lot_config(lot: ParkingLot) -> None:
    if lot.capacity <= 0:
        raise ValueError("Capacity must be positive")
    if not 0 <= lot.reservable_capacity <= lot.capacity:
        raise ValueError("Reservable capacity must be between zero and total capacity")
    if lot.reservations_enabled != (lot.reservable_capacity > 0):
        raise ValueError("Reservation switch and reservable capacity must agree")
    if lot.access_policy == "OPEN" and not lot.visitors_enabled:
        raise ValueError("OPEN lots must accept unregistered visitors")
    if lot.access_policy == "REGISTERED" and lot.visitors_enabled:
        raise ValueError("REGISTERED lots cannot accept unregistered visitors")


def _within(opens, closes, spans_next_day: bool, when: datetime, previous_day: bool = False) -> bool:
    current = when.timetz().replace(tzinfo=None)
    if previous_day:
        return spans_next_day and current < closes
    if spans_next_day:
        return current >= opens
    return opens <= current < closes


def is_open_at(db: Session, lot_id: int, at: datetime) -> bool:
    if at.tzinfo is None:
        raise ValueError("Access time must include a timezone")
    local = at.astimezone(LOCAL_ZONE)
    today = local.date()
    previous = today - timedelta(days=1)
    current_exception = db.scalar(select(ScheduleException).where(
        ScheduleException.parking_lot_id == lot_id, ScheduleException.date == today,
    ))
    if current_exception is not None:
        if current_exception.is_closed:
            return False
        return _within(
            current_exception.opens_at, current_exception.closes_at,
            current_exception.spans_next_day, local,
        )
    previous_exception = db.scalar(select(ScheduleException).where(
        ScheduleException.parking_lot_id == lot_id, ScheduleException.date == previous,
    ))
    if (previous_exception is not None and not previous_exception.is_closed
            and _within(previous_exception.opens_at, previous_exception.closes_at,
                        previous_exception.spans_next_day, local, previous_day=True)):
        return True
    schedules = db.scalars(select(ParkingSchedule).where(
        ParkingSchedule.parking_lot_id == lot_id,
        ParkingSchedule.day_of_week.in_([today.weekday(), previous.weekday()]),
    ))
    for schedule in schedules:
        if schedule.day_of_week == today.weekday() and _within(
            schedule.opens_at, schedule.closes_at, schedule.spans_next_day, local,
        ):
            return True
        if previous_exception is None and schedule.day_of_week == previous.weekday() and _within(
            schedule.opens_at, schedule.closes_at, schedule.spans_next_day,
            local, previous_day=True,
        ):
            return True
    return False


def evaluate_access(
    db: Session, lot: ParkingLot, facts: AccessFacts, at: datetime | None = None,
) -> AccessDecision:
    """Interpret a lot's rules from server-side facts, returning a decision only."""
    when = at or datetime.now(UTC)
    snapshot = occupancy_snapshot(db, lot.id)

    def decision(outcome: str, reason: str) -> AccessDecision:
        return AccessDecision(outcome, reason, snapshot.recorded, snapshot.external_confirmed)

    campus = db.get(Campus, lot.campus_id)
    if campus is None or not campus.is_active or not lot.is_active or lot.operational_status != "OPEN":
        return decision("DENY", "INACTIVE_OR_CLOSED")
    try:
        validate_lot_config(lot)
    except ValueError:
        return decision("DENY", "INVALID_CONFIGURATION")
    if not is_open_at(db, lot.id, when):
        return decision("DENY", "OUTSIDE_SCHEDULE")
    if snapshot.effective >= lot.capacity:
        return decision("DENY", "FULL")
    rules = lot.special_rules or {}
    if rules.get("require_explicit_permission") and not facts.explicit_permission:
        return decision("DENY", "EXPLICIT_PERMISSION_REQUIRED")
    if lot.access_policy == "OPEN":
        if not facts.registered and rules.get("visitor_requires_guard") and not facts.guard_approved:
            return decision("REVIEW", "GUARD_REVIEW_REQUIRED")
        return decision("ALLOW", "OPEN_POLICY")
    if lot.access_policy == "REGISTERED":
        if facts.registered and (facts.vehicle_authorized or facts.explicit_permission):
            return decision("ALLOW", "REGISTERED_AUTHORIZED")
        return decision("DENY", "REGISTERED_REQUIRED")
    if lot.access_policy == "MIXED":
        if facts.registered and (facts.vehicle_authorized or facts.has_reservation or facts.explicit_permission):
            return decision("ALLOW", "MIXED_REGISTERED")
        if not facts.registered and lot.visitors_enabled:
            if rules.get("visitor_requires_guard") and not facts.guard_approved:
                return decision("REVIEW", "GUARD_REVIEW_REQUIRED")
            return decision("ALLOW", "MIXED_VISITOR")
        return decision("DENY", "NOT_AUTHORIZED")
    if lot.access_policy == "GUARDED":
        if not facts.registered and not lot.visitors_enabled and not facts.explicit_permission:
            return decision("DENY", "VISITORS_DISABLED")
        if facts.guard_approved:
            return decision("ALLOW", "GUARD_APPROVED")
        return decision("REVIEW", "GUARD_REVIEW_REQUIRED")
    return decision("DENY", "INVALID_CONFIGURATION")
