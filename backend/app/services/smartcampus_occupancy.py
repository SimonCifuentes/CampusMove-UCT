"""Traceable occupancy estimate from read-only Smart Campus observations.

This is deliberately an estimate, not a physical passage confirmation. Only an
explicit per-camera sense mapping can change the estimated count. A manually
audited OccupancyObservation is the only calibrated baseline.
"""

from __future__ import annotations

from copy import deepcopy
from datetime import datetime, timedelta

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import AccessEvent, AccessPoint, AuditLog, OccupancyObservation, ParkingLot
from app.security import as_utc
from app.services.asset_registry import normalize_plate

SOURCES = ("SMART_CAMPUS", "SMART_CAMPUS_MOCK")


def _mapping(point: AccessPoint | None, source: str) -> dict[str, str]:
    config = point.integration_config if point and isinstance(point.integration_config, dict) else {}
    smart = config.get("smartcampus", {}) if isinstance(config, dict) else {}
    if not isinstance(smart, dict):
        return {}
    by_source = smart.get("direction_map_by_source", {})
    camera_maps = by_source.get(source, {}) if isinstance(by_source, dict) else {}
    directions: dict[str, str] = {}
    if isinstance(camera_maps, dict):
        for mapping in camera_maps.values():
            if isinstance(mapping, dict):
                directions.update({str(key).casefold(): str(value).upper() for key, value in mapping.items()})
    # Legacy point-level maps are retained for existing local simulations only.
    if source == "SMART_CAMPUS_MOCK" and not directions:
        legacy = smart.get("direction_map", {})
        if isinstance(legacy, dict):
            directions.update({str(key).casefold(): str(value).upper() for key, value in legacy.items()})
    return directions


def recompute_estimate(db: Session, parking_lot_id: int, source: str = "SMART_CAMPUS_MOCK") -> dict:
    """Rebuild a deterministic timeline so late arrivals do not skew the total."""
    if source not in SOURCES:
        raise ValueError("Unsupported Smart Campus observation source")
    lot = db.scalar(select(ParkingLot).where(ParkingLot.id == parking_lot_id).with_for_update())
    if lot is None:
        raise ValueError("Parking lot not found")

    baseline = db.scalar(select(OccupancyObservation).where(
        OccupancyObservation.parking_lot_id == parking_lot_id,
        OccupancyObservation.source == "MANAGER_ADJUSTMENT",
    ).order_by(OccupancyObservation.observed_at.desc(), OccupancyObservation.id.desc()).limit(1))
    baseline_at = baseline.observed_at if baseline else None
    count = baseline.count if baseline else 0

    events = list(db.scalars(select(AccessEvent).where(
        AccessEvent.parking_lot_id == parking_lot_id,
        AccessEvent.source == source,
    ).order_by(AccessEvent.observed_at, AccessEvent.id)))
    # A baseline applies only to events after its observation time. Equal-time
    # events remain pending because OccupancyObservation has no event sequence.
    if baseline_at is not None:
        for event in events:
            if event.observed_at <= baseline_at:
                _write_estimate(event, "BEFORE_BASELINE", None, "La observación precede a la conciliación.")

    relevant = [event for event in events if baseline_at is None or event.observed_at > baseline_at]
    pending = 0
    inconsistent = 0
    counted = 0
    duplicate_observations = 0
    last_counted_plate_direction: dict[tuple[str, str], datetime] = {}
    samples: list[dict] = []
    for event in relevant:
        data = event.raw_payload if isinstance(event.raw_payload, dict) else {}
        camera_state = str(data.get("estado_camara", "CONNECTED")).upper()
        plate_key = None
        if data.get("plate_information") == "COMPLETE" and isinstance(data.get("patente"), str):
            try:
                plate_key = normalize_plate(data["patente"])
            except ValueError:
                plate_key = None
        if camera_state in {"CONNECTED", "ONLINE", "OK"} and event.direction in {"ENTRY", "EXIT"} and plate_key:
            identity_direction = (plate_key, event.direction)
            previous_at = last_counted_plate_direction.get(identity_direction)
            event_time = as_utc(event.observed_at)
            if previous_at is not None and event_time - previous_at <= timedelta(seconds=120):
                duplicate_observations += 1
                _write_estimate(event, "DUPLICATE_CAMERA_READ", count,
                                "La misma patente completa y dirección ya se contaron en otra lectura dentro de 2 minutos.")
                refreshed = event.raw_payload or {}
                estimate = refreshed.get("occupancy_estimate", {})
                samples.append({
                    "event_id": event.id, "observed_at": event.observed_at,
                    "source": event.source, "direction": event.direction,
                    "plate_information": refreshed.get("plate_information", "UNKNOWN"),
                    "status": estimate.get("status"), "count_after": estimate.get("count_after"),
                    "reason": estimate.get("reason"),
                    "received_out_of_order": bool(refreshed.get("received_out_of_order", False)),
                })
                continue
            last_counted_plate_direction[identity_direction] = event_time

        if camera_state not in {"CONNECTED", "ONLINE", "OK"}:
            pending += 1
            _write_estimate(event, "PENDING_CAMERA", count, "La cámara está desconectada en la simulación.")
        elif event.direction not in {"ENTRY", "EXIT"}:
            pending += 1
            _write_estimate(event, "PENDING_DIRECTION", count, "El sentido relativo no tiene mapeo operativo validado.")
        else:
            delta = 1 if event.direction == "ENTRY" else -1
            next_count = count + delta
            if next_count < 0 or next_count > lot.capacity:
                pending += 1
                inconsistent += 1
                _write_estimate(event, "PENDING_INCONSISTENCY", count,
                                "El movimiento excedería los límites del recinto; conteo preservado.")
            else:
                count = next_count
                counted += 1
                # No session, authorization, or confirmed physical passage is
                # inferred from this estimate, including null/masked plates.
                _write_estimate(event, "OBSERVED_ESTIMATE", count,
                                "Conteo direccional estimado; paso físico no confirmado por el contrato.")
        refreshed = event.raw_payload or {}
        estimate = refreshed.get("occupancy_estimate", {})
        samples.append({
            "event_id": event.id,
            "observed_at": event.observed_at,
            "source": event.source,
            "direction": event.direction,
            "plate_information": refreshed.get("plate_information", "UNKNOWN"),
            "status": estimate.get("status"),
            "count_after": estimate.get("count_after"),
            "reason": estimate.get("reason"),
            "received_out_of_order": bool(refreshed.get("received_out_of_order", False)),
        })

    points = list(db.scalars(select(AccessPoint).where(
        AccessPoint.parking_lot_id == parking_lot_id, AccessPoint.is_active.is_(True),
    )))
    mappings = [_mapping(point, source) for point in points]
    has_exit_mapping = any("EXIT" in mapping.values() for mapping in mappings)
    warnings = ["BASELINE_UNCALIBRATED"] if baseline is None else []
    if not has_exit_mapping:
        warnings.append("EXIT_NOT_MAPPED; occupancy may increase without observed exits")
    if pending:
        warnings.append("PENDING_OBSERVATIONS_PRESERVE_LAST_ESTIMATE")
    warnings.append("ESTIMATE_ONLY; no physical passage confirmation is provided by the current contract")
    confidence = "LOW" if baseline is None or pending or not has_exit_mapping else "MEDIUM"
    reconciliations = list(db.scalars(select(AuditLog).where(
        AuditLog.action == "MANAGER_OCCUPANCY_ADJUSTMENT",
        AuditLog.resource_type == "parking_lot",
        AuditLog.resource_id == str(parking_lot_id),
    ).order_by(AuditLog.created_at.desc(), AuditLog.id.desc()).limit(20)))
    return {
        "parking_lot_id": parking_lot_id,
        "source": source,
        "capacity": lot.capacity,
        "estimated_occupancy": count,
        "confidence": confidence,
        "baseline": ({"count": baseline.count, "observed_at": baseline.observed_at,
                      "source": baseline.source} if baseline else None),
        "baseline_calibrated": baseline is not None,
        "observations": len(events),
        "counted_estimates": counted,
        "duplicate_observations": duplicate_observations,
        "pending_observations": pending,
        "inconsistencies": inconsistent,
        "masked_readings": sum((item.get("plate_information") == "MASKED") for item in
                                ((event.raw_payload or {}) for event in events)),
        "null_readings": sum((item.get("plate_information") == "NULL") for item in
                              ((event.raw_payload or {}) for event in events)),
        "warnings": warnings,
        "history": samples,
        "reconciliations": [{
            "id": row.id, "created_at": row.created_at, "actor_user_id": row.actor_user_id,
            "count": (row.details or {}).get("count"), "reason": (row.details or {}).get("reason"),
        } for row in reconciliations],
    }


def _write_estimate(event: AccessEvent, status: str, count: int | None, reason: str) -> None:
    payload = deepcopy(event.raw_payload) if isinstance(event.raw_payload, dict) else {}
    payload["occupancy_estimate"] = {
        "status": status,
        "count_after": count,
        "reason": reason,
        "physical_passage_confirmed": event.passage_confirmed_at is not None,
    }
    event.raw_payload = payload
