"""Asset identity and future reservation checks; neither grants physical access."""

import re
from dataclasses import dataclass
from datetime import datetime
from typing import Literal

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import AccessPermission, Bicycle, Campus, ParkingLot, Vehicle

VehicleType = Literal["CAR", "MOTORCYCLE"]
PLATE_PATTERNS = {
    "CAR": (r"[A-Z]{2}[0-9]{4}", r"[A-Z]{4}[0-9]{2}"),
    "MOTORCYCLE": (r"[A-Z]{2}[0-9]{3}", r"[A-Z]{3}[0-9]{2}", r"[A-Z]{4}[0-9]{2}"),
}


def normalize_plate(raw: str, vehicle_type: VehicleType | None = None) -> str:
    """Normalize common separators, then validate Chilean car and motorcycle forms.

    This is syntactic recognition, not verification against the vehicle registry.
    """
    if not raw or len(raw) > 32 or not re.fullmatch(r"[A-Za-z0-9.\-\s]+", raw):
        raise ValueError("Invalid license plate")
    plate = re.sub(r"[.\-\s]", "", raw).upper()
    patterns = PLATE_PATTERNS[vehicle_type] if vehicle_type else sum(PLATE_PATTERNS.values(), ())
    if not any(re.fullmatch(pattern, plate) for pattern in patterns):
        raise ValueError("Unrecognized license plate format")
    return plate


@dataclass(frozen=True)
class PlateClassification:
    status: Literal["REGISTERED", "INACTIVE", "UNKNOWN", "INVALID"]
    normalized_plate: str | None
    vehicle_id: int | None = None


def classify_plate(db: Session, observed_plate: str) -> PlateClassification:
    """For trusted internal callers; never return the owner or authorize admission."""
    try:
        normalized = normalize_plate(observed_plate)
    except ValueError:
        return PlateClassification("INVALID", None)
    vehicle = db.scalar(select(Vehicle).where(Vehicle.plate == normalized))
    if vehicle is None:
        return PlateClassification("UNKNOWN", normalized)
    return PlateClassification("REGISTERED" if vehicle.is_active else "INACTIVE", normalized, vehicle.id)


@dataclass(frozen=True)
class ReservationAssetCheck:
    eligible: bool
    reason: str


def check_vehicle_for_reservation(
    db: Session, user_id: int, vehicle_id: int, lot: ParkingLot, at: datetime,
    ends_at: datetime | None = None,
) -> ReservationAssetCheck:
    """Check ownership, asset state and basic lot eligibility for reservations.

    The reservation service checks timing and capacity under the lot row lock.
    """
    vehicle = db.get(Vehicle, vehicle_id)
    if vehicle is None or vehicle.user_id != user_id:
        return ReservationAssetCheck(False, "NOT_OWNED")
    if not vehicle.is_active:
        return ReservationAssetCheck(False, "INACTIVE")
    try:
        normalize_plate(vehicle.plate, vehicle.vehicle_type)
    except ValueError:
        return ReservationAssetCheck(False, "INVALID_PLATE")
    campus = db.get(Campus, lot.campus_id)
    if (lot.kind != "PARKING" or not lot.is_active or lot.operational_status != "OPEN"
            or campus is None or not campus.is_active or not lot.reservations_enabled):
        return ReservationAssetCheck(False, "INCOMPATIBLE_LOT")
    if lot.access_policy == "REGISTERED":
        permission = db.scalar(select(AccessPermission.id).where(
            AccessPermission.parking_lot_id == lot.id,
            AccessPermission.starts_at <= at,
            AccessPermission.ends_at >= ends_at if ends_at is not None else AccessPermission.ends_at > at,
            (AccessPermission.user_id == user_id) | (AccessPermission.normalized_plate == vehicle.plate),
            AccessPermission.revoked_at.is_(None),
        ).limit(1))
        if permission is None:
            return ReservationAssetCheck(False, "PERMISSION_REQUIRED")
    return ReservationAssetCheck(True, "ELIGIBLE")


def check_bicycle_for_reservation(
    db: Session, user_id: int, bicycle_id: int, lot: ParkingLot, at: datetime,
    ends_at: datetime | None = None,
) -> ReservationAssetCheck:
    bicycle = db.get(Bicycle, bicycle_id)
    if bicycle is None or bicycle.user_id != user_id:
        return ReservationAssetCheck(False, "NOT_OWNED")
    if not bicycle.is_active:
        return ReservationAssetCheck(False, "INACTIVE")
    campus = db.get(Campus, lot.campus_id)
    if (lot.kind != "BICYCLE" or not lot.is_active or lot.operational_status != "OPEN"
            or campus is None or not campus.is_active or not lot.reservations_enabled):
        return ReservationAssetCheck(False, "INCOMPATIBLE_LOT")
    if lot.access_policy == "REGISTERED":
        permission = db.scalar(select(AccessPermission.id).where(
            AccessPermission.parking_lot_id == lot.id,
            AccessPermission.starts_at <= at,
            AccessPermission.ends_at >= ends_at if ends_at is not None else AccessPermission.ends_at > at,
            AccessPermission.user_id == user_id,
            AccessPermission.revoked_at.is_(None),
        ).limit(1))
        if permission is None:
            return ReservationAssetCheck(False, "PERMISSION_REQUIRED")
    return ReservationAssetCheck(True, "ELIGIBLE")
