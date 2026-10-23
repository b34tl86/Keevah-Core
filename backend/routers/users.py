from fastapi import APIRouter, Depends, HTTPException, Response, status
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from backend.dependencies import ADMIN_ROLES, get_db, require_role
from backend.models import Tenant, User, UserRole
from backend.schemas.user import UserCreate, UserOut, UserUpdate
from backend.services.auth_service import hash_password
from backend.services.session_service import revoke_all_sessions

router = APIRouter(prefix="/api/users", tags=["users"])


def _is_super(user: User) -> bool:
    return user.role == UserRole.super_admin


def _get_user_in_scope(db: Session, actor: User, user_id: int) -> User:
    target = db.get(User, user_id)
    in_scope = target is not None and (
        _is_super(actor) or (target.tenant_id is not None and target.tenant_id == actor.tenant_id)
    )
    if not in_scope:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "User not found")
    return target


def _revoke_sessions(db: Session, user: User) -> None:
    revoke_all_sessions(db, user)


@router.get("", response_model=list[UserOut])
def list_users(
    tenant_id: int | None = None,
    db: Session = Depends(get_db), actor: User = Depends(require_role(ADMIN_ROLES)),
):
    query = select(User).order_by(User.email)
    if not _is_super(actor):
        query = query.where(User.tenant_id == actor.tenant_id)
    elif tenant_id is not None:
        query = query.where(User.tenant_id == tenant_id)
    return db.scalars(query).all()


@router.post("", response_model=UserOut, status_code=status.HTTP_201_CREATED)
def create_user(body: UserCreate, db: Session = Depends(get_db), actor: User = Depends(require_role(ADMIN_ROLES))):
    tenant_id = body.tenant_id
    if not _is_super(actor):
        if body.role == UserRole.super_admin:
            raise HTTPException(status.HTTP_403_FORBIDDEN, "Admins cannot create super-admins")
        if tenant_id is not None and tenant_id != actor.tenant_id:
            raise HTTPException(status.HTTP_403_FORBIDDEN, "Admins can only add users to their own organisation")
        tenant_id = actor.tenant_id

    if body.role == UserRole.super_admin and tenant_id is not None:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "Super-admins cannot belong to a tenant")
    if body.role != UserRole.super_admin:
        tenant = db.get(Tenant, tenant_id) if tenant_id is not None else None
        if tenant is None or not tenant.is_active:
            raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "An active tenant_id is required for this role")

    user = User(
        email=body.email, hashed_password=hash_password(body.password), full_name=body.full_name,
        role=body.role, tenant_id=tenant_id,
    )
    db.add(user)
    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        raise HTTPException(status.HTTP_409_CONFLICT, "A user with this email already exists") from None
    db.refresh(user)
    return user


@router.get("/{user_id}", response_model=UserOut)
def get_user(user_id: int, db: Session = Depends(get_db), actor: User = Depends(require_role(ADMIN_ROLES))):
    return _get_user_in_scope(db, actor, user_id)


@router.put("/{user_id}", response_model=UserOut)
def update_user(
    user_id: int, body: UserUpdate,
    db: Session = Depends(get_db), actor: User = Depends(require_role(ADMIN_ROLES)),
):
    target = _get_user_in_scope(db, actor, user_id)
    changes = body.model_dump(exclude_unset=True)

    if target.id == actor.id and ("role" in changes or "is_active" in changes):
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "You cannot change your own role or status")
    if "role" in changes and not _is_super(actor) and changes["role"] == UserRole.super_admin:
        raise HTTPException(status.HTTP_403_FORBIDDEN, "Admins cannot grant super-admin")
    if "role" in changes and (changes["role"] == UserRole.super_admin) != (target.tenant_id is None):
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "Super-admin role and tenant membership are exclusive")

    for field in ("full_name", "role"):
        if changes.get(field) is not None:
            setattr(target, field, changes[field])
    if changes.get("password") is not None:
        target.hashed_password = hash_password(changes["password"])
        _revoke_sessions(db, target)
    if changes.get("is_active") is not None and changes["is_active"] != target.is_active:
        target.is_active = changes["is_active"]
        _revoke_sessions(db, target)
    db.commit()
    db.refresh(target)
    return target


@router.delete("/{user_id}", status_code=status.HTTP_204_NO_CONTENT)
def deprovision_user(user_id: int, db: Session = Depends(get_db), actor: User = Depends(require_role(ADMIN_ROLES))):
    target = _get_user_in_scope(db, actor, user_id)
    if target.id == actor.id:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "You cannot deprovision your own account")
    target.is_active = False
    _revoke_sessions(db, target)
    db.commit()
    return Response(status_code=status.HTTP_204_NO_CONTENT)
