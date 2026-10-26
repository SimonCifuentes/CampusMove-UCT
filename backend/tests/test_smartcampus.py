"""Smart Campus contract and identity-isolation tests; no institutional HTTP traffic."""

import asyncio
import os
from datetime import UTC, datetime, time, timedelta
from uuid import uuid4

import pytest
from sqlalchemy import create_engine, select, text
from sqlalchemy.orm import selectinload, sessionmaker
from starlette.requests import Request

from app.db import Base
from app.integrations.hikvision import (
    HikCentralAdapter,
    MockHikvisionAdapter,
    build_hikvision_adapter,
)
from app.integrations.smartcampus import (
    AssociationLevel,
    OperationalDirection,
    PlateInformation,
    SmartCampusAdapter,
    SmartCampusNotConfigured,
    normalize_observation,
)
from app.models import (
    AccessEvent,
    AccessPoint,
    AuditLog,
    BarrierCommand,
    Campus,
    ManagerAssignment,
    OccupancyObservation,
    ParkingLot,
    ParkingSchedule,
    ParkingSession,
    RealtimeEvent,
    SimulationActor,
    SimulationRun,
    User,
    Vehicle,
)
from app.services.smartcampus_events import persist_observation
from app.services.smartcampus_occupancy import recompute_estimate
from app.services.smartcampus_simulation import deliver_due_observations, observe_world_transition
from app.services.autonomous_simulator import advance_one_tick
from app.security import AuthContext

pytest_plugins = ("test_assets",)


def sample(plate="RX...98", **changes):
    payload = {
        "fecha": "2026-10-21T11:25:52-03:00",
        "punto": "CSF11",
        "acceso": "ANPR 01",
        "sentido": "acercandose",
        "patente": plate,
    }
    payload.update(changes)
    return payload


def test_institutional_contract_classifies_complete_masked_and_null():
    masked = normalize_observation(sample())
    assert masked.plate_information is PlateInformation.MASKED
    assert masked.displayed_plate == "RX...98"
    assert masked.normalized_plate is None
    assert masked.association_level is AssociationLevel.POSSIBLE

    missing = normalize_observation(sample(None))
    assert missing.plate_information is PlateInformation.NULL
    assert missing.displayed_plate is None and missing.normalized_plate is None

    complete = normalize_observation(sample("ab-cd.12"))
    assert complete.plate_information is PlateInformation.COMPLETE
    assert complete.normalized_plate == "ABCD12"


def test_direction_requires_explicit_mapping_and_fingerprint_is_stable():
    payload = sample()
    event = normalize_observation(payload)
    assert event.operational_direction is OperationalDirection.UNKNOWN
    assert normalize_observation(payload).event_fingerprint == event.event_fingerprint
    mapped = normalize_observation(payload, configured_directions={"ACERCANDOSE": "ENTRY"})
    assert mapped.operational_direction is OperationalDirection.ENTRY
    assert normalize_observation(sample(sentido="alejandose"),
                                 configured_directions={"acercandose": "ENTRY"}).operational_direction is OperationalDirection.UNKNOWN


def test_adapter_never_connects_without_final_contract_and_preserves_other_modes():
    smart = SmartCampusAdapter(mode="smartcampus_readonly")
    assert smart.network_enabled is False
    assert smart.physical_control_enabled is False
    with pytest.raises(SmartCampusNotConfigured):
        smart.fetch_events()
    assert isinstance(build_hikvision_adapter("mock"), MockHikvisionAdapter)
    assert isinstance(build_hikvision_adapter("smartcampus_mock"), SmartCampusAdapter)
    assert isinstance(build_hikvision_adapter("smartcampus_readonly"), SmartCampusAdapter)
    assert isinstance(build_hikvision_adapter("hikcentral_readonly"), HikCentralAdapter)


def facility(factory):
    with factory() as db:
        campus = Campus(name="Smart Campus Test")
        db.add(campus)
        db.flush()
        lot = ParkingLot(campus_id=campus.id, name="CSF Parking", kind="PARKING", capacity=10,
                         access_policy="OPEN", visitors_enabled=True, operational_status="OPEN")
        db.add(lot)
        db.flush()
        point = AccessPoint(parking_lot_id=lot.id, name="ANPR 01", code="CSF11", direction="ENTRY",
                            integration_config={"smartcampus": {"direction_map": {
                                "acercandose": "ENTRY", "alejandose": "EXIT",
                            }}})
        db.add(point)
        db.add_all(ParkingSchedule(parking_lot_id=lot.id, day_of_week=day,
                                   opens_at=time(0), closes_at=time(0), spans_next_day=True)
                   for day in range(7))
        user = db.scalar(select(User).where(User.email == "user@uct.cl"))
        vehicle = Vehicle(user_id=user.id, plate="ABCD12", vehicle_type="CAR")
        db.add(vehicle)
        db.commit()
        return lot.id, point.id, user.id, vehicle.id


def test_masked_and_null_events_are_persisted_without_any_identity(asset_api):
    _, factory = asset_api
    lot_id, point_id, user_id, vehicle_id = facility(factory)
    adapter = SmartCampusAdapter(mode="smartcampus_mock", allow_full_plate_identity=True)
    with factory() as db:
        masked = persist_observation(db, parking_lot_id=lot_id, access_point_id=point_id,
                                     payload=sample("AB...12"), adapter=adapter)
        db.commit()
        assert masked.observed_plate == "AB...12"
        assert masked.direction == "ENTRY"
        assert masked.vehicle_id is None and masked.user_id is None
        assert masked.reservation_id is None and masked.authorization_result == "OBSERVED_ONLY"
        assert masked.raw_payload["plate_information"] == "MASKED"
        assert persist_observation(db, parking_lot_id=lot_id, access_point_id=point_id,
                                   payload=sample("AB...12"), adapter=adapter).id == masked.id

        missing = persist_observation(db, parking_lot_id=lot_id, access_point_id=point_id,
                                      payload=sample(None), adapter=adapter)
        db.commit()
        assert missing.reading_status == "UNREADABLE"
        assert missing.observed_plate is None and missing.vehicle_id is None and missing.user_id is None
        assert missing.raw_payload["punto"] == "CSF11"
        assert db.get(Vehicle, vehicle_id).user_id == user_id
        assert db.scalar(select(AccessEvent.id).where(AccessEvent.id == masked.id)) is not None
        assert db.scalar(select(ParkingSession.id)) is None
        assert db.scalar(select(BarrierCommand.id)) is None


def test_full_plate_requires_authorized_source_and_uses_exact_match_only(asset_api):
    _, factory = asset_api
    lot_id, point_id, user_id, vehicle_id = facility(factory)
    denied_source = SmartCampusAdapter(mode="smartcampus_readonly", allow_full_plate_identity=False)
    approved_source = SmartCampusAdapter(mode="smartcampus_readonly", allow_full_plate_identity=True)
    with factory() as db:
        untrusted = persist_observation(db, parking_lot_id=lot_id, access_point_id=point_id,
                                        payload=sample("AB-CD.12"), adapter=denied_source)
        db.commit()
        assert untrusted.normalized_plate is None
        assert untrusted.vehicle_id is None and untrusted.user_id is None

        identified = persist_observation(db, parking_lot_id=lot_id, access_point_id=point_id,
                                         payload=sample("AB-CD.12", acceso="ANPR 02"), adapter=approved_source)
        db.commit()
        assert identified.normalized_plate == "ABCD12"
        assert identified.vehicle_id == vehicle_id and identified.user_id == user_id
        assert identified.authorization_result == "ALLOW"
        assert identified.command_status is None
        assert db.scalar(select(ParkingSession.id)) is None
        assert db.scalar(select(BarrierCommand.id)) is None


def test_smartcampus_mock_endpoint_persists_synthetic_events_separately(asset_api):
    request, factory = asset_api
    lot_id, point_id, _user_id, _vehicle_id = facility(factory)
    with factory() as db:
        manager = db.scalar(select(User).where(User.email == "manager@uct.cl"))
        db.add(ManagerAssignment(manager_user_id=manager.id, parking_lot_id=lot_id,
                                 can_view_operations=True))
        db.commit()
    from app.main import app

    original = app.state.hikvision_adapter
    app.state.hikvision_adapter = SmartCampusAdapter(mode="smartcampus_mock")
    try:
        result = request("POST", "/api/v1/integrations/smartcampus/mock-events", role="ADMIN",
                         json={"parking_lot_id": lot_id, "access_point_id": point_id})
        assert result.status_code == 201, result.text
        body = result.json()
        assert body["source"] == "SMART_CAMPUS_MOCK" and body["persisted"] == 3
        assert {item["plate_information"] for item in body["events"]} == {"COMPLETE", "MASKED", "NULL"}
        assert all(item["user_id"] is None and item["vehicle_id"] is None for item in body["events"])
        occupancy = request("GET", f"/api/v1/integrations/smartcampus/occupancy?parking_lot_id={lot_id}",
                            role="ADMIN")
        assert occupancy.status_code == 200
        assert occupancy.json()["estimated_occupancy"] == 1
        assert occupancy.json()["baseline_calibrated"] is False
        assert request("GET", f"/api/v1/integrations/smartcampus/occupancy?parking_lot_id={lot_id}",
                       role="USER").status_code == 403
        listed = request("GET", "/api/v1/integrations/smartcampus/events", role="ADMIN")
        assert listed.status_code == 200 and len(listed.json()) == 3
        manager_events = request("GET", f"/api/v1/integrations/smartcampus/events?parking_lot_id={lot_id}",
                                 role="MANAGER")
        assert manager_events.status_code == 200 and len(manager_events.json()) == 3
        assert request("GET", "/api/v1/integrations/smartcampus/events", role="USER").status_code == 403
        assert request("GET", "/api/v1/integrations/smartcampus/events", role=None).status_code == 401
        with factory() as db:
            records = list(db.scalars(select(AccessEvent).where(AccessEvent.source == "SMART_CAMPUS_MOCK")))
            assert len(records) == 3
            assert db.scalar(select(ParkingSession.id)) is None
            assert db.scalar(select(BarrierCommand.id)) is None
        duplicate = request("POST", "/api/v1/integrations/smartcampus/mock-events", role="ADMIN",
                            json={"parking_lot_id": lot_id, "access_point_id": point_id})
        assert duplicate.status_code == 201
        with factory() as db:
            assert len(list(db.scalars(select(AccessEvent).where(
                AccessEvent.source == "SMART_CAMPUS_MOCK",
            )))) == 3
        repeated = request("POST", "/api/v1/integrations/smartcampus/mock-events", role="ADMIN",
                           json={"parking_lot_id": lot_id, "access_point_id": point_id,
                                 "scenario": "DUPLICATE_READS"})
        assert repeated.status_code == 201
        assert repeated.json()["received"] == 2 and repeated.json()["persisted"] == 1
        assert repeated.json()["events"][0]["id"] == repeated.json()["events"][1]["id"]
    finally:
        app.state.hikvision_adapter = original


def test_smartcampus_batch_demo_works_without_changing_default_hikvision_mock(asset_api):
    request, factory = asset_api
    lot_id, point_id, _user_id, _vehicle_id = facility(factory)
    from app.main import app

    original = app.state.hikvision_adapter
    app.state.hikvision_adapter = MockHikvisionAdapter()
    try:
        status = request("GET", "/api/v1/integrations/smartcampus/status", role="ADMIN")
        assert status.status_code == 200 and status.json()["demo_available"] is True
        assert status.json()["mode"] == "disabled"
        result = request("POST", "/api/v1/integrations/smartcampus/mock-events", role="ADMIN",
                         json={"parking_lot_id": lot_id, "access_point_id": point_id,
                               "scenario": "TRIO"})
        assert result.status_code == 201, result.text
        assert result.json()["source"] == "SMART_CAMPUS_MOCK"
        with factory() as db:
            assert len(list(db.scalars(select(AccessEvent).where(
                AccessEvent.source == "SMART_CAMPUS_MOCK")))) == 3
    finally:
        app.state.hikvision_adapter = original


def test_observed_occupancy_uses_mapping_and_keeps_unknown_events_pending(asset_api):
    _, factory = asset_api
    lot_id, point_id, _user_id, _vehicle_id = facility(factory)
    adapter = SmartCampusAdapter(mode="smartcampus_mock")
    with factory() as db:
        inbound = sample("RX...98", fecha="2026-10-21T11:25:52-03:00")
        outbound = sample(None, fecha="2026-10-21T11:25:53-03:00", sentido="alejandose")
        unknown = sample("UNKNOWN1", fecha="2026-10-21T11:25:54-03:00", sentido="no_configurado")
        first = persist_observation(db, parking_lot_id=lot_id, access_point_id=point_id,
                                    payload=inbound, adapter=adapter)
        second = persist_observation(db, parking_lot_id=lot_id, access_point_id=point_id,
                                     payload=outbound, adapter=adapter)
        third = persist_observation(db, parking_lot_id=lot_id, access_point_id=point_id,
                                    payload=unknown, adapter=adapter)
        db.flush()
        result = recompute_estimate(db, lot_id)
        db.commit()
        assert [item["count_after"] for item in result["history"]] == [1, 0, 0]
        assert result["estimated_occupancy"] == 0
        assert result["pending_observations"] == 1
        assert result["masked_readings"] == 1 and result["null_readings"] == 1
        assert first.user_id is None and second.user_id is None and third.user_id is None
        assert db.scalar(select(ParkingSession.id)) is None
        assert result["history"][0]["status"] == "OBSERVED_ESTIMATE"
        assert first.passage_confirmed_at is None


def test_smartcampus_duplicate_late_and_same_mask_events_are_safe(asset_api):
    _, factory = asset_api
    lot_id, point_id, _user_id, _vehicle_id = facility(factory)
    adapter = SmartCampusAdapter(mode="smartcampus_mock")
    with factory() as db:
        later = persist_observation(db, parking_lot_id=lot_id, access_point_id=point_id,
                                    payload=sample("RX...98", fecha="2026-10-21T11:25:52-03:00"), adapter=adapter)
        repeated = persist_observation(db, parking_lot_id=lot_id, access_point_id=point_id,
                                       payload=sample("RX...98", fecha="2026-10-21T11:25:52-03:00"), adapter=adapter)
        earlier = persist_observation(db, parking_lot_id=lot_id, access_point_id=point_id,
                                      payload=sample("RX...98", fecha="2026-10-21T11:25:50-03:00"), adapter=adapter)
        distinct = persist_observation(db, parking_lot_id=lot_id, access_point_id=point_id,
                                       payload=sample("RX...98", fecha="2026-10-21T11:25:54-03:00"), adapter=adapter)
        db.flush()
        result = recompute_estimate(db, lot_id)
        db.commit()
        assert later.id == repeated.id
        assert (later.raw_payload or {})["duplicate_observation_count"] == 1
        assert len(result["history"]) == 3
        assert result["estimated_occupancy"] == 3
        assert (earlier.raw_payload or {})["received_out_of_order"] is True
        assert all(event.vehicle_id is None and event.user_id is None
                   for event in (later, earlier, distinct))


def test_mock_scenarios_cover_operational_failure_modes_without_real_traffic():
    adapter = SmartCampusAdapter(mode="smartcampus_mock")
    directions = {"acercandose": "ENTRY", "alejandose": "EXIT"}
    scenarios = (
        "TRIO", "NORMAL", "RUSH_HOUR", "DUPLICATE_READS", "SAME_MASK_DIFFERENT_VEHICLES",
        "DELAYED_EVENTS", "CAMERA_FAILURE", "UNMAPPED_DIRECTION", "ENTRY_ONLY",
        "INVALID_AND_NULL_READS",
    )
    generated = {
        name: adapter.scenario_samples(name, point_code="CSF11", access_name="ANPR 01",
                                       direction_map=directions)
        for name in scenarios
    }
    assert all(generated[name] for name in scenarios)
    assert generated["SAME_MASK_DIFFERENT_VEHICLES"][0]["patente"] == generated[
        "SAME_MASK_DIFFERENT_VEHICLES"][1]["patente"]
    assert generated["SAME_MASK_DIFFERENT_VEHICLES"][0]["fecha"] != generated[
        "SAME_MASK_DIFFERENT_VEHICLES"][1]["fecha"]
    assert generated["CAMERA_FAILURE"][0]["estado_camara"] == "DISCONNECTED"
    assert generated["UNMAPPED_DIRECTION"][0]["sentido"] == "sentido_sin_configuracion"


def _linked_simulation(db, lot_id, point_id, user_id, *, seed=23, delay_ms=0,
                       read_failure=0.0, masked=0.0, duplicate=0.0,
                       camera_failure=0.0):
    now = datetime(2026, 10, 21, 14, 25, tzinfo=UTC)
    run = SimulationRun(
        run_key=str(uuid4()), owner_user_id=user_id, scenario="NORMAL", seed=seed,
        status="RUNNING", speed_percent=100, intensity=3, max_movements=1,
        next_tick_at=now, next_spawn_at=now,
        settings={"parking_lot_id": lot_id, "continuous": True, "smartcampus_demo": {
            "enabled": True, "entry_access_point_id": point_id, "exit_access_point_id": None,
            "entry_camera_sense": "movimiento_entrada", "entry_interpreted_as": "ENTRY",
            "entry_direction_map": {"movimiento_entrada": "ENTRY"},
            "exit_direction_map": {}, "camera_disconnect_probability": camera_failure,
            "read_failure_probability": read_failure, "masked_probability": masked,
            "duplicate_probability": duplicate, "delay_ms": delay_ms,
            "pending_observations": [],
        }},
    )
    db.add(run)
    db.flush()
    actor = SimulationActor(run_id=run.id, ordinal=1, parking_lot_id=lot_id,
                            actor_type="VEHICLE", plate="ABCD12", world_state="ENTRY_PENDING",
                            next_action_at=now)
    db.add(actor)
    db.flush()
    return run, actor, now


def test_autonomous_smartcampus_null_read_and_duplicate_are_observations_only(asset_api):
    _, factory = asset_api
    lot_id, point_id, user_id, _vehicle_id = facility(factory)
    with factory() as db:
        run, actor, now = _linked_simulation(db, lot_id, point_id, user_id, read_failure=1.0, duplicate=1.0)
        event_id = observe_world_transition(db, run, actor, "ENTRY", now)
        db.commit()
        event = db.get(AccessEvent, event_id)
        assert event.source == "SMART_CAMPUS_MOCK"
        assert event.reading_status == "UNREADABLE" and event.observed_plate is None
        assert event.user_id is None and event.vehicle_id is None
        assert event.passage_confirmed_at is None and event.authorization_result == "OBSERVED_ONLY"
        assert event.raw_payload["duplicate_observation_count"] == 1
        assert db.scalar(select(ParkingSession.id)) is None
        assert db.scalar(select(BarrierCommand.id)) is None
        live_types = set(db.scalars(select(RealtimeEvent.event_type)))
        assert {"smartcampus.observation", "smartcampus.duplicate", "occupancy.estimated"} <= live_types


def test_autonomous_smartcampus_masked_delayed_event_survives_restart_queue(asset_api):
    _, factory = asset_api
    lot_id, point_id, user_id, _vehicle_id = facility(factory)
    with factory() as db:
        run, actor, now = _linked_simulation(db, lot_id, point_id, user_id, masked=1.0,
                                             duplicate=1.0, delay_ms=5000)
        assert observe_world_transition(db, run, actor, "ENTRY", now) == 0
        queued = run.settings["smartcampus_demo"]["pending_observations"]
        assert len(queued) == 1
        due_at = datetime.fromisoformat(queued[0]["due_at"])
        assert db.scalar(select(AccessEvent.id).where(AccessEvent.source == "SMART_CAMPUS_MOCK")) is None
        db.commit()

        restored = db.get(SimulationRun, run.id)
        assert deliver_due_observations(db, restored, due_at + timedelta(milliseconds=1)) == 1
        db.commit()
        event = db.scalar(select(AccessEvent).where(AccessEvent.source == "SMART_CAMPUS_MOCK"))
        assert event.observed_plate == "AB...12"
        assert event.raw_payload["plate_information"] == "MASKED"
        assert event.user_id is None and event.vehicle_id is None
        assert event.raw_payload["duplicate_observation_count"] == 1
        assert restored.settings["smartcampus_demo"]["pending_observations"] == []
        assert recompute_estimate(db, lot_id)["estimated_occupancy"] == 1


def test_autonomous_smartcampus_camera_failure_is_pending_and_sent_over_sse(asset_api):
    _, factory = asset_api
    lot_id, point_id, user_id, _vehicle_id = facility(factory)
    now = datetime(2026, 10, 21, 14, 25, tzinfo=UTC)
    with factory() as db:
        run, actor, _ = _linked_simulation(db, lot_id, point_id, user_id, camera_failure=1.0)
        event_id = observe_world_transition(db, run, actor, "ENTRY", now)
        db.commit()
        event = db.get(AccessEvent, event_id)
        assert event.reading_status == "CAMERA_DOWN"
        estimate = recompute_estimate(db, lot_id)
        assert estimate["estimated_occupancy"] == 0
        assert estimate["pending_observations"] == 1
        assert db.scalar(select(RealtimeEvent.id).where(
            RealtimeEvent.event_type == "smartcampus.camera_status")) is not None
        assert db.scalar(select(RealtimeEvent.id).where(
            RealtimeEvent.event_type == "smartcampus.reconciliation_needed")) is not None


def test_autonomous_smartcampus_random_delay_can_arrive_out_of_order(asset_api):
    _, factory = asset_api
    lot_id, point_id, user_id, _vehicle_id = facility(factory)
    now = datetime(2026, 10, 21, 14, 25, tzinfo=UTC)
    with factory() as db:
        run, first, _ = _linked_simulation(db, lot_id, point_id, user_id, seed=1, delay_ms=5000)
        second = SimulationActor(run_id=run.id, ordinal=2, parking_lot_id=lot_id,
                                 actor_type="VEHICLE", plate="EFGH34", world_state="ENTRY_PENDING",
                                 next_action_at=now)
        observe_world_transition(db, run, first, "ENTRY", now)
        observe_world_transition(db, run, second, "ENTRY", now + timedelta(seconds=1))
        pending = run.settings["smartcampus_demo"]["pending_observations"]
        assert datetime.fromisoformat(pending[1]["due_at"]) < datetime.fromisoformat(pending[0]["due_at"])
        assert deliver_due_observations(db, run, now + timedelta(milliseconds=1500)) == 1
        db.commit()
        assert deliver_due_observations(db, run, now + timedelta(milliseconds=2200)) == 1
        db.commit()
        events = list(db.scalars(select(AccessEvent).where(
            AccessEvent.source == "SMART_CAMPUS_MOCK").order_by(AccessEvent.observed_at)))
        assert len(events) == 2
        assert events[0].raw_payload["received_out_of_order"] is True
        assert recompute_estimate(db, lot_id)["estimated_occupancy"] == 2


def test_continuous_source_link_requires_admin_and_keeps_mock_mode(asset_api):
    request, factory = asset_api
    lot_id, point_id, _user_id, _vehicle_id = facility(factory)
    with factory() as db:
        owner = db.scalar(select(User).where(User.email == "admin@uct.cl"))
        run = SimulationRun(
            run_key=str(uuid4()), owner_user_id=owner.id, scenario="NORMAL", seed=2026,
            status="RUNNING", speed_percent=150, intensity=3, max_movements=1,
            settings={"parking_lot_id": lot_id, "campus_id": db.get(ParkingLot, lot_id).campus_id},
            next_tick_at=datetime.now(UTC), next_spawn_at=datetime.now(UTC),
        )
        db.add(run)
        db.commit()
        run_id = run.id

    from app.main import app

    original = app.state.hikvision_adapter
    app.state.hikvision_adapter = MockHikvisionAdapter()
    body = {
        "enabled": True,
        "entry_access_point_id": point_id,
        "entry_camera_sense": "acercandose",
        "entry_interpreted_as": "ENTRY",
        "traffic_intensity": 4,
        "read_failure_probability": 0.0,
        "duplicate_probability": 0.0,
        "masked_probability": 0.0,
        "camera_disconnect_probability": 0.0,
        "delay_ms": 0,
    }
    try:
        url = f"/api/v1/admin/simulator/{run_id}/smartcampus"
        assert request("PUT", url, role="USER", json=body).status_code == 403
        result = request("PUT", url, role="ADMIN", json=body)
        assert result.status_code == 200, result.text
        assert result.json()["run"]["smartcampus_demo"]["enabled"] is True
        with factory() as db:
            saved = db.get(SimulationRun, run_id)
            assert saved.settings["continuous"] is True
            assert saved.settings["smartcampus_demo"]["entry_direction_map"] == {"acercandose": "ENTRY"}
            assert saved.intensity == 4 and saved.seed == 2026
    finally:
        app.state.hikvision_adapter = original


def test_linked_simulator_continues_spawning_past_finite_max_until_stopped(asset_api):
    _, factory = asset_api
    lot_id, point_id, _user_id, _vehicle_id = facility(factory)
    now = datetime.now(UTC)
    with factory() as db:
        admin = db.scalar(select(User).where(User.email == "admin@uct.cl"))
        run = SimulationRun(
            run_key=str(uuid4()), owner_user_id=admin.id, scenario="NORMAL", seed=70,
            status="RUNNING", speed_percent=100, intensity=20, max_movements=1,
            next_tick_at=now, next_spawn_at=now, next_ordinal=2,
            settings={"parking_lot_id": lot_id, "campus_id": db.get(ParkingLot, lot_id).campus_id,
                      "continuous": True, "smartcampus_demo": {
                          "enabled": True, "entry_access_point_id": point_id,
                          "entry_camera_sense": "sentido_campus", "entry_direction_map": {"sentido_campus": "ENTRY"},
                          "exit_direction_map": {}, "camera_disconnect_probability": 0.0,
                          "read_failure_probability": 0.0, "masked_probability": 0.0,
                          "duplicate_probability": 0.0, "delay_ms": 0, "pending_observations": [],
                      }},
        )
        db.add(run)
        db.flush()
        db.add(SimulationActor(run_id=run.id, ordinal=1, parking_lot_id=lot_id,
                               actor_type="VEHICLE", plate="OUTSIDE1", world_state="OUTSIDE",
                               next_action_at=now))
        db.commit()
        run_id = run.id

    assert advance_one_tick(run_id, MockHikvisionAdapter(), at=now, session_factory=factory)
    with factory() as db:
        run = db.get(SimulationRun, run_id)
        actors = list(db.scalars(select(SimulationActor).where(SimulationActor.run_id == run_id)))
        observations = list(db.scalars(select(AccessEvent).where(
            AccessEvent.source == "SMART_CAMPUS_MOCK")))
        assert run.status == "RUNNING" and run.next_ordinal == 3
        assert run.max_movements == 1 and len(actors) == 2
        assert len(observations) == 1
        assert db.scalar(select(ParkingSession.id)) is None


def test_smartcampus_sse_delivers_observations_only_to_assigned_manager(asset_api):
    _, factory = asset_api
    lot_id, _point_id, _user_id, _vehicle_id = facility(factory)
    with factory() as db:
        manager = db.scalar(select(User).options(selectinload(User.roles)).where(
            User.email == "manager@uct.cl"))
        db.add(ManagerAssignment(manager_user_id=manager.id, parking_lot_id=lot_id,
                                 can_view_operations=True))
        db.add(RealtimeEvent(
            event_type="smartcampus.observation", source_type="smartcampus_observation",
            source_id="event-123", parking_lot_id=lot_id,
            payload={"access_event_id": 123, "reading_status": "READ_MASKED",
                     "plate_information": "MASKED", "estimated_occupancy": 1},
        ))
        db.commit()

    class DisconnectAfterOnePoll(Request):
        polls = 0

        async def is_disconnected(self):
            self.polls += 1
            return self.polls > 1

    from app.routes.notifications import event_stream

    request = DisconnectAfterOnePoll({"type": "http", "method": "GET", "path": "/",
                                      "headers": []})
    with factory() as db:
        manager = db.scalar(select(User).options(selectinload(User.roles)).where(
            User.email == "manager@uct.cl"))
        response = asyncio.run(_event_stream_once(event_stream, request,
                                                   AuthContext(user=manager, token=None), db))
        assert "event: domain" in response
        assert '"type": "smartcampus.observation"' in response
        assert f'"parking_lot_id": {lot_id}' in response
        assert "AB...12" not in response


async def _event_stream_once(route, request, auth, db):
    response = await route(request, auth, db)
    chunk = await anext(response.body_iterator)
    return chunk.decode() if isinstance(chunk, bytes) else str(chunk)


@pytest.mark.skipif(os.getenv("UCT_RUN_POSTGRES_TESTS") != "1", reason="Set UCT_RUN_POSTGRES_TESTS=1")
def test_smartcampus_event_persistence_isolated_postgres():
    """Optional real PostgreSQL check, scoped to a temporary schema only."""
    url = os.getenv("UCT_TEST_DATABASE_URL")
    if not url or "postgresql" not in url:
        pytest.skip("UCT_TEST_DATABASE_URL must target isolated PostgreSQL")
    schema = "uct_sc_" + uuid4().hex[:12]
    admin_engine = create_engine(url, connect_args={"connect_timeout": 5})
    with admin_engine.begin() as connection:
        connection.execute(text(f'CREATE SCHEMA "{schema}"'))
    engine = create_engine(url, connect_args={
        "options": f'-csearch_path={schema}', "connect_timeout": 5,
    })
    factory = sessionmaker(bind=engine, expire_on_commit=False)
    try:
        Base.metadata.create_all(engine)
        with factory() as db:
            user = User(email="smartcampus-user@example.test", full_name="Smart Campus Test",
                        password_hash="not-used-in-test")
            campus = Campus(name="Isolated Smart Campus")
            db.add_all([user, campus])
            db.flush()
            lot = ParkingLot(campus_id=campus.id, name="Isolated ANPR lot", kind="PARKING",
                             capacity=4, access_policy="OPEN", visitors_enabled=True)
            db.add(lot)
            db.flush()
            point = AccessPoint(parking_lot_id=lot.id, name="ANPR isolated", direction="ENTRY",
                                integration_config={"smartcampus": {"direction_map": {"acercandose": "ENTRY"}}})
            db.add(point)
            db.add_all(ParkingSchedule(parking_lot_id=lot.id, day_of_week=day,
                                       opens_at=time(0), closes_at=time(0), spans_next_day=True)
                       for day in range(7))
            vehicle = Vehicle(user_id=user.id, plate="ABCD12", vehicle_type="CAR")
            db.add(vehicle)
            db.flush()
            db.add(OccupancyObservation(
                parking_lot_id=lot.id, count=1, source="MANAGER_ADJUSTMENT",
                observed_at=datetime(2026, 10, 21, 14, 25, tzinfo=UTC),
            ))
            db.add(AuditLog(
                action="MANAGER_OCCUPANCY_ADJUSTMENT", resource_type="parking_lot",
                resource_id=str(lot.id), details={"count": 1, "reason": "Conteo de referencia"},
            ))
            db.flush()

            masked = persist_observation(db, parking_lot_id=lot.id, access_point_id=point.id,
                                         payload=sample("AB...12"),
                                         adapter=SmartCampusAdapter(mode="smartcampus_mock", allow_full_plate_identity=True))
            missing = persist_observation(db, parking_lot_id=lot.id, access_point_id=point.id,
                                          payload=sample(None, acceso="ANPR null"),
                                          adapter=SmartCampusAdapter(mode="smartcampus_mock", allow_full_plate_identity=True))
            complete = persist_observation(db, parking_lot_id=lot.id, access_point_id=point.id,
                                           payload=sample("AB-CD.12", acceso="ANPR complete"),
                                           adapter=SmartCampusAdapter(mode="smartcampus_readonly", allow_full_plate_identity=True))
            db.commit()
            assert masked.user_id is None and masked.vehicle_id is None
            assert missing.user_id is None and missing.vehicle_id is None
            assert complete.user_id == user.id and complete.vehicle_id == vehicle.id
            assert db.scalar(select(ParkingSession.id)) is None
            assert db.scalar(select(BarrierCommand.id)) is None
            mock_estimate = recompute_estimate(db, lot.id, "SMART_CAMPUS_MOCK")
            real_estimate = recompute_estimate(db, lot.id, "SMART_CAMPUS")
            assert mock_estimate["estimated_occupancy"] == 3
            assert real_estimate["estimated_occupancy"] == 2
            assert mock_estimate["baseline_calibrated"] and real_estimate["baseline_calibrated"]
            assert mock_estimate["reconciliations"][0]["reason"] == "Conteo de referencia"
    finally:
        engine.dispose()
        with admin_engine.begin() as connection:
            connection.execute(text(f'DROP SCHEMA "{schema}" CASCADE'))
        admin_engine.dispose()

