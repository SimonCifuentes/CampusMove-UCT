"""Infer likely camera roles from stored, real Smart Campus observations.

This is an evidence summary, not an automatic camera configuration. Full plates
are normalized only in memory to pair observations and are never returned.
Per-camera read and sense counts are independent: a vehicle need not be observed
by a second camera after crossing an entrance or exit.
"""

from __future__ import annotations

from collections import Counter, defaultdict
from datetime import UTC, datetime, timedelta
from statistics import median

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import AccessEvent, AccessPoint
from app.security import as_utc
from app.services.asset_registry import normalize_plate


MINIMUM_PAIRS_FOR_SUGGESTION = 5
DEDUPLICATION_SECONDS = 120


def analyze_camera_directions(
    db: Session,
    *,
    parking_lot_id: int,
    days: int = 7,
    max_gap_minutes: int = 2,
    camera_a: str | None = None,
    camera_b: str | None = None,
    start_at: datetime | None = None,
    end_at: datetime | None = None,
    now: datetime | None = None,
) -> dict:
    """Summarize same-plate camera sequences for a single lot and real source.

    Pairing uses complete plate equality in memory, consecutive observations
    only, and a bounded dwell interval. Simulated events are deliberately
    excluded by the source predicate.
    """
    if not 1 <= days <= 30:
        raise ValueError("days must be between 1 and 30")
    if not 1 <= max_gap_minutes <= 1440:
        raise ValueError("max_gap_minutes must be between 1 and 1440")
    camera_a = camera_a.strip() if camera_a else None
    camera_b = camera_b.strip() if camera_b else None
    if camera_a == "":
        camera_a = None
    if camera_b == "":
        camera_b = None
    if camera_a and camera_b and camera_a.casefold() == camera_b.casefold():
        raise ValueError("Selecciona dos cámaras distintas")
    selected_cameras = {camera for camera in (camera_a, camera_b) if camera} or None

    if (start_at is None) != (end_at is None):
        raise ValueError("Indica ambas fechas para delimitar el análisis")
    clock = now or datetime.now(UTC)
    start = start_at or clock - timedelta(days=days)
    end = end_at or clock
    if start.tzinfo is None or end.tzinfo is None or end <= start:
        raise ValueError("El período de análisis no es válido")
    if end - start > timedelta(days=30):
        raise ValueError("El análisis puede cubrir como máximo 30 días")
    events = db.scalars(
        select(AccessEvent)
        .where(
            AccessEvent.parking_lot_id == parking_lot_id,
            AccessEvent.source == "SMART_CAMPUS",
            AccessEvent.observed_at >= start,
            AccessEvent.observed_at <= end,
        )
        .order_by(AccessEvent.observed_at, AccessEvent.id)
    ).all()

    point_ids = {event.access_point_id for event in events if event.access_point_id is not None}
    points = {
        point.id: point
        for point in db.scalars(select(AccessPoint).where(AccessPoint.id.in_(point_ids))).all()
    } if point_ids else {}

    by_plate: dict[str, list[tuple[datetime, str, str]]] = defaultdict(list)
    full_plate_observations = 0
    camera_counts: Counter[str] = Counter()
    camera_sense_counts: dict[str, Counter[str]] = defaultdict(Counter)
    camera_total_counts: Counter[str] = Counter()
    for event in events:
        payload = event.raw_payload if isinstance(event.raw_payload, dict) else {}
        camera = payload.get("camara")
        if not isinstance(camera, str) or not camera.strip():
            point_code = payload.get("punto")
            access_name = payload.get("acceso")
            if isinstance(point_code, str) and isinstance(access_name, str):
                camera = f"{point_code.strip()} {access_name.strip()}"
            else:
                access_point = points.get(event.access_point_id)
                camera = access_point.name if access_point else f"Punto de acceso #{event.access_point_id or '?'}"
        camera = camera.strip()
        if selected_cameras is not None and camera not in selected_cameras:
            continue
        camera_total_counts[camera] += 1
        raw_sense = payload.get("sentido")
        sense = raw_sense.strip().casefold() if isinstance(raw_sense, str) else ""
        sense_key = sense if sense in {"acercandose", "alejandose"} else "desconocido"
        camera_sense_counts[camera][sense_key] += 1
        if payload.get("plate_information") != "COMPLETE":
            continue
        raw_plate = payload.get("patente")
        if not isinstance(raw_plate, str):
            continue
        try:
            plate_key = normalize_plate(raw_plate)
        except ValueError:
            continue
        full_plate_observations += 1
        camera_counts[camera] += 1
        # Direction is relative to each camera. Keep it alongside the timestamp;
        # never interpret "approaching" as a global entry or "receding" as exit.
        by_plate[plate_key].append((as_utc(event.observed_at), camera, sense))

    first_counts: Counter[str] = Counter()
    last_counts: Counter[str] = Counter()
    ordered_routes: dict[tuple[str, str], dict[str, list[float] | int]] = defaultdict(
        lambda: {
            "gaps": [],
            "approaching_then_receding": 0,
            "receding_then_approaching": 0,
            "approaching_then_approaching": 0,
            "receding_then_receding": 0,
            "other_or_unknown": 0,
            "sense_combinations": {},
        }
    )
    paired_events = 0
    sequence_examples: list[dict] = []
    max_gap = timedelta(minutes=max_gap_minutes)

    ordered_vehicles = sorted(by_plate.items(), key=lambda item: min(event[0] for event in item[1]))
    for vehicle_number, (_, plate_events) in enumerate(ordered_vehicles, start=1):
        plate_events.sort(key=lambda item: item[0])
        deduplicated: list[tuple[datetime, str, str]] = []
        for item in plate_events:
            if (deduplicated and item[1] == deduplicated[-1][1]
                    and item[0] - deduplicated[-1][0] <= timedelta(seconds=DEDUPLICATION_SECONDS)):
                continue
            deduplicated.append(item)

        for previous, current in zip(deduplicated, deduplicated[1:]):
            earlier_at, earlier_camera, earlier_sense = previous
            later_at, later_camera, later_sense = current
            gap = later_at - earlier_at
            if earlier_camera == later_camera or gap < timedelta(0) or gap > max_gap:
                continue
            first_counts[earlier_camera] += 1
            last_counts[later_camera] += 1
            route = ordered_routes[(earlier_camera, later_camera)]
            route["gaps"].append(gap.total_seconds() / 60)
            combination = f"{earlier_sense or 'desconocido'}->{later_sense or 'desconocido'}"
            combinations = route["sense_combinations"]
            combinations[combination] = combinations.get(combination, 0) + 1
            if earlier_sense == "acercandose" and later_sense == "alejandose":
                route["approaching_then_receding"] += 1
            elif earlier_sense == "alejandose" and later_sense == "acercandose":
                route["receding_then_approaching"] += 1
            elif earlier_sense == "acercandose" and later_sense == "acercandose":
                route["approaching_then_approaching"] += 1
            elif earlier_sense == "alejandose" and later_sense == "alejandose":
                route["receding_then_receding"] += 1
            else:
                route["other_or_unknown"] += 1
            paired_events += 1
            if len(sequence_examples) < 100:
                sequence_examples.append({
                    "vehicle_reference": f"Vehículo {vehicle_number:03d}",
                    "first_camera": earlier_camera,
                    "first_camera_sense": earlier_sense or "desconocido",
                    "first_seen_at": earlier_at.isoformat(),
                    "later_camera": later_camera,
                    "later_camera_sense": later_sense or "desconocido",
                    "later_seen_at": later_at.isoformat(),
                    "minutes_between_observations": round(gap.total_seconds() / 60, 1),
                })

    cameras = []
    for camera in sorted(camera_total_counts):
        first = first_counts[camera]
        last = last_counts[camera]
        sample_count = first + last
        first_share = first / sample_count if sample_count else None
        suggestion = "INSUFFICIENT_EVIDENCE"
        confidence = "LOW"
        if sample_count >= MINIMUM_PAIRS_FOR_SUGGESTION and first_share is not None:
            if first_share >= 0.8:
                suggestion = "PROBABLE_ENTRY"
            elif first_share <= 0.2:
                suggestion = "PROBABLE_EXIT"
            else:
                suggestion = "AMBIGUOUS"
            if sample_count >= 20 and (first_share >= 0.9 or first_share <= 0.1):
                confidence = "HIGH"
            elif sample_count >= 10 and (first_share >= 0.8 or first_share <= 0.2):
                confidence = "MEDIUM"

        cameras.append({
            "camera": camera,
            "total_observations": camera_total_counts[camera],
            "full_plate_observations": camera_counts[camera],
            "approaching_observations": camera_sense_counts[camera]["acercandose"],
            "receding_observations": camera_sense_counts[camera]["alejandose"],
            "unknown_sense_observations": camera_sense_counts[camera]["desconocido"],
            "paired_as_first": first,
            "paired_as_later": last,
            "direction_suggestion": suggestion,
            "confidence": confidence,
            "first_observation_share_percent": round(first_share * 100) if first_share is not None else None,
        })

    routes = []
    for (first_camera, later_camera), evidence in sorted(
        ordered_routes.items(), key=lambda item: (-len(item[1]["gaps"]), item[0])
    ):
        gaps = evidence["gaps"]
        routes.append({
            "first_camera": first_camera,
            "later_camera": later_camera,
            "matched_sequences": len(gaps),
            "median_minutes_between_observations": round(median(gaps), 1),
            "approaching_then_receding": evidence["approaching_then_receding"],
            "receding_then_approaching": evidence["receding_then_approaching"],
            "approaching_then_approaching": evidence["approaching_then_approaching"],
            "receding_then_receding": evidence["receding_then_receding"],
            "other_or_unknown": evidence["other_or_unknown"],
            "sense_combinations": evidence["sense_combinations"],
        })

    return {
        "source": "SMART_CAMPUS",
        "simulation_included": False,
        "parking_lot_id": parking_lot_id,
        "period_start": start.isoformat(),
        "period_end": end.isoformat(),
        "days": max(1, (end.date() - start.date()).days + 1),
        "max_gap_minutes": max_gap_minutes,
        "selected_cameras": sorted(selected_cameras) if selected_cameras else None,
        "complete_plate_observations": full_plate_observations,
        "matched_camera_sequences": paired_events,
        "sequence_examples_limit": 100,
        "sequence_examples": sequence_examples,
        "cameras": cameras,
        "routes": routes,
        "warnings": [
            "Cada cámara observa su propio acceso. No se necesita una segunda cámara ni una lectura posterior al cruce para registrar un ingreso o una salida.",
            "El sentido acercándose se interpreta según el punto físico asignado a esa cámara: acercándose a una entrada = ingreso; acercándose a una salida = egreso. Alejándose queda sin determinar salvo que exista un mapeo confirmado.",
            f"El emparejamiento opcional de patentes entre cámaras (hasta {max_gap_minutes} minuto(s)) sirve solo para explorar recorridos; no es requisito para clasificar una lectura individual.",
            "Una coincidencia con intervalos largos es una secuencia candidata, no prueba por sí sola que ambas lecturas pertenezcan al mismo recorrido.",
            "Las patentes completas se comparan temporalmente en memoria y nunca se devuelven en este informe.",
            "El rol operativo se determina por el punto físico asignado a cada cámara; el orden de dos lecturas no reemplaza ese mapeo.",
            "El mapeo guardado solo modifica la interpretación en CampusMove y no configura ni controla cámaras físicas.",
            "Solo se consideran observaciones reales SMART_CAMPUS; los registros de simulación se excluyen.",
        ],
    }
