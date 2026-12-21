"""A call's email history for the dashboard, from the per-recipient audit lines (#71).

Anyone who can see the call sees who each email was for, what kind it was and how it went. The address and the
reason are for people who can read the audit log, because colleagues' addresses aren't everyone's business. Whether
the address is still the recipient's is worked out here, when read, from what is saved today."""
from sqlalchemy import select
from sqlalchemy.orm import Session

from backend.models import AuditEvent, CallLog, Tenant, User
from backend.permissions import Cap
from backend.services import deliveries, transfer_notes
from backend.services.scope import OrgScope

_ACTIONS = tuple(deliveries.ACTIONS.values())


def _current_addresses(db: Session, tenant: Tenant | None, intended: dict | None) -> set[str] | None:
    """The address(es) the recipient has now, lower-cased; None when we can't tell who it was."""
    if not isinstance(intended, dict) or tenant is None:
        return None
    kind, name = intended.get("type"), intended.get("name")
    if kind == "org":
        return {tenant.notification_email.strip().lower()} if tenant.notification_email else set()
    if kind == "member":
        user = db.get(User, intended.get("id")) if isinstance(intended.get("id"), int) else None
        return {user.email.lower()} if user else set()
    if kind == "staff":
        person = transfer_notes.find_person(tenant, name)
        email = person.get("email") if person else None
        return {email.strip().lower()} if isinstance(email, str) and email.strip() else set()
    if kind == "department":
        said = transfer_notes.person_key(str(name).replace("_", " "))
        found = {p["email"].strip().lower() for p in transfer_notes._people(tenant)
                 if transfer_notes.person_key(str(p.get("department") or "").replace("_", " ")) == said
                 and isinstance(p.get("email"), str) and p["email"].strip()
                 and transfer_notes.mode(p.get("send_notes")) != "never"}
        for department in (tenant.department_options or {}):
            if transfer_notes.person_key(str(department).replace("_", " ")) == said:
                legacy = transfer_notes.legacy(tenant, department)
                if legacy:
                    found.add(legacy[0].lower())
        return found
    return None


def lines(db: Session, scope: OrgScope, call: CallLog) -> list[dict]:
    """The call's email lines, newest first."""
    tenant = db.get(Tenant, call.tenant_id)
    sees_addresses = scope.can(Cap.AUDIT_VIEW)
    events = db.scalars(select(AuditEvent).where(
        AuditEvent.tenant_id == call.tenant_id, AuditEvent.target_type == "call_log",
        AuditEvent.target_id == str(call.id), AuditEvent.action.in_(_ACTIONS))
        .order_by(AuditEvent.id.desc())).all()
    out = []
    for event in events:
        details = event.details or {}
        to, intended = details.get("to"), details.get("intended")
        current = _current_addresses(db, tenant, intended)
        item = {"at": event.created_at, "kind": details.get("kind"), "result": details.get("result"),
                "intended": intended if isinstance(intended, dict) else None, "by": event.actor_email,
                "changed": bool(to) and current is not None and str(to).lower() not in current}
        if sees_addresses:
            item["to"] = to
            if details.get("reason"):
                item["reason"] = details["reason"]
        out.append(item)
    return out
