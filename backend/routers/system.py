"""Super-admin only: system health, version and application-wide security policy."""
from typing import Literal

from fastapi import APIRouter, Depends, Request
from sqlalchemy.orm import Session

from backend.config import settings
from backend.dependencies import SUPER_ADMIN_ONLY, get_db, require_role
from backend.middleware.rate_limit import limiter
from backend.models import User
from backend.services import audit_service, system_status
from backend.services.security_policy import (
    SecurityPolicy,
    SecurityPolicyUpdate,
    get_policy,
    save_policy,
)

router = APIRouter(prefix="/api/system", tags=["system"])
EXTERNAL_CHECK_LIMIT = "10/minute"  # they call outside services and use quota


@router.get("/status")
async def status(db: Session = Depends(get_db), _user: User = Depends(require_role(SUPER_ADMIN_ONLY))):
    checks = await system_status.local_checks(db)
    return {
        "version": system_status.app_version(),
        "environment": settings.environment,
        "live_model": settings.gemini_live_model,
        "summary_model": settings.gemini_summary_model,
        "checks": [c.as_dict() for c in checks],
    }


@router.post("/checks/{target}")
@limiter.limit(EXTERNAL_CHECK_LIMIT)
async def run_external_check(
    request: Request, target: Literal["gemini", "asterisk"],
    _user: User = Depends(require_role(SUPER_ADMIN_ONLY)),
):
    checks = await (system_status.check_gemini() if target == "gemini" else system_status.check_asterisk())
    return {"checks": [c.as_dict() for c in checks]}


@router.get("/security-policy", response_model=SecurityPolicy)
def read_security_policy(db: Session = Depends(get_db), _user: User = Depends(require_role(SUPER_ADMIN_ONLY))):
    return get_policy(db)


@router.put("/security-policy", response_model=SecurityPolicy)
def update_security_policy(
    body: SecurityPolicyUpdate, request: Request,
    db: Session = Depends(get_db), user: User = Depends(require_role(SUPER_ADMIN_ONLY)),
):
    previous = save_policy(db, body, user)
    audit_service.record(db, "settings.security_policy_updated", actor=user, request=request,
                         details={"before": previous.model_dump(), "after": body.model_dump()})
    db.commit()
    return get_policy(db)
