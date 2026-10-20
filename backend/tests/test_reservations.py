import os
from datetime import UTC, datetime, time, timedelta

from sqlalchemy import select

os.environ.setdefault("DATABASE_URL", "sqlite://")
os.environ.setdefault("AUTH_SECRET_KEY", "test-only-secret-of-at-least-thirty-two-characters")

from app.models import (
    Bicycle,
    Campus,
    ParkingLot,
    ParkingSchedule,
    ParkingSession,
    Reservation,
    User,
)

pytest_plugins = ["test_assets"]


def setup_lot(factory, *, kind="PARKING", capacity=2, quota=1, policy="MIXED"):
    with factory() as db:
        campus = Campus(name=f"Reserve Campus {kind} {capacity} {quota}")
        db.add(campus)
        db.flush()
        lot = ParkingLot(campus_id=campus.id, name="Reserve Lot", kind=kind,
                         capacity=capacity, reservable_capacity=quota,
                         reservations_enabled=True, visitors_enabled=policy != "REGISTERED",
                         access_policy=policy)
        db.add(lot)
        db.flush()
        db.add_all(ParkingSchedule(parking_lot_id=lot.id, day_of_week=day,
                                   opens_at=time.min, closes_at=time.min,
                                   spans_next_day=True) for day in range(7))
        db.commit()
        return lot.id


def interval(hours_ahead=2):
    start = datetime.now(UTC) + timedelta(hours=hours_ahead)
    start = start.replace(second=0, microsecond=0)
    return start.isoformat(), (start + timedelta(hours=1)).isoformat()


def test_reservation_capacity_availability_cancellation_and_owner(asset_api):
    request, factory = asset_api
    lot_id = setup_lot(factory)
    vehicle = request("POST", "/api/v1/vehicles", json={"plate": "ABCD12"}).json()
    other = request("POST", "/api/v1/vehicles", role="SECOND", json={"plate": "ZZYY99"}).json()
    start, end = interval()
    path = f"/api/v1/parking-lots/{lot_id}/availability?starts_at={start.replace('+', '%2B')}&ends_at={end.replace('+', '%2B')}"
    initial = request("GET", path).json()
    assert initial["reservable_remaining"] == 1 and initial["unreserved_capacity"] == 2
    first = request("POST", "/api/v1/reservations", json={
        "parking_lot_id": lot_id, "vehicle_id": vehicle["id"], "starts_at": start, "ends_at": end,
    })
    assert first.status_code == 201, first.text
    reservation_id = first.json()["id"]
    assert first.json()["status"] == "CONFIRMED"
    available = request("GET", path).json()
    assert available["reserved_peak"] == 1 and available["reservable_remaining"] == 0
    assert available["unreserved_capacity"] == 1 and available["visitor_candidate_capacity"] == 1
    assert request("POST", "/api/v1/reservations", role="SECOND", json={
        "parking_lot_id": lot_id, "vehicle_id": other["id"], "starts_at": start, "ends_at": end,
    }).status_code == 409
    assert request("GET", f"/api/v1/reservations/{reservation_id}", role="SECOND").status_code == 404
    assert request("DELETE", f"/api/v1/reservations/{reservation_id}", role="SECOND").status_code == 404
    assert request("GET", "/api/v1/reservations").json()[0]["id"] == reservation_id
    cancelled = request("DELETE", f"/api/v1/reservations/{reservation_id}")
    assert cancelled.status_code == 200 and cancelled.json()["status"] == "CANCELLED"
    assert request("DELETE", f"/api/v1/reservations/{reservation_id}").status_code == 409
    assert request("GET", path).json()["reservable_remaining"] == 1


def test_reservation_rejects_foreign_asset_bad_times_and_closed_schedule(asset_api):
    request, factory = asset_api
    lot_id = setup_lot(factory)
    vehicle = request("POST", "/api/v1/vehicles", json={"plate": "ABCD12"}).json()
    start, end = interval()
    body = {"parking_lot_id": lot_id, "vehicle_id": vehicle["id"], "starts_at": start, "ends_at": end}
    assert request("POST", "/api/v1/reservations", role="SECOND", json=body).status_code == 404
    assert request("POST", "/api/v1/reservations", json={**body, "bicycle_id": 1}).status_code == 422
    assert request("POST", "/api/v1/reservations", json={**body, "ends_at": start}).status_code == 422
    assert request("POST", "/api/v1/reservations", json={**body, "starts_at": start[:-6]}).status_code == 422
    with factory() as db:
        for row in db.scalars(select(ParkingSchedule).where(ParkingSchedule.parking_lot_id == lot_id)):
            db.delete(row)
        db.commit()
    assert request("POST", "/api/v1/reservations", json=body).json()["detail"] == "OUTSIDE_SCHEDULE"


def test_bicycle_reservation_and_capacity_protects_lot_changes(asset_api):
    request, factory = asset_api
    lot_id = setup_lot(factory, kind="BICYCLE", capacity=3, quota=2)
    bike = request("POST", "/api/v1/bicycles", json={"identifier": "BIKE-1"}).json()
    start, end = interval()
    body = {"parking_lot_id": lot_id, "bicycle_id": bike["id"], "starts_at": start, "ends_at": end}
    first = request("POST", "/api/v1/reservations", json=body)
    assert first.status_code == 201, first.text
    assert request("PATCH", f"/api/v1/parking-lots/{lot_id}", role="ADMIN",
                   json={"reservable_capacity": 0, "reservations_enabled": False}).status_code == 409
    assert request("DELETE", f"/api/v1/bicycles/{bike['id']}").status_code == 409
    assert request("POST", "/api/v1/reservations", json=body).status_code == 409
    with factory() as db:
        assert db.get(Bicycle, bike["id"]).is_active


def test_expiration_and_physical_occupancy_do_not_count_open_command(asset_api):
    request, factory = asset_api
    lot_id = setup_lot(factory, capacity=2, quota=1)
    start, end = interval()
    with factory() as db:
        user_id = db.scalar(select(User.id).where(User.email == "user@uct.cl"))
        past = datetime.now(UTC) - timedelta(hours=2)
        expired = Reservation(parking_lot_id=lot_id, user_id=user_id,
                              starts_at=past, ends_at=past + timedelta(hours=1),
                              status="CONFIRMED")
        db.add(expired)
        db.commit()
        reservation_id = expired.id
    assert request("POST", "/api/v1/admin/reservations/expire").status_code == 403
    result = request("POST", "/api/v1/admin/reservations/expire", role="ADMIN")
    assert result.status_code == 200 and result.json()["expired"] == 1
    with factory() as db:
        assert db.get(Reservation, reservation_id).status == "EXPIRED"
        db.add(ParkingSession(parking_lot_id=lot_id, user_id=None, vehicle_id=None,
                              observed_plate="ZZYY99", normalized_plate="ZZYY99",
                              identity_type="VISITOR", entry_source="MOCK",
                              authorization_result="ALLOWED", entered_at=datetime.now(UTC)))
        db.commit()
    path = f"/api/v1/parking-lots/{lot_id}/availability?starts_at={start.replace('+', '%2B')}&ends_at={end.replace('+', '%2B')}"
    assert request("GET", path).json()["unreserved_capacity"] == 1
