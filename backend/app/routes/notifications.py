"""Private notifications and operational reports."""
import asyncio
import json
from datetime import UTC, datetime
from typing import Annotated

from fastapi import APIRouter, Depends, Header, HTTPException, Query, Request
from fastapi.responses import StreamingResponse
from sqlalchemy import func, select
from sqlalchemy.orm import Session, sessionmaker

from app.models import (
    AccessEvent,
    GuardAssignment,
    ManagerAssignment,
    Notification,
    OccupancyObservation,
    OccupancySnapshot,
    ParkingLot,
    RealtimeEvent,
    Reservation,
)
from app.security import AuthContext, get_auth, get_db, has_role, require_roles, utcnow

router = APIRouter(prefix="/api/v1", tags=["notifications and reports"])


@router.get("/events/stream")
async def event_stream(request: Request, auth: Annotated[AuthContext, Depends(get_auth)],
                       db: Annotated[Session, Depends(get_db)], after_id: int = 0,
                       last_event_id: Annotated[str | None, Header(alias="Last-Event-ID")] = None):
    """Replay durable domain events after the client's reconnect cursor."""
    if has_role(auth.user, "ADMIN"):
        scope, lot_ids = "admin", []
    elif has_role(auth.user, "GUARD"):
        scope = "guard"
        lot_ids = list(db.scalars(select(GuardAssignment.parking_lot_id).where(
            GuardAssignment.guard_user_id == auth.user.id)))
    elif has_role(auth.user, "MANAGER"):
        scope = "manager"
        lot_ids = list(db.scalars(select(ManagerAssignment.parking_lot_id).where(
            ManagerAssignment.manager_user_id == auth.user.id,
            ManagerAssignment.can_view_operations.is_(True))))
    else:
        scope, lot_ids = "user", []
    notification_cursor = db.scalar(select(func.max(Notification.id)).where(
        Notification.recipient_user_id == auth.user.id)) or 0
    try:
        cursor_start = max(after_id, int(last_event_id or 0))
    except ValueError as exc:
        raise HTTPException(400, "Invalid Last-Event-ID") from exc
    stream_sessions = sessionmaker(bind=db.get_bind(), autoflush=False, expire_on_commit=False)
    db.close()

    async def events():
        cursor = cursor_start
        notice_cursor = notification_cursor
        while not await request.is_disconnected():
            with stream_sessions() as session:
                rows = list(session.scalars(select(RealtimeEvent).where(
                    RealtimeEvent.id > cursor,
                ).order_by(RealtimeEvent.id).limit(100)))
                for row in rows:
                    cursor = row.id
                    visible = (scope == "admin" or row.user_id == auth.user.id
                               or (scope in ("guard", "manager") and row.parking_lot_id in lot_ids))
                    if not visible:
                        continue
                    if row.event_type == "notification.created":
                        yield f"event: notification\ndata: {json.dumps({'type': row.payload.get('type')})}\n\n"
                        continue
                    client_event = "access" if row.event_type.startswith(("access.", "occupancy.")) else "domain"
                    payload = {"id": row.id, "type": row.event_type, "parking_lot_id": row.parking_lot_id,
                               "user_id": row.user_id, **row.payload}
                    yield f"id: {row.id}\nevent: {client_event}\ndata: {json.dumps(payload)}\n\n"
                notices = list(session.scalars(select(Notification).where(
                    Notification.recipient_user_id == auth.user.id,
                    Notification.id > notice_cursor,
                ).order_by(Notification.id).limit(100)))
                for item in notices:
                    notice_cursor = item.id
                    yield f"event: notification\ndata: {json.dumps({'id': item.id, 'type': item.notification_type})}\n\n"
            if not rows and not notices:
                yield ": keep-alive\n\n"
            await asyncio.sleep(1)

    return StreamingResponse(events(), media_type="text/event-stream",
                             headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"})


@router.get("/notifications")
def list_notifications(auth: Annotated[AuthContext, Depends(get_auth)], db: Annotated[Session, Depends(get_db)],
                       unread_only: bool = False, limit: Annotated[int, Query(ge=1, le=100)] = 50):
    query = select(Notification).where(Notification.recipient_user_id == auth.user.id)
    if unread_only:
        query = query.where(Notification.read_at.is_(None))
    return [{"id": row.id, "type": row.notification_type, "title": row.title,
             "message": row.message, "read_at": row.read_at, "created_at": row.created_at}
            for row in db.scalars(query.order_by(Notification.created_at.desc()).limit(limit))]


@router.post("/notifications/{notification_id}/read")
def mark_read(notification_id: int, auth: Annotated[AuthContext, Depends(get_auth)],
              db: Annotated[Session, Depends(get_db)]):
    row = db.scalar(select(Notification).where(
        Notification.id == notification_id, Notification.recipient_user_id == auth.user.id,
    ).with_for_update())
    if row is None:
        raise HTTPException(404, "Notification not found")
    if row.read_at is None:
        row.read_at = utcnow()
        db.commit()
    return {"id": row.id, "read_at": row.read_at}


@router.get("/admin/reports/operations")
def operational_report(
    auth: Annotated[AuthContext, Depends(require_roles("ADMIN"))],
    db: Annotated[Session, Depends(get_db)],
    start: Annotated[datetime, Query()], end: Annotated[datetime, Query()],
    campus_id: int | None = None, parking_lot_id: int | None = None,
):
    if start.tzinfo is None or end.tzinfo is None or end <= start:
        raise HTTPException(422, "A valid timezone-aware date interval is required")
    lots = select(ParkingLot.id)
    if campus_id is not None:
        lots = lots.where(ParkingLot.campus_id == campus_id)
    if parking_lot_id is not None:
        lots = lots.where(ParkingLot.id == parking_lot_id)
    ids = list(db.scalars(lots))
    capacities = dict(db.execute(select(ParkingLot.id, ParkingLot.capacity).where(ParkingLot.id.in_(ids))).all()) if ids else {}
    event_query = select(AccessEvent).where(
        AccessEvent.parking_lot_id.in_(ids), AccessEvent.observed_at >= start,
        AccessEvent.observed_at < end,
    )
    events = list(db.scalars(event_query))
    reservation_query = select(Reservation).where(
        Reservation.parking_lot_id.in_(ids), Reservation.starts_at >= start,
        Reservation.starts_at < end,
    )
    reservations = list(db.scalars(reservation_query))
    observations = list(db.scalars(select(OccupancyObservation).where(
        OccupancyObservation.parking_lot_id.in_(ids), OccupancyObservation.observed_at >= start,
        OccupancyObservation.observed_at < end,
    ).order_by(OccupancyObservation.observed_at)))
    snapshots = list(db.scalars(select(OccupancySnapshot).where(
        OccupancySnapshot.parking_lot_id.in_(ids), OccupancySnapshot.observed_at >= start,
        OccupancySnapshot.observed_at < end,
    ).order_by(OccupancySnapshot.observed_at)))
    hourly: dict[str, dict[str, int]] = {}
    for event in events:
        if event.passage_confirmed_at is None:
            continue
        key = event.passage_confirmed_at.astimezone(UTC).strftime("%Y-%m-%d %H:00 UTC")
        bucket = hourly.setdefault(key, {"entries": 0, "exits": 0})
        if event.direction == "ENTRY":
            bucket["entries"] += 1
        elif event.direction == "EXIT":
            bucket["exits"] += 1
    hour_rows = [{"hour": key, **value} for key, value in sorted(hourly.items())]
    top_hours = sorted(hour_rows, key=lambda item: item["entries"] + item["exits"], reverse=True)[:3]
    utilization_percentages = [item.count * 100 / capacities[item.parking_lot_id]
                               for item in snapshots
                               if capacities.get(item.parking_lot_id, 0) > 0]
    return {
        "period": {"start": start, "end": end}, "filters": {"campus_id": campus_id, "parking_lot_id": parking_lot_id},
        "simulation_included": True, "source_note": "Events include source SIMULATOR; inspect source for real/mock provenance.",
        "events": {"entries": sum(x.direction == "ENTRY" for x in events),
                   "exits": sum(x.direction == "EXIT" for x in events),
                   "denied": sum(x.authorization_result == "DENY" for x in events),
                   "visitors": sum(x.user_id is None and x.direction == "ENTRY" and x.authorization_result == "ALLOW" for x in events),
                   "bicycle": sum(x.bicycle_id is not None for x in events)},
        "confirmed_movements": {
            "entries": sum(x.direction == "ENTRY" and x.passage_confirmed_at is not None for x in events),
            "exits": sum(x.direction == "EXIT" and x.passage_confirmed_at is not None for x in events),
        },
        "reservations": {"used": sum(x.status == "USED" for x in reservations),
                         "no_show": sum(x.status == "NO_SHOW" for x in reservations)},
        "by_hour_utc": hour_rows,
        "peak_hours_utc": top_hours,
        "utilization": {
            "snapshots_recorded": len(snapshots),
            "average_recorded_occupancy": round(sum(item.count for item in snapshots) / len(snapshots), 2) if snapshots else None,
            "maximum_recorded_occupancy": max((item.count for item in snapshots), default=None),
            "average_utilization_percent": round(sum(utilization_percentages) / len(utilization_percentages), 2) if utilization_percentages else None,
            "maximum_utilization_percent": round(max(utilization_percentages), 2) if utilization_percentages else None,
            "note": "Calculado únicamente desde observaciones y pasos confirmados persistidos; no se reconstruye historia anterior.",
        },
        "occupancy_observations": [{"parking_lot_id": x.parking_lot_id, "count": x.count,
                                    "source": x.source, "observed_at": x.observed_at}
                                   for x in observations],
        "occupancy_history": [{"parking_lot_id": x.parking_lot_id, "count": x.count,
                               "source": x.source, "observed_at": x.observed_at}
                              for x in snapshots],
    }
