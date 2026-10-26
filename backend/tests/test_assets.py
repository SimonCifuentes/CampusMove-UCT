import asyncio
import os
from datetime import UTC, datetime, timedelta

import httpx
import pytest
from sqlalchemy import create_engine, event, select
from sqlalchemy.orm import sessionmaker

os.environ.setdefault("DATABASE_URL", "sqlite://")
os.environ.setdefault("AUTH_SECRET_KEY", "test-only-secret-of-at-least-thirty-two-characters")

from app.db import Base
from app.integrations.hikvision import HikCentralAdapter, MockHikvisionAdapter
from app.main import app
from app.models import (
    AccessPermission,
    AuditLog,
    Bicycle,
    Campus,
    GuardAssignment,
    ParkingLot,
    ParkingSession,
    Reservation,
    Role,
    User,
    Vehicle,
)
from app.security import get_db, hash_password, issue_token
from app.services.asset_registry import (
    check_vehicle_for_reservation,
    classify_plate,
    normalize_plate,
)


@pytest.fixture
def asset_api(tmp_path):
    engine = create_engine(f"sqlite:///{tmp_path / 'assets.sqlite3'}", connect_args={"check_same_thread": False})

    @event.listens_for(engine, "connect")
    def foreign_keys(connection, _record):
        connection.execute("PRAGMA foreign_keys=ON")

    Base.metadata.create_all(engine)
    factory = sessionmaker(bind=engine, expire_on_commit=False)
    tokens = {}
    with factory() as db:
        for name in ("USER", "GUARD", "MANAGER", "ADMIN"):
            role = Role(name=name)
            db.add(role)
            db.flush()
            user = User(email=f"{name.lower()}@uct.cl", full_name=name,
                        password_hash=hash_password("test-password-123"), roles=[role])
            db.add(user)
            db.flush()
            tokens[name], _ = issue_token(db, user)
        second = User(email="second@uct.cl", full_name="Second",
                      password_hash=hash_password("test-password-123"),
                      roles=[db.scalar(select(Role).where(Role.name == "USER"))])
        db.add(second)
        db.flush()
        tokens["SECOND"], _ = issue_token(db, second)
        db.commit()

    def override_db():
        with factory() as db:
            yield db

    app.dependency_overrides[get_db] = override_db

    def request(method, path, *, role="USER", json=None):
        async def send():
            async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as client:
                headers = {"Authorization": f"Bearer {tokens[role]}"} if role else {}
                return await client.request(method, path, json=json, headers=headers)

        return asyncio.run(send())

    yield request, factory
    app.dependency_overrides.clear()
    engine.dispose()


def test_vehicle_crud_normalization_duplicate_and_owner(asset_api):
    request, _ = asset_api
    result = request("POST", "/api/v1/vehicles", json={
        "plate": "ab-cd.12", "vehicle_type": "CAR", "brand": "Toyota", "color": "Rojo",
    })
    assert result.status_code == 201, result.text
    vehicle_id = result.json()["id"]
    assert result.json()["plate"] == "ABCD12"
    assert request("POST", "/api/v1/vehicles", role="SECOND", json={"plate": "ABCD12"}).status_code == 409
    assert request("POST", "/api/v1/vehicles", json={"plate": "NOT-A-PLATE"}).status_code == 422
    motorcycle = request("POST", "/api/v1/vehicles", json={"plate": "AB-123", "vehicle_type": "MOTORCYCLE"})
    assert motorcycle.status_code == 201 and motorcycle.json()["plate"] == "AB123"
    assert request("POST", "/api/v1/vehicles", json={
        "plate": "ABC-12", "vehicle_type": "MOTORCYCLE",
    }).status_code == 201
    assert request("GET", f"/api/v1/vehicles/{vehicle_id}").status_code == 200
    assert request("GET", f"/api/v1/vehicles/{vehicle_id}", role="SECOND").status_code == 404
    assert request("PATCH", f"/api/v1/vehicles/{vehicle_id}", role="SECOND", json={"color": "Azul"}).status_code == 404
    assert request("PATCH", f"/api/v1/vehicles/{vehicle_id}", json={"user_id": 2}).status_code == 422
    assert request("PATCH", f"/api/v1/vehicles/{vehicle_id}", json={"plate": "invalid"}).status_code == 422
    changed = request("PATCH", f"/api/v1/vehicles/{vehicle_id}", json={"plate": "AA-1234", "color": "Azul"})
    assert changed.status_code == 200 and changed.json()["plate"] == "AA1234"
    assert request("DELETE", f"/api/v1/vehicles/{vehicle_id}").status_code == 204
    assert request("GET", f"/api/v1/vehicles/{vehicle_id}").json()["is_active"] is False


def test_hikcentral_admin_status_is_read_only_and_never_networks_without_auth(asset_api):
    request, _ = asset_api
    original = app.state.hikvision_adapter
    app.state.hikvision_adapter = HikCentralAdapter()
    try:
        status = request("GET", "/api/v1/integrations/hikcentral/status", role="ADMIN")
        assert status.status_code == 200
        assert status.json()["mode"] == "hikcentral-read-only"
        assert status.json()["read_configured"] is False
        assert status.json()["physical_barrier_control"] is False
        assert request("GET", "/api/v1/integrations/hikcentral/status", role="USER").status_code == 403
        response = request("GET", "/api/v1/integrations/hikcentral/parking-lots", role="ADMIN")
        assert response.status_code == 503
        assert response.json()["detail"] == "HikCentral read-only configuration is incomplete"
    finally:
        app.state.hikvision_adapter = original if isinstance(original, MockHikvisionAdapter) else MockHikvisionAdapter()


def test_bicycle_details_serial_uniqueness_and_soft_delete(asset_api):
    request, factory = asset_api
    first = request("POST", "/api/v1/bicycles", json={
        "identifier": " bike-1 ", "serial_number": " serie-1 ", "brand": "Oxford", "color": "Negro",
    })
    assert first.status_code == 201, first.text
    bike_id = first.json()["id"]
    assert first.json()["identifier"] == "BIKE-1" and first.json()["serial_number"] == "SERIE-1"
    assert request("POST", "/api/v1/bicycles", role="SECOND", json={"identifier": "bike-1"}).status_code == 409
    assert request("POST", "/api/v1/bicycles", role="SECOND", json={
        "identifier": "bike-2", "serial_number": "serie-1",
    }).status_code == 409
    assert request("GET", f"/api/v1/bicycles/{bike_id}", role="SECOND").status_code == 404
    assert request("PATCH", f"/api/v1/bicycles/{bike_id}", json={"user_id": 2}).status_code == 422
    assert request("PATCH", f"/api/v1/bicycles/{bike_id}", json={"model": "City"}).json()["model"] == "City"
    assert request("DELETE", f"/api/v1/bicycles/{bike_id}").status_code == 204
    with factory() as db:
        assert db.get(Bicycle, bike_id).is_active is False


def test_plate_classification_and_visitor_without_asset(asset_api):
    request, factory = asset_api
    assert normalize_plate("ab cd 12") == "ABCD12"
    with pytest.raises(ValueError):
        normalize_plate("not a plate")
    vehicle = request("POST", "/api/v1/vehicles", json={"plate": "ABCD12"})
    vehicle_id = vehicle.json()["id"]
    with factory() as db:
        assert classify_plate(db, "ab-cd-12").status == "REGISTERED"
        assert classify_plate(db, "ZZ-YY-99").status == "UNKNOWN"
        assert classify_plate(db, "???").status == "INVALID"
    request("DELETE", f"/api/v1/vehicles/{vehicle_id}")
    with factory() as db:
        assert classify_plate(db, "ABCD12").status == "INACTIVE"
        campus = Campus(name="Visitor Campus")
        db.add(campus)
        db.flush()
        lot = ParkingLot(campus_id=campus.id, name="Visitor Lot", kind="PARKING", capacity=5,
                         access_policy="MIXED", visitors_enabled=True)
        db.add(lot)
        db.flush()
        db.add(ParkingSession(parking_lot_id=lot.id, user_id=None, vehicle_id=None,
                              observed_plate="ZZ-YY-99", normalized_plate="ZZYY99",
                              identity_type="VISITOR", entry_source="MANUAL",
                              authorization_result="ALLOWED", entered_at=datetime.now(UTC)))
        db.commit()
        session = db.scalar(select(ParkingSession).where(ParkingSession.normalized_plate == "ZZYY99"))
        assert session.user_id is None and session.vehicle_id is None


def test_admin_guard_views_and_audit(asset_api):
    request, factory = asset_api
    vehicle_id = request("POST", "/api/v1/vehicles", json={"plate": "ABCD12"}).json()["id"]
    bike_id = request("POST", "/api/v1/bicycles", json={"identifier": "BIKE-1"}).json()["id"]
    with factory() as db:
        campus = Campus(name="Assigned Campus")
        db.add(campus)
        db.flush()
        lot = ParkingLot(campus_id=campus.id, name="Assigned Lot", kind="PARKING", capacity=5,
                         access_policy="OPEN", visitors_enabled=True)
        other = ParkingLot(campus_id=campus.id, name="Other Lot", kind="PARKING", capacity=5,
                           access_policy="OPEN", visitors_enabled=True)
        db.add_all([lot, other])
        db.flush()
        guard_id = db.scalar(select(User.id).where(User.email == "guard@uct.cl"))
        db.add(GuardAssignment(guard_user_id=guard_id, parking_lot_id=lot.id))
        db.commit()
        lot_id, other_id = lot.id, other.id
    assert request("GET", "/api/v1/admin/vehicles").status_code == 403
    assert request("GET", "/api/v1/admin/vehicles", role=None).status_code == 401
    assert request("PATCH", f"/api/v1/admin/vehicles/{vehicle_id}", role="GUARD", json={"color": "Blue"}).status_code == 403
    assert request("GET", f"/api/v1/guard/parking-lots/{other_id}/plates/ABCD12/classification", role="GUARD").status_code == 403
    guard = request("GET", f"/api/v1/guard/parking-lots/{lot_id}/plates/ABCD12/classification", role="GUARD")
    assert guard.status_code == 200 and guard.json() == {"status": "REGISTERED", "normalized_plate": "ABCD12"}
    assert "user_id" not in guard.json()
    assert request("GET", f"/api/v1/guard/parking-lots/{lot_id}/bicycles/BIKE-1/status", role="GUARD").json() == {"status": "REGISTERED"}
    assert request("GET", "/api/v1/admin/vehicles", role="ADMIN").json()[0]["user_id"] > 0
    assert request("PATCH", f"/api/v1/admin/vehicles/{vehicle_id}", role="ADMIN", json={"color": "Azul"}).status_code == 200
    assert request("DELETE", f"/api/v1/admin/bicycles/{bike_id}", role="ADMIN").status_code == 204
    history = request("GET", f"/api/v1/admin/vehicles/{vehicle_id}/history", role="ADMIN")
    assert history.status_code == 200 and history.json()[0]["action"] == "vehicle.update"
    bike_history = request("GET", f"/api/v1/admin/bicycles/{bike_id}/history", role="ADMIN")
    assert bike_history.status_code == 200 and bike_history.json()[0]["action"] == "bicycle.deactivate"
    with factory() as db:
        assert db.scalar(select(AuditLog).where(AuditLog.resource_type == "vehicle")).actor_user_id is not None


def test_deactivation_blocked_by_active_session_and_reservation_check(asset_api):
    request, factory = asset_api
    vehicle_id = request("POST", "/api/v1/vehicles", json={"plate": "ABCD12"}).json()["id"]
    with factory() as db:
        campus = Campus(name="Reservation Campus")
        db.add(campus)
        db.flush()
        lot = ParkingLot(campus_id=campus.id, name="Reservation Lot", kind="PARKING", capacity=5,
                         reservable_capacity=2, reservations_enabled=True, access_policy="REGISTERED")
        db.add(lot)
        db.flush()
        user_id = db.scalar(select(User.id).where(User.email == "user@uct.cl"))
        other_id = db.scalar(select(User.id).where(User.email == "second@uct.cl"))
        assert check_vehicle_for_reservation(db, other_id, vehicle_id, lot, datetime.now(UTC)).reason == "NOT_OWNED"
        assert check_vehicle_for_reservation(db, user_id, vehicle_id, lot, datetime.now(UTC)).reason == "PERMISSION_REQUIRED"
        db.add(AccessPermission(parking_lot_id=lot.id, user_id=user_id,
                                starts_at=datetime.now(UTC) - timedelta(hours=1),
                                ends_at=datetime.now(UTC) + timedelta(hours=1),
                                reason="Staff", granted_by_user_id=user_id))
        db.flush()
        assert check_vehicle_for_reservation(db, user_id, vehicle_id, lot, datetime.now(UTC)).eligible
        session = ParkingSession(parking_lot_id=lot.id, user_id=user_id, vehicle_id=vehicle_id,
                                 observed_plate="ABCD12", normalized_plate="ABCD12",
                                 identity_type="REGISTERED", entry_source="MANUAL",
                                 authorization_result="ALLOWED", entered_at=datetime.now(UTC))
        db.add(session)
        db.commit()
        session_id = session.id
    assert request("DELETE", f"/api/v1/vehicles/{vehicle_id}").status_code == 409
    with factory() as db:
        db.get(ParkingSession, session_id).exited_at = datetime.now(UTC)
        user_id = db.scalar(select(User.id).where(User.email == "user@uct.cl"))
        lot = db.scalar(select(ParkingLot).where(ParkingLot.name == "Reservation Lot"))
        reservation = Reservation(parking_lot_id=lot.id, user_id=user_id, vehicle_id=vehicle_id,
                                  starts_at=datetime.now(UTC) + timedelta(hours=1),
                                  ends_at=datetime.now(UTC) + timedelta(hours=2), status="CONFIRMED")
        db.add(reservation)
        db.commit()
        reservation_id = reservation.id
    assert request("DELETE", f"/api/v1/vehicles/{vehicle_id}").status_code == 409
    with factory() as db:
        db.get(Reservation, reservation_id).status = "CANCELLED"
        db.commit()
    assert request("DELETE", f"/api/v1/vehicles/{vehicle_id}").status_code == 204
    with factory() as db:
        lot = db.scalar(select(ParkingLot).where(ParkingLot.name == "Reservation Lot"))
        user_id = db.scalar(select(User.id).where(User.email == "user@uct.cl"))
        assert check_vehicle_for_reservation(db, user_id, vehicle_id, lot, datetime.now(UTC)).reason == "INACTIVE"
        assert db.get(Vehicle, vehicle_id) is not None
