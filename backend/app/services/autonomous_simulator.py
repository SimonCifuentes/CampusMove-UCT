"""Durable mock-world scheduler. All access decisions still pass the normal API workflow."""

import asyncio
import logging
import random
import time
from contextlib import contextmanager
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace

from fastapi import HTTPException
from sqlalchemy import func, select, text
from sqlalchemy.orm import selectinload

from app.db import SessionLocal, engine
from app.integrations.hikvision import MockHikvisionAdapter
from app.models import (
    AccessEvent,
    AccessPoint,
    Bicycle,
    BicycleQrCredential,
    ParkingLot,
    ParkingSession,
    Reservation,
    SimulationActor,
    SimulationRun,
    User,
    Vehicle,
)
from app.routes.simulator import (
    BicycleCredentialIn,
    LprEventIn,
    confirm_passage,
    receive_bicycle_credential,
    receive_lpr_event,
)
from app.security import AuthContext, as_utc
from app.services.automated_notifications import run_notification_maintenance
from app.services.smartcampus_simulation import deliver_due_observations, observe_world_transition

WORKER_LOCK_KEY = 0x43414D505553
SCENARIOS = {
    "NORMAL": "Tráfico normal",
    "RUSH_HOUR": "Hora punta",
    "NEAR_FULL": "Estacionamiento casi lleno",
    "LOT_FULL": "Estacionamiento completo",
    "RESERVED_ARRIVALS": "Reservas vigentes",
    "RESERVATION_NO_SHOW": "Reservas sin presentación",
    "VISITORS": "Visitantes externos",
    "UNAUTHORIZED": "Vehículos no autorizados",
    "CAMERA_FAILURE": "Falla de cámara",
    "BARRIER_FAILURE": "Falla de barrera",
    "DUPLICATE_READS": "Lecturas duplicadas",
    "ENTRY_ONLY": "Campus con cámara solo de entrada",
    "BICYCLE_HIGH_DEMAND": "Bicicletero con alta demanda",
}
logger = logging.getLogger(__name__)


def now_utc() -> datetime:
    return datetime.now(UTC)


def worker_enabled() -> bool:
    return engine.dialect.name == "postgresql"


@contextmanager
def worker_lock(bind=engine):
    """A database advisory lock elects one tick processor across API workers."""
    if bind.dialect.name != "postgresql":
        yield False
        return
    with bind.connect() as connection:
        acquired = bool(connection.execute(
            text("SELECT pg_try_advisory_lock(:lock_key)"), {"lock_key": WORKER_LOCK_KEY}
        ).scalar())
        try:
            yield acquired
        finally:
            if acquired:
                connection.execute(text("SELECT pg_advisory_unlock(:lock_key)"), {"lock_key": WORKER_LOCK_KEY})


def _request(adapter):
    return SimpleNamespace(app=SimpleNamespace(state=SimpleNamespace(hikvision_adapter=adapter)))


def _scenario_read_mode(scenario: str) -> str:
    if scenario == "CAMERA_FAILURE":
        return "DISCONNECTED"
    if scenario == "BARRIER_FAILURE":
        return "BARRIER_ERROR"
    return "NORMAL"


def _entry_point(db, lot_id: int) -> AccessPoint | None:
    return db.scalar(select(AccessPoint).where(
        AccessPoint.parking_lot_id == lot_id, AccessPoint.is_active.is_(True),
        AccessPoint.direction.in_(("ENTRY", "BIDIRECTIONAL")),
    ).order_by(AccessPoint.id).limit(1))


def _exit_point(db, lot_id: int) -> AccessPoint | None:
    return db.scalar(select(AccessPoint).where(
        AccessPoint.parking_lot_id == lot_id, AccessPoint.is_active.is_(True),
        AccessPoint.direction.in_(("EXIT", "BIDIRECTIONAL")),
    ).order_by(AccessPoint.id).limit(1))


def _make_actor(db, run: SimulationRun, now: datetime) -> SimulationActor | None:
    lot_id = run.settings["parking_lot_id"]
    lot = db.get(ParkingLot, lot_id)
    actor_type = "BICYCLE" if run.scenario == "BICYCLE_HIGH_DEMAND" else "VEHICLE"
    expected_kind = "BICYCLE" if actor_type == "BICYCLE" else "PARKING"
    if lot is None or not lot.is_active or lot.kind != expected_kind:
        run.status = "ERROR"
        run.stopped_at = now
        return None
    if _entry_point(db, lot_id) is None:
        run.status = "ERROR"
        run.stopped_at = now
        return None

    ordinal = run.next_ordinal
    run.next_ordinal += 1
    plate = f"S{chr(65 + (run.seed % 26))}{(run.seed + ordinal) % 10000:04d}" if actor_type == "VEHICLE" else None
    bicycle_identifier = f"MOCK-BIKE-{run.seed % 10000:04d}-{ordinal:04d}" if actor_type == "BICYCLE" else None
    if plate:
        while db.scalar(select(ParkingSession.id).where(
                ParkingSession.normalized_plate == plate, ParkingSession.exited_at.is_(None)).limit(1)) is not None:
            ordinal += 1000
            plate = f"S{chr(65 + (run.seed % 26))}{(run.seed + ordinal) % 10000:04d}"
    user_id = vehicle_id = bicycle_id = reservation_id = None
    if run.scenario == "RESERVED_ARRIVALS" and actor_type == "VEHICLE":
        row = db.execute(select(Reservation, Vehicle).join(Vehicle, Vehicle.id == Reservation.vehicle_id)
                         .where(Reservation.parking_lot_id == lot_id,
                                Reservation.status == "CONFIRMED",
                                Reservation.starts_at <= now,
                                Reservation.ends_at > now,
                                Reservation.vehicle_id.is_not(None))
                         .order_by(Reservation.starts_at, Reservation.id).limit(1)).first()
        if row:
            reservation, vehicle = row
            plate, user_id, vehicle_id, reservation_id = vehicle.plate, reservation.user_id, vehicle.id, reservation.id
        else:
            # Keep demo runs useful when no reservation is currently active; policy
            # decides whether this clearly synthetic visitor can enter.
            run.settings["reservation_note"] = "No hay reservas vigentes en este recinto; se generará un visitante de prueba."
    if actor_type == "BICYCLE":
        row = db.execute(select(Reservation, Bicycle).join(Bicycle, Bicycle.id == Reservation.bicycle_id)
                         .where(Reservation.parking_lot_id == lot_id,
                                Reservation.status == "CONFIRMED",
                                Reservation.starts_at <= now, Reservation.ends_at > now,
                                Bicycle.is_active.is_(True))
                         .order_by(Reservation.starts_at, Reservation.id).limit(1)).first()
        if row:
            reservation, bicycle = row
            bicycle_identifier, bicycle_id, user_id, reservation_id = (
                bicycle.identifier, bicycle.id, reservation.user_id, reservation.id,
            )

    actor = SimulationActor(
        run_id=run.id, ordinal=ordinal, parking_lot_id=lot_id, actor_type=actor_type,
        plate=plate, bicycle_identifier=bicycle_identifier, bicycle_id=bicycle_id,
        user_id=user_id, vehicle_id=vehicle_id, reservation_id=reservation_id,
        world_state="QUEUED", next_action_at=now,
    )
    if run.scenario == "RESERVATION_NO_SHOW":
        actor.world_state = "OUTSIDE"
        actor.world_exited_at = now
        actor.last_error = "NO_SHOW"
    db.add(actor)
    if actor_type == "BICYCLE":
        db.flush()
        # A scoped, expiring database credential is created for this simulation actor only.
        # It has no user account for visitor actors; the normal access policy still decides.
        from hashlib import sha256
        from secrets import token_urlsafe
        secret = token_urlsafe(32)
        credential = BicycleQrCredential(
            public_id=str(__import__("uuid").uuid4()),
            user_id=user_id, bicycle_id=bicycle_id,
            secret_hash=sha256(secret.encode()).hexdigest(),
            expires_at=now + timedelta(days=1), simulator_run_key=run.run_key,
            simulator_actor_id=actor.id,
        )
        db.add(credential)
        db.flush()
        actor.bicycle_credential_id = credential.id
    speed = max(25, run.speed_percent) / 100
    interval = max(2, 45 / max(1, run.intensity)) / speed
    run.next_spawn_at = now + timedelta(seconds=interval)
    return actor


def _admin_context(db, user_id: int) -> AuthContext:
    user = db.scalar(select(User).options(selectinload(User.roles)).where(User.id == user_id))
    if user is None or not user.is_active or not any(role.name == "ADMIN" for role in user.roles):
        raise RuntimeError("The administrator who started this run is no longer authorized")
    return AuthContext(user=user, token=None)  # internal scheduler; no request token exists


def _event_id(run: SimulationRun, actor: SimulationActor, direction: str) -> str:
    retry = f":retry:{actor.last_access_event_id}" if direction == "EXIT" and actor.last_access_event_id else ""
    return f"AUTO:{run.run_key}:{actor.ordinal}:{direction.lower()}{retry}"


def _read(db, run: SimulationRun, actor: SimulationActor, direction: str, adapter, auth: AuthContext):
    point = _entry_point(db, actor.parking_lot_id) if direction == "ENTRY" else _exit_point(db, actor.parking_lot_id)
    if point is None:
        return None
    if run.scenario == "ENTRY_ONLY" and direction == "EXIT" and not run.settings.get("draining"):
        return None
    if actor.actor_type == "BICYCLE":
        body = BicycleCredentialIn(
            external_event_id=_event_id(run, actor, direction),
            parking_lot_id=actor.parking_lot_id, access_point_id=point.id,
            direction=direction, credential_identifier=actor.bicycle_identifier or "",
            simulator_run_key=run.run_key, simulator_actor_id=actor.id,
            simulator_credential_id=actor.bicycle_credential_id,
        )
        event = receive_bicycle_credential(body, _request(adapter), auth, db)
        if run.scenario == "DUPLICATE_READS" and not run.settings.get("draining"):
            receive_bicycle_credential(body, _request(adapter), auth, db)
        return event
    body = LprEventIn(
        external_event_id=_event_id(run, actor, direction),
        parking_lot_id=actor.parking_lot_id, access_point_id=point.id,
        direction=direction, observed_plate=actor.plate,
        confidence=92, scenario="NORMAL" if run.settings.get("draining") else _scenario_read_mode(run.scenario),
        simulator_run_key=run.run_key, simulator_actor_id=actor.id,
    )
    event = receive_lpr_event(body, _request(adapter), auth, db)
    if run.scenario == "DUPLICATE_READS" and not run.settings.get("draining"):
        receive_lpr_event(body, _request(adapter), auth, db)
    return event


def _schedule_next_tick(db, run: SimulationRun, now: datetime) -> datetime:
    """Wake the worker for the next due spawn, actor action, or delayed observation."""
    scheduled: list[datetime] = []
    if bool(run.settings.get("continuous")) or run.next_ordinal <= run.max_movements:
        scheduled.append(as_utc(run.next_spawn_at))
    actor_time = db.scalar(select(func.min(SimulationActor.next_action_at)).where(
        SimulationActor.run_id == run.id,
        SimulationActor.world_state.in_(("QUEUED", "ENTRY_PENDING", "INSIDE", "EXIT_PENDING")),
    ))
    if actor_time is not None:
        scheduled.append(as_utc(actor_time))
    for observation in run.settings.get("smartcampus_demo", {}).get("pending_observations", []):
        try:
            scheduled.append(as_utc(datetime.fromisoformat(observation["due_at"])))
        except (KeyError, TypeError, ValueError):
            continue
    if not scheduled:
        return now + timedelta(seconds=1)
    next_tick = min(scheduled)
    return next_tick if next_tick > now else now + timedelta(milliseconds=100)


def advance_one_tick(run_id: int, adapter=None, *, at: datetime | None = None,
                     session_factory=SessionLocal) -> bool:
    """Process one durable world action; callable from the scheduler and tests."""
    adapter = adapter or MockHikvisionAdapter()
    now = at or now_utc()
    with session_factory() as db:
        run = db.get(SimulationRun, run_id)
        if run is None or run.status != "RUNNING":
            return False
        delivered_count = deliver_due_observations(db, run, now)
        continuous = bool(run.settings.get("continuous"))
        if (continuous or run.next_ordinal <= run.max_movements) and as_utc(run.next_spawn_at) <= now:
            _make_actor(db, run, now)
            db.flush()
        actor = db.scalar(select(SimulationActor).where(
            SimulationActor.run_id == run.id,
            SimulationActor.world_state.in_(("QUEUED", "ENTRY_PENDING", "INSIDE", "EXIT_PENDING")),
            SimulationActor.next_action_at <= now,
        ).order_by(SimulationActor.next_action_at, SimulationActor.ordinal).limit(1))
        if actor is None:
            active = db.scalar(select(SimulationActor.id).where(
                SimulationActor.run_id == run.id,
                SimulationActor.world_state.in_(("QUEUED", "ENTRY_PENDING", "INSIDE", "EXIT_PENDING")),
            ).limit(1))
            if not continuous and run.next_ordinal > run.max_movements and active is None:
                run.status = "COMPLETED"
                run.stopped_at = now
            else:
                run.next_tick_at = _schedule_next_tick(db, run, now)
            db.commit()
            return bool(delivered_count)

        auth = _admin_context(db, run.owner_user_id)
        try:
            if actor.world_state == "QUEUED":
                event = _read(db, run, actor, "ENTRY", adapter, auth)
                if event is None:
                    actor.world_state = "ERROR"
                    actor.last_error = "No active entry camera"
                else:
                    actor.last_access_event_id = event["id"]
                    actor.world_state = "ENTRY_PENDING" if event["decision"] == "ALLOW" else "DENIED"
                    actor.last_error = None if event["decision"] == "ALLOW" else (event["reason"] or event["decision"])
                    actor.next_action_at = now + timedelta(milliseconds=250)
                    observe_world_transition(db, run, actor, "ENTRY", now)
            elif actor.world_state in ("ENTRY_PENDING", "EXIT_PENDING"):
                event = db.get(AccessEvent, actor.last_access_event_id)
                if event is None:
                    actor.world_state = "ERROR"
                    actor.last_error = "Pending access event is missing"
                elif event.passage_confirmed_at is None:
                    earlier_open = db.scalar(select(AccessEvent.id).where(
                        AccessEvent.access_point_id == event.access_point_id,
                        AccessEvent.authorization_result == "ALLOW",
                        AccessEvent.command_status == "OPENED",
                        AccessEvent.passage_confirmed_at.is_(None),
                        AccessEvent.id < event.id,
                    ).order_by(AccessEvent.id).limit(1)) if run.settings.get("draining") else None
                    if earlier_open is not None:
                        # One lane cannot confirm several virtual vehicles while its barrier
                        # is being closed by the preceding passage.
                        actor.next_action_at = now + timedelta(milliseconds=250)
                    else:
                        result = confirm_passage(event.id, _request(adapter), auth, db)
                        actor.last_access_event_id = result["event"]["id"]
                        if event.direction == "ENTRY":
                            actor.world_state = "INSIDE"
                            speed = max(25, run.speed_percent) / 100
                            duration = 0 if run.settings.get("draining") else random.Random(run.seed + actor.ordinal).randint(45, 150) / speed
                            actor.planned_departure_at = now + timedelta(seconds=duration)
                            actor.next_action_at = actor.planned_departure_at
                        else:
                            actor.world_state = "OUTSIDE"
                            actor.world_exited_at = now
                else:
                    actor.world_state = "INSIDE" if event.direction == "ENTRY" else "OUTSIDE"
                    if event.direction == "ENTRY":
                        actor.planned_departure_at = now + timedelta(seconds=0 if run.settings.get("draining") else 60)
                        actor.next_action_at = actor.planned_departure_at
                    else:
                        actor.world_exited_at = now
            elif actor.world_state == "INSIDE":
                exit_point = _exit_point(db, actor.parking_lot_id)
                if exit_point is None or (run.scenario == "ENTRY_ONLY" and not run.settings.get("draining")):
                    # No exit camera means CampusMove cannot infer this world transition.
                    actor.world_state = "OUTSIDE"
                    actor.world_exited_at = now
                    actor.last_error = "WORLD_EXIT_UNOBSERVED"
                else:
                    pending_exit = db.scalar(select(AccessEvent.id).where(
                        AccessEvent.access_point_id == exit_point.id,
                        AccessEvent.authorization_result == "ALLOW",
                        AccessEvent.command_status == "OPENED",
                        AccessEvent.passage_confirmed_at.is_(None),
                    ).limit(1)) if run.settings.get("draining") else None
                    if pending_exit is not None:
                        actor.next_action_at = now + timedelta(milliseconds=250)
                    else:
                        event = _read(db, run, actor, "EXIT", adapter, auth)
                        if event is None:
                            actor.world_state = "ERROR"
                            actor.last_error = "Exit reading was not produced"
                        else:
                            actor.last_access_event_id = event["id"]
                            actor.world_state = "EXIT_PENDING" if event["decision"] == "ALLOW" else "ERROR"
                            actor.last_error = None if event["decision"] == "ALLOW" else (event["reason"] or event["decision"])
                            actor.next_action_at = now + timedelta(milliseconds=250)
                            observe_world_transition(db, run, actor, "EXIT", now)
            run.tick_count += 1
            run.next_tick_at = _schedule_next_tick(db, run, now)
            db.commit()
            return True
        except HTTPException as exc:
            db.rollback()
            with session_factory() as recovery:
                item = recovery.get(SimulationActor, actor.id)
                if item is not None:
                    if item.world_state in ("ENTRY_PENDING", "EXIT_PENDING"):
                        item.world_state = "ERROR"
                        item.last_error = str(exc.detail)[:240]
                    else:
                        item.last_error = "HTTPException"
                        item.next_action_at = now + timedelta(seconds=5)
                recovery.commit()
            return False
        except Exception as exc:  # noqa: BLE001 - persist unexpected worker failures for operator review
            db.rollback()
            with session_factory() as recovery:
                item = recovery.get(SimulationActor, actor.id)
                if item is not None and item.world_state not in ("OUTSIDE", "DENIED"):
                    item.last_error = type(exc).__name__
                    item.next_action_at = now + timedelta(seconds=5)
                recovery.commit()
            return False


async def run_scheduler(app) -> None:
    """One scheduler coroutine per process; PostgreSQL elects the active worker."""
    if not worker_enabled():
        return
    last_notification_maintenance = 0.0
    while True:
        if time.monotonic() - last_notification_maintenance >= 30:
            try:
                await asyncio.to_thread(_maintain_notifications)
            except asyncio.CancelledError:
                raise
            except Exception:
                logger.exception("Automated notification maintenance failed")
            last_notification_maintenance = time.monotonic()
        if not getattr(app.state.hikvision_adapter, "simulated_readings_enabled", False):
            await asyncio.sleep(1)
            continue
        try:
            with worker_lock() as acquired:
                if acquired:
                    with SessionLocal() as db:
                        run_id = db.scalar(select(SimulationRun.id).where(
                            SimulationRun.status == "RUNNING",
                            SimulationRun.next_tick_at <= now_utc(),
                        ).order_by(SimulationRun.next_tick_at, SimulationRun.id).limit(1))
                    if run_id is not None:
                        # Drain all actions already due in this scheduling window. This keeps
                        # high-intensity runs from queuing barrier confirmations past expiry.
                        for _ in range(16):
                            progressed = await asyncio.to_thread(
                                advance_one_tick, run_id, app.state.hikvision_adapter,
                            )
                            if not progressed:
                                break
        except asyncio.CancelledError:
            raise
        except Exception:
            # A transient DB/device simulation issue must not kill the process lifecycle task.
            logger.exception("Autonomous simulator scheduler tick failed")
        await asyncio.sleep(0.5)


def _maintain_notifications() -> None:
    with SessionLocal() as db:
        run_notification_maintenance(db)
