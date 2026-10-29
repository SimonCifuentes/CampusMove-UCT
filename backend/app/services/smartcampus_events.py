"""Persistence and optional exact-plate assessment for Smart Campus observations."""

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.integrations.smartcampus import (
    AssociationLevel,
    OperationalDirection,
    PlateInformation,
    SmartCampusAdapter,
)
from app.models import AccessEvent, AccessPoint, ParkingLot, Vehicle
from app.security import as_utc, utcnow
from app.services.access_control import assess_access
from app.services.smartcampus_occupancy import recompute_estimate


def _configured_directions(
    point: AccessPoint, *, source: str, camera_name: str | None,
) -> dict[str, str] | None:
    config = point.integration_config or {}
    smartcampus = config.get("smartcampus", {}) if isinstance(config, dict) else {}
    mapping = None
    if isinstance(smartcampus, dict):
        source_maps = smartcampus.get("direction_map_by_source", {})
        camera_maps = source_maps.get(source, {}) if isinstance(source_maps, dict) else {}
        if isinstance(camera_maps, dict) and camera_name:
            mapping = camera_maps.get(camera_name)
        # Old point-level mappings belong to the local mock/demo only. Never
        # let a demo calibration silently classify real institutional events.
        if mapping is None and source == "SMART_CAMPUS_MOCK":
            mapping = smartcampus.get("direction_map")
    return mapping if isinstance(mapping, dict) else None


def persist_observation(
    db: Session,
    *,
    parking_lot_id: int,
    access_point_id: int,
    payload: dict,
    adapter: SmartCampusAdapter,
    configured_directions: dict[str, str] | None = None,
) -> AccessEvent:
    """Persist one read-only event; never emits barrier commands or sessions.

    Full-plate identity matching is disabled unless explicitly enabled by an
    authorized institutional source. Masked and null readings never query assets.
    """
    lot = db.scalar(select(ParkingLot).where(ParkingLot.id == parking_lot_id).with_for_update())
    point = db.get(AccessPoint, access_point_id)
    if lot is None or point is None or point.parking_lot_id != lot.id:
        raise ValueError("Access point must belong to the selected parking lot")

    event_source = "SMART_CAMPUS_MOCK" if adapter.mode == "smartcampus_mock" else "SMART_CAMPUS"
    camera_name = payload.get("camara") if isinstance(payload.get("camara"), str) else None
    direction_map = (configured_directions if configured_directions is not None else
                     _configured_directions(point, source=event_source, camera_name=camera_name))
    event = adapter.normalize(payload, configured_directions=direction_map)
    existing = db.scalar(select(AccessEvent).where(
        AccessEvent.source == event_source,
        AccessEvent.external_event_id == event.event_fingerprint,
    ))
    if existing is not None:
        duplicate_payload = dict(existing.raw_payload or {})
        duplicate_payload["duplicate_observation_count"] = int(
            duplicate_payload.get("duplicate_observation_count", 0)
        ) + 1
        existing.raw_payload = duplicate_payload
        from app.services.live_events import record_live_event

        record_live_event(
            db, "smartcampus.duplicate", "smartcampus_observation",
            f"{existing.id}:{duplicate_payload['duplicate_observation_count']}",
            parking_lot_id=lot.id,
            payload={"access_event_id": existing.id,
                     "duplicate_observation_count": duplicate_payload["duplicate_observation_count"]},
        )
        return existing

    prior_latest = db.scalar(select(func.max(AccessEvent.observed_at)).where(
        AccessEvent.parking_lot_id == lot.id,
        AccessEvent.source == event_source,
    ))
    received_out_of_order = bool(
        prior_latest and as_utc(event.original.fecha) < as_utc(prior_latest)
    )

    direction = event.operational_direction.value
    reading_status = {
        PlateInformation.COMPLETE: "READ",
        PlateInformation.MASKED: "READ_MASKED",
        PlateInformation.NULL: "UNREADABLE",
        PlateInformation.INVALID: "INVALID",
    }[event.plate_information]
    authorized_complete = (
        adapter.mode == "smartcampus_readonly"
        and
        adapter.allow_full_plate_identity
        and event.plate_information is PlateInformation.COMPLETE
        and event.normalized_plate is not None
    )
    vehicle = db.scalar(select(Vehicle).where(Vehicle.plate == event.normalized_plate)) if authorized_complete else None
    association = AssociationLevel.VALIDATED if vehicle is not None else event.association_level
    observed_at = as_utc(event.original.fecha)
    camera_state = str(event.original.model_extra.get("estado_camara", "CONNECTED")).upper()
    row = AccessEvent(
        parking_lot_id=lot.id,
        access_point_id=point.id,
        source=event_source,
        external_event_id=event.event_fingerprint,
        direction=direction,
        observed_plate=event.displayed_plate,
        normalized_plate=event.normalized_plate if authorized_complete else None,
        reading_status="CAMERA_DOWN" if camera_state not in {"CONNECTED", "ONLINE", "OK"} else reading_status,
        observed_at=observed_at,
        vehicle_id=vehicle.id if vehicle is not None else None,
        user_id=vehicle.user_id if vehicle is not None else None,
        authorization_result="OBSERVED_ONLY",
        decision_reason=("DIRECTION_UNMAPPED" if direction == OperationalDirection.UNKNOWN.value
                         else "OBSERVATION_ONLY"),
        raw_payload={
            "fecha": event.original.fecha.isoformat(),
            "punto": event.original.punto,
            "acceso": event.original.acceso,
            "camara": event.original.model_extra.get("camara"),
            "sentido": event.original.sentido,
            "patente": event.original.patente,
            "plate_information": event.plate_information.value,
            "association_level": association.value,
            "operational_direction": direction,
            "source_type": ("SMART_CAMPUS_MOCK" if adapter.mode == "smartcampus_mock"
                            else "SMART_CAMPUS_OBSERVATION"),
            "estado_camara": camera_state,
            "received_out_of_order": received_out_of_order,
        },
    )
    db.add(row)
    db.flush()

    # Reuse the policy engine only for an explicitly authorized complete plate
    # with a validated operational direction. This is an assessment record only.
    if authorized_complete and vehicle is not None and direction in ("ENTRY", "EXIT"):
        assessment = assess_access(
            db, lot, point, direction, event.normalized_plate, reading_status, utcnow(),
        )
        row.authorization_result = assessment.outcome
        row.decision_reason = assessment.reason
        row.reservation_id = assessment.reservation_id
        row.parking_session_id = assessment.session_id

    recompute_estimate(db, lot.id, event_source)
    estimate = (row.raw_payload or {}).get("occupancy_estimate", {})
    from app.services.live_events import record_live_event

    live_payload = {
        "access_event_id": row.id,
        "access_point_id": point.id,
        "reading_status": row.reading_status,
        "direction": row.direction,
        "plate_information": (row.raw_payload or {}).get("plate_information"),
        "estimate_status": estimate.get("status"),
        "estimated_occupancy": estimate.get("count_after"),
        "source": event_source,
    }
    record_live_event(
        db, "smartcampus.observation", "smartcampus_observation", row.id,
        parking_lot_id=lot.id, payload=live_payload,
    )
    if estimate.get("status") == "OBSERVED_ESTIMATE":
        record_live_event(
            db, "occupancy.estimated", "smartcampus_observation", row.id,
            parking_lot_id=lot.id,
            payload={"access_event_id": row.id, "count": estimate.get("count_after"),
                     "source": event_source, "physical_passage_confirmed": False},
        )
    else:
        record_live_event(
            db, "smartcampus.reconciliation_needed", "smartcampus_observation", row.id,
            parking_lot_id=lot.id,
            payload={"access_event_id": row.id, "reason": estimate.get("status"),
                     "estimated_occupancy": estimate.get("count_after")},
        )
    if row.reading_status == "CAMERA_DOWN":
        record_live_event(
            db, "smartcampus.camera_status", "smartcampus_observation", row.id,
            parking_lot_id=lot.id, payload={"access_point_id": point.id, "status": "DISCONNECTED"},
        )
    return row
