import asyncio
from datetime import UTC, datetime

import httpx
import pytest
from sqlalchemy import create_engine, event, select
from sqlalchemy.orm import sessionmaker

from app.db import Base
from app.main import app
from app.models import (
    AccessEvent,
    AuditLog,
    Campus,
    ManagerAssignment,
    OccupancyObservation,
    OccupancySnapshot,
    ParkingLot,
    ParkingSession,
    Role,
    User,
)
from app.security import get_db, hash_password, issue_token


@pytest.fixture
def manager_api(tmp_path):
    engine = create_engine(f"sqlite:///{tmp_path / 'manager.sqlite3'}", connect_args={"check_same_thread": False})

    @event.listens_for(engine, "connect")
    def foreign_keys(connection, _record):
        connection.execute("PRAGMA foreign_keys=ON")

    Base.metadata.create_all(engine)
    factory = sessionmaker(bind=engine, expire_on_commit=False)
    tokens = {}
    with factory() as db:
        roles = {name: Role(name=name) for name in ("USER", "MANAGER", "ADMIN")}
        db.add_all(roles.values())
        db.flush()
        for name, role in roles.items():
            user = User(email=f"{name.lower()}@uct.cl", full_name=name,
                        password_hash=hash_password("a-test-password-long"), roles=[role])
            db.add(user)
            db.flush()
            tokens[name] = issue_token(db, user)[0]
        campus = Campus(name="Manager Campus")
        db.add(campus)
        db.flush()
        lots = [ParkingLot(campus_id=campus.id, name=name, kind="PARKING", capacity=5,
                           access_policy="OPEN", visitors_enabled=True)
                for name in ("Assigned Lot", "Other Lot")]
        db.add_all(lots)
        db.flush()
        db.add(ManagerAssignment(manager_user_id=next(u.id for u in db.query(User).all() if u.email == "manager@uct.cl"),
                                 parking_lot_id=lots[0].id, can_view_operations=True,
                                 can_view_reports=True, can_review_incidents=True,
                                 can_adjust_occupancy=True, can_manage_schedule=True,
                                 can_manage_closures=True, can_manage_capacity=True))
        db.add(AccessEvent(parking_lot_id=lots[0].id, source="SIMULATOR", direction="ENTRY",
                           observed_at=datetime.now(UTC), user_id=next(u.id for u in db.query(User).all() if u.email == "user@uct.cl")))
        db.add(AccessEvent(parking_lot_id=lots[0].id, source="SIMULATOR", direction="ENTRY",
                           observed_at=datetime.now(UTC), user_id=next(u.id for u in db.query(User).all() if u.email == "manager@uct.cl")))
        db.commit()
        lot_ids = [lot.id for lot in lots]

    def override_db():
        with factory() as db:
            yield db

    app.dependency_overrides[get_db] = override_db

    def request(method, path, *, role="ADMIN", json=None):
        async def send():
            async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as client:
                return await client.request(method, path, json=json,
                                            headers={"Authorization": f"Bearer {tokens[role]}"})
        return asyncio.run(send())

    yield request, factory, lot_ids
    app.dependency_overrides.pop(get_db, None)
    engine.dispose()


def test_manager_is_limited_to_assigned_lot_and_permissions(manager_api):
    request, _factory, lot_ids = manager_api
    lots = request("GET", "/api/v1/manager/parking-lots", role="MANAGER")
    assert [lot["id"] for lot in lots.json()] == [lot_ids[0]]
    assert request("GET", f"/api/v1/manager/parking-lots/{lot_ids[0]}/report", role="MANAGER").status_code == 200
    assert request("GET", f"/api/v1/manager/parking-lots/{lot_ids[1]}/occupancy", role="MANAGER").status_code == 403
    assert request("GET", "/api/v1/manager-assignments", role="MANAGER").status_code == 403


def test_manager_adjustments_schedules_incidents_and_audit(manager_api):
    request, factory, lot_ids = manager_api
    lot_id = lot_ids[0]
    adjusted = request("POST", f"/api/v1/manager/parking-lots/{lot_id}/occupancy-adjustments",
                       role="MANAGER", json={"count": 2, "reason": "Conteo validado"})
    assert adjusted.status_code == 201
    assert request("GET", f"/api/v1/manager/parking-lots/{lot_id}/occupancy", role="MANAGER").json()["effective"] == 2
    weekly = [{"day_of_week": day, "opens_at": "08:00", "closes_at": "20:00", "spans_next_day": False}
              for day in range(7)]
    saved = request("PUT", f"/api/v1/manager/parking-lots/{lot_id}/schedules", role="MANAGER",
                    json={"weekly": weekly})
    assert saved.status_code == 200 and len(saved.json()["weekly"]) == 7
    closure = request("PUT", f"/api/v1/manager/parking-lots/{lot_id}/closures", role="MANAGER",
                      json=[{"date": "2030-01-01", "is_closed": True, "reason": "Mantención"}])
    assert closure.status_code == 200 and closure.json()["exceptions"][0]["is_closed"] is True
    capacity = request("PATCH", f"/api/v1/manager/parking-lots/{lot_id}/capacity", role="MANAGER",
                       json={"capacity": 6, "reservable_capacity": 2})
    assert capacity.status_code == 200 and capacity.json()["capacity"] == 6
    with factory() as db:
        logs = list(db.scalars(select(AuditLog).where(AuditLog.action.like("MANAGER_%"))))
        observation = db.scalar(select(OccupancyObservation).where(OccupancyObservation.parking_lot_id == lot_id))
        assert len(logs) == 4 and observation.source == "MANAGER_ADJUSTMENT"


def test_admin_assignment_and_user_access_history_are_scoped(manager_api):
    request, _factory, lot_ids = manager_api
    assignment = request("PUT", f"/api/v1/manager-assignments/{lot_ids[1]}/2", role="ADMIN",
                         json={"can_view_operations": True, "can_view_reports": False})
    assert assignment.status_code == 200 and assignment.json()["can_view_operations"] is True
    history = request("GET", "/api/v1/users/me/access-history", role="USER")
    assert history.status_code == 200 and len(history.json()) == 1
    manager_history = request("GET", "/api/v1/users/me/access-history", role="MANAGER").json()
    assert len(manager_history) == 1 and manager_history[0]["id"] != history.json()[0]["id"]


def test_entry_only_manual_reconciliation_requires_permission_reason_and_audits(manager_api):
    request, factory, lot_ids = manager_api
    with factory() as db:
        session = ParkingSession(
            parking_lot_id=lot_ids[0], identity_type="VISITOR", entry_source="MANUAL",
            authorization_result="ALLOWED", observed_plate="VIS123", normalized_plate="VIS123",
            entered_at=datetime.now(UTC).replace(year=2020),
        )
        db.add(session)
        db.commit()
        session_id = session.id
    endpoint = f"/api/v1/manager/parking-lots/{lot_ids[0]}/reconciliation/manual-exits"
    body = {"parking_session_id": session_id, "reason": "Salida confirmada presencialmente"}
    assert request("POST", endpoint, role="USER", json=body).status_code == 403
    assert request("POST", endpoint, role="MANAGER", json={**body, "reason": "   "}).status_code == 422
    result = request("POST", endpoint, role="MANAGER", json=body)
    assert result.status_code == 201, result.text
    assert result.json()["source"] == "MANUAL" and result.json()["audit_recorded"] is True
    with factory() as db:
        updated = db.get(ParkingSession, session_id)
        audit = db.scalar(select(AuditLog).where(AuditLog.action == "MANAGER_SESSION_RECONCILE_EXIT"))
        snapshot = db.scalar(select(OccupancySnapshot).where(OccupancySnapshot.access_event_id == result.json()["access_event_id"]))
        assert updated.exited_at is not None
        assert audit.details["reason"] == body["reason"] and audit.details["before"]["active"] is True
        assert snapshot.count == 0
