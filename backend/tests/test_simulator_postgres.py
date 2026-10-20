"""Opt-in real PostgreSQL concurrency check using a fresh isolated test schema."""

import asyncio
import os
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, time, timedelta
from uuid import uuid4

import httpx
import pytest
from sqlalchemy import create_engine, func, select, text
from sqlalchemy.orm import sessionmaker

from app.db import Base
from app.integrations.hikvision import MockHikvisionAdapter
from app.main import app
from app.models import (
    AccessPoint,
    Campus,
    GuardAssignment,
    OccupancySnapshot,
    ParkingLot,
    ParkingSchedule,
    ParkingSession,
    RealtimeEvent,
    Reservation,
    Role,
    User,
    Vehicle,
)
from app.security import get_db, hash_password, issue_token


@pytest.mark.skipif(os.getenv("UCT_RUN_POSTGRES_TESTS") != "1", reason="Set UCT_RUN_POSTGRES_TESTS=1")
def test_concurrent_confirmations_never_exceed_postgres_capacity():
    url = os.getenv("UCT_TEST_DATABASE_URL")
    if not url or "postgresql" not in url:
        pytest.skip("Set UCT_TEST_DATABASE_URL to an isolated PostgreSQL test database")
    schema = "uct_phase8_" + uuid4().hex[:12]
    admin_engine = create_engine(url)
    with admin_engine.begin() as connection:
        connection.execute(text(f"CREATE SCHEMA {schema}"))
    engine = create_engine(url, connect_args={"options": f"-csearch_path={schema}"}, pool_size=5)
    factory = sessionmaker(bind=engine, expire_on_commit=False)
    try:
        Base.metadata.create_all(engine)
        with factory() as db:
            roles = {name: Role(name=name) for name in ("GUARD", "MANAGER", "ADMIN", "USER")}
            db.add_all(roles.values())
            db.flush()
            guard = User(email="phase8-guard@uct.cl", full_name="Phase 8 guard",
                         password_hash=hash_password("temporary-test-password"), roles=[roles["GUARD"]])
            manager = User(email="phase10-manager@uct.cl", full_name="Phase 10 manager",
                           password_hash=hash_password("temporary-test-password"), roles=[roles["MANAGER"]])
            admin = User(email="phase10-admin@uct.cl", full_name="Phase 10 admin",
                         password_hash=hash_password("temporary-test-password"), roles=[roles["ADMIN"]])
            user_a = User(email="phase10-user-a@uct.cl", full_name="Reservation user A",
                          password_hash=hash_password("temporary-test-password"), roles=[roles["USER"]])
            user_b = User(email="phase10-user-b@uct.cl", full_name="Reservation user B",
                          password_hash=hash_password("temporary-test-password"), roles=[roles["USER"]])
            db.add_all([guard, manager, admin, user_a, user_b])
            db.flush()
            tokens = {"GUARD": issue_token(db, guard)[0], "MANAGER": issue_token(db, manager)[0],
                      "ADMIN": issue_token(db, admin)[0], "USER_A": issue_token(db, user_a)[0],
                      "USER_B": issue_token(db, user_b)[0]}
            campus = Campus(name="Temporary PostgreSQL campus")
            db.add(campus)
            db.flush()
            lot = ParkingLot(campus_id=campus.id, name="Temporary capacity test",
                             kind="PARKING", capacity=1, access_policy="OPEN", visitors_enabled=True,
                             reservations_enabled=True, reservable_capacity=1)
            db.add(lot)
            db.flush()
            point = AccessPoint(parking_lot_id=lot.id, name="Temporary gate", direction="BIDIRECTIONAL")
            db.add(point)
            db.flush()
            db.add_all(ParkingSchedule(parking_lot_id=lot.id, day_of_week=day,
                                       opens_at=time(0), closes_at=time(0), spans_next_day=True)
                       for day in range(7))
            db.add(GuardAssignment(guard_user_id=guard.id, parking_lot_id=lot.id))
            other_lot = ParkingLot(campus_id=campus.id, name="Unassigned lot",
                                   kind="PARKING", capacity=4, access_policy="OPEN", visitors_enabled=True)
            db.add(other_lot)
            vehicles = [Vehicle(user_id=user_a.id, plate="AA1234"),
                        Vehicle(user_id=user_b.id, plate="BB1234")]
            db.add_all(vehicles)
            db.commit()
            lot_id, point_id = lot.id, point.id
            vehicle_ids = [vehicle.id for vehicle in vehicles]
            manager_id, other_lot_id = manager.id, other_lot.id
            user_a_id = user_a.id

        def override_db():
            with factory() as db:
                yield db

        app.dependency_overrides[get_db] = override_db
        app.state.hikvision_adapter = MockHikvisionAdapter()

        def send(method, path, body=None, role="GUARD", token_override=None):
            async def call():
                async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app),
                                              base_url="http://phase8") as client:
                    return await client.request(method, path, json=body,
                                                headers={"Authorization": f"Bearer {token_override or tokens[role]}"})
            return asyncio.run(call())

        login = send("POST", "/api/v1/auth/login", {"email": "phase10-manager@uct.cl",
                                                       "password": "temporary-test-password"},
                     token_override="")
        assert login.status_code == 200
        assigned = send("PUT", f"/api/v1/manager-assignments/{lot_id}/{manager_id}", {
            "can_view_operations": True, "can_view_reports": True,
            "can_adjust_occupancy": True,
        }, role="ADMIN")
        assert assigned.status_code == 200

        # PostgreSQL serializes overlapping reservations per lot; the reserved pool cannot be oversold.
        start = (datetime.now(UTC) + timedelta(hours=2)).replace(second=0, microsecond=0)
        end = start + timedelta(hours=1)
        with ThreadPoolExecutor(max_workers=2) as pool:
            futures = [pool.submit(send, "POST", "/api/v1/reservations", {
                "parking_lot_id": lot_id, "vehicle_id": vehicle_id,
                "starts_at": start.isoformat(), "ends_at": end.isoformat(),
            }, role=token_role) for vehicle_id, token_role in zip(vehicle_ids, ("USER_A", "USER_B"), strict=True)]
            reservation_results = [future.result() for future in futures]
        assert sorted(result.status_code for result in reservation_results) == [201, 409], [r.text for r in reservation_results]

        # The manager sees only its assigned lot and needs explicit report permission.
        assigned = send("GET", "/api/v1/manager/parking-lots", role="MANAGER")
        assert assigned.status_code == 200 and [row["id"] for row in assigned.json()] == [lot_id]
        report = send("GET", f"/api/v1/manager/parking-lots/{lot_id}/report", role="MANAGER")
        assert report.status_code == 200
        assert send("GET", f"/api/v1/manager/parking-lots/{other_lot_id}/occupancy", role="MANAGER").status_code == 403
        adjustment = send("POST", f"/api/v1/manager/parking-lots/{lot_id}/occupancy-adjustments", {
            "count": 0, "reason": "Validación PostgreSQL",
        }, role="MANAGER")
        assert adjustment.status_code == 201
        assert send("GET", "/api/v1/admin/reservations", role="MANAGER").status_code == 403
        assert send("GET", "/api/v1/admin/reservations", role="ADMIN").status_code == 200

        # Reserved registered vehicle: reservation authorizes the entry and the session consumes it.
        with factory() as db:
            registered_reservation = Reservation(
                parking_lot_id=lot_id, user_id=user_a_id, vehicle_id=vehicle_ids[0],
                starts_at=datetime.now(UTC) - timedelta(minutes=5),
                ends_at=datetime.now(UTC) + timedelta(hours=1), status="CONFIRMED",
            )
            db.add(registered_reservation)
            db.commit()
            registered_reservation_id = registered_reservation.id
        registered_entry = send("POST", "/api/v1/simulator/lpr-events", {
            "external_event_id": uuid4().hex, "parking_lot_id": lot_id,
            "access_point_id": point_id, "direction": "ENTRY", "observed_plate": "AA1234",
        })
        assert registered_entry.status_code == 201 and registered_entry.json()["decision"] == "ALLOW"
        registered_confirmation = send("POST", f"/api/v1/simulator/events/{registered_entry.json()['id']}/confirm-passage")
        assert registered_confirmation.status_code == 200 and registered_confirmation.json()["occupancy"] == 1
        with factory() as db:
            used = db.get(Reservation, registered_reservation_id)
            active = db.scalar(select(ParkingSession).where(ParkingSession.reservation_id == registered_reservation_id))
            assert used.status == "USED" and active.user_id == user_a_id
            entry_snapshot = db.scalar(select(OccupancySnapshot).where(
                OccupancySnapshot.access_event_id == registered_entry.json()["id"],
            ))
            assert entry_snapshot.count == 1
        registered_exit = send("POST", "/api/v1/simulator/lpr-events", {
            "external_event_id": uuid4().hex, "parking_lot_id": lot_id,
            "access_point_id": point_id, "direction": "EXIT", "observed_plate": "AA1234",
        })
        assert registered_exit.status_code == 201 and registered_exit.json()["decision"] == "ALLOW"
        registered_exit_confirmation = send("POST", f"/api/v1/simulator/events/{registered_exit.json()['id']}/confirm-passage")
        assert registered_exit_confirmation.status_code == 200 and registered_exit_confirmation.json()["occupancy"] == 0
        report_start = (datetime.now(UTC) - timedelta(minutes=5)).isoformat()
        report_end = (datetime.now(UTC) + timedelta(minutes=5)).isoformat()
        historical = send("GET", f"/api/v1/admin/reports/operations?start={report_start.replace('+', '%2B')}&end={report_end.replace('+', '%2B')}&parking_lot_id={lot_id}", role="ADMIN")
        assert historical.status_code == 200
        assert historical.json()["utilization"]["snapshots_recorded"] == 2
        assert historical.json()["utilization"]["maximum_utilization_percent"] == 100.0
        with factory() as db:
            assert db.scalar(select(func.count()).select_from(OccupancySnapshot)) == 2
            assert db.scalar(select(func.count()).select_from(RealtimeEvent).where(
                RealtimeEvent.parking_lot_id == lot_id,
                RealtimeEvent.event_type.in_(("access.read", "access.passage_confirmed", "occupancy.changed", "barrier.changed")),
            )) >= 6

        ids = []
        for plate in ("AA-BB-11", "BB-CC-22"):
            response = send("POST", "/api/v1/simulator/lpr-events", {
                "external_event_id": uuid4().hex, "parking_lot_id": lot_id,
                "access_point_id": point_id, "direction": "ENTRY", "observed_plate": plate,
            })
            assert response.status_code == 201, response.text
            assert response.json()["decision"] == "ALLOW"
            ids.append(response.json()["id"])

        with ThreadPoolExecutor(max_workers=2) as pool:
            futures = [pool.submit(send, "POST", f"/api/v1/simulator/events/{event_id}/confirm-passage")
                       for event_id in ids]
            results = [future.result() for future in futures]
        assert sorted(result.status_code for result in results) == [200, 409], [r.text for r in results]
        with factory() as db:
            active = list(db.scalars(select(ParkingSession).where(ParkingSession.exited_at.is_(None))))
            assert len(active) == 1
            winning_plate = active[0].normalized_plate
            assert active[0].user_id is None and active[0].vehicle_id is None
            assert db.scalar(select(func.count()).select_from(Reservation)) == 2
        exit_reading = send("POST", "/api/v1/simulator/lpr-events", {
            "external_event_id": uuid4().hex, "parking_lot_id": lot_id,
            "access_point_id": point_id, "direction": "EXIT", "observed_plate": winning_plate,
        })
        assert exit_reading.status_code == 201 and exit_reading.json()["decision"] == "ALLOW"
        exit_confirmation = send("POST", f"/api/v1/simulator/events/{exit_reading.json()['id']}/confirm-passage")
        assert exit_confirmation.status_code == 200 and exit_confirmation.json()["occupancy"] == 0

        # An entry-only site cannot fabricate an exit or release occupancy without a confirmed exit.
        with factory() as db:
            entry_only = AccessPoint(parking_lot_id=lot_id, name="Entry-only camera", direction="ENTRY")
            db.add(entry_only)
            db.commit()
            entry_only_id = entry_only.id
        entry_reading = send("POST", "/api/v1/simulator/lpr-events", {
            "external_event_id": uuid4().hex, "parking_lot_id": lot_id,
            "access_point_id": entry_only_id, "direction": "ENTRY", "observed_plate": "CCDD22",
        })
        assert entry_reading.status_code == 201 and entry_reading.json()["decision"] == "ALLOW"
        entry_confirmed = send("POST", f"/api/v1/simulator/events/{entry_reading.json()['id']}/confirm-passage")
        assert entry_confirmed.status_code == 200 and entry_confirmed.json()["occupancy"] == 1
        forbidden_exit = send("POST", "/api/v1/simulator/lpr-events", {
            "external_event_id": uuid4().hex, "parking_lot_id": lot_id,
            "access_point_id": entry_only_id, "direction": "EXIT", "observed_plate": "CCDD22",
        })
        assert forbidden_exit.status_code == 201 and forbidden_exit.json()["decision"] == "DENY"
        with factory() as db:
            active = db.scalar(select(func.count()).select_from(ParkingSession).where(ParkingSession.exited_at.is_(None)))
            assert active == 1
    finally:
        app.dependency_overrides.pop(get_db, None)
        engine.dispose()
        # Only the schema generated above is removed. Public application data and the volume remain intact.
        with admin_engine.begin() as connection:
            connection.execute(text(f"DROP SCHEMA {schema} CASCADE"))
        admin_engine.dispose()
