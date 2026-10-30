"""Initial schema. Business rules are implemented in later phases.

Every lot owns its access policy. Physical sessions are separate from reservations,
and unknown visitors may be recorded without a synthetic user or vehicle.
"""

from datetime import date, datetime, time
from uuid import uuid4

from sqlalchemy import (
    JSON,
    Boolean,
    CheckConstraint,
    Date,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    Time,
    UniqueConstraint,
    func,
    text,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db import Base


class TimestampMixin:
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False
    )


class Role(Base):
    __tablename__ = "roles"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    name: Mapped[str] = mapped_column(String(32), unique=True, nullable=False)


class User(TimestampMixin, Base):
    __tablename__ = "users"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    email: Mapped[str] = mapped_column(String(254), unique=True, nullable=False)
    password_hash: Mapped[str] = mapped_column(String(255), nullable=False)
    full_name: Mapped[str] = mapped_column(String(160), nullable=False)
    rut: Mapped[str | None] = mapped_column(String(12), unique=True)
    career: Mapped[str | None] = mapped_column(String(120))
    is_active: Mapped[bool] = mapped_column(Boolean, server_default=text("true"), nullable=False)
    roles: Mapped[list[Role]] = relationship(secondary="user_roles")


class UserRole(Base):
    __tablename__ = "user_roles"
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), primary_key=True)
    role_id: Mapped[int] = mapped_column(ForeignKey("roles.id", ondelete="RESTRICT"), primary_key=True)


class Campus(TimestampMixin, Base):
    __tablename__ = "campuses"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    name: Mapped[str] = mapped_column(String(120), unique=True, nullable=False)
    code: Mapped[str] = mapped_column(String(40), unique=True, nullable=False, default=lambda: f"AUTO-{uuid4().hex}")
    address: Mapped[str | None] = mapped_column(String(255))
    description: Mapped[str | None] = mapped_column(Text)
    is_active: Mapped[bool] = mapped_column(Boolean, server_default=text("true"), nullable=False)
    lots: Mapped[list["ParkingLot"]] = relationship(back_populates="campus")


class ParkingLot(TimestampMixin, Base):
    __tablename__ = "parking_lots"
    __table_args__ = (
        UniqueConstraint("campus_id", "name"),
        UniqueConstraint("campus_id", "code", name="uq_parking_lots_campus_code"),
        CheckConstraint("capacity > 0", name="positive_capacity"),
        CheckConstraint("reservable_capacity >= 0 AND reservable_capacity <= capacity", name="reservable_capacity"),
        CheckConstraint("kind IN ('PARKING', 'BICYCLE')", name="kind"),
        CheckConstraint("access_policy IN ('OPEN', 'REGISTERED', 'MIXED', 'GUARDED')", name="access_policy"),
        CheckConstraint("operational_status IN ('OPEN', 'CLOSED', 'MAINTENANCE')", name="operational_status"),
    )
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    campus_id: Mapped[int] = mapped_column(ForeignKey("campuses.id", ondelete="RESTRICT"), nullable=False)
    name: Mapped[str] = mapped_column(String(120), nullable=False)
    code: Mapped[str] = mapped_column(String(40), nullable=False, default=lambda: f"AUTO-{uuid4().hex}")
    description: Mapped[str | None] = mapped_column(Text)
    location: Mapped[str | None] = mapped_column(String(255))
    kind: Mapped[str] = mapped_column(String(16), nullable=False)
    capacity: Mapped[int] = mapped_column(Integer, nullable=False)
    reservable_capacity: Mapped[int] = mapped_column(Integer, server_default=text("0"), nullable=False)
    access_policy: Mapped[str] = mapped_column(String(16), nullable=False)
    reservations_enabled: Mapped[bool] = mapped_column(Boolean, server_default=text("false"), nullable=False)
    visitors_enabled: Mapped[bool] = mapped_column(Boolean, server_default=text("false"), nullable=False)
    operational_status: Mapped[str] = mapped_column(String(16), server_default=text("'OPEN'"), nullable=False)
    is_active: Mapped[bool] = mapped_column(Boolean, server_default=text("true"), nullable=False)
    opening_hours: Mapped[dict | None] = mapped_column(JSON)
    special_rules: Mapped[dict | None] = mapped_column(JSON)
    campus: Mapped[Campus] = relationship(back_populates="lots")
    access_points: Mapped[list["AccessPoint"]] = relationship(back_populates="lot")


class ReservationPolicy(TimestampMixin, Base):
    __tablename__ = "reservation_policies"
    __table_args__ = (
        CheckConstraint("id = 1", name="singleton"),
        CheckConstraint("max_future_reservations BETWEEN 1 AND 20", name="max_future_reservations"),
        CheckConstraint("arrival_grace_minutes BETWEEN 0 AND 15", name="arrival_grace_minutes"),
    )
    id: Mapped[int] = mapped_column(Integer, primary_key=True, default=1)
    max_future_reservations: Mapped[int] = mapped_column(Integer, server_default=text("2"), nullable=False)
    arrival_grace_minutes: Mapped[int] = mapped_column(Integer, server_default=text("15"), nullable=False)


class ParkingSpace(Base):
    __tablename__ = "parking_spaces"
    __table_args__ = (UniqueConstraint("parking_lot_id", "label"),)
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    parking_lot_id: Mapped[int] = mapped_column(ForeignKey("parking_lots.id", ondelete="CASCADE"), nullable=False)
    label: Mapped[str] = mapped_column(String(40), nullable=False)
    is_active: Mapped[bool] = mapped_column(Boolean, server_default=text("true"), nullable=False)


class AccessPoint(TimestampMixin, Base):
    __tablename__ = "access_points"
    __table_args__ = (
        UniqueConstraint("parking_lot_id", "name"),
        UniqueConstraint("parking_lot_id", "code", name="uq_access_points_lot_code"),
        CheckConstraint("direction IN ('ENTRY', 'EXIT', 'BIDIRECTIONAL')", name="direction"),
        CheckConstraint("operational_status IN ('ACTIVE', 'INACTIVE', 'MAINTENANCE')", name="operational_status"),
        CheckConstraint("barrier_mode IN ('NORMAL', 'NORMALLY_OPEN')", name="barrier_mode"),
        CheckConstraint("barrier_state IN ('CLOSED', 'OPENING', 'OPEN', 'CLOSING', 'ERROR')", name="barrier_state"),
    )
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    parking_lot_id: Mapped[int] = mapped_column(ForeignKey("parking_lots.id", ondelete="CASCADE"), nullable=False)
    name: Mapped[str] = mapped_column(String(120), nullable=False)
    code: Mapped[str] = mapped_column(String(40), nullable=False, default=lambda: f"AUTO-{uuid4().hex}")
    direction: Mapped[str] = mapped_column(String(16), nullable=False)
    device_reference: Mapped[str | None] = mapped_column(String(160))
    integration_config: Mapped[dict | None] = mapped_column(JSON)
    operational_status: Mapped[str] = mapped_column(String(16), server_default=text("'ACTIVE'"), nullable=False)
    barrier_mode: Mapped[str] = mapped_column(String(20), server_default=text("'NORMAL'"), nullable=False)
    barrier_state: Mapped[str] = mapped_column(String(16), server_default=text("'CLOSED'"), nullable=False)
    is_active: Mapped[bool] = mapped_column(Boolean, server_default=text("true"), nullable=False)
    lot: Mapped[ParkingLot] = relationship(back_populates="access_points")


class ParkingSchedule(Base):
    __tablename__ = "parking_schedules"
    __table_args__ = (
        UniqueConstraint("parking_lot_id", "day_of_week", "opens_at"),
        CheckConstraint("day_of_week BETWEEN 0 AND 6", name="day_of_week"),
    )
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    parking_lot_id: Mapped[int] = mapped_column(ForeignKey("parking_lots.id", ondelete="CASCADE"), nullable=False)
    day_of_week: Mapped[int] = mapped_column(Integer, nullable=False)
    opens_at: Mapped[time] = mapped_column(Time, nullable=False)
    closes_at: Mapped[time] = mapped_column(Time, nullable=False)
    spans_next_day: Mapped[bool] = mapped_column(Boolean, nullable=False)


class ScheduleException(Base):
    __tablename__ = "schedule_exceptions"
    __table_args__ = (UniqueConstraint("parking_lot_id", "date"),)
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    parking_lot_id: Mapped[int] = mapped_column(ForeignKey("parking_lots.id", ondelete="CASCADE"), nullable=False)
    date: Mapped[date] = mapped_column(Date, nullable=False)
    is_closed: Mapped[bool] = mapped_column(Boolean, nullable=False)
    opens_at: Mapped[time | None] = mapped_column(Time)
    closes_at: Mapped[time | None] = mapped_column(Time)
    spans_next_day: Mapped[bool] = mapped_column(Boolean, server_default=text("false"), nullable=False)
    reason: Mapped[str | None] = mapped_column(String(255))


class OccupancyObservation(Base):
    __tablename__ = "occupancy_observations"
    __table_args__ = (
        CheckConstraint("count >= 0", name="nonnegative_count"),
        Index("ix_occupancy_observations_lot_time", "parking_lot_id", "observed_at"),
    )
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    parking_lot_id: Mapped[int] = mapped_column(ForeignKey("parking_lots.id", ondelete="CASCADE"), nullable=False)
    count: Mapped[int] = mapped_column(Integer, nullable=False)
    source: Mapped[str] = mapped_column(String(80), nullable=False)
    observed_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)


class OccupancySnapshot(Base):
    """Point-in-time count derived from persisted passage/session transitions."""
    __tablename__ = "occupancy_snapshots"
    __table_args__ = (
        CheckConstraint("count >= 0", name="nonnegative_count"),
        Index("ix_occupancy_snapshots_lot_time", "parking_lot_id", "observed_at"),
    )
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    parking_lot_id: Mapped[int] = mapped_column(ForeignKey("parking_lots.id", ondelete="CASCADE"), nullable=False)
    count: Mapped[int] = mapped_column(Integer, nullable=False)
    source: Mapped[str] = mapped_column(String(40), nullable=False)
    access_event_id: Mapped[int | None] = mapped_column(ForeignKey("access_events.id", ondelete="SET NULL"), unique=True)
    observed_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)


class RealtimeEvent(Base):
    """Durable, scoped domain event consumed by reconnectable SSE clients."""
    __tablename__ = "realtime_events"
    __table_args__ = (
        UniqueConstraint("source_type", "source_id", "event_type", name="uq_realtime_source_event"),
        Index("ix_realtime_events_lot_id", "parking_lot_id", "id"),
    )
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    event_type: Mapped[str] = mapped_column(String(48), nullable=False)
    parking_lot_id: Mapped[int | None] = mapped_column(ForeignKey("parking_lots.id", ondelete="CASCADE"))
    user_id: Mapped[int | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))
    source_type: Mapped[str] = mapped_column(String(48), nullable=False)
    source_id: Mapped[str] = mapped_column(String(100), nullable=False)
    payload: Mapped[dict] = mapped_column(JSON, nullable=False, server_default=text("'{}'"))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)


class Vehicle(TimestampMixin, Base):
    __tablename__ = "vehicles"
    __table_args__ = (
        CheckConstraint("vehicle_type IN ('CAR', 'MOTORCYCLE')", name="vehicle_type"),
    )
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="RESTRICT"), nullable=False, index=True)
    plate: Mapped[str] = mapped_column(String(20), unique=True, nullable=False)
    vehicle_type: Mapped[str] = mapped_column(String(16), server_default=text("'CAR'"), nullable=False)
    brand: Mapped[str | None] = mapped_column(String(80))
    model: Mapped[str | None] = mapped_column(String(80))
    color: Mapped[str | None] = mapped_column(String(40))
    description: Mapped[str | None] = mapped_column(String(160))
    is_active: Mapped[bool] = mapped_column(Boolean, server_default=text("true"), nullable=False)


class Bicycle(TimestampMixin, Base):
    __tablename__ = "bicycles"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    user_id: Mapped[int | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"), index=True)
    identifier: Mapped[str] = mapped_column(String(80), unique=True, nullable=False)
    brand: Mapped[str | None] = mapped_column(String(80))
    model: Mapped[str | None] = mapped_column(String(80))
    color: Mapped[str | None] = mapped_column(String(40))
    serial_number: Mapped[str | None] = mapped_column(String(80), unique=True)
    description: Mapped[str | None] = mapped_column(String(160))
    is_active: Mapped[bool] = mapped_column(Boolean, server_default=text("true"), nullable=False)


class BicycleQrCredential(Base):
    """Opaque QR credential. The secret is never stored, only its SHA-256 digest."""
    __tablename__ = "bicycle_qr_credentials"
    __table_args__ = (
        Index("ix_bicycle_qr_credentials_active", "bicycle_id", "revoked_at", "expires_at"),
        CheckConstraint("(simulator_run_key IS NULL) OR (simulator_actor_id IS NOT NULL)", name="sim_actor_pair"),
    )
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    public_id: Mapped[str] = mapped_column(String(36), unique=True, nullable=False)
    user_id: Mapped[int | None] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    bicycle_id: Mapped[int | None] = mapped_column(ForeignKey("bicycles.id", ondelete="CASCADE"), index=True)
    secret_hash: Mapped[str] = mapped_column(String(64), unique=True, nullable=False)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    revoked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    simulator_run_key: Mapped[str | None] = mapped_column(String(36))
    simulator_actor_id: Mapped[int | None] = mapped_column(Integer)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)


class Notification(Base):
    __tablename__ = "notifications"
    __table_args__ = (
        UniqueConstraint("dedupe_key", name="uq_notifications_dedupe_key"),
        Index("ix_notifications_recipient_created", "recipient_user_id", "created_at"),
    )
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    recipient_user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), nullable=False)
    notification_type: Mapped[str] = mapped_column(String(48), nullable=False)
    title: Mapped[str] = mapped_column(String(160), nullable=False)
    message: Mapped[str] = mapped_column(String(500), nullable=False)
    dedupe_key: Mapped[str] = mapped_column(String(180), nullable=False)
    read_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)


class Reservation(TimestampMixin, Base):
    __tablename__ = "reservations"
    __table_args__ = (
        CheckConstraint("ends_at > starts_at", name="valid_interval"),
        CheckConstraint("status IN ('PENDING', 'CONFIRMED', 'CANCELLED', 'USED', 'EXPIRED', 'NO_SHOW')", name="status"),
        CheckConstraint("(vehicle_id IS NULL) OR (bicycle_id IS NULL)", name="one_asset"),
        Index("ix_reservations_lot_interval", "parking_lot_id", "starts_at", "ends_at"),
    )
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    parking_lot_id: Mapped[int] = mapped_column(ForeignKey("parking_lots.id", ondelete="RESTRICT"), nullable=False)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="RESTRICT"), nullable=False, index=True)
    vehicle_id: Mapped[int | None] = mapped_column(ForeignKey("vehicles.id", ondelete="RESTRICT"))
    bicycle_id: Mapped[int | None] = mapped_column(ForeignKey("bicycles.id", ondelete="RESTRICT"))
    starts_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    ends_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    status: Mapped[str] = mapped_column(String(16), server_default=text("'PENDING'"), nullable=False)
    cancelled_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class ParkingSession(Base):
    __tablename__ = "parking_sessions"
    __table_args__ = (
        CheckConstraint("exited_at IS NULL OR exited_at >= entered_at", name="valid_exit"),
        CheckConstraint("(vehicle_id IS NULL) OR (bicycle_id IS NULL)", name="one_asset"),
        CheckConstraint("identity_type IN ('REGISTERED', 'VISITOR', 'UNREGISTERED')", name="identity_type"),
        CheckConstraint("entry_source IN ('MANUAL', 'MOCK', 'SIMULATOR', 'HIKCENTRAL')", name="entry_source"),
        Index("ix_parking_sessions_lot_exit", "parking_lot_id", "exited_at"),
        Index(
            "uq_active_plate",
            "normalized_plate",
            unique=True,
            postgresql_where=text("exited_at IS NULL AND normalized_plate IS NOT NULL"),
            sqlite_where=text("exited_at IS NULL AND normalized_plate IS NOT NULL"),
        ),
        Index(
            "uq_active_bicycle",
            "bicycle_id",
            unique=True,
            postgresql_where=text("exited_at IS NULL AND bicycle_id IS NOT NULL"),
            sqlite_where=text("exited_at IS NULL AND bicycle_id IS NOT NULL"),
        ),
    )
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    parking_lot_id: Mapped[int] = mapped_column(ForeignKey("parking_lots.id", ondelete="RESTRICT"), nullable=False)
    reservation_id: Mapped[int | None] = mapped_column(ForeignKey("reservations.id", ondelete="SET NULL"), index=True)
    user_id: Mapped[int | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"), index=True)
    vehicle_id: Mapped[int | None] = mapped_column(ForeignKey("vehicles.id", ondelete="SET NULL"))
    bicycle_id: Mapped[int | None] = mapped_column(ForeignKey("bicycles.id", ondelete="SET NULL"))
    observed_plate: Mapped[str | None] = mapped_column(String(32))
    normalized_plate: Mapped[str | None] = mapped_column(String(20))
    identity_type: Mapped[str] = mapped_column(String(16), nullable=False)
    entry_source: Mapped[str] = mapped_column(String(16), nullable=False)
    authorization_result: Mapped[str] = mapped_column(String(32), nullable=False)
    entry_access_point_id: Mapped[int | None] = mapped_column(ForeignKey("access_points.id", ondelete="SET NULL"))
    exit_access_point_id: Mapped[int | None] = mapped_column(ForeignKey("access_points.id", ondelete="SET NULL"))
    entered_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    exited_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class AccessPermission(TimestampMixin, Base):
    __tablename__ = "access_permissions"
    __table_args__ = (
        CheckConstraint("ends_at > starts_at", name="valid_interval"),
        CheckConstraint("user_id IS NOT NULL OR normalized_plate IS NOT NULL", name="subject"),
        Index("ix_access_permissions_lot_interval", "parking_lot_id", "starts_at", "ends_at"),
    )
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    parking_lot_id: Mapped[int] = mapped_column(ForeignKey("parking_lots.id", ondelete="CASCADE"), nullable=False)
    user_id: Mapped[int | None] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"))
    normalized_plate: Mapped[str | None] = mapped_column(String(20))
    starts_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    ends_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    reason: Mapped[str] = mapped_column(String(255), nullable=False)
    granted_by_user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="RESTRICT"), nullable=False)
    revoked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class GuardApproval(Base):
    __tablename__ = "guard_approvals"
    __table_args__ = (CheckConstraint("result IN ('APPROVED', 'DENIED')", name="result"),)
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    parking_lot_id: Mapped[int] = mapped_column(ForeignKey("parking_lots.id", ondelete="RESTRICT"), nullable=False)
    guard_user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="RESTRICT"), nullable=False)
    normalized_plate: Mapped[str | None] = mapped_column(String(20))
    result: Mapped[str] = mapped_column(String(8), nullable=False)
    reason: Mapped[str] = mapped_column(Text, nullable=False)
    decided_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)


class AccessEvent(Base):
    __tablename__ = "access_events"
    __table_args__ = (
        UniqueConstraint("source", "external_event_id"),
        CheckConstraint("direction IN ('ENTRY', 'EXIT', 'UNKNOWN')", name="direction"),
        Index("ix_access_events_lot_observed", "parking_lot_id", "observed_at"),
    )
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    parking_lot_id: Mapped[int] = mapped_column(ForeignKey("parking_lots.id", ondelete="RESTRICT"), nullable=False)
    access_point_id: Mapped[int | None] = mapped_column(ForeignKey("access_points.id", ondelete="SET NULL"))
    parking_session_id: Mapped[int | None] = mapped_column(ForeignKey("parking_sessions.id", ondelete="SET NULL"))
    guard_approval_id: Mapped[int | None] = mapped_column(ForeignKey("guard_approvals.id", ondelete="SET NULL"))
    source: Mapped[str] = mapped_column(String(32), nullable=False)
    external_event_id: Mapped[str | None] = mapped_column(String(160))
    direction: Mapped[str] = mapped_column(String(8), nullable=False)
    observed_plate: Mapped[str | None] = mapped_column(String(32))
    normalized_plate: Mapped[str | None] = mapped_column(String(20))
    reading_status: Mapped[str | None] = mapped_column(String(20))
    confidence: Mapped[int | None] = mapped_column(Integer)
    decision_reason: Mapped[str | None] = mapped_column(String(80))
    command_status: Mapped[str | None] = mapped_column(String(20))
    passage_confirmed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    confirmation_expires_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    vehicle_id: Mapped[int | None] = mapped_column(ForeignKey("vehicles.id", ondelete="SET NULL"))
    bicycle_id: Mapped[int | None] = mapped_column(ForeignKey("bicycles.id", ondelete="SET NULL"))
    user_id: Mapped[int | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))
    reservation_id: Mapped[int | None] = mapped_column(ForeignKey("reservations.id", ondelete="SET NULL"))
    observed_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    authorization_result: Mapped[str | None] = mapped_column(String(32))
    raw_payload: Mapped[dict | None] = mapped_column(JSON)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)


class BarrierCommand(Base):
    __tablename__ = "barrier_commands"
    __table_args__ = (CheckConstraint("action IN ('OPEN', 'CLOSE')", name="action"),)
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    access_event_id: Mapped[int] = mapped_column(ForeignKey("access_events.id", ondelete="RESTRICT"), nullable=False, index=True)
    access_point_id: Mapped[int] = mapped_column(ForeignKey("access_points.id", ondelete="RESTRICT"), nullable=False)
    action: Mapped[str] = mapped_column(String(8), nullable=False)
    status: Mapped[str] = mapped_column(String(20), nullable=False)
    requested_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)
    completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class Incident(TimestampMixin, Base):
    __tablename__ = "incidents"
    __table_args__ = (CheckConstraint("status IN ('OPEN', 'RESOLVED')", name="status"),)
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    parking_lot_id: Mapped[int] = mapped_column(ForeignKey("parking_lots.id", ondelete="RESTRICT"), nullable=False)
    reported_by_user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="RESTRICT"), nullable=False)
    parking_session_id: Mapped[int | None] = mapped_column(ForeignKey("parking_sessions.id", ondelete="SET NULL"))
    description: Mapped[str] = mapped_column(Text, nullable=False)
    status: Mapped[str] = mapped_column(String(16), server_default=text("'OPEN'"), nullable=False)
    resolved_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class IntegrationEvent(Base):
    __tablename__ = "integration_events"
    __table_args__ = (UniqueConstraint("provider", "external_event_id"),)
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    provider: Mapped[str] = mapped_column(String(32), nullable=False)
    external_event_id: Mapped[str | None] = mapped_column(String(160))
    access_event_id: Mapped[int | None] = mapped_column(ForeignKey("access_events.id", ondelete="SET NULL"))
    payload: Mapped[dict] = mapped_column(JSON, nullable=False)
    processing_status: Mapped[str] = mapped_column(String(24), nullable=False)
    error_message: Mapped[str | None] = mapped_column(Text)
    received_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)
    processed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class AuditLog(Base):
    __tablename__ = "audit_logs"
    __table_args__ = (Index("ix_audit_logs_actor_time", "actor_user_id", "created_at"),)
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    actor_user_id: Mapped[int | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))
    action: Mapped[str] = mapped_column(String(100), nullable=False)
    resource_type: Mapped[str] = mapped_column(String(60), nullable=False)
    resource_id: Mapped[str | None] = mapped_column(String(80))
    details: Mapped[dict | None] = mapped_column(JSON)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)


class AuthToken(Base):
    __tablename__ = "auth_tokens"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True)
    jti_hash: Mapped[str] = mapped_column(String(64), unique=True, nullable=False)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    revoked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)


class LoginThrottle(Base):
    __tablename__ = "login_throttles"
    key_hash: Mapped[str] = mapped_column(String(64), primary_key=True)
    failures: Mapped[int] = mapped_column(Integer, server_default=text("0"), nullable=False)
    first_failed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    locked_until: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class GuardAssignment(Base):
    __tablename__ = "guard_assignments"
    __table_args__ = (UniqueConstraint("guard_user_id", "parking_lot_id"),)
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    guard_user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), nullable=False)
    parking_lot_id: Mapped[int] = mapped_column(ForeignKey("parking_lots.id", ondelete="CASCADE"), nullable=False)
    can_approve_exceptions: Mapped[bool] = mapped_column(Boolean, server_default=text("false"), nullable=False)


class ManagerAssignment(Base):
    __tablename__ = "manager_assignments"
    __table_args__ = (
        UniqueConstraint("manager_user_id", "parking_lot_id", name="uq_manager_assignments_manager_lot"),
        Index("ix_manager_assignments_manager", "manager_user_id"),
    )
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    manager_user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), nullable=False)
    parking_lot_id: Mapped[int] = mapped_column(ForeignKey("parking_lots.id", ondelete="CASCADE"), nullable=False)
    can_view_operations: Mapped[bool] = mapped_column(Boolean, server_default=text("false"), nullable=False)
    can_manage_schedule: Mapped[bool] = mapped_column(Boolean, server_default=text("false"), nullable=False)
    can_manage_closures: Mapped[bool] = mapped_column(Boolean, server_default=text("false"), nullable=False)
    can_manage_capacity: Mapped[bool] = mapped_column(Boolean, server_default=text("false"), nullable=False)
    can_view_reports: Mapped[bool] = mapped_column(Boolean, server_default=text("false"), nullable=False)
    can_review_incidents: Mapped[bool] = mapped_column(Boolean, server_default=text("false"), nullable=False)
    can_adjust_occupancy: Mapped[bool] = mapped_column(Boolean, server_default=text("false"), nullable=False)


class SimulationRun(Base):
    """Durable control plane for the autonomous mock world."""
    __tablename__ = "simulation_runs"
    __table_args__ = (
        CheckConstraint("status IN ('RUNNING', 'PAUSED', 'STOPPED', 'COMPLETED', 'ERROR')", name="status"),
        CheckConstraint("speed_percent BETWEEN 25 AND 1000", name="speed_percent"),
        CheckConstraint("intensity BETWEEN 1 AND 20", name="intensity"),
        Index("ix_simulation_runs_status_tick", "status", "next_tick_at"),
    )
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    run_key: Mapped[str] = mapped_column(String(36), unique=True, nullable=False)
    owner_user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="RESTRICT"), nullable=False)
    scenario: Mapped[str] = mapped_column(String(32), nullable=False)
    seed: Mapped[int] = mapped_column(Integer, nullable=False)
    status: Mapped[str] = mapped_column(String(16), nullable=False, server_default=text("'RUNNING'"))
    speed_percent: Mapped[int] = mapped_column(Integer, nullable=False, server_default=text("100"))
    intensity: Mapped[int] = mapped_column(Integer, nullable=False, server_default=text("3"))
    settings: Mapped[dict] = mapped_column(JSON, nullable=False, server_default=text("'{}'"))
    next_ordinal: Mapped[int] = mapped_column(Integer, nullable=False, server_default=text("1"))
    max_movements: Mapped[int] = mapped_column(Integer, nullable=False, server_default=text("50"))
    tick_count: Mapped[int] = mapped_column(Integer, nullable=False, server_default=text("0"))
    started_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)
    paused_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    stopped_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    next_tick_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)
    next_spawn_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)


class SimulationActor(Base):
    """Virtual entity state, deliberately independent from recorded occupancy."""
    __tablename__ = "simulation_actors"
    __table_args__ = (
        CheckConstraint("actor_type IN ('VEHICLE', 'BICYCLE')", name="actor_type"),
        CheckConstraint("world_state IN ('QUEUED', 'ENTRY_PENDING', 'INSIDE', 'EXIT_PENDING', 'OUTSIDE', 'DENIED', 'ERROR')", name="world_state"),
        UniqueConstraint("run_id", "ordinal", name="uq_simulation_actors_run_ordinal"),
        Index("ix_simulation_actors_due", "run_id", "world_state", "next_action_at"),
    )
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    run_id: Mapped[int] = mapped_column(ForeignKey("simulation_runs.id", ondelete="CASCADE"), nullable=False)
    ordinal: Mapped[int] = mapped_column(Integer, nullable=False)
    parking_lot_id: Mapped[int] = mapped_column(ForeignKey("parking_lots.id", ondelete="RESTRICT"), nullable=False)
    actor_type: Mapped[str] = mapped_column(String(16), nullable=False, server_default=text("'VEHICLE'"))
    plate: Mapped[str | None] = mapped_column(String(32))
    bicycle_identifier: Mapped[str | None] = mapped_column(String(80))
    bicycle_id: Mapped[int | None] = mapped_column(ForeignKey("bicycles.id", ondelete="SET NULL"))
    bicycle_credential_id: Mapped[int | None] = mapped_column(ForeignKey("bicycle_qr_credentials.id", ondelete="SET NULL", name="fk_sim_actors_bicycle_qr_id"))
    user_id: Mapped[int | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))
    vehicle_id: Mapped[int | None] = mapped_column(ForeignKey("vehicles.id", ondelete="SET NULL"))
    reservation_id: Mapped[int | None] = mapped_column(ForeignKey("reservations.id", ondelete="SET NULL"))
    world_state: Mapped[str] = mapped_column(String(20), nullable=False, server_default=text("'QUEUED'"))
    next_action_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    planned_departure_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    world_exited_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    last_access_event_id: Mapped[int | None] = mapped_column(ForeignKey("access_events.id", ondelete="SET NULL"))
    last_error: Mapped[str | None] = mapped_column(String(160))
