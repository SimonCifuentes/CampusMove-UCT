"""Helpers for durable live-event and occupancy history writes."""

from datetime import datetime

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import AccessEvent, OccupancySnapshot, ParkingSession, RealtimeEvent


def record_live_event(
    db: Session,
    event_type: str,
    source_type: str,
    source_id: str | int,
    *,
    parking_lot_id: int | None = None,
    user_id: int | None = None,
    payload: dict | None = None,
) -> None:
    """Queue one idempotent domain event in the caller's transaction."""
    source_value = str(source_id)
    pending = any(
        isinstance(row, RealtimeEvent) and row.source_type == source_type
        and row.source_id == source_value and row.event_type == event_type
        for row in db.new
    )
    exists = pending or db.scalar(select(RealtimeEvent.id).where(
        RealtimeEvent.source_type == source_type,
        RealtimeEvent.source_id == source_value,
        RealtimeEvent.event_type == event_type,
    ).limit(1))
    if not exists:
        db.add(RealtimeEvent(
            event_type=event_type, source_type=source_type, source_id=source_value,
            parking_lot_id=parking_lot_id, user_id=user_id, payload=payload or {},
        ))


def record_occupancy_snapshot(db: Session, event: AccessEvent, at: datetime) -> int:
    """Record count after a confirmed physical session transition."""
    count = db.query(ParkingSession.id).filter(
        ParkingSession.parking_lot_id == event.parking_lot_id,
        ParkingSession.exited_at.is_(None),
    ).count()
    db.add(OccupancySnapshot(
        parking_lot_id=event.parking_lot_id, count=count,
        source=event.source, access_event_id=event.id, observed_at=at,
    ))
    record_live_event(
        db, "occupancy.changed", "access_event", event.id,
        parking_lot_id=event.parking_lot_id, user_id=event.user_id,
        payload={"count": count, "direction": event.direction, "source": event.source},
    )
    return count
