import asyncio
import hashlib
import os
from datetime import UTC, datetime

import httpx
import jwt
import pytest
from sqlalchemy import create_engine, event, select
from sqlalchemy.orm import sessionmaker

os.environ.setdefault("DATABASE_URL", "sqlite://")
os.environ.setdefault("AUTH_SECRET_KEY", "test-only-secret-of-at-least-thirty-two-characters")

from app import cli
from app.config import settings
from app.db import Base
from app.main import app
from app.models import AccessEvent, Campus, ParkingLot, ParkingSession, Role, User
from app.security import get_db, hash_password


@pytest.fixture
def api(tmp_path):
    engine = create_engine(f"sqlite:///{tmp_path / 'auth.sqlite3'}", connect_args={"check_same_thread": False})

    @event.listens_for(engine, "connect")
    def enable_foreign_keys(connection, _record):
        connection.execute("PRAGMA foreign_keys=ON")

    Base.metadata.create_all(engine)
    factory = sessionmaker(bind=engine, expire_on_commit=False)
    with factory() as db:
        db.add_all([Role(name="USER"), Role(name="GUARD"), Role(name="ADMIN")])
        db.commit()

    def override_db():
        with factory() as db:
            yield db

    app.dependency_overrides[get_db] = override_db

    def request(method, path, *, token=None, json=None):
        async def send():
            async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as client:
                headers = {"Authorization": f"Bearer {token}"} if token else {}
                return await client.request(method, path, headers=headers, json=json)

        return asyncio.run(send())

    yield request, factory
    app.dependency_overrides.clear()
    engine.dispose()


def register(api, email="user@uct.cl", password="correct-password-123", full_name="Test User"):
    request, _ = api
    body = 10_000_000 + int(hashlib.sha256(email.encode()).hexdigest()[:8], 16) % 80_000_000
    factor = 2
    total = 0
    for digit in reversed(str(body)):
        total += int(digit) * factor
        factor = 2 if factor == 7 else factor + 1
    remainder = 11 - total % 11
    check_digit = "0" if remainder == 11 else "K" if remainder == 10 else str(remainder)
    rut = f"{body}-{check_digit}"
    return request("POST", "/api/v1/auth/register", json={
        "email": email, "password": password, "full_name": full_name,
        "rut": rut, "career": "Ingeniería de prueba",
    })


def login(api, email="user@uct.cl", password="correct-password-123"):
    request, _ = api
    return request("POST", "/api/v1/auth/login", json={"email": email, "password": password})


def test_register_login_me_and_logout(api):
    request, factory = api
    result = register(api)
    assert result.status_code == 201, result.text
    assert result.json()["roles"] == ["USER"]
    with factory() as db:
        assert db.scalar(select(User.password_hash)).startswith("$argon2id$")
    token = login(api).json()["access_token"]
    assert request("GET", "/api/v1/auth/me", token=token).json()["email"] == "user@uct.cl"
    assert request("GET", "/api/v1/users/me", token=token).status_code == 200
    assert request("POST", "/api/v1/auth/logout", token=token).status_code == 204
    assert request("GET", "/api/v1/auth/me", token=token).status_code == 401


def test_bad_password_rate_limit_and_unprivileged_access(api):
    request, _ = api
    register(api)
    assert login(api, password="wrong").status_code == 401
    for _ in range(4):
        login(api, password="wrong")
    assert login(api).status_code == 429
    assert request("GET", "/api/v1/users").status_code == 401


def test_invalid_expired_token_and_admin_registration_rejected(api):
    request, _ = api
    assert request("GET", "/api/v1/auth/me", token="invalid").status_code == 401
    expired = jwt.encode(
        {"sub": "1", "jti": "unknown", "iat": 1, "exp": 2, "iss": "uct-reservas"},
        settings.auth_secret_key, algorithm="HS256",
    )
    assert request("GET", "/api/v1/auth/me", token=expired).status_code == 401
    attempt = request("POST", "/api/v1/auth/register", json={
        "email": "admin@uct.cl", "password": "correct-password-123",
        "full_name": "Admin Attempt", "role": "ADMIN",
    })
    assert attempt.status_code == 422
    assert login(api, email="admin@uct.cl").status_code == 401


def test_role_and_ownership_enforced(api):
    request, factory = api
    register(api)
    register(api, email="other@uct.cl")
    token = login(api).json()["access_token"]
    with factory() as db:
        other = db.scalar(select(User).where(User.email == "other@uct.cl"))
        admin_role = db.scalar(select(Role).where(Role.name == "ADMIN"))
        admin = User(email="operator@uct.cl", full_name="Operator", password_hash=hash_password("operator-password-123"), roles=[admin_role])
        db.add(admin)
        db.commit()
        other_id = other.id
    assert request("GET", "/api/v1/users", token=token).status_code == 403
    assert request("PATCH", f"/api/v1/users/{other_id}", token=token, json={"full_name": "Changed"}).status_code == 403
    assert request("PATCH", f"/api/v1/users/{other_id}/role", token=token, json={"role": "ADMIN"}).status_code == 403
    admin_token = login(api, email="operator@uct.cl", password="operator-password-123").json()["access_token"]
    assert request("GET", "/api/v1/users", token=admin_token).status_code == 200
    changed = request("PATCH", f"/api/v1/users/{other_id}/role", token=admin_token, json={"role": "GUARD"})
    assert changed.status_code == 200 and changed.json()["roles"] == ["GUARD"]


def test_change_password_revokes_existing_token(api):
    request, _ = api
    register(api)
    token = login(api).json()["access_token"]
    result = request("POST", "/api/v1/auth/change-password", token=token, json={
        "current_password": "correct-password-123", "new_password": "new-correct-password-123",
    })
    assert result.status_code == 204
    assert request("GET", "/api/v1/auth/me", token=token).status_code == 401
    assert login(api).status_code == 401
    assert login(api, password="new-correct-password-123").status_code == 200


def test_visitor_persists_without_account(api):
    _, factory = api
    with factory() as db:
        campus = Campus(name="Campus Visitantes")
        db.add(campus)
        db.flush()
        lot = ParkingLot(campus_id=campus.id, name="Mixto", kind="PARKING", capacity=5, access_policy="MIXED", visitors_enabled=True)
        db.add(lot)
        db.flush()
        db.add(ParkingSession(
            parking_lot_id=lot.id, user_id=None, vehicle_id=None,
            observed_plate="AB-CD-12", normalized_plate="ABCD12",
            identity_type="VISITOR", entry_source="MANUAL",
            authorization_result="ALLOWED", entered_at=datetime.now(UTC),
        ))
        db.commit()
    with factory() as db:
        session = db.scalar(select(ParkingSession))
        assert session.user_id is None and session.vehicle_id is None
        assert session.normalized_plate == "ABCD12"


def test_user_resources_are_owner_scoped(api):
    request, _ = api
    register(api)
    register(api, email="other@uct.cl")
    own_token = login(api).json()["access_token"]
    other_token = login(api, email="other@uct.cl").json()["access_token"]
    vehicle = request("POST", "/api/v1/vehicles", token=own_token, json={"plate": "ab-cd-12"})
    assert vehicle.status_code == 201 and vehicle.json()["plate"] == "ABCD12"
    vehicle_id = vehicle.json()["id"]
    assert request("GET", "/api/v1/vehicles", token=other_token).json() == []
    assert request("PATCH", f"/api/v1/vehicles/{vehicle_id}", token=other_token, json={"is_active": False}).status_code == 404
    bicycle = request("POST", "/api/v1/bicycles", token=own_token, json={"identifier": "BIKE-1"})
    assert bicycle.status_code == 201
    assert request("GET", "/api/v1/bicycles", token=other_token).json() == []
    assert request("GET", "/api/v1/reservations/mine", token=own_token).json() == []


def test_guard_assignment_and_decision_permission(api):
    request, factory = api
    register(api, email="guard@uct.cl")
    with factory() as db:
        admin_role = db.scalar(select(Role).where(Role.name == "ADMIN"))
        admin = User(email="admin@uct.cl", full_name="Admin", password_hash=hash_password("admin-password-123"), roles=[admin_role])
        campus = Campus(name="Guard Campus")
        db.add_all([admin, campus])
        db.flush()
        lot = ParkingLot(campus_id=campus.id, name="Guard Lot", kind="PARKING", capacity=5, access_policy="GUARDED")
        other_lot = ParkingLot(campus_id=campus.id, name="Other Lot", kind="PARKING", capacity=5, access_policy="GUARDED")
        db.add_all([lot, other_lot])
        db.flush()
        pending = AccessEvent(parking_lot_id=lot.id, source="MOCK", direction="ENTRY", observed_plate="ABCD12", observed_at=datetime.now(UTC), authorization_result="PENDING")
        db.add(pending)
        db.commit()
        guard_id = db.scalar(select(User.id).where(User.email == "guard@uct.cl"))
        lot_id, other_id, event_id = lot.id, other_lot.id, pending.id
    admin_token = login(api, email="admin@uct.cl", password="admin-password-123").json()["access_token"]
    role_change = request("PATCH", f"/api/v1/users/{guard_id}/role", token=admin_token, json={"role": "GUARD"})
    assert role_change.status_code == 200
    guard_token = login(api, email="guard@uct.cl").json()["access_token"]
    assert request("GET", f"/api/v1/guard/parking-lots/{lot_id}/occupancy", token=guard_token).status_code == 403
    assert request("PUT", f"/api/v1/guard-assignments/{lot_id}/{guard_id}", token=admin_token, json={"can_approve_exceptions": False}).status_code == 200
    assert request("GET", f"/api/v1/guard/parking-lots/{lot_id}/occupancy", token=guard_token).json()["occupied"] == 0
    assert request("GET", f"/api/v1/guard/parking-lots/{other_id}/access-events", token=guard_token).status_code == 403
    decision_path = f"/api/v1/guard/parking-lots/{lot_id}/access-events/{event_id}/decision"
    assert request("POST", decision_path, token=guard_token, json={"result": "APPROVED", "reason": "Authorized visit"}).status_code == 403
    request("PUT", f"/api/v1/guard-assignments/{lot_id}/{guard_id}", token=admin_token, json={"can_approve_exceptions": True})
    assert request("POST", decision_path, token=guard_token, json={"result": "APPROVED", "reason": "Authorized visit"}).status_code == 201
    assert request("POST", decision_path, token=guard_token, json={"result": "APPROVED", "reason": "Duplicate decision"}).status_code == 409
    assert request("GET", "/api/v1/audit-logs", token=guard_token).status_code == 403
    assert request("GET", "/api/v1/audit-logs", token=admin_token).status_code == 200


def test_bootstrap_admin_only_once(api, monkeypatch):
    _, factory = api
    monkeypatch.setattr(cli, "SessionLocal", factory)
    answers = iter(["first-admin@uct.cl", "First Admin"])
    monkeypatch.setattr("builtins.input", lambda _prompt: next(answers))
    monkeypatch.setattr(cli.getpass, "getpass", lambda _prompt: "admin-password-123")
    cli.bootstrap_admin()
    with factory() as db:
        user = db.scalar(select(User).where(User.email == "first-admin@uct.cl"))
        assert any(role.name == "ADMIN" for role in user.roles)
        assert user.password_hash.startswith("$argon2id$")
    with pytest.raises(SystemExit, match="already exists"):
        cli.bootstrap_admin()


def test_cannot_remove_last_active_admin(api):
    request, factory = api
    with factory() as db:
        admin_role = db.scalar(select(Role).where(Role.name == "ADMIN"))
        user = User(email="sole-admin@uct.cl", full_name="Sole Admin", password_hash=hash_password("admin-password-123"), roles=[admin_role])
        db.add(user)
        db.commit()
        user_id = user.id
    token = login(api, email="sole-admin@uct.cl", password="admin-password-123").json()["access_token"]
    result = request("PATCH", f"/api/v1/users/{user_id}/role", token=token, json={"role": "USER"})
    assert result.status_code == 409
