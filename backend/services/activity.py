"""Recent activity on your own account, in plain words, from the audit trail.

Only the actions listed here are shown, and only ones about you: your own sign-ins and changes (by your id, or
by your email for attempts that had no signed-in user), and administrators' changes to your account.
Raw audit details never leave this module.
"""
from sqlalchemy import and_, or_, select
from sqlalchemy.orm import Session

from backend.models import AuditEvent, User

_YOURS = {
    "auth.login": "Signed in",
    "auth.login_failed": "Sign-in attempt with a wrong password",
    "auth.login_blocked": "Sign-in blocked after too many failed attempts",
    "auth.two_step_failed": "Wrong two-step code entered",
    "auth.logout": "Signed out",
    "auth.password_changed": "Password changed",
    "auth.password_change_failed": "Wrong current password entered",
    "auth.password_reset_requested": "Password reset code requested",
    "auth.password_reset_completed": "Password reset by email",
    "auth.profile_updated": "Profile updated",
    "auth.email_changed": "Email address changed",
    "auth.two_step_enabled": "Two-step sign-in turned on",
    "auth.two_step_disabled": "Two-step sign-in turned off",
    "auth.recovery_codes_regenerated": "New recovery codes created",
    "auth.recovery_code_used": "Signed in with a recovery code",
    "auth.session_revoked": "A device was signed out",
    "auth.sessions_revoked": "Other devices were signed out",
    "user.invite_accepted": "Password set from your invite",
    "call_logs.viewed": "You opened a call",
    "call_logs.transcript_viewed": "You read a call's transcript",
    "call_logs.email_sent": "You sent a call by email",  # only your own: a call's emails after it aren't yours
}
_BY_ADMIN = {
    "user.updated": "An administrator changed your details",
    "user.password_reset": "An administrator reset your password",
    "user.two_step_reset": "An administrator reset your two-step sign-in",
    "user.invited": "An administrator invited you",
    "user.invite_resent": "An administrator sent your invite again",
    "user.invite_failed": "Your invite email couldn't be sent",  # recorded by the server, not an administrator
}
MAX_LIMIT = 50


def summary(event: AuditEvent) -> str:
    return _YOURS.get(event.action) or _BY_ADMIN.get(event.action, event.action)


def feed(db: Session, user: User, limit: int = 20) -> list[AuditEvent]:
    # Attempts with no signed-in user are found by address, and administrators' changes by account id; both only from
    # when this account existed, so a reused address, or the id of a user removed with their organisation, never
    # shows a previous holder's history.
    since_yours = AuditEvent.created_at >= user.created_at
    by_address = and_(AuditEvent.subject == user.email, since_yours)
    about_you = or_(
        and_(AuditEvent.action.in_(_YOURS), or_(AuditEvent.actor_id == user.id, by_address)),
        and_(AuditEvent.action.in_(_BY_ADMIN), AuditEvent.target_type == "user", AuditEvent.target_id == str(user.id),
             or_(AuditEvent.actor_id.is_(None), AuditEvent.actor_id != user.id),  # None: the server command
             since_yours),
    )
    query = select(AuditEvent).where(about_you).order_by(AuditEvent.id.desc()).limit(min(max(limit, 1), MAX_LIMIT))
    return list(db.scalars(query))


def device(event: AuditEvent) -> str | None:
    value = (event.details or {}).get("device")
    return value if isinstance(value, str) else None
