"""Password hashing, access tokens and backend authorization dependencies."""

import hashlib
import hmac
import secrets
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Annotated

import jwt
from argon2 import PasswordHasher, Type
from argon2.exceptions import InvalidHashError, VerifyMismatchError
from fastapi import Depends, HTTPException, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.config import settings
from app.db import SessionLocal
from app.models import AuthToken, User

ISSUER = "uct-reservas"
ALGORITHM = "HS256"
hasher = PasswordHasher(time_cost=3, memory_cost=65536, parallelism=4, type=Type.ID)
DUMMY_HASH = hasher.hash("not-a-real-user-password")
bearer = HTTPBearer(auto_error=False)


def utcnow() -> datetime:
    return datetime.now(UTC)


def as_utc(value: datetime) -> datetime:
    return value.replace(tzinfo=UTC) if value.tzinfo is None else value.astimezone(UTC)


def hash_password(password: str) -> str:
    return hasher.hash(password)


def verify_password(password: str, encoded: str) -> bool:
    try:
        return hasher.verify(encoded, password)
    except (VerifyMismatchError, InvalidHashError):
        return False


def digest(value: str) -> str:
    return hashlib.sha256(value.encode("utf-8")).hexdigest()


def throttle_key(email: str) -> str:
    return hmac.new(settings.auth_secret_key.encode(), email.encode(), hashlib.sha256).hexdigest()


def get_db():
    with SessionLocal() as db:
        yield db


def issue_token(db: Session, user: User, remember_me: bool = False) -> tuple[str, int]:
    now = utcnow()
    lifetime = timedelta(days=30) if remember_me else timedelta(minutes=settings.access_token_minutes)
    expires = now + lifetime
    jti = secrets.token_urlsafe(32)
    token = jwt.encode(
        {"sub": str(user.id), "jti": jti, "iat": now, "exp": expires, "iss": ISSUER},
        settings.auth_secret_key,
        algorithm=ALGORITHM,
    )
    db.add(AuthToken(user_id=user.id, jti_hash=digest(jti), expires_at=expires))
    return token, int(lifetime.total_seconds())


@dataclass(frozen=True)
class AuthContext:
    user: User
    token: AuthToken


def unauthorized() -> HTTPException:
    return HTTPException(
        status_code=status.HTTP_401_UNAUTHORIZED,
        detail="Invalid or expired credentials",
        headers={"WWW-Authenticate": "Bearer"},
    )


def get_auth(
    credentials: Annotated[HTTPAuthorizationCredentials | None, Depends(bearer)],
    db: Annotated[Session, Depends(get_db)],
) -> AuthContext:
    if credentials is None:
        raise unauthorized()
    try:
        payload = jwt.decode(
            credentials.credentials,
            settings.auth_secret_key,
            algorithms=[ALGORITHM],
            issuer=ISSUER,
            options={"require": ["sub", "jti", "iat", "exp", "iss"]},
        )
        user_id = int(payload["sub"])
        jti = str(payload["jti"])
    except (jwt.PyJWTError, ValueError, TypeError, KeyError) as exc:
        raise unauthorized() from exc
    token = db.scalar(select(AuthToken).where(AuthToken.jti_hash == digest(jti)))
    user = db.get(User, user_id)
    if (
        token is None or user is None or token.user_id != user_id
        or token.revoked_at is not None or not user.is_active
        or as_utc(token.expires_at) <= utcnow()
    ):
        raise unauthorized()
    return AuthContext(user=user, token=token)


def has_role(user: User, role: str) -> bool:
    return any(item.name == role for item in user.roles)


def require_roles(*roles: str):
    def dependency(auth: Annotated[AuthContext, Depends(get_auth)]) -> AuthContext:
        if not any(has_role(auth.user, role) for role in roles):
            raise HTTPException(status_code=403, detail="Insufficient permissions")
        return auth

    return dependency
