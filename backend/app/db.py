from sqlalchemy import MetaData, create_engine, event
from sqlalchemy.orm import DeclarativeBase, Session, sessionmaker

from app.config import settings

NAMING_CONVENTION = {
    "ix": "ix_%(column_0_label)s",
    "uq": "uq_%(table_name)s_%(column_0_name)s",
    "ck": "ck_%(table_name)s_%(constraint_name)s",
    "fk": "fk_%(table_name)s_%(column_0_name)s_%(referred_table_name)s",
    "pk": "pk_%(table_name)s",
}


class Base(DeclarativeBase):
    metadata = MetaData(naming_convention=NAMING_CONVENTION)


engine = create_engine(settings.database_url, pool_pre_ping=True)
SessionLocal = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)


@event.listens_for(Session, "before_flush")
def persist_notification_live_events(session: Session, _flush_context, _instances) -> None:
    """Mirror every persisted notification into the durable SSE cursor."""
    from app.models import Notification, RealtimeEvent

    pending_events = {
        (row.source_type, row.source_id, row.event_type)
        for row in session.new if isinstance(row, RealtimeEvent)
    }
    for notification in (row for row in session.new if isinstance(row, Notification)):
        key = ("notification_key", notification.dedupe_key, "notification.created")
        if key not in pending_events:
            session.add(RealtimeEvent(
                event_type="notification.created", source_type=key[0], source_id=key[1],
                user_id=notification.recipient_user_id,
                payload={"type": notification.notification_type,
                         "dedupe_key": notification.dedupe_key},
            ))
            pending_events.add(key)
