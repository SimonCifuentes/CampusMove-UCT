"""Opt-in PostgreSQL test for autonomous worker election and event uniqueness."""

import os
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, time
from uuid import uuid4

import pytest
from sqlalchemy import create_engine, func, select, text
from sqlalchemy.orm import sessionmaker

from app.db import Base
from app.integrations.hikvision import MockHikvisionAdapter
from app.models import (
    AccessEvent,
    AccessPoint,
    Campus,
    ParkingLot,
    ParkingSchedule,
    RealtimeEvent,
    Role,
    SimulationRun,
    User,
)
from app.security import hash_password
from app.services.autonomous_simulator import advance_one_tick, worker_lock


@pytest.mark.skipif(os.getenv("UCT_RUN_POSTGRES_TESTS") != "1", reason="Set UCT_RUN_POSTGRES_TESTS=1")
def test_postgres_multiworker_ticks_are_unique_and_restart_safe():
    url = os.getenv("UCT_TEST_DATABASE_URL")
    if not url or "postgresql" not in url:
        pytest.skip("UCT_TEST_DATABASE_URL must target isolated PostgreSQL test database")
    schema = "uct_sim_" + uuid4().hex[:12]
    admin_engine = create_engine(url)
    with admin_engine.begin() as connection:
        connection.execute(text(f'CREATE SCHEMA "{schema}"'))
    engine = create_engine(url, connect_args={"options": f"-csearch_path={schema}"}, pool_size=5)
    factory = sessionmaker(bind=engine, expire_on_commit=False)
    try:
        Base.metadata.create_all(engine)
        with factory() as db:
            admin_role = Role(name="ADMIN")
            user = User(email="sim-admin@example.test", full_name="Simulation Admin",
                        password_hash=hash_password("temporary-test-password"), roles=[admin_role])
            campus = Campus(name="Isolated simulation test campus")
            db.add_all([admin_role, user, campus])
            db.flush()
            lot = ParkingLot(campus_id=campus.id, name="Isolated simulator lot", kind="PARKING",
                             capacity=5, access_policy="OPEN", visitors_enabled=True)
            db.add(lot)
            db.flush()
            point = AccessPoint(parking_lot_id=lot.id, name="Mock gate", direction="BIDIRECTIONAL")
            db.add(point)
            db.flush()
            db.add_all(ParkingSchedule(parking_lot_id=lot.id, day_of_week=day,
                                       opens_at=time(0), closes_at=time(0), spans_next_day=True)
                       for day in range(7))
            run = SimulationRun(run_key=str(uuid4()), owner_user_id=user.id, scenario="VISITORS",
                                seed=2026, status="RUNNING", speed_percent=100, intensity=3,
                                max_movements=1, settings={"parking_lot_id": lot.id, "campus_id": campus.id,
                                    "continuous": True, "smartcampus_demo": {
                                        "enabled": True, "entry_access_point_id": point.id,
                                        "exit_access_point_id": None, "entry_camera_sense": "approaching_gate",
                                        "entry_direction_map": {"approaching_gate": "ENTRY"},
                                        "exit_direction_map": {}, "camera_disconnect_probability": 0,
                                        "read_failure_probability": 0, "masked_probability": 0,
                                        "duplicate_probability": 1, "delay_ms": 0,
                                        "pending_observations": [],
                                    }},
                                next_tick_at=datetime.now(UTC),
                                next_spawn_at=datetime.now(UTC))
            db.add(run)
            db.commit()
            run_id, run_key = run.id, run.run_key

        adapter = MockHikvisionAdapter()

        def worker():
            with worker_lock(bind=engine) as acquired:
                return advance_one_tick(run_id, adapter, session_factory=factory) if acquired else False

        with ThreadPoolExecutor(max_workers=4) as pool:
            list(pool.map(lambda _: worker(), range(4)))
        with factory() as db:
            events = list(db.scalars(select(AccessEvent).where(
                AccessEvent.external_event_id.like(f"AUTO:{run_key}:%"))))
            assert len(events) == 1
            assert events[0].source == "SIMULATOR"
            assert events[0].raw_payload["simulator_run_key"] == run_key
            observations = list(db.scalars(select(AccessEvent).where(
                AccessEvent.source == "SMART_CAMPUS_MOCK",
            )))
            assert len(observations) == 1
            assert observations[0].observed_plate is not None
            assert observations[0].user_id is None and observations[0].vehicle_id is None
            assert observations[0].raw_payload["duplicate_observation_count"] == 1
            assert db.scalar(select(func.count()).select_from(RealtimeEvent).where(
                RealtimeEvent.event_type == "smartcampus.observation")) == 1

        # Re-entering after a process restart resumes from the durable actor and
        # event id; it cannot emit a second entry reading for the same actor.
        with worker_lock(bind=engine) as acquired:
            assert acquired
            advance_one_tick(run_id, adapter, session_factory=factory)
        with factory() as db:
            assert db.scalar(select(func.count()).select_from(AccessEvent).where(
                AccessEvent.external_event_id.like(f"AUTO:{run_key}:%"))) == 1
    finally:
        engine.dispose()
        with admin_engine.begin() as connection:
            connection.execute(text(f'DROP SCHEMA "{schema}" CASCADE'))
        admin_engine.dispose()
