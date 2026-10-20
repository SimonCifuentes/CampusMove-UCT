"""End-to-end mock workflow tests. PostgreSQL locking is verified separately."""

from datetime import UTC, datetime, time, timedelta
from uuid import uuid4

import pytest
from sqlalchemy import select

from app.integrations.hikvision import MockHikvisionAdapter
from app.main import app
from app.models import (
    AccessEvent,
    AccessPermission,
    AccessPoint,
    BarrierCommand,
    Campus,
    GuardAssignment,
    ParkingLot,
    ParkingSchedule,
    ParkingSession,
    Reservation,
    User,
)

pytest_plugins = ("test_assets",)


@pytest.fixture
def sim(asset_api):
    app.state.hikvision_adapter = MockHikvisionAdapter()
    return asset_api


def facility(factory, *, policy="OPEN", capacity=2, reserved=0,
             visitors=True, guard_approval=True, normally_open=False, rules=None):
    with factory() as db:
        campus = Campus(name="Simulator campus")
        db.add(campus)
        db.flush()
        lot = ParkingLot(campus_id=campus.id, name="Simulator lot", kind="PARKING",
                         capacity=capacity, reservable_capacity=reserved,
                         reservations_enabled=bool(reserved), access_policy=policy,
                         visitors_enabled=visitors, special_rules=rules)
        db.add(lot)
        db.flush()
        point = AccessPoint(parking_lot_id=lot.id, name="Gate", direction="BIDIRECTIONAL",
                            barrier_mode="NORMALLY_OPEN" if normally_open else "NORMAL")
        db.add(point)
        db.flush()
        db.add_all(ParkingSchedule(parking_lot_id=lot.id, day_of_week=day,
                                   opens_at=time(0), closes_at=time(0), spans_next_day=True)
                   for day in range(7))
        guard_id = db.scalar(select(User.id).where(User.email == "guard@uct.cl"))
        db.add(GuardAssignment(guard_user_id=guard_id, parking_lot_id=lot.id,
                               can_approve_exceptions=guard_approval))
        db.commit()
        return lot.id, point.id


def read(request, lot_id, point_id, plate="AA-BB-11", *, direction="ENTRY", scenario="NORMAL",
         role="GUARD", event_id=None):
    return request("POST", "/api/v1/simulator/lpr-events", role=role, json={
        "external_event_id": event_id or uuid4().hex,
        "parking_lot_id": lot_id, "access_point_id": point_id,
        "direction": direction, "observed_plate": plate, "scenario": scenario,
    })


def confirm(request, event_id, role="GUARD"):
    return request("POST", f"/api/v1/simulator/events/{event_id}/confirm-passage", role=role)


def test_visitor_entry_confirmation_exit_and_idempotency(sim):
    request, factory = sim
    lot_id, point_id = facility(factory)
    event_id = uuid4().hex
    first = read(request, lot_id, point_id, event_id=event_id)
    assert first.status_code == 201, first.text
    assert first.json()["decision"] == "ALLOW"
    assert first.json()["command_status"] == "OPENED"
    assert request("GET", f"/api/v1/parking-lots/{lot_id}/occupancy").json()["effective"] == 0
    same = read(request, lot_id, point_id, event_id=event_id)
    assert same.status_code == 201 and same.json()["id"] == first.json()["id"]
    assert read(request, lot_id, point_id, plate="BB-CC-22", event_id=event_id).status_code == 409
    entered = confirm(request, first.json()["id"])
    assert entered.status_code == 200, entered.text
    assert entered.json()["occupancy"] == 1
    assert confirm(request, first.json()["id"]).status_code == 409
    with factory() as db:
        session = db.get(ParkingSession, entered.json()["event"]["parking_session_id"])
        assert session.user_id is None and session.vehicle_id is None
        assert session.identity_type == "VISITOR" and session.entry_source == "SIMULATOR"
        assert len(list(db.scalars(select(BarrierCommand)))) == 2
    exit_event = read(request, lot_id, point_id, direction="EXIT")
    assert exit_event.status_code == 201 and exit_event.json()["decision"] == "ALLOW"
    exited = confirm(request, exit_event.json()["id"])
    assert exited.status_code == 200 and exited.json()["occupancy"] == 0
    assert read(request, lot_id, point_id, direction="EXIT").json()["reason"] == "NO_ACTIVE_SESSION"


def test_denied_reads_device_errors_and_auth(sim):
    request, factory = sim
    lot_id, point_id = facility(factory)
    assert read(request, lot_id, point_id, role=None).status_code == 401
    assert read(request, lot_id, point_id, role="USER").status_code == 403
    assert read(request, lot_id, point_id, scenario="READ_ERROR").json()["decision"] == "MANUAL_REVIEW"
    assert read(request, lot_id, point_id, scenario="DISCONNECTED").json()["reason"] == "READ_FAILED"
    broken = read(request, lot_id, point_id, scenario="BARRIER_ERROR")
    assert broken.json()["decision"] == "MANUAL_REVIEW"
    assert broken.json()["command_status"] == "ERROR"
    assert confirm(request, broken.json()["id"]).status_code == 409
    assert request("GET", "/api/v1/simulator/events", role="USER").status_code == 403
    assert request("GET", f"/api/v1/parking-lots/{lot_id}/sessions", role="USER").status_code == 403


def test_capacity_and_normally_open_barrier(sim):
    request, factory = sim
    lot_id, point_id = facility(factory, capacity=2, normally_open=True)
    one = read(request, lot_id, point_id, plate="AA-BB-11").json()
    assert confirm(request, one["id"]).status_code == 200
    with factory() as db:
        assert db.get(AccessPoint, point_id).barrier_state == "OPEN"
    two = read(request, lot_id, point_id, plate="BB-CC-22").json()
    assert confirm(request, two["id"]).status_code == 200
    with factory() as db:
        assert db.get(AccessPoint, point_id).barrier_state == "CLOSED"
    full = read(request, lot_id, point_id, plate="CC-DD-33").json()
    assert full["decision"] == "DENY" and full["reason"] == "FULL"


def test_guard_approval_and_manual_exit(sim):
    request, factory = sim
    lot_id, point_id = facility(factory, policy="GUARDED", guard_approval=True)
    pending = read(request, lot_id, point_id).json()
    assert pending["decision"] == "PENDING_GUARD"
    assert len(request("GET", "/api/v1/guard/access-requests", role="GUARD").json()) == 1
    approved = request("POST", f"/api/v1/guard/access-requests/{pending['id']}/approve",
                       role="GUARD", json={"reason": "Identity checked"})
    assert approved.status_code == 200, approved.text
    assert approved.json()["decision"] == "ALLOW"
    entry = confirm(request, pending["id"])
    assert entry.status_code == 200, entry.text
    session_id = entry.json()["event"]["parking_session_id"]
    manual = request("POST", "/api/v1/simulator/manual-exits", role="GUARD", json={
        "parking_session_id": session_id, "access_point_id": point_id, "reason": "Camera unreadable",
    })
    assert manual.status_code == 201, manual.text
    assert confirm(request, manual.json()["id"]).json()["occupancy"] == 0
    denied = read(request, lot_id, point_id, plate="BB-CC-22").json()
    rejected = request("POST", f"/api/v1/guard/access-requests/{denied['id']}/reject",
                       role="GUARD", json={"reason": "No authorization"})
    assert rejected.json()["decision"] == "DENY"
    assert confirm(request, denied["id"]).status_code == 409


def test_reservation_and_protected_capacity(sim):
    request, factory = sim
    lot_id, point_id = facility(factory, policy="MIXED", capacity=1, reserved=1)
    vehicle = request("POST", "/api/v1/vehicles", json={"plate": "AA-BB-11"}).json()
    with factory() as db:
        user_id = db.scalar(select(User.id).where(User.email == "user@uct.cl"))
        now = datetime.now(UTC)
        reservation = Reservation(parking_lot_id=lot_id, user_id=user_id, vehicle_id=vehicle["id"],
                                  starts_at=now - timedelta(minutes=5),
                                  ends_at=now + timedelta(hours=1), status="CONFIRMED")
        db.add(reservation)
        db.commit()
        reservation_id = reservation.id
    assert read(request, lot_id, point_id, plate="BB-CC-22").json()["reason"] == "RESERVED_CAPACITY"
    entry = read(request, lot_id, point_id).json()
    assert entry["decision"] == "ALLOW"
    confirmed = confirm(request, entry["id"])
    assert confirmed.status_code == 200
    with factory() as db:
        assert db.get(Reservation, reservation_id).status == "USED"
        assert db.get(ParkingSession, confirmed.json()["event"]["parking_session_id"]).user_id == user_id


def test_confirmation_expiry_and_policy_restrictions(sim):
    request, factory = sim
    lot_id, point_id = facility(factory, policy="REGISTERED", visitors=False)
    assert read(request, lot_id, point_id).json()["decision"] == "DENY"
    with factory() as db:
        admin_id = db.scalar(select(User.id).where(User.email == "admin@uct.cl"))
        now = datetime.now(UTC)
        db.add(AccessPermission(parking_lot_id=lot_id, normalized_plate="AABB11",
                                starts_at=now - timedelta(hours=1), ends_at=now + timedelta(hours=1),
                                reason="Temporary", granted_by_user_id=admin_id))
        db.commit()
    # A visitor permission alone does not turn a registered-only facility into an open one.
    assert read(request, lot_id, point_id).json()["decision"] == "DENY"
    with factory() as db:
        event = db.scalar(select(AccessEvent).where(AccessEvent.parking_lot_id == lot_id).order_by(AccessEvent.id.desc()))
        assert event.passage_confirmed_at is None


def test_expired_confirmation_does_not_create_session(sim):
    request, factory = sim
    lot_id, point_id = facility(factory)
    event = read(request, lot_id, point_id).json()
    with factory() as db:
        db.get(AccessEvent, event["id"]).confirmation_expires_at = datetime.now(UTC) - timedelta(seconds=1)
        db.commit()
    assert confirm(request, event["id"]).status_code == 409
    with factory() as db:
        assert db.get(AccessEvent, event["id"]).decision_reason == "CONFIRMATION_EXPIRED"
        assert db.scalar(select(ParkingSession.id)) is None


def test_inactive_vehicle_guard_scope_and_rejected_confirmation(sim):
    request, factory = sim
    lot_id, point_id = facility(factory, policy="GUARDED", guard_approval=False)
    vehicle = request("POST", "/api/v1/vehicles", json={"plate": "AA-BB-11"}).json()
    request("DELETE", f"/api/v1/vehicles/{vehicle['id']}")
    assert read(request, lot_id, point_id).json()["reason"] == "INACTIVE_VEHICLE"
    pending = read(request, lot_id, point_id, plate="BB-CC-22").json()
    assert pending["decision"] == "PENDING_GUARD"
    assert confirm(request, pending["id"]).status_code == 409
    assert request("POST", f"/api/v1/guard/access-requests/{pending['id']}/approve",
                   role="GUARD", json={"reason": "Identity checked"}).status_code == 403
    assert request("GET", "/api/v1/admin/access-requests", role="ADMIN").status_code == 200
    assert request("GET", "/api/v1/admin/access-requests", role="GUARD").status_code == 403


def test_future_reservation_protects_unreserved_capacity(sim):
    request, factory = sim
    lot_id, point_id = facility(factory, capacity=1, reserved=1)
    vehicle = request("POST", "/api/v1/vehicles", json={"plate": "AA-BB-11"}).json()
    with factory() as db:
        user_id = db.scalar(select(User.id).where(User.email == "user@uct.cl"))
        now = datetime.now(UTC)
        db.add(Reservation(parking_lot_id=lot_id, user_id=user_id, vehicle_id=vehicle["id"],
                           starts_at=now + timedelta(minutes=10), ends_at=now + timedelta(hours=1),
                           status="CONFIRMED"))
        db.commit()
    event = read(request, lot_id, point_id, plate="BB-CC-22").json()
    assert event["decision"] == "DENY" and event["reason"] == "RESERVED_CAPACITY"


def test_invalid_plate_and_unassigned_guard(sim):
    request, factory = sim
    lot_id, point_id = facility(factory)
    invalid = read(request, lot_id, point_id, plate="???").json()
    assert invalid["decision"] == "MANUAL_REVIEW" and invalid["reason"] == "INVALID_PLATE"
    with factory() as db:
        campus = Campus(name="Unassigned campus")
        db.add(campus)
        db.flush()
        lot = ParkingLot(campus_id=campus.id, name="Unassigned lot", kind="PARKING",
                         capacity=1, access_policy="OPEN", visitors_enabled=True)
        db.add(lot)
        db.flush()
        point = AccessPoint(parking_lot_id=lot.id, name="Unassigned gate", direction="BIDIRECTIONAL")
        db.add(point)
        db.commit()
        other_lot, other_point = lot.id, point.id
    assert read(request, other_lot, other_point).status_code == 403
    assert request("GET", f"/api/v1/parking-lots/{other_lot}/sessions", role="GUARD").status_code == 403
