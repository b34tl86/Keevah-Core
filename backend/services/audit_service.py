"""Record sign-ins and administrative actions in the append-only audit trail."""
from datetime import datetime, timedelta
from typing import TYPE_CHECKING, Any

from fastapi import Request
from sqlalchemy import ColumnElement, and_, func, or_, select
from sqlalchemy.orm import Session

from backend.database import utcnow
from backend.models import AuditEvent, Membership, User

if TYPE_CHECKING:
    from backend.services.scope import OrgScope

# Keys that look like they hold a credential are dropped from details, at any depth.
_SECRET_HINTS = ("password", "secret", "token", "key")
# Settings named like secrets that only describe the rules; changes to them must stay visible in the log.
_NOT_SECRETS = frozenset({"password_min_length", "password_require_mix"})


def _scrub(value: Any) -> Any:
    if isinstance(value, dict):
        return {k: _scrub(v) for k, v in value.items()
                if k in _NOT_SECRETS or not any(h in str(k).lower() for h in _SECRET_HINTS)}
    if isinstance(value, list):
        return [_scrub(v) for v in value]
    return value


def client_ip(request: Request | None) -> str | None:
    return request.client.host if request is not None and request.client is not None else None


def record(
    db: Session, action: str, *, tenant_id: int | None, actor: User | None = None, actor_role: str | None = None,
    request: Request | None = None, outcome: str = "success", subject: str | None = None,
    target_type: str | None = None, target_id: object = None, details: dict | None = None,
) -> AuditEvent:
    """Add an event to the session; the caller commits it with the change it describes.

    tenant_id is always given: the organisation the line belongs to, which decides whose log shows it. Account
    events (sign-in, My account, password reset) pass None. actor_role is the actor's role at the time (owner,
    admin, manager, staff or super_admin); record_in fills it in from the scope.
    """
    event = AuditEvent(
        action=action, outcome=outcome, actor_id=actor.id if actor else None,
        actor_email=actor.email if actor else None, actor_role=actor_role, tenant_id=tenant_id, subject=subject,
        target_type=target_type, target_id=None if target_id is None else str(target_id),
        ip=client_ip(request), details=_scrub(details or {}),
    )
    db.add(event)
    return event


def record_in(db: Session, scope: "OrgScope", action: str, *, request: Request | None = None, **kw) -> AuditEvent:
    """An organisation action: the line takes its organisation, its actor and the actor's role from the scope."""
    return record(db, action, tenant_id=scope.tenant_id, actor=scope.user, actor_role=scope.actor_role,
                  request=request, **kw)


# Opening a call, and reading its transcript, is one line per person per call in this window.
VIEW_WINDOW = timedelta(minutes=5)


def done_lately(db: Session, *, action: str, actor_id: int, tenant_id: int, call_id: int, window: timedelta) -> bool:
    """Whether this person's action on this call is already in the audit log from the last few minutes, so a repeat
    (seeking in a recording, reopening a call) isn't a new line."""
    return db.scalar(select(AuditEvent.id).where(
        AuditEvent.action == action, AuditEvent.actor_id == actor_id, AuditEvent.tenant_id == tenant_id,
        AuditEvent.target_type == "call_log", AuditEvent.target_id == str(call_id),
        AuditEvent.created_at >= utcnow() - window).limit(1)) is not None


def org_view_clause(tenant_id: int) -> ColumnElement[bool]:
    """What an organisation's audit log shows: its own lines, plus the sign-in lines (auth.*, which carry no
    organisation) of anyone who is a member of it now. Operators are never members, so their account lines never
    show; a former member's drop out."""
    members = select(Membership.user_id).where(Membership.tenant_id == tenant_id)
    member_emails = select(User.email).where(User.id.in_(members))
    return or_(
        AuditEvent.tenant_id == tenant_id,
        and_(AuditEvent.tenant_id.is_(None), AuditEvent.action.startswith("auth.", autoescape=True),
             or_(AuditEvent.actor_id.in_(members), AuditEvent.subject.in_(member_emails))),
    )


# A wrong password and a wrong two-step code both count toward the account lockout.
FAILED_SIGN_IN_ACTIONS = ("auth.login_failed", "auth.two_step_failed")


def recent_login_failures(db: Session, email: str, window: timedelta) -> list[datetime]:
    """Failed sign-ins for this email within the window and since its last successful sign-in, oldest first.

    "auth.login" is only written once a sign-in is complete, so a right password followed by wrong codes
    never resets the count."""
    since = utcnow() - window
    last_success = db.scalar(select(func.max(AuditEvent.created_at)).where(
        AuditEvent.subject == email, AuditEvent.action == "auth.login", AuditEvent.created_at >= since))
    return list(db.scalars(
        select(AuditEvent.created_at)
        .where(AuditEvent.subject == email, AuditEvent.action.in_(FAILED_SIGN_IN_ACTIONS),
               AuditEvent.created_at >= max(since, last_success or since))
        .order_by(AuditEvent.created_at)
    ))
