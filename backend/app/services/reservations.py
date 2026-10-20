"""Provider-independent reservation capacity and interval rules.

Callers creating reservations must lock the parking_lots row in PostgreSQL first.
The same availability calculation can later be used by the access simulator.
"""

from dataclasses import dataclass
from datetime import UTC, datetime, time, timedelta
from itertools import pairwise

from sqlalchemy import exists, select, update
from sqlalchemy.orm import Session

from app.models import ParkingSchedule, ParkingSession, Reservation, ScheduleException
from app.security import as_utc
from app.services.lot_policy import LOCAL_ZONE, is_open_at, occupancy_snapshot

ACTIVE_STATUSES = ("PENDING", "CONFIRMED")


def expire_due_reservations(db: Session, now: datetime) -> int:
    result = db.execute(update(Reservation).where(
        Reservation.status.in_(ACTIVE_STATUSES), Reservation.ends_at <= now,
    ).values(status="EXPIRED"))
    return result.rowcount


def overlapping_reservations(db: Session, lot_id: int, starts_at: datetime, ends_at: datetime,
                             *, outstanding_only: bool = False) -> list[Reservation]:
    query = select(Reservation).where(
        Reservation.parking_lot_id == lot_id,
        Reservation.status.in_(ACTIVE_STATUSES),
        Reservation.starts_at < ends_at, Reservation.ends_at > starts_at,
    )
    if outstanding_only:
        active_session = exists(select(ParkingSession.id).where(
            ParkingSession.reservation_id == Reservation.id,
            ParkingSession.exited_at.is_(None),
        ))
        query = query.where(~active_session)
    return list(db.scalars(query))


def peak_overlap(reservations: list[Reservation], starts_at: datetime, ends_at: datetime) -> int:
    events = []
    for item in reservations:
        start = max(as_utc(item.starts_at), starts_at)
        end = min(as_utc(item.ends_at), ends_at)
        if start < end:
            events.extend(((start, 1), (end, -1)))
    count = peak = 0
    for _, change in sorted(events, key=lambda item: (item[0], item[1])):
        count += change
        peak = max(peak, count)
    return peak


def future_reserved_peak(db: Session, lot_id: int, now: datetime) -> int:
    reservations = list(db.scalars(select(Reservation).where(
        Reservation.parking_lot_id == lot_id,
        Reservation.status.in_(ACTIVE_STATUSES), Reservation.ends_at > now,
    )))
    if not reservations:
        return 0
    farthest = max(as_utc(item.ends_at) for item in reservations)
    return peak_overlap(reservations, now, farthest)


def interval_is_open(db: Session, lot_id: int, starts_at: datetime, ends_at: datetime) -> bool:
    """Check every schedule boundary, exception boundary and DST-adjacent hour."""
    if starts_at.tzinfo is None or ends_at.tzinfo is None or starts_at >= ends_at:
        return False
    boundaries = {starts_at, ends_at}
    local_start = starts_at.astimezone(LOCAL_ZONE).date() - timedelta(days=1)
    local_end = ends_at.astimezone(LOCAL_ZONE).date() + timedelta(days=1)
    schedules = list(db.scalars(select(ParkingSchedule).where(ParkingSchedule.parking_lot_id == lot_id)))
    exceptions = {item.date: item for item in db.scalars(select(ScheduleException).where(
        ScheduleException.parking_lot_id == lot_id,
        ScheduleException.date >= local_start, ScheduleException.date <= local_end,
    ))}

    day = local_start
    while day <= local_end:
        exception = exceptions.get(day)
        windows = []
        if exception is not None:
            if not exception.is_closed:
                windows.append((exception.opens_at, exception.closes_at, exception.spans_next_day))
        else:
            windows.extend((item.opens_at, item.closes_at, item.spans_next_day)
                           for item in schedules if item.day_of_week == day.weekday())
        for opens, closes, overnight in windows:
            for when in (datetime.combine(day, opens, LOCAL_ZONE),
                         datetime.combine(day + timedelta(days=overnight), closes, LOCAL_ZONE)):
                instant = when.astimezone(UTC)
                if starts_at < instant < ends_at:
                    boundaries.add(instant)
        midnight = datetime.combine(day, time.min, LOCAL_ZONE).astimezone(UTC)
        if starts_at < midnight < ends_at:
            boundaries.add(midnight)
        day += timedelta(days=1)
    hour = starts_at + timedelta(hours=1)
    while hour < ends_at:
        boundaries.add(hour)
        hour += timedelta(hours=1)
    ordered = sorted(boundaries)
    return all(is_open_at(db, lot_id, left + (right - left) / 2)
               for left, right in pairwise(ordered))


@dataclass(frozen=True)
class Availability:
    capacity: int
    effective_occupancy: int
    reserved_peak: int
    outstanding_reserved_peak: int
    unreserved_capacity: int
    reservable_remaining: int


def availability_for_interval(db: Session, lot, starts_at: datetime, ends_at: datetime) -> Availability:
    snapshot = occupancy_snapshot(db, lot.id)
    reserved = overlapping_reservations(db, lot.id, starts_at, ends_at)
    outstanding = overlapping_reservations(db, lot.id, starts_at, ends_at, outstanding_only=True)
    reserved_peak = peak_overlap(reserved, starts_at, ends_at)
    outstanding_peak = peak_overlap(outstanding, starts_at, ends_at)
    return Availability(
        capacity=lot.capacity,
        effective_occupancy=snapshot.effective,
        reserved_peak=reserved_peak,
        outstanding_reserved_peak=outstanding_peak,
        unreserved_capacity=max(0, lot.capacity - snapshot.effective - outstanding_peak),
        reservable_remaining=max(0, lot.reservable_capacity - reserved_peak),
    )
