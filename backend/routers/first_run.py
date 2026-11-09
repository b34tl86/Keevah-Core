"""The dashboard's first visit: before anyone can sign in, the Welcome page creates the first super admin.

It answers only while no super admin exists, and only to someone with the setup code the installer printed
(SETUP_CODE in .env), or, when none is set, to a visitor on this computer. Once a super admin exists it refuses for
good, so a used code is worth nothing. The new admin then signs in as usual, two-step rules included, and the
Welcome page carries on with the Gemini key and the first organisation.
"""
from fastapi import APIRouter, Depends, HTTPException, Request, status
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from backend.config import settings
from backend.dependencies import get_db
from backend.middleware.rate_limit import CODE_LIMIT, limiter
from backend.models import User, UserRole
from backend.schemas.common import STRICT_INPUT, LowerEmail, Name
from backend.schemas.user import Password
from backend.services import audit_service
from backend.services.auth_service import hash_password
from backend.services.bootstrap import may_create_first_admin, needs_first_admin
from backend.services.errors import field_error
from backend.services.security_policy import require_strong_password

router = APIRouter(tags=["first-run"])

ALREADY_SET_UP = "Keevah is already set up. Sign in instead."
WRONG_CODE = "That setup code isn't right. It was shown at the end of the installation."
LOCAL_ONLY = "Open this page on the server itself (http://127.0.0.1:8000) to create the first account."


class FirstAdmin(BaseModel):
    model_config = STRICT_INPUT

    setup_code: str = Field("", max_length=64)
    full_name: Name
    email: LowerEmail
    password: Password  # checked against the live password rules below


@router.post("/auth/first-run", status_code=status.HTTP_201_CREATED)
@limiter.limit(CODE_LIMIT)
def create_first_admin(request: Request, body: FirstAdmin, db: Session = Depends(get_db)):
    """Public, once: the first super admin. Then sign in with the same email and password."""
    if not needs_first_admin(db):
        raise HTTPException(status.HTTP_409_CONFLICT, ALREADY_SET_UP)
    client = request.client.host if request.client else None
    if not may_create_first_admin(body.setup_code, client):
        if settings.setup_code.strip():
            raise field_error("setup_code", WRONG_CODE, status.HTTP_403_FORBIDDEN)
        raise HTTPException(status.HTTP_403_FORBIDDEN, LOCAL_ONLY)
    require_strong_password(db, body.password, "password")
    if db.scalar(select(User.id).where(User.email == body.email)) is not None:
        raise field_error("email", "Someone already has this email. Use another.", status.HTTP_409_CONFLICT)
    user = User(email=body.email, hashed_password=hash_password(body.password), full_name=body.full_name,
                role=UserRole.super_admin, tenant_id=None)
    db.add(user)
    db.flush()
    audit_service.record(db, "setup.first_admin_created", tenant_id=None, actor_role="super_admin", actor=user,
                         request=request, target_type="user",
                         target_id=user.id, details={"email": user.email})
    db.commit()
    return {"email": user.email}
