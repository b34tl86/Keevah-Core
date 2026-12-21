"""A call's email history for the dashboard, from the per-recipient audit lines (#71).

Anyone who can see the call sees who each email was for, what kind it was and how it went. The address and the
reason are for people who can read the audit log, because colleagues' addresses aren't everyone's business. Whether
the address is still the recipient's is worked out here, when read, from what is saved today."""
from datetime import UTC

from sqlalchemy import select
from sqlalchemy.orm import Session

from backend.models import AuditEvent, CallLog, Tenant, User
from backend.permissions import Cap
from backend.services import deliveries, transfer_notes
from backend.services.scope import OrgScope

_ACTIONS = tuple(deliveries.ACTIONS.values())
_RESULTS = {action: result for result, action in deliveries.ACTIONS.items()}


def _intended(details: dict) -> dict | None:
    """Who it was for: as recorded, else worked out from the department or person older lines carry, else unknown."""
    intended = details.get("intended")
    if isinstance(intended, dict):
        return intended
    person, department = details.get("person"), details.get("department")
    if isinstance(person, str) and person:
        return deliveries.staff(person)
    if isinstance(department, str) and department:
        return deliveries.department(department)
    return None


def _name(event: AuditEvent, users: dict[int, User]) -> str | None:
    """Who pressed it, by the name they go by (as the share lines name members); None when Keevah sent it."""
    user = users.get(event.actor_id) if event.actor_id else None
    if user is not None:
        return user.full_name or user.email.split("@")[0]
    return event.actor_email.split("@")[0] if event.actor_email else None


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
    people = {u.id: u for u in db.scalars(select(User).where(User.id.in_({e.actor_id for e in events if e.actor_id})))}
    out = []
    for event in events:
        details = event.details or {}
        to, intended = details.get("to"), _intended(details)
        current = _current_addresses(db, tenant, intended)
        # older failure lines carry neither a result nor a kind: the action says how it went
        item = {"at": event.created_at.replace(tzinfo=UTC), "kind": details.get("kind"),
                "result": details.get("result") or _RESULTS.get(event.action),
                "intended": intended, "by": _name(event, people),
                "changed": bool(to) and current is not None and str(to).lower() not in current}
        if sees_addresses:
            item["by_email"] = event.actor_email
            item["to"] = to
            if details.get("reason"):
                item["reason"] = details["reason"]
        out.append(item)
    return out
