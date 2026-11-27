"""My account: what any signed-in person can change about themselves.

Name, phone and email; password; two-step sign-in; signed-in devices; recent activity. Never role, organisation
or status: those stay with administrators (routers/users.py).
"""
from fastapi import (
    APIRouter,
    BackgroundTasks,
    Depends,
    HTTPException,
    Request,
    Response,
    status,
)
from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from backend.database import utcnow
from backend.dependencies import get_current_session, get_current_user, get_db, named_tenant_id
from backend.middleware.rate_limit import CODE_LIMIT, LOGIN_LIMIT, limiter
from backend.models import User, UserSession
from backend.routers.auth import me_response
from backend.schemas.account import (
    ActivityOut,
    CodeOnly,
    ConfirmedChange,
    EmailChangeRequest,
    EmailChangeStarted,
    PasswordOnly,
    ProfileUpdate,
    ExtensionUpdate,
    RecoveryCodesOut,
    TwoStepSetupOut,
    TwoStepStatusOut,
)
from backend.schemas.report_schedules import ReportEmailOut
from backend.schemas.auth import ChangePasswordRequest, MeResponse, SessionOut
from backend.services import (
    account_service,
    activity,
    audit_service,
    recovery_codes,
    roles,
    security_mail,
    sign_in,
    two_step,
    verification_codes,
)
from backend.services.auth_service import hash_password
from backend.services.errors import field_error
from backend.services.reports import schedules
from backend.services.scope import ORG_NOT_FOUND, me_scope, usable_memberships
from backend.services.security_policy import (
    get_policy,
    require_strong_password,
    requires_two_step,
)
from backend.services.session_service import public_id

router = APIRouter(tags=["account"])


# ------------------------------------------------------------------ profile and email

@router.put("/auth/profile", response_model=MeResponse)
def update_profile(body: ProfileUpdate, request: Request, user: User = Depends(get_current_user),
                   db: Session = Depends(get_db)):
    account_service.update_profile(db, request, user, body)
    return me_response(db, user, me_scope(db, user, named_tenant_id(request)))


@router.put("/auth/organisations/{tenant_id}/extension", response_model=MeResponse)
def update_my_extension(tenant_id: int, body: ExtensionUpdate, request: Request,
                        user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    """Your own phone in one of your organisations ("My extension in Harbourline"), which Take call rings. An
    organisation you can't use answers 404."""
    membership = next((m for m in usable_memberships(db, user) if m.tenant_id == tenant_id), None)
    if membership is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, ORG_NOT_FOUND)
    if body.extension != membership.extension:
        audit_service.record(db, "user.extension_changed", tenant_id=tenant_id, actor=user,
                             actor_role=roles.spec_of(db, membership).label, request=request, target_type="user",
                             target_id=user.id, details={"email": user.email, "from": membership.extension,
                                                         "to": body.extension})
        membership.extension = body.extension
        membership.updated_at = utcnow()
        db.commit()
    return me_response(db, user, me_scope(db, user, tenant_id))


@router.post("/auth/email/request", response_model=EmailChangeStarted)
@limiter.limit(LOGIN_LIMIT)
def request_email_change(request: Request, body: EmailChangeRequest, response: Response,
                         user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    account_service.require_current_password(db, request, user, body.current_password, "auth.email_change_failed")
    return EmailChangeStarted(status=account_service.request_email_change(db, request, response, user, body.new_email))


@router.post("/auth/email/confirm", response_model=MeResponse)
@limiter.limit(CODE_LIMIT)
def confirm_email_change(request: Request, body: CodeOnly, response: Response, background: BackgroundTasks,
                         user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    old_email = account_service.confirm_email_change(db, request, response, user, body.code)
    security_mail.notify(db, background, old_email, security_mail.email_changed(user.email))
    return me_response(db, user, me_scope(db, user, named_tenant_id(request)))


# ------------------------------------------------------------------ password

@router.post("/auth/password")
@limiter.limit(LOGIN_LIMIT)
def change_password(request: Request, body: ChangePasswordRequest, response: Response, background: BackgroundTasks,
                    user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    """Change your own password. Needs the current one, so a borrowed session can't take the account over."""
    account_service.require_current_password(db, request, user, body.current_password, "auth.password_change_failed")
    require_strong_password(db, body.new_password, "new_password")
    user.hashed_password = hash_password(body.new_password)
    user.needs_password = False  # chosen now, even by someone whose invite is still out
    verification_codes.discard(db, user, verification_codes.PASSWORD_RESET)  # a code already emailed is moot now
    sign_in.renew_this_device(db, request, response, user)
    audit_service.record(db, "auth.password_changed", tenant_id=None, actor=user, request=request, target_type="user",
                         target_id=user.id)
    db.commit()
    security_mail.notify(db, background, user.email, security_mail.PASSWORD_CHANGED)
    return {"message": "Password changed. Other devices have been signed out."}


@router.get("/auth/password-rules")
def password_rules(user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    """The current rules, so password forms can show them before anything is submitted."""
    policy = get_policy(db)
    return {"min_length": policy.password_min_length, "require_mix": policy.password_require_mix}


# ------------------------------------------------------------------ two-step sign-in

def _status(db: Session, user: User) -> TwoStepStatusOut:
    state = two_step.status(db, user)
    return TwoStepStatusOut(enabled=state.enabled, enrolled_at=state.enrolled_at,
                            recovery_codes_remaining=state.recovery_codes_remaining,
                            required=requires_two_step(db, get_policy(db), user))


def _wrong_code(db: Session, request: Request, user: User, method: str,
                message: str = two_step.WRONG_CODE) -> HTTPException:
    """Counts toward the account lockout, like a wrong code at sign-in. Committed before the caller raises."""
    audit_service.record(db, "auth.two_step_failed", tenant_id=None, actor=user, request=request, outcome="failure",
                         subject=user.email, details={"method": method})
    db.commit()
    return field_error("code", message)


def _check_second_step(db: Session, request: Request, user: User, body: ConfirmedChange) -> None:
    """Password and a current code."""
    account_service.require_current_password(db, request, user, body.current_password, "auth.two_step_change_failed")
    sign_in.refuse_if_locked(db, request, user.email, user)
    if not two_step.verify(db, user, body.method, body.code):
        raise _wrong_code(db, request, user, body.method)


@router.get("/auth/two-step", response_model=TwoStepStatusOut)
def two_step_status(user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    return _status(db, user)


@router.post("/auth/two-step/setup", response_model=TwoStepSetupOut)
@limiter.limit(LOGIN_LIMIT)
def start_two_step_setup(request: Request, body: PasswordOnly, response: Response,
                         user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    """A secret for the authenticator app. Nothing changes until a code from the app confirms it."""
    account_service.require_current_password(db, request, user, body.current_password, "auth.two_step_change_failed")
    try:
        secret, uri = two_step.begin_enrolment(db, user)
    except two_step.AlreadyEnrolled:
        raise HTTPException(status.HTTP_409_CONFLICT, "Two-step sign-in is already on.") from None
    db.commit()
    response.headers.update(sign_in.NO_STORE)
    return TwoStepSetupOut(secret=secret, otpauth_uri=uri)


@router.post("/auth/two-step/enable", response_model=RecoveryCodesOut)
@limiter.limit(CODE_LIMIT)
def enable_two_step(request: Request, body: CodeOnly, response: Response, background: BackgroundTasks,
                    user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    sign_in.refuse_if_locked(db, request, user.email, user)
    codes = two_step.confirm_enrolment(db, user, body.code)
    if codes is None:
        raise _wrong_code(db, request, user, two_step.TOTP, f"{two_step.WRONG_CODE} Check the app and try again.")
    audit_service.record(db, "auth.two_step_enabled", tenant_id=None, actor=user, request=request, target_type="user",
                         target_id=user.id)
    sign_in.renew_this_device(db, request, response, user)
    db.commit()
    security_mail.notify(db, background, user.email, security_mail.TWO_STEP_ON)
    response.headers.update(sign_in.NO_STORE)
    return RecoveryCodesOut(recovery_codes=codes)


@router.post("/auth/two-step/disable", response_model=TwoStepStatusOut)
@limiter.limit(LOGIN_LIMIT)
def disable_two_step(request: Request, body: ConfirmedChange, response: Response, background: BackgroundTasks,
                     user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    if requires_two_step(db, get_policy(db), user):
        raise HTTPException(status.HTTP_403_FORBIDDEN, "Two-step sign-in is required for your role, so it can't be turned off.")
    if not two_step.is_enrolled(db, user):
        return _status(db, user)
    _check_second_step(db, request, user, body)
    two_step.disable(db, user)
    audit_service.record(db, "auth.two_step_disabled", tenant_id=None, actor=user, request=request, target_type="user",
                         target_id=user.id)
    sign_in.renew_this_device(db, request, response, user)
    db.commit()
    security_mail.notify(db, background, user.email, security_mail.TWO_STEP_OFF)
    return _status(db, user)


@router.post("/auth/two-step/recovery-codes", response_model=RecoveryCodesOut)
@limiter.limit(LOGIN_LIMIT)
def new_recovery_codes(request: Request, body: ConfirmedChange, response: Response, background: BackgroundTasks,
                       user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    if not two_step.is_enrolled(db, user):
        raise HTTPException(status.HTTP_409_CONFLICT, "Turn on two-step sign-in first.")
    _check_second_step(db, request, user, body)
    codes = recovery_codes.generate(db, user)
    audit_service.record(db, "auth.recovery_codes_regenerated", tenant_id=None, actor=user, request=request,
                         target_type="user",
                         target_id=user.id)
    db.commit()
    security_mail.notify(db, background, user.email, security_mail.NEW_RECOVERY_CODES)
    response.headers.update(sign_in.NO_STORE)
    return RecoveryCodesOut(recovery_codes=codes)


# ------------------------------------------------------------------ report emails

@router.get("/auth/report-emails", response_model=list[ReportEmailOut])
def report_emails(user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    """The scheduled reports emailed to you, in every organisation you belong to."""
    return schedules.my_report_emails(db, user)


@router.delete("/auth/report-emails/{recipient_id}", status_code=status.HTTP_204_NO_CONTENT)
def stop_report_email(recipient_id: int, request: Request, user: User = Depends(get_current_user),
                      db: Session = Depends(get_db)):
    schedules.unsubscribe(db, user, recipient_id, request)


# ------------------------------------------------------------------ devices

@router.get("/auth/sessions", response_model=list[SessionOut])
def list_sessions(current: tuple[User, UserSession] = Depends(get_current_session), db: Session = Depends(get_db)):
    user, this = current
    sessions = db.scalars(select(UserSession).where(UserSession.user_id == user.id, UserSession.expires_at >= utcnow())
                          .order_by(UserSession.last_used_at.desc()))
    return [SessionOut(id=public_id(s.id), created_at=s.created_at, last_used_at=s.last_used_at, current=s.id == this.id,
                       device=s.device_label, ip=s.ip) for s in sessions]


@router.delete("/auth/sessions/{session_id}")
def sign_out_device(session_id: str, request: Request,
                    current: tuple[User, UserSession] = Depends(get_current_session), db: Session = Depends(get_db)):
    """Sign out one of your devices, by the id the device list shows."""
    user, this = current
    match = next((s for s in db.scalars(select(UserSession).where(UserSession.user_id == user.id))
                  if public_id(s.id) == session_id), None)
    if match is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "That device isn't signed in.")
    if match.id == this.id:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "That's this browser. Use Sign out instead.")
    audit_service.record(db, "auth.session_revoked", tenant_id=None, actor=user, request=request,
                         details={"device": match.device_label})
    db.delete(match)
    db.commit()
    return {"ended": 1}


@router.post("/auth/sessions/revoke-others")
def revoke_other_sessions(request: Request, current: tuple[User, UserSession] = Depends(get_current_session),
                          db: Session = Depends(get_db)):
    user, this = current
    ended = db.execute(delete(UserSession).where(UserSession.user_id == user.id, UserSession.id != this.id)).rowcount
    audit_service.record(db, "auth.sessions_revoked", tenant_id=None, actor=user, request=request,
                         details={"ended": ended})
    db.commit()
    return {"ended": ended}


# ------------------------------------------------------------------ activity

@router.get("/auth/activity", response_model=list[ActivityOut])
def recent_activity(limit: int = 20, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    return [ActivityOut(id=e.id, at=e.created_at, action=e.action, outcome=e.outcome, summary=activity.summary(e),
                        ip=e.ip, device=activity.device(e)) for e in activity.feed(db, user, limit)]
