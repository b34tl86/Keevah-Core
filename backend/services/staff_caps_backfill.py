"""The upgrade that gives the staff directory its own permission (settings.staff), once.

Until now `settings.departments` opened the staff list. Every custom role that holds it gets settings.staff too, so
nobody loses the staff list on upgrade. Owners, Admins and Managers hold it as built-ins; Receptionist and Staff never
held settings.departments. Each change is audited as role.updated, with no actor, noted "upgrade".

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

FLAG = "staff_caps_backfilled_v1"


def backfill(db: Session) -> None:
    if db.get(SystemSetting, FLAG) is not None:
        return
    try:
        changed = 0
        for role in db.scalars(select(Role).where(Role.is_builtin.is_(False)).order_by(Role.id)):
            before = sorted(role.caps)
            have = parse_caps(role.caps)
            if Cap.SETTINGS_DEPARTMENTS not in have or Cap.SETTINGS_STAFF in have:
                continue
            role.caps = sorted(c.value for c in have | {Cap.SETTINGS_STAFF})
            role.updated_at = utcnow()
            audit_service.record(db, "role.updated", tenant_id=role.tenant_id, target_type="role", target_id=role.id,
                                 details={"name": role.name, "note": "upgrade: staff directory permission added to "
                                          "a role that could edit departments",
                                          "caps": {"before": before, "after": list(role.caps)}})
            changed += 1
        db.add(SystemSetting(key=FLAG, value={"done": True}))
        db.commit()
    except BaseException:
        db.rollback()
        raise
    if changed:
        log.info("Gave the staff directory permission to %d custom roles that could edit departments", changed)
