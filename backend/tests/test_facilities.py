import asyncio
import os
from datetime import UTC, datetime
from zoneinfo import ZoneInfo

import httpx
import pytest
from sqlalchemy import create_engine, event, select
from sqlalchemy.orm import sessionmaker

os.environ.setdefault("DATABASE_URL", "sqlite://")
os.environ.setdefault("AUTH_SECRET_KEY", "test-only-secret-of-at-least-thirty-two-characters")

from app.db import Base
from app.main import app
from app.models import (
    GuardAssignment,
    OccupancyObservation,
    ParkingLot,
    ParkingSession,
    Role,
    User,
)
from app.security import get_db, hash_password, issue_token
from app.services.lot_policy import AccessFacts, evaluate_access, is_open_at


@pytest.fixture
def facility_api(tmp_path):
    engine = create_engine(f"sqlite:///{tmp_path / 'facility.sqlite3'}", connect_args={"check_same_thread": False})

    @event.listens_for(engine, "connect")
    def foreign_keys(connection, _record):
        connection.execute("PRAGMA foreign_keys=ON")

    Base.metadata.create_all(engine)
    factory = sessionmaker(bind=engine, expire_on_commit=False)
    tokens = {}
    with factory() as db:
        for name in ("USER", "GUARD", "ADMIN"):
            db.add(Role(name=name))
        db.flush()
        for name in ("USER", "GUARD", "ADMIN"):
            role = db.scalar(select(Role).where(Role.name == name))
            user = User(email=f"{name.lower()}@uct.cl", full_name=name, password_hash=hash_password("test-password-123"), roles=[role])
            db.add(user)
            db.flush()
            tokens[name], _ = issue_token(db, user)
        db.commit()

    def override_db():
        with factory() as db:
            yield db

    app.dependency_overrides[get_db] = override_db

    def request(method, path, *, role="ADMIN", json=None):
        async def send():
            async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as client:
                return await client.request(
                    method, path, json=json,
                    headers={"Authorization": f"Bearer {tokens[role]}"},
                )

        return asyncio.run(send())

    yield request, factory
    app.dependency_overrides.clear()
    engine.dispose()


def campus_payload(code="NORTE"):
    return {"name": f"Campus {code}", "code": code, "address": "Temuco", "description": "Prueba"}


def lot_payload(campus_id, code="P1", **changes):
    data = {
        "campus_id": campus_id, "name": f"Lot {code}", "code": code,
        "kind": "PARKING", "capacity": 5, "access_policy": "MIXED",
        "visitors_enabled": True, "reservations_enabled": True,
        "reservable_capacity": 2,
    }
    data.update(changes)
    return data


def create_campus_and_lot(api, code="NORTE", **lot_changes):
    request, _ = api
    campus = request("POST", "/api/v1/campuses", json=campus_payload(code))
    assert campus.status_code == 201, campus.text
    campus_id = campus.json()["id"]
    lot = request("POST", "/api/v1/parking-lots", json=lot_payload(campus_id, **lot_changes))
    assert lot.status_code == 201, lot.text
    return campus_id, lot.json()["id"]


def test_campus_crud_duplicate_and_delete_guard(facility_api):
    request, _ = facility_api
    campus = request("POST", "/api/v1/campuses", json=campus_payload())
    assert campus.status_code == 201
    campus_id = campus.json()["id"]
    assert request("POST", "/api/v1/campuses", json=campus_payload()).status_code == 409
    assert request("POST", "/api/v1/campuses", role="USER", json=campus_payload("SOUTH")).status_code == 403
    assert len(request("GET", "/api/v1/campuses", role="USER").json()) == 1
    assert request("GET", "/api/v1/campuses", role="GUARD").json() == []
    updated = request("PATCH", f"/api/v1/campuses/{campus_id}", json={"description": "Actualizado"})
    assert updated.status_code == 200 and updated.json()["description"] == "Actualizado"
    lot = request("POST", "/api/v1/parking-lots", json=lot_payload(campus_id))
    assert lot.status_code == 201
    assert request("DELETE", f"/api/v1/campuses/{campus_id}").status_code == 409
    assert request("PATCH", f"/api/v1/campuses/{campus_id}", json={"is_active": False}).status_code == 409
    lot_id = lot.json()["id"]
    assert request("PATCH", f"/api/v1/parking-lots/{lot_id}", json={"is_active": False}).status_code == 200
    assert request("PATCH", f"/api/v1/campuses/{campus_id}", json={"is_active": False}).status_code == 200
    assert request("GET", "/api/v1/campuses", role="USER").json() == []


def test_lot_configuration_and_capacity_guards(facility_api):
    request, factory = facility_api
    assert request("POST", "/api/v1/parking-lots", json=lot_payload(999)).status_code == 404
    campus_id = request("POST", "/api/v1/campuses", json=campus_payload()).json()["id"]
    assert request("POST", "/api/v1/parking-lots", json=lot_payload(
        campus_id, access_policy="OPEN", visitors_enabled=False,
    )).status_code == 422
    assert request("POST", "/api/v1/parking-lots", json=lot_payload(
        campus_id, reservations_enabled=False, reservable_capacity=2,
    )).status_code == 422
    assert request("POST", "/api/v1/parking-lots", json=lot_payload(
        campus_id, capacity=2, reservable_capacity=3,
    )).status_code == 422
    lot = request("POST", "/api/v1/parking-lots", json=lot_payload(campus_id))
    assert lot.status_code == 201, lot.text
    lot_id = lot.json()["id"]
    assert request("POST", "/api/v1/parking-lots", json=lot_payload(campus_id)).status_code == 409
    now = datetime.now(UTC)
    with factory() as db:
        db.add(ParkingSession(
            parking_lot_id=lot_id, identity_type="VISITOR", entry_source="MANUAL",
            authorization_result="ALLOWED", entered_at=now,
        ))
        db.add(OccupancyObservation(parking_lot_id=lot_id, count=4, source="MOCK_SENSOR", observed_at=now))
        db.commit()
    assert request("PATCH", f"/api/v1/parking-lots/{lot_id}", json={"capacity": 3}).status_code == 409
    assert request("PATCH", f"/api/v1/parking-lots/{lot_id}", json={"is_active": False}).status_code == 409
    updated = request("PATCH", f"/api/v1/parking-lots/{lot_id}", json={"capacity": 4})
    assert updated.status_code == 200 and updated.json()["capacity"] == 4
    assert request("PATCH", f"/api/v1/parking-lots/{lot_id}", role="USER", json={"capacity": 10}).status_code == 403


def test_access_points_and_role_visibility(facility_api):
    request, factory = facility_api
    campus_id, lot_id = create_campus_and_lot(facility_api)
    point_payload = {
        "name": "Portón principal", "code": "ENTRADA-1", "direction": "BIDIRECTIONAL",
        "integration_config": {"provider": "MOCK", "device_model": "Simulado"},
    }
    point = request("POST", f"/api/v1/parking-lots/{lot_id}/access-points", json=point_payload)
    assert point.status_code == 201, point.text
    point_id = point.json()["id"]
    assert request("POST", f"/api/v1/parking-lots/{lot_id}/access-points", json=point_payload).status_code == 409
    assert request("POST", f"/api/v1/parking-lots/{lot_id}/access-points", json={
        **point_payload, "code": "SECRET", "integration_config": {"password": "unsafe"},
    }).status_code == 422
    assert request("GET", f"/api/v1/parking-lots/{lot_id}/access-points", role="USER").status_code == 403
    assert request("GET", f"/api/v1/parking-lots/{lot_id}", role="GUARD").status_code == 404
    with factory() as db:
        guard = db.scalar(select(User).where(User.email == "guard@uct.cl"))
        db.add(GuardAssignment(guard_user_id=guard.id, parking_lot_id=lot_id))
        db.commit()
    guard_points = request("GET", f"/api/v1/parking-lots/{lot_id}/access-points", role="GUARD")
    assert guard_points.status_code == 200 and len(guard_points.json()) == 1
    assert "device_reference" not in guard_points.json()[0]
    assert len(request("GET", "/api/v1/parking-lots", role="GUARD").json()) == 1
    assert len(request("GET", "/api/v1/campuses", role="GUARD").json()) == 1
    assert request("GET", f"/api/v1/campuses/{campus_id}", role="GUARD").status_code == 200
    updated = request("PATCH", f"/api/v1/parking-lots/{lot_id}/access-points/{point_id}", json={"operational_status": "MAINTENANCE"})
    assert updated.status_code == 200 and updated.json()["is_active"] is False
    audit = request("GET", "/api/v1/audit-logs").json()
    assert {row["action"] for row in audit} >= {"CAMPUS_CREATE", "PARKING_LOT_CREATE", "ACCESS_POINT_CREATE", "ACCESS_POINT_UPDATE"}


def test_schedules_midnight_exceptions_and_validation(facility_api):
    request, factory = facility_api
    _, lot_id = create_campus_and_lot(facility_api)
    path = f"/api/v1/parking-lots/{lot_id}/schedules"
    assert request("PUT", path, role="USER", json={"weekly": [], "exceptions": []}).status_code == 403
    overlap = {"weekly": [
        {"day_of_week": 0, "opens_at": "22:00", "closes_at": "02:00", "spans_next_day": True},
        {"day_of_week": 1, "opens_at": "01:00", "closes_at": "03:00", "spans_next_day": False},
    ], "exceptions": []}
    assert request("PUT", path, json=overlap).status_code == 422
    schedule = {"weekly": [
        {"day_of_week": 0, "opens_at": "22:00", "closes_at": "02:00", "spans_next_day": True},
    ], "exceptions": []}
    assert request("PUT", path, json=schedule).status_code == 200
    local_zone = ZoneInfo("America/Santiago")
    monday_23 = datetime(2026, 10, 12, 23, tzinfo=local_zone)
    tuesday_01 = datetime(2026, 10, 13, 1, tzinfo=local_zone)
    tuesday_03 = datetime(2026, 10, 13, 3, tzinfo=local_zone)
    with factory() as db:
        assert is_open_at(db, lot_id, monday_23)
        assert is_open_at(db, lot_id, tuesday_01)
        assert not is_open_at(db, lot_id, tuesday_03)
    schedule["exceptions"] = [{"date": "2026-10-13", "is_closed": True, "reason": "Feriado"}]
    assert request("PUT", path, json=schedule).status_code == 200
    with factory() as db:
        assert not is_open_at(db, lot_id, tuesday_01)
    assert request("GET", path, role="USER").json()["timezone"] == "America/Santiago"


def test_policy_service_interprets_modes_and_special_rules(facility_api):
    request, factory = facility_api
    _, lot_id = create_campus_and_lot(facility_api)
    request("PUT", f"/api/v1/parking-lots/{lot_id}/schedules", json={
        "weekly": [{"day_of_week": 0, "opens_at": "08:00", "closes_at": "20:00"}],
        "exceptions": [],
    })
    when = datetime(2026, 10, 12, 12, tzinfo=ZoneInfo("America/Santiago"))
    with factory() as db:
        lot = db.get(ParkingLot, lot_id)
        assert evaluate_access(db, lot, AccessFacts(), when).outcome == "ALLOW"  # MIXED visitor
    request("PATCH", f"/api/v1/parking-lots/{lot_id}", json={"access_policy": "REGISTERED", "visitors_enabled": False})
    with factory() as db:
        lot = db.get(ParkingLot, lot_id)
        assert evaluate_access(db, lot, AccessFacts(), when).outcome == "DENY"
        assert evaluate_access(db, lot, AccessFacts(registered=True, has_reservation=True), when).outcome == "DENY"
        assert evaluate_access(db, lot, AccessFacts(registered=True, vehicle_authorized=True), when).outcome == "ALLOW"
    request("PATCH", f"/api/v1/parking-lots/{lot_id}", json={"access_policy": "GUARDED", "visitors_enabled": True})
    with factory() as db:
        lot = db.get(ParkingLot, lot_id)
        assert evaluate_access(db, lot, AccessFacts(), when).outcome == "REVIEW"
        assert evaluate_access(db, lot, AccessFacts(guard_approved=True), when).outcome == "ALLOW"
    request("PATCH", f"/api/v1/parking-lots/{lot_id}", json={
        "access_policy": "OPEN", "special_rules": {"require_explicit_permission": True},
    })
    with factory() as db:
        lot = db.get(ParkingLot, lot_id)
        assert evaluate_access(db, lot, AccessFacts(), when).reason == "EXPLICIT_PERMISSION_REQUIRED"
        assert evaluate_access(db, lot, AccessFacts(explicit_permission=True), when).outcome == "ALLOW"
