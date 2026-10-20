"""Administrator-only, read-only Artemis inspection endpoints."""

from copy import deepcopy
from datetime import datetime
from typing import Annotated, Any

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from sqlalchemy.orm import Session

from app.integrations.hikvision import (
    HikCentralAdapter,
    HikCentralApiError,
    HikCentralIntegrationError,
    HikCentralNotConfigured,
)
from app.models import AuditLog
from app.security import AuthContext, get_db, require_roles

router = APIRouter(prefix="/api/v1/integrations/hikcentral", tags=["hikcentral-read-only"])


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
    return {
        "mode": "hikcentral-read-only" if is_hikcentral else "mock",
        "catalog": "Artemis / HikCentral Professional V3.1.0.0 (UCT supplied)",
        "read_only": True,
        "read_configured": adapter.read_configured if is_hikcentral else False,
        "connection_checked": False,
        "live_lpr_ingestion": False,
        "physical_barrier_control": False,
        "occupancy_source": "campusmove-estimate-from-confirmed-passages",
        "missing_configuration": adapter.read_client.missing_configuration if is_hikcentral else [
            "Select Artemis read-only mode after institutional configuration is approved",
        ],
    }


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
