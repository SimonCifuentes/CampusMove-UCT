"""Idempotent operational notification triggers."""

from datetime import timedelta

from sqlalchemy import exists, select, text
from sqlalchemy.orm import Session

from app.models import (
    GuardAssignment,
    ManagerAssignment,
    Notification,
    ParkingSession,
    Reservation,
    ReservationPolicy,
    Role,
    User,
    UserRole,
)
from app.security import utcnow
from app.services.live_events import record_live_event


def notify_user(db: Session, user_id: int, kind: str, title: str, message: str, key: str,
                *, parking_lot_id: int | None = None) -> None:
    existing = db.scalar(select(Notification.id).where(Notification.dedupe_key == key).limit(1))
    if existing is None:
        db.add(Notification(recipient_user_id=user_id, notification_type=kind, title=title,
                            message=message, dedupe_key=key))
        record_live_event(db, "notification.created", "notification_key", key,
                          user_id=user_id, parking_lot_id=parking_lot_id,
                          payload={"type": kind, "dedupe_key": key})


def notify_operations(db: Session, lot_id: int, kind: str, title: str, message: str,
                      key: str) -> None:
    admins = select(User.id).join(UserRole, UserRole.user_id == User.id).join(
        Role, Role.id == UserRole.role_id,
    ).where(Role.name == "ADMIN", User.is_active.is_(True))
    managers = select(ManagerAssignment.manager_user_id).where(
        ManagerAssignment.parking_lot_id == lot_id,
        ManagerAssignment.can_view_operations.is_(True),
    )
    guards = select(GuardAssignment.guard_user_id).where(GuardAssignment.parking_lot_id == lot_id)
    recipient_ids = set(db.scalars(admins).all()) | set(db.scalars(managers).all()) | set(db.scalars(guards).all())
    for recipient_id in recipient_ids:
        notify_user(db, recipient_id, kind, title, message,
                    f"{key}:user:{recipient_id}", parking_lot_id=lot_id)


def run_notification_maintenance(db: Session) -> dict[str, int]:
    """Notify soon reservations and expire stale ones under a PostgreSQL lock."""
    bind = db.get_bind()
    if bind.dialect.name == "postgresql" and not db.scalar(
        text("SELECT pg_try_advisory_xact_lock(7410202601)")
    ):
        return {"upcoming": 0, "expired": 0}
    now = utcnow()
    policy = db.get(ReservationPolicy, 1)
    grace_minutes = policy.arrival_grace_minutes if policy is not None else 15
    soon = list(db.scalars(select(Reservation).where(
        Reservation.status == "CONFIRMED", Reservation.starts_at > now,
        Reservation.starts_at <= now + timedelta(minutes=30),
    ).with_for_update(skip_locked=True).limit(500)))
    upcoming_count = 0
    for reservation in soon:
        key = f"reservation-upcoming:{reservation.id}"
        if db.scalar(select(Notification.id).where(Notification.dedupe_key == key).limit(1)) is not None:
            continue
        notify_user(db, reservation.user_id, "RESERVATION_UPCOMING", "Reserva próxima",
                    "Tu reserva comienza dentro de los próximos 30 minutos.",
                    key)
        upcoming_count += 1
    no_show_has_session = exists(select(ParkingSession.id).where(
        ParkingSession.reservation_id == Reservation.id,
    ))
    no_shows = list(db.scalars(select(Reservation).where(
        Reservation.status == "CONFIRMED",
        Reservation.starts_at <= now - timedelta(minutes=grace_minutes),
        ~no_show_has_session,
    ).with_for_update(skip_locked=True).limit(500)))
    for reservation in no_shows:
        reservation.status = "NO_SHOW"
        notify_user(db, reservation.user_id, "RESERVATION_NO_SHOW", "Reserva vencida por inasistencia",
                    f"No se registró tu ingreso dentro de los {grace_minutes} minutos de tolerancia. El cupo fue liberado.",
                    f"reservation-no-show:{reservation.id}", parking_lot_id=reservation.parking_lot_id)
        record_live_event(db, "reservation.no_show", "reservation", reservation.id,
                          parking_lot_id=reservation.parking_lot_id, user_id=reservation.user_id,
                          payload={"status": "NO_SHOW", "grace_minutes": grace_minutes})
    expired = list(db.scalars(select(Reservation).where(
        Reservation.status.in_(["PENDING", "CONFIRMED"]), Reservation.ends_at <= now,
    ).with_for_update(skip_locked=True).limit(500)))
    for reservation in expired:
        reservation.status = "EXPIRED"
        notify_user(db, reservation.user_id, "RESERVATION_EXPIRED", "Reserva vencida",
                    "El período de tu reserva finalizó.", f"reservation-expired:{reservation.id}")
        record_live_event(db, "reservation.expired", "reservation", reservation.id,
                          parking_lot_id=reservation.parking_lot_id, user_id=reservation.user_id,
                          payload={"status": "EXPIRED"})
    db.commit()
    return {"upcoming": upcoming_count, "no_show": len(no_shows), "expired": len(expired)}
