"""One audit line for every email about a call, per recipient, whether it was sent, failed or wasn't sent (#71).

A line says what kind of email it was, the address it went to, who that address was meant for (the organisation, a
colleague, a staff-directory person or a department: never the caller), which parts of the call it held and the
result. It never holds message text, a subject, a caller's name or a caller's number, so erasing a caller leaves
nothing to blank here."""
import logging

from fastapi import Request
from sqlalchemy.orm import Session

from backend.models import Tenant, User
from backend.services import audit_service

log = logging.getLogger(__name__)

SENT, FAILED, NOT_SENT = "sent", "failed", "not_sent"
# failed keeps the action the System page and the board already count.
ACTIONS = {SENT: "call_logs.email_sent", FAILED: "call_logs.email_failed", NOT_SENT: "call_logs.email_not_sent"}
OUTCOMES = {SENT: "success", FAILED: "failure", NOT_SENT: "skipped"}


def org(tenant: Tenant) -> dict:
    """The organisation's own notification address."""
    return {"type": "org"}


def member(user: User) -> dict:
    """A colleague with a Keevah account, by the name they go by."""
    return {"type": "member", "id": user.id, "name": user.full_name or user.email.split("@")[0]}


def staff(name: str) -> dict:
    """A person on the staff directory, who has no account."""
    return {"type": "staff", "name": name}


def department(name: str) -> dict:
    """A department, for its notes address(es)."""
    return {"type": "department", "name": name}


def record(db: Session, tenant_id: int, call_log_id: int, *, kind: str, result: str, to: str | None,
           intended: dict | None, parts: list[str] | None = None, reason: str = "", actor: User | None = None,
           actor_role: str | None = None, request: Request | None = None, quiet: bool = False,
           extra: dict | None = None) -> None:
    """Writes the line and commits. A failure or a skip is also logged, without the address when quiet (a refused
    recipient's error can name it) and by call only when a department's notes. extra: further plain-text details
    (a department or person's name)."""
    extra = extra or {}
    if result != SENT:
        what = "not sent" if result == FAILED else "skipped"
        if "department" in extra:
            where = f" for the {extra['department']} department" if extra["department"] else ""
            log.error("Call notes for call %s%s %s; see the audit log", call_log_id, where, what)
        elif quiet:
            log.error("Call email for call %s %s; see the audit log", call_log_id, what)
        else:
            log.error("Call email for call %s to %s %s: %s", call_log_id, to, what, reason)
    details: dict = {"kind": kind, **({"to": to} if to else {}), **({"intended": intended} if intended else {}),
                     "parts": parts or [], "result": result, **extra}
    if reason:
        details["reason"] = reason[:300]
    audit_service.record(db, ACTIONS[result], tenant_id=tenant_id, actor=actor, actor_role=actor_role,
                         request=request, outcome=OUTCOMES[result], target_type="call_log", target_id=call_log_id,
                         details=details)
    db.commit()
