"""Super-admin only: system health, version and application-wide security policy (backups: routers/backups.py)."""
from typing import Literal

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, Request
from sqlalchemy.orm import Session

from backend.config import settings
from backend.dependencies import get_db, platform_operator
from backend.middleware.rate_limit import limiter
from backend.models import User
from backend.services import (
    ai_models,
    ai_notice,
    audit_service,
    gemini_key,
    identity,
    licence,
    platform_defaults,
    system_status,
    two_step,
)
from backend.services.backup import rekey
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


@router.get("/status")
async def status(db: Session = Depends(get_db), _user: User = Depends(platform_operator)):
    checks = await system_status.local_checks(db)
    models = ai_models.get_models(db)
    return {
        "version": system_status.app_version(),
        "environment": settings.environment,
        "live_model": models.live_model,
        "summary_model": models.summary_model,
        "checks": [c.as_dict() for c in checks],
        "server_id": identity.server_id(),
        "edition": licence.label(licence.current().edition),
        # Saved secrets this server's key can't open: entered on the server a backup came from.
        "reenter": rekey.needs_reentry(db),
    }


@router.post("/checks/{target}")
@limiter.limit(EXTERNAL_CHECK_LIMIT)
async def run_external_check(
    request: Request, target: Literal["gemini", "asterisk"],
    db: Session = Depends(get_db), _user: User = Depends(platform_operator),
):
    checks = await (system_status.check_gemini(ai_models.get_models(db), gemini_key.current(db)) if target == "gemini"
                    else system_status.check_asterisk())
    return {"checks": [c.as_dict() for c in checks]}


async def _checked(key: str) -> gemini_key.Verdict:
    """Google's verdict on a key about to be saved; one it refuses is a 422."""
    verdict = await gemini_key.check(key)
    if verdict == "refused":
        raise HTTPException(422, [{"loc": ["body", "api_key"], "type": "value_error",
                                   "msg": "Google refused this key. Check it was copied whole, from "
                                          "aistudio.google.com/apikey."}])
    return verdict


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
    verdict = await _checked(body.api_key)
    gemini_key.save(db, body.api_key, user)
    audit_service.record(db, "settings.gemini_key_updated", tenant_id=None, actor_role="super_admin", actor=user,
                         request=request,
                         details={"last4": body.api_key[-4:], "checked_with_google": verdict == "ok"})
    db.commit()
    # The AI notices couldn't be recorded without a key (or were, with the old one): record them now.
    background.add_task(ai_notice.ensure_all, [notice for _, notice in ai_notice.active_notices(db)])
    return gemini_key.state(db)


@router.get("/help-key", response_model=gemini_key.GeminiKeyState)
def read_help_key(db: Session = Depends(get_db), _user: User = Depends(platform_operator)):
    """Ask for help's own key, if it has one; never the key itself."""
    return gemini_key.help_state(db)


@router.put("/help-key", response_model=gemini_key.GeminiKeyState)
@limiter.limit(EXTERNAL_CHECK_LIMIT)
async def update_help_key(
    body: gemini_key.GeminiKeyUpdate, request: Request,
    db: Session = Depends(get_db), user: User = Depends(platform_operator),
):
    verdict = await _checked(body.api_key)
    gemini_key.save(db, body.api_key, user, gemini_key.HELP_KEY)
    audit_service.record(db, "settings.help_key_updated", tenant_id=None, actor_role="super_admin", actor=user,
                         request=request,
                         details={"last4": body.api_key[-4:], "checked_with_google": verdict == "ok"})
    db.commit()
    return gemini_key.help_state(db)


@router.delete("/help-key", response_model=gemini_key.GeminiKeyState)
def delete_help_key(request: Request, db: Session = Depends(get_db), user: User = Depends(platform_operator)):
    """Ask for help goes back to the calls' key."""
    if gemini_key.remove_help(db):
        audit_service.record(db, "settings.help_key_removed", tenant_id=None, actor_role="super_admin", actor=user,
                             request=request)
        db.commit()
    return gemini_key.help_state(db)


@router.get("/ai-models", response_model=ai_models.AiModels)
def read_ai_models(db: Session = Depends(get_db), _user: User = Depends(platform_operator)):
    return ai_models.get_models(db)


@router.put("/ai-models", response_model=ai_models.AiModels)
def update_ai_models(
    body: ai_models.AiModelsUpdate, request: Request, background: BackgroundTasks,
    db: Session = Depends(get_db), user: User = Depends(platform_operator),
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
def read_security_policy(db: Session = Depends(get_db), _user: User = Depends(platform_operator)):
    return get_policy(db)


@router.put("/security-policy", response_model=SecurityPolicy)
def update_security_policy(
    body: SecurityPolicyUpdate, request: Request,
    db: Session = Depends(get_db), user: User = Depends(platform_operator),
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
def read_email_settings(db: Session = Depends(get_db), _user: User = Depends(platform_operator)):
    return get_email_settings(db)


@router.put("/email-settings", response_model=SystemEmailSettings)
def update_email_settings(
    body: SystemEmailSettingsUpdate, request: Request,
    db: Session = Depends(get_db), user: User = Depends(platform_operator),
):
    previous = save_email_settings(db, body, user)
    audit_service.record(
        db, "settings.email_settings_updated", tenant_id=None, actor_role="super_admin", actor=user, request=request,
        details={"before": previous.model_dump(), "after": body.model_dump(exclude={"smtp_password"})},
    )
    db.commit()
    return get_email_settings(db)


@router.post("/test-smtp")
@limiter.limit(EXTERNAL_CHECK_LIMIT)
async def test_smtp(
    request: Request,
    db: Session = Depends(get_db),
    user: User = Depends(platform_operator),
):
    """Send a test email through the platform server to the super admin who pressed the button."""
    ok, detail = await test_system_smtp(db, user.email)
    audit_service.record(db, "settings.smtp_tested", tenant_id=None, actor_role="super_admin", actor=user,
                         request=request,
                         outcome="success" if ok else "failure", details={"detail": detail})
    db.commit()
    return {"ok": ok, "detail": detail}


@router.get("/platform-defaults", response_model=platform_defaults.PlatformDefaults)
def read_platform_defaults(db: Session = Depends(get_db), _user: User = Depends(platform_operator)):
    return platform_defaults.get(db)


@router.put("/platform-defaults", response_model=platform_defaults.PlatformDefaults)
def update_platform_defaults(
    body: platform_defaults.PlatformDefaults, request: Request,
    db: Session = Depends(get_db), user: User = Depends(platform_operator),
):
    previous = platform_defaults.save(db, body, user)
    after = body.model_dump()
    changes = {k: [v, after[k]] for k, v in previous.model_dump().items() if after[k] != v}
    if changes:  # sending the same again records nothing
        audit_service.record(db, "platform.defaults_updated", tenant_id=None, actor_role="super_admin", actor=user,
                             request=request, details={"changes": changes})
    db.commit()
    return platform_defaults.get(db)
