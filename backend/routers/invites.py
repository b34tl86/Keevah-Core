"""Invites: someone is added to an organisation by email, and joins from an emailed link.

The invite is the pending membership (role, switches and departments chosen when it was sent). Its link names the
organisation (verification_codes target), so a person can hold one live link per organisation. A new account
chooses its password on the accept page; an existing account just joins, keeping its password.

The link works once and lasts 72 hours. Its token sits after "#", so it never reaches server logs, and only a keyed
digest of it is stored (verification_codes). Accepting a new account's link follows the password-reset rules: the
strong-password check, every session revoked, audited. Then the person signs in as usual, two-step rules included.
Adding and resending are the members routes' (routers/members.py).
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
from sqlalchemy import Engine, delete, select
from sqlalchemy.orm import Session

from backend.database import utcnow
from backend.dependencies import get_db
from backend.middleware.rate_limit import CODE_LIMIT, limiter
from backend.models import Membership, Tenant, VerificationCode
from backend.schemas.member import InvitePreviewOut
from backend.schemas.user import InviteAccept, InviteToken
from backend.services import audit_service, memberships, security_mail, signin_page, verification_codes
from backend.services.auth_service import hash_password
from backend.services.email_service import resolve_smtp_config
from backend.services.public_links import public_url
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


def send(db: Session, background: BackgroundTasks, membership: Membership) -> None:
    """A new link for this membership's organisation, replacing that organisation's earlier one (the person's other
    invites stay), emailed after the response. Raises Cooldown within a minute of the last for this organisation.
    The caller audits and commits (before the email goes)."""
    token = verification_codes.issue_link(db, membership.user, INVITE, INVITE_TTL, target=str(membership.tenant_id))
    membership.invite_sent_at, membership.invite_failed = utcnow(), False
    background.add_task(deliver, db.get_bind(), token)


def _page_for(tenant: Tenant | None) -> str:
    """The set-password page the link opens: the organisation's own branded one while it is active with branding
    allowed (it falls back to plain if nothing is set), else Keevah's."""
    short = signin_page.short_name(tenant.subdomain or "") if tenant is not None else None
    if tenant is not None and tenant.is_active and tenant.branding_allowed and short is not None:
        return f"/o/{short}{SET_PASSWORD_PAGE}"
    return SET_PASSWORD_PAGE


def deliver(db_engine: Engine, token: str) -> None:
    """Background: email the link, naming the organisation it joins. Someone who already has an account is told
    they've been added. If it can't be sent, the link is dropped (nobody has it), that membership shows "failed" and
    it's audited in that organisation, so it can be sent again straight away."""
    with Session(db_engine) as db:
        try:
            user, row = verification_codes.verify_link(db, token, INVITE)
        except CodeError:
            return  # cancelled or replaced before it went out
        tenant = db.get(Tenant, int(row.target)) if (row.target or "").isdecimal() else None
        config, base = resolve_smtp_config(db), public_url(_page_for(tenant))
        if config is not None and base is not None and security_mail.send_invite(
                config, user.email, f"{base}#token={token}", tenant.name if tenant else None,
                joining=not user.needs_password):
            return
        # Only this link: if it was cancelled or replaced while sending, that change decides how they show.
        if not db.execute(delete(VerificationCode).where(VerificationCode.id == row.id)).rowcount:
            return
        membership = None if tenant is None else db.scalar(
            select(Membership).where(Membership.user_id == user.id, Membership.tenant_id == tenant.id))
        if membership is not None:
            membership.invite_failed = True
        audit_service.record(db, "user.invite_failed", tenant_id=tenant.id if tenant else None, outcome="failure",
                             target_type="user", target_id=user.id, details={"email": user.email})
        db.commit()


@router.post("/auth/invite/preview", response_model=InvitePreviewOut)
@limiter.limit(CODE_LIMIT)
def preview_invite(request: Request, body: InviteToken, db: Session = Depends(get_db)):
    """Public: what the accept page shows first, the organisation and the invited address, and whether a password is
    needed. Never spends the link. Every unusable link gets the same answer."""
    try:
        user, row = verification_codes.verify_link(db, body.token, INVITE)
    except CodeError:
        db.commit()  # an expired link's row is deleted for good
        raise HTTPException(status.HTTP_400_BAD_REQUEST, LINK_DEAD) from None
    if user.is_super_admin and row.target is None and user.is_active:  # an operator's link from before memberships
        return InvitePreviewOut(organisation="Keevah", email=user.email, needs_password=True)
    membership = memberships.pending_membership(db, user, row.target)
    if membership is None:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, LINK_DEAD)
    return InvitePreviewOut(organisation=membership.tenant.name, email=user.email, needs_password=user.needs_password)


@router.post("/auth/invite/accept", status_code=status.HTTP_204_NO_CONTENT)
@limiter.limit(CODE_LIMIT)
def accept_invite(request: Request, body: InviteAccept, db: Session = Depends(get_db)):
    """Public: the accept page. Joins the invited account only, whoever is signed in on this browser."""
    memberships.accept_invite(db, body.token, body.password, request)
    return Response(status_code=status.HTTP_204_NO_CONTENT)
