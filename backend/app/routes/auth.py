from datetime import timedelta
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.models import AuthToken, LoginThrottle, Role, User
from app.schemas import ChangePasswordIn, LoginIn, RegisterIn, TokenOut, UserOut, user_out
from app.security import (
    DUMMY_HASH,
    AuthContext,
    as_utc,
    get_auth,
    get_db,
    hash_password,
    issue_token,
    throttle_key,
    utcnow,
    verify_password,
)

router = APIRouter(prefix="/api/v1/auth", tags=["auth"])
FAILURE_WINDOW = timedelta(minutes=15)
MAX_FAILURES = 5


def get_throttle(db: Session, key: str) -> LoginThrottle:
    row = db.scalar(select(LoginThrottle).where(LoginThrottle.key_hash == key).with_for_update())
    if row is not None:
        return row
    try:
        with db.begin_nested():
            db.add(LoginThrottle(key_hash=key))
            db.flush()
    except IntegrityError:
        pass  # A concurrent request created the row.
    return db.scalar(select(LoginThrottle).where(LoginThrottle.key_hash == key).with_for_update())


@router.post("/register", response_model=UserOut, status_code=201)
def register(body: RegisterIn, db: Annotated[Session, Depends(get_db)]):
    role = db.scalar(select(Role).where(Role.name == "USER"))
    if role is None:
        raise HTTPException(status_code=503, detail="Roles are not initialized")
    user = User(
        email=body.email, password_hash=hash_password(body.password),
        full_name=body.full_name.strip(), rut=body.rut, career=body.career,
        roles=[role],
    )
    db.add(user)
    try:
        db.commit()
    except IntegrityError as exc:
        db.rollback()
        raise HTTPException(status_code=409, detail="Email or RUT already registered") from exc
    db.refresh(user)
    return user_out(user)


@router.post("/login", response_model=TokenOut)
def login(body: LoginIn, db: Annotated[Session, Depends(get_db)]):
    email = body.email.strip().lower()
    now = utcnow()
    throttle = get_throttle(db, throttle_key(email))
    if throttle.locked_until is not None and as_utc(throttle.locked_until) > now:
        raise HTTPException(status_code=429, detail="Too many login attempts; try later")
    user = db.scalar(select(User).where(User.email == email))
    valid = verify_password(body.password, user.password_hash if user else DUMMY_HASH)
    if user is None or not valid or not user.is_active:
        if throttle.first_failed_at is None or as_utc(throttle.first_failed_at) < now - FAILURE_WINDOW:
            throttle.failures = 0
            throttle.first_failed_at = now
        throttle.failures += 1
        if throttle.failures >= MAX_FAILURES:
            throttle.locked_until = now + FAILURE_WINDOW
        db.commit()
        raise HTTPException(status_code=401, detail="Invalid credentials")
    throttle.failures = 0
    throttle.first_failed_at = None
    throttle.locked_until = None
    token, expires_in = issue_token(db, user, body.remember_me)
    db.commit()
    return TokenOut(access_token=token, expires_in=expires_in)


@router.get("/me", response_model=UserOut)
def me(auth: Annotated[AuthContext, Depends(get_auth)]):
    return user_out(auth.user)


@router.post("/logout", status_code=204)
def logout(auth: Annotated[AuthContext, Depends(get_auth)], db: Annotated[Session, Depends(get_db)]):
    auth.token.revoked_at = utcnow()
    db.commit()


@router.post("/change-password", status_code=204)
def change_password(
    body: ChangePasswordIn,
    auth: Annotated[AuthContext, Depends(get_auth)],
    db: Annotated[Session, Depends(get_db)],
):
    if not verify_password(body.current_password, auth.user.password_hash):
        raise HTTPException(status_code=401, detail="Invalid credentials")
    if body.current_password == body.new_password:
        raise HTTPException(status_code=422, detail="New password must differ")
    auth.user.password_hash = hash_password(body.new_password)
    db.execute(
        update(AuthToken)
        .where(AuthToken.user_id == auth.user.id, AuthToken.revoked_at.is_(None))
        .values(revoked_at=utcnow())
    )
    db.commit()
