"""Owner-scoped assets and separately protected administrative/guard views."""

import re
from datetime import datetime
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.models import AuditLog, Bicycle, ParkingSession, Reservation, User, Vehicle
from app.routes.operations import assigned_guard
from app.security import AuthContext, get_auth, get_db, require_roles, utcnow
from app.services.asset_registry import classify_plate, normalize_plate

router = APIRouter(prefix="/api/v1", tags=["resources"])


class StrictModel(BaseModel):
    model_config = ConfigDict(extra="forbid")


class VehicleIn(StrictModel):
    plate: str
    vehicle_type: Literal["CAR", "MOTORCYCLE"] = "CAR"
    brand: str | None = Field(default=None, max_length=80)
    model: str | None = Field(default=None, max_length=80)
    color: str | None = Field(default=None, max_length=40)
    description: str | None = Field(default=None, max_length=160)

    @model_validator(mode="after")
    def validate_plate(self):
        self.plate = normalize_plate(self.plate, self.vehicle_type)
        return self


class VehiclePatch(StrictModel):
    plate: str | None = None
    vehicle_type: Literal["CAR", "MOTORCYCLE"] | None = None
    brand: str | None = Field(default=None, max_length=80)
    model: str | None = Field(default=None, max_length=80)
    color: str | None = Field(default=None, max_length=40)
    description: str | None = Field(default=None, max_length=160)
    is_active: bool | None = None


class VehicleOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: int
    plate: str
    vehicle_type: str
    brand: str | None
    model: str | None
    color: str | None
    description: str | None
    is_active: bool
    created_at: datetime
    updated_at: datetime


class VehicleAdminOut(VehicleOut):
    user_id: int
    owner_full_name: str | None = None
    owner_email: str | None = None


def clean_identifier(value: str) -> str:
    normalized = value.strip().upper()
    if not 1 <= len(normalized) <= 80 or not re.fullmatch(r"[A-Z0-9][A-Z0-9._-]*", normalized):
        raise ValueError("Identifier must be an alphanumeric code of at most 80 characters")
    return normalized


def clean_serial(value: str) -> str:
    normalized = value.strip().upper()
    if not 1 <= len(normalized) <= 80 or not re.fullmatch(r"[A-Z0-9][A-Z0-9 ._/-]*", normalized):
        raise ValueError("Serial number contains unsupported characters")
    return normalized


class BicycleIn(StrictModel):
    identifier: str
    brand: str | None = Field(default=None, max_length=80)
    model: str | None = Field(default=None, max_length=80)
    color: str | None = Field(default=None, max_length=40)
    serial_number: str | None = Field(default=None, max_length=80)
    description: str | None = Field(default=None, max_length=160)

    @field_validator("identifier")
    @classmethod
    def validate_identifier(cls, value: str) -> str:
        return clean_identifier(value)

    @field_validator("serial_number")
    @classmethod
    def validate_serial(cls, value: str | None) -> str | None:
        return clean_serial(value) if value is not None else None


class BicyclePatch(StrictModel):
    identifier: str | None = None
    brand: str | None = Field(default=None, max_length=80)
    model: str | None = Field(default=None, max_length=80)
    color: str | None = Field(default=None, max_length=40)
    serial_number: str | None = Field(default=None, max_length=80)
    description: str | None = Field(default=None, max_length=160)
    is_active: bool | None = None

    @field_validator("identifier")
    @classmethod
    def normalize_identifier(cls, value: str | None) -> str | None:
        return clean_identifier(value) if value is not None else None

    @field_validator("serial_number")
    @classmethod
    def normalize_serial(cls, value: str | None) -> str | None:
        return clean_serial(value) if value is not None else None


class BicycleOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: int
    identifier: str
    brand: str | None
    model: str | None
    color: str | None
    serial_number: str | None
    description: str | None
    is_active: bool
    created_at: datetime
    updated_at: datetime


class BicycleAdminOut(BicycleOut):
    user_id: int | None
    owner_full_name: str | None = None
    owner_email: str | None = None


def admin_asset_data(asset, owner: User | None = None) -> dict:
    """Expose owner identity only on ADMIN asset endpoints."""
    data = {column.key: getattr(asset, column.key) for column in asset.__table__.columns}
    data["owner_full_name"] = owner.full_name if owner else None
    data["owner_email"] = owner.email if owner else None
    return data


class ReservationOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: int
    parking_lot_id: int
    starts_at: datetime
    ends_at: datetime
    status: str


def owner_asset(db: Session, model, asset_id: int, user_id: int, *, lock: bool = False):
    query = select(model).where(model.id == asset_id, model.user_id == user_id)
    asset = db.scalar(query.with_for_update() if lock else query)
    if asset is None:
        raise HTTPException(status_code=404, detail="Resource not found")
    return asset


def admin_asset(db: Session, model, asset_id: int, *, lock: bool = False):
    asset = db.scalar(select(model).where(model.id == asset_id).with_for_update()) if lock else db.get(model, asset_id)
    if asset is None:
        raise HTTPException(status_code=404, detail="Resource not found")
    return asset


def historical_dependency(db: Session, model, asset_id: int) -> bool:
    key = "vehicle_id" if model is Vehicle else "bicycle_id"
    active_session = db.scalar(select(ParkingSession.id).where(
        getattr(ParkingSession, key) == asset_id, ParkingSession.exited_at.is_(None),
    ).limit(1))
    future_reservation = db.scalar(select(Reservation.id).where(
        getattr(Reservation, key) == asset_id, Reservation.ends_at > utcnow(),
        Reservation.status.in_(["PENDING", "CONFIRMED"]),
    ).limit(1))
    return active_session is not None or future_reservation is not None


def apply_vehicle_patch(db: Session, vehicle: Vehicle, body: VehiclePatch) -> list[str]:
    changes = body.model_dump(exclude_unset=True)
    if ("plate" in changes and changes["plate"] is None) or ("vehicle_type" in changes and changes["vehicle_type"] is None):
        raise HTTPException(status_code=422, detail="Plate and vehicle type cannot be null")
    if changes.get("is_active") is None:
        changes.pop("is_active", None)
    if changes.get("plate") is not None or changes.get("vehicle_type") is not None:
        try:
            changes["plate"] = normalize_plate(
                changes.get("plate", vehicle.plate), changes.get("vehicle_type", vehicle.vehicle_type),
            )
        except ValueError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc
    if ((changes.get("plate", vehicle.plate) != vehicle.plate or changes.get("is_active") is False)
            and historical_dependency(db, Vehicle, vehicle.id)):
        raise HTTPException(status_code=409, detail="Active session or future reservation prevents this change")
    for key, value in changes.items():
        setattr(vehicle, key, value)
    return list(changes)


def apply_bicycle_patch(db: Session, bicycle: Bicycle, body: BicyclePatch) -> list[str]:
    changes = body.model_dump(exclude_unset=True)
    if "identifier" in changes and changes["identifier"] is None:
        raise HTTPException(status_code=422, detail="Identifier cannot be null")
    if changes.get("is_active") is None:
        changes.pop("is_active", None)
    if ((changes.get("identifier", bicycle.identifier) != bicycle.identifier or changes.get("is_active") is False)
            and historical_dependency(db, Bicycle, bicycle.id)):
        raise HTTPException(status_code=409, detail="Active session or future reservation prevents this change")
    for key, value in changes.items():
        setattr(bicycle, key, value)
    return list(changes)


def save(db: Session, conflict_message: str) -> None:
    try:
        db.commit()
    except IntegrityError as exc:
        db.rollback()
        raise HTTPException(status_code=409, detail=conflict_message) from exc


def audit(db: Session, actor_id: int, action: str, resource_type: str, asset_id: int, fields: list[str] | None = None):
    db.add(AuditLog(actor_user_id=actor_id, action=action, resource_type=resource_type,
                    resource_id=str(asset_id), details={"fields": fields or []}))


@router.get("/vehicles", response_model=list[VehicleOut])
def vehicles(auth: Annotated[AuthContext, Depends(get_auth)], db: Annotated[Session, Depends(get_db)]):
    return list(db.scalars(select(Vehicle).where(Vehicle.user_id == auth.user.id).order_by(Vehicle.id)))


@router.post("/vehicles", response_model=VehicleOut, status_code=201)
def add_vehicle(body: VehicleIn, auth: Annotated[AuthContext, Depends(get_auth)], db: Annotated[Session, Depends(get_db)]):
    vehicle = Vehicle(user_id=auth.user.id, **body.model_dump())
    db.add(vehicle)
    save(db, "Plate already registered")
    db.refresh(vehicle)
    return vehicle


@router.get("/vehicles/{vehicle_id}", response_model=VehicleOut)
def get_vehicle(vehicle_id: int, auth: Annotated[AuthContext, Depends(get_auth)], db: Annotated[Session, Depends(get_db)]):
    return owner_asset(db, Vehicle, vehicle_id, auth.user.id)


@router.patch("/vehicles/{vehicle_id}", response_model=VehicleOut)
def update_vehicle(vehicle_id: int, body: VehiclePatch, auth: Annotated[AuthContext, Depends(get_auth)], db: Annotated[Session, Depends(get_db)]):
    vehicle = owner_asset(db, Vehicle, vehicle_id, auth.user.id, lock=True)
    apply_vehicle_patch(db, vehicle, body)
    save(db, "Plate already registered")
    db.refresh(vehicle)
    return vehicle


@router.delete("/vehicles/{vehicle_id}", status_code=204)
def delete_vehicle(vehicle_id: int, auth: Annotated[AuthContext, Depends(get_auth)], db: Annotated[Session, Depends(get_db)]):
    vehicle = owner_asset(db, Vehicle, vehicle_id, auth.user.id, lock=True)
    if historical_dependency(db, Vehicle, vehicle.id):
        raise HTTPException(status_code=409, detail="Active session or future reservation prevents deactivation")
    vehicle.is_active = False
    db.commit()


@router.get("/bicycles", response_model=list[BicycleOut])
def bicycles(auth: Annotated[AuthContext, Depends(get_auth)], db: Annotated[Session, Depends(get_db)]):
    return list(db.scalars(select(Bicycle).where(Bicycle.user_id == auth.user.id).order_by(Bicycle.id)))


@router.post("/bicycles", response_model=BicycleOut, status_code=201)
def add_bicycle(body: BicycleIn, auth: Annotated[AuthContext, Depends(get_auth)], db: Annotated[Session, Depends(get_db)]):
    bicycle = Bicycle(user_id=auth.user.id, **body.model_dump())
    db.add(bicycle)
    save(db, "Bicycle identifier or serial already registered")
    db.refresh(bicycle)
    return bicycle


@router.get("/bicycles/{bicycle_id}", response_model=BicycleOut)
def get_bicycle(bicycle_id: int, auth: Annotated[AuthContext, Depends(get_auth)], db: Annotated[Session, Depends(get_db)]):
    return owner_asset(db, Bicycle, bicycle_id, auth.user.id)


@router.patch("/bicycles/{bicycle_id}", response_model=BicycleOut)
def update_bicycle(bicycle_id: int, body: BicyclePatch, auth: Annotated[AuthContext, Depends(get_auth)], db: Annotated[Session, Depends(get_db)]):
    bicycle = owner_asset(db, Bicycle, bicycle_id, auth.user.id, lock=True)
    apply_bicycle_patch(db, bicycle, body)
    save(db, "Bicycle identifier or serial already registered")
    db.refresh(bicycle)
    return bicycle


@router.delete("/bicycles/{bicycle_id}", status_code=204)
def delete_bicycle(bicycle_id: int, auth: Annotated[AuthContext, Depends(get_auth)], db: Annotated[Session, Depends(get_db)]):
    bicycle = owner_asset(db, Bicycle, bicycle_id, auth.user.id, lock=True)
    if historical_dependency(db, Bicycle, bicycle.id):
        raise HTTPException(status_code=409, detail="Active session or future reservation prevents deactivation")
    bicycle.is_active = False
    db.commit()


@router.get("/admin/vehicles", response_model=list[VehicleAdminOut], tags=["administration"])
def admin_vehicles(auth: Annotated[AuthContext, Depends(require_roles("ADMIN"))],
                   db: Annotated[Session, Depends(get_db)], user_id: int | None = Query(default=None, ge=1)):
    query = select(Vehicle, User).outerjoin(User, User.id == Vehicle.user_id)
    if user_id is not None:
        query = query.where(Vehicle.user_id == user_id)
    return [admin_asset_data(vehicle, owner) for vehicle, owner in db.execute(query.order_by(Vehicle.id)).all()]


@router.get("/admin/vehicles/{vehicle_id}", response_model=VehicleAdminOut, tags=["administration"])
def admin_get_vehicle(vehicle_id: int, auth: Annotated[AuthContext, Depends(require_roles("ADMIN"))],
                      db: Annotated[Session, Depends(get_db)]):
    vehicle = admin_asset(db, Vehicle, vehicle_id)
    return admin_asset_data(vehicle, db.get(User, vehicle.user_id))


@router.patch("/admin/vehicles/{vehicle_id}", response_model=VehicleAdminOut, tags=["administration"])
def admin_update_vehicle(vehicle_id: int, body: VehiclePatch,
                         auth: Annotated[AuthContext, Depends(require_roles("ADMIN"))],
                         db: Annotated[Session, Depends(get_db)]):
    vehicle = admin_asset(db, Vehicle, vehicle_id, lock=True)
    fields = apply_vehicle_patch(db, vehicle, body)
    audit(db, auth.user.id, "vehicle.update", "vehicle", vehicle_id, fields)
    save(db, "Plate already registered")
    db.refresh(vehicle)
    return vehicle


@router.delete("/admin/vehicles/{vehicle_id}", status_code=204, tags=["administration"])
def admin_delete_vehicle(vehicle_id: int, auth: Annotated[AuthContext, Depends(require_roles("ADMIN"))],
                         db: Annotated[Session, Depends(get_db)]):
    vehicle = admin_asset(db, Vehicle, vehicle_id, lock=True)
    if historical_dependency(db, Vehicle, vehicle_id):
        raise HTTPException(status_code=409, detail="Active session or future reservation prevents deactivation")
    vehicle.is_active = False
    audit(db, auth.user.id, "vehicle.deactivate", "vehicle", vehicle_id)
    db.commit()


@router.get("/admin/vehicles/{vehicle_id}/history", tags=["administration"])
def admin_vehicle_history(vehicle_id: int, auth: Annotated[AuthContext, Depends(require_roles("ADMIN"))],
                          db: Annotated[Session, Depends(get_db)]):
    admin_asset(db, Vehicle, vehicle_id)
    logs = db.scalars(select(AuditLog).where(AuditLog.resource_type == "vehicle",
                                            AuditLog.resource_id == str(vehicle_id)).order_by(AuditLog.id))
    return [{"actor_user_id": row.actor_user_id, "action": row.action,
             "created_at": row.created_at, "details": row.details} for row in logs]


@router.get("/admin/bicycles", response_model=list[BicycleAdminOut], tags=["administration"])
def admin_bicycles(auth: Annotated[AuthContext, Depends(require_roles("ADMIN"))],
                   db: Annotated[Session, Depends(get_db)], user_id: int | None = Query(default=None, ge=1)):
    query = select(Bicycle, User).outerjoin(User, User.id == Bicycle.user_id)
    if user_id is not None:
        query = query.where(Bicycle.user_id == user_id)
    return [admin_asset_data(bicycle, owner) for bicycle, owner in db.execute(query.order_by(Bicycle.id)).all()]


@router.get("/admin/bicycles/{bicycle_id}", response_model=BicycleAdminOut, tags=["administration"])
def admin_get_bicycle(bicycle_id: int, auth: Annotated[AuthContext, Depends(require_roles("ADMIN"))],
                      db: Annotated[Session, Depends(get_db)]):
    bicycle = admin_asset(db, Bicycle, bicycle_id)
    return admin_asset_data(bicycle, db.get(User, bicycle.user_id) if bicycle.user_id else None)


@router.patch("/admin/bicycles/{bicycle_id}", response_model=BicycleAdminOut, tags=["administration"])
def admin_update_bicycle(bicycle_id: int, body: BicyclePatch,
                         auth: Annotated[AuthContext, Depends(require_roles("ADMIN"))],
                         db: Annotated[Session, Depends(get_db)]):
    bicycle = admin_asset(db, Bicycle, bicycle_id, lock=True)
    fields = apply_bicycle_patch(db, bicycle, body)
    audit(db, auth.user.id, "bicycle.update", "bicycle", bicycle_id, fields)
    save(db, "Bicycle identifier or serial already registered")
    db.refresh(bicycle)
    return bicycle


@router.delete("/admin/bicycles/{bicycle_id}", status_code=204, tags=["administration"])
def admin_delete_bicycle(bicycle_id: int, auth: Annotated[AuthContext, Depends(require_roles("ADMIN"))],
                         db: Annotated[Session, Depends(get_db)]):
    bicycle = admin_asset(db, Bicycle, bicycle_id, lock=True)
    if historical_dependency(db, Bicycle, bicycle_id):
        raise HTTPException(status_code=409, detail="Active session or future reservation prevents deactivation")
    bicycle.is_active = False
    audit(db, auth.user.id, "bicycle.deactivate", "bicycle", bicycle_id)
    db.commit()


@router.get("/admin/bicycles/{bicycle_id}/history", tags=["administration"])
def admin_bicycle_history(bicycle_id: int, auth: Annotated[AuthContext, Depends(require_roles("ADMIN"))],
                          db: Annotated[Session, Depends(get_db)]):
    admin_asset(db, Bicycle, bicycle_id)
    logs = db.scalars(select(AuditLog).where(AuditLog.resource_type == "bicycle",
                                            AuditLog.resource_id == str(bicycle_id)).order_by(AuditLog.id))
    return [{"actor_user_id": row.actor_user_id, "action": row.action,
             "created_at": row.created_at, "details": row.details} for row in logs]


@router.get("/guard/parking-lots/{lot_id}/plates/{plate}/classification", tags=["guard"])
def guard_plate_classification(lot_id: int, plate: str,
                               auth: Annotated[AuthContext, Depends(require_roles("GUARD"))],
                               db: Annotated[Session, Depends(get_db)]):
    assigned_guard(db, auth, lot_id)
    result = classify_plate(db, plate)
    return {"status": result.status, "normalized_plate": result.normalized_plate}


@router.get("/guard/parking-lots/{lot_id}/bicycles/{identifier}/status", tags=["guard"])
def guard_bicycle_status(lot_id: int, identifier: str,
                         auth: Annotated[AuthContext, Depends(require_roles("GUARD"))],
                         db: Annotated[Session, Depends(get_db)]):
    assigned_guard(db, auth, lot_id)
    bicycle = db.scalar(select(Bicycle).where(Bicycle.identifier == identifier.strip().upper()))
    return {"status": "UNKNOWN" if bicycle is None else ("REGISTERED" if bicycle.is_active else "INACTIVE")}


@router.get("/reservations/mine", response_model=list[ReservationOut])
def future_reservations(auth: Annotated[AuthContext, Depends(get_auth)], db: Annotated[Session, Depends(get_db)]):
    return list(db.scalars(select(Reservation).where(
        Reservation.user_id == auth.user.id, Reservation.ends_at > utcnow(),
        Reservation.status.in_(["PENDING", "CONFIRMED"]),
    ).order_by(Reservation.starts_at)))
