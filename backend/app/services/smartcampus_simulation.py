"""Deterministic camera observations coupled to the existing mock-world run."""

from __future__ import annotations

import random
from datetime import UTC, datetime, timedelta

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.integrations.smartcampus import SmartCampusAdapter
from app.models import AccessEvent, AccessPoint, SimulationActor, SimulationRun
from app.security import as_utc
from app.services.smartcampus_events import persist_observation


def _point(db: Session, lot_id: int, point_id: int | None) -> AccessPoint | None:
    if point_id is None:
        return None
    return db.scalar(select(AccessPoint).where(
        AccessPoint.id == point_id,
        AccessPoint.parking_lot_id == lot_id,
        AccessPoint.is_active.is_(True),
    ))


def _camera_payload(run: SimulationRun, actor: SimulationActor, point: AccessPoint,
                    direction: str, now: datetime, config: dict) -> dict:
    salt = 1 if direction == "ENTRY" else 2
    rng = random.Random(run.seed + actor.ordinal * 1_000_003 + salt * 97)
    entry_or_exit = "entry" if direction == "ENTRY" else "exit"
    camera_down = rng.random() < config["camera_disconnect_probability"]
    failed = rng.random() < config["read_failure_probability"]
    masked = not failed and rng.random() < config["masked_probability"]
    duplicate = rng.random() < config["duplicate_probability"]
    maximum_delay_ms = int(config["delay_ms"])
    delayed_ms = rng.randint(0, maximum_delay_ms) if maximum_delay_ms else 0
    plate = actor.plate
    if failed:
        plate = None
    elif masked and plate:
        plate = f"{plate[:2]}...{plate[-2:]}"

    sense_key = f"{entry_or_exit}_camera_sense"
    sense = config.get(sense_key) or "sentido_sin_configuracion"
    payload = {
        "fecha": now.astimezone(UTC).isoformat(),
        "punto": point.code,
        "acceso": point.name,
        "sentido": sense,
        "patente": plate,
    }
    if camera_down:
        payload["estado_camara"] = "DISCONNECTED"
    delivery = {"payload": payload, "access_point_id": point.id,
                "due_at": (now + timedelta(milliseconds=delayed_ms)).isoformat(),
                "duplicate": duplicate, "direction_key": entry_or_exit,
                "direction_map": dict(config.get(f"{entry_or_exit}_direction_map", {}))}
    return delivery


def _deliver(db: Session, run: SimulationRun, delivery: dict) -> AccessEvent:
    point = _point(db, run.settings["parking_lot_id"], delivery["access_point_id"])
    if point is None:
        raise ValueError("Smart Campus demo camera is no longer active")
    direction_map = delivery.get("direction_map", {})
    adapter = SmartCampusAdapter(mode="smartcampus_mock", allow_full_plate_identity=False)
    event = persist_observation(
        db,
        parking_lot_id=run.settings["parking_lot_id"],
        access_point_id=point.id,
        payload=delivery["payload"],
        adapter=adapter,
        configured_directions=direction_map,
    )
    if delivery.get("duplicate"):
        persist_observation(
            db,
            parking_lot_id=run.settings["parking_lot_id"],
            access_point_id=point.id,
            payload=delivery["payload"],
            adapter=adapter,
            configured_directions=direction_map,
        )
    return event


def observe_world_transition(db: Session, run: SimulationRun, actor: SimulationActor,
                             direction: str, now: datetime) -> int:
    """Create a camera payload from a crossing; the estimator only sees that payload."""
    config = run.settings.get("smartcampus_demo")
    if actor.actor_type != "VEHICLE" or not isinstance(config, dict) or not config.get("enabled"):
        return 0
    key = "entry_access_point_id" if direction == "ENTRY" else "exit_access_point_id"
    point = _point(db, run.settings["parking_lot_id"], config.get(key))
    if point is None:
        return 0
    delivery = _camera_payload(run, actor, point, direction, now, config)
    if datetime.fromisoformat(delivery["due_at"]) > now:
        queue = list(config.get("pending_observations", []))
        queue.append(delivery)
        config["pending_observations"] = queue
        run.settings = {**run.settings, "smartcampus_demo": config}
        return 0
    event = _deliver(db, run, delivery)
    return event.id


def deliver_due_observations(db: Session, run: SimulationRun, now: datetime) -> int:
    config = run.settings.get("smartcampus_demo")
    if not isinstance(config, dict):
        return 0
    queue = list(config.get("pending_observations", []))
    due, pending = [], []
    for item in queue:
        (due if datetime.fromisoformat(item["due_at"]) <= now else pending).append(item)
    for item in due:
        _deliver(db, run, item)
    if due:
        config["pending_observations"] = pending
        run.settings = {**run.settings, "smartcampus_demo": config}
    if pending:
        next_delivery = min(datetime.fromisoformat(item["due_at"]) for item in pending)
        run.next_tick_at = min(as_utc(run.next_tick_at), next_delivery)
    return len(due)
