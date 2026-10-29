"""Administrator-only, read-only Artemis inspection endpoints."""

from copy import deepcopy
from datetime import date, datetime, timedelta
from datetime import time as clock_time
from typing import Annotated, Any, Literal
from zoneinfo import ZoneInfo

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.integrations.hikvision import (
    HikCentralAdapter,
    HikCentralApiError,
    HikCentralIntegrationError,
    HikCentralNotConfigured,
)
from app.integrations.smartcampus import (
    SmartCampusAdapter,
    SmartCampusApiError,
    SmartCampusNotConfigured,
)
from app.models import AccessEvent, AccessPoint, AuditLog, ManagerAssignment, ParkingLot
from app.security import AuthContext, get_db, has_role, require_roles
from app.services.smartcampus_events import persist_observation
from app.services.smartcampus_direction_discovery import analyze_camera_directions
from app.services.smartcampus_occupancy import recompute_estimate

router = APIRouter(prefix="/api/v1/integrations/hikcentral", tags=["hikcentral-read-only"])
smartcampus_router = APIRouter(prefix="/api/v1/integrations/smartcampus", tags=["smartcampus-read-only"])


class SmartCampusMockEventsIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    parking_lot_id: int = Field(gt=0)
    access_point_id: int = Field(gt=0)
    scenario: Literal[
        "TRIO", "NORMAL", "RUSH_HOUR", "DUPLICATE_READS", "SAME_MASK_DIFFERENT_VEHICLES",
        "DELAYED_EVENTS", "CAMERA_FAILURE", "UNMAPPED_DIRECTION", "ENTRY_ONLY",
        "INVALID_AND_NULL_READS",
    ] = "TRIO"


class SmartCampusSyncIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    parking_lot_id: int = Field(gt=0)
    # Exact API camera name -> CampusMove access point id; partial matching is never used.
    camera_map: dict[str, int] = Field(min_length=1)
    # Exact API camera name -> observed sense -> operational direction.
    direction_map: dict[str, dict[str, Literal["ENTRY", "EXIT", "UNKNOWN"]]] = Field(default_factory=dict)
    desde: str | None = Field(default=None, max_length=40)
    hasta: str | None = Field(default=None, max_length=40)


SMART_CAMPUS_TZ = ZoneInfo("America/Santiago")


def _smartcampus_range(desde: str | None, hasta: str | None) -> tuple[datetime, datetime]:
    if (desde is None) != (hasta is None):
        raise HTTPException(status_code=422, detail="Indica desde y hasta juntos, o deja ambos vacíos para consultar hoy")
    if desde is None:
        end = datetime.now(SMART_CAMPUS_TZ)
        start = end.replace(hour=0, minute=0, second=0, microsecond=0)
        return start, end

    def parse(value: str, *, is_end: bool) -> datetime:
        try:
            if len(value) == 10:
                day = date.fromisoformat(value)
                parsed = datetime.combine(day, clock_time(23, 59, 59) if is_end else clock_time.min)
            else:
                parsed = datetime.fromisoformat(value)
        except ValueError as exc:
            raise HTTPException(status_code=422, detail="Usa fecha ISO o fecha y hora ISO válidas") from exc
        if parsed.tzinfo is None:
            parsed = parsed.replace(tzinfo=SMART_CAMPUS_TZ)
        return parsed

    start, end = parse(desde, is_end=False), parse(hasta, is_end=True)
    if end <= start:
        raise HTTPException(status_code=422, detail="El término debe ser posterior al inicio")
    if end - start > timedelta(days=7):
        raise HTTPException(status_code=422, detail="La API institucional permite consultar hasta 7 días")
    return start, end


def _public_projection(operation: str, response: dict[str, Any]) -> dict[str, Any]:
    """Remove personally identifying fields and unsensed occupancy from UI responses."""
    result = deepcopy(response)
    data = result.get("data")
    if not isinstance(data, dict) or not isinstance(data.get("list"), list):
        return result
    fields = {
        "parking_lots": {"parkingLotIndexCode", "ParkingLotName", "parentParkingLotIndexCode"},
        "vehicles": {"vehicleId", "plateNo", "plateCategory", "plateAreaName", "vehicleColor",
                     "vehicleGroupIndexCode", "effectiveDate", "expiredDate"},
        "vehicle_passages": {"crossRecordSyscode", "cameraIndexCode", "plateNo", "vehicleColor",
                             "vehicleType", "crossTime", "vehicleDirectionType"},
        "access_devices": {"acsDevIndexCode", "acsDevName", "treatyType", "status"},
        "access_points": {"doorIndexCode", "doorState", "doorOutState", "doorName", "doorNo",
                          "acsDevIndexCode", "regionIndexCode"},
    }
    if operation in fields:
        data["list"] = [{key: value for key, value in row.items() if key in fields[operation]}
                        for row in data["list"] if isinstance(row, dict)]
    elif operation == "passageway_records":
        for row in data["list"]:
            if not isinstance(row, dict):
                continue
            row.pop("personInfo", None)
            car = row.get("carInfo")
            if isinstance(car, dict):
                row["carInfo"] = {key: value for key, value in car.items()
                                   if key in {"plateLicense", "carType", "EnterTime", "ExitTime"}}
    return result


def _adapter(request: Request) -> HikCentralAdapter:
    adapter = request.app.state.hikvision_adapter
    if not isinstance(adapter, HikCentralAdapter):
        raise HTTPException(status_code=409, detail="HikCentral read adapter is not selected; mock mode is active")
    return adapter


def _read(request: Request, db: Session, auth: AuthContext, operation: str, **kwargs: Any):
    adapter = _adapter(request)
    try:
        result = getattr(adapter.read_client, operation)(**kwargs)
    except HikCentralNotConfigured as exc:
        raise HTTPException(status_code=503, detail="HikCentral read-only configuration is incomplete") from exc
    except HikCentralApiError as exc:
        raise HTTPException(status_code=502, detail="HikCentral read request failed") from exc
    except (HikCentralIntegrationError, ValueError) as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    db.add(AuditLog(actor_user_id=auth.user.id, action="HIKCENTRAL_READ", resource_type=operation,
                    details={"page": kwargs.get("page_no", kwargs.get("page_index", 1))}))
    db.commit()
    return _public_projection(operation, result)


@router.get("/status")
def integration_status(request: Request,
                       _auth: Annotated[AuthContext, Depends(require_roles("ADMIN"))]):
    adapter = request.app.state.hikvision_adapter
    is_hikcentral = isinstance(adapter, HikCentralAdapter)
    is_smartcampus = isinstance(adapter, SmartCampusAdapter)
    return {
        "mode": ("hikcentral-read-only" if is_hikcentral else adapter.mode if is_smartcampus else "mock"),
        "catalog": ("Smart Campus–HikCentral (UCT contract pending)" if is_smartcampus
                    else "Artemis / HikCentral Professional V3.1.0.0 (UCT supplied)"),
        "read_only": True,
        "read_configured": adapter.read_configured if is_hikcentral else False,
        "connection_checked": False,
        "live_lpr_ingestion": False,
        "physical_barrier_control": False,
        "occupancy_source": "campusmove-estimate-from-confirmed-passages",
        "missing_configuration": (adapter.read_client.missing_configuration if is_hikcentral
                                  else adapter.missing_configuration if is_smartcampus else [
                                      "Select Artemis read-only mode after institutional configuration is approved",
                                  ]),
    }


@smartcampus_router.get("/status")
def smartcampus_status(request: Request,
                       _auth: Annotated[AuthContext, Depends(require_roles("ADMIN"))]):
    adapter = request.app.state.hikvision_adapter
    selected: SmartCampusAdapter = request.app.state.smartcampus_adapter
    return {
        "mode": selected.mode,
        "demo_available": bool(getattr(adapter, "simulated_readings_enabled", False)),
        "read_only": True,
        "network_enabled": selected.network_enabled,
        "connection_checked": False,
        "full_plate_identity_enabled": selected.allow_full_plate_identity,
        "physical_barrier_control": False,
        "base_url": selected.base_url,
        "maximum_window_days": 7,
        "recommended_interval_seconds": 300,
        "missing_configuration": selected.missing_configuration,
    }


@smartcampus_router.get("/points")
def smartcampus_points(
    request: Request,
    auth: Annotated[AuthContext, Depends(require_roles("ADMIN"))],
    db: Annotated[Session, Depends(get_db)],
):
    """Fetch the documented catalog only when an administrator explicitly requests it."""
    adapter: SmartCampusAdapter = request.app.state.smartcampus_adapter
    if adapter.mode != "smartcampus_readonly":
        raise HTTPException(status_code=409, detail="Activa SMARTCAMPUS_MODE=readonly para consultar la API institucional")
    if not adapter.network_enabled:
        raise HTTPException(status_code=503, detail="Falta configurar SMARTCAMPUS_API_KEY en el .env local")
    try:
        catalog = adapter.fetch_points()
    except SmartCampusNotConfigured as exc:
        raise HTTPException(status_code=503, detail="La fuente institucional no está configurada") from exc
    except SmartCampusApiError as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc
    db.add(AuditLog(actor_user_id=auth.user.id, action="SMARTCAMPUS_POINTS_READ", resource_type="integration"))
    db.commit()
    return {"read_only": True, "catalog": catalog, "physical_barrier_control": False}


@smartcampus_router.post("/sync")
def sync_smartcampus_events(
    body: SmartCampusSyncIn,
    request: Request,
    auth: Annotated[AuthContext, Depends(require_roles("ADMIN"))],
    db: Annotated[Session, Depends(get_db)],
):
    """Explicit one-shot import from the approved, read-only UCT API."""
    adapter: SmartCampusAdapter = request.app.state.smartcampus_adapter
    if adapter.mode != "smartcampus_readonly":
        raise HTTPException(status_code=409, detail="Activa SMARTCAMPUS_MODE=readonly para consultar la API institucional")
    if not adapter.network_enabled:
        raise HTTPException(status_code=503, detail="Falta configurar SMARTCAMPUS_API_KEY en el .env local")
    lot = db.get(ParkingLot, body.parking_lot_id)
    if lot is None:
        raise HTTPException(status_code=404, detail="No se encontró el recinto seleccionado")

    point_map: dict[str, AccessPoint] = {}
    for camera_name, point_id in body.camera_map.items():
        name = camera_name.strip()
        point = db.get(AccessPoint, point_id)
        if not name or point is None or point.parking_lot_id != lot.id:
            raise HTTPException(status_code=422, detail="Cada cámara debe vincularse a un punto de acceso del recinto elegido")
        point_map[name] = point

    # Keep institutional camera calibration separate from demo configuration.
    # It is keyed by exact camera name and only affects SMART_CAMPUS events.
    for camera_name, point in point_map.items():
        direction_mapping = body.direction_map.get(camera_name)
        if not direction_mapping:
            continue
        config = deepcopy(point.integration_config) if isinstance(point.integration_config, dict) else {}
        smart_config = config.get("smartcampus", {})
        smart_config = deepcopy(smart_config) if isinstance(smart_config, dict) else {}
        source_maps = smart_config.get("direction_map_by_source", {})
        source_maps = deepcopy(source_maps) if isinstance(source_maps, dict) else {}
        real_camera_maps = source_maps.get("SMART_CAMPUS", {})
        real_camera_maps = deepcopy(real_camera_maps) if isinstance(real_camera_maps, dict) else {}
        real_camera_maps[camera_name] = dict(direction_mapping)
        source_maps["SMART_CAMPUS"] = real_camera_maps
        smart_config["direction_map_by_source"] = source_maps
        config["smartcampus"] = smart_config
        point.integration_config = config
    try:
        start, end = _smartcampus_range(body.desde, body.hasta)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    try:
        records = adapter.fetch_events(start, end)
    except SmartCampusNotConfigured as exc:
        raise HTTPException(status_code=503, detail="La fuente institucional no está configurada") from exc
    except SmartCampusApiError as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc

    persisted_ids: set[int] = set()
    unmapped: dict[str, int] = {}
    invalid_records = 0
    for record in records:
        camera_name = record.get("camara")
        point = point_map.get(camera_name) if isinstance(camera_name, str) else None
        if point is None:
            # Return only per-camera totals; never echo a full plate or raw payload.
            label = camera_name if isinstance(camera_name, str) else "(sin nombre de cámara)"
            unmapped[label] = unmapped.get(label, 0) + 1
            continue
        try:
            event = persist_observation(
                db, parking_lot_id=lot.id, access_point_id=point.id,
                payload=record, adapter=adapter,
                configured_directions=body.direction_map.get(camera_name),
            )
        except (ValueError, TypeError):
            invalid_records += 1
            continue
        persisted_ids.add(event.id)

    estimate = recompute_estimate(db, lot.id, "SMART_CAMPUS")
    db.add(AuditLog(
        actor_user_id=auth.user.id, action="SMARTCAMPUS_READ_SYNC",
        resource_type="parking_lot", resource_id=str(lot.id),
        details={"desde": start.isoformat(), "hasta": end.isoformat(),
                 "received": len(records), "persisted_unique": len(persisted_ids),
                 "unmapped_camera_events": sum(unmapped.values()), "invalid_records": invalid_records,
                 "direction_mapped_cameras": sum(bool(body.direction_map.get(name)) for name in point_map)},
    ))
    db.commit()
    return {
        "source": "SMART_CAMPUS", "read_only": True,
        "received": len(records), "persisted_unique": len(persisted_ids),
        "unmapped_camera_events": sum(unmapped.values()), "unmapped_cameras": unmapped,
        "invalid_records": invalid_records,
        "estimated_occupancy": estimate["estimated_occupancy"],
        "confidence": estimate["confidence"],
        "physical_barrier_control": False,
    }


@smartcampus_router.post("/mock-events", status_code=201)
def generate_smartcampus_mock_events(
    body: SmartCampusMockEventsIn,
    request: Request,
    _auth: Annotated[AuthContext, Depends(require_roles("ADMIN"))],
    db: Annotated[Session, Depends(get_db)],
):
    """Persist deterministic synthetic UCT-shaped observations in mock mode only."""
    selected_adapter = request.app.state.hikvision_adapter
    if isinstance(selected_adapter, SmartCampusAdapter) and selected_adapter.mode == "smartcampus_mock":
        adapter = selected_adapter
    elif getattr(selected_adapter, "simulated_readings_enabled", False):
        # Demonstration source is an internal read-only adapter. Keep the main
        # application adapter in mock mode; this does not enable network access.
        adapter = SmartCampusAdapter(mode="smartcampus_mock", allow_full_plate_identity=False)
    else:
        raise HTTPException(status_code=409, detail="Synthetic Smart Campus source is unavailable in this mode")
    lot = db.get(ParkingLot, body.parking_lot_id)
    point = db.get(AccessPoint, body.access_point_id)
    if lot is None or point is None or point.parking_lot_id != lot.id:
        raise HTTPException(status_code=404, detail="Access point is not in the selected lot")

    events = []
    point_config = point.integration_config if isinstance(point.integration_config, dict) else {}
    smart_config = point_config.get("smartcampus", {})
    direction_map = smart_config.get("direction_map", {}) if isinstance(smart_config, dict) else {}
    try:
        samples = adapter.scenario_samples(
            body.scenario, point_code=point.code, access_name=point.name,
            direction_map=direction_map if isinstance(direction_map, dict) else {},
        )
    except ValueError as exc:
        raise HTTPException(status_code=422, detail="Unknown Smart Campus mock scenario") from exc
    events = []
    for payload in samples:
        payload = {**payload, "punto": point.code, "acceso": point.name}
        events.append(persist_observation(
            db, parking_lot_id=lot.id, access_point_id=point.id,
            payload=payload, adapter=adapter,
        ))
    estimate = recompute_estimate(db, lot.id)
    db.commit()
    return {
        "mode": adapter.mode,
        "source": "SMART_CAMPUS_MOCK",
        "scenario": body.scenario,
        "received": len(samples),
        "persisted": len({event.id for event in events}),
        "estimated_occupancy": estimate["estimated_occupancy"],
        "confidence": estimate["confidence"],
        "events": [{
            "id": event.id,
            "plate_information": (event.raw_payload or {}).get("plate_information"),
            "observed_plate": event.observed_plate,
            "operational_direction": event.direction,
            "association_level": (event.raw_payload or {}).get("association_level"),
            "vehicle_id": event.vehicle_id,
            "user_id": event.user_id,
            "occupancy_estimate": (event.raw_payload or {}).get("occupancy_estimate"),
            "duplicate_observation_count": (event.raw_payload or {}).get("duplicate_observation_count", 0),
        } for event in events],
    }


@smartcampus_router.get("/events")
def list_smartcampus_events(
    auth: Annotated[AuthContext, Depends(require_roles("ADMIN", "MANAGER"))],
    db: Annotated[Session, Depends(get_db)],
    parking_lot_id: int | None = Query(default=None, gt=0),
    source: Literal["SMART_CAMPUS", "SMART_CAMPUS_MOCK"] = Query(default="SMART_CAMPUS_MOCK"),
    limit: int = Query(default=100, ge=1, le=500),
):
    query = select(AccessEvent).where(
        AccessEvent.source == source,
    )
    if has_role(auth.user, "MANAGER") and not has_role(auth.user, "ADMIN"):
        query = query.join(ManagerAssignment, ManagerAssignment.parking_lot_id == AccessEvent.parking_lot_id).where(
            ManagerAssignment.manager_user_id == auth.user.id,
            ManagerAssignment.can_view_operations.is_(True),
        )
    if parking_lot_id is not None:
        query = query.where(AccessEvent.parking_lot_id == parking_lot_id)
    events = db.scalars(query.order_by(AccessEvent.observed_at.desc(), AccessEvent.id.desc()).limit(limit))
    is_manager_without_admin = has_role(auth.user, "MANAGER") and not has_role(auth.user, "ADMIN")
    def visible_plate(event: AccessEvent) -> str | None:
        plate = event.observed_plate
        is_full_institutional = (event.source == "SMART_CAMPUS"
                                 and (event.raw_payload or {}).get("plate_information") == "COMPLETE")
        if is_manager_without_admin and is_full_institutional and plate:
            if len(plate) <= 4:
                return "••••"
            return f"{plate[:2]}{'•' * max(2, len(plate) - 4)}{plate[-2:]}"
        return plate

    return [{
        "id": event.id,
        "parking_lot_id": event.parking_lot_id,
        "access_point_id": event.access_point_id,
        "source": event.source,
        "direction": event.direction,
        "observed_plate": visible_plate(event),
        "reading_status": event.reading_status,
        "observed_at": event.observed_at,
        "authorization_result": event.authorization_result,
        "decision_reason": event.decision_reason,
        "plate_information": (event.raw_payload or {}).get("plate_information"),
        "association_level": (event.raw_payload or {}).get("association_level"),
        "camera_direction": (event.raw_payload or {}).get("sentido"),
        "occupancy_estimate": (event.raw_payload or {}).get("occupancy_estimate"),
        "received_out_of_order": bool((event.raw_payload or {}).get("received_out_of_order", False)),
        "duplicate_observation_count": (event.raw_payload or {}).get("duplicate_observation_count", 0),
    } for event in events]


@smartcampus_router.get("/occupancy")
def smartcampus_occupancy(
    request: Request,
    auth: Annotated[AuthContext, Depends(require_roles("ADMIN", "MANAGER"))],
    db: Annotated[Session, Depends(get_db)],
    parking_lot_id: int = Query(gt=0),
    source: Literal["SMART_CAMPUS", "SMART_CAMPUS_MOCK"] = Query(default="SMART_CAMPUS_MOCK"),
):
    if has_role(auth.user, "MANAGER") and not has_role(auth.user, "ADMIN"):
        assignment = db.scalar(select(ManagerAssignment).where(
            ManagerAssignment.manager_user_id == auth.user.id,
            ManagerAssignment.parking_lot_id == parking_lot_id,
            ManagerAssignment.can_view_operations.is_(True),
        ))
        if assignment is None:
            raise HTTPException(status_code=403, detail="No tienes permiso para consultar este recinto")
    try:
        return recompute_estimate(db, parking_lot_id, source)
    except ValueError as exc:
        raise HTTPException(status_code=404, detail="Parking lot not found") from exc


@smartcampus_router.get("/direction-discovery")
def smartcampus_direction_discovery(
    _auth: Annotated[AuthContext, Depends(require_roles("ADMIN"))],
    db: Annotated[Session, Depends(get_db)],
    parking_lot_id: int = Query(gt=0),
    days: int = Query(default=7, ge=1, le=30),
    max_gap_minutes: int = Query(default=2, ge=1, le=1440),
    camera_a: str | None = Query(default=None, min_length=1, max_length=160),
    camera_b: str | None = Query(default=None, min_length=1, max_length=160),
    desde: str | None = Query(default=None, max_length=40),
    hasta: str | None = Query(default=None, max_length=40),
):
    """Read-only, evidence-based direction suggestions from real events only."""
    if db.get(ParkingLot, parking_lot_id) is None:
        raise HTTPException(status_code=404, detail="No se encontró el recinto seleccionado")
    try:
        start_at, end_at = _smartcampus_range(desde, hasta) if desde is not None or hasta is not None else (None, None)
        return analyze_camera_directions(
            db, parking_lot_id=parking_lot_id, days=days,
            max_gap_minutes=max_gap_minutes, camera_a=camera_a, camera_b=camera_b,
            start_at=start_at, end_at=end_at,
        )
    except HTTPException:
        raise
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc


@router.get("/parking-lots")
def parking_lots(request: Request, auth: Annotated[AuthContext, Depends(require_roles("ADMIN"))],
                 db: Annotated[Session, Depends(get_db)]):
    return _read(request, db, auth, "parking_lots")


@router.get("/vehicles")
def vehicles(request: Request, auth: Annotated[AuthContext, Depends(require_roles("ADMIN"))],
             db: Annotated[Session, Depends(get_db)], plate_no: str | None = Query(default=None, max_length=32),
             vehicle_group_index_code: str | None = Query(default=None, max_length=64),
             page_no: int = Query(default=1, ge=1), page_size: int = Query(default=50, ge=1, le=500)):
    return _read(request, db, auth, "vehicles", plate_no=plate_no,
                 vehicle_group_index_code=vehicle_group_index_code,
                 page_no=page_no, page_size=page_size)


@router.get("/vehicle-passages")
def vehicle_passages(request: Request, auth: Annotated[AuthContext, Depends(require_roles("ADMIN"))],
                     db: Annotated[Session, Depends(get_db)],
                     plate_no: str | None = Query(default=None, max_length=32),
                     camera_index_code: str | None = Query(default=None, max_length=64),
                     start_time: datetime | None = None, end_time: datetime | None = None,
                     page_no: int = Query(default=1, ge=1), page_size: int = Query(default=50, ge=1, le=500)):
    if (start_time is None) != (end_time is None):
        raise HTTPException(status_code=422, detail="start_time and end_time must be provided together")
    if start_time and end_time and (start_time.tzinfo is None or end_time.tzinfo is None or end_time <= start_time):
        raise HTTPException(status_code=422, detail="A valid timezone-aware time interval is required")
    return _read(request, db, auth, "vehicle_passages", plate_no=plate_no,
                 camera_index_code=camera_index_code,
                 start_time=start_time.isoformat() if start_time else None,
                 end_time=end_time.isoformat() if end_time else None,
                 page_no=page_no, page_size=page_size)


@router.get("/access-devices")
def access_devices(request: Request, auth: Annotated[AuthContext, Depends(require_roles("ADMIN"))],
                   db: Annotated[Session, Depends(get_db)],
                   page_no: int = Query(default=1, ge=1), page_size: int = Query(default=50, ge=1, le=500)):
    return _read(request, db, auth, "access_devices", page_no=page_no, page_size=page_size)


@router.get("/access-points")
def access_points(request: Request, auth: Annotated[AuthContext, Depends(require_roles("ADMIN"))],
                  db: Annotated[Session, Depends(get_db)],
                  page_no: int = Query(default=1, ge=1), page_size: int = Query(default=50, ge=1, le=500)):
    return _read(request, db, auth, "access_points", page_no=page_no, page_size=page_size)


@router.get("/passageway-records")
def passageway_records(request: Request, auth: Annotated[AuthContext, Depends(require_roles("ADMIN"))],
                       db: Annotated[Session, Depends(get_db)],
                       parking_lot_index_code: str | None = Query(default=None, max_length=64),
                       plate_license: str | None = Query(default=None, max_length=32),
                       begin_time: datetime | None = None, end_time: datetime | None = None,
                       direction_type: int = -1, page_index: int = Query(default=1, ge=1),
                       page_size: int = Query(default=50, ge=1, le=500)):
    if (begin_time is None) != (end_time is None):
        raise HTTPException(status_code=422, detail="begin_time and end_time must be provided together")
    if begin_time and end_time and (begin_time.tzinfo is None or end_time.tzinfo is None or end_time <= begin_time):
        raise HTTPException(status_code=422, detail="A valid timezone-aware time interval is required")
    return _read(request, db, auth, "passageway_records",
                 parking_lot_index_code=parking_lot_index_code, plate_license=plate_license,
                 begin_time=begin_time.isoformat() if begin_time else None,
                 end_time=end_time.isoformat() if end_time else None, direction_type=direction_type,
                 page_index=page_index, page_size=page_size)
