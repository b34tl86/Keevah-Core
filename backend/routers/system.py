"""Super-admin only: system health, version, application-wide security policy and backups."""
import time
from typing import Literal

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, Request
from limits import parse
from sqlalchemy.orm import Session

from backend.config import settings
from backend.dependencies import SUPER_ADMIN_ONLY, get_db, platform_operator, require_role
from backend.middleware.rate_limit import LIMIT_EXCEEDED, limiter
from backend.models import User
from backend.services import (
    ai_models,
    ai_notice,
    audit_service,
    gemini_key,
    system_status,
    two_step,
)
from backend.services.backup import runner as backups
from backend.services.email_service import test_system_smtp
from backend.services.email_settings import (
    SystemEmailSettings,
    SystemEmailSettingsUpdate,
    get_email_settings,
    save_email_settings,
)
from backend.services.security_policy import (
    SecurityPolicy,
    SecurityPolicyUpdate,
    get_policy,
    save_policy,
)

router = APIRouter(prefix="/api/system", tags=["system"])
EXTERNAL_CHECK_LIMIT = "10/minute"  # they call outside services and use quota
BACKUP_RUN_LIMIT = "1/10 minutes"  # for everyone together: each run copies the whole database
_BACKUP_RUN = parse(BACKUP_RUN_LIMIT)


@router.get("/status")
async def status(db: Session = Depends(get_db), _user: User = Depends(require_role(SUPER_ADMIN_ONLY))):
    checks = await system_status.local_checks(db)
    models = ai_models.get_models(db)
    return {
        "version": system_status.app_version(),
        "environment": settings.environment,
        "live_model": models.live_model,
        "summary_model": models.summary_model,
        "checks": [c.as_dict() for c in checks],
    }


@router.post("/checks/{target}")
@limiter.limit(EXTERNAL_CHECK_LIMIT)
async def run_external_check(
    request: Request, target: Literal["gemini", "asterisk"],
    db: Session = Depends(get_db), _user: User = Depends(require_role(SUPER_ADMIN_ONLY)),
):
    checks = await (system_status.check_gemini(ai_models.get_models(db), gemini_key.current(db)) if target == "gemini"
                    else system_status.check_asterisk())
    return {"checks": [c.as_dict() for c in checks]}


@router.get("/gemini-key", response_model=gemini_key.GeminiKeyState)
def read_gemini_key(db: Session = Depends(get_db), _user: User = Depends(platform_operator)):
    """Whether there is a key, where it comes from, and its last four characters; never the key itself."""
    return gemini_key.state(db)


@router.put("/gemini-key", response_model=gemini_key.GeminiKeyState)
@limiter.limit(EXTERNAL_CHECK_LIMIT)
async def update_gemini_key(
    body: gemini_key.GeminiKeyUpdate, request: Request, background: BackgroundTasks,
    db: Session = Depends(get_db), user: User = Depends(platform_operator),
):
    """Checked with Google first: a key Google refuses isn't saved. When Google can't be reached it is saved as
    entered (the System page's Check Gemini tries it later). Applies from the next call."""
    verdict = await gemini_key.check(body.api_key)
    if verdict == "refused":
        raise HTTPException(422, [{"loc": ["body", "api_key"], "type": "value_error",
                                   "msg": "Google refused this key. Check it was copied whole, from "
                                          "aistudio.google.com/apikey."}])
    gemini_key.save(db, body.api_key, user)
    audit_service.record(db, "settings.gemini_key_updated", tenant_id=None, actor_role="super_admin", actor=user,
                         request=request,
                         details={"last4": body.api_key[-4:], "checked_with_google": verdict == "ok"})
    db.commit()
    # The AI notices couldn't be recorded without a key (or were, with the old one): record them now.
    background.add_task(ai_notice.ensure_all, [notice for _, notice in ai_notice.active_notices(db)])
    return gemini_key.state(db)


@router.get("/ai-models", response_model=ai_models.AiModels)
def read_ai_models(db: Session = Depends(get_db), _user: User = Depends(require_role(SUPER_ADMIN_ONLY))):
    return ai_models.get_models(db)


@router.put("/ai-models", response_model=ai_models.AiModels)
def update_ai_models(
    body: ai_models.AiModelsUpdate, request: Request, background: BackgroundTasks,
    db: Session = Depends(get_db), user: User = Depends(require_role(SUPER_ADMIN_ONLY)),
):
    """The models every call uses from the next call on. Check them with "Check Gemini" afterwards."""
    previous = ai_models.save_models(db, body, user)
    audit_service.record(db, "settings.ai_models_updated", tenant_id=None, actor_role="super_admin", actor=user,
                         request=request,
                         details={"before": previous.model_dump(), "after": body.model_dump()})
    db.commit()
    if previous.live_model != body.live_model:  # every organisation's AI notice is recorded with the live model
        background.add_task(ai_notice.ensure_all, [notice for _, notice in ai_notice.active_notices(db)])
    return ai_models.get_models(db)


@router.get("/security-policy", response_model=SecurityPolicy)
def read_security_policy(db: Session = Depends(get_db), _user: User = Depends(require_role(SUPER_ADMIN_ONLY))):
    return get_policy(db)


@router.put("/security-policy", response_model=SecurityPolicy)
def update_security_policy(
    body: SecurityPolicyUpdate, request: Request,
    db: Session = Depends(get_db), user: User = Depends(require_role(SUPER_ADMIN_ONLY)),
):
    if body.require_two_step_for_admins and not two_step.is_enrolled(db, user):
        # Otherwise saving would lock out the person saving it: they'd be signed out at their next refresh.
        raise HTTPException(409, "Turn on two-step sign-in for your own account (My account) before requiring it.")
    previous = save_policy(db, body, user)
    audit_service.record(db, "settings.security_policy_updated", tenant_id=None, actor_role="super_admin", actor=user,
                         request=request,
                         details={"before": previous.model_dump(), "after": body.model_dump()})
    db.commit()
    return get_policy(db)


@router.get("/email-settings", response_model=SystemEmailSettings)
def read_email_settings(db: Session = Depends(get_db), _user: User = Depends(require_role(SUPER_ADMIN_ONLY))):
    return get_email_settings(db)


@router.put("/email-settings", response_model=SystemEmailSettings)
def update_email_settings(
    body: SystemEmailSettingsUpdate, request: Request,
    db: Session = Depends(get_db), user: User = Depends(require_role(SUPER_ADMIN_ONLY)),
):
    previous = save_email_settings(db, body, user)
    audit_service.record(
        db, "settings.email_settings_updated", tenant_id=None, actor=user, actor_role="super_admin", request=request,
        details={"before": previous.model_dump(), "after": body.model_dump(exclude={"smtp_password"})},
    )
    db.commit()
    return get_email_settings(db)


@router.post("/test-smtp")
@limiter.limit(EXTERNAL_CHECK_LIMIT)
async def test_smtp(
    request: Request,
    db: Session = Depends(get_db),
    user: User = Depends(require_role(SUPER_ADMIN_ONLY)),
):
    """Send a test email through the platform server to the super admin who pressed the button."""
    ok, detail = await test_system_smtp(db, user.email)
    audit_service.record(db, "settings.smtp_tested", tenant_id=None, actor_role="super_admin", actor=user,
                         request=request,
                         outcome="success" if ok else "failure", details={"detail": detail})
    db.commit()
    return {"ok": ok, "detail": detail}


@router.get("/backups")
def read_backups(db: Session = Depends(get_db), _user: User = Depends(require_role(SUPER_ADMIN_ONLY))):
    """System page → Backups. Where archives go and the key they're encrypted to are .env settings only."""
    configured = backups.configured()
    last = backups.read_status(db)
    copies = 0
    if configured:
        try:
            copies = len(backups.folder_target().list())
        except OSError:
            copies = 0  # e.g. a NAS that's gone away: the next run reports it
    next_run = backups.next_run_at()
    return {
        "configured": configured,
        "last": None if last is None else {k: last.get(k) for k in ("at", "ok", "size_bytes", "detail")},
        "next_run_at": next_run.isoformat() if next_run else None,
        "keep": settings.backup_keep,
        "copies": copies,
    }


@router.post("/backups/run", status_code=202)
def run_backup_now(
    request: Request, background: BackgroundTasks,
    db: Session = Depends(get_db), user: User = Depends(require_role(SUPER_ADMIN_ONLY)),
):
    """"Back up now": starts a backup once this request is answered; GET /backups shows how it went."""
    if not backups.configured():
        raise HTTPException(409, "Backups aren't set up: set BACKUP_DIR and BACKUP_AGE_RECIPIENT in .env, "
                                 "then restart Keevah.")
    if backups.is_running():
        raise HTTPException(409, "A backup is running now.")
    # Counted only now, once the request will start a backup: a refusal above never uses up the slot.
    if limiter.enabled and not limiter.limiter.hit(_BACKUP_RUN, "backup-run"):
        reset_at, _ = limiter.limiter.get_window_stats(_BACKUP_RUN, "backup-run")
        raise HTTPException(429, LIMIT_EXCEEDED, headers={"Retry-After": str(max(1, int(reset_at - time.time()) + 1))})
    audit_service.record(db, "backup.run_requested", tenant_id=None, actor=user, actor_role="super_admin",
                         request=request)
    db.commit()
    background.add_task(backups.requested_backup, user.id)
    return {"started": True}
