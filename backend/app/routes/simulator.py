"""Authenticated simulator workflow; no physical HikCentral calls."""

from datetime import datetime, timedelta
from typing import Annotated, Literal
from uuid import uuid4

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from pydantic import BaseModel, ConfigDict, Field, model_validator
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.models import (
    AccessEvent,
    AccessPoint,
    AuditLog,
    BarrierCommand,
    BicycleQrCredential,
    GuardApproval,
    IntegrationEvent,
    Notification,
    ParkingLot,
    ParkingSession,
    Reservation,
    SimulationActor,
    SimulationRun,
)
from app.routes.facilities import get_visible_lot, guard_lot_ids
from app.routes.operations import assigned_guard
from app.security import AuthContext, as_utc, get_auth, get_db, has_role, require_roles, utcnow
from app.services.access_control import assess_access, assess_bicycle_access
from app.services.automated_notifications import notify_operations
from app.services.live_events import record_live_event, record_occupancy_snapshot
from app.services.lot_policy import occupancy_snapshot
from app.services.reservations import availability_for_interval

router = APIRouter(prefix="/api/v1", tags=["simulator"])


class LprEventIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    external_event_id: str = Field(min_length=1, max_length=160)
    parking_lot_id: int = Field(gt=0)
    access_point_id: int = Field(gt=0)
    direction: Literal["ENTRY", "EXIT"]
    observed_plate: str | None = Field(default=None, max_length=32)
    observed_at: datetime | None = None
    confidence: int | None = Field(default=None, ge=0, le=100)
    scenario: Literal["NORMAL", "READ_ERROR", "DISCONNECTED", "BARRIER_ERROR"] = "NORMAL"
    simulator_run_key: str | None = Field(default=None, max_length=36)
    simulator_actor_id: int | None = Field(default=None, gt=0)

    @model_validator(mode="after")
    def validate_time(self):
        if self.observed_at is not None and self.observed_at.tzinfo is None:
            raise ValueError("Observed time must include a timezone")
        return self


class BicycleCredentialIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    external_event_id: str = Field(min_length=1, max_length=160)
    parking_lot_id: int = Field(gt=0)
    access_point_id: int = Field(gt=0)
    direction: Literal["ENTRY", "EXIT"]
    credential_identifier: str = Field(min_length=1, max_length=80)
    confidence: int | None = Field(default=100, ge=0, le=100)
    simulator_run_key: str | None = Field(default=None, max_length=36)
    simulator_actor_id: int | None = Field(default=None, gt=0)
    simulator_credential_id: int | None = Field(default=None, gt=0)


class GuardDecisionIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    reason: str = Field(min_length=3, max_length=1000)


class ManualExitIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    parking_session_id: int = Field(gt=0)
    access_point_id: int = Field(gt=0)
    reason: str = Field(min_length=3, max_length=1000)


def allowed_operator(db: Session, auth: AuthContext, lot_id: int) -> None:
    if has_role(auth.user, "ADMIN"):
        return
    if has_role(auth.user, "GUARD"):
        assigned_guard(db, auth, lot_id)
        return
    raise HTTPException(status_code=403, detail="Insufficient permissions")


def require_simulation_mode(request: Request) -> None:
    if not getattr(request.app.state.hikvision_adapter, "simulated_readings_enabled", False):
        raise HTTPException(
            status_code=409,
            detail="LPR simulation and passage confirmation require HIKVISION_MODE=mock",
        )


def same_reading(event: AccessEvent, body: LprEventIn) -> bool:
    observed = body.observed_plate if body.scenario in ("NORMAL", "BARRIER_ERROR") else None
    return (
        event.parking_lot_id == body.parking_lot_id and
        event.access_point_id == body.access_point_id and
        event.direction == body.direction and
        event.observed_plate == observed and
        event.confidence == body.confidence and
        (event.raw_payload or {}).get("scenario") == body.scenario and
        (event.raw_payload or {}).get("simulator_run_key") == body.simulator_run_key and
        (event.raw_payload or {}).get("simulator_actor_id") == body.simulator_actor_id and
        (body.observed_at is None or as_utc(event.observed_at) == as_utc(body.observed_at))
    )


def event_out(event: AccessEvent, point: AccessPoint | None = None) -> dict:
    classification = (
        "INACTIVE" if event.decision_reason == "INACTIVE_VEHICLE" else
        "REGISTERED" if event.vehicle_id is not None else
        "VISITOR" if event.normalized_plate and event.reading_status == "READ" else
        "UNDETERMINED"
    )
    return {
        "id": event.id, "external_event_id": event.external_event_id,
        "parking_lot_id": event.parking_lot_id, "access_point_id": event.access_point_id,
        "source": event.source, "direction": event.direction,
        "observed_plate": event.observed_plate, "normalized_plate": event.normalized_plate,
        "classification": "REGISTERED" if event.bicycle_id is not None else classification,
        "bicycle_id": event.bicycle_id, "reservation_id": event.reservation_id,
        "reading_status": event.reading_status, "confidence": event.confidence,
        "decision": event.authorization_result, "reason": event.decision_reason,
        "command_status": event.command_status,
        "passage_confirmed_at": event.passage_confirmed_at,
        "parking_session_id": event.parking_session_id,
        "barrier_state": point.barrier_state if point else None,
        "observed_at": event.observed_at,
    }


@router.post("/simulator/bicycle-credentials", status_code=201)
def receive_bicycle_credential(body: BicycleCredentialIn, request: Request,
                               auth: Annotated[AuthContext, Depends(get_auth)],
                               db: Annotated[Session, Depends(get_db)]):
    """Accept a MOCK bicycle identifier as a test credential; it is not a secure QR endpoint."""
    require_simulation_mode(request)
    allowed_operator(db, auth, body.parking_lot_id)
    if body.simulator_run_key is not None:
        credential = db.get(BicycleQrCredential, body.simulator_credential_id)
        actor = db.get(SimulationActor, body.simulator_actor_id)
        run = db.get(SimulationRun, actor.run_id) if actor is not None else None
        if (credential is None or actor is None or credential.simulator_run_key != body.simulator_run_key
            or run is None or run.run_key != body.simulator_run_key
            or credential.simulator_actor_id != actor.id or actor.parking_lot_id != body.parking_lot_id
            or actor.bicycle_credential_id != credential.id
            or actor.bicycle_identifier != body.credential_identifier
            or as_utc(credential.expires_at) <= utcnow() or credential.revoked_at is not None):
            raise HTTPException(status_code=401, detail="Invalid simulated QR credential")
    existing = db.scalar(select(AccessEvent).where(
        AccessEvent.source == "SIMULATOR", AccessEvent.external_event_id == body.external_event_id,
    ))
    if existing is not None:
        payload = existing.raw_payload or {}
        if (payload.get("credential_type") != "BICYCLE" or
                payload.get("credential_identifier") != body.credential_identifier or
                existing.parking_lot_id != body.parking_lot_id or
                existing.access_point_id != body.access_point_id or existing.direction != body.direction):
            raise HTTPException(status_code=409, detail="Event id belongs to another credential reading")
        return event_out(existing, db.get(AccessPoint, existing.access_point_id))
    lot = db.scalar(select(ParkingLot).where(
        ParkingLot.id == body.parking_lot_id, ParkingLot.kind == "BICYCLE",
    ).with_for_update())
    if lot is None:
        raise HTTPException(status_code=404, detail="Bicycle parking lot not found")
    point = db.scalar(select(AccessPoint).where(
        AccessPoint.id == body.access_point_id, AccessPoint.parking_lot_id == lot.id,
    ).with_for_update())
    if point is None:
        raise HTTPException(status_code=404, detail="Access point not found in this bicycle lot")
    adapter = request.app.state.hikvision_adapter
    reading = adapter.read_credential(point.id, body.credential_identifier,
                                      event_id=body.external_event_id)
    now = utcnow()
    event = AccessEvent(
        parking_lot_id=lot.id, access_point_id=point.id, source="SIMULATOR",
        external_event_id=reading.event_id, direction=body.direction,
        observed_plate=reading.identifier, normalized_plate=reading.identifier,
        reading_status=reading.status, confidence=body.confidence, observed_at=reading.observed_at,
        raw_payload={"scenario": "NORMAL", "credential_type": "BICYCLE",
                     "credential_identifier": body.credential_identifier,
                     "simulator_run_key": body.simulator_run_key,
                     "simulator_actor_id": body.simulator_actor_id},
    )
    db.add(event)
    db.flush()
    assessment = assess_bicycle_access(db, lot, point, body.direction,
                                       event.observed_plate, event.reading_status, now)
    event.authorization_result, event.decision_reason = assessment.outcome, assessment.reason
    event.normalized_plate, event.user_id = assessment.normalized_plate, assessment.user_id
    event.bicycle_id, event.reservation_id = assessment.bicycle_id, assessment.reservation_id
    event.parking_session_id = assessment.session_id
    db.add(IntegrationEvent(
        provider="SIMULATOR", external_event_id=reading.event_id, access_event_id=event.id,
        payload={"point_id": point.id, "direction": body.direction,
                 "credential_type": "BICYCLE", "simulator_run_key": body.simulator_run_key,
                 "simulator_actor_id": body.simulator_actor_id}, processing_status="DECIDED",
    ))
    if assessment.outcome == "ALLOW":
        issue_open(db, event, point, adapter)
    if assessment.outcome in ("DENY", "MANUAL_REVIEW", "PENDING_GUARD") and assessment.user_id is not None:
        db.add(Notification(recipient_user_id=assessment.user_id, notification_type="ACCESS_REJECTED",
                            title="Acceso requiere revisión", message="La lectura de tu bicicleta requiere revisión del personal.",
                            dedupe_key=f"bicycle-access-review:{event.id}"))
    record_live_event(db, "access.read", "access_event", event.id,
                      parking_lot_id=lot.id, user_id=event.user_id,
                      payload={"direction": event.direction, "decision": event.authorization_result,
                               "reason": event.decision_reason, "source": event.source,
                               "observed_at": event.observed_at.isoformat()})
    command = db.scalar(select(BarrierCommand).where(BarrierCommand.access_event_id == event.id,
                                                      BarrierCommand.action == "OPEN"))
    if command is not None:
        record_live_event(db, "barrier.changed", "barrier_command", command.id,
                          parking_lot_id=lot.id,
                          payload={"access_point_id": point.id, "state": point.barrier_state,
                                   "command_status": command.status, "action": command.action})
        if command.status == "ERROR":
            notify_operations(db, lot.id, "VIRTUAL_DEVICE_FAILURE", "Falla de barrera simulada",
                              f"La barrera {point.name} no pudo completar el comando.",
                              f"virtual-device-failure:{event.id}")
    db.commit()
    return event_out(event, point)


def issue_open(db: Session, event: AccessEvent, point: AccessPoint, adapter,
               *, simulate_error: bool = False) -> None:
    point.barrier_state = "OPENING"
    command = BarrierCommand(access_event_id=event.id, access_point_id=point.id,
                             action="OPEN", status="REQUESTED")
    db.add(command)
    db.flush()
    if simulate_error:
        adapter.set_connected(point.id, False)
    try:
        result = adapter.request_open(point.id)
    finally:
        if simulate_error:
            adapter.set_connected(point.id, True)
    command.completed_at = utcnow()
    if result.status == "DEVICE_ERROR":
        command.status = "ERROR"
        point.barrier_state = "ERROR"
        event.command_status = "ERROR"
        event.authorization_result = "MANUAL_REVIEW"
        event.decision_reason = "BARRIER_ERROR"
    else:
        command.status = "COMPLETED"
        point.barrier_state = "OPEN"
        event.command_status = "OPENED"
        event.confirmation_expires_at = utcnow() + timedelta(minutes=2)
    record_live_event(db, "barrier.changed", "barrier_command", command.id,
                      parking_lot_id=point.parking_lot_id,
                      payload={"access_point_id": point.id, "state": point.barrier_state,
                               "command_status": command.status, "action": command.action})


def close_barrier(db: Session, event: AccessEvent, point: AccessPoint, lot: ParkingLot,
                  adapter, *, force: bool = False) -> None:
    if point.barrier_mode == "NORMALLY_OPEN" and point.direction == "EXIT":
        point.barrier_state = "OPEN"
        if hasattr(adapter, "sync_barrier_state"):
            adapter.sync_barrier_state(point.id, "OPEN")
        return
    if not force and point.barrier_mode == "NORMALLY_OPEN" and lot.access_policy == "OPEN":
        available = availability_for_interval(db, lot, utcnow(), utcnow() + timedelta(minutes=30))
        if available.unreserved_capacity > 0:
            return
    point.barrier_state = "CLOSING"
    command = BarrierCommand(access_event_id=event.id, access_point_id=point.id,
                             action="CLOSE", status="REQUESTED")
    db.add(command)
    result = adapter.close_barrier(point.id)
    command.completed_at = utcnow()
    command.status = "ERROR" if result.status == "DEVICE_ERROR" else "COMPLETED"
    point.barrier_state = "ERROR" if result.status == "DEVICE_ERROR" else "CLOSED"
    record_live_event(db, "barrier.changed", "barrier_command", command.id,
                      parking_lot_id=point.parking_lot_id,
                      payload={"access_point_id": point.id, "state": point.barrier_state,
                               "command_status": command.status, "action": command.action})


@router.post("/simulator/lpr-events", status_code=201)
def receive_lpr_event(body: LprEventIn, request: Request,
                      auth: Annotated[AuthContext, Depends(get_auth)],
                      db: Annotated[Session, Depends(get_db)]):
    require_simulation_mode(request)
    allowed_operator(db, auth, body.parking_lot_id)
    existing = db.scalar(select(AccessEvent).where(
        AccessEvent.source == "SIMULATOR", AccessEvent.external_event_id == body.external_event_id,
    ))
    if existing is not None:
        if not same_reading(existing, body):
            raise HTTPException(status_code=409, detail="Event id belongs to another reading")
        return event_out(existing, db.get(AccessPoint, existing.access_point_id))
    lot = db.scalar(select(ParkingLot).where(ParkingLot.id == body.parking_lot_id).with_for_update())
    if lot is None:
        raise HTTPException(status_code=404, detail="Parking lot not found")
    point = db.scalar(select(AccessPoint).where(
        AccessPoint.id == body.access_point_id, AccessPoint.parking_lot_id == lot.id,
    ).with_for_update())
    if point is None:
        raise HTTPException(status_code=404, detail="Access point not found in this lot")
    now = utcnow()
    if body.observed_at is not None and abs((as_utc(body.observed_at) - now).total_seconds()) > 120:
        raise HTTPException(status_code=422, detail="Observed time is outside the two-minute window")
    adapter = request.app.state.hikvision_adapter
    if body.scenario == "DISCONNECTED":
        adapter.set_connected(point.id, False)
    try:
        reading = adapter.read_plate(point.id, body.observed_plate,
                                     unreadable=body.scenario == "READ_ERROR",
                                     event_id=body.external_event_id)
    finally:
        if body.scenario == "DISCONNECTED":
            adapter.set_connected(point.id, True)
    event = AccessEvent(
        parking_lot_id=lot.id, access_point_id=point.id,
        source="SIMULATOR", external_event_id=reading.event_id,
        direction=body.direction, observed_plate=reading.observed_plate,
        observed_at=as_utc(body.observed_at) if body.observed_at else reading.observed_at,
        reading_status=reading.status, confidence=body.confidence,
        raw_payload={"scenario": body.scenario,
                     "simulator_run_key": body.simulator_run_key,
                     "simulator_actor_id": body.simulator_actor_id},
    )
    db.add(event)
    try:
        db.flush()
    except IntegrityError as exc:
        db.rollback()
        duplicate = db.scalar(select(AccessEvent).where(
            AccessEvent.source == "SIMULATOR", AccessEvent.external_event_id == body.external_event_id,
        ))
        if duplicate is None:
            raise HTTPException(status_code=409, detail="Event id already exists") from exc
        if not same_reading(duplicate, body):
            raise HTTPException(status_code=409, detail="Event id belongs to another reading")
        return event_out(duplicate, db.get(AccessPoint, duplicate.access_point_id))
    assessment = assess_access(db, lot, point, body.direction,
                               event.observed_plate, event.reading_status, now)
    event.authorization_result = assessment.outcome
    event.decision_reason = assessment.reason
    event.normalized_plate = assessment.normalized_plate
    event.vehicle_id = assessment.vehicle_id
    event.user_id = assessment.user_id
    event.reservation_id = assessment.reservation_id
    event.parking_session_id = assessment.session_id
    db.add(IntegrationEvent(provider="SIMULATOR", external_event_id=reading.event_id,
                            access_event_id=event.id,
                            payload={"point_id": point.id, "direction": body.direction,
                                     "simulator_run_key": body.simulator_run_key,
                                     "simulator_actor_id": body.simulator_actor_id},
                            processing_status="DECIDED"))
    if assessment.outcome == "ALLOW":
        issue_open(db, event, point, adapter, simulate_error=body.scenario == "BARRIER_ERROR")
    elif assessment.user_id is not None:
        db.add(Notification(recipient_user_id=assessment.user_id, notification_type="ACCESS_REJECTED",
                            title="Acceso requiere revisión", message="Un acceso de tu vehículo fue rechazado o necesita revisión.",
                            dedupe_key=f"vehicle-access-review:{event.id}"))
    record_live_event(db, "access.read", "access_event", event.id,
                      parking_lot_id=lot.id, user_id=event.user_id,
                      payload={"direction": event.direction, "decision": event.authorization_result,
                               "reason": event.decision_reason, "source": event.source,
                               "observed_at": event.observed_at.isoformat()})
    if event.command_status == "ERROR" or body.scenario in ("DISCONNECTED", "READ_ERROR"):
        notify_operations(db, lot.id, "VIRTUAL_DEVICE_FAILURE", "Falla de dispositivo simulado",
                          f"Se detectó {body.scenario.lower()} en {point.name}.",
                          f"virtual-device-failure:{event.id}")
    command = db.scalar(select(BarrierCommand).where(BarrierCommand.access_event_id == event.id,
                                                      BarrierCommand.action == "OPEN"))
    if command is not None:
        record_live_event(db, "barrier.changed", "barrier_command", command.id,
                          parking_lot_id=lot.id,
                          payload={"access_point_id": point.id, "state": point.barrier_state,
                                   "command_status": command.status, "action": command.action})
    db.commit()
    return event_out(event, point)


@router.post("/simulator/events/{event_id}/confirm-passage")
def confirm_passage(event_id: int, request: Request,
                    auth: Annotated[AuthContext, Depends(get_auth)],
                    db: Annotated[Session, Depends(get_db)]):
    require_simulation_mode(request)
    event = db.get(AccessEvent, event_id)
    if event is None or event.source != "SIMULATOR":
        raise HTTPException(status_code=404, detail="Simulator event not found")
    allowed_operator(db, auth, event.parking_lot_id)
    lot = db.scalar(select(ParkingLot).where(ParkingLot.id == event.parking_lot_id).with_for_update())
    db.refresh(event, with_for_update=True)
    point = db.scalar(select(AccessPoint).where(AccessPoint.id == event.access_point_id).with_for_update())
    if event.passage_confirmed_at is not None:
        raise HTTPException(status_code=409, detail="Passage already confirmed")
    if event.authorization_result != "ALLOW" or event.command_status != "OPENED":
        raise HTTPException(status_code=409, detail="Event has no valid opening command")
    adapter = request.app.state.hikvision_adapter
    if hasattr(adapter, "sync_barrier_state"):
        adapter.sync_barrier_state(point.id, point.barrier_state)
    now = utcnow()
    if as_utc(event.confirmation_expires_at) <= now or point.barrier_state != "OPEN":
        event.authorization_result = "DENY"
        event.decision_reason = "CONFIRMATION_EXPIRED"
        close_barrier(db, event, point, lot, adapter, force=True)
        db.commit()
        raise HTTPException(status_code=409, detail="Confirmation expired")
    if event.reading_status == "MANUAL":
        session = db.get(ParkingSession, event.parking_session_id)
        valid = session is not None and session.exited_at is None and session.parking_lot_id == lot.id
        assessment = None
    elif (event.raw_payload or {}).get("credential_type") == "BICYCLE":
        assessment = assess_bicycle_access(db, lot, point, event.direction,
                                           event.observed_plate, event.reading_status, now)
        valid = assessment.outcome == "ALLOW"
    else:
        assessment = assess_access(db, lot, point, event.direction, event.observed_plate,
                                   event.reading_status, now,
                                   guard_approved=event.guard_approval_id is not None)
        valid = assessment.outcome == "ALLOW"
    if not valid:
        event.authorization_result = "DENY"
        event.decision_reason = "REVALIDATION_FAILED" if assessment is None else assessment.reason
        close_barrier(db, event, point, lot, adapter, force=True)
        db.commit()
        raise HTTPException(status_code=409, detail="Access conditions changed")
    if not adapter.confirm_passage(point.id):
        event.authorization_result = "MANUAL_REVIEW"
        event.decision_reason = "PASSAGE_CONFIRMATION_FAILED"
        close_barrier(db, event, point, lot, adapter, force=True)
        db.commit()
        raise HTTPException(status_code=409, detail="Passage could not be confirmed")
    if event.direction == "ENTRY":
        # PostgreSQL lot lock serializes capacity decisions; unique active plate is a final safeguard.
        session = ParkingSession(
            parking_lot_id=lot.id, reservation_id=assessment.reservation_id,
            user_id=assessment.user_id, vehicle_id=assessment.vehicle_id,
            bicycle_id=assessment.bicycle_id,
            observed_plate=event.observed_plate, normalized_plate=assessment.normalized_plate,
            identity_type=assessment.identity_type, entry_source="SIMULATOR",
            authorization_result="ALLOWED", entry_access_point_id=point.id,
            entered_at=now,
        )
        try:
            with db.begin_nested():
                db.add(session)
                db.flush()
        except IntegrityError:
            event.authorization_result = "DENY"
            event.decision_reason = "ALREADY_INSIDE"
            close_barrier(db, event, point, lot, adapter, force=True)
            db.commit()
            raise HTTPException(status_code=409, detail="Vehicle already has an active session") from None
        if assessment.reservation_id is not None:
            reservation = db.get(Reservation, assessment.reservation_id)
            reservation.status = "USED"
    else:
        session = db.get(ParkingSession, event.parking_session_id if assessment is None else assessment.session_id)
        session.exited_at = now
        session.exit_access_point_id = point.id
    event.parking_session_id = session.id
    event.bicycle_id = session.bicycle_id
    event.passage_confirmed_at = now
    integration = db.scalar(select(IntegrationEvent).where(
        IntegrationEvent.provider == "SIMULATOR",
        IntegrationEvent.external_event_id == event.external_event_id,
    ))
    if integration is not None:
        integration.processing_status = "CONFIRMED"
        integration.processed_at = now
    db.flush()
    close_barrier(db, event, point, lot, adapter)
    count = record_occupancy_snapshot(db, event, now)
    record_live_event(db, "access.passage_confirmed", "access_event", event.id,
                      parking_lot_id=lot.id, user_id=event.user_id,
                      payload={"direction": event.direction, "session_id": session.id,
                               "source": event.source})
    commands = list(db.scalars(select(BarrierCommand).where(
        BarrierCommand.access_event_id == event.id,
    ).order_by(BarrierCommand.id)))
    for command in commands:
        record_live_event(db, "barrier.changed", "barrier_command", command.id,
                          parking_lot_id=lot.id,
                          payload={"access_point_id": point.id, "state": point.barrier_state,
                                   "command_status": command.status, "action": command.action})
    if event.direction == "ENTRY" and count >= lot.capacity:
        notify_operations(db, lot.id, "PARKING_FULL", "Recinto lleno",
                          f"El recinto {lot.name} alcanzó su capacidad registrada.",
                          f"parking-lot-full:{lot.id}:{event.id}")
    db.commit()
    return {"event": event_out(event, point),
            "occupancy": occupancy_snapshot(db, lot.id).effective}


@router.get("/simulator/events")
def list_simulator_events(auth: Annotated[AuthContext, Depends(get_auth)],
                          db: Annotated[Session, Depends(get_db)],
                          parking_lot_id: int | None = None,
                          limit: Annotated[int, Query(ge=1, le=100)] = 50):
    if not (has_role(auth.user, "ADMIN") or has_role(auth.user, "GUARD")):
        raise HTTPException(status_code=403, detail="Insufficient permissions")
    query = select(AccessEvent).where(AccessEvent.source == "SIMULATOR")
    if parking_lot_id is not None:
        if not has_role(auth.user, "ADMIN"):
            assigned_guard(db, auth, parking_lot_id)
        query = query.where(AccessEvent.parking_lot_id == parking_lot_id)
    elif not has_role(auth.user, "ADMIN"):
        query = query.where(AccessEvent.parking_lot_id.in_(guard_lot_ids(db, auth)))
    return [event_out(item, db.get(AccessPoint, item.access_point_id))
            for item in db.scalars(query.order_by(AccessEvent.id.desc()).limit(limit))]


@router.get("/parking-lots/{lot_id}/occupancy")
def lot_occupancy(lot_id: int, auth: Annotated[AuthContext, Depends(get_auth)],
                  db: Annotated[Session, Depends(get_db)]):
    lot = get_visible_lot(db, auth, lot_id)
    snapshot = occupancy_snapshot(db, lot_id)
    available = availability_for_interval(db, lot, utcnow(), utcnow() + timedelta(minutes=30))
    return {"parking_lot_id": lot_id, "capacity": lot.capacity,
            "recorded": snapshot.recorded, "external_confirmed": snapshot.external_confirmed,
            "effective": snapshot.effective,
            "unreserved_capacity": available.unreserved_capacity}


@router.get("/parking-lots/{lot_id}/sessions")
def lot_sessions(lot_id: int, auth: Annotated[AuthContext, Depends(get_auth)],
                 db: Annotated[Session, Depends(get_db)],
                 active_only: bool = True, limit: Annotated[int, Query(ge=1, le=100)] = 50):
    allowed_operator(db, auth, lot_id)
    query = select(ParkingSession).where(ParkingSession.parking_lot_id == lot_id)
    if active_only:
        query = query.where(ParkingSession.exited_at.is_(None))
    return [{"id": item.id, "normalized_plate": item.normalized_plate,
             "identity_type": item.identity_type, "entered_at": item.entered_at,
             "exited_at": item.exited_at, "reservation_id": item.reservation_id}
            for item in db.scalars(query.order_by(ParkingSession.id.desc()).limit(limit))]


@router.get("/guard/access-requests")
def guard_requests(auth: Annotated[AuthContext, Depends(require_roles("GUARD"))],
                   db: Annotated[Session, Depends(get_db)]):
    ids = guard_lot_ids(db, auth)
    query = select(AccessEvent).where(
        AccessEvent.source == "SIMULATOR", AccessEvent.authorization_result == "PENDING_GUARD",
        AccessEvent.parking_lot_id.in_(ids),
    ).order_by(AccessEvent.id)
    return [event_out(item, db.get(AccessPoint, item.access_point_id)) for item in db.scalars(query)]


@router.get("/guard/parking-lots/{lot_id}/summary")
def guard_lot_summary(lot_id: int, auth: Annotated[AuthContext, Depends(require_roles("GUARD"))],
                      db: Annotated[Session, Depends(get_db)]):
    """Return a small, privacy-preserving operational summary for an assigned lot."""
    assigned_guard(db, auth, lot_id)
    now = utcnow()
    upcoming = db.scalar(select(func.count()).select_from(Reservation).where(
        Reservation.parking_lot_id == lot_id,
        Reservation.status == "CONFIRMED",
        Reservation.starts_at >= now,
        Reservation.starts_at < now + timedelta(hours=2),
    )) or 0
    return {"parking_lot_id": lot_id, "upcoming_reservations": upcoming, "window_minutes": 120}


@router.get("/admin/access-requests")
def admin_requests(auth: Annotated[AuthContext, Depends(require_roles("ADMIN"))],
                   db: Annotated[Session, Depends(get_db)],
                   limit: Annotated[int, Query(ge=1, le=100)] = 50):
    query = select(AccessEvent).where(
        AccessEvent.source == "SIMULATOR", AccessEvent.authorization_result == "PENDING_GUARD",
    ).order_by(AccessEvent.id.desc()).limit(limit)
    return [event_out(item, db.get(AccessPoint, item.access_point_id)) for item in db.scalars(query)]


def decide_guard(event_id: int, result: str, reason: str, request: Request,
                 auth: AuthContext, db: Session):
    require_simulation_mode(request)
    event = db.get(AccessEvent, event_id)
    if event is None or event.source != "SIMULATOR":
        raise HTTPException(status_code=404, detail="Access request not found")
    assignment = assigned_guard(db, auth, event.parking_lot_id)
    if not assignment.can_approve_exceptions:
        raise HTTPException(status_code=403, detail="Guard cannot approve exceptions")
    lot = db.scalar(select(ParkingLot).where(ParkingLot.id == event.parking_lot_id).with_for_update())
    db.refresh(event, with_for_update=True)
    if event.authorization_result != "PENDING_GUARD":
        raise HTTPException(status_code=409, detail="Request already decided")
    point = db.scalar(select(AccessPoint).where(AccessPoint.id == event.access_point_id).with_for_update())
    approval = GuardApproval(parking_lot_id=lot.id, guard_user_id=auth.user.id,
                             normalized_plate=event.normalized_plate, result=result,
                             reason=reason.strip(), decided_at=utcnow())
    db.add(approval)
    db.flush()
    event.guard_approval_id = approval.id
    if result == "DENIED":
        event.authorization_result = "DENY"
        event.decision_reason = "GUARD_DENIED"
    else:
        assessment = assess_access(db, lot, point, event.direction,
                                   event.observed_plate, event.reading_status,
                                   utcnow(), guard_approved=True)
        event.authorization_result = assessment.outcome
        event.decision_reason = assessment.reason
        event.reservation_id = assessment.reservation_id
        if assessment.outcome == "ALLOW":
            issue_open(db, event, point, request.app.state.hikvision_adapter)
    db.add(AuditLog(actor_user_id=auth.user.id, action="SIMULATOR_GUARD_DECISION",
                    resource_type="access_event", resource_id=str(event.id),
                    details={"result": result}))
    db.commit()
    return event_out(event, point)


@router.post("/guard/access-requests/{event_id}/approve")
def approve_guard_request(event_id: int, body: GuardDecisionIn, request: Request,
                          auth: Annotated[AuthContext, Depends(require_roles("GUARD"))],
                          db: Annotated[Session, Depends(get_db)]):
    return decide_guard(event_id, "APPROVED", body.reason, request, auth, db)


@router.post("/guard/access-requests/{event_id}/reject")
def reject_guard_request(event_id: int, body: GuardDecisionIn, request: Request,
                         auth: Annotated[AuthContext, Depends(require_roles("GUARD"))],
                         db: Annotated[Session, Depends(get_db)]):
    return decide_guard(event_id, "DENIED", body.reason, request, auth, db)


@router.post("/simulator/manual-exits", status_code=201)
def manual_exit(body: ManualExitIn, request: Request,
                auth: Annotated[AuthContext, Depends(get_auth)],
                db: Annotated[Session, Depends(get_db)]):
    require_simulation_mode(request)
    session = db.get(ParkingSession, body.parking_session_id)
    if session is None or session.exited_at is not None:
        raise HTTPException(status_code=404, detail="Active session not found")
    allowed_operator(db, auth, session.parking_lot_id)
    lot = db.scalar(select(ParkingLot).where(ParkingLot.id == session.parking_lot_id).with_for_update())
    point = db.scalar(select(AccessPoint).where(
        AccessPoint.id == body.access_point_id, AccessPoint.parking_lot_id == lot.id,
    ).with_for_update())
    if point is None or not point.is_active or point.direction not in ("EXIT", "BIDIRECTIONAL"):
        raise HTTPException(status_code=409, detail="Valid exit point required")
    event_id = uuid4().hex
    event = AccessEvent(parking_lot_id=lot.id, access_point_id=point.id,
                        parking_session_id=session.id, source="SIMULATOR",
                        external_event_id=event_id, direction="EXIT",
                        observed_plate=session.observed_plate,
                        normalized_plate=session.normalized_plate,
                        reading_status="MANUAL", observed_at=utcnow(),
                        authorization_result="ALLOW", decision_reason="MANUAL_EXIT",
                        user_id=session.user_id, vehicle_id=session.vehicle_id,
                        reservation_id=session.reservation_id,
                        raw_payload={"manual": True})
    db.add(event)
    db.flush()
    db.add(IntegrationEvent(provider="SIMULATOR", external_event_id=event_id,
                            access_event_id=event.id, payload={"manual": True},
                            processing_status="DECIDED"))
    db.add(AuditLog(actor_user_id=auth.user.id, action="SIMULATOR_MANUAL_EXIT",
                    resource_type="access_event", resource_id=str(event.id),
                    details={"reason": body.reason.strip(), "session_id": session.id}))
    issue_open(db, event, point, request.app.state.hikvision_adapter)
    db.commit()
    return event_out(event, point)
