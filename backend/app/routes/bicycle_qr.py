"""Owner-managed QR credentials and authenticated bicycle credential reads."""
from datetime import timedelta
from hashlib import sha256
from hmac import compare_digest
from io import BytesIO
from secrets import token_urlsafe
from typing import Annotated
from uuid import uuid4

import qrcode
from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, ConfigDict, Field
from qrcode.image.svg import SvgPathImage
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import (
    AccessEvent,
    AccessPoint,
    Bicycle,
    BicycleQrCredential,
    ParkingLot,
    ParkingSession,
)
from app.routes.simulator import (
    BicycleCredentialIn,
    allowed_operator,
    event_out,
    receive_bicycle_credential,
)
from app.security import AuthContext, as_utc, get_auth, get_db, require_roles, utcnow

router = APIRouter(prefix="/api/v1", tags=["bicycle QR"])


class IssueQrIn(BaseModel):
    valid_hours: int = Field(default=24 * 30, ge=1, le=24 * 90)


class QrScanIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    qr_token: str = Field(min_length=30, max_length=512)
    external_event_id: str = Field(min_length=1, max_length=160)
    parking_lot_id: int = Field(gt=0)
    access_point_id: int | None = Field(default=None, gt=0)
    # Accepted for older clients but ignored. The direction comes from the active session.
    direction: str | None = Field(default=None, pattern="^(ENTRY|EXIT)$")
    confidence: int = Field(default=100, ge=0, le=100)


def _now():
    return utcnow()


def _digest(token: str) -> str:
    return sha256(token.encode("utf-8")).hexdigest()


def _metadata(item: BicycleQrCredential):
    return {"id": item.public_id, "bicycle_id": item.bicycle_id,
            "expires_at": item.expires_at, "revoked_at": item.revoked_at,
            "created_at": item.created_at}


@router.post("/bicycles/{bicycle_id}/qr-credentials", status_code=201)
def issue_qr(bicycle_id: int, body: IssueQrIn, auth: Annotated[AuthContext, Depends(get_auth)],
             db: Annotated[Session, Depends(get_db)]):
    bicycle = db.scalar(select(Bicycle).where(
        Bicycle.id == bicycle_id, Bicycle.user_id == auth.user.id, Bicycle.is_active.is_(True),
    ).with_for_update())
    if bicycle is None:
        raise HTTPException(404, "Bicycle not found")
    now = _now()
    active = list(db.scalars(select(BicycleQrCredential).where(
        BicycleQrCredential.bicycle_id == bicycle.id,
        BicycleQrCredential.revoked_at.is_(None), BicycleQrCredential.expires_at > now,
    ).with_for_update()))
    for item in active:
        item.revoked_at = now
    secret = token_urlsafe(32)
    public_id = str(uuid4())
    token = f"campusmove://bicycle/{public_id}.{secret}"
    item = BicycleQrCredential(
        public_id=public_id, user_id=auth.user.id, bicycle_id=bicycle.id,
        secret_hash=_digest(token), expires_at=now + timedelta(hours=body.valid_hours),
    )
    db.add(item)
    db.commit()
    db.refresh(item)
    image = qrcode.make(token, image_factory=SvgPathImage)
    stream = BytesIO()
    image.save(stream)
    # Raw credential is returned once, for the owner to render/print the QR.
    return {**_metadata(item), "qr_token": token, "qr_svg": stream.getvalue().decode("utf-8")}


@router.get("/bicycles/{bicycle_id}/qr-credentials")
def list_qr(bicycle_id: int, auth: Annotated[AuthContext, Depends(get_auth)],
            db: Annotated[Session, Depends(get_db)]):
    bicycle = db.scalar(select(Bicycle).where(Bicycle.id == bicycle_id, Bicycle.user_id == auth.user.id))
    if bicycle is None:
        raise HTTPException(404, "Bicycle not found")
    rows = db.scalars(select(BicycleQrCredential).where(
        BicycleQrCredential.bicycle_id == bicycle.id,
        BicycleQrCredential.simulator_run_key.is_(None),
    ).order_by(BicycleQrCredential.created_at.desc()))
    return [_metadata(item) for item in rows]


@router.delete("/bicycles/{bicycle_id}/qr-credentials/{public_id}", status_code=204)
def revoke_qr(bicycle_id: int, public_id: str, auth: Annotated[AuthContext, Depends(get_auth)],
              db: Annotated[Session, Depends(get_db)]):
    item = db.scalar(select(BicycleQrCredential).where(
        BicycleQrCredential.public_id == public_id,
        BicycleQrCredential.bicycle_id == bicycle_id,
        BicycleQrCredential.user_id == auth.user.id,
        BicycleQrCredential.simulator_run_key.is_(None),
    ).with_for_update())
    if item is None:
        raise HTTPException(404, "QR credential not found")
    if item.revoked_at is None:
        item.revoked_at = _now()
        db.commit()


@router.post("/guard/bicycle-qr/read", status_code=201)
def read_qr(body: QrScanIn, request: Request,
            auth: Annotated[AuthContext, Depends(require_roles("GUARD", "ADMIN"))],
            db: Annotated[Session, Depends(get_db)]):
    token = body.qr_token
    try:
        scheme, credential = token.split("://", 1)
        resource, value = credential.split("/", 1)
        public_id, secret = value.split(".", 1)
    except (AttributeError, ValueError):
        raise HTTPException(401, "Invalid bicycle credential") from None
    if scheme != "campusmove" or resource != "bicycle" or not secret:
        raise HTTPException(401, "Invalid bicycle credential")
    item = db.scalar(select(BicycleQrCredential).where(
        BicycleQrCredential.public_id == public_id,
        BicycleQrCredential.simulator_run_key.is_(None),
    ))
    if (item is None or item.revoked_at is not None or as_utc(item.expires_at) <= _now()
            or not compare_digest(item.secret_hash, _digest(token))):
        raise HTTPException(401, "Invalid or expired bicycle credential")
    bicycle = db.scalar(select(Bicycle).where(Bicycle.id == item.bicycle_id).with_for_update())
    if bicycle is None or not bicycle.is_active or bicycle.user_id != item.user_id:
        raise HTTPException(401, "Invalid bicycle credential")
    allowed_operator(db, auth, body.parking_lot_id)
    lot = db.scalar(select(ParkingLot).where(
        ParkingLot.id == body.parking_lot_id, ParkingLot.kind == "BICYCLE",
    ).with_for_update())
    if lot is None:
        raise HTTPException(404, "Bicycle parking lot not found")
    now = _now()
    pending_event = db.scalar(select(AccessEvent).where(
        AccessEvent.parking_lot_id == lot.id,
        AccessEvent.bicycle_id == bicycle.id,
        AccessEvent.authorization_result == "ALLOW",
        AccessEvent.command_status == "OPENED",
        AccessEvent.passage_confirmed_at.is_(None),
        AccessEvent.confirmation_expires_at > now,
    ).order_by(AccessEvent.id.desc()).limit(1))
    if pending_event is not None:
        pending_point = db.get(AccessPoint, pending_event.access_point_id)
        return event_out(pending_event, pending_point)

    active_session = db.scalar(select(ParkingSession).where(
        ParkingSession.bicycle_id == bicycle.id,
        ParkingSession.exited_at.is_(None),
    ).with_for_update())
    if active_session is not None and active_session.parking_lot_id != lot.id:
        raise HTTPException(409, "This bicycle has an active session in another bicycle parking lot")
    direction = "EXIT" if active_session is not None else "ENTRY"
    active_points = list(db.scalars(select(AccessPoint).where(
        AccessPoint.parking_lot_id == lot.id,
        AccessPoint.is_active.is_(True),
        AccessPoint.operational_status == "ACTIVE",
    )))
    if len(active_points) == 1 and active_points[0].direction != "BIDIRECTIONAL":
        raise HTTPException(409, "The single bicycle QR access point must be bidirectional")
    compatible_points = list(db.scalars(select(AccessPoint).where(
        AccessPoint.parking_lot_id == lot.id,
        AccessPoint.is_active.is_(True),
        AccessPoint.operational_status == "ACTIVE",
        AccessPoint.direction.in_((direction, "BIDIRECTIONAL")),
    ).order_by(AccessPoint.id)))
    bidirectional_points = [candidate for candidate in compatible_points if candidate.direction == "BIDIRECTIONAL"]
    preferred_points = bidirectional_points or compatible_points
    point = next((candidate for candidate in preferred_points if candidate.id == body.access_point_id), None)
    if point is None and len(preferred_points) == 1:
        point = preferred_points[0]
    if point is None:
        raise HTTPException(409, "Configure one compatible active access point, preferably bidirectional")
    data = BicycleCredentialIn(
        external_event_id=body.external_event_id, parking_lot_id=body.parking_lot_id,
        access_point_id=point.id, direction=direction,
        confidence=body.confidence, credential_identifier=bicycle.identifier,
    )
    return receive_bicycle_credential(data, request, auth, db)
