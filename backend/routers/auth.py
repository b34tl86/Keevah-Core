"""Signing in and out: password, then the second step when there is one; refresh; who am I.

Everything you change about your own account once signed in lives in routers/account.py.
"""
from typing import Annotated

from fastapi import (
    APIRouter,
    BackgroundTasks,
    Depends,
    HTTPException,
    Request,
    Response,
    status,
)
from fastapi.responses import JSONResponse
from sqlalchemy import select
from sqlalchemy.orm import Session

from backend.dependencies import (
    ACCESS_COOKIE,
    REFRESH_COOKIE,
    authenticate_token,
    get_current_user,
    get_db,
)
from backend.middleware.rate_limit import (
    CODE_LIMIT,
    LOGIN_LIMIT,
    REFRESH_LIMIT,
    limiter,
)
from backend.models import LoginChallenge, User, UserRole
from backend.config import settings
from backend.routers import invites
from backend.schemas.account import CodeOnly, SecondStep, TwoStepSetupOut
from backend.schemas.common import Blankable
from backend.permissions import legacy_role as legacy
from backend.schemas.auth import ActiveOrganisation, LoginRequest, MembershipSummary, MeResponse
from backend.services import (
    audit_service,
    brand_logos,
    login_challenge,
    recovery_codes,
    roles,
    security_mail,
    session_service,
    sign_in,
    two_step,
)
from backend.services.auth_service import burn_password_check, verify_password
from backend.services.bootstrap import needs_first_admin
from backend.services.email_service import resolve_smtp_config
from backend.services.scope import APPOINTMENT_CAPS, OrgScope, me_scope, usable_memberships
from backend.services.security_policy import get_policy, requires_two_step

router = APIRouter()

INVALID_LOGIN = "Invalid email or password"
CHALLENGE_GONE = "Your sign-in timed out. Enter your password again."
TOO_MANY_CODES = "Too many wrong codes. Enter your password again."
NOW_REQUIRED = "Two-step sign-in is now required. Sign in again to set it up."


def _login_failed(db: Session, request: Request, email: str, user: User | None, reason: str) -> HTTPException:
    audit_service.record(db, "auth.login_failed", tenant_id=None, request=request, outcome="failure", subject=email,
                         details={"reason": reason, "device": sign_in.device_label(request)})
    db.commit()
    return HTTPException(status.HTTP_401_UNAUTHORIZED, INVALID_LOGIN)


@router.post("/auth/login")
@limiter.limit(LOGIN_LIMIT)
def login(request: Request, body: LoginRequest, response: Response, db: Session = Depends(get_db)):
    email = body.email.strip().lower()
    user = db.scalar(select(User).where(User.email == email))
    sign_in.refuse_if_locked(db, request, email, user)
    if user is None:
        burn_password_check(body.password)
        raise _login_failed(db, request, email, None, "unknown_account")
    if not verify_password(body.password, user.hashed_password):
        raise _login_failed(db, request, email, user, "wrong_password")
    if reason := sign_in.blocked_reason(db, user):
        raise _login_failed(db, request, email, user, reason)

    step = sign_in.next_step(db, user)
    if step == sign_in.DONE:
        sign_in.complete_sign_in(db, request, response, user)
        return {"status": "signed_in", "message": "Login successful", "redirect": "/"}
    # The password was right, but no session yet: the browser only gets a challenge for the second step.
    sign_in.set_challenge_cookie(response, login_challenge.issue(db, user, step))
    db.commit()
    if step == sign_in.VERIFY:
        return {"status": "two_step_required", "methods": list(two_step.METHODS)}
    return {"status": "two_step_setup_required"}


def _challenge(request: Request, db: Session, purpose: str) -> LoginChallenge:
    """The sign-in waiting for this browser's second step, still allowed to finish."""
    challenge = login_challenge.load(db, request.cookies.get(login_challenge.COOKIE), purpose)
    if challenge is None:
        raise HTTPException(status.HTTP_410_GONE, CHALLENGE_GONE)
    user = challenge.user
    if sign_in.blocked_reason(db, user) is not None:  # switched off (or left no usable organisation) meanwhile
        login_challenge.resolve(db, challenge)
        db.commit()
        raise HTTPException(status.HTTP_410_GONE, CHALLENGE_GONE)
    sign_in.refuse_if_locked(db, request, user.email, user)
    return challenge


def _enrol_challenge(request: Request, db: Session) -> LoginChallenge:
    """A set-up challenge is only for someone without two-step sign-in: if it was turned on meanwhile (from My
    account, say), this sign-in must start again and use a code, never replace the authenticator."""
    challenge = _challenge(request, db, login_challenge.ENROL)
    if two_step.is_enrolled(db, challenge.user):
        login_challenge.resolve(db, challenge)
        db.commit()
        raise HTTPException(status.HTTP_410_GONE, CHALLENGE_GONE)
    return challenge


def _wrong_code(db: Session, request: Request, challenge: LoginChallenge, method: str) -> HTTPException:
    """Counts toward the account lockout and the challenge's own five tries. Committed before raising."""
    user = challenge.user
    audit_service.record(db, "auth.two_step_failed", tenant_id=None, request=request, outcome="failure",
                         subject=user.email,
                         details={"method": method, "device": sign_in.device_label(request)})
    exhausted = login_challenge.fail(db, challenge)
    db.commit()
    if exhausted:
        return HTTPException(status.HTTP_410_GONE, TOO_MANY_CODES)
    return HTTPException(status.HTTP_401_UNAUTHORIZED, two_step.WRONG_CODE)


@router.post("/auth/login/verify")
@limiter.limit(CODE_LIMIT)
def verify_second_step(request: Request, body: SecondStep, response: Response, db: Session = Depends(get_db)):
    challenge = _challenge(request, db, login_challenge.VERIFY)
    user = challenge.user
    if not two_step.verify(db, user, body.method, body.code):
        raise _wrong_code(db, request, challenge, body.method)
    login_challenge.resolve(db, challenge)
    remaining = None
    if body.method == two_step.RECOVERY_CODE:
        remaining = recovery_codes.remaining(db, user)
        audit_service.record(db, "auth.recovery_code_used", tenant_id=None, actor=user, request=request,
                             subject=user.email,
                             details={"codes_left": remaining})
    sign_in.clear_challenge_cookie(response)
    sign_in.complete_sign_in(db, request, response, user, method=body.method)
    return {"status": "signed_in", "redirect": "/", "recovery_codes_remaining": remaining}


@router.post("/auth/login/enrol/start", response_model=TwoStepSetupOut)
@limiter.limit(CODE_LIMIT)
def start_required_setup(request: Request, response: Response, db: Session = Depends(get_db)):
    """Two-step sign-in is required and not set up: a secret for the authenticator app, before any session."""
    challenge = _enrol_challenge(request, db)
    secret, uri = two_step.begin_enrolment(db, challenge.user)
    db.commit()
    response.headers.update(sign_in.NO_STORE)
    return TwoStepSetupOut(secret=secret, otpauth_uri=uri)


@router.post("/auth/login/enrol/confirm")
@limiter.limit(CODE_LIMIT)
def confirm_required_setup(request: Request, body: CodeOnly, response: Response, background: BackgroundTasks,
                           db: Session = Depends(get_db)):
    challenge = _enrol_challenge(request, db)
    user = challenge.user
    codes = two_step.confirm_enrolment(db, user, body.code)
    if codes is None:
        raise _wrong_code(db, request, challenge, two_step.TOTP)
    login_challenge.resolve(db, challenge)
    audit_service.record(db, "auth.two_step_enabled", tenant_id=None, actor=user, request=request, target_type="user",
                         target_id=user.id)
    sign_in.clear_challenge_cookie(response)
    sign_in.complete_sign_in(db, request, response, user, method="setup")
    security_mail.notify(db, background, user.email, security_mail.TWO_STEP_ON)
    response.headers.update(sign_in.NO_STORE)
    return {"status": "signed_in", "redirect": "/", "recovery_codes": codes}


@router.post("/auth/refresh")
@limiter.limit(REFRESH_LIMIT)
def refresh(request: Request, response: Response, db: Session = Depends(get_db)):
    user, session, payload = authenticate_token(db, request.cookies.get(REFRESH_COOKIE), token_type="refresh")
    check = session_service.check_refresh(session, payload.get("jti"))
    if check is session_service.RefreshCheck.replay:
        # An old refresh token from this family was replayed: assume theft, end this device's session.
        return _end_session(db, session, "Session expired")
    if requires_two_step(db, get_policy(db), user) and not two_step.is_enrolled(db, user):
        # The policy now requires two-step sign-in: sign in again and set it up.
        return _end_session(db, session, NOW_REQUIRED)
    if check is session_service.RefreshCheck.current:
        session_service.rotate(session)
    # RefreshCheck.grace: a concurrent request already rotated; hand back the current token unchanged.
    sign_in.set_session_cookies(response, user, session, db)
    db.commit()
    return {"message": "Session refreshed"}


def _end_session(db: Session, session, detail: str) -> JSONResponse:
    session_service.end_session(db, session)
    db.commit()
    ended = JSONResponse({"detail": detail}, status_code=status.HTTP_401_UNAUTHORIZED)
    sign_in.clear_session_cookies(ended)
    return ended


@router.post("/auth/logout")
def logout(request: Request, response: Response, db: Session = Depends(get_db)):
    """Ends this device's session only."""
    for cookie, token_type in ((ACCESS_COOKIE, "access"), (REFRESH_COOKIE, "refresh")):
        try:
            user, session, _payload = authenticate_token(db, request.cookies.get(cookie), token_type=token_type)
        except HTTPException:
            continue
        session_service.end_session(db, session)
        audit_service.record(db, "auth.logout", tenant_id=None, actor=user, request=request)
        db.commit()
        break
    sign_in.clear_session_cookies(response)
    return {"message": "Logged out"}


@router.get("/auth/options")
def sign_in_options(db: Session = Depends(get_db)):
    """Public: what the sign-in page can offer. Password reset needs an email server to send the code. Invites
    (offered in the user dialog) also need the public address for their link. first_run: nobody can sign in yet,
    so the sign-in page sends people to the Welcome page, which asks for the setup code when one is set."""
    first_run = needs_first_admin(db)
    return {"password_reset": resolve_smtp_config(db) is not None, "invites": invites.available(db),
            "first_run": first_run, "setup_code_required": first_run and bool(settings.setup_code.strip())}


def _summary(db: Session, m) -> MembershipSummary:
    role = roles.role_of(db, m)
    return MembershipSummary(tenant_id=m.tenant_id, tenant_name=m.tenant.name, role=roles.public_key(role),
                             role_name=role.name, time_zone=m.tenant.time_zone or "UTC", extension=m.extension)


def reported_caps(scope: OrgScope) -> frozenset:
    """What the dashboard is told: a member loses both appointment caps while the organisation has Appointments off.
    An operator keeps them; the dashboard reads appointments_enabled for them. scope.caps itself stays whole."""
    if scope.role is not None and scope.tenant is not None and not scope.tenant.appointments_enabled:
        return scope.caps - APPOINTMENT_CAPS
    return scope.caps


def me_response(db: Session, user: User, scope: OrgScope | None) -> MeResponse:
    """Who the person is, the organisations they can use, and the one in use (`scope`, from me_scope) with what
    they may do there. Names come from here, not /api/tenants, which Staff can't read."""
    tenant = scope.tenant if scope is not None else None
    usable = usable_memberships(db, user)
    here = next((m for m in usable if scope is not None and m.id == scope.membership_id), None)
    here_role = roles.role_of(db, here) if here is not None else None
    active = None if tenant is None else ActiveOrganisation(
        tenant_id=tenant.id, tenant_name=tenant.name, time_zone=tenant.time_zone or "UTC",
        role=roles.public_key(here_role) if here_role else None, role_name=here_role.name if here_role else None,
        extension=here.extension if here is not None else None,
        capabilities=sorted(c.value for c in reported_caps(scope)),
        departments=None if scope.departments is None else sorted(scope.departments),
        appointments_enabled=tenant.appointments_enabled, branding=brand_logos.public(db, tenant))
    if user.is_super_admin:
        legacy_role = UserRole.super_admin.value
    else:
        legacy_role = legacy(scope.role) if scope is not None and scope.role is not None else user.role.value
    return MeResponse(
        id=user.id, email=user.email, full_name=user.full_name, phone=user.phone,
        is_super_admin=user.is_super_admin,
        memberships=[_summary(db, m) for m in usable],
        active=active,
        time_zone=active.time_zone if active is not None else (user.time_zone or "UTC"),
        own_time_zone=user.time_zone if user.is_super_admin else None,
        role=legacy_role,
        tenant_id=active.tenant_id if active is not None else None,
        tenant_name=active.tenant_name if active is not None else None,
    )


@router.get("/auth/me", response_model=MeResponse)
def me(tenant_id: Annotated[int | None, Blankable] = None, user: User = Depends(get_current_user),
       db: Session = Depends(get_db)):
    """?tenant_id= names the organisation in use; one the person can't use falls back to their first, by name."""
    return me_response(db, user, me_scope(db, user, tenant_id))
