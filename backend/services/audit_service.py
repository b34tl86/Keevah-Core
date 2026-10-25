"""Record sign-ins and administrative actions in the append-only audit trail."""
from datetime import datetime, timedelta
from typing import Any

from fastapi import Request
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from backend.database import utcnow
from backend.models import AuditEvent, User

# Keys that look like they hold a credential are dropped from details, at any depth.
_SECRET_HINTS = ("password", "secret", "token", "key")
# Settings named like secrets that only describe the rules; changes to them must stay visible in the log.
_NOT_SECRETS = frozenset({"password_min_length", "password_require_mix"})
_UNSET: Any = object()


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
    db: Session, action: str, *, actor: User | None = None, request: Request | None = None,
    tenant_id: int | None = _UNSET, outcome: str = "success", subject: str | None = None,
    target_type: str | None = None, target_id: object = None, details: dict | None = None,
) -> AuditEvent:
    """Add an event to the session; the caller commits it with the change it describes.

    tenant_id defaults to the actor's organisation, which decides which admins can see the event.
    """
    if tenant_id is _UNSET:
        tenant_id = actor.tenant_id if actor is not None else None
    event = AuditEvent(
        action=action, outcome=outcome, actor_id=actor.id if actor else None,
        actor_email=actor.email if actor else None, tenant_id=tenant_id, subject=subject,
        target_type=target_type, target_id=None if target_id is None else str(target_id),
        ip=client_ip(request), details=_scrub(details or {}),
    )
    db.add(event)
    return event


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
