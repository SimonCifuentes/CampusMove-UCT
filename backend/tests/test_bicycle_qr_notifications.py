import asyncio
from datetime import UTC, datetime, time, timedelta
from urllib.parse import urlencode

import httpx
import pytest
from sqlalchemy import create_engine, event, func, select
from sqlalchemy.orm import selectinload, sessionmaker

from app.db import Base
from app.main import app
from app.models import (
    AccessPoint,
    Bicycle,
    BicycleQrCredential,
    Campus,
    GuardAssignment,
    Notification,
    ParkingLot,
    ParkingSchedule,
    RealtimeEvent,
    Reservation,
    Role,
    User,
)
from app.routes.notifications import event_stream
from app.security import AuthContext, get_db, hash_password, issue_token
from app.services.automated_notifications import notify_operations, run_notification_maintenance


@pytest.fixture
def qr_api(tmp_path):
    engine = create_engine(f"sqlite:///{tmp_path / 'qr.sqlite3'}", connect_args={"check_same_thread": False})

    @event.listens_for(engine, "connect")
    def foreign_keys(connection, _record):
        connection.execute("PRAGMA foreign_keys=ON")

    Base.metadata.create_all(engine)
    factory = sessionmaker(bind=engine, expire_on_commit=False)
    with factory() as db:
        roles = {name: Role(name=name) for name in ("USER", "GUARD", "ADMIN")}
        db.add_all(roles.values())
        db.flush()
        users, tokens = {}, {}
        for name, role in roles.items():
            user = User(email=f"{name.lower()}@example.test", full_name=name,
                        password_hash=hash_password("test-password-123"), roles=[role])
            db.add(user)
            db.flush()
            users[name] = user
            tokens[name], _ = issue_token(db, user)
        campus = Campus(name="QR Test Campus", code="QR-TEST")
        db.add(campus)
        db.flush()
        lot = ParkingLot(campus_id=campus.id, name="Bike Lot", code="QR-BIKE", kind="BICYCLE",
                         capacity=10, reservable_capacity=0, access_policy="OPEN",
                         reservations_enabled=False, visitors_enabled=True, operational_status="OPEN")
        db.add(lot)
        db.flush()
        point = AccessPoint(parking_lot_id=lot.id, name="Shared QR access", code="QR-BIDIRECTIONAL",
                            direction="BIDIRECTIONAL")
        db.add(point)
        for day in range(7):
            db.add(ParkingSchedule(parking_lot_id=lot.id, day_of_week=day,
                                   opens_at=time(0), closes_at=time(23, 59), spans_next_day=False))
        db.add(GuardAssignment(guard_user_id=users["GUARD"].id, parking_lot_id=lot.id))
        bicycle = Bicycle(user_id=users["USER"].id, identifier="BIKE-UCT-001", is_active=True)
        db.add(bicycle)
        db.commit()
        ids = {"bike": bicycle.id, "lot": lot.id, "point": point.id, "exit": point.id}

    def override_db():
        with factory() as db:
            yield db

    app.dependency_overrides[get_db] = override_db

    def request(method, path, *, role="USER", json=None):
        async def send():
            async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as client:
                return await client.request(method, path,
                    headers={"Authorization": f"Bearer {tokens[role]}"} if role else {}, json=json)
        return asyncio.run(send())

    yield request, factory, ids
    app.dependency_overrides.clear()
    engine.dispose()


def test_qr_issue_list_scan_and_revoke(qr_api):
    request, factory, ids = qr_api
    issued = request("POST", f"/api/v1/bicycles/{ids['bike']}/qr-credentials", json={"valid_hours": 48})
    assert issued.status_code == 201, issued.text
    body = issued.json()
    assert body["qr_token"].startswith("campusmove://bicycle/")
    assert "<svg" in body["qr_svg"]
    assert request("GET", f"/api/v1/bicycles/{ids['bike']}/qr-credentials").json()[0].get("qr_token") is None
    assert request("GET", f"/api/v1/bicycles/{ids['bike']}/qr-credentials", role="GUARD").status_code == 404
    payload = {"qr_token": body["qr_token"], "external_event_id": "QR-READ-1",
               "parking_lot_id": ids["lot"]}
    assert request("POST", "/api/v1/guard/bicycle-qr/read", role="USER", json=payload).status_code == 403
    entry = request("POST", "/api/v1/guard/bicycle-qr/read", role="GUARD", json=payload)
    assert entry.status_code == 201, entry.text
    assert entry.json()["direction"] == "ENTRY"
    assert entry.json()["access_point_id"] == ids["point"]
    entry_event_id = entry.json()["id"]
    confirmed = request("POST", f"/api/v1/simulator/events/{entry_event_id}/confirm-passage", role="GUARD")
    assert confirmed.status_code == 200, confirmed.text
    exit_payload = {**payload, "external_event_id": "QR-READ-EXIT"}
    exit_event = request("POST", "/api/v1/guard/bicycle-qr/read", role="GUARD", json=exit_payload)
    assert exit_event.status_code == 201 and exit_event.json()["decision"] == "ALLOW", exit_event.text
    assert exit_event.json()["direction"] == "EXIT"
    assert exit_event.json()["access_point_id"] == ids["point"]
    assert request("POST", f"/api/v1/simulator/events/{exit_event.json()['id']}/confirm-passage", role="GUARD").status_code == 200
    payload["external_event_id"] = "QR-READ-2"
    payload["qr_token"] = body["qr_token"] + "bad"
    assert request("POST", "/api/v1/guard/bicycle-qr/read", role="GUARD", json=payload).status_code == 401
    assert request("DELETE", f"/api/v1/bicycles/{ids['bike']}/qr-credentials/{body['id']}").status_code == 204
    payload["qr_token"] = body["qr_token"]
    assert request("POST", "/api/v1/guard/bicycle-qr/read", role="GUARD", json=payload).status_code == 401
    with factory() as db:
        stored = db.scalar(select(BicycleQrCredential))
        assert stored.secret_hash != body["qr_token"]


def test_persistent_notifications_are_private_and_mark_read(qr_api):
    request, factory, _ = qr_api
    with factory() as db:
        user = db.scalar(select(User).where(User.email == "user@example.test"))
        db.add(Notification(recipient_user_id=user.id, notification_type="TEST", title="Test",
                            message="Private", dedupe_key="qr-test-notification"))
        db.commit()
        notification_id = db.scalar(select(Notification.id).where(Notification.dedupe_key == "qr-test-notification"))
        live = db.scalar(select(RealtimeEvent).where(
            RealtimeEvent.source_id == "qr-test-notification",
            RealtimeEvent.event_type == "notification.created",
        ))
        assert live is not None and live.user_id == user.id
    assert len(request("GET", "/api/v1/notifications").json()) == 1
    assert request("GET", "/api/v1/notifications", role="GUARD").json() == []
    assert request("POST", f"/api/v1/notifications/{notification_id}/read").status_code == 200
    assert request("POST", f"/api/v1/notifications/{notification_id}/read", role="GUARD").status_code == 404


def test_expired_qr_is_rejected_and_report_requires_admin(qr_api):
    request, factory, ids = qr_api
    issued = request("POST", f"/api/v1/bicycles/{ids['bike']}/qr-credentials", json={"valid_hours": 3})
    assert issued.status_code == 201
    with factory() as db:
        credential = db.scalar(select(BicycleQrCredential))
        credential.expires_at = datetime.now(UTC) - timedelta(minutes=1)
        db.commit()
    payload = {"qr_token": issued.json()["qr_token"], "external_event_id": "QR-EXPIRED",
               "parking_lot_id": ids["lot"], "access_point_id": ids["point"], "direction": "ENTRY"}
    assert request("POST", "/api/v1/guard/bicycle-qr/read", role="GUARD", json=payload).status_code == 401
    period = {"start": (datetime.now(UTC) - timedelta(days=1)).isoformat(),
              "end": datetime.now(UTC).isoformat()}
    query = urlencode(period)
    assert request("GET", f"/api/v1/admin/reports/operations?{query}", role="USER").status_code == 403
    assert request("GET", f"/api/v1/admin/reports/operations?{query}", role="ADMIN").status_code == 200


def test_reservation_notifications_expire_and_dedupe(qr_api):
    _request, factory, ids = qr_api
    now = datetime.now(UTC)
    with factory() as db:
        user = db.scalar(select(User).where(User.email == "user@example.test"))
        db.add_all([
            Reservation(parking_lot_id=ids["lot"], user_id=user.id, bicycle_id=ids["bike"],
                        starts_at=now + timedelta(minutes=10), ends_at=now + timedelta(minutes=20), status="CONFIRMED"),
            Reservation(parking_lot_id=ids["lot"], user_id=user.id, bicycle_id=ids["bike"],
                        starts_at=now - timedelta(hours=2), ends_at=now - timedelta(hours=1), status="CONFIRMED"),
        ])
        db.commit()
        result = run_notification_maintenance(db)
        assert result == {"upcoming": 1, "expired": 1}
        assert run_notification_maintenance(db) == {"upcoming": 0, "expired": 0}
        assert db.scalar(select(func.count()).select_from(Notification)) == 2
        assert db.scalar(select(func.count()).select_from(RealtimeEvent).where(
            RealtimeEvent.event_type == "notification.created")) == 2


def test_device_and_full_lot_operational_notices_reach_assigned_staff_once(qr_api):
    _request, factory, ids = qr_api
    with factory() as db:
        for _ in range(2):
            notify_operations(db, ids["lot"], "VIRTUAL_DEVICE_FAILURE", "Falla simulada",
                              "La cámara simulada no respondió.", "device-failure:test-1")
        db.commit()
        rows = list(db.scalars(select(Notification)))
        recipients = {db.get(User, row.recipient_user_id).email for row in rows}
        assert recipients == {"admin@example.test", "guard@example.test"}
        assert len(rows) == 2


def test_sse_actor_scope_and_last_event_cursor(qr_api):
    _request, factory, ids = qr_api
    with factory() as db:
        user = db.scalar(select(User).where(User.email == "user@example.test"))
        admin = db.scalar(select(User).where(User.email == "admin@example.test"))
        rows = [
            RealtimeEvent(event_type="reservation.created", source_type="test", source_id="sse-user-1",
                          parking_lot_id=ids["lot"], user_id=user.id, payload={"status": "CONFIRMED"}),
            RealtimeEvent(event_type="access.read", source_type="test", source_id="sse-other-user",
                          parking_lot_id=ids["lot"], user_id=admin.id, payload={"decision": "ALLOW"}),
            RealtimeEvent(event_type="barrier.changed", source_type="test", source_id="sse-lot",
                          parking_lot_id=ids["lot"], user_id=admin.id, payload={"state": "OPEN"}),
            RealtimeEvent(event_type="reservation.cancelled", source_type="test", source_id="sse-user-2",
                          parking_lot_id=ids["lot"], user_id=user.id, payload={"status": "CANCELLED"}),
        ]
        db.add_all(rows)
        db.commit()
        first_id, last_id = rows[0].id, rows[-1].id
        db.add(Notification(recipient_user_id=user.id, notification_type="TEST", title="Notice",
                            message="Visible only to recipient", dedupe_key="sse-recipient-notice"))
        db.commit()
        user_id = user.id

    async def capture(role_user_id, cursor):
        class Request:
            calls = 0

            async def is_disconnected(self):
                self.calls += 1
                return self.calls > 1

        with factory() as db:
            user = db.scalar(select(User).options(selectinload(User.roles)).where(User.id == role_user_id))
            response = await event_stream(Request(), AuthContext(user=user, token=None), db, 0, str(cursor))
            return [chunk.decode() if isinstance(chunk, bytes) else chunk
                    async for chunk in response.body_iterator]

    chunks = asyncio.run(capture(user_id, first_id))
    text = "".join(chunks)
    assert f"id: {last_id}" in text
    assert "reservation.cancelled" in text
    assert "event: notification" in text
    assert "event: notification" in text
    assert "sse-other-user" not in text
