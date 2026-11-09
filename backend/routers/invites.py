"""Invites: an admin adds someone by email, and they choose their own password from an emailed link.

The link works once and lasts 72 hours. Its token sits after "#", so it never reaches server logs, and only a
keyed digest of it is stored (verification_codes). Accepting follows the password-reset rules: the
strong-password check, every session revoked, audited. Then the person signs in as usual, two-step rules
included. Adding and resending are in routers/users.py, under the same role and organisation rules as
setting a password.
"""
import secrets

from fastapi import (
    APIRouter,
    BackgroundTasks,
    Depends,
    HTTPException,
    Request,
    Response,
    status,
)
from sqlalchemy import Engine, delete
from sqlalchemy.orm import Session

from backend.database import utcnow
from backend.dependencies import get_db
from backend.middleware.rate_limit import CODE_LIMIT, limiter
from backend.models import User, VerificationCode
from backend.schemas.user import InviteAccept
from backend.services import (
    audit_service,
    security_mail,
    session_service,
    verification_codes,
)
from backend.services.auth_service import hash_password
from backend.services.email_service import resolve_smtp_config
from backend.services.memberships import (
    legacy_write,
    mirror_legacy_user,
    pending_membership,
)
from backend.services.public_links import public_url
from backend.services.security_policy import require_strong_password
from backend.services.verification_codes import INVITE, INVITE_TTL, CodeError

router = APIRouter(tags=["invites"])

SET_PASSWORD_PAGE = "/set-password"
UNAVAILABLE = ("Email invites aren't available: set up the email server and the public address, "
               "or set a password instead.")
ALREADY_SET = "This person has already set their password."
SWITCHED_OFF = "This person is switched off."
LINK_DEAD = "This link has expired or was already used."
WAIT = "Wait a minute before sending another invite."


def available(db: Session) -> bool:
    """An invite needs a way to send it and an address for its link."""
    return resolve_smtp_config(db) is not None and public_url(SET_PASSWORD_PAGE) is not None


def unusable_password() -> str:
    """A hash of a random secret nobody is told: until they choose a password, signing in fails like any wrong
    password (never an error)."""
    return hash_password(secrets.token_urlsafe(32))


def send(db: Session, background: BackgroundTasks, user: User) -> None:
    """A new link, replacing any earlier one, emailed after the response. Raises Cooldown within a minute of the
    last. The caller audits and commits (before the email goes). The link names the organisation it joins, and the
    person's membership shows the invite."""
    target = str(user.tenant_id) if user.tenant_id is not None else None  # an operator's: no organisation
    token = verification_codes.issue_link(db, user, INVITE, INVITE_TTL, target=target)
    user.invite_sent_at = utcnow()
    user.invite_failed = False
    mirror_legacy_user(db, user)
    background.add_task(deliver, db.get_bind(), token)


def deliver(db_engine: Engine, token: str) -> None:
    """Background: email the link. If it can't be sent, the link is dropped (nobody has it), the person shows as
    "failed" and it's audited, so the admin can send it again straight away."""
    with Session(db_engine) as db:
        try:
            user, row = verification_codes.verify_link(db, token, INVITE)
        except CodeError:
            return  # cancelled or replaced before it went out
        config, base = resolve_smtp_config(db), public_url(SET_PASSWORD_PAGE)
        organisation = user.tenant.name if user.tenant is not None else None
        if config is not None and base is not None and security_mail.send_invite(
                config, user.email, f"{base}#token={token}", organisation):
            return
        # Only this link: if it was cancelled or replaced while sending, that change decides how they show.
        if not db.execute(delete(VerificationCode).where(VerificationCode.id == row.id)).rowcount:
            return
        with legacy_write(db, user):  # their membership shows it failed too
            user.invite_failed = True
        audit_service.record(db, "user.invite_failed", tenant_id=user.tenant_id, outcome="failure",
                             target_type="user", target_id=user.id, details={"email": user.email})
        db.commit()


def _still_wanted(db: Session, user: User, target: str | None) -> bool:
    """Whether the invite a link was issued for can still be accepted. For a member: their membership in the
    organisation the link names is waiting, and it, the organisation and the account are on (not sign_in's check,
    which refuses anyone whose only membership is the one waiting). An operator's link names no organisation: their
    account must be on."""
    if user.is_super_admin:
        return user.is_active
    return pending_membership(db, user, target) is not None


@router.post("/auth/invite/accept", status_code=status.HTTP_204_NO_CONTENT)
@limiter.limit(CODE_LIMIT)
def accept_invite(request: Request, body: InviteAccept, db: Session = Depends(get_db)):
    """Public: the Set your password page. Every unusable link gets the same answer, and never sets a password."""
    try:
        user, row = verification_codes.verify_link(db, body.token, INVITE)
    except CodeError:
        db.commit()  # an expired link's row is deleted for good
        raise HTTPException(status.HTTP_400_BAD_REQUEST, LINK_DEAD) from None
    if not _still_wanted(db, user, row.target):
        raise HTTPException(status.HTTP_400_BAD_REQUEST, LINK_DEAD)
    # A weak password is refused before the link is spent, so it can be tried again with a better one.
    require_strong_password(db, body.password, "password")
    hashed = hash_password(body.password)  # slow: done before the spend, which takes the database's write lock
    # Spent first, in one statement: of two requests that found the link live at the same moment, one wins.
    if not verification_codes.spend(db, row):
        db.rollback()
        raise HTTPException(status.HTTP_400_BAD_REQUEST, LINK_DEAD)
    user.hashed_password = hashed
    session_service.revoke_all_sessions(db, user)
    with legacy_write(db, user):  # the membership is accepted with the account
        user.invite_sent_at = None
        user.invite_failed = False
        user.needs_password = False
    audit_service.record(db, "user.invite_accepted", tenant_id=user.tenant_id, actor=user, request=request,
                         target_type="user",
                         target_id=user.id, details={"email": user.email})
    db.commit()
    return Response(status_code=status.HTTP_204_NO_CONTENT)
