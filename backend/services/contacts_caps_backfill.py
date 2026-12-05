"""The upgrade that gives Contacts its own permissions (#61), once.

Until now `dial_out.manage` opened the contact list. Every custom role that holds it gets contacts.view, contacts.edit
and contacts.delete too, so nobody loses contacts on upgrade. Built-in Owner and Admin already hold everything, and the
other built-ins never held dial_out.manage. Each change is audited as role.updated, with no actor, noted "upgrade".

One transaction behind the SystemSetting flag FLAG: a second start does nothing, and a failure halfway leaves nothing
behind (the next start tries again).
"""
import logging

from sqlalchemy import select
from sqlalchemy.orm import Session

from backend.database import utcnow
from backend.models import Role, SystemSetting
from backend.permissions import Cap, parse_caps
from backend.services import audit_service

log = logging.getLogger(__name__)

FLAG = "contacts_caps_backfilled_v1"
CONTACTS = {Cap.CONTACTS_VIEW, Cap.CONTACTS_EDIT, Cap.CONTACTS_DELETE}


def backfill(db: Session) -> None:
    if db.get(SystemSetting, FLAG) is not None:
        return
    try:
        changed = 0
        for role in db.scalars(select(Role).where(Role.is_builtin.is_(False)).order_by(Role.id)):
            before = sorted(role.caps)
            have = parse_caps(role.caps)
            if Cap.DIAL_OUT_MANAGE not in have or CONTACTS <= have:
                continue
            role.caps = sorted(c.value for c in have | CONTACTS)
            role.updated_at = utcnow()
            audit_service.record(db, "role.updated", tenant_id=role.tenant_id, target_type="role", target_id=role.id,
                                 details={"name": role.name, "note": "upgrade: contacts permissions added to a role "
                                          "that could manage dialling out",
                                          "caps": {"before": before, "after": list(role.caps)}})
            changed += 1
        db.add(SystemSetting(key=FLAG, value={"done": True}))
        db.commit()
    except BaseException:
        db.rollback()
        raise
    if changed:
        log.info("Gave the contacts permissions to %d custom roles that could manage dialling out", changed)
