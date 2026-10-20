import os
from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import create_engine, event, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

os.environ.setdefault("DATABASE_URL", "sqlite://")

from app.db import Base
from app.main import app, health
from app.models import Campus, ParkingLot, ParkingSession


@pytest.fixture
def db():
    engine = create_engine("sqlite://")

    @event.listens_for(engine, "connect")
    def enable_foreign_keys(connection, _record):
        connection.execute("PRAGMA foreign_keys=ON")

    Base.metadata.create_all(engine)
    with Session(engine) as session:
        yield session
    engine.dispose()


def test_health_and_documentation():
    assert health() == {"status": "ok"}
    schema = app.openapi()
    assert "/api/v1/health" in schema["paths"]


def test_lots_can_have_different_policies(db):
    campus = Campus(name="San Francisco")
    db.add(campus)
    db.flush()
    db.add_all(
        [
            ParkingLot(campus_id=campus.id, name="Abierto", kind="PARKING", capacity=20, access_policy="OPEN"),
            ParkingLot(campus_id=campus.id, name="Restringido", kind="PARKING", capacity=10, access_policy="REGISTERED"),
            ParkingLot(campus_id=campus.id, name="Bicicletero", kind="BICYCLE", capacity=15, access_policy="GUARDED"),
        ]
    )
    db.commit()
    assert set(db.scalars(select(ParkingLot.access_policy))) == {"OPEN", "REGISTERED", "GUARDED"}


def test_unregistered_visitor_and_active_plate_constraint(db):
    campus = Campus(name="Campus Norte")
    db.add(campus)
    db.flush()
    lot = ParkingLot(campus_id=campus.id, name="Mixto", kind="PARKING", capacity=10, access_policy="MIXED", visitors_enabled=True)
    db.add(lot)
    db.flush()
    now = datetime.now(UTC)
    visitor = ParkingSession(
        parking_lot_id=lot.id, user_id=None, vehicle_id=None,
        observed_plate="AB-CD-12", normalized_plate="ABCD12",
        identity_type="VISITOR", entry_source="MANUAL",
        authorization_result="ALLOWED", entered_at=now,
    )
    db.add(visitor)
    db.commit()
    assert visitor.user_id is None and visitor.vehicle_id is None
    db.add(ParkingSession(
        parking_lot_id=lot.id, normalized_plate="ABCD12", identity_type="UNREGISTERED",
        entry_source="MANUAL", authorization_result="ALLOWED", entered_at=now + timedelta(minutes=1),
    ))
    with pytest.raises(IntegrityError):
        db.commit()


def test_lot_capacity_constraint(db):
    campus = Campus(name="Campus Sur")
    db.add(campus)
    db.flush()
    db.add(ParkingLot(
        campus_id=campus.id, name="Inválido", kind="PARKING", capacity=5,
        reservable_capacity=6, access_policy="OPEN",
    ))
    with pytest.raises(IntegrityError):
        db.commit()
