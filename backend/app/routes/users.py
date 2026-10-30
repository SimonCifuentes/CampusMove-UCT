from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import delete, func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.models import AccessEvent, AuditLog, ManagerAssignment, Role, User, UserRole
from app.schemas import AdminUserCreateIn, ProfileUpdateIn, RoleChangeIn, UserOut, user_out
from app.security import AuthContext, get_auth, get_db, hash_password, has_role, require_roles

router = APIRouter(prefix="/api/v1/users", tags=["users"])


@router.get("/me", response_model=UserOut)
def me(auth: Annotated[AuthContext, Depends(get_auth)]):
    return user_out(auth.user)


@router.get("/me/access-history")
def my_access_history(
    auth: Annotated[AuthContext, Depends(get_auth)],
    db: Annotated[Session, Depends(get_db)],
    limit: Annotated[int, Query(ge=1, le=100)] = 50,
):
    """Return only events explicitly associated with the authenticated account."""
    rows = db.scalars(select(AccessEvent).where(
        AccessEvent.user_id == auth.user.id,
    ).order_by(AccessEvent.observed_at.desc()).limit(limit))
    return [{"id": row.id, "parking_lot_id": row.parking_lot_id,
             "direction": row.direction, "observed_at": row.observed_at,
             "authorization_result": row.authorization_result,
             "command_status": row.command_status,
             "passage_confirmed_at": row.passage_confirmed_at,
             "source": row.source}
            for row in rows]


@router.get("", response_model=list[UserOut])
def list_users(
    _auth: Annotated[AuthContext, Depends(require_roles("ADMIN"))],
    db: Annotated[Session, Depends(get_db)],
    limit: Annotated[int, Query(ge=1, le=100)] = 50,
    offset: Annotated[int, Query(ge=0)] = 0,
):
    return [user_out(user) for user in db.scalars(select(User).order_by(User.id).limit(limit).offset(offset))]


@router.post("", response_model=UserOut, status_code=201)
def create_user(
    body: AdminUserCreateIn,
    auth: Annotated[AuthContext, Depends(require_roles("ADMIN"))],
    db: Annotated[Session, Depends(get_db)],
):
    role = db.scalar(select(Role).where(Role.name == body.role))
    if role is None:
        raise HTTPException(status_code=503, detail="Roles are not initialized")
    user = User(
        email=body.email,
        password_hash=hash_password(body.password),
        full_name=body.full_name,
        rut=body.rut,
        career=body.career,
        roles=[role],
    )
    db.add(user)
    try:
        db.flush()
        db.add(AuditLog(
            actor_user_id=auth.user.id,
            action="USER_CREATE",
            resource_type="user",
            resource_id=str(user.id),
            details={"role": body.role},
        ))
        db.commit()
    except IntegrityError as exc:
        db.rollback()
        raise HTTPException(status_code=409, detail="Email or RUT already registered") from exc
    db.refresh(user)
    return user_out(user)


@router.patch("/{user_id}", response_model=UserOut)
def update_profile(
    user_id: int, body: ProfileUpdateIn,
    auth: Annotated[AuthContext, Depends(get_auth)],
    db: Annotated[Session, Depends(get_db)],
):
    if user_id != auth.user.id and not has_role(auth.user, "ADMIN"):
        raise HTTPException(status_code=403, detail="Insufficient permissions")
    user = db.get(User, user_id)
    if user is None:
        raise HTTPException(status_code=404, detail="User not found")
    user.full_name = body.full_name.strip()
    if "rut" in body.model_fields_set:
        user.rut = body.rut
    if "career" in body.model_fields_set:
        user.career = body.career
    if user_id != auth.user.id:
        db.add(AuditLog(actor_user_id=auth.user.id, action="USER_PROFILE_UPDATE", resource_type="user", resource_id=str(user_id)))
    try:
        db.commit()
    except IntegrityError as exc:
        db.rollback()
        raise HTTPException(status_code=409, detail="RUT already registered") from exc
    return user_out(user)


@router.patch("/{user_id}/role", response_model=UserOut)
def change_role(
    user_id: int, body: RoleChangeIn,
    auth: Annotated[AuthContext, Depends(require_roles("ADMIN"))],
    db: Annotated[Session, Depends(get_db)],
):
    admin_role = db.scalar(select(Role).where(Role.name == "ADMIN").with_for_update())
    if admin_role is None:
        raise HTTPException(status_code=503, detail="Roles are not initialized")
    user = db.scalar(select(User).where(User.id == user_id).with_for_update())
    if user is None:
        raise HTTPException(status_code=404, detail="User not found")
    role = db.scalar(select(Role).where(Role.name == body.role))
    if role is None:
        raise HTTPException(status_code=503, detail="Roles are not initialized")
    if has_role(user, "ADMIN") and body.role != "ADMIN":
        admin_count = db.scalar(
            select(func.count()).select_from(UserRole).join(Role).join(User)
            .where(Role.name == "ADMIN", User.is_active.is_(True))
        )
        if admin_count <= 1:
            raise HTTPException(status_code=409, detail="Cannot remove the last active admin")
    user.roles = [role]
    if body.role != "MANAGER":
        db.execute(delete(ManagerAssignment).where(ManagerAssignment.manager_user_id == user_id))
    db.add(AuditLog(
        actor_user_id=auth.user.id, action="USER_ROLE_CHANGE",
        resource_type="user", resource_id=str(user_id), details={"role": body.role},
    ))
    db.commit()
    return user_out(user)
