from datetime import UTC, datetime, time, timedelta

from sqlalchemy import select

from app.integrations.hikvision import MockHikvisionAdapter
from app.models import (
    AccessEvent,
    AccessPoint,
    BicycleQrCredential,
    Campus,
    ParkingLot,
    ParkingSchedule,
    ParkingSession,
    SimulationActor,
    SimulationRun,
)
from app.services.autonomous_simulator import advance_one_tick

pytest_plugins = ("test_assets",)


def setup_lot(factory, *, bidirectional=True):
    with factory() as db:
        campus = Campus(name="Autonomous simulation campus")
        db.add(campus)
        db.flush()
        lot = ParkingLot(campus_id=campus.id, name="Autonomous simulation lot", kind="PARKING",
                         capacity=5, access_policy="OPEN", visitors_enabled=True)
        db.add(lot)
        db.flush()
        db.add(AccessPoint(parking_lot_id=lot.id, name="Mock entrance", direction="ENTRY"))
        if bidirectional:
            db.add(AccessPoint(parking_lot_id=lot.id, name="Mock exit", direction="EXIT"))
        db.add_all(ParkingSchedule(parking_lot_id=lot.id, day_of_week=day,
                                   opens_at=time(0), closes_at=time(0), spans_next_day=True)
                   for day in range(7))
        db.commit()
        return lot.id


def setup_bicycle_lot(factory):
    with factory() as db:
        campus = Campus(name="Autonomous bicycle simulation campus")
        db.add(campus)
        db.flush()
        lot = ParkingLot(campus_id=campus.id, name="Autonomous bicycle lot", kind="BICYCLE",
                         capacity=8, access_policy="OPEN", visitors_enabled=True)
        db.add(lot)
        db.flush()
        db.add_all([
            AccessPoint(parking_lot_id=lot.id, name="Bicycle entrance", direction="ENTRY"),
            AccessPoint(parking_lot_id=lot.id, name="Bicycle exit", direction="EXIT"),
        ])
        db.add_all(ParkingSchedule(parking_lot_id=lot.id, day_of_week=day,
                                   opens_at=time(0), closes_at=time(0), spans_next_day=True)
                   for day in range(7))
        db.commit()
        return lot.id


def test_autonomous_run_uses_real_access_flow_and_records_visitor(asset_api):
    request, factory = asset_api
    lot_id = setup_lot(factory)
    response = request("POST", "/api/v1/admin/simulator/start", role="ADMIN", json={
        "parking_lot_id": lot_id, "scenario": "VISITORS", "seed": 808, "max_movements": 1,
    })
    assert response.status_code == 201, response.text
    run_id = response.json()["run"]["id"]
    adapter = MockHikvisionAdapter()
    now = datetime.now(UTC)
    assert advance_one_tick(run_id, adapter, at=now, session_factory=factory)
    with factory() as db:
        actor = db.scalar(select(SimulationActor).where(SimulationActor.run_id == run_id))
        assert actor.world_state == "ENTRY_PENDING"
        assert db.scalar(select(AccessEvent).where(AccessEvent.id == actor.last_access_event_id)).passage_confirmed_at is None

    assert advance_one_tick(run_id, adapter, at=now + timedelta(seconds=1), session_factory=factory)
    with factory() as db:
        actor = db.scalar(select(SimulationActor).where(SimulationActor.run_id == run_id))
        event = db.get(AccessEvent, actor.last_access_event_id)
        session = db.scalar(select(ParkingSession).where(ParkingSession.id == event.parking_session_id))
        assert actor.world_state == "INSIDE"
        assert event.passage_confirmed_at is not None
        assert event.raw_payload["simulator_run_key"]
        assert session.user_id is None and session.vehicle_id is None
        leave = actor.planned_departure_at + timedelta(seconds=1)

    assert advance_one_tick(run_id, adapter, at=leave, session_factory=factory)
    with factory() as db:
        actor = db.scalar(select(SimulationActor).where(SimulationActor.run_id == run_id))
        assert actor.world_state == "EXIT_PENDING"
        exit_event = db.get(AccessEvent, actor.last_access_event_id)
        assert exit_event.direction == "EXIT"
        assert exit_event.passage_confirmed_at is None

    assert advance_one_tick(run_id, adapter, at=leave + timedelta(seconds=1), session_factory=factory)
    with factory() as db:
        actor = db.scalar(select(SimulationActor).where(SimulationActor.run_id == run_id))
        assert actor.world_state == "OUTSIDE"
        assert db.scalar(select(ParkingSession).where(
            ParkingSession.normalized_plate == actor.plate, ParkingSession.exited_at.is_(None))) is None


def test_entry_only_world_exit_does_not_fabricate_camera_event(asset_api):
    request, factory = asset_api
    lot_id = setup_lot(factory, bidirectional=False)
    response = request("POST", "/api/v1/admin/simulator/start", role="ADMIN", json={
        "parking_lot_id": lot_id, "scenario": "ENTRY_ONLY", "seed": 91, "max_movements": 1,
    })
    assert response.status_code == 201, response.text
    run_id = response.json()["run"]["id"]
    adapter = MockHikvisionAdapter()
    now = datetime.now(UTC)
    advance_one_tick(run_id, adapter, at=now, session_factory=factory)
    advance_one_tick(run_id, adapter, at=now + timedelta(seconds=1), session_factory=factory)
    with factory() as db:
        actor = db.scalar(select(SimulationActor).where(SimulationActor.run_id == run_id))
        leave = actor.planned_departure_at + timedelta(seconds=1)
    advance_one_tick(run_id, adapter, at=leave, session_factory=factory)
    with factory() as db:
        actor = db.scalar(select(SimulationActor).where(SimulationActor.run_id == run_id))
        events = list(db.scalars(select(AccessEvent).where(
            AccessEvent.raw_payload["simulator_run_key"].as_string() == response.json()["run"]["run_key"])))
        assert actor.world_state == "OUTSIDE"
        assert actor.last_error == "WORLD_EXIT_UNOBSERVED"
        assert [event.direction for event in events] == ["ENTRY"]
        assert db.scalar(select(ParkingSession).where(
            ParkingSession.normalized_plate == actor.plate, ParkingSession.exited_at.is_(None))) is not None


def test_simulation_controls_are_admin_only_and_pause_resume_stop(asset_api):
    request, factory = asset_api
    lot_id = setup_lot(factory)
    assert request("GET", "/api/v1/admin/simulator", role=None).status_code == 401
    assert request("GET", "/api/v1/admin/simulator", role="USER").status_code == 403
    started = request("POST", "/api/v1/admin/simulator/start", role="ADMIN", json={"parking_lot_id": lot_id})
    run_id = started.json()["run"]["id"]
    assert request("POST", f"/api/v1/admin/simulator/{run_id}/pause", role="ADMIN").json()["status"] == "PAUSED"
    assert request("POST", f"/api/v1/admin/simulator/{run_id}/resume", role="ADMIN").json()["status"] == "RUNNING"
    assert request("POST", f"/api/v1/admin/simulator/{run_id}/stop", role="ADMIN").json()["status"] == "STOPPED"
    with factory() as db:
        run = db.get(SimulationRun, run_id)
        assert run.status == "STOPPED"


def test_start_requires_active_entry_access_point(asset_api):
    request, factory = asset_api
    lot_id = setup_lot(factory)
    with factory() as db:
        entry = db.scalar(select(AccessPoint).where(
            AccessPoint.parking_lot_id == lot_id, AccessPoint.direction == "ENTRY"))
        entry.is_active = False
        db.commit()
    response = request("POST", "/api/v1/admin/simulator/start", role="ADMIN", json={
        "parking_lot_id": lot_id, "scenario": "NORMAL", "max_movements": 1,
    })
    assert response.status_code == 422
    assert "punto de acceso de entrada activo" in response.json()["detail"]


def test_autonomous_bicycle_uses_mock_credential_and_real_bicycle_session(asset_api):
    request, factory = asset_api
    lot_id = setup_bicycle_lot(factory)
    started = request("POST", "/api/v1/admin/simulator/start", role="ADMIN", json={
        "parking_lot_id": lot_id, "scenario": "BICYCLE_HIGH_DEMAND", "seed": 17, "max_movements": 1,
    })
    assert started.status_code == 201, started.text
    run_id = started.json()["run"]["id"]
    adapter = MockHikvisionAdapter()
    now = datetime.now(UTC)
    assert advance_one_tick(run_id, adapter, at=now, session_factory=factory)
    with factory() as db:
        actor = db.scalar(select(SimulationActor).where(SimulationActor.run_id == run_id))
        event = db.get(AccessEvent, actor.last_access_event_id)
        credential = db.get(BicycleQrCredential, actor.bicycle_credential_id)
        assert event.raw_payload["credential_type"] == "BICYCLE"
        assert credential.simulator_run_key == db.get(SimulationRun, run_id).run_key
        assert credential.simulator_actor_id == actor.id and credential.secret_hash
        assert event.bicycle_id is None
        assert event.observed_plate.startswith("MOCK-BIKE-")
    assert advance_one_tick(run_id, adapter, at=now + timedelta(seconds=1), session_factory=factory)
    with factory() as db:
        actor = db.scalar(select(SimulationActor).where(SimulationActor.run_id == run_id))
        session = db.scalar(select(ParkingSession).where(ParkingSession.normalized_plate == actor.bicycle_identifier))
        assert actor.world_state == "INSIDE"
        assert session.bicycle_id is None and session.vehicle_id is None and session.user_id is None
        assert session.identity_type == "VISITOR"
